# Quest 3: RAM tests

The smallest system that says whether our kernel runs on a Quest 3: kernel, 150 drivers, the light, USB, a picture, a report. No SteamOS, no access to the headset's storage.

## Results

| Test | Result |
| --- | --- |
| 1, 2026-12-30 16:49, kernel run 52842886503 | **Works.** Blue, then green. 150 drivers loaded after 1.7 s, USB after 2.7 s, report received |
| 2, 2026-12-30 16:56, a picture | **Works.** Sharp in both lenses, 90 pictures a second (3225 in 35.8 s), no underrun |
| 3, 2026-12-30 17:05, the tilt of the panels | **21.0 degrees**, set by the wearer. The picture was double: it was centred on the panels, not on the lenses |
| 4, 2026-12-30 17:12, lens correction and shift | **Right.** One cross at 147 pixels, straight lines, readable text |
| 5, 2026-12-30 17:18, the graphics chip | **Works.** All 11 checks passed: Turnip on "Adreno (TM) 740v3", Vulkan 1.4, OpenGL ES 3.2 through zink, memory shared with the display. 285 to 690 MHz, 51 °C, no underrun |
| 6, SteamOS starts | Not run yet |

What test 1 answered:

- The panels are Sharp's (`meta,eureka_panel_sharp`). One connected screen, 4128x2208, 72 to 240 Hz
- `display_panel_vsp_en` has one user and is still on after 35 s, with `msm_drm` loaded last
- No partition of the headset is visible to the kernel
- `as5510` does not answer on its bus, `ak09973` does
- Under 50 °C. The battery loses 341 mA without the charger's driver, which waits for the audio processor
- Not started yet on purpose: GPU, audio processor, Wi-Fi, cameras, motion sensor

What test 2 answered (measured in the owner's photos, one per lens):

- The left half of the picture is the **right** eye's, the right half the left eye's
- Both are upside down and not mirrored. Seen by the wearer the right one is turned by 180 degrees minus the tilt, the left one by 180 degrees plus the tilt
- The tilt itself cannot be read from the photos: the camera was held at an angle, once 37 and once 28 degrees come out
- Planes 71, 97, 100 and 103, one per mixer. Backlight 0 to 255, 102 is comfortable
- After the first commit the driver lists all refresh rates again and complains about those below 60 Hz: harmless

## Test 6: SteamOS starts

Only the question whether Valve's SteamOS 0.5.12 starts on this kernel: systemd and its services, no desktop, no Steam.

| Part | What it does |
| --- | --- |
| `quest3/steamos/rootfs.img` | Valve's disk image, 10 GiB, made by `steamos-install/steamos_fetch.py --raw` and compared with Valve's checksum |
| `quest3/steamos.py` | Starts `steamos.img` from RAM, then serves the disk over the USB cable. It refuses every write |
| `quest3/prebuilt/q3nbd` | The headset's end of it, the base's `quest3s/q3nbd.c`, built by `build-quest3-programs`. Restarts the headset after 60 minutes, or when the cable or the PC is gone |
| `quest3/steamos-start` | Mounts the disk read-only (Linux 5.10 can only read this btrfs), puts a RAM disk over it for all changes, switches off the services for Steam Frame hardware and updates, starts systemd |
| `quest3/steamos-status` | Shows the state in the headset and writes it, with the reasons of failed services, to the log |

The log goes to `quest3/logs/steamos-<date>/kernel.log` on the PC. Nothing is kept: every start is SteamOS's first.

## Test 5: the graphics chip

Needs two more things on the PC: `quest3/firmware` (`python quest3\firmware.py` copies 8 files of Qualcomm's from the headset, never put them into the repository) and `q3sgputest.tar.gz` in `quest3/parts` (workflow `build-quest3s-gputest`: the base's Mesa, its test program `tools/q2gputest.c`, `vulkaninfo`). `image.py` says whether both are in the image.

After the picture is up, `init` loads `gpucc-anorak` and `msm_kgsl` and runs the base's checks: Vulkan on the Adreno 740, OpenGL through it, memory shared with the display. The result shows in the headset and is in `graphics.txt`.

## Test 4: the lenses

`quest3/src/lens.h` has Meta's numbers, read from `/system/etc/xrs-hmdconfig.capnp.bin` of this headset (`probe.py` saves it as `lenses.bin`):

| Number | Value | Byte in the file |
| --- | --- | --- |
| Metres on the panel per tangent, in the middle | 0.0301937 | 100 |
| Curve, 11 values for squared radius 0 to 1 | 1.0 to 2.3636 | 568 to 608 |
| Panel, width and height | 43.0344 x 46.0368 mm, so 20.85 um a pixel | 264, 268 |
| Middle of the panel, from the lens, left eye (right eye: the other sign) | -3.068 mm, 147 pixels towards the ear | 252 |
| Field of view, left eye | up 44, down 55, out 54, in 40 degrees | 224 to 236 |

How the shift was checked: with it and the tilt of 21 degrees, the panel's edge on the nose's side lies at 40 to 41 degrees, as Meta states. Without it at 49. The file has no tilt in it, so whether the shift runs level or along the tilted panel is open. That moves both eyes' pictures up or down together by 2 degrees at most, so it cannot cause double vision. Level is used, because then the panels reach further down than up, as Meta's numbers do.

The picture has a grid with a line every 10 degrees. Seen through the lenses the lines have to be straight, and there has to be one cross.

## Test 3: the tilt

The picture is turned upright by a tilt that the volume buttons change in steps of 0.5 degrees. The left line is only in the left eye, the right line only in the right one, so a wrong tilt shows as a kink in the middle. `picture.txt` cannot have the final number, because the report is made after 35 seconds: the wearer reads it in the headset.

## Test 2: a picture

It drew a dial with the numbers 0 to 23 for each eye, A on blue in the left half of the picture and B on green in the right half. Meta's driver uses four mixers for this screen (display topology `4 4 2`) and sorts the planes into a left and a right panel only when the commit names the connector (`_sde_crtc_check_plane_layout`). So there are four planes of 1032 pixels, with rising numbers from left to right (`_sde_crtc_validate_src_split_order`), in one commit with connector, mode and pipe.

To note, one eye at a time: the letter and colour, the number at the very top, whether the writing is mirrored, and whether the letter is straight ahead or to one side.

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

- `picture.txt`: which planes were taken, and `the picture is up`
- `shown.txt`: pictures per second, and errors of the display engine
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
