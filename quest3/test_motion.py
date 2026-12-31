import importlib.machinery
import importlib.util
import pathlib
import re
import struct
import sys
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import motion

loader = importlib.machinery.SourceFileLoader("recorder", str(HERE / "steamos-motion"))
recorder = importlib.util.module_from_spec(importlib.util.spec_from_loader("recorder", loader))
sys.dont_write_bytecode = True
loader.exec_module(recorder)


def head(time, point):
    yaw, pitch = 0.6 * np.sin(2.1 * time), 0.4 * np.sin(1.3 * time)
    about_y = np.array([[np.cos(yaw / 2), 0, np.sin(yaw / 2), 0]])
    about_x = np.array([[np.cos(pitch / 2), np.sin(pitch / 2), 0, 0]])
    turn = motion.product(about_y, about_x)
    return turn[0], motion.matrices(turn)[0] @ point + [0.1, 1.5, 0.2]


class MotionTest(unittest.TestCase):
    def test_what_goes_in_comes_out(self):
        point = np.array([0.0, 0.08, -0.11])
        view, now, lines = bytearray(4096), [0.0], []

        def fill():
            turn, place = head(now[0], point)
            later, _ = head(now[0] + 1e-5, point)
            spin = 2 * motion.product((turn * [1, -1, -1, -1])[None], later[None])[0, 1:] / 1e-5
            struct.pack_into("<I11d", view, 4, 0, *turn, now[0], *spin, *place)
            struct.pack_into("<I", view, 96, 0x4154454D)

        def sleep(seconds):
            now[0] += seconds
            fill()
        fill()
        recorder.record(view, lines.append, clock=lambda: now[0], sleep=sleep)
        self.assertEqual((lines[0], lines[-1]), ("writing down 30 seconds of head motion", "done"))
        self.assertLess(max(map(len, lines)), 940)
        result = motion.report("\n".join("[ 1.0] quest3-motion: " + line for line in lines))
        self.assertGreater(result["samples"], 1400)
        np.testing.assert_allclose(result["gain"][:2], 1, atol=0.01)
        np.testing.assert_allclose(result["lever"], point, atol=0.002)

    def test_the_recording_never_looks_like_a_firmware_message(self):
        guard = (HERE.parent / "quest3s" / "island-inner.sh").read_text(encoding="utf-8")
        words = [re.compile(re.search(rf"^{name}='(.*)'$", guard, re.M)[1], re.I) for name in ("FWPAT", "KPAT")]
        self.assertTrue(words[1].search("= wE0pdFUErg5MAsj/") and words[1].search("syncboss_swd"))
        source = (HERE / "steamos-motion").read_text(encoding="utf-8")
        self.assertIn('say("x " + b"".join(rows).hex())', source)
        self.assertNotIn("b64", source)
        text = "[  149.751753] quest3-motion: x " + np.random.default_rng(3).bytes(2000000).hex()
        self.assertFalse([word for word in words if word.search(text)])

    def test_waits_for_a_turn(self):
        now, lines = [0.0], []
        recorder.record(bytes(4096), lines.append, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
        self.assertEqual(lines, ["the head did not turn"])


if __name__ == "__main__":
    unittest.main()
