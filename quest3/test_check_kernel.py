import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_kernel as check


class CheckKernelTest(unittest.TestCase):
    def settings(self, extra=""):
        lines = [f"CONFIG_{name}=y" for name in check.MUST_BE_ON] + ['CONFIG_META_DTS_DIR="eureka"', extra]
        path = pathlib.Path(self.folder.name) / "settings"
        path.write_text("\n".join(lines))
        return check.check_config(path)

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_settings(self):
        self.assertEqual(self.settings(), [])
        for name in check.MUST_BE_OFF:
            self.assertEqual(self.settings(f"CONFIG_{name}=y"), [f"{name} must be off"])

    def test_storage_driver_is_taken_out_and_a_lost_driver_is_noticed(self):
        stage = pathlib.Path(self.folder.name) / "stage"
        stage.mkdir()
        names = check.words("quest3-modules.txt") | check.words("quest3-left-out.txt")
        for name in names - {"wlan"}:
            (stage / f"{name.replace('_', '-')}.ko").touch()
        builtin = stage / "modules.builtin"
        builtin.write_text("")
        self.assertEqual(check.check_modules(stage, builtin), ["driver wlan is missing"])
        self.assertFalse({check.plain(path) for path in stage.glob("*.ko")} & check.words("quest3-left-out.txt"))
        builtin.write_text("kernel/net/wlan.ko\n")
        self.assertEqual(check.check_modules(stage, builtin), [])


if __name__ == "__main__":
    unittest.main()
