import contextlib
import importlib.util
import io
import pathlib
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import steamos

BLOCK, BLOCKS = 4096, 256


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "needs Linux and gcc")
class LinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = tempfile.TemporaryDirectory()
        cls.program = f"{cls.place.name}/q3nbd"
        subprocess.run(["gcc", "-D_GNU_SOURCE", "-O1", "-Wall", "-Werror", "-pthread", "-DQ3NBD_TEST", "-o", cls.program, HERE.parent / "quest3s/q3nbd.c"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.place.cleanup()

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        path = pathlib.Path(self.folder.name) / "rootfs.img"
        path.write_bytes(b"".join(struct.pack(">Q", block) * 512 for block in range(BLOCKS)))
        self.disk = steamos.storage.Disk(path)
        self.addCleanup(self.disk.close)
        self.state, self.role = pathlib.Path(self.folder.name) / "state", pathlib.Path(self.folder.name) / "role"
        self.state.write_text("configured\n")
        self.role.touch()
        self.kernel, other = socket.socketpair()
        self.kernel.settimeout(20)
        self.headset = subprocess.Popen([self.program, str(other.fileno()), str(self.state), str(self.role)], pass_fds=[other.fileno()], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        other.close()
        self.addCleanup(self.stop)
        self.port = int(self.headset.stdout.readline())
        self.notes, self.away, self.quest_os = [], False, False
        self.session = steamos.Session(self.disk, self.notes.append, look=self.look, home=lambda: self.quest_os, patience=8, pause=0.05)
        self.worker = threading.Thread(target=self.session.run, args=(self.look(0),), daemon=True)
        self.worker.start()
        while not self.session.link:
            time.sleep(0.01)

    def stop(self):
        self.session.ended = True
        self.headset.kill()
        self.headset.wait()
        self.worker.join(10)
        self.headset.stdout.close()
        self.headset.stderr.close()
        self.kernel.close()

    def look(self, _):
        with contextlib.suppress(OSError):
            return None if self.away else socket.create_connection(("127.0.0.1", self.port))

    def cut(self):
        with contextlib.suppress(OSError):
            self.session.link.shutdown(2)

    def ask(self, kind, handle, block=0, count=0, data=b""):
        self.kernel.sendall(struct.pack(">IIQQI", 0x25609513, kind, handle, block * BLOCK, count * BLOCK) + data)

    def answer(self, open_reads):
        magic, error, handle = struct.unpack(">IIQ", steamos.serve.receive(self.kernel, 16))
        self.assertEqual((magic, error), (0x67446698, 0))
        return handle, steamos.serve.receive(self.kernel, open_reads.get(handle, 0) * BLOCK)

    def test_nothing_is_lost(self):
        chance = random.Random(3)
        now = {block: struct.pack(">Q", block) * 512 for block in range(BLOCKS)}
        cuts, handle = 0, 0
        for turn in range(150):
            reads, expected = {}, {}
            blocks = chance.sample(range(0, BLOCKS, 32), 8)
            for block in blocks:
                handle += 1
                count = chance.randint(1, 32)
                if chance.random() < 0.5:
                    data = chance.randbytes(count * BLOCK)
                    for at in range(count):
                        now[block + at] = data[at * BLOCK:(at + 1) * BLOCK]
                    self.ask(1, handle, block, count, data)
                    expected[handle] = b""
                else:
                    reads[handle], expected[handle] = count, b"".join(now[block + at] for at in range(count))
                    self.ask(0, handle, block, count)
                if chance.random() < 0.04:
                    self.cut()
                    cuts += 1
            while expected:
                found, data = self.answer(reads)
                self.assertEqual(bytes(data), expected.pop(found))
        self.assertGreater(cuts, 20)
        self.assertTrue(any("SteamOS goes on" in note for note in self.notes))
        self.assertEqual(b"".join(self.disk.read(block * BLOCK, BLOCK) for block in range(BLOCKS)), b"".join(now[block] for block in range(BLOCKS)))

    def test_waits_for_the_cable(self):
        self.away = True
        self.cut()
        time.sleep(0.3)
        self.ask(0, 5, 7, 1)
        time.sleep(1)
        self.away = False
        self.assertEqual(self.answer({5: 1}), (5, struct.pack(">Q", 7) * 512))
        self.assertIsNone(self.headset.poll())
        self.assertIn("Only the USB connection was gone", self.notes[-1])

    def test_the_port_is_started_again(self):
        self.away = True
        self.cut()
        self.state.write_text("not attached\n")
        for _ in range(200):
            if self.role.read_text().count("peripheral") >= 2:
                break
            time.sleep(0.02)
        self.state.write_text("configured\n")
        self.away = False
        self.ask(0, 6, 9, 1)
        self.assertEqual(self.answer({6: 1}), (6, struct.pack(">Q", 9) * 512))
        time.sleep(0.2)
        said = self.role.read_text()
        self.assertTrue(said.startswith("noneperipheralnoneperipheral"), said)
        time.sleep(0.6)
        self.assertEqual(self.role.read_text(), said)

    def test_steamos_on_the_headset_gets_the_pc_back(self):
        folder = pathlib.Path(self.folder.name)
        power, both = folder / "power", folder / "both"
        off, on = "disconnectnone", "peripheralconnect"

        def turns(*steps):
            both.write_text("")
            power.unlink(missing_ok=True)
            program = None
            try:
                for state, online, wait in steps:
                    self.state.write_text(state + "\n")
                    if online is not None:
                        power.write_text(online + "\n")
                    program = program or subprocess.Popen([self.program, self.state, both, power, "5", both], stderr=subprocess.DEVNULL)
                    time.sleep(wait)
                return both.read_text()
            finally:
                program.kill()
                program.wait()
        self.assertEqual(turns(("not attached", "0", 0.5)), "")
        self.assertEqual(turns(("configured", "1", 0.5)), "")
        self.assertEqual(turns(("not attached", "1", 3)), (off + on) * 6)
        self.assertGreaterEqual(turns(("not attached", None, 1)).count(off + on), 2)
        self.assertEqual(turns(("configured", "1", 0.2), ("configured", "0", 0.3)), off)
        self.assertEqual(turns(("configured", "1", 0.2), ("configured", "0", 0.3), ("configured", "1", 0.3)), off + on)

    def test_the_end(self):
        self.session.shutdown()
        self.assertEqual(self.headset.wait(5), 0)
        self.worker.join(5)
        self.assertFalse(self.worker.is_alive())
        self.assertEqual(self.notes, [])

    def test_the_headset_restarted(self):
        self.away = self.quest_os = True
        self.headset.kill()
        self.worker.join(5)
        self.assertFalse(self.worker.is_alive())
        self.assertIn("the headset itself restarted", self.notes[-1])

    def test_the_log_is_sent_again(self):
        records = pathlib.Path(self.folder.name) / "records"
        records.write_bytes(b"6,1,1000000,-;one\n")
        sender = subprocess.Popen([self.program, "log", str(records)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(sender.stdout.close)
        self.addCleanup(sender.wait)
        self.addCleanup(sender.kill)
        port = int(sender.stdout.readline())
        records.rename(records.with_name("moved"))
        for _ in range(2):
            with socket.create_connection(("127.0.0.1", port)) as link, link.makefile("rb") as lines:
                link.settimeout(5)
                self.assertEqual(lines.readline(), b"6,1,1000000,-;one\n")

    def test_the_log_goes_on(self):
        path = pathlib.Path(self.folder.name) / "log"
        after = -1
        for records in (b"6,1,1000000,-;one\n6,2,2000000,-;two\n", b"6,1,1000000,-;one\n SUB=x\n6,2,2000000,-;two\n6,3,3000000,-;three\n"):
            ours, headset = socket.socketpair()
            headset.sendall(records)
            headset.close()
            with contextlib.redirect_stdout(io.StringIO()):
                after = steamos.follow(ours, path, "SERIAL", after=after)
        self.assertEqual([line.split()[-1] for line in path.read_text().splitlines()], ["one", "two", "three"])



class WindowTest(unittest.TestCase):
    def test_the_headset_notices_that_the_window_is_gone(self):
        spec = importlib.util.spec_from_file_location("remote", HERE.parent / "quest3s/remote.py")
        remote = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(remote)
        asked = {}

        class Link:
            def setsockopt(self, level, option, value):
                asked[level, option] = value

            def __enter__(self):
                raise Served

            def __exit__(self, *_):
                pass

        class Served(Exception):
            pass
        with mock.patch.object(remote, "library"), mock.patch.object(remote.os.path, "exists", return_value=False), mock.patch.object(remote.sys, "argv", ["remote"]), \
                mock.patch.object(remote.socket, "SO_BINDTODEVICE", 25, create=True), mock.patch.object(remote.socket, "TCP_USER_TIMEOUT", 18, create=True), \
                mock.patch.object(remote.socket, "socket") as door:
            door.return_value.accept.return_value = Link(), None
            self.assertRaises(Served, remote.main)
        self.assertEqual(asked[socket.SOL_SOCKET, socket.SO_KEEPALIVE], 1)
        self.assertLessEqual(asked[socket.IPPROTO_TCP, 18], 10000)
        self.assertLessEqual(asked[socket.IPPROTO_TCP, socket.TCP_KEEPIDLE] + asked[socket.IPPROTO_TCP, socket.TCP_KEEPINTVL] * asked[socket.IPPROTO_TCP, socket.TCP_KEEPCNT], 10)


if __name__ == "__main__":
    unittest.main()
