import contextlib
import io
import os
import pathlib
import select
import socket
import struct
import sys
import tempfile
import threading
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent
EVENT = struct.pack("<II8sIII", 2, 32, b"", 0, 0, 0) + bytes(4)


def harness():
    path = HERE.parent / "tools" / "test_boot_memory.py"
    text = path.read_text(encoding="utf-8").replace("vbufs vr step sleep", "vbufs vr vcl turn step sleep")
    module = types.ModuleType("harness")
    module.__file__ = str(path)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(text[:text.index("\nkmsd(); loading(); gpuwarp()")], str(path), "exec"), module.__dict__)
    return module.kms()


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class HandoverTest(unittest.TestCase):
    def setUp(self):
        self.screen = harness()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        place, doors = f"{folder.name}/vr", []
        for name in ("srv", "csrv"):
            doors.append(socket.socketpair())
            self.screen.ns[name] = doors[-1][0]
        door = socket.socket(socket.AF_UNIX)
        door.bind(place)
        door.listen(2)
        self.place = place
        out, self.shown = os.pipe()
        fake = self.screen.ns["os"]
        self.screen.ns |= {"vsrv": door, "fd": out, "select": select, "os": types.SimpleNamespace(read=os.read, close=fake.close, path=fake.path)}
        self.screen.ns["socket"] = types.SimpleNamespace(timeout=TimeoutError, send_fds=lambda link, parts, _: link.sendall(parts[0]))
        self.addCleanup(lambda: [item.close() for item in (*doors[0], *doors[1], door)] and [os.close(out), os.close(self.shown)])

    def join(self, line):
        link = socket.socket(socket.AF_UNIX)
        link.settimeout(2)
        link.connect(self.place)
        link.sendall(line)
        self.addCleanup(link.close)
        return link

    def turn(self):
        wrong = []

        def one():
            try:
                self.screen.turn()
            except Exception as error:
                wrong.append(error)
        job = threading.Thread(target=one, daemon=True)
        job.start()
        job.join(3)
        self.assertFalse(job.is_alive(), "the display program waits for ever")
        self.assertEqual(wrong, [])

    def desktop(self):
        link = self.join(b"SIZE 1920 3664 DESKTOP\n")
        self.turn()
        link.sendall(b"F 0\n")
        self.turn()
        return link

    def steamvr_shows(self):
        link = self.join(b"SIZE 1440 2748\n")
        self.turn()
        self.assertTrue(link.recv(99).startswith(b"VRBUF"))
        link.sendall(b"F 2\n")
        self.turn()
        self.assertEqual(self.screen.shown, {self.screen.vr()["fbs"][2]})
        os.write(self.shown, EVENT)
        self.turn()
        self.assertTrue(link.recv(99).startswith(b"D 2 "))

    def test_steamvr_comes_while_the_desktop_waits_for_its_picture(self):
        self.desktop()
        os.write(self.shown, EVENT)
        self.steamvr_shows()

    def test_the_desktop_hangs_up_first(self):
        link = self.desktop()
        self.screen.vcl().sendall(b"S 1\n")
        link.close()
        self.turn()
        self.assertIsNone(self.screen.vcl())
        self.steamvr_shows()

    def test_both_at_once(self):
        link = self.desktop()
        self.screen.vcl().sendall(b"S 1\n")
        link.close()
        os.write(self.shown, EVENT)
        self.steamvr_shows()


if __name__ == "__main__":
    unittest.main()
