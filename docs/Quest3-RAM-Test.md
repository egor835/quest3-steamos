# Quest 3: RAM tests

The smallest system that says whether our kernel runs on a Quest 3: kernel, 150 drivers, the light, USB, a picture, a report. No SteamOS, no access to the headset's storage.

## Results

| Test | Result |
| --- | --- |
| 1, 2026-12-30 16:49, kernel run 52842886503 | **Works.** Blue, then green. 150 drivers loaded after 1.7 s, USB after 2.7 s, report received |
| 2, 2026-12-30 16:56, a picture | **Works.** Sharp in both lenses, 90 pictures a second (3225 in 35.8 s), no underrun |
| 3, the tilt of the panels | Not run yet |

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
