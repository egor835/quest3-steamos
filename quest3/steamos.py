import hashlib
import importlib.util
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

import boot
import probe
import tracking

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import q3s_serve as serve

serve.HEADSET = boot.ADDRESS
IMAGE, DISK = HERE / "steamos.img", HERE / "steamos" / "rootfs.img"
SIZE = 10 << 30
TRACKING_PORT = serve.PORT + 4
SHOWN = b"quest3", b"q3s-kms:", b"q3s-display:", b"q3s-gpuwarp:", b"btrfstune:"
NETWORK = re.compile(rb'(SSID[ :=]*)"[^"]*"', re.I)
MAC = re.compile(rb"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", re.I)
ROOM = 12 << 30
CHECKSUM = "f03ef918f226eb76ad99222542c5321daeceb7dc01e397ed92b0aa97801d3503"


def problem(path, size=SIZE, checksum=CHECKSUM):
    if not path.is_file():
        return f"{path} is missing: SteamOS has to be downloaded first."
    if path.stat().st_size != size:
        return f"{path} has {path.stat().st_size} bytes instead of {size}: the download is not finished."
    with open(path, "rb") as file:
        file.seek(65600)
        if file.read(8) != b"_BHRfS_M":
            return f"{path} is not SteamOS's disk."
        known = path.with_name(path.name + ".checked")
        state = f"{checksum} {size} {path.stat().st_mtime_ns}"
        if known.is_file() and known.read_text() == state:
            return None
        print("Comparing SteamOS's disk with Valve's checksum, once. This can take a minute or two ...", flush=True)
        file.seek(0)
        found = hashlib.sha256()
        while part := file.read(1 << 24):
            found.update(part)
    if found.hexdigest() != checksum:
        return f"{path} is not Valve's image yet: the download is not finished or something is damaged."
    known.write_text(state)
    return None


def follow(link, path, serial, show=print):
    with open(path, "wb", buffering=0) as log, link, link.makefile("rb") as records:
        try:
            for record in records:
                line = NETWORK.sub(rb'\1"<hidden>"', MAC.sub(b"<hidden>", serve.log_line(record.rstrip(b"\n")).replace(serial.encode(), b"<hidden>")))
                log.write(line)
                if any(word in line for word in SHOWN):
                    show(line.decode("utf-8", "replace").rstrip())
        except OSError:
            pass


def send(link, archive, version):
    try:
        with link, link.makefile("rb") as asked:
            there = asked.readline().split()
            if there[:1] != [b"HAVE"]:
                return
            if there[1:] == [version.encode()]:
                link.sendall(b"SAME\n")
                return
            print("Sending the files for head tracking and sound to SteamOS ...", flush=True)
            link.sendall(b"SEND %d %s\n" % (archive.stat().st_size, version.encode()))
            with open(archive, "rb") as file:
                link.sendfile(file)
            asked.readline()
    except OSError as error:
        print(f"The files for head tracking did not arrive: {error}")


def main(confirm=boot.typed, opened=lambda link: None):
    if not IMAGE.is_file():
        return f"{IMAGE} is missing: run python quest3\\image.py --steamos first."
    wrong = problem(DISK)
    if wrong:
        return wrong
    room = shutil.disk_usage(DISK.parent).free
    if room < ROOM:
        return f"Only {room >> 30} GB are free on this PC's drive. SteamOS keeps its changes there and needs at least {ROOM >> 30}."
    try:
        archive, version = tracking.archive()
    except (OSError, ValueError) as error:
        archive, version = None, f"Head tracking is left out: {error}"
    if not archive:
        print(version)
    elif not (tracking.SOUND / "inventory.json").is_file():
        print("Sound is left out: python quest3\\sound.py copies its files from the headset in Quest OS.")
    disk = serve.Disk(str(DISK))
    window = None
    serial = boot.start(IMAGE, confirm)
    folder = HERE / "logs" / time.strftime("steamos-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    print("Waiting for the headset. Keep this window open: SteamOS's disk is on this PC.")
    link = serve.find()
    opened(link)
    link.sendall(b"Q3SDISK1" + struct.pack(">Q", disk.size))
    print(f"The headset has its disk, {disk.count * serve.BLOCK >> 20} MB of changes from before. Log: {folder}")
    if importlib.util.find_spec("PIL"):
        window = subprocess.Popen([*probe.python(), str(HERE / "window.py")])
    else:
        print("No window with the desktop on this PC: it needs Pillow (python -m pip install pillow).")
    log = threading.Thread(target=lambda: follow(serve.find(serve.PORT + 1), folder / "kernel.log", serial), daemon=True)
    log.start()
    if archive:
        threading.Thread(target=lambda: send(serve.find(TRACKING_PORT), archive, version), daemon=True).start()
    try:
        while serve.answer(disk, link):
            pass
    except KeyboardInterrupt:
        print("Stopping. The headset restarts into Quest OS.")
    except OSError as error:
        print(f"The connection ended: {error}")
    disk.flush()
    link.close()
    log.join(3)
    if window:
        window.terminate()
    print(f"Finished, {disk.count * serve.BLOCK >> 20} MB of changes kept in {DISK.name}.changes. Log: {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
