# SteamOS on Meta Quest headsets

> ### Made possible by [URFAVF3MBOY](https://github.com/URFAVF3MBOY)
>
> URFAVF3MBOY started this and got SteamOS running on the Quest 2 in the first place. This project is based on their work, [URFAVF3MBOY/quest2-steamos](https://github.com/URFAVF3MBOY/quest2-steamos), and would not exist without it. Please give the original a star.
>
> [Pubert-CS/quest2-steamos](https://github.com/Pubert-CS/quest2-steamos) continued from there with many additions, fixes and quality-of-life improvements for the **Quest 2 and the Quest 3S**. This repository is based on its `3S` branch and adds the **[Quest 3](#quest-3)**. **[All pull requests are welcome.](#contributing)**

This project runs the Steam Frame's ARM version of SteamOS (Valve's 0.3.0 image) natively on the Meta Quest 2 and Quest 3S. It is not an emulator and not a streaming setup. The headset boots straight into SteamOS, starts SteamVR and opens Steam's VR interface. Head and controller tracking come from Meta's own tracking software, which is run from the headset's stock partitions.

Everything added lives in a single Android boot image that goes on the **boot partition only**. SteamOS itself is installed on the internal storage. Flash the stock boot image back and the headset is a normal Quest again.

> **Right now an unlocked bootloader is required.** Support for locked headsets through kexec is planned (see [Roadmap](#roadmap)).

## Supported headsets

| Headset  | Status |
| -------- | ------ |
| Quest 2  | Supported. Installs on the headset. Everything below is about this headset unless it says otherwise |
| Quest 3S | Supported, early. SteamOS, Steam and SteamVR run on it, started from memory with the disk on a PC over the USB cable. It can't be installed on the headset yet, and Quest OS stays untouched. How to build it: [docs/BUILDING.md](docs/BUILDING.md), what works: [docs/Quest3S-Drivers.md](docs/Quest3S-Drivers.md) |
| Quest 3 | Early. SteamOS, Steam and SteamVR run on it, started from memory with the disk on a PC over the USB cable. It can't be installed on the headset, and Quest OS stays untouched. More: [Quest 3](#quest-3) |

**Each headset needs its own image.** The boot images in the releases are for the Quest 2: never flash them on a Quest 3, a Quest 3S or any other headset.

## Quest 3

The Quest 3 starts everything from memory: the bootloader loads one image into RAM (`fastboot boot`), and SteamOS's disk stays on a Windows PC, connected with the USB cable. Nothing on the headset is written. Restart it and it is in Quest OS again. You need an unlocked bootloader, a Quest 3 (`eureka`) and Quest OS build 53145330037100520, because the tracking uses values of that build.

| Area | Status |
| --- | --- |
| SteamOS 0.5.12, its desktop and Steam | Works |
| Both screens, 90 Hz | Works |
| Graphics chip | Works, with Mesa's Turnip and Qualcomm's kernel driver |
| Wi-Fi | Works |
| Mouse and keyboard | Works, through a window on the PC |
| SteamVR | Works at 90 Hz |
| Head tracking | Works, with Meta's own tracker |
| Touch controllers | Work |
| Sound | Works through the speakers |
| Charging | Works with the 500 mA a PC gives, SteamVR takes more than that |
| Bluetooth | Works, best through SteamVR's own Bluetooth page. SteamOS stopped once while headphones connected, cause unknown |
| Recentering, floor height | Work |
| Windows VR games | Gorilla Tag runs, not at full speed |
| Headphone socket, microphones | Work. The microphone of a wired headset does not |
| Screenshots | Work |
| Recordings | Slow games down a lot. The picture was corrected with the screenshots, not tried again |
| Passthrough | Not yet |
| Installing on the headset | Not possible, on purpose |

**Starting it:** `python quest3\installer.py` on Windows opens a window that downloads and copies what is needed and then starts SteamOS from memory. It never writes to the headset. By hand, and what to do when it fails: [docs/Quest3-Status.md](docs/Quest3-Status.md). What each test showed: [docs/Quest3-RAM-Test.md](docs/Quest3-RAM-Test.md). How it differs from the Quest 3S: [docs/Quest3-Gap.md](docs/Quest3-Gap.md).

## What this project adds

This and the next table are about the Quest 2.

On top of the original port:

- **PC VR** from a Windows PC over the USB cable
- **Sleep mode**, a power menu, and a battery screen when the headset is charged while off
- **Smoother and faster:** steadier head tracking, less memory use, faster VR games through Proton, and a resolution measured for each game
- **A Quest 2 page in SteamVR's settings:** refresh rate (60, 72 or 90 Hz), menu style, play area, battery and temperature
- **An optional Quest-style menu**, and Quest apps (APKs) started from it (experimental)
- **Controller vibration and the microphone**
- **Many fixes**, for example to the SteamVR menu, desktop mode, the Discover app store, picture colours and the boot slot
- **Smaller things:** an animated loading screen, a dimmer charging light, and boot image updates from the headset itself (`q2update`)

Some of this is new and not fully tested on a headset yet; the table below and [docs/HISTORY.md](docs/HISTORY.md) say what is.

## What works and what doesn't

Last tested build: **desk-403** (November 2026).

| Area                                                    | Status                       | Notes                                                                                                  |
| ------------------------------------------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------ |
| Booting SteamOS from internal storage                   | Works                        | Normal restarts come back to SteamOS                                                                   |
| Wi-Fi                                                   | Works                        | Meta's Wi-Fi driver, rebuilt for the kernel                                                            |
| Bluetooth                                               | Works                        | The QCA6390 combo chip, through a patched kernel driver                                                |
| Display (both panels, lens correction)                  | Works                        | 72 Hz by default (Meta's own panel mode), 60 and 90 Hz available, 120 Hz only with another panel entry; the compositor draws straight into the display's scanout buffers |
| Head tracking                                           | Works                        | Meta's own tracker, about 860 pose updates per second                                                  |
| Touch controllers (tracking, buttons, sticks, triggers) | Works                        | Meta's own tracker; shown with the Quest 2 controller models                                          |
| SteamVR                                                 | Works                        | Classic renderer; the compositor needs about 6 to 8 ms of GPU time per frame. The GPU runs on Qualcomm's KGSL driver, which can pause other GPU work mid-draw for the compositor |
| Steam's VR interface (library, store, settings)         | Works                        | GPU-accelerated; can stutter while it loads a lot at once                                             |
| Desktop mode (the "+" button in Steam)                  | Works                        | Nested KDE Plasma desktop inside VR                                                                    |
| Windows games through Proton                            | Works                        | Tested with OneShot. Includes a fix for Ruby/RPG Maker games (see below)                               |
| 2D games on SteamVR's theater screen                    | Partly                       | The theater view needs about 12 ms of GPU time per frame: too much for 90 Hz, it mostly fits at 72 Hz |
| Sound                                                   | Works                        | Speakers through the Kona sound modules; the volume buttons change the level                          |
| Microphone                                              | New, not tested on a headset yet | Horizon OS's own microphone path                                                                  |
| Controller vibration                                    | New, not tested on a headset yet | Through Meta's own tracking service                                                                |
| Quest 2 page in SteamVR's settings                      | New, not tested on a headset yet | Refresh rate, menu style (SteamVR's or Quest-style), play area, battery                             |
| Apps from Discover (Flatpak)                            | Fixed, not tested on a headset yet | Discover was empty before desk-455                                                                 |
| Passthrough, hand tracking                              | Not available                | Meta's tracker keeps the cameras to itself ([ROADMAP.md](docs/ROADMAP.md))                            |
| Power menu                                              | Works                        | Shut down and Restart in Steam's power menu                                                            |
| SSH over Wi-Fi                                          | Works (opt-in)               | Put public keys in `/var/lib/q2/authorized_keys` ([SETTINGS.md](docs/SETTINGS.md))                    |
| PC VR over the USB cable                                | New, off by default          | SteamVR games from a Windows PC. Streams, but nobody has worn it yet ([PCVR.md](docs/PCVR.md))        |
| Sleep                                                   | Standby, not tested on a headset yet | Power button tap or Steam's Sleep: screen, sound, GPU, Steam and games off, any button wakes it. The kernel stays awake; real suspend is an unverified experiment - see [SLEEP.md](docs/SLEEP.md) |
| Android apps (VRChat through Lepton)                    | Partly                       | Steam-launched Android apps run on their own network as on the Steam Frame: VRChat in VR and online, Open Brush at 72 fps. Memory is tight with VRChat |
| Linux x86 games (through FEX)                           | Not tested                   | Windows x86 games do run through FEX inside Proton                                                     |
| Firmware updates                                        | **Blocked on purpose** | Headset and controller firmware updates would brick the hardware                                       |

### The Proton fix for Ruby games

Games built on Ruby for Windows (RPG Maker XP/VX/VX Ace, mkxp games such as OneShot) close right away on the ARM64 version of Proton, with no error. This also affects the Steam Frame. Ruby looks for a specific piece of x86 code inside Wine's C runtime (`_isatty` in `ucrtbase.dll`). Wine includes that code for Ruby, but leaves it out of ARM64 builds. The port adds those 17 bytes back into Proton's own `ucrtbase.dll` the first time a game starts. Nothing else in the file changes, and the original is kept as `ucrtbase.dll.q2orig`. Details are in [docs/PROTON.md](docs/PROTON.md).

## Safety rules

Read these before flashing anything.

- **Flash only the `boot` partition.** Never flash `abl` or `xbl`. Those are the bootloader; getting them wrong can permanently brick the headset.
- **Never let firmware updates run.** The port blocks Steam's firmware updaters. Don't try to get around that. A headset or controller firmware update cannot be undone.
- **GPU clock.** The port runs the GPU at the stock 587 MHz level, and never above it.
- Installing SteamOS **erases the Quest OS apps and data** on the headset.

## Getting started

- **Just trying it:** follow [docs/INSTALL.md](docs/INSTALL.md). It uses the image attached to the latest release.
- **Building it from source:** [docs/BUILDING.md](docs/BUILDING.md). Every part can be rebuilt with GitHub Actions, and `image/build.sh` puts the boot image together.
- **Something went wrong:** [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) shows how to get the logs off the headset.

## Documentation

| File                                              | What it covers                                                            |
| ------------------------------------------------- | ------------------------------------------------------------------------- |
| [docs/INSTALL.md](docs/INSTALL.md)                 | Installing SteamOS and the boot image, first boot, going back to Quest OS |
| [docs/BUILDING.md](docs/BUILDING.md)               | Rebuilding everything: kernel, GPU driver, boot image                     |
| [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)       | How the pieces fit together: boot, display, tracking, GPU, Steam          |
| [docs/PROTON.md](docs/PROTON.md)                   | Running Windows games, the Ruby fix, game logs                            |
| [docs/PCVR.md](docs/PCVR.md)                       | PC VR from a Windows PC over the USB cable                                |
| [docs/SETTINGS.md](docs/SETTINGS.md)               | Switches that turn features on and off without rebuilding                 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Getting logs, common problems, recovery                                   |
| [docs/ROADMAP.md](docs/ROADMAP.md)                 | What comes next, including kexec for locked headsets                      |
| [docs/Quest3-Status.md](docs/Quest3-Status.md)     | Quest 3: what works, how to build and start it, where to look when it fails |
| [docs/HISTORY.md](docs/HISTORY.md)                 | How the port got here                                                     |
| [docs/DRM-MSM-PORT.md](docs/DRM-MSM-PORT.md)       | The GPU kernel driver: mainline drm/msm ported to the Quest 2 kernel      |

## What's in this repository

| Folder                                         | Contents                                                                                                                           |
| ---------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `.github/workflows/`                         | GitHub Actions that build the kernel, the GPU drivers and the other binary parts                                                   |
| `config/`, `patches/`                      | Kernel configuration and patches; Mesa (GPU driver) patches                                                                        |
| `kernel/q2msm/`                              | An optional GPU kernel driver (mainline drm/msm, adapted to the Quest 2's 4.19 kernel); KGSL is the default                        |
| `image/`                                     | Everything that goes into the boot image: `build.sh`, the boot script (`src/init/init`), all sources, and the compiled helpers |
| `steamos-install/`                           | Tools to put SteamOS on a USB drive and then copy it onto the headset                                                              |
| `tracking-kit/`                              | Meta's tracking as a standalone kit, for porting other Linux systems to Quest headsets                                             |
| `quest3/`, `quest3s/`                        | What is different on the Quest 3 and the Quest 3S. The Quest 3 uses parts of both                                                   |
| `initramfs/`, `scripts/`, `stock/`       | The small RAM-only system used to bring the headset up, and the boot image tools                                                   |
| `qscreen/`, `qlog/`, `qrw/`, `q2blit/` | Small tools for the display and for logs                                                                                           |
| `tools/`                                     | Helper scripts                                                                                                                     |

## Roadmap

The short version. Besides these: installing on the Quest 3S itself, then more headsets.

1. **Locked headsets through kexec.** Kexec lets a running kernel start another kernel without the bootloader.
2. **Less GPU work per frame**, so heavy scenes such as 2D games on the theater screen hold 90 fps.
3. **A smoother Steam interface.**
4. **Sleep and wake.**
5. **VRChat** and other Android apps through Lepton: controller positions, then performance.

More detail is in [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

**All pull requests are welcome**, big or small: fixes, new features, support for other headsets, speed, documentation, even a typo. You don't need to ask first, and it doesn't have to be perfect.

A few things help a pull request get merged quickly:

- **Say what you tested**, and whether it was on a headset (which one) or only on a PC. "Not tested on a headset" is fine, as long as it says so.
- **Keep to the [safety rules](#safety-rules).** Changes must never flash the bootloader or let firmware updates run.
- **Don't add files that belong to Valve or Meta**, or anything with a headset's serial number or Wi-Fi details in it.
- **Put risky features behind a setting**, so they can be switched off ([docs/SETTINGS.md](docs/SETTINGS.md)).

No code? Trying a build on your headset and writing what happened in its pull request helps just as much. [docs/BUILDING.md](docs/BUILDING.md) explains how to build it, and [docs/ROADMAP.md](docs/ROADMAP.md) has ideas for what to work on.

## Credits

### The original port: URFAVF3MBOY

**[URFAVF3MBOY](https://github.com/URFAVF3MBOY) created the [original SteamOS port for the Quest 2](https://github.com/URFAVF3MBOY/quest2-steamos)**, and the foundation of this project is their work: starting SteamOS on the headset, the display and lens correction, the GPU driver work, head and controller tracking through Meta's own software, SteamVR, sound, Wi-Fi, Bluetooth, and Windows games through Proton. All of their commits are kept in this repository's history, and their copyright is in the [license](LICENSE).

### Also used here

- Meta's [Quest 2 kernel source](https://github.com/facebookincubator/oculus-linux-kernel) (GPL-2.0).
- The Linux kernel's [drm/msm](https://gitlab.freedesktop.org/drm/msm) GPU driver (GPL-2.0), the base of `kernel/q2msm`.
- [Mesa](https://mesa3d.org) (Turnip, freedreno and zink; MIT), built for the boot image.
- cabextract and libmspack (LGPL-2.1), musl libc (MIT), fuse-overlayfs (GPL-3.0), shipped as prebuilt binaries.
- nicolas-riera's [Quest1-SteamOS](https://github.com/nicolas-riera/Quest1-SteamOS) (MIT): the Vulkan layer's render pass merge (`image/src/layer/q2rpmerge.c.inc`) is adapted from its `quest1_rpmerge.c`, and the Quest 3 installer reads Valve's update bundle with code from its installer (`quest3/bundle.py`).

SteamOS, SteamVR, Steam and Meta's tracking software belong to Valve and Meta. **None of them are in this repository.** SteamOS is downloaded from Valve's servers, and the tracking software is read from the headset's own partitions.

## Current Q1-on-Q2 (`libossdk` + Touch) work

Our active Q2 2.10 work — Q1-style `libossdk` tracking client (`q2track_ossdk`), Q1 Touch SteamVR model/profile/dashboard bindings (`driver_q2hmd.so` + `q2_touch_*.json`), and the `v14` 2.10 island on the `5cbc` kernel — lives in:

- [`q1_on_q2/`](q1_on_q2/) and [`island_fix_2_10_rev2/v14/`](island_fix_2_10_rev2/v14/)
- [`q1_on_q2/REPO_NOTES.md`](q1_on_q2/REPO_NOTES.md) — directory map, offline rebuild steps, `boot_a` GPT attribute-bit fix, safety rules, and current MemoryBroker status
- [`HANDOFF_PROMPT.md`](HANDOFF_PROMPT.md) — full on-device safety rules and verified live recipes
- Prebuilt `.img` files (base rollback, `boot_a` builds, RAM-only serial image): [Release `q1-on-q2-20261225`](https://github.com/Pubert-CS/quest2-steamos/releases/tag/q1-on-q2-20261225). `boot_a` only — never flash RAM-only images, `misc`, `boot_b` or bootloader partitions.

## Licenses

The project's own code (scripts, tools, the SteamVR driver, the Vulkan layer, the boot script) is MIT-licensed (`LICENSE`), and each third-party part keeps its own license. Kernel patches and `kernel/q2msm` are GPL-2.0 like the kernel.
