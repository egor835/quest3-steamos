import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = (HERE / "steamos-stream").read_text(encoding="utf-8")
BASH = next((path for path in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")) if path and pathlib.Path(path).is_file()), None)
CLIENT = '#!/bin/bash\nSCRIPT_DIR="$(pwd)"\ncd "${SCRIPT_DIR}"\n./vrlink "$@" &\n'


class Stream(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def hook(self):
        parts = [re.search(r"^hook=.*$", SCRIPT, re.M)[0], 'say() { echo "$*"; }', "client=client.sh", re.search(r"^hooked\(\) \{.*?^\}", SCRIPT, re.M | re.S)[0], "hooked"]
        return subprocess.run([BASH, "-c", "\n".join(parts)], cwd=self.folder, capture_output=True, text=True)

    @unittest.skipUnless(BASH, "needs bash")
    def test_the_client_is_changed_once(self):
        client = self.folder / "client.sh"
        client.write_text(CLIENT, newline="\n")
        for _ in range(2):
            done = self.hook()
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
            self.assertEqual(client.read_text(), CLIENT.replace('cd "${SCRIPT_DIR}"\n', 'cd "${SCRIPT_DIR}"\n[ ! -e /dev/quest3-decoder ] || . /opt/quest3/stream-env\n'))
        self.assertEqual([path.name for path in self.folder.iterdir()], ["client.sh"])

    @unittest.skipUnless(BASH, "needs bash")
    def test_an_unknown_client_stays_as_it_is(self):
        client = self.folder / "client.sh"
        client.write_text("#!/bin/bash\n./vrlink\n", newline="\n")
        done = self.hook()
        self.assertEqual((done.returncode, client.read_text()), (1, "#!/bin/bash\n./vrlink\n"))
        self.assertIn("another start script", done.stdout)
        client.unlink()
        self.assertIn("is not on this disk", self.hook().stdout)

    def test_a_crash_does_not_start_quest_os(self):
        driver = (HERE / "steamos-video").read_text(encoding="utf-8")
        self.assertLess(driver.index("echo 0 > /proc/sys/kernel/panic"), driver.index("insmod"))
        self.assertLess(driver.index("/proc/sys/kernel/panic)\" = 0"), driver.index("insmod"))
        for name in ("steamos-record", "steamos-stream"):
            text = (HERE / name).read_text(encoding="utf-8")
            self.assertNotIn("insmod", text)
            self.assertIn("video_driver && video_node", text)


if __name__ == "__main__":
    unittest.main()
