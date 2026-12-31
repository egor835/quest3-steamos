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


if __name__ == "__main__":
    unittest.main()
