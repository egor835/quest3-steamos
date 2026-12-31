import importlib.machinery
import importlib.util
import pathlib
import re
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
from paths import IN_MEMORY, ON_DISK, settings_in_memory

loader = importlib.machinery.SourceFileLoader("settings", str(HERE / "steamos-settings"))
settings = importlib.util.module_from_spec(importlib.util.spec_from_loader("settings", loader))
loader.exec_module(settings)


class Settings(unittest.TestCase):
    def test_the_copy_follows_the_disk(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            disk, memory = pathlib.Path(a), pathlib.Path(b)
            (disk / "predict").write_text("100\n")
            (disk / "noposert").touch()
            (disk / "large").write_bytes(bytes(5000))
            (disk / "folder").mkdir()
            known = settings.carry(a, b, {})
            self.assertEqual(sorted(path.name for path in memory.iterdir()), ["noposert", "predict"])
            (disk / "predict").write_text("75\n")
            (disk / "noposert").unlink()
            (disk / "aheadms").write_text("28\n")
            known = settings.carry(a, b, known)
            self.assertEqual({path.name: path.read_text() for path in memory.iterdir()}, {"predict": "75\n", "aheadms": "28\n"})
            self.assertEqual(settings.carry(a, b, known), known)

    def test_the_programs_look_in_memory(self):
        self.assertEqual(len(ON_DISK), len(IN_MEMORY))
        self.assertEqual(pathlib.PurePosixPath(IN_MEMORY.decode()), pathlib.PurePosixPath(settings.MEMORY))
        for name in ("driver_q2hmd.so", "libq2vrdisplay.so", "tracking/q2metapose"):
            before = (HERE / "prebuilt" / name).read_bytes()
            after = settings_in_memory(before)
            self.assertEqual(len(before), len(after))
            self.assertNotIn(b"/var/lib/q", after)
            self.assertIn(b"/run/q3set//noposert\0", after)

    def test_nothing_writes_its_settings_through_these_paths(self):
        base = HERE.parent / "image/src"
        for source in ("hmd/driver_q2hmd.cpp", "layer/q2vrdisplay.c", "layer/q3steady.c.inc", "island/metapose.c"):
            text = (base / source).read_text(encoding="utf-8")
            self.assertFalse(re.findall(r'open(?:at)?\("/var/lib/q2/[^"]*", *(?=[^ ])(?!0[,)])', text), source)


if __name__ == "__main__":
    unittest.main()
