import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class SpeedTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = pathlib.Path(self.temporary.name)
        for name, lowest, highest in (("policy0", 300000, 2000000), ("policy2", 500000, 3000000)):
            policy = self.folder / "cpufreq" / name
            (policy / "stats").mkdir(parents=True)
            for file, value in (("scaling_governor", "performance"), ("cpuinfo_min_freq", lowest), ("cpuinfo_max_freq", highest), ("scaling_min_freq", lowest)):
                (policy / file).write_text(f"{value}\n")
            (policy / "stats/time_in_state").write_text(f"{lowest} 100\n{highest} 100\n0 0\nN/A 08\n")

    def value(self, name):
        return (self.folder / "cpufreq" / name).read_text().strip()

    def run_part(self, script, begin, end, calls):
        text = (HERE / script).read_text()
        part = text[text.index(begin):text.index(end)]
        for old, new in (("/sys/devices/system/cpu/cpufreq", f"{self.folder}/cpufreq"), ("/var/lib/quest3/", f"{self.folder}/"), ("/tmp/q3svr/state", f"{self.folder}/state")):
            part = part.replace(old, new)
        done = subprocess.run(["bash", "-c", 'say() { echo "$*"; }\n' + part + calls], capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        return done.stdout

    def test_speeds(self):
        speeds = lambda calls: self.run_part("steamos-power", "cpufreq=", "before=\n", calls)
        said = speeds("speeds; speeds")
        self.assertEqual(said, "speed: policy0: performance -> schedutil, policy2: performance -> schedutil,\n")
        self.assertEqual(self.value("policy2/scaling_min_freq"), "500000")
        (self.folder / "state").write_text("running\n")
        self.assertEqual(speeds("speeds"), "")
        self.assertEqual([self.value("policy0/scaling_min_freq"), self.value("policy2/scaling_min_freq")], ["800000", "1200000"])
        (self.folder / "fullspeed").touch()
        speeds("speeds")
        self.assertEqual(self.value("policy0/scaling_governor"), "performance")

    def test_clocks(self):
        more = f"\nprintf '300000 400\\n2000000 100\\n' > {self.folder}/cpufreq/policy0/stats/time_in_state\nclocks"
        said = self.run_part("steamos-status", "declare -A ticks", "steamvr() {", "clocks" + more).splitlines()
        self.assertEqual(said[0], "average speed: cpu0 1150 of 2000 MHz (performance), cpu2 1750 of 3000 MHz (performance)")
        self.assertEqual(said[1], "average speed: cpu0 300 of 2000 MHz (performance)")


if __name__ == "__main__":
    unittest.main()
