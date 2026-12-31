import importlib.machinery
import importlib.util
import pathlib
import re
import struct
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
loader = importlib.machinery.SourceFileLoader("steamos_floor", str(HERE / "steamos-floor"))
loader.set_data = lambda *_, **__: None
floor = importlib.util.module_from_spec(importlib.util.spec_from_loader("steamos_floor", loader))
loader.exec_module(floor)


class FloorTest(unittest.TestCase):
    def lying(self, place, held):
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds
        return floor.lying(lambda: place(now[0]), lambda: held(now[0]), lambda: now[0], sleep), now[0]

    def test_squeezed_on_the_floor(self):
        eyes = (0, 1.6, 0)
        hand, when = self.lying(lambda t: (eyes, {0: (0, 1.1, 0), 1: (0.2, 0.05, -0.3)}), lambda t: {1} if t > 2 else set())
        self.assertEqual(hand, 1)
        self.assertAlmostEqual(when, 2.8, delta=0.15)

    def test_what_does_not_count(self):
        eyes = (0, 1.6, 0)
        still = {0: (0, 0.05, 0)}
        self.assertIsNone(self.lying(lambda t: (eyes, still), lambda t: set())[0])
        self.assertIsNone(self.lying(lambda t: (eyes, {0: (0, 1.3, 0)}), lambda t: {0})[0])
        self.assertIsNone(self.lying(lambda t: (eyes, {0: (t * 0.3, 0.05, 0)}), lambda t: {0})[0])
        self.assertIsNone(self.lying(lambda t: (None, {}), lambda t: {0})[0])
        self.assertIsNone(self.lying(lambda t: (eyes, {}), lambda t: {0})[0])

    def test_height(self):
        self.assertAlmostEqual(floor.standing([1.72] * 40 + [1.2] * 10 + [0.1] * 5), 1.72)
        self.assertIsNone(floor.standing([1.7] * 5))

    def test_the_shared_files(self):
        pose, keys = bytearray(4096), bytearray(4096)
        struct.pack_into("<3d", pose, 8 + 8 * 8, 0.1, 1.5, 0.2)
        pose[96:100] = b"META"
        pose[384:388] = b"MCTL"
        struct.pack_into("<3d", pose, 384 + 8 + 5 * 8, 0.3, 0.04, 0.5)
        struct.pack_into("<16d", keys, 8 + 128, 1, 1, 0, 0, 0, 0, 0, 0, 0.1, 0.9, 0, 0, 0, 0, 80, 0)
        with tempfile.TemporaryDirectory() as folder:
            floor.POSE, floor.KEYS = f"{folder}/pose", f"{folder}/keys"
            pathlib.Path(floor.POSE).write_bytes(pose)
            pathlib.Path(floor.KEYS).write_bytes(keys)
            self.assertEqual(floor.head(), ((0.1, 1.5, 0.2), {1: (0.3, 0.04, 0.5)}))
            self.assertEqual(floor.squeezed(), {1})

    def test_same_names_as_the_position_reader(self):
        source = (HERE.parent / "image/src/island/metapose.c").read_text()
        self.assertIn(f'"{floor.ASK}"', source)
        self.assertIn(f'"{floor.HEIGHT.replace("/q3s/", "/q2/")}"', source)
        self.assertIn('"/run/q2metarecenter"', source)
        self.assertIn("/run/q2metarecenter", (HERE / "steamos-vr").read_text())
        self.assertFalse(re.search(r"/run/q3smeta", (HERE / "steamos-floor").read_text() + (HERE / "steamos-vr").read_text()))


if __name__ == "__main__":
    unittest.main()
