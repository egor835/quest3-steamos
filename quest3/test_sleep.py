import importlib.machinery
import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.dont_write_bytecode = True


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class SleepTest(unittest.TestCase):
    def test_both_screens_keep_their_power(self):
        loader = importlib.machinery.SourceFileLoader("sleep3", str(HERE.parent / "image" / "src" / "prof" / "q2sleep"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("sleep3", loader))
        loader.exec_module(module)
        program = next(value for value in vars(module).values() if isinstance(value, type) and hasattr(value, "panel_off"))
        for quest3 in (True, False):
            with tempfile.TemporaryDirectory() as root:
                (pathlib.Path(root) / "etc").mkdir()
                if quest3:
                    (pathlib.Path(root) / "etc/quest3").touch()
                part = program(root)
                with mock.patch.object(program, "drm_open", return_value=0), mock.patch.object(program, "crtc_off") as off, mock.patch.object(program, "log"), mock.patch("os.close"):
                    part.panel_off(155)
                self.assertEqual(off.called, not quest3)


class LampsTest(unittest.TestCase):
    def test_the_backlight_loses_its_power_and_gets_it_back(self):
        loader = importlib.machinery.SourceFileLoader("sleep4", str(HERE.parent / "image" / "src" / "prof" / "q2sleep"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("sleep4", loader))
        loader.exec_module(module)
        program = next(value for value in vars(module).values() if isinstance(value, type) and hasattr(value, "lamps_off"))
        name = "vendor:oculus,blu"
        for quest3, glow in ((True, False), (False, False), (True, True)):
            with tempfile.TemporaryDirectory() as root:
                root = pathlib.Path(root)
                place = root / module.LAMPS.lstrip("/")
                (place / name).mkdir(parents=True)
                (place / name / "reset").touch()
                (place / "module").mkdir()
                (root / "etc").mkdir()
                if quest3:
                    (root / "etc/quest3").touch()
                part = program(str(root))
                kept = []

                def write(path, data):
                    path = pathlib.Path(path)
                    if path.name == "unbind":
                        kept.append(part.undo["lamps"])
                        (place / name / "reset").unlink()
                        (place / name).rmdir()
                    elif path.name == "bind":
                        (place / name).mkdir()
                    else:
                        return path.write_bytes(data)
                    self.assertEqual(data, name.encode())
                with mock.patch.object(program, "log"), mock.patch.object(program, "write_bytes", side_effect=write), mock.patch.object(program, "flag_on", side_effect=lambda flag: glow):
                    part.undo = module.new_undo()
                    part.lamps_off()
                    self.assertEqual((place / name).exists(), not quest3 or glow)
                    self.assertEqual(kept, [[name]] if quest3 and not glow else [])
                    part.lamps_on()
                    self.assertTrue((place / name).exists())
                    part.lamps_on()

    def test_both_copies_are_the_same(self):
        source = (HERE.parent / "image/src/init/init").read_text(encoding="utf-8")
        start = source.index("Q2SLEEP_EOF'")
        inside = source[source.index("\n", start) + 1:source.index("\nQ2SLEEP_EOF\n", start) + 1]
        self.assertEqual(inside, (HERE.parent / "image/src/prof/q2sleep").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
