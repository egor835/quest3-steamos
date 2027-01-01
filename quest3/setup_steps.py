import contextlib
import hashlib
import json
import os
import pathlib
import shutil
import stat
import sys
import threading
import time
import zipfile

import backup
import boot
import firmware
import image
import probe
import sound
import steamos
import tracking
import valve

HERE = pathlib.Path(__file__).resolve().parent
BUILD = "53145330037100520"
PARTS = HERE / "parts"
PINS = HERE / "parts.json"
TOOLS = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
TOOLS_ADDRESS = f"https://dl.google.com/android/repository/platform-tools-latest-{TOOLS}.zip"
LEAST_BATTERY = 40
GIGABYTE = 1 << 30


class Problem(Exception):
    pass


class Phone:
    def __init__(self):
        self.stop = threading.Event()

    def say(self, text):
        print(text)

    def progress(self, done, total):
        pass

    def confirm(self, text):
        return False

    def running(self, link):
        pass


def headset():
    adb = probe.locate("adb")
    if not adb:
        return None, "The Android tools are not there yet."
    if probe.attached(adb, "unauthorized"):
        return None, "Put the headset on and allow USB debugging."
    ready = probe.attached(adb, "device")
    if not ready:
        return None, "No headset found. Connect it with the USB cable, switch it on, and allow USB debugging."
    if len(ready) > 1:
        return None, "More than one device is connected. Leave only the Quest 3."
    ask = lambda line: probe.ask(adb, "-s", ready[0], "shell", line).strip()
    if ask("getprop ro.product.device") != "eureka":
        return None, "This is not a Quest 3."
    return {"adb": adb, "serial": ready[0], "ask": ask}, ""


def check(found):
    ask = found["ask"]
    build, locked = ask("getprop ro.build.version.incremental"), ask("getprop ro.boot.flash.locked")
    level = next((int(line.split(":")[1]) for line in ask("dumpsys battery").splitlines() if line.strip().startswith("level:")), 0)
    problems = []
    if locked != "0":
        problems.append("The bootloader is locked. SteamOS can only start on a headset with an unlocked bootloader.")
    if build != BUILD:
        problems.append(f"Quest OS is build {build}. Only {BUILD} is known to work, because the head tracking uses values of that build.")
    if level < LEAST_BATTERY:
        problems.append(f"The battery is at {level} %. Charge it to {LEAST_BATTERY} % first: SteamOS uses more than the USB cable gives.")
    return problems, build, level


def same(path, checksum):
    found = hashlib.sha256()
    with open(path, "rb") as file:
        while piece := file.read(1 << 20):
            found.update(piece)
    return found.hexdigest() == checksum


def pins():
    return json.loads(PINS.read_text(encoding="utf-8")) if PINS.is_file() else {"address": "", "files": {}}


def have_parts():
    wanted = pins()["files"] or dict.fromkeys(("Image", "modules.tar.gz", "q2gl.tar.gz"))
    known = PARTS / "checked.json"
    before = json.loads(known.read_text()) if known.is_file() else {}
    state = {}
    for name, checksum in wanted.items():
        path = PARTS / name
        if not path.is_file():
            return False
        state[name] = [checksum, path.stat().st_size, path.stat().st_mtime_ns]
        if checksum and before.get(name) != state[name] and not same(path, checksum):
            return False
    if state != before:
        known.write_text(json.dumps(state))
    return True


def copied(folder, needed):
    inventory = folder / "inventory.json"
    return inventory.is_file() and (folder / "firmware" / needed).is_file() and json.loads(inventory.read_text(encoding="utf-8"))["build"] == BUILD


def newest(paths):
    return max((path.stat().st_mtime for path in paths if path.is_file()), default=0)


def image_is_fresh():
    if not steamos.IMAGE.is_file():
        return False
    root = HERE.parent
    sources = [*HERE.glob("*"), *(HERE / "prebuilt").rglob("*"), *PARTS.glob("*"), *(HERE / "firmware").rglob("*"), *(root / "quest3s").glob("*"), *(root / "tools" / "q2apps").glob("*"), root / "image" / "src" / "init" / "init"]
    skip = {steamos.IMAGE.name, backup.IMAGE.name, "ram-test.img", "checked.json"}
    return steamos.IMAGE.stat().st_mtime > newest(path for path in sources if path.name not in skip)


def backup_image_is_fresh():
    sources = [HERE / "init", HERE / "image.py", HERE / "prebuilt" / "q3keep", HERE / "prebuilt" / "picture", *(HERE / "prebuilt" / "kernel" / "storage").glob("*.ko"), PARTS / "Image", PARTS / "modules.tar.gz"]
    return backup.IMAGE.is_file() and backup.IMAGE.stat().st_mtime > newest(sources)


def result(code):
    if code:
        raise Problem(str(code))


def get_tools(phone):
    packed = HERE / "platform-tools.zip"
    valve.save(TOOLS_ADDRESS, packed, phone.progress, stop=phone.stop)
    with zipfile.ZipFile(packed) as archive:
        for item in archive.infolist():
            if not item.filename.startswith("platform-tools/") or ".." in item.filename:
                raise Problem("The Android tools have files that do not belong there.")
        archive.extractall(HERE)
    packed.unlink()
    for name in ("adb", "fastboot"):
        if (HERE / "platform-tools" / name).is_file():
            os.chmod(HERE / "platform-tools" / name, stat.S_IRWXU)


def get_parts(phone):
    known = pins()
    if not known["address"]:
        raise Problem(f"The kernel and the graphics driver are not in {PARTS}, and no release is known to this version.")
    for name, checksum in known["files"].items():
        if not (PARTS / name).is_file() or not same(PARTS / name, checksum):
            phone.say(f"Downloading {name} ...")
            valve.save(f"{known['address']}/{name}", PARTS / name, phone.progress, checksum, phone.stop)


def get_disk(phone):
    if shutil.disk_usage(HERE).free < steamos.SIZE + steamos.ROOM + 2 * GIGABYTE:
        raise Problem(f"This drive needs {(steamos.SIZE + steamos.ROOM) // GIGABYTE + 2} GB of free space for SteamOS. {shutil.disk_usage(HERE).free // GIGABYTE} GB are free.")
    phone.say("Downloading SteamOS from Valve's server. It goes on where it stopped when you interrupt it.")
    valve.disk(steamos.DISK, phone.progress, phone.stop)
    wrong = steamos.problem(steamos.DISK)
    if wrong:
        steamos.DISK.unlink()
        raise Problem(wrong)


def get_files(phone):
    found, wrong = headset()
    if not found:
        raise Problem(wrong)
    problems, _, _ = check(found)
    if problems:
        raise Problem("\n".join(problems))
    for name, wanted, copy in (("graphics, Wi-Fi and Bluetooth", not (HERE / "firmware" / "qca6490" / "amss20.bin").is_file() or not (HERE / "firmware" / "qca" / "hpnv21.bin").is_file(), firmware.main),
                               ("head tracking", not copied(tracking.TARGET, "cdsp.mdt"), tracking.main), ("sound", not copied(sound.TARGET, "adsp.mdt"), sound.main)):
        if phone.stop.is_set():
            raise valve.Stopped
        if wanted:
            phone.say(f"Copying the files for {name} from your headset. This only reads.")
            result(copy())


def have_files():
    return (HERE / "firmware" / "qca6490" / "amss20.bin").is_file() and (HERE / "firmware" / "qca" / "hpnv21.bin").is_file() and copied(tracking.TARGET, "cdsp.mdt") and copied(sound.TARGET, "adsp.mdt")


def make_image(phone):
    phone.say("Building the start image ...")
    result(image.main(["--steamos"]))


STEPS = [
    ("Android tools", "Google's adb and fastboot", lambda: bool(probe.locate("adb") and probe.locate("fastboot")), get_tools),
    ("Kernel and graphics driver", "Made for the Quest 3, about 85 MB", have_parts, get_parts),
    ("SteamOS", "From Valve, about 5 GB to download, 10 GB on this PC", lambda: steamos.DISK.is_file() and steamos.DISK.stat().st_size == steamos.SIZE, get_disk),
    ("Files from your headset", "Drivers' firmware, head tracking and sound. This only reads", have_files, get_files),
    ("Start image", "Put together on this PC", image_is_fresh, make_image),
]


def missing():
    return [step for step in STEPS if not step[2]()]


def into_bootloader(phone, seconds=60):
    program = probe.locate("fastboot")
    if len(probe.attached(program, "fastboot")) == 1:
        return
    found, wrong = headset()
    if not found:
        raise Problem(wrong)
    problems, _, _ = check(found)
    if problems:
        raise Problem("\n".join(problems))
    phone.say("Restarting the headset into its bootloader ...")
    probe.ask(found["adb"], "-s", found["serial"], "reboot", "bootloader")
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if phone.stop.is_set():
            raise valve.Stopped
        if len(probe.attached(program, "fastboot")) == 1:
            return
        time.sleep(1)
    raise Problem("The headset does not show up in its bootloader. On Windows it may need Google's USB driver: Windows Update, optional updates, \"Android Bootloader Interface\". "
                  "Hold Power for 10 seconds to get back to Quest OS.")


def start(phone):
    if not phone.confirm("The headset restarts into its bootloader, and SteamOS is loaded into its memory (fastboot boot).\n\n"
                         "Nothing is written to the headset. A restart brings Quest OS back.\n\nStart SteamOS now?"):
        raise valve.Stopped
    into_bootloader(phone)
    try:
        result(steamos.main(lambda text: phone.say(text) or True, phone.running))
    except SystemExit as error:
        raise Problem(str(error)) from None


def used_by_apps(found):
    line = found["ask"]("df -k /storage/emulated/0/Android/data 2>/dev/null | tail -n 1").split()
    return int(line[2]) << 10 if len(line) > 3 and line[2].isdigit() else 0


def back_up(phone):
    if not have_parts():
        raise Problem("Press Prepare first: the backup needs the kernel.")
    found, wrong = headset()
    if not found:
        raise Problem(wrong)
    problems, build, _ = check(found)
    if problems:
        raise Problem("\n".join(problems))
    used, free = used_by_apps(found), shutil.disk_usage(HERE).free
    least = 16 * GIGABYTE + used
    if free < least:
        raise Problem(f"The backup needs about {least // GIGABYTE} GB on this drive. {free // GIGABYTE} GB are free.")
    if not phone.confirm("This copies everything on the headset's storage to this PC: Quest OS, your apps and your data.\n\n"
                         "It only reads. Every partition is locked against writing first.\n\n"
                         f"Apps and data use about {max(1, round(used / GIGABYTE))} GB. It takes 15 to 60 minutes, and the headset restarts into Quest OS at the end.\n\n"
                         "Anyone who has the backup's folder has your headset's data, so keep it to yourself.\n\nStart the backup now?"):
        raise valve.Stopped
    if not backup_image_is_fresh():
        phone.say("Building the backup image ...")
        result(image.main(["--backup"]))
    into_bootloader(phone)
    try:
        folder, about = backup.take(phone.say, phone.progress, phone.stop.is_set, lambda text: phone.say(text) or True)
    except backup.Stopped:
        raise valve.Stopped from None
    except (SystemExit, backup.Broken, backup.Lost) as error:
        raise Problem(str(error)) from None
    if not about["apps"]:
        raise Problem("Quest OS itself is saved, but your apps and data are not: this drive is too full.")


def last_backup():
    found = backup.ready()
    if not found:
        return "No backup of Quest OS yet."
    folder, about = found[-1]
    return f"Backup of Quest OS: {about['made'][:16]}, {sum(entry['bytes'] for entry in about['partitions']) / GIGABYTE:.0f} GB, checked."


def run(phone, step):
    class Out:
        encoding = "utf-8"

        def write(self, text):
            if text.strip():
                phone.say(text.rstrip("\n"))

        def flush(self):
            pass
    with contextlib.redirect_stdout(Out()):
        step(phone)
