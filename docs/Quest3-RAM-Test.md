# Quest 3: the first RAM test

The smallest system that says whether our kernel runs on a Quest 3: kernel, 130 or so drivers, the light, USB, a report. No SteamOS, no picture on purpose, no access to the headset's storage.

## What is made where

| Step | Result |
| --- | --- |
| GitHub workflow `build-quest3-kernel` | Artifact `quest3-kernel`: `Image`, `modules.tar.gz`, `release.txt`, `SHA256SUMS`. Unpack it into `quest3/parts` |
| `python quest3\image.py` | `quest3/ram-test.img` |
| `python quest3\boot.py` | Checks headset and image, asks, starts it from RAM, saves the report in `quest3/logs` |

## What should happen

| Sign | Meaning |
| --- | --- |
| Blue light | The kernel runs and its drivers are loaded |
| Green light | USB runs too |
| Red light | No USB. Hold Power for 10 seconds |
| No light for a minute | The kernel did not get that far. Hold Power for 10 seconds |

The headset restarts into Quest OS 10 minutes after the start.

## What the report has to show

- `dmesg.txt`: how many drivers loaded, which did not
- `display.txt`: a connected display with the mode 4128x2208
- `cmdline.txt`: the panel's maker
- `regulators.txt` and `regulators-later.txt`: whether the panels' supply `display_panel_vsp_en` has a user, and whether it is still on after 35 seconds
- `heat.txt`, `power.txt`: temperatures and battery

## The commands that reach the headset

| Command | What it does |
| --- | --- |
| `adb reboot bootloader` | Restarts into the bootloader. Changes nothing |
| `fastboot getvar product`, `unlocked`, `max-download-size` | Reads |
| `fastboot boot quest3/ram-test.img` | Loads the image into memory and starts it. The bootloader may clear the slot's "unbootable" flag, see `Quest3-Gap.md` |

`quest3/boot.py` knows no other `fastboot` command than `getvar` and `boot`.
