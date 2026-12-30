import hashlib
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import image
import steamos


class SteamosTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def disk(self, blocks=20):
        path = self.folder / "rootfs.img"
        data = bytearray(b"".join(bytes([n]) * 4096 for n in range(blocks)))
        data[65600:65608] = b"_BHRfS_M"
        path.write_bytes(data)
        return path

    def test_disk_checks(self):
        path = self.disk()
        right = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertIn("not Valve's image yet", steamos.problem(path, 81920))
        self.assertFalse((self.folder / "rootfs.img.checked").exists())
        self.assertIsNone(steamos.problem(path, 81920, right))
        self.assertTrue((self.folder / "rootfs.img.checked").exists())
        self.assertIsNone(steamos.problem(path, 81920, right))
        data = bytearray(path.read_bytes())
        data[0] = 1
        path.write_bytes(data)
        os.utime(path, ns=(1, 1))
        self.assertIn("not Valve's image yet", steamos.problem(path, 81920, right))
        self.assertIn("not finished", steamos.problem(path, 81921))
        self.assertIn("missing", steamos.problem(self.folder / "other"))
        path.write_bytes(bytes(81920))
        self.assertIn("not SteamOS", steamos.problem(path, 81920))

    def test_changes_stay_beside_the_disk(self):
        path = self.disk()
        before = path.read_bytes()
        disk = steamos.serve.Disk(str(path))
        self.addCleanup(disk.changes.close)
        ours, headset = socket.socketpair()
        ask = lambda kind, offset, size, data=b"": headset.sendall(struct.pack(">IIQQI", 0x25609513, kind, 7, offset, size) + data)

        def serve():
            while steamos.serve.answer(disk, ours):
                pass
            ours.close()
        worker = threading.Thread(target=serve)
        worker.start()
        get = lambda size: steamos.serve.receive(headset, size)
        ask(0, 4096 * 3, 8192)
        self.assertEqual(struct.unpack(">IIQ", get(16)), (0x67446698, 0, 7))
        self.assertEqual(get(8192), bytes([3]) * 4096 + bytes([4]) * 4096)
        ask(1, 0, 4096, b"x" * 4096)
        self.assertEqual(struct.unpack(">IIQ", get(16))[1], 0)
        ask(0, 0, 8192)
        self.assertEqual(struct.unpack(">IIQ", get(16))[1], 0)
        self.assertEqual(get(8192), b"x" * 4096 + bytes([1]) * 4096)
        ask(3, 0, 0)
        self.assertEqual(struct.unpack(">IIQ", get(16))[1], 0)
        ask(2, 0, 0)
        worker.join(5)
        headset.close()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sorted(entry.name for entry in self.folder.iterdir()), ["rootfs.img", "rootfs.img.changes"])

    def test_log(self):
        ours, headset = socket.socketpair()
        headset.sendall(b"6,1,2500000,-;quest3-status: running SERIAL99\n6,2,2600000,-;usb: other\n")
        headset.close()
        said = []
        steamos.follow(ours, self.folder / "log", "SERIAL99", said.append)
        self.assertEqual(said, ["[    2.500000] quest3-status: running <hidden>"])
        self.assertIn(b"usb: other", (self.folder / "log").read_bytes())

    def test_what_is_different_in_steamos(self):
        here, root = self.folder / "here", self.folder / "new"
        units = root / "etc/systemd/system"
        for folder in (here / "etc", here / "usr/share", units / "multi-user.target.wants", root / "usr/bin", root / "var/lib/q3s", root / "opt"):
            folder.mkdir(parents=True)
        for name in ("q3s-desktop", "q3s-kmsd", "q3s-remote", "q3s-hardware", "q3s-adb", "q3s-vr"):
            (units / "multi-user.target.wants" / f"{name}.service").touch()
        (here / "etc/quest3").touch()
        (here / "etc/quest3-status").write_text("x")
        archive = here / "usr/share/quest3gl.tar.gz"
        script = (HERE / "steamos-root").read_text().replace("cp /etc/", f"cp {here}/etc/").replace("/usr/share/", f"{here}/usr/share/")

        def run(content):
            (self.folder / "lib").mkdir(exist_ok=True)
            (self.folder / "lib/a.so").write_text(content)
            subprocess.run(["tar", "-czf", archive, "-C", self.folder, "lib"], check=True)
            return subprocess.run(["sh", "-ec", f"NR={root} W={units}\nlog() {{ echo $*; }}\n" + script], check=True, capture_output=True, text=True).stdout
        self.assertIn("Mesa is in", run("one"))
        self.assertEqual((root / "opt/q2gl/lib/a.so").read_text(), "one")
        self.assertEqual(subprocess.run(["sh", "-ec", f"NR={root} W={units}\nlog() {{ echo $*; }}\n" + script], check=True, capture_output=True, text=True).stdout, "")
        self.assertIn("Mesa is in", run("two"))
        self.assertEqual((root / "opt/q2gl/lib/a.so").read_text(), "two")
        self.assertEqual({path.name for path in (units / "multi-user.target.wants").iterdir()}, {"q3s-desktop.service", "q3s-kmsd.service", "q3s-remote.service"})
        self.assertEqual(str((units / "etc.mount").readlink()), "/dev/null")
        self.assertTrue((root / "etc/q3s-nosteam").exists() and (root / "etc/quest3").exists())
        self.assertTrue(os.access(root / "usr/bin/q3sblit", os.X_OK))

    def test_nothing_writes_to_the_headset(self):
        for name in ("init", "steamos-start", "steamos-root", "steamos-status"):
            text = (HERE / name).read_text()
            self.assertFalse(re.search(r"mkfs|\bdd\b.*\bof=|by-name|/dev/sd|userdata|/dev/block", text), name)
        start = (HERE / "steamos-start").read_text()
        self.assertEqual(set(re.findall(r"/dev/(?!null)\w+", start)), {"/dev/nbd0"})


if __name__ == "__main__":
    unittest.main()
