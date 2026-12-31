import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class BluetoothTest(unittest.TestCase):
    def test_address(self):
        text = (HERE / "steamos-bluetooth").read_text()
        part = text[text.index("ln -sf hpbtfw21"):text.index("touch $own/bluetooth.try")]
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            before = bytes(range(80)) + bytes([2, 0, 6, 0]) + bytes(8) + b"ABCDEF" + b"rest of the file" * 9
            (folder / "hpnv21.bin").write_bytes(before)
            (folder / "wlan_mac.bin").write_text("Intf0MacAddress=00037fa1b2c3\nEND\n")
            subprocess.run(["bash", "-ec", f"own={folder}; folder={folder}; say() {{ :; }}\n" + part], check=True)
            after = (folder / "htnv21.bin").read_bytes()
        self.assertEqual(after, before[:92] + bytes([0xc2, 0xb2, 0xa1, 0x7f, 0x03, 0x00]) + before[98:])

    def test_only_the_named_ports(self):
        for name in ("steamos-bluetooth", "steamos-power"):
            text = (HERE / name).read_text()
            subprocess.run(["bash", "-n", HERE / name], check=True)
            self.assertFalse(re.search(r"fw_update|force_update|/dev/(sd|block)|flash", text), name)
        self.assertEqual(set(re.findall(r"> \$supply/(\S+)", (HERE / "steamos-power").read_text())), {"usb/input_current_limit"})


if __name__ == "__main__":
    unittest.main()
