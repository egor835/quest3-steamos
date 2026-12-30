import hashlib
import mmap
import os
import pathlib
import struct
import sys
import threading
import time

import boot

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import q3s_serve as serve

serve.HEADSET = boot.ADDRESS
IMAGE, DISK = HERE / "steamos.img", HERE / "steamos" / "rootfs.img"
SIZE = 10 << 30
CHECKSUM = "f03ef918f226eb76ad99222542c5321daeceb7dc01e397ed92b0aa97801d3503"


class ReadOnlyDisk:
    def __init__(self, path):
        with open(path, "rb") as file:
            self.size = os.fstat(file.fileno()).st_size
            self.image = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)

    def valid(self, offset, length):
        return offset % serve.BLOCK == 0 and length % serve.BLOCK == 0 and offset + length <= self.size

    def read(self, offset, length):
        return self.image[offset:offset + length]

    def write(self, offset, data):
        raise OSError("SteamOS's disk is only read in this test")

    def flush(self):
        pass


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
                line = serve.log_line(record.rstrip(b"\n")).replace(serial.encode(), b"<hidden>")
                log.write(line)
                if b"quest3" in line:
                    show(line.decode("utf-8", "replace").rstrip())
        except OSError:
            pass


def main():
    if not IMAGE.is_file():
        return f"{IMAGE} is missing: run python quest3\\image.py --steamos first."
    wrong = problem(DISK)
    if wrong:
        return wrong
    disk = ReadOnlyDisk(DISK)
    serial = boot.start(IMAGE)
    folder = HERE / "logs" / time.strftime("steamos-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    print("Waiting for the headset. Keep this window open: SteamOS's disk is on this PC.")
    link = serve.find()
    link.sendall(b"Q3SDISK1" + struct.pack(">Q", disk.size))
    print(f"The headset has its disk. Log: {folder}")
    log = threading.Thread(target=lambda: follow(serve.find(serve.PORT + 1), folder / "kernel.log", serial), daemon=True)
    log.start()
    try:
        while serve.answer(disk, link):
            pass
    except KeyboardInterrupt:
        print("Stopping. The headset restarts into Quest OS.")
    except OSError as error:
        print(f"The connection ended: {error}")
    link.close()
    log.join(3)
    print(f"Finished. Log: {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
