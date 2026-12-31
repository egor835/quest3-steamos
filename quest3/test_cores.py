import pathlib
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
        self.assertEqual(places, {7: set(range(2, 6))})

    def test_the_boot_script_has_the_same_program(self):
        init = (HERE.parent / "image" / "src" / "init" / "init").read_text()
        self.assertEqual(init.split("<<'Q2VRAFF'\n", 1)[1].split("\nQ2VRAFF\n", 1)[0] + "\n", PROGRAM.read_text())
        self.assertIn("[ ! -e /etc/quest3 ] || export STEAM_LAUNCH_WRAPPER_AFFINITY_LIST=0x3f", init)


if __name__ == "__main__":
    unittest.main()
