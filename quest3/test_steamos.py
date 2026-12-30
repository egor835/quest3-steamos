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

    def test_the_disk_is_served_and_never_written(self):
        path = self.disk()
        before = path.read_bytes()
        disk = steamos.ReadOnlyDisk(path)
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
        self.assertEqual(struct.unpack(">IIQ", get(16))[1], 5)
        ask(3, 0, 0)
        self.assertEqual(struct.unpack(">IIQ", get(16))[1], 0)
        ask(2, 0, 0)
        worker.join(5)
        headset.close()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual([entry.name for entry in self.folder.iterdir()], ["rootfs.img"])

    def test_log(self):
        ours, headset = socket.socketpair()
        headset.sendall(b"6,1,2500000,-;quest3-status: running SERIAL99\n6,2,2600000,-;usb: other\n")
        headset.close()
        said = []
        steamos.follow(ours, self.folder / "log", "SERIAL99", said.append)
        self.assertEqual(said, ["[    2.500000] quest3-status: running <hidden>"])
        self.assertIn(b"usb: other", (self.folder / "log").read_bytes())

    def test_start_script(self):
        root = self.folder / "new"
        units = root / "usr/lib/systemd/system"
        for folder in (units, root / "etc", root / "usr/lib/firmware"):
            folder.mkdir(parents=True)
        (root / "lib").symlink_to("usr/lib")
        (root / "etc/fstab").write_text("LABEL=x / btrfs ro 0 0\n/dev/disk/by-partsets/self/var /var ext4 a 0 0\ntmpfs /tmp tmpfs a 0 0\n")
        (units / "home.mount").write_text("[Unit]\nRequires=systemd-fsck@x.service\nAfter=local-fs-pre.target\n[Mount]\nWhat=/dev/disk/by-partsets/shared/home\nWhere=/home\nType=ext4\nOptions=rw\n")
        (units / "deckard-x.service").write_text("[Unit]\nDescription=x\n")
        (units / "eye.service").write_text("[Unit]\nDescription=SteamVR eye\n")
        (units / "good.service").write_text("[Unit]\nDescription=good\n")
        text = (HERE / "steamos-start").read_text()
        body = text[text.index("  units=/new"):text.index("  cp /bin/steamos-status")].replace("/new", str(root))
        subprocess.run(["sh", "-ec", body], check=True)
        self.assertEqual([line for line in (root / "etc/fstab").read_text().splitlines() if not line.startswith("#")], ["tmpfs /tmp tmpfs a 0 0"])
        mount = (root / "etc/systemd/system/home.mount").read_text()
        self.assertEqual(re.findall("^(?:What|Where|Type|Options)=.*", mount, re.M), ["What=/home", "Type=none", "Options=bind", "Where=/home"])
        self.assertNotIn("fsck", mount)
        off = {path.name for path in (root / "etc/systemd/system").iterdir() if path.is_symlink() and str(path.readlink()) == "/dev/null"}
        self.assertLessEqual({"deckard-x.service", "eye.service", "rauc.service", "atomupd.service", "usb-gadget.service"}, off)
        self.assertNotIn("good.service", off)

    def test_nothing_writes_to_the_headset(self):
        for name in ("init", "steamos-start", "steamos-status"):
            text = (HERE / name).read_text()
            self.assertFalse(re.search(r"mkfs|\bdd\b|by-name|/dev/sd|userdata|/dev/block", text), name)
        self.assertIn("mount -t btrfs -o ro /dev/nbd0", (HERE / "steamos-start").read_text())


if __name__ == "__main__":
    unittest.main()
