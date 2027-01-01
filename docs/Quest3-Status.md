# Quest 3: status, commands, what to do when it fails

Updated 2026-12-30.

## Bring-up status

| Part | State |
| --- | --- |
| Kernel, drivers, USB | Works (test 1) |
| Display, both panels, 90 Hz | Works (test 2) |
| Lenses | Works (tests 3 and 4) |
| Graphics chip | Works (test 5) |
| SteamOS 0.5.12 starts | Works (test 6) |
| SteamOS's desktop | Works (test 7) |
| Mouse and keyboard through the PC | Works (test 7) |
| Wi-Fi, Steam on the desktop | Works (test 8) |
| Sound from the speakers | Works. Up to 40 % in peaks with the average power held at the old limit (test 41). Headphone socket and microphones work (test 43) |
| Charging with what the PC gives | Works, 500 mA (test 19). SteamVR takes more than that |
| Bluetooth | Headphones paired and played (test 22), SteamOS stopped once when they were connected again after a restart (test 23), not in test 24. In Steam's settings only while SteamVR runs, `bt` in the terminal always |
| Recentering, floor | Work (test 23) |
| Lost cable | SteamOS waits up to 5 minutes and goes on (test 27) |
| Windows games | Gorilla Tag runs online with the right picture (test 29), below 90 pictures a second. Sound and sticks work (tests 29 and 31). It makes 30 to 46 pictures a second, SteamVR fills in the rest. The game's main thread is the limit, not the graphics chip (test 32). Head tracking keeps its memory while a game loads (test 34). Beat Saber runs with the right picture, at 45 to 64 pictures a second. 72 Hz for the screens is to be tested (test 40). No microphone yet, others do not hear you |
| Installer for Windows | Works from the repository (test 19), the single program was not tried with a headset yet |
| SteamVR's picture, without head tracking | Works at 90 Hz (test 11). Lenses, edges and colours not judged yet |
| Head tracking, tracking cameras | Works (test 17) |
| Controllers, lasers | Work (test 18) |
| Steam's pictures | Complete in test 15, no errors in that run |
| Backup of Quest OS from the installer | Written, tried on a made-up headset only (test 47) |
| SteamOS on the headset's own storage | After the backup works |

The tests are described in [Quest3-RAM-Test.md](Quest3-RAM-Test.md), the differences to the Quest 3S in [Quest3-Gap.md](Quest3-Gap.md).

## With the installer

`python quest3\installer.py` (needs `python -m pip install pillow zstandard`), or `Quest3-SteamOS.exe` from the workflow `build-quest3-installer`. It does the steps below by itself, shows what is missing, and starts SteamOS from memory after a question. It cannot write to the headset.

**Back up Quest OS** in the same window starts `quest3/backup.img` from memory and copies every partition to `quest3/backups/quest-os-<date>` on the PC: Quest OS, apps, data. It only reads. Empty parts are skipped, the rest is packed, each piece has a checksum, and the whole backup is read again at the end. `python quest3\\backup.py --check` compares it again later. Not tried on a headset yet (test 47).

What the backup can bring back, once the installer can write it: Quest OS always, because SteamOS does not touch the partition it is in (`super`). Apps and data as long as Quest OS has not started in between: it makes a new key for an empty headset, and the old data cannot be read with that.

## Build and start by hand, from RAM

| Step | Command |
| --- | --- |
| Kernel | GitHub workflow `build-quest3-kernel`, unpack its artifact into `quest3/parts` |
| Mesa | GitHub workflow `build-mesa-gl` with `4e1e46921e19f071437d67caaeaa0aa91da8a536`, put `q2gl.tar.gz` into `quest3/parts` |
| Graphics and Wi-Fi firmware, from the headset in Quest OS | `python quest3\firmware.py` |
| Meta's tracking files, from the headset in Quest OS | `python quest3\tracking.py` |
| Sound files, from the headset in Quest OS | `python quest3\sound.py` |
| Image | `python quest3\image.py --steamos` |
| Into the bootloader | `adb reboot bootloader` |
| Start | `python quest3\steamos.py`. It runs `fastboot boot quest3\steamos.img` after you type `yes` |
| Stop | `off` in SteamOS's terminal. If that does not work: Ctrl+C in that window, or hold Power for 10 seconds. The headset starts Quest OS again |

## When it fails

| What you see | Where to look |
| --- | --- |
| No blue light within a minute | The kernel did not start. Hold Power for 10 seconds |
| Red light | No USB. Another cable or port |
| "Waiting for SteamOS's disk" stays | `steamos.py` does not reach the headset: is the window open, does Windows show a new network link? |
| "SteamOS's disk cannot be changed" | Lines with `btrfstune` in `kernel.log` |
| "SteamOS did not start" | The line below it, and `q3s-init: ERROR` in `kernel.log` |
| The cross stays and no desktop comes | `q3s-desk` and `q3s-kms` in `kernel.log` |
| Black, light still green | `q3s-display` and `q3s-gpuwarp` in `kernel.log`, and the part after `quest3-status: ==` |
| No Wi-Fi | `quest3-wifi`, `cnss` and `wlan` in `kernel.log` |
| No Steam | `q3s-steam` in `kernel.log` |
| The picture does not follow the head | `quest3-tracking` in `kernel.log`. Off: `touch /var/lib/quest3/notracking` in SteamOS |
| The world moves when the head turns | `vr steady 1`, `2` or `off` (tests 41 and 42), then `vr ahead`, see tests 16 and 17 |
| No Bluetooth | `quest3-bluetooth` in `kernel.log`. Off: `touch /var/lib/quest3/nobluetooth` in SteamOS |
| The battery drains fast | `quest3-power` in `kernel.log` |
| No sound | `quest3-sound` in `kernel.log`. Off: `touch /var/lib/quest3/nosound` in SteamOS |
| No SteamVR | `q3s-vr` in `kernel.log`, and the part after `quest3-status: == vrserver` |
| It restarts by itself | After 2 hours on purpose, or the cable or the PC was gone for 90 seconds |

`quest3/logs/steamos-<date>/kernel.log` has everything the headset wrote, up to the moment it stopped.

## Release flash (DO NOT RUN NOW)

**Forbidden until the owner writes exactly `flash it to the quest for release`.** No tool in `quest3/` can flash: `boot.py` only knows `getvar` and `boot`, and the images contain no storage driver.

There is also nothing to flash yet. Today's image needs the PC for SteamOS's disk, so a headset that starts it by itself would wait for the PC for ever.

The owner flashes, with a button in the installer, and never anybody else. What has to exist first, in this order:

1. The backup of everything, made by the installer and read again (test 47). It is the way back, and it is **not made yet**. It also answers what is still open: how large `boot_a` is, whether our kernel reads this storage, whether `boot_a` is Meta's own.
2. An image that finds SteamOS on the headset. Making room for it erases Quest OS's apps and data.
3. The installer's page that writes: only with a whole backup of this headset on the PC, only `userdata` and the active `boot`, everything else locked, and a button for the way back that is tried first.

The commands would then be, with the headset in its bootloader and slot `a` active:

```
fastboot getvar current-slot
fastboot flash boot_a quest3\release.img
fastboot reboot
```

And the way back:

```
fastboot flash boot_a stock\boot.img
fastboot reboot
```

On the Quest 3S `fastboot flash` takes away the slot's mark that it has started successfully, and the bootloader then gives up the slot after 7 starts (`Quest3S-Drivers.md`, "SteamOS without a PC"). The base therefore writes the partition from SteamOS. Whether the Quest 3 does the same has to be checked before any of this.
