import json
import os
import pathlib
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import backup
import disk as storage
import install

MB = 1 << 20
SERIAL = "SERIAL123"


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "needs Linux and gcc")
class InstallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = tempfile.TemporaryDirectory()
        cls.program = f"{cls.tools.name}/q3put"
        if "Q3PUT" in os.environ:
            shutil.copy(os.environ["Q3PUT"], cls.program)
            return
        subprocess.run(["gcc", "-O2", "-D_GNU_SOURCE", "-pthread", "-w", "-o", cls.program, HERE / "src" / "put.c"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tools.cleanup()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.folder = pathlib.Path(folder.name)
        rng = random.Random(4)
        self.disks = {name: rng.randbytes(5 * 4096) + bytes(3 * 4096) for name in (*backup.NEEDED, "persist", "abl_a") if name != backup.APPS}
        self.disks["boot_a"] = b"ANDROID!" + rng.randbytes(2 * MB) + bytes(6 * MB - 8)
        self.disks["boot_b"] = self.disks["boot_a"][::-1]
        self.disks[backup.APPS] = bytes(3 * MB) + rng.randbytes(2 * MB) + bytes(60 * MB) + rng.randbytes(8192) + b"\xff" * 8192 + bytes(MB - 12288) + bytes(4096)
        (self.folder / "dev").mkdir()
        self.place = {}
        self.add("sda", "", b"disk" * 1024 * 512)
        for at, (name, data) in enumerate(self.disks.items(), 1):
            self.add(f"sda{at}", name, data)
        mock.patch.object(backup, "FOLDER", self.folder / "backups").start()
        mock.patch.object(backup.time, "sleep").start()
        connect = self.serve()
        self.saved, self.about = backup.make(connect, SERIAL, {"bootloader": {"current-slot": "a"}}, lambda text: None, lambda done, total: None)
        image = bytearray(rng.randbytes(40 * 4096))
        image[:65536] = bytes(65536)
        image += bytes(2 * MB)
        (self.folder / "rootfs.img").write_bytes(image)
        self.disk = storage.Disk(self.folder / "rootfs.img", 50 * MB)
        self.addCleanup(self.disk.close)
        self.disk.write(40 * MB, rng.randbytes(3 * 4096))
        self.disk.write(65536, b"_BHRfS_M".ljust(4096, b"x"))
        self.start = self.folder / "steamos-own.img"
        self.start.write_bytes((b"ANDROID!" + bytes(36) + b"quest3_ram_test=1 q3s_rootdev=userdata q3s_storage=run").ljust(4096, b"\0") + rng.randbytes(3 * MB + 5))

    def add(self, device, name, data, ro="1"):
        place = self.folder / "sys" / device
        place.mkdir(parents=True)
        (place / "uevent").write_text(f"MAJOR=8\nDEVNAME={device}\n" + (f"PARTN=1\nPARTNAME={name}\n" if name else ""))
        (place / "size").write_text(f"{len(data) // 512}\n")
        (place / "ro").write_text(f"{ro}\n")
        (self.folder / "dev" / device).write_bytes(data)
        self.place[name] = self.folder / "dev" / device

    def serve(self, slot="a"):
        server = subprocess.Popen([self.program, "-", "0", slot, self.folder / "sys", self.folder / "dev"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (server.kill(), server.wait(), server.stdout.close()))
        self.server, port = server, int(server.stdout.readline())
        return lambda: socket.create_connection(("127.0.0.1", port), 5)

    def headset(self, connect=None, stop=lambda: False, slot="a"):
        self.said = []
        return install.Headset(connect or self.serve(slot), SERIAL, self.saved, self.about, self.said.append, lambda done, total: None, stop)

    def now(self, name):
        return self.place[name].read_bytes()

    def others_are_untouched(self, *names):
        for name, data in self.disks.items():
            if name not in names:
                self.assertEqual(self.now(name), data, name)

    def test_the_bar_counts_what_there_is_to_copy(self):
        headset, seen = self.headset(), []
        headset.progress = lambda done, total: seen.append((done, total))
        headset.install(self.disk)
        size = len(self.disks[backup.APPS])
        amount = install.used(self.disk, size)
        self.assertLess(amount, size)
        self.assertIn(amount, [total for _, total in seen])
        self.assertEqual(seen[-1], (amount + int((size - amount) * 0.1),) * 2)
        self.assertTrue(all(0 <= done <= total for done, total in seen))
        seen.clear()
        headset.restore()
        entry = next(item for item in self.about["partitions"] if item["name"] == backup.APPS)
        real = sum(count for _, count, data in backup.contents(self.saved / entry["file"]) if data is not None)
        self.assertEqual(backup.amount(self.saved / entry["file"]), real)
        self.assertIn((real, real), seen)
        self.assertTrue(any("Comparing" in text for text in self.said))

    def test_install_keep_and_the_way_back(self):
        self.headset().install(self.disk)
        self.others_are_untouched(backup.APPS)
        there = self.now(backup.APPS)
        self.assertEqual(there[:4096], install.MARK)
        self.assertEqual(there[4096:50 * MB], self.disk.read(4096, 50 * MB - 4096))
        self.assertFalse(any(there[50 * MB:]))
        self.assertEqual(len(there), len(self.disks[backup.APPS]))
        self.assertEqual(install.state(SERIAL)["stage"], "copied")
        self.headset().keep(self.start)
        self.others_are_untouched(backup.APPS, "boot_a")
        self.assertEqual(self.now("boot_a"), self.start.read_bytes().ljust(len(self.disks["boot_a"]), b"\0"))
        self.assertEqual(install.state(SERIAL)["stage"], "kept")
        self.place["metadata"].write_bytes(bytes(len(self.disks["metadata"])))
        self.headset().restore()
        self.others_are_untouched()
        self.assertEqual(install.state(SERIAL)["stage"], "quest")
        self.assertEqual(install.state("OTHER"), {})

    def test_a_cable_that_breaks_again_and_again(self):
        connect, rng, cuts = self.serve(), random.Random(8), []

        class Cut:
            def __init__(self, link):
                self.link, self.left = link, rng.choice((200, 70000, 3 * MB, 1 << 40, 1 << 40))

            def __getattr__(self, name):
                return getattr(self.link, name)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.link.close()

            def pay(self, count):
                self.left -= count
                if self.left < 0:
                    cuts.append(1)
                    self.link.close()
                    raise ConnectionResetError("cut")

            def sendall(self, data):
                if len(data) > 60:
                    self.pay(len(data))
                self.link.sendall(data)

            def recv_into(self, view):
                count = self.link.recv_into(view)
                self.pay(count)
                return count
        headset = self.headset(lambda: Cut(connect()))
        headset.install(self.disk)
        headset.restore()
        self.others_are_untouched()
        self.assertGreater(len(cuts), 3)

    def test_a_backup_that_is_too_old(self):
        data = bytearray(self.disks["boot_a"])
        data[5000] ^= 1
        self.place["boot_a"].write_bytes(data)
        with self.assertRaisesRegex(backup.Broken, "changed since the backup"):
            self.headset().install(self.disk)
        self.others_are_untouched("boot_a")
        self.assertEqual(install.state(SERIAL), {})

    def test_another_headset(self):
        (self.folder / "sys" / self.place["userdata"].name / "size").write_text("4096\n")
        with self.assertRaisesRegex(backup.Broken, "not where the backup found it"):
            self.headset().install(self.disk)
        self.others_are_untouched()

    def test_only_three_partitions_can_be_written(self):
        connect = self.serve("a")
        found = {item["name"]: item for item in backup.partitions(connect)}
        for name in self.disks:
            part = found[name]
            job = lambda: install.send(connect, part, [(0, self.disks[name][:4096])], tries=0, wait=lambda _: None)
            if name in ("userdata", "metadata", "boot_a"):
                job()
            else:
                with self.assertRaisesRegex(backup.Broken, "refuses"):
                    job()
            if name != "userdata":
                with self.assertRaisesRegex(backup.Broken, "refuses"):
                    install.erase(connect, part)
        for device, start in ((found["boot_a"]["device"], 1), (found["boot_a"]["device"], 1 << 40), ("../sda1", 0), ("sda", 0), ("loop0", 0)):
            with self.assertRaises((backup.Broken, backup.Lost)):
                install.send(connect, {"name": "x", "device": device}, [(start, bytes(4096))], tries=0, wait=lambda _: None)
        self.others_are_untouched()

    def test_an_unlocked_partition_stops_everything(self):
        (self.folder / "sys" / self.place["abl_a"].name / "ro").write_text("0\n")
        with self.assertRaisesRegex(backup.Broken, "could still be written"):
            self.headset().install(self.disk)
        connect = self.serve()
        with self.assertRaisesRegex(backup.Broken, "locked"):
            install.send(connect, {"name": "boot_a", "device": self.place["boot_a"].name}, [(0, bytes(4096))], tries=0)
        self.others_are_untouched()

    def test_the_old_start_image_comes_back(self):
        self.headset().install(self.disk)
        tries = []
        real = install.verify

        def verify(connect, partition, *rest):
            tries.append(partition["name"])
            if len(tries) == 1:
                raise backup.Broken("something else")
            return real(connect, partition, *rest)
        with mock.patch.object(install, "verify", verify), self.assertRaises(backup.Broken):
            self.headset().keep(self.start)
        self.others_are_untouched(backup.APPS)
        self.assertEqual(install.state(SERIAL)["stage"], "copied")
        for wrong in (b"ANDROID!" + bytes(8192), bytes(8192), self.start.read_bytes() + bytes(8 * MB)):
            path = self.folder / "wrong.img"
            path.write_bytes(wrong)
            with self.assertRaises(backup.Broken):
                self.headset().keep(path)
        self.others_are_untouched(backup.APPS)

    def test_what_happens_after_a_stop(self):
        count = iter(range(100000))
        with self.assertRaises(backup.Stopped):
            self.headset(stop=lambda: next(count) > 50).install(self.disk)
        self.assertEqual(install.state(SERIAL)["stage"], "half")
        self.assertEqual(install.newest(SERIAL)[0], self.saved)
        self.headset().leave(install.MENU)
        self.assertEqual(self.server.wait(10), 3)
        self.headset().restore()
        self.others_are_untouched()
        self.headset().leave(install.HOME)
        self.assertEqual(self.server.wait(10), 0)

    def test_steamos_is_not_taken_for_quest_os(self):
        self.headset().install(self.disk)
        with self.assertRaisesRegex(backup.Broken, "SteamOS is on this headset"):
            backup.make(self.serve(), SERIAL, {"bootloader": {"current-slot": "a"}}, lambda text: None, lambda done, total: None)
        self.assertEqual(len(backup.ready(SERIAL)), 1)

    def test_the_comparison(self):
        part = [(0, MB, b"a" * MB), (MB, 3 * MB, None), (4 * MB, MB, bytes(MB))]
        other = [(0, MB, b"a" * MB), (MB, MB, bytes(MB)), (2 * MB, 3 * MB, None)]
        self.assertEqual(list(install.compare(part, other, 5 * MB))[-1], 5 * MB)
        for wrong in ([(0, MB, b"a" * MB), (MB, 4 * MB, b"\0" * (4 * MB - 1) + b"x")], [(0, MB, b"b" * MB), (MB, 4 * MB, None)], [(0, MB, b"a" * MB)], [(0, MB, b"a" * MB), (2 * MB, 3 * MB, None)]):
            with self.assertRaises(backup.Broken):
                list(install.compare(part, wrong, 5 * MB))

    def test_the_pc_never_flashes_by_itself(self):
        text = (HERE / "install.py").read_text()
        self.assertNotRegex(text, r"[\"'](flash|erase|format|flashing|set_active|oem)[\"' ]")
        program = (HERE / "src" / "put.c").read_text()
        self.assertEqual(set(re.findall(r'strcmp\(label, "(\w+)"\)', program)), {"userdata", "metadata"})
        own = (HERE / "steamos-own").read_text()
        self.assertLess(own.index("q3put only userdata"), own.index("disk=/dev/"))
        self.assertNotRegex(own, r"of=|mkfs|blkdiscard")
        self.assertNotRegex((HERE / "src" / "keep.c").read_text(), r"O_RDWR|pwrite|BLKDISCARD")


if __name__ == "__main__":
    unittest.main()
