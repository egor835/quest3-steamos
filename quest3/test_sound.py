import contextlib
import io
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sound
import test_tracking


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class SoundTest(unittest.TestCase):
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
