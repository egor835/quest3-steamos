import importlib.machinery
import importlib.util
import math
import pathlib
import re
import types
import unittest

HERE = pathlib.Path(__file__).resolve().parent
loader = importlib.machinery.SourceFileLoader("steamos_jumps", str(HERE / "steamos-jumps"))
jumps = importlib.util.module_from_spec(importlib.util.spec_from_loader("steamos_jumps", loader))
loader.exec_module(jumps)

INIT = (HERE.parent / "image/src/init/init").read_text(encoding="utf-8")


class WokeTest(unittest.TestCase):
    def run_with(self, wrong):
        said = []
        names = {"log": said.append}
        exec(INIT[INIT.index("class Woke:\n"):INIT.index("woke = Woke()\n")], names)
        woke = names["Woke"]()
        for tick in range(1000):
            now = tick / 10 + (150 if tick > 100 else 0)
            woke.step(now, lambda n: [types.SimpleNamespace(index=int(now * 72), systime=int(now * 72) / 72 - wrong(now))], said.append)
        return said

    def test_a_clock_that_is_right(self):
        said = self.run_with(lambda now: 0)
        self.assertIn("150.1 s", said[0])
        self.assertEqual(len(said), 13)
        for line in said[1:]:
            self.assertLess(float(re.search(r"([\d.]+) at most", line)[1]), 14)
            self.assertIn("13.89 ms a frame", line)

    def test_a_clock_that_is_wrong_after_sleep(self):
        said = self.run_with(lambda now: 0.1 if 160 < now < 180 else 0)
        self.assertGreater(float(re.search(r"([\d.]+) ms at least", said[1])[1]), 99)
        self.assertLess(float(re.search(r"([\d.]+) at most", said[-1])[1]), 14)


class JumpsTest(unittest.TestCase):
    def run_with(self, place=lambda t: 0, turn=lambda t: 0, there=lambda t: True):
        now, said = [0.0], []

        def sleep(seconds):
            now[0] += seconds

        def read():
            t = now[0]
            if not there(t):
                return None
            angle = 0.5 * math.sin(3 * t) + turn(t)
            return t, (0.3 * math.sin(4 * t) + place(t), 1.6, 0), (1.2 * math.cos(4 * t), 0, 0), (math.cos(angle / 2), 0, math.sin(angle / 2), 0), (0, 1.5 * math.cos(3 * t), 0)
        jumps.measure(10, read, lambda: now[0], sleep, lambda text, flush: said.append(text))
        return [[float(n) for n in re.findall(r"[\d.]+", line)] for line in said]

    def test_fast_movement_is_no_jump(self):
        for part in self.run_with():
            self.assertGreater(part[2], 100)
            self.assertLess(part[3], 1)
            self.assertLess(part[4], 0.05)
            self.assertLess(part[7], 0.05)

    def test_a_jump_is_found(self):
        first, second = self.run_with(place=lambda t: 0.1 if t > 7 else 0, turn=lambda t: 0.05 if t > 7 else 0)
        self.assertLess(first[4], 0.05)
        self.assertAlmostEqual(second[4], 10, delta=0.2)
        self.assertAlmostEqual(second[5], 7, delta=0.1)
        self.assertAlmostEqual(second[7], math.degrees(0.05), delta=0.1)

    def test_a_drift_is_found(self):
        first, second = self.run_with(place=lambda t: 0.02 * min(t, 5))
        self.assertAlmostEqual(first[3], 10, delta=1)
        self.assertLess(second[3], 1)

    def test_a_gap_is_no_jump(self):
        first, _ = self.run_with(there=lambda t: not 2 < t < 3)
        self.assertGreater(first[-1], 90)
        self.assertLess(first[4], 0.05)


if __name__ == "__main__":
    unittest.main()
