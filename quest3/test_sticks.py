import importlib.machinery
import importlib.util
import json
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def program():
    loader = importlib.machinery.SourceFileLoader("sticks", str(HERE / "steamos-sticks"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("sticks", loader))
    loader.exec_module(module)
    return module


def picker(root):
    text = (HERE.parent / "image" / "src" / "init" / "init").read_text(encoding="utf-8")
    code = text.split("CTL=$(python3 - \"$SD\" <<'PYEOF' 2>/dev/null\n", 1)[1].split("\nPYEOF\n", 1)[0]
    for place in ("/opt/steamvr", "/home/steamos", "/var/lib/q2"):
        code = code.replace(f"'{place}/", f"'{root.as_posix()}{place}/")
    return code


class SticksTest(unittest.TestCase):
    def reader(self):
        text = (HERE.parent / "image" / "src" / "island" / "q2ctlinput.py").read_text()
        space = {"struct": struct, "log": lambda text: None, "cm": bytearray(4096), "seq": [0]}
        exec(text[text.index("BTN = ["):text.index("try:\n    st = os.open")], space)
        return space["Ctl"](1, 7, 0x9A011701)

    def squeeze(self, control, trigger, grip, touched=None, turned=True):
        raw = [round(4095 * (1 - value if turned else value)) for value in (trigger, grip)]
        if touched is not None:
            control.chunk(5, bytes([8 * touched]))
        control.chunk(3, (raw[0] | raw[1] << 12).to_bytes(3, "little"))
        return round(control.trig, 2), round(control.grip, 2)

    def test_triggers_held_at_the_first_reading(self):
        for first in ((0, 0), (1, 0), (0, 1), (1, 1), (0.6, 0.7)):
            for touched in (None, 0, 1):
                control = self.reader()
                self.assertEqual(self.squeeze(control, *first, touched), first)
                self.assertEqual(self.squeeze(control, 0, 0, 0), (0, 0), first)
                self.assertEqual(self.squeeze(control, 1, 0, 1), (1, 0))

    def test_a_glove_and_controllers_that_count_the_other_way(self):
        control = self.reader()
        for _ in range(300):
            self.squeeze(control, 0, 0, 0)
        for _ in range(150):
            self.assertEqual(self.squeeze(control, 1, 0, 0), (1, 0))
        other = self.reader()
        for _ in range(60):
            self.squeeze(other, 0, 0, 0, turned=False)
        self.assertEqual(self.squeeze(other, 0, 0, 0, turned=False), (0, 0))
        for _ in range(200):
            self.assertEqual(self.squeeze(other, 1, 0.5, 1, turned=False), (1, 0.5))

    def choose(self, source, game, table=None):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            profile = root / "opt/steamvr/drivers/frame_controller/resources/input/frame_controller_profile.json"
            profile.parent.mkdir(parents=True)
            stick = {"type": "joystick", "click": True, "touch": True}
            more = {"remapping": "translate.json"} if table else {}
            if table:
                (profile.parent / "translate.json").write_text(json.dumps(table))
            profile.write_text(json.dumps({**more, "controller_type": "frame_controller", "input_source": {source: stick, "/input/a": {"type": "button", "click": True}, "/pose/raw": {"type": "pose"}}}))
            settings = root / "home/steamos/.local/share/Steam/steamapps/common/Some Game/Some Game_Data/StreamingAssets/SteamVR/bindings_frame.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(game if isinstance(game, str) else json.dumps(game))
            result = subprocess.run([sys.executable, "-", str(root)], input=picker(root), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            made = root / "var/lib/q2/vr/q2hmd/resources/input/q2_frame_controller_profile.json"
            if table:
                self.assertEqual(json.loads((made.parent / "translate.json").read_text()), table)
            return result.stdout, json.loads(made.read_text())["input_source"]

    def game(self, path):
        return {"controller_type": "frame_controller", "bindings": {"/actions/main": {"sources": [{"path": f"/user/hand/right{path}", "mode": "joystick", "inputs": {"position": {"output": "/actions/main/in/turn"}}}]}}}

    def test_other_name(self):
        for source, wanted in (("/input/thumbstick", "/input/joystick"), ("/input/joystick", "/input/thumbstick")):
            text, inputs = self.choose(source, self.game(wanted))
            self.assertIn(wanted, inputs)
            for name in (source, wanted):
                self.assertIn(f"{name}/x=sx,{name}/y=sy", text.split("\nTYPE ")[1])
            self.assertIn("/actions/main/in/turn", text)

    def test_touch_settings(self):
        game = self.game("/input/joystick")
        game["controller_type"] = "oculus_touch"
        text, inputs = self.choose("/input/thumbstick", game)
        self.assertIn("/input/joystick/x=sx,/input/joystick/y=sy", text.split("\nTYPE ")[1])

    def test_translation(self):
        rule = {"from": "/user/hand/right/input/joystick", "to": "/user/hand/right/input/thumbstick"}
        table = {"to_controller_type": "frame_controller", "layouts": [{"from_controller_type": "oculus_touch", "autoremappings": [rule]}]}
        text, _ = self.choose("/input/thumbstick", self.game("/input/thumbstick"), table)
        self.assertIn("LOG profile: remapping = translate.json (found)", text)
        self.assertIn("LOG translation from oculus_touch: 1 rules; stick: {", text)
        self.assertIn("no translation", self.choose("/input/thumbstick", self.game("/input/thumbstick"))[0])

    def test_x_and_y_are_on_the_left_only(self):
        button = {"type": "button", "click": True, "touch": True}
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            profile = root / "opt/steamvr/drivers/frame_controller/resources/input/frame_controller_profile.json"
            profile.parent.mkdir(parents=True)
            sides = {"a": "right", "b": "right", "x": "right", "y": "right", "dpad_down": "left", "dpad_left": "left"}
            profile.write_text(json.dumps({"controller_type": "frame_controller", "input_source": {f"/input/{name}": {**button, "side": side} for name, side in sides.items()}}))
            result = subprocess.run([sys.executable, "-", str(root)], input=picker(root), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            parts = result.stdout.split("\nTYPE ")[1].split()[2].split(",")
            inputs = json.loads((root / "var/lib/q2/vr/q2hmd/resources/input/q2_frame_controller_profile.json").read_text())["input_source"]
        for part in ("/input/x/click=lac", "/input/x/touch=lat", "/input/y/click=lbc", "/input/y/touch=lbt", "/input/a/click=ac", "/input/dpad_down/click=ac", "/input/dpad_left/click=bc"):
            self.assertIn(part, parts)
        self.assertEqual([inputs[f"/input/{name}"].get("side") for name in ("x", "y", "a", "dpad_down")], [None, None, "right", "left"])
        driver = (HERE.parent / "image/src/hmd/driver_q2hmd.cpp").read_text(encoding="utf-8")
        self.assertIn("if (cd[0] == 'l') {\n\t\t\t\tif (slot) continue;", driver)

    def test_nothing_to_change(self):
        text, inputs = self.choose("/input/thumbstick", self.game("/input/thumbstick"))
        self.assertIn("/input/joystick", inputs)
        self.assertIn("unknown to the controllers: none", text)
        for broken in ("{", '{"controller_type": "frame_controller", "bindings": 5}', '["controller_type"]'):
            text, inputs = self.choose("/input/thumbstick", broken)
            self.assertIn("\nTYPE frame_controller", text)

    def test_pressed(self):
        sticks = program()
        data = bytearray(264)
        struct.pack_into("<d", data, 8 + 96, 3)
        struct.pack_into("<d", data, 8 + 128 + 96, 8)
        self.assertEqual(sticks.buttons(data), (3, 8))
        self.assertEqual(sticks.pressed([(0, 0), (1, 0), (2, 8)]), "left X Y; right Oculus")
        self.assertEqual(sticks.pressed([(0, 0)]), "left none; right none")

    def test_reach(self):
        sticks = program()
        data = bytearray(264)
        struct.pack_into("<16d", data, 8 + 128, 5, 1, 0, 0, 0, 0, 0, 0, 0.1, 0.2, -1.0, 0.5, 0, 0, 90, 0)
        self.assertEqual(sticks.sticks(data), [(0.0, 0.0), (-1.0, 0.5)])
        self.assertIn("right x -1.00 to 0.00, y 0.00 to 0.50", sticks.reach([sticks.sticks(bytes(264)), sticks.sticks(data)]))


if __name__ == "__main__":
    unittest.main()
