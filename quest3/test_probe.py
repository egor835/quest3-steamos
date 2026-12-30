import contextlib
import io
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import probe

SERIAL = "2G0YTEST123"


class Headset:
    def __init__(self, device="eureka", state="device"):
        self.device, self.state, self.calls = device, state, []

    def __call__(self, program, *words, seconds=45):
        self.calls.append((program, *words))
        if words == ("devices",):
            state = self.state if program == "adb" else "fastboot"
            return f"List of devices attached\n{SERIAL}\t{state}\n"
        if words[-1] == "getprop ro.product.device":
            return self.device + "\n"
        return f"{words[-1]}: value {SERIAL} 02:aa:bb:cc:dd:ee\nfinished\n"


class ProbeTest(unittest.TestCase):
    def run_probe(self, headset):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(probe, "ask", headset), \
                mock.patch.object(probe, "locate", lambda name: name), mock.patch.object(sys, "argv", ["probe", "--out", folder]), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            probe.main()
            return said.getvalue(), (pathlib.Path(folder) / "report.txt").read_text(encoding="utf-8")

    def test_only_reading_commands(self):
        headset = Headset()
        self.run_probe(headset)
        self.assertEqual({call[3] for call in headset.calls if call[0] == "adb" and len(call) > 2}, {"shell", "pull"})
        self.assertEqual({call[3] for call in headset.calls if call[0] == "fastboot" and len(call) > 2}, {"getvar"})
        reading = {"cat", "echo", "tr", "uname", "dumpsys", "grep", "sort", "ls", "cut", "sha256sum", "df"}
        for _, line in probe.SHELL:
            bare = re.sub(r"'[^']*'", "''", line)
            self.assertNotIn(">", bare)
            self.assertLessEqual({part.split()[0] for part in re.split(r"[;|]", bare)}, reading, line)

    def test_nothing_private_is_saved(self):
        _, text = self.run_probe(Headset())
        self.assertNotIn(SERIAL, text)
        self.assertNotIn("02:aa:bb", text)
        self.assertIn("ro.build.version.incremental", text)
        self.assertIn("max-download-size", text)

    def test_another_headset_is_left_alone(self):
        headset = Headset("panther")
        said, text = self.run_probe(headset)
        self.assertIn("not a Quest 3", said)
        self.assertNotIn("## Board", text)
        self.assertEqual(sum(call[0] == "adb" and "shell" in call for call in headset.calls), 1)

    def test_unauthorized(self):
        said, _ = self.run_probe(Headset(state="unauthorized"))
        self.assertIn("accept the prompt", said)


if __name__ == "__main__":
    unittest.main()
