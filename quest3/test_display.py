import contextlib
import ctypes
import io
import os
import pathlib
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "quest3s"))
import pack_ramtest as port

INIT = port.rename((HERE.parent / "image" / "src" / "init" / "init").read_bytes().replace(b"\r\n", b"\n")).decode()
WIDTH, HEIGHT, EYE = 4128, 2208, 2064


def part(tag):
    return INIT.split(f"<<'{tag}'\n", 1)[1].split(f"\n{tag}\n", 1)[0] + "\n"


def moved(source, folder):
    for name in ("/etc/quest3", "/etc/q3s", "/opt/q3s", "/run/", "/var/", "/dev/kmsg", "/dev/shm", "/sys/class/backlight/panel0-backlight"):
        source = source.replace(f"'{name}", f"'{folder}{name}")
    return source


class Fake:
    CONNECTOR, CRTC, PLANES = 34, 155, (41, 47, 53, 59, 65, 71, 97, 100, 103)
    NAMES = "FB_ID CRTC_ID SRC_X SRC_Y SRC_W SRC_H CRTC_X CRTC_Y CRTC_W CRTC_H zpos".split()

    def __init__(self):
        self.ids = iter(range(1000, 9999))
        self.ready, self.kernel = os.pipe()
        self.frames, self.state, self.commits, self.problems = {}, {}, [], []

    def props(self, plane):
        return {name: (plane * 100 + n, 0) for n, name in enumerate(self.NAMES)}

    def ioctl(self, _, request, data):
        data, number = bytearray(data), request & 0xFF
        if number == 0xB2:
            height, width = struct.unpack_from("<II", data)
            pitch = (width + 31) // 32 * 128
            struct.pack_into("<IIQ", data, 16, next(self.ids), pitch, pitch * height)
        elif number == 0xB8:
            new = next(self.ids)
            self.frames[new] = struct.unpack_from("<II", data, 4)
            struct.pack_into("<I", data, 0, new)
        elif number == 0x2D:
            struct.pack_into("<i", data, 8, os.memfd_create("frame"))
        elif number == 0xBD:
            struct.pack_into("<I", data, 12, next(self.ids))
        elif number == 0xAF:
            gone = struct.unpack("<I", data)[0]
            if gone in {plane.get("FB_ID") for plane in self.state.values()}:
                self.problems.append("a frame that is shown was freed")
            del self.frames[gone]
        return data

    def atomic(self, _, request, flags):
        new = {plane: dict(values) for plane, values in self.state.items()}
        for thing, values in request.items():
            if thing in self.PLANES:
                new.setdefault(thing, {}).update({self.NAMES[number % 100]: value for number, value in values})
        shown = {plane: values for plane, values in sorted(new.items()) if values.get("FB_ID")}
        if self.refuses(request, shown):
            raise OSError(22, self.refuses(request, shown))
        if not flags & 0x100:
            self.commits.append((request, flags))
            self.state = new
            if flags & 0x200:
                os.write(self.kernel, struct.pack("<IIQII", 2, 32, 0, 1, 2) + bytes(8))

    def refuses(self, request, shown):
        if not shown:
            return ""
        if request.get(self.CONNECTOR) != [(3401, self.CRTC)]:
            return "the connector is not in the commit, so the planes are not sorted by panel"
        if len(shown) != 4 or min(shown) < 71:
            return "these planes do not fit"
        for n, values in enumerate(shown.values()):
            wide, high = self.frames[values["FB_ID"]]
            right = {"CRTC_X": n * 1032, "CRTC_Y": 0, "CRTC_W": 1032, "CRTC_H": HEIGHT, "CRTC_ID": self.CRTC,
                     "SRC_X": n * (wide // 4) << 16, "SRC_Y": 0, "SRC_W": wide // 4 << 16, "SRC_H": high << 16}
            if any(values.get(name) != value for name, value in right.items()):
                return f"wrong part of the picture on plane {n}"
        return ""


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class DisplayTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        for name in ("etc", "opt/q3s", "run", "var/log/q3s", "dev/shm", "sys/class/backlight/panel0-backlight"):
            (self.folder / name).mkdir(parents=True)
        for name in ("etc/quest3", "etc/q3s", "run/q3skms.go"):
            (self.folder / name).touch()

    def test_the_four_planes(self):
        fake = Fake()
        light = self.folder / "sys/class/backlight/panel0-backlight/brightness"
        light.write_text("255")
        program = {"__name__": "q3skms"}
        exec(compile(moved(part("Q2KMS_EOF"), self.folder), "q3skms", "exec"), program)
        program.update(ioctl=fake.ioctl, getprops=lambda _, thing, kind: {"CRTC_ID": (3401, 0)} if thing == fake.CONNECTOR else {"MODE_ID": (1, 0), "ACTIVE": (2, 0)},
                       fcntl=types.SimpleNamespace(ioctl=lambda *_: 0), sys=types.SimpleNamespace(exit=sys.exit),
                       mmap=types.SimpleNamespace(mmap=lambda *_, **__: bytearray(WIDTH * HEIGHT * 4), MAP_SHARED=0, PROT_READ=0, PROT_WRITE=0))
        real = program["atomic"]
        program["atomic"] = lambda fd, request, flags: fake.atomic(fd, {**program["ALWAYS"], **request}, flags)
        self.assertIn("ALWAYS", real.__code__.co_names)
        mode = dict(hdisplay=WIDTH, vdisplay=HEIGHT, vrefresh=90, name="4128x2208x90", vtotal=2300)
        info = dict(crtcs=[fake.CRTC], crtcmode={}, cons=[dict(id=33, conn=1, modes=[], modes_raw=b""), dict(id=fake.CONNECTOR, conn=1, modes=[mode], modes_raw=bytes(68))],
                    planes=[dict(id=plane, poss=1, props=fake.props(plane)) for plane in fake.PLANES])
        calls = subprocess.run
        subprocess.run = lambda *_, **__: types.SimpleNamespace(returncode=1, stdout=b"")
        self.addCleanup(setattr, subprocess, "run", calls)
        said = io.StringIO()

        def serve():
            with contextlib.redirect_stdout(said):
                program["serve"](fake.ready, info)
        threading.Thread(target=serve, daemon=True).start()
        ready = self.folder / "run/q2kms-vr.sock"
        for _ in range(100):
            if ready.exists():
                break
            time.sleep(0.05)
        self.assertTrue(ready.exists(), said.getvalue())
        self.assertEqual(sorted(fake.state), [71, 97, 100, 103])
        self.assertEqual(light.read_text(), "128")
        time.sleep(0.2)

        def ask(size):
            link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            link.settimeout(5)
            link.connect(str(ready))
            link.sendall(size)
            answer, files, _, _ = socket.recv_fds(link, 256, 8)
            for file in files:
                os.close(file)
            return link, answer, len(files)
        link, answer, files = ask(b"SIZE 4128 2208 DESKTOP\n")
        self.assertEqual((answer, files), (b"VRBUF 4 4128 2208 16512 36458496\n", 4))
        for frame in (0, 1, 2, 3, 0):
            link.sendall(b"F %d\n" % frame)
            self.assertTrue(link.recv(64).startswith(b"D %d " % frame), said.getvalue())
        link.close()
        time.sleep(0.3)
        link, answer, files = ask(b"SIZE 3096 1656\n")
        self.assertEqual((answer.split()[:4], files), ([b"VRBUF", b"4", b"3096", b"1656"], 4), said.getvalue())
        link.sendall(b"F 1\n")
        self.assertTrue(link.recv(64).startswith(b"D 1 "), said.getvalue())
        self.assertEqual(ask(b"SIZE 3092 1656\n")[1], b"NOVR\n")
        control = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        control.settimeout(5)
        control.connect(str(self.folder / "run/q3skms-ctl.sock"))
        control.sendall(b"HZ 90\n")
        self.assertEqual(control.recv(64), b"OK 90\n")
        self.assertEqual(fake.problems, [])
        self.assertNotIn("Traceback", said.getvalue())

    @unittest.skipUnless(shutil.which("Xvfb"), "needs Xvfb and Mesa")
    def test_the_lenses(self):
        import numpy
        wide, high = 1832, 1920
        program = self.folder / "warp.py"
        program.write_text(moved(part("Q2GW_EOF"), self.folder))
        screen = subprocess.Popen(["Xvfb", ":78", "-screen", "0", f"{wide}x{high}x24", "-fbdir", str(self.folder), "-nolisten", "tcp", "-ac", "-noreset"], stderr=subprocess.DEVNULL)
        self.addCleanup(screen.wait)
        self.addCleanup(screen.kill)
        picture = self.folder / "Xvfb_screen0"
        for _ in range(50):
            if picture.exists() and picture.stat().st_size > wide * high * 4:
                break
            time.sleep(0.1)
        time.sleep(1)
        head = struct.unpack(">25I", picture.read_bytes()[:100])
        down, across = numpy.mgrid[0:high, 0:wide]
        drawn = numpy.zeros((high, wide, 4), numpy.uint8)
        drawn[..., 0], drawn[..., 1], drawn[..., 2] = across * 255 // wide, down * 255 // high, 200
        near = (abs(across - wide // 2) < 44) & (abs(down - high // 2) < 44)
        drawn[near] = (((across + down) % 2)[near] * 255)[:, None]
        with open(picture, "r+b") as file:
            file.seek(head[0] + head[19] * 12)
            file.write(drawn.tobytes())
        done, frame = self.folder / "done", self.folder / "frame"
        arguments = f"--xwd {picture} --shm {frame} --ready {done} -w {wide} -h {high} -b 000000 -s 66 -d 6 -f rgb".split()
        environment = dict(os.environ, DISPLAY=":78", LIBGL_ALWAYS_SOFTWARE="1")
        refused = subprocess.run([sys.executable, str(program), *arguments, "--no-zerocopy"], env=environment, capture_output=True, text=True, timeout=60)
        self.assertIn("no other path", refused.stdout)
        warp = subprocess.Popen([sys.executable, str(program), *arguments, "--no-zerocopy", "--allow-sw"], env=environment, stdout=subprocess.PIPE, text=True)
        for _ in range(200):
            if done.exists() or warp.poll() is not None:
                break
            time.sleep(0.1)
        time.sleep(0.5)
        alive = warp.poll() is None
        warp.kill()
        self.assertTrue(alive, warp.communicate()[0])
        shown = numpy.frombuffer(frame.read_bytes(), numpy.uint8)[4096:].reshape(HEIGHT, WIDTH, 4)[..., :3].astype(int)

        library = self.folder / "lens.so"
        source = '#include "lens.h"\nvoid go(void) { lens_start(); }\nfloat scale(float r2) { return lens_scale(r2); }\nfloat focal(void) { return FOCAL_PIXELS; }\nfloat tilt(void) { return LENS_TILT; }\nint shift(void) { return LENS_SHIFT; }\n'
        subprocess.run(["cc", "-shared", "-fPIC", "-O1", "-w", "-I", str(HERE / "src"), "-x", "c", "-", "-o", str(library)], input=source, text=True, check=True)
        lens = ctypes.CDLL(str(library))
        for name in ("scale", "focal", "tilt"):
            getattr(lens, name).restype = ctypes.c_float
        lens.scale.argtypes = [ctypes.c_float]
        lens.go()
        checked = 0
        for right in (True, False):
            turn = numpy.pi + (1 if right else -1) * lens.tilt() * 2 * numpy.pi
            aside = lens.shift() if right else -lens.shift()
            for y in range(40, HEIGHT, 97):
                for x in range(40, EYE, 97):
                    dx, dy = x - EYE / 2 + 0.5, y - HEIGHT / 2 + 0.5
                    a = (dx * numpy.cos(turn) + dy * numpy.sin(turn) + aside) / lens.focal()
                    b = (dy * numpy.cos(turn) - dx * numpy.sin(turn)) / lens.focal()
                    r2 = a * a + b * b
                    there = shown[y, x + (0 if right else EYE)]
                    if r2 >= 1:
                        self.assertEqual(there.tolist(), [0, 0, 0])
                        continue
                    u, v = (a * lens.scale(r2) / 0.66 / 2 + 0.5) * wide, (b * lens.scale(r2) / (0.66 * high / wide) / 2 + 0.5) * high
                    if abs(u - wide / 2) < 48 and abs(v - high / 2) < 48:
                        continue
                    if 8 < u < wide - 8 and 8 < v < high - 8:
                        self.assertLess(max(abs(there - [u * 255 / wide, v * 255 / high, 200])), 4, (right, x, y, u, v, there.tolist()))
                        checked += 1
                    elif not (-8 < u < wide + 8 and -8 < v < high + 8):
                        self.assertEqual(there.tolist(), [0, 0, 0])
        self.assertGreater(checked, 300)


if __name__ == "__main__":
    unittest.main()
