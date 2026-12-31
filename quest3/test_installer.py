import hashlib
import io
import pathlib
import re
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bundle
import setup_steps as setup
import valve


def pieces():
    data = [b"a" * 4096, bytes(4096), b"b" * 4096, b"a" * 4096, b"c" * 100]
    name = lambda part: hashlib.new("sha512_256", part).hexdigest()
    found, at = [], 0
    for part in data:
        found.append((at, len(part), name(part)))
        at += len(part)
    return b"".join(data), found, {name(part): part for part in data}


class InstallerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def test_disk(self):
        whole, found, store = pieces()
        index = struct.pack("<6Q", 48, bundle.INDEX, 0, 0, 0, 0) + bytes(16) + b"".join(struct.pack("<Q", start + length) + bytes.fromhex(name) for start, length, name in found) + bytes(40)
        self.assertEqual(bundle.chunks(index), (len(whole), found))
        target, asked, said = self.folder / "rootfs.img", [], []

        def get(name, broken=None):
            asked.append(name)
            if name == broken:
                raise OSError("no network")
            return store[name]
        with mock.patch.object(bundle, "unzstd", lambda data: data):
            with mock.patch.object(valve, "WORKERS", 1), self.assertRaises(OSError):
                valve.disk(target, pieces=(len(whole), found), get=lambda name: get(name, found[2][2]))
            self.assertFalse(target.exists())
            kept = set((self.folder / "rootfs.img.part.done").read_text().split())
            self.assertIn(found[0][2], kept)
            asked.clear()
            valve.disk(target, lambda done, total: said.append((done, total)), pieces=(len(whole), found), get=get)
        self.assertFalse(kept & set(asked))
        self.assertEqual(target.read_bytes(), whole)
        self.assertEqual(said[-1][0], said[-1][1])
        self.assertEqual([path.name for path in self.folder.iterdir()], ["rootfs.img"])

    def test_stop_keeps_what_is_there(self):
        whole, found, store = pieces()
        stop = threading.Event()
        stop.set()
        with mock.patch.object(bundle, "unzstd", lambda data: data), self.assertRaises(valve.Stopped):
            valve.disk(self.folder / "rootfs.img", stop=stop, pieces=(len(whole), found), get=store.get)
        self.assertTrue((self.folder / "rootfs.img.part.done").read_text().split())

    def test_a_wrong_file_is_refused(self):
        class Answer(io.BytesIO):
            headers = {"Content-Length": "4"}
        with mock.patch.object(valve.urllib.request, "urlopen", lambda *_, **__: Answer(b"evil")):
            with self.assertRaises(OSError):
                valve.save("https://x", self.folder / "a", checksum=hashlib.sha256(b"good").hexdigest())
            self.assertEqual(list(self.folder.iterdir()), [])
            valve.save("https://x", self.folder / "a", checksum=hashlib.sha256(b"evil").hexdigest())
        self.assertEqual((self.folder / "a").read_bytes(), b"evil")

    def test_checks(self):
        answers = {"getprop ro.build.version.incremental": setup.BUILD, "getprop ro.boot.flash.locked": "0", "dumpsys battery": "Current state:\n  level: 80\n  scale: 100"}
        self.assertEqual(setup.check({"ask": answers.get}), ([], setup.BUILD, 80))
        answers |= {"getprop ro.boot.flash.locked": "1", "getprop ro.build.version.incremental": "1", "dumpsys battery": "  level: 12"}
        self.assertEqual(len(setup.check({"ask": answers.get})[0]), 3)

    def test_parts(self):
        with mock.patch.object(setup, "PARTS", self.folder), mock.patch.object(setup, "pins", lambda: {"address": "https://x", "files": {"Image": hashlib.sha256(b"kernel").hexdigest()}}):
            self.assertFalse(setup.have_parts())
            (self.folder / "Image").write_bytes(b"old")
            self.assertFalse(setup.have_parts())
            (self.folder / "Image").write_bytes(b"kernel")
            self.assertTrue(setup.have_parts() and setup.have_parts())

    def test_no_start_without_a_yes(self):
        with mock.patch.object(setup, "into_bootloader", side_effect=AssertionError), self.assertRaises(valve.Stopped):
            setup.start(setup.Phone())

    def test_backup_asks_first(self):
        found = {"ask": {"df -k /storage/emulated/0/Android/data 2>/dev/null | tail -n 1": "/dev/block/dm-48 469762048 3460300 466301748 1% /data"}.get}
        self.assertEqual(setup.used_by_apps(found), 3460300 << 10)
        with mock.patch.object(setup, "have_parts", return_value=True), mock.patch.object(setup, "headset", return_value=(found, "")), mock.patch.object(setup, "check", return_value=([], setup.BUILD, 90)), \
                mock.patch.object(setup.shutil, "disk_usage", return_value=mock.Mock(free=1 << 40)) as disk, mock.patch.object(setup, "into_bootloader", side_effect=AssertionError):
            with self.assertRaises(valve.Stopped):
                setup.back_up(setup.Phone())
            disk.return_value.free = 10 << 30
            with self.assertRaisesRegex(setup.Problem, "needs about 19 GB"):
                setup.back_up(setup.Phone())

    def test_the_installer_cannot_flash(self):
        for name in ("setup_steps.py", "installer.py", "installer_exe.py", "valve.py", "steamos.py", "boot.py", "backup.py"):
            text = (HERE / name).read_text(encoding="utf-8")
            self.assertFalse(re.search(r"[\"'](flash|erase|format|flashing|update|set_active|oem)[\"' ]", text), name)
        import boot
        self.assertEqual(boot.KNOWN, {"getvar", "boot"})
        with self.assertRaises(PermissionError):
            boot.fastboot("fastboot", "x", "flash", "boot")


if __name__ == "__main__":
    unittest.main()
