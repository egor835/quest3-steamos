import contextlib
import io
import json
import os
import pathlib
import re
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tracking

ADB = """#!/usr/bin/env python3
import re, subprocess, sys
root = %r
words = sys.argv[1:]
open(root + ".said", "a").write(" ".join(words) + "\\n")
if words == ["devices"]:
    print("List of devices attached\\nSERIAL\\tdevice")
    sys.exit()
assert words[:2] == ["-s", "SERIAL"] and words[2] in ("shell", "exec-out")
line = words[3]
if line.startswith("getprop"):
    print({"getprop ro.product.device": "eureka"}.get(line, "123"))
    sys.exit()
line = re.sub(r"(?<![\\w/])/(?=(system|system_ext|vendor|odm|product|apex|mnt)/)", root + "/", line)
answer = subprocess.run(["sh", "-c", line], capture_output=True)
sys.stdout.buffer.write(answer.stdout if words[2] == "exec-out" else answer.stdout.replace(root.encode(), b""))
"""


def library(*names):
    strings = b"\0" + b"".join(name.encode() + b"\0" for name in names)
    entries, at = b"", 1
    for name in names:
        entries += struct.pack("<qQ", 1, at)
        at += len(name) + 1
    table = 64 + 2 * 56
    dynamic = table + len(strings)
    entries += struct.pack("<qQqQ", 5, 0x10000 + table, 0, 0)
    head = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 183, 1, 0, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    whole = dynamic + len(entries)
    load = struct.pack("<IIQQQQQQ", 1, 4, 0, 0x10000, 0, whole, whole, 4096)
    return head + load + struct.pack("<IIQQQQQQ", 2, 4, dynamic, 0x10000 + dynamic, 0, len(entries), len(entries), 8) + strings + entries


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class TrackingTest(unittest.TestCase):
    def test_copying(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = pathlib.Path(folder.name)
        root = folder / "headset"

        def put(path, data=b"x"):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
        put("odm/bin/trackingservice", library("libtrackingengines.so", "libc.so"))
        put("odm/lib64/libtrackingengines.so", library("libdeep.so"))
        put("vendor/lib64/libdeep.so", library())
        put("apex/com.android.runtime/lib64/bionic/libc.so", library())
        (root / "system/lib64").mkdir(parents=True)
        (root / "system/lib64/libc.so").symlink_to("/apex/com.android.runtime/lib64/bionic/libc.so")
        put("odm/etc/trackingservice.cfg")
        put("odm/etc/camera/syncboss-app.bin")
        put("odm/etc/input_tracking/model")
        put("odm/etc/vintf/manifest.xml")
        put("system/etc/unrelated")
        put("mnt/vendor/persist/calibration/imu_calibration.json", b"{}")
        put("mnt/vendor/persist/calibration/online/online_calibration.json", b"{}")
        put("mnt/vendor/persist/calibration/notes.key", b"secret")
        put("mnt/vendor/persist/data/keys.bin", b"secret")
        put("mnt/vendor/persist/IPD_MIN", b"1")
        adb = folder / "adb"
        adb.write_text(ADB % str(root))
        adb.chmod(0o755)
        for _ in range(2):
            with mock.patch.object(tracking, "TARGET", folder / "out"), mock.patch.object(tracking.probe, "locate", lambda _: str(adb)), contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(tracking.main(), 0)
        copied = {str(path.relative_to(folder / "out")) for path in (folder / "out").rglob("*") if path.is_file()}
        self.assertEqual(copied, {"inventory.json", "report.txt", "files/odm/bin/trackingservice", "files/odm/lib64/libtrackingengines.so", "files/vendor/lib64/libdeep.so",
                                  "files/apex/com.android.runtime/lib64/bionic/libc.so", "files/odm/etc/trackingservice.cfg", "files/odm/etc/input_tracking/model", "files/odm/etc/vintf/manifest.xml",
                                  "persist/calibration/imu_calibration.json", "persist/calibration/online/online_calibration.json", "persist/IPD_MIN"})
        found = json.loads((folder / "out/inventory.json").read_text())
        self.assertEqual(found["files"]["/system/lib64/libc.so"]["target"], "/apex/com.android.runtime/lib64/bionic/libc.so")
        self.assertIn("/system/lib64/libc.so", found["taken"])
        self.assertIn("libsyncboss.so not found", (folder / "out/report.txt").read_text())
        self.assertNotIn("SERIAL", said.getvalue() + (folder / "out/report.txt").read_text())
        for line in pathlib.Path(str(root) + ".said").read_text().splitlines():
            self.assertTrue(re.match(r"devices$|-s SERIAL (shell (getprop |find |stat |cd /mnt/vendor/persist && find )|exec-out cat )", line), line)
            self.assertNotRegex(line.replace("2>/dev/null", ""), r">|\brm\b|\bmv\b|\bdd\b|push|setprop")

    def test_how_the_headset_lists_files(self):
        said = "lrwxrwxrwx|777|20|`/system/etc/iot' -> `/odm/etc/iot'\n-rw-r--r--|644|5|/odm/etc/a b\nstat: nothing\n"
        self.assertEqual(tracking.listing(said), {"/system/etc/iot": {"type": "symlink", "mode": 0o777, "size": 20, "target": "/odm/etc/iot"}, "/odm/etc/a b": {"type": "file", "mode": 0o644, "size": 5, "target": None}})


if __name__ == "__main__":
    unittest.main()
