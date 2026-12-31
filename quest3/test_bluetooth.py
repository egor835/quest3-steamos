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
[ "$1" = --timeout ] && shift 2
[ "$1" = --agent ] && shift 2
echo "$*" >> "$HOME/said"
case "$1" in
  show) echo "Controller 00:11:22:33:44:55 quest3" ;;
  scan) echo $$ > "$HOME/scan"; exec sleep 60 ;;
  devices)
    [ $# -eq 1 ] || { echo "Invalid argument $2"; exit 1; }
    printf 'Device AA:BB:CC:DD:EE:01 AA-BB-CC-DD-EE-01\\nDevice 7B:BB:CC:DD:EE:09 My Pad\\nDevice AA:BB:CC:DD:EE:02 My Pad\\nDevice AA:BB:CC:DD:EE:03 Head Phones 2\\n' ;;
  info)
    cat > /dev/null
    case "$2" in 7B*) echo "Device $2 (random)" ;; *) echo "Device $2 (public)"; printf '\\tClass: 0x00240404\\n' ;; esac
    [ "$2" = AA:BB:CC:DD:EE:02 ] || exit 0
    [ ! -e "$HOME/paired" ] || printf '\\tPaired: yes\\n'
    [ ! -e "$HOME/trusted" ] || printf '\\tTrusted: yes\\n'
    [ ! -e "$HOME/connected" ] || printf '\\tConnected: yes\\n' ;;
  pair) kill -0 "$(cat "$HOME/scan")" 2>/dev/null && [ "$2" = AA:BB:CC:DD:EE:02 ] && touch "$HOME/paired" || { echo "Device $2 not available"; exit 1; } ;;
  connect) [ -e "$HOME/paired" ] && [ ! -e "$HOME/stale" ] && touch "$HOME/connected" || { echo "Failed to connect"; exit 1; } ;;
  remove) rm -f "$HOME/trusted" "$HOME/paired" "$HOME/connected" "$HOME/stale" ;;
esac
"""
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / "bluetoothctl").write_text(fake)
            (folder / "bluetoothctl").chmod(0o755)
            script = (HERE / "steamos-bt").read_text().replace("/run/", f"{folder}/").replace("/dev/kmsg", f"{folder}/log").replace("sleep 15", "sleep 1")

            def bt(typed, *words):
                return subprocess.run(["bash", "-c", script, "bt", *words], input=typed, capture_output=True, text=True, env={"HOME": str(folder), "PATH": f"{folder}:/usr/bin:/bin"}, timeout=60).stdout
            said = bt("r\n2\n")
            self.assertEqual(said.count("  1  Head Phones 2\n  2  My Pad\n"), 2, said)
            self.assertNotIn("  3  ", said)
            self.assertIn("(1 more do not say their name", said)
            self.assertIn("My Pad is connected.", said)
            words = (folder / "said").read_text().splitlines()
            self.assertEqual([word for word in words if word.split()[0] in ("pair", "trust", "connect", "remove")],
                             [f"{word} AA:BB:CC:DD:EE:02" for word in ("pair", "trust", "connect")])
            self.assertFalse(pathlib.Path(f"/proc/{(folder / 'scan').read_text().strip()}").exists())
            self.assertEqual(bt("", "list"), "  My Pad (connected)\n")

            (folder / "connected").unlink()
            (folder / "stale").touch()
            self.assertNotIn("is connected", bt("2\n\n"))
            self.assertTrue((folder / "paired").exists())
            self.assertIn("My Pad is connected.", bt("2\ny\n"))
            self.assertIn("My Pad is removed.", bt("1\n", "forget"))
            self.assertNotIn("Pairing", bt("\n"))
            self.assertIn("Nothing is paired.", bt("", "forget"))
            (folder / "trusted").touch()
            self.assertIn("My Pad (known, but its key is missing", bt("", "list"))
            self.assertIn("My Pad is removed.", bt("1\n", "forget"))

    def test_steps(self):
        text = (HERE / "steamos-bluetooth").read_text()
        part = text[text.index("steps() {"):text.index("[ ! -e $own/nobluetooth ]")]
        said = subprocess.run(["bash", "-c", 'say() { echo "$*"; }\n' + part + "steps"], capture_output=True, text=True, input="""Bluetooth monitor ver 5.79
< HCI Command: Create Connection (0x01|0x0005) plen 13     #1 [hci0] 1.0
        Address: AA:BB:CC:DD:EE:02 (Someone)
> HCI Event: Connect Complete (0x03) plen 11     #2 [hci0] 1.1
        Status: Success (0x00)
> HCI Event: Auth Complete (0x06) plen 3     #3 [hci0] 1.2
        Status: PIN or Key Missing (0x06)
> HCI Event: LE Meta Event (0x3e) plen 40     #4 [hci0] 1.3
      LE Extended Advertising Report (0x0d)
      LE Enhanced Connection Complete (0x0a)
> ACL Data RX: Handle 3 flags 0x02 dlen 12     #5 [hci0] 1.4
""").stdout
        self.assertEqual(said.count("step "), 5, said)
        self.assertIn("PIN or Key Missing", said)
        self.assertNotIn("AA:BB", said)


if __name__ == "__main__":
    unittest.main()
