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


    def test_bt(self):
        fake = """#!/bin/bash
echo "$*" >> "$HOME/said"
[ "$1" = --timeout ] && shift 2
case "$1" in
  show) echo "Controller 00:11:22:33:44:55 quest3" ;;
  devices)
    [ $# -eq 1 ] || [ "$2" = Paired ] || { echo "Invalid argument $2"; exit 1; }
    [ "$2" = Paired ] && { [ ! -e "$HOME/paired" ] || echo "Device AA:BB:CC:DD:EE:02 My Pad"; exit; }
    printf 'Device AA:BB:CC:DD:EE:01 AA-BB-CC-DD-EE-01\\nDevice AA:BB:CC:DD:EE:02 My Pad\\nDevice AA:BB:CC:DD:EE:03 Head Phones 2\\n' ;;
  info) [ -e "$HOME/paired" ] && [ "$2" = AA:BB:CC:DD:EE:02 ] && printf '\\tPaired: yes\\n\\tConnected: yes\\n' ;;
  "") while read -r line; do echo "> $line" >> "$HOME/said"; [ "$line" != "pair AA:BB:CC:DD:EE:02" ] || touch "$HOME/paired"; [ "$line" != quit ] || exit 0; done ;;
esac
"""
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / "bluetoothctl").write_text(fake)
            (folder / "bluetoothctl").chmod(0o755)
            script = (HERE / "steamos-bt").read_text().replace("/run/", f"{folder}/").replace("/dev/kmsg", f"{folder}/log")

            def bt(typed, *words):
                return subprocess.run(["bash", "-c", script, "bt", *words], input=typed, capture_output=True, text=True, env={"HOME": str(folder), "PATH": f"{folder}:/usr/bin:/bin"}, timeout=60).stdout
            said = bt("r\n1\n")
            self.assertEqual(said.count("  1  My Pad\n  2  Head Phones 2\n"), 2, said)
            self.assertIn("(1 more do not say their name", said)
            self.assertIn("My Pad is connected.", said)
            words = (folder / "said").read_text()
            self.assertLess(words.index("> pair AA:BB:CC:DD:EE:02"), words.index("> trust AA:BB:CC:DD:EE:02"))
            self.assertNotIn("EE:03", words.replace("info AA:BB:CC:DD:EE:03", ""))
            self.assertEqual(bt("", "list"), "  My Pad (connected)\n")
            self.assertIn("My Pad is removed.", bt("1\n", "forget"))
            self.assertNotIn("Pairing", bt("\n"))

if __name__ == "__main__":
    unittest.main()
