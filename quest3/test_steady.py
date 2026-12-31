import bisect
import math
import os
import pathlib
import re
import struct
import subprocess
import tempfile
import time
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent
INIT = (HERE.parent / "image/src/init/init").read_text(encoding="utf-8")
TURN = 2 * math.pi * 0.4


def heading(at):
    return 0.7 * math.sin(TURN * at)


class Steady(unittest.TestCase):
    def report(self, drawn_for):
        source = INIT[INIT.index("def drawn_report("):INIT.index("t_timing = t_tune = time.time()\n")]
        said = []
        names = {"bisect": bisect, "os": os, "struct": struct, "time": time, "log": said.append}
        exec(source, names)
        now = time.clock_gettime(time.CLOCK_MONOTONIC)
        poses = [(now - 3 + k * 0.003, math.cos(heading(now - 3 + k * 0.003) / 2), 0, math.sin(heading(now - 3 + k * 0.003) / 2), 0) for k in range(1000)]
        frames = []
        for k in range(128):
            start = now - 2 + k * 0.0139
            a = heading(start + drawn_for / 1000) + 1.2
            m = [math.cos(a), 0, math.sin(a), 0, 0, 1, 0, 0, -math.sin(a), 0, math.cos(a), 0]
            frames.append(types.SimpleNamespace(index=k + 1, systime=start, presents=1, reproj=4, pose=types.SimpleNamespace(valid=True, m=m)))
        names["drawn_report"](poses=poses, fr=frames)
        return said

    def test_finds_the_time_a_game_drew_for(self):
        for ms in (13, 25, 40):
            line = self.report(ms)[-1]
            self.assertAlmostEqual(int(re.search(r"drawn for (-?\d+) ms", line)[1]), ms, delta=3, msg=line)

    def test_brightness_makes_up_for_the_refresh_rate(self):
        for hz, percent, level in ((90, 40, 102), (72, 40, 128), (72, 100, 255), (90, 5, 13)):
            shell = f'set -- bright {percent}; hz={hz}; ' + re.search(r"level=\$\(\(.*", (HERE / "steamos-vr").read_text())[0] + "; echo $((level > 255 ? 255 : level))"
            self.assertAlmostEqual(int(subprocess.run(["bash", "-c", shell], capture_output=True, text=True).stdout), level, delta=1)
            self.assertAlmostEqual(min(255, round(percent * 2.55 * 90 / hz)), level, delta=1)

    def test_commands_are_understood(self):
        with tempfile.TemporaryDirectory() as folder:
            text = (HERE / "steamos-vr").read_text().replace("/var/lib/q3s", folder).replace("/var/lib/quest3", folder).replace("sudo ", "").replace("/sys/class/backlight/panel0-backlight", folder).replace("pkill -x q3stone", "true")
            run = lambda *words: subprocess.run(["bash", "-c", text, "vr", *words], capture_output=True, text=True)
            self.assertEqual(run("steady", "2").returncode, 0)
            self.assertEqual((pathlib.Path(folder) / "steady").read_text(), "2\n")
            self.assertIn("off, was 2", run("steady", "off").stdout)
            self.assertEqual((pathlib.Path(folder) / "steady").read_text(), "0\n")
            self.assertIn("now off", run("steady").stdout)
            self.assertEqual(run("steady", "3").returncode, 1)
            self.assertEqual(run("bright", "50").returncode, 0)
            self.assertEqual((pathlib.Path(folder) / "bright").read_text(), "50\n")
            self.assertEqual(run("bright", "101").returncode, 1)
            self.assertEqual(run("sound", "quiet").returncode, 0)
            self.assertTrue((pathlib.Path(folder) / "quiet").exists())
            self.assertEqual(run("sound", "loud").returncode, 0)
            self.assertFalse((pathlib.Path(folder) / "quiet").exists())


if __name__ == "__main__":
    unittest.main()
