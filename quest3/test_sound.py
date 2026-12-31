import array
import contextlib
import importlib.machinery
import importlib.util
import io
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import sound
import test_tracking


def module(name):
    loader = importlib.machinery.SourceFileLoader(name, str(HERE / f"steamos-{name}"))
    made = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(made)
    return made


class EarTest(unittest.TestCase):
    def test_where_sound_goes(self):
        ear = module("ear")
        self.assertEqual([ear.decide(plug, choice) for plug in (True, False) for choice in ("auto", "headphones", "speakers", "")],
                         [True, True, False, True, False, True, False, False])
        with tempfile.TemporaryDirectory() as folder:
            place = pathlib.Path(folder)
            for number, name in ((1, "Power"), (3, "anorak-max98388-snd-card AK4333 Headphone")):
                (place / f"input{number}/event{number}").mkdir(parents=True)
                (place / f"input{number}/name").write_text(name + "\n")
            self.assertEqual(ear.find(folder, "/dev/input"), "/dev/input/event3")
            self.assertEqual(ear.chosen(place / "none"), "auto")


@unittest.skipUnless(sys.platform == "linux" and shutil.which("clang"), "needs clang")
class PlayerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.place = pathlib.Path(cls.folder.name)
        subprocess.run(["clang", "-Wall", "-Werror", "-O2", "-o", cls.place / "player", HERE / "src/sound.c", "-lm", "-ldl", "-lpthread"], check=True)
        subprocess.run(["clang", "-shared", "-fPIC", "-w", "-o", cls.place / "libagm.so", HERE / "src/fake_agm.c"], check=True)

    def play(self, *steps, **more):
        flags = pathlib.Path(tempfile.mkdtemp(dir=self.place))
        log = flags / "log"
        log.touch()
        into, sound = os.pipe()
        heard, mic = os.pipe()
        got = []
        player = subprocess.Popen(["bash", "-c", f'exec "$0" "$1" 3>&{mic}', self.place / "player", flags], stdin=into, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=[mic],
                                  env=dict(os.environ, LD_LIBRARY_PATH=str(self.place), FAKE_LOG=str(log), **more))
        os.close(into)
        os.close(mic)
        reader = threading.Thread(target=lambda: got.extend(iter(lambda: os.read(heard, 65536), b"")))
        reader.start()
        piece = array.array("h", [int(20000 * math.sin(i // 2 * 0.13)) for i in range(1920)]).tobytes()
        for step in steps:
            if step.startswith("+"):
                (flags / step[1:]).touch()
            elif step.startswith("-"):
                (flags / step[1:]).unlink()
            elif step == "wait":
                time.sleep(4)
            for _ in range(20 if step != "wait" else 0):
                os.write(sound, piece)
                time.sleep(0.02)
        os.close(sound)
        said = player.communicate(timeout=20)[0].decode()
        reader.join()
        os.close(heard)
        return said, log.read_text(), b"".join(got), player.returncode, flags

    def test_the_plug_switches_the_sound(self):
        said, log, _, code, _ = self.play("", "+headphones", "-headphones")
        self.assertEqual(re.findall(r"now: ([a-z ]+)", said), ["speakers", "headphone socket", "speakers"])
        self.assertEqual(code, 0)
        self.assertIn("both 2 a2000000=a2000002 ac000000=ac000002", log)
        peaks = [int(peak) for peak in re.findall(r"close peak (\d+)", log)]
        self.assertLessEqual(peaks[1], 32767 * 0.4)
        self.assertGreater(peaks[1], 7000)

    def test_the_microphone_is_only_on_while_wanted(self):
        said, log, sound, code, _ = self.play("", "+mic", "-mic")
        self.assertEqual(code, 0)
        self.assertIn("keys 101 b1000000=b1000009", log)
        self.assertGreater(len(sound), 20000)
        self.assertGreater(max(array.array("h", sound)), 5000)
        self.assertLess(log.index("session 101"), log.index("session 100"))
        said, log, sound, _, _ = self.play("", "")
        self.assertEqual(sound, b"")
        self.assertNotIn("101", log)

    def test_failures_leave_the_speakers_alone(self):
        said, log, sound, code, flags = self.play("", "+mic", "", FAKE_NO_MIC="1")
        self.assertEqual((code, sound), (0, b""))
        self.assertIn("0 of 60 pieces refused", said)
        self.assertEqual((flags / "mic.failed").stat().st_size, 1)
        said, _, _, code, _ = self.play("", "+headphones", "-headphones", FAKE_NO_PHONES="1")
        self.assertEqual(re.findall(r"now: ([a-z ]+)", said), ["speakers", "speakers"])
        self.assertEqual(code, 0)
        said, _, _, code, flags = self.play("+mic", "wait", FAKE_DEAF="1")
        self.assertIn("silent since 3 s", said)
        self.assertEqual((code, (flags / "mic.failed").stat().st_size), (1, 1))


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class SoundTest(unittest.TestCase):
    def test_queue_is_short(self):
        keeper = module("pipe")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = f"{folder.name}/sound"
        os.mkfifo(path)
        writer = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, writer)
        self.assertEqual(os.write(writer, bytes(100000)), 65536)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), mock.patch("time.sleep"):
            keeper.main(path, 60)
        self.assertEqual(said.getvalue(), "queue to the speakers: 341 ms at most before, 42 ms now\nsound waits 0 ms in the queue and up to 80 ms at the audio processor\n")
        self.assertEqual(os.write(writer, bytes(100000)), keeper.SIZE)
        self.assertEqual(round(keeper.waiting(writer)), 43)
        self.assertFalse(keeper.shorten(writer))

    def test_copying(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = pathlib.Path(folder.name)
        root = folder / "headset"

        def put(path, data=b"x"):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
        put("vendor/bin/pd-mapper", test_tracking.library("libdeep.so"))
        put("vendor/lib64/libdeep.so", test_tracking.library())
        put("vendor/lib64/libagm.so", test_tracking.library())
        put("vendor/lib64/libother.so", test_tracking.library())
        put("vendor/etc/acdbdata/a/b.acdb")
        for name in ("adsp.mdt", "adsp.b01", "adspr.jsn", "battmgr.jsn", "syncboss.bin", "cdsp.mdt"):
            put(f"vendor/firmware/{name}", b"f")
        adb = folder / "adb"
        adb.write_text(test_tracking.ADB % str(root))
        adb.chmod(0o755)
        with mock.patch.object(sound, "TARGET", folder / "out"), mock.patch.object(sound.probe, "locate", lambda _: str(adb)), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(sound.main(), 0)
        copied = {str(path.relative_to(folder / "out")) for path in (folder / "out").rglob("*") if path.is_file()}
        self.assertEqual(copied, {"inventory.json", "report.txt", "files/vendor/bin/pd-mapper", "files/vendor/lib64/libdeep.so", "files/vendor/lib64/libagm.so", "files/vendor/etc/acdbdata/a/b.acdb",
                                  "firmware/adsp.mdt", "firmware/adsp.b01", "firmware/adspr.jsn", "firmware/battmgr.jsn"})
        self.assertNotIn("SERIAL", said.getvalue() + (folder / "out/report.txt").read_text())
        for line in pathlib.Path(str(root) + ".said").read_text().splitlines():
            self.assertTrue(re.match(r"devices$|-s SERIAL (shell (getprop |find |stat |ls (-l /dev/snd|/vendor/firmware)$|cat /proc/asound/)|exec-out cat )", line), line)
            self.assertNotRegex(line.replace("2>/dev/null", ""), r">|\brm\b|\bmv\b|\bdd\b|push|setprop")


if __name__ == "__main__":
    unittest.main()
