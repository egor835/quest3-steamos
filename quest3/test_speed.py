import pathlib
import subprocess
import sys
import tempfile
import time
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
        for old, new in (("/sys/devices/system/cpu/cpufreq", f"{self.folder}/cpufreq"), ("/var/lib/quest3/", f"{self.folder}/"), ("/tmp/q3svr/state", f"{self.folder}/state"), ("/run/q3sgame", f"{self.folder}/game"), ("/sys/class/thermal", f"{self.folder}/thermal")):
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

    def test_giveback(self):
        vm = self.folder / "vm"
        vm.mkdir()
        (vm / "vfs_cache_pressure").write_text("100\n")
        (vm / "drop_caches").write_text("0\n")
        (self.folder / "state").write_text("running\n")

        def meminfo(held, left):
            (self.folder / "meminfo").write_text(f"MemAvailable: {left * 1024} kB\nKReclaimable: {(held + 50) * 1024} kB\nSReclaimable: {50 * 1024} kB\n")

        calls = f"meminfo={self.folder}/meminfo\nvm={vm}\ngiveback\n"
        run = lambda: self.run_part("steamos-power", "meminfo=", "declare -A floors", calls)
        for held, left in ((95, 100), (300, 2000)):
            meminfo(held, left)
            self.assertEqual(run(), "")
        self.assertEqual((vm / "drop_caches").read_text(), "0\n")
        meminfo(300, 150)
        self.assertEqual(run(), "memory: the drivers held 300 MB ready, now 300 MB, for programs 150 MB, now 150 MB\n")
        self.assertEqual((vm / "drop_caches").read_text(), "2\n")
        self.assertEqual((vm / "vfs_cache_pressure").read_text(), "100\n")
        (vm / "drop_caches").write_text("0\n")
        (self.folder / "state").write_text("stopped\n")
        self.assertEqual(run(), "")
        (self.folder / "state").write_text("running\n")
        (self.folder / "keepstores").touch()
        self.assertEqual(run(), "")
        self.assertEqual((vm / "drop_caches").read_text(), "0\n")

    def test_desktop_rests(self):
        text = (HERE.parent / "image/src/init/init").read_text()
        program = text[text.index("q2gpuwarp <<'Q2GW_EOF'\n") + len("q2gpuwarp <<'Q2GW_EOF'\n"):]
        program = program[:program.index("\nQ2GW_EOF")]
        compile(program, "q2gpuwarp", "exec")
        part = program[program.index("libc = "):program.index("libc.mmap.restype")]
        for old, new in (("/dev/shm/q2vr.active", self.folder / "active"), ("/var/lib/q2/", f"{self.folder}/"), ("/sys/class/kgsl/kgsl-3d0/min_clock_mhz", self.folder / "clock")):
            part = part.replace(old, str(new))
        shared = self.folder / "shared"
        begin = f"import ctypes as C, os, time\nQ3 = True\nSHM = {str(shared)!r}\ndef log(m): print(m, flush=True)\n"
        shared.write_bytes(b"x" * (4 << 20))
        sleeper = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (sleeper.kill(), sleeper.wait()))
        (self.folder / "active").write_text(f"{sleeper.pid}\n")
        desktop = subprocess.Popen([sys.executable, "-c", begin + part + "print('goes on')"], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (desktop.kill(), desktop.wait(), desktop.stdout.close()))
        self.assertIn("gave its memory back", desktop.stdout.readline())
        time.sleep(0.6)
        self.assertIsNone(desktop.poll())
        self.assertEqual(shared.stat().st_size, 4 << 20)
        self.assertLess(shared.stat().st_blocks * 512, 64 << 10)
        (self.folder / "active").unlink()
        self.assertIn("released the panel", desktop.stdout.readline())
        self.assertEqual(desktop.stdout.readline(), "goes on\n")
        self.assertEqual(subprocess.run([sys.executable, "-c", begin + part], capture_output=True, text=True).stdout, "")

    def graphics(self, heat, playing=True, busy=30, rounds=2, state="running"):
        kgsl, zone = self.folder / "kgsl", self.folder / "thermal/thermal_zone0"
        for folder in (kgsl, zone):
            folder.mkdir(parents=True, exist_ok=True)
        if not (kgsl / "min_pwrlevel").exists():
            (kgsl / "min_pwrlevel").write_text("9\n")
        (kgsl / "gpu_available_frequencies").write_text("690000000 640000000 599000000 545000000 492000000 456000000 421000000 350000000 317000000 285000000 \n")
        (kgsl / "gpu_busy_percentage").write_text(f"{busy} %\n")
        (zone / "type").write_text("gpuss-0\n")
        (zone / "temp").write_text(f"{heat}\n")
        (self.folder / "state").write_text(f"{state}\n")
        (self.folder / "game").write_text("1533390" if playing else "")
        text = (HERE / "steamos-power").read_text()
        part = text[text.index("heat() {"):text.index("speeds() {")] + text[text.index("kgsl="):text.index("memory() {")]
        for old, new in (("/sys/class/kgsl/kgsl-3d0", kgsl), ("/sys/class/thermal", self.folder / "thermal"), ("/tmp/q3svr/state", self.folder / "state"), ("/run/q3sgame", self.folder / "game"), ("/var/lib/quest3/", f"{self.folder}/")):
            part = part.replace(old, str(new))
        done = subprocess.run(["bash", "-c", 'say() { echo "$*"; }\n' + part + "lowest=9\n" + "graphics\n" * rounds], capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        self.assertEqual(done.stdout.count("\n"), 2 if busy >= 45 and rounds > 2 and heat < 87000 else 1)
        return (kgsl / "min_pwrlevel").read_text().strip()

    def test_graphics(self):
        self.assertEqual(self.graphics(70000), "3")
        self.assertEqual(self.graphics(91000), "9")
        self.assertEqual(self.graphics(70000), "3")
        self.assertEqual(self.graphics(70000, False), "3")
        self.assertEqual(self.graphics(70000, False, busy=85, rounds=4), "0")
        self.assertEqual(self.graphics(70000, False, state="stopped"), "9")
        self.assertEqual(self.graphics(70000, busy=55, rounds=2), "3")
        self.assertEqual(self.graphics(70000, busy=55, rounds=4), "0")
        self.assertEqual(self.graphics(70000, busy=38, rounds=9), "3")
        self.assertEqual(self.graphics(81000, busy=55, rounds=9), "0")
        self.assertEqual(self.graphics(88000, busy=55, rounds=9), "3")
        (self.folder / "slowgraphics").touch()
        self.assertEqual(self.graphics(70000), "9")

    def test_graphics_shares(self):
        kgsl = self.folder / "kgsl"
        kgsl.mkdir()
        for name, text in (("gpu_available_frequencies", "690000000 545000000 285000000 "), ("gpu_clock_stats", "0 100 300 "), ("max_pwrlevel", "0"), ("min_pwrlevel", "2"), ("thermal_pwrlevel", "0"), ("gpu_busy_percentage", "40 %"), ("temp", "60000")):
            (kgsl / name).write_text(text + "\n")
        text = (HERE / "steamos-status").read_text()
        part = text[text.index("paint=\n"):text.index("declare -A ticks")].replace("/sys/class/kgsl/kgsl-3d0", str(kgsl))
        done = subprocess.run(["bash", "-c", f'say() {{ echo "$*"; }}\n{part}paints; echo "900 200 300" > {kgsl}/gpu_clock_stats; paints'], capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        self.assertEqual([line.split(", levels")[0] for line in done.stdout.splitlines()], ["graphics chip: 545 MHz 25 %, 285 MHz 75 %", "graphics chip: 690 MHz 90 %, 545 MHz 10 %"])

    def test_main_thread(self):
        text = (HERE / "steamos-status").read_text()
        part = text[text.index("worker() {"):text.index("declare -A ticks")].replace("sleep 4", "sleep 1").replace("/opt/quest3/translator", f"{sys.executable} {HERE / 'steamos-translator'}").replace("/proc/$task/environ", str(self.folder / "environ"))
        (self.folder / "environ").write_bytes(b"FEX_TSOENABLED=1\0PASSWORD=secret\0")
        game = self.folder / "a game.exe"
        game.write_text("import time\nend = time.time() + 20\nwhile time.time() < end: pass\n")
        process = subprocess.Popen([sys.executable, game])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        helpers = 'say() { echo "$*"; }\nlines() { cat; }\ndeclare -A shown\n'
        done = subprocess.run(["bash", "-c", helpers + part + "sleep 0.5; worker"], capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        self.assertRegex(done.stdout, r"main thread in 4 s: own code [1-9]\d+ ms, kernel \d+ ms")
        self.assertIn("FEX_TSOENABLED=1", done.stdout)
        self.assertIn("no numbers from the translator", done.stdout)
        self.assertNotIn("secret", done.stdout)

    def test_clocks(self):
        more = f"\nprintf '300000 400\\n2000000 100\\n' > {self.folder}/cpufreq/policy0/stats/time_in_state\nclocks"
        said = self.run_part("steamos-status", "declare -A ticks", "steamvr() {", "clocks" + more).splitlines()
        self.assertEqual(said[0], "average speed: cpu0 1150 of 2000 MHz (performance), cpu2 1750 of 3000 MHz (performance)")
        self.assertEqual(said[1], "average speed: cpu0 300 of 2000 MHz (performance)")


if __name__ == "__main__":
    unittest.main()
