import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import steamos
import tracking

BASH = next((path for path in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")) if path and pathlib.Path(path).is_file()), None)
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
        put("odm/etc/vintf/manifest.xml", b"<manifest><hal><name>vendor.oculus.hardware.sensors</name>ICameraProvider</hal><hal>\n<name>vendor.oculus.hardware.hotplug</name></hal></manifest>")
        put("system/etc/vintf/manifest/suspend.xml", b"<manifest><hal><name>android.system.suspend</name>ISystemSuspend</hal></manifest>")
        put("system/etc/vintf/manifest/keystore.xml", b"<manifest><hal><name>android.system.keystore2</name></hal></manifest>")
        put("system_ext/etc/vintf/manifest/memorybroker_manifest.xml", b"<manifest><hal><name>horizonos.perception.memory</name>IMemoryBrokerService</hal></manifest>")
        base = tracking.port()
        put("system_ext/lib64/libripcclient.oculus.so", library() + base["WAIT"])
        put("vendor/firmware/cdsp.mdt", b"m")
        put("vendor/firmware/evass.mbn", b"e")
        put("vendor/firmware/syncboss.bin", b"never")
        put("vendor/firmware/cdspr.jsn", b"j")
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
                                  "files/system/etc/vintf/manifest/suspend.xml", "files/system_ext/etc/vintf/manifest/memorybroker_manifest.xml",
                                  "files/system_ext/lib64/libripcclient.oculus.so", "firmware/cdsp.mdt", "firmware/evass.mbn", "firmware/cdspr.jsn",
                                  "persist/calibration/imu_calibration.json", "persist/calibration/online/online_calibration.json", "persist/IPD_MIN"})
        found = json.loads((folder / "out/inventory.json").read_text())
        self.assertEqual(found["files"]["/system/lib64/libc.so"]["target"], "/apex/com.android.runtime/lib64/bionic/libc.so")
        self.assertIn("/system/lib64/libc.so", found["taken"])
        self.assertIn("libsyncboss.so not found", (folder / "out/report.txt").read_text())
        self.assertNotIn("SERIAL", said.getvalue() + (folder / "out/report.txt").read_text())
        for line in pathlib.Path(str(root) + ".said").read_text().splitlines():
            self.assertTrue(re.match(r"devices$|-s SERIAL (shell (getprop |find |stat |ls /vendor/firmware$|cd /mnt/vendor/persist && find )|exec-out cat )", line), line)
            self.assertNotRegex(line.replace("2>/dev/null", ""), r">|\brm\b|\bmv\b|\bdd\b|push|setprop")

        own = folder / "opt"
        (own / "firmware").mkdir(parents=True)
        (own / "firmware/wifi.bin").write_text("stays")
        code = (HERE / "steamos-receive").read_text().replace('"/opt/q3s"', repr(str(own))).replace("os.sync()", "")
        receiver = {"__name__": "receiver"}
        exec(compile(code, "steamos-receive", "exec"), receiver)

        sounds = folder / "sounds"

        def deliver():
            with mock.patch.object(tracking, "TARGET", folder / "out"), mock.patch.object(tracking, "SOUND", sounds), mock.patch.object(tracking, "PLAYER", folder / "player"), contextlib.redirect_stdout(io.StringIO()):
                archive, version = tracking.archive()
                self.assertTrue(archive, version)
                pc, headset = socket.socketpair()
                worker = threading.Thread(target=steamos.send, args=(pc, archive, version))
                worker.start()
                with headset:
                    said = receiver["receive"](headset)
                worker.join(10)
                return said
        self.assertIn("received", deliver())
        self.assertEqual(deliver(), "already there")
        meta = own / "meta"
        self.assertEqual({path.name for path in own.iterdir()}, {"meta", "persist", "firmware", "tracking.version"})
        self.assertEqual((own / "firmware/wifi.bin").read_text(), "stays")
        self.assertEqual({path.name for path in (own / "firmware").iterdir()}, {"wifi.bin", "cdsp.mdt", "evass.mbn", "cdspr.jsn"})
        self.assertEqual((meta / "system/lib64/libc.so").resolve(), (meta / "apex/com.android.runtime/lib64/bionic/libc.so").resolve())
        self.assertEqual((meta / "q2/tracklib/libripcsystem.so").resolve(), (meta / "system_ext/lib64/libripcclient.oculus.so").resolve())
        for path in meta.rglob("*"):
            self.assertFalse(path.is_symlink() and path.readlink().is_absolute(), path)
        self.assertIn(base["SHORT"], (meta / "system_ext/lib64/libripcclient.oculus.so").read_bytes())
        self.assertNotIn(b"hotplug", (meta / "odm/etc/vintf/manifest.xml").read_bytes())
        self.assertFalse((meta / "system/etc/vintf/manifest/keystore.xml").exists())
        self.assertTrue(os.access(meta / "island-inner.sh", os.X_OK) and os.access(meta / "q2/q2islandhost", os.X_OK))
        self.assertIn("TRACKER=/q2/tracklib:/system/lib64", (meta / "q2/paths").read_text())
        self.assertTrue((own / "persist/calibration/imu_calibration.json").exists() and (own / "persist/IPD_MIN").exists())
        (own / "tracking.version").write_text("other")
        self.assertIn("received", deliver())
        self.assertFalse((own / "android").exists())
        (folder / "player").write_bytes(b"play")
        for path in ("files/vendor/lib64/libagm.so", "firmware/adsp.mdt", "firmware/battmgr.jsn"):
            (sounds / path).parent.mkdir(parents=True, exist_ok=True)
            (sounds / path).write_bytes(b"s")
        file, link = {"type": "file", "mode": 0o644, "size": 1, "target": None}, {"type": "symlink", "mode": 0o777, "size": 1, "target": "/vendor/lib64/libagm.so"}
        (sounds / "inventory.json").write_text(json.dumps({"files": {"/vendor/lib64/libagm.so": file, "/system/lib64/libagm.so": link}, "taken": ["/vendor/lib64/libagm.so", "/system/lib64/libagm.so"]}))
        self.assertIn("received", deliver())
        self.assertEqual(deliver(), "already there")
        self.assertEqual((own / "android/system/lib64/libagm.so").read_bytes(), b"s")
        self.assertTrue(os.access(own / "android/vendor/bin/q3sound", os.X_OK) and (own / "firmware/adsp.mdt").exists() and (own / "firmware/wifi.bin").exists())
        put_back = folder / "out/firmware/syncboss.bin"
        put_back.write_text("never")
        with mock.patch.object(tracking, "TARGET", folder / "out"), contextlib.redirect_stdout(io.StringIO()):
            self.assertRaisesRegex(ValueError, "must not be sent", tracking.archive)

    def test_how_the_headset_lists_files(self):
        said = "lrwxrwxrwx|777|20|`/system/etc/iot' -> `/odm/etc/iot'\n-rw-r--r--|644|5|/odm/etc/a b\nstat: nothing\n"
        self.assertEqual(tracking.listing(said), {"/system/etc/iot": {"type": "symlink", "mode": 0o777, "size": 20, "target": "/odm/etc/iot"}, "/odm/etc/a b": {"type": "file", "mode": 0o644, "size": 5, "target": None}})



@unittest.skipUnless(BASH, "needs bash")
class SensorTest(unittest.TestCase):
    def test_the_wear_sensor_does_not_stop_the_tracker(self):
        script = (HERE.parent / "quest3s" / "island-inner.sh").read_text(encoding="utf-8")
        check = next(line for line in script.splitlines() if "somebody uses the SyncBoss" in line)
        with tempfile.TemporaryDirectory() as folder:
            dev = pathlib.Path(folder) / "dev"
            dev.mkdir()
            for name in ("syncboss0", "syncboss_stream0", "syncboss_control0", "syncboss_powerstate0"):
                (dev / name).touch()
            for used, stops in (("syncboss_powerstate0", False), ("syncboss0", True), ("syncboss_stream0", True)):
                text = f'O=.; abort() {{ echo stopped; }}; fuser() {{ shift; for f in "$@"; do [ "${{f##*/}}" != {used} ] || return 0; done; return 1; }}\n' + check.replace("/dev/", "dev/")
                done = subprocess.run([BASH, "-c", text], cwd=folder, capture_output=True, text=True)
                self.assertEqual(done.stdout.strip() == "stopped", stops, (used, done.stdout, done.stderr))


if __name__ == "__main__":
    unittest.main()
