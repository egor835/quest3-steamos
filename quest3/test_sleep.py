import importlib.machinery
import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.dont_write_bytecode = True


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class SleepTest(unittest.TestCase):
    def test_both_screens_keep_their_power(self):
        loader = importlib.machinery.SourceFileLoader("sleep3", str(HERE.parent / "image" / "src" / "prof" / "q2sleep"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("sleep3", loader))
        loader.exec_module(module)
        program = next(value for value in vars(module).values() if isinstance(value, type) and hasattr(value, "panel_off"))
        for quest3 in (True, False):
            with tempfile.TemporaryDirectory() as root:
                (pathlib.Path(root) / "etc").mkdir()
                if quest3:
                    (pathlib.Path(root) / "etc/quest3").touch()
                part = program(root)
                with mock.patch.object(program, "drm_open", return_value=0), mock.patch.object(program, "crtc_off") as off, mock.patch.object(program, "log"), mock.patch("os.close"):
                    part.panel_off(155)
                self.assertEqual(off.called, not quest3)


def screens(hz=90, refuse=(), glow=False):
    source = (HERE.parent / "image/src/init/init").read_text(encoding="utf-8")
    start = source.index("    def set_hz(hz):")
    parts = [source[start:source.index("    save()\n    desk_blit(False)", start)]]
    start = source.index("    def blank_panel():")
    parts.append(source[start:source.index("    while True:   # never exit", start)])
    log, sent, lit, state = [], [], [], {"on": True, "mode": 1, "con": 9, "planes": 2}
    modes = [{"vrefresh": rate, "hdisplay": 4128, "vdisplay": 2208, "name": str(rate), "vtotal": 1} for rate in (72, 90)]

    def atomic(fd, request, flags):
        sent.append((request, flags))
        if flags & 0x100:
            return
        if len(sent) in refuse:
            raise OSError(22, "no")
        now = dict(state)
        for thing, values in request.items():
            for name, value in values:
                if name in ("ACTIVE", "MODE_ID"):
                    now["on" if name == "ACTIVE" else "mode"] = value
                elif thing == 7:
                    now["con"] = value
                elif name == "FB_ID":
                    now["planes"] = max(0, now["planes"] - 1) if not value else min(2, now["planes"] + 1)
        if (now["on"], now["mode"], now["con"]) != (state["on"], state["mode"], state["con"]) and not flags & 0x400:
            raise OSError(22, "needs a new mode")
        if bool(now["on"]) != bool(now["mode"]) or bool(now["on"]) != bool(now["con"]):
            raise OSError(22, "half a mode")
        state.update(now)
    plane = {name: (name,) for name in ("FB_ID", "CRTC_ID")}
    values = {"fd": 3, "crtc": 9, "con": {"id": 7, "modes": modes, "modes_raw": bytes(136)}, "W": 4128, "H": 2208, "fb": 50, "split": (1, 2), "vcl": None, "vr": None, "Q3": True,
              "pls": {1: {"props": plane}, 2: {"props": plane}}, "crtc_props": {"MODE_ID": ("MODE_ID",), "ACTIVE": ("ACTIVE",)},
              "switch_on": {9: [("MODE_ID", 1), ("ACTIVE", 1)], 7: [("CRTC_ID", 9)]}, "rate": {"start": 72, "now": hz}, "atomic": atomic, "light": lit.append, "P": log.append, "save": lambda: None,
              "pair_req": lambda pair, picture, w, h: {name: [("FB_ID", picture), ("CRTC_ID", 9)] for name in pair}, "off_req": lambda names, keep: {name: [("FB_ID", 0)] for name in names if name not in keep},
              "ctypes": __import__("ctypes"), "struct": __import__("struct"), "time": __import__("time"), "IOWR": lambda *_: 0, "ioctl": lambda fd, number, data: bytes(12) + b"\x05\0\0\0",
              "os": mock.Mock(path=mock.Mock(exists=lambda path: glow and path.endswith("/sleepglow")))}
    body = "def make():\n    blanked = False; pending = queued = onscreen = hz_req = None; vr = None\n" + "".join(parts) + "    return blank_panel, unblank_panel\n"
    exec(compile(body, "q2kmsd", "exec"), values)
    return (*values["make"](), state, sent, lit, log)


class ScreensTest(unittest.TestCase):
    def test_off_and_on_like_at_the_start(self):
        for hz in (72, 90):
            off, on, state, sent, lit, _ = screens(hz)
            for _ in range(3):
                self.assertTrue(off().startswith("OK"))
                self.assertEqual(state, {"on": 0, "mode": 0, "con": 0, "planes": 0})
                self.assertTrue(on().startswith("OK"))
                self.assertEqual(state, {"on": 1, "mode": 1 if hz == 72 else 5, "con": 9, "planes": 2})
                self.assertEqual(lit[-1], hz)

    def test_the_old_way_is_still_there(self):
        off, on, state, *_ = screens(glow=True)
        self.assertEqual(off(), "OK blanked")
        self.assertEqual((state["on"], state["planes"]), (True, 0))
        self.assertTrue(on().startswith("OK"))
        self.assertEqual(state["planes"], 2)

    def test_a_refusal_is_not_the_end(self):
        off, on, state, _, _, log = screens(refuse=(2,))
        self.assertEqual(off(), "OK blanked")
        self.assertTrue(state["on"])
        self.assertIn("stay on", log[-2])
        self.assertTrue(on().startswith("OK"))
        off, on, state, *_ = screens(refuse=(4,))
        off()
        self.assertTrue(on().startswith("ERR"))
        self.assertEqual(state["on"], 0)
        self.assertTrue(on().startswith("OK"))
        self.assertEqual(state["planes"], 2)

    def test_both_copies_are_the_same(self):
        source = (HERE.parent / "image/src/init/init").read_text(encoding="utf-8")
        start = source.index("Q2SLEEP_EOF'")
        inside = source[source.index("\n", start) + 1:source.index("\nQ2SLEEP_EOF\n", start) + 1]
        self.assertEqual(inside, (HERE.parent / "image/src/prof/q2sleep").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
