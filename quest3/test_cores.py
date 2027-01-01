import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
PROGRAM = HERE.parent / "image" / "src" / "prof" / "q2vraffinity"


def load(quest3):
    space = {"__name__": "cores"}
    with mock.patch("os.path.exists", lambda name: quest3 and name == "/etc/quest3"):
        exec(PROGRAM.read_text(), space)
    return space


class CoresTest(unittest.TestCase):
    def test_only_cores_that_exist(self):
        program = load(True)
        for name in ("STEAM", "COMP", "WEB", "UI", "SMALL", "GAME", "FAST"):
            self.assertTrue(program[name] and set(program[name]) <= set(range(6)), name)
        self.assertEqual(set(program["GAME"]), set(range(6)))

    def test_quest2_is_unchanged(self):
        program = load(False)
        self.assertEqual([program[name] for name in ("STEAM", "COMP", "GAME", "FAST")], [range(0, 6), range(6, 8), range(2, 8), range(4, 8)])

    def test_the_busiest_threads(self):
        program, now, places = load(True), [0.0], {}
        cpu = {7: 0, 8: 0}
        files = {"7": {"cmdline": b"game.exe", "environ": b"SteamGameId=1533390\0"}}
        used = lambda *path: files["7"][path[-1]] if path[-1] in files["7"] else b"1 (x) S " + b" ".join(b"0" for _ in range(10)) + b" %d 0 0 0 0 0" % cpu[int(path[2])]

        def listed(path):
            return ["7", "8"] if path.endswith("/task") else ["7"]

        chooser = program["Places"]("/proc", put=lambda task, cores: places.__setitem__(task, set(cores)), get=lambda task: places.get(task, set(range(6))), nice=lambda *_: None, clock=lambda: now[0])
        chooser.rd = used
        with mock.patch("os.listdir", listed), mock.patch("os.path.exists", lambda name: False):
            for _ in range(5):
                chooser.step()
                now[0] += 5
                cpu[7] += 450
                cpu[8] += 10
        self.assertEqual(places, {7: {5}, 8: set(range(5))})

    def priorities(self, quest3, off=False):
        program, now, given = load(quest3), [0.0], {7: -2, 8: 0, 9: 0}
        cpu = dict.fromkeys(given, 0)
        words = {"7": {"cmdline": b"game.exe", "environ": b"SteamGameId=1533390\0"}, "9": {"cmdline": b"wineserver", "environ": b"SteamGameId=1533390\0"}}

        def read(*path):
            if path[-1] in ("cmdline", "environ"):
                return words[path[0]][path[-1]]
            return b"1 (x) S " + b" ".join(b"0" for _ in range(10)) + b" %d 0 0 0 0 %d" % (cpu[int(path[2])], given[int(path[2])])

        def listed(path):
            return {"/proc": ["7", "9"], "/proc/7/task": ["7", "8"], "/proc/9/task": ["9"]}[path]

        chooser = program["Places"]("/proc", put=lambda *_: None, get=lambda task: set(range(8)), nice=given.__setitem__, clock=lambda: now[0])
        chooser.rd = read
        with mock.patch("os.listdir", listed), mock.patch("os.path.exists", lambda name: off and name.endswith("nogamefirst")):
            for _ in range(6):
                chooser.step()
                now[0] += 5
                cpu[7] += 450
                cpu[8] += 200
                cpu[9] += 10
        return given

    def test_the_main_thread_goes_before_its_helpers(self):
        self.assertEqual(self.priorities(True), {7: -8, 8: -4, 9: -4})
        self.assertEqual(self.priorities(False), {7: -2, 8: -4, 9: -4})
        self.assertEqual(self.priorities(True, off=True), {7: -2, 8: 0, 9: 0})

    def machine(self, quest3=True):
        program, now = load(quest3), [0.0]
        cores = {1: set(range(6)), 7: set(range(6)), 8: set(range(6)), 20: set(range(2, 6)), 30: {0, 1, 2}, 31: {5}, 40: {1, 2, 3, 4}}
        tasks = {"1": ["1"], "7": ["7", "8"], "20": ["20"], "30": ["30"], "31": ["31"], "40": ["40"]}
        cpu, work, off = dict.fromkeys(cores, 0), {7: 450, 8: 10}, set()
        words = {"7": (b"game.exe", b"SteamGameId=1533390\0"), "20": (b"/opt/steamvr/vrcompositor", b"")}

        def read(*path):
            if path[-1] in ("cmdline", "environ"):
                return words.get(path[0], (b"", b""))[path[-1] == "environ"]
            return b"1 (x) S " + b" ".join(b"0" for _ in range(10)) + b" %d 0 0 0 0 0" % cpu.get(int(path[-2]), 0)

        chooser = program["Places"]("/proc", put=lambda task, wanted: cores.__setitem__(task, set(wanted)), get=lambda task: cores[task], nice=lambda *_: None, clock=lambda: now[0])
        chooser.rd = read
        program["say"] = lambda text: None

        def listed(path):
            if path == "/proc":
                return list(tasks)
            if path.split("/")[2] not in tasks:
                raise FileNotFoundError(path)
            return list(tasks[path.split("/")[2]])

        def steps(count):
            with mock.patch("os.listdir", listed), mock.patch("os.path.exists", lambda name: name in off):
                for _ in range(count):
                    chooser.step()
                    chooser.strays()
                    now[0] += 5
                    for task, more in work.items():
                        cpu[task] += more
        return cores, tasks, work, off, steps

    def test_the_main_thread_has_a_core_of_its_own(self):
        cores, tasks, work, off, steps = self.machine()
        before = {task: set(value) for task, value in cores.items()}
        steps(6)
        alone = {1: set(range(5)), 7: {5}, 8: set(range(5)), 20: {2, 3, 4}, 30: {0, 1, 2}, 31: {5}, 40: {1, 2, 3, 4}}
        self.assertEqual(cores, alone)
        steps(30)
        self.assertEqual(cores, alone)
        cores[9] = {5}
        tasks["7"].append("9")
        steps(1)
        self.assertEqual(cores.pop(9), set(range(5)))
        tasks["7"].remove("9")
        work[8] = 300
        steps(3)
        self.assertEqual((cores[7], cores[8]), ({5}, {2, 3, 4}))
        work[7] = work[8] = 0
        steps(3)
        self.assertEqual(cores, before)

    def test_the_core_is_free_again_after_the_game(self):
        for way in ("ended", "switched off"):
            cores, tasks, work, off, steps = self.machine()
            steps(6)
            self.assertEqual(cores[1], set(range(5)))
            if way == "ended":
                del tasks["7"]
            else:
                off.add("/var/lib/q2/noowncore")
            steps(3)
            self.assertEqual((cores[1], cores[20]), (set(range(6)), set(range(2, 6))), way)

    def test_no_core_is_kept_on_the_quest2(self):
        cores, tasks, work, off, steps = self.machine(False)
        cores[1], cores[7] = set(range(8)), set(range(8))
        steps(8)
        self.assertEqual((cores[1], cores[7]), (set(range(8)), set(range(4, 8))))

    def test_who_pushes_it_off(self):
        text = (HERE / "steamos-status").read_text(encoding="utf-8")
        part = next(line for line in text.splitlines() if line.startswith("pushers()"))
        switch = "  game-7 [003] d..2 1.0: sched_switch: prev_comm=game prev_pid=7 prev_prio=118 prev_state=%s ==> next_comm=%s next_pid=9 next_prio=116\n"
        trace = "# tracer: nop\n" + switch % ("R", "Job.Worker 1") * 2 + switch % ("R+", "dxvk-cs") + switch % ("S", "swapper/3")
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "part").write_bytes((part + "\npushers\n").encode())
            done = subprocess.run([shutil.which("bash"), "part"], input=trace.encode(), capture_output=True, cwd=folder)
        self.assertEqual(done.stderr, b"")
        self.assertEqual(done.stdout.decode().strip(), "3 times in 1 s, by 2 x Job.Worker 1, 1 x dxvk-cs")

    def test_the_boot_script_has_the_same_program(self):
        init = (HERE.parent / "image" / "src" / "init" / "init").read_text()
        self.assertEqual(init.split("<<'Q2VRAFF'\n", 1)[1].split("\nQ2VRAFF\n", 1)[0] + "\n", PROGRAM.read_text())
        self.assertIn("[ ! -e /etc/quest3 ] || export STEAM_LAUNCH_WRAPPER_AFFINITY_LIST=0x3f", init)


if __name__ == "__main__":
    unittest.main()
