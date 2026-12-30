import argparse
import gzip
import pathlib
import re
import struct
import sys
import tarfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "quest3s"))
import pack_ramtest as port

from check_kernel import plain, words

LINUX = ROOT / "boot_steamos_desk204_phaseb4_caps_mmu (1).img"
OPTIONS = "panic=10 loglevel=7 quest3_ram_test=1"
STEAMOS = " quest3_steamos=1 systemd.log_target=kmsg systemd.show_status=0"
HEADER_SIZE = 1584
PAGE = 4096
NOT_IN_TEST = re.compile("|".join("""
wlan cnss mhi cfg80211 mac80211 qrtr btpower bt_fm camera eva video synx ipclite syncboss meta_swd sensorlock smcinvoke qsee snd_
dlkm hdmi usbip usbvdm usb_f_ wdt core_hang dcc_v2 dload ramdump nautilus vd6281 rndis rtl8150 r8152 cdc_ usbnet mii hid_ exfat
adsp cdsp q6v5 battery_charger pmic_glink altmode ucsi charging_dock external_battery kgsl gpucc miscfifo powerstate virtual_sensor spss glink_probe ufs
""".split()))


def load_order(files, depends, only=(), before=()):
    known = {plain(name): name for name in files}
    needs = {plain(name): [plain(other) for other in others] for name, others in depends.items()}
    order = [plain(name) for name in before]

    def add(name, trail=()):
        if name in order or name not in known:
            return
        if name in trail:
            raise ValueError(f"{name} needs itself")
        for other in reversed(needs.get(name, [])):
            add(other, (*trail, name))
        order.append(name)

    wanted = [name for name in sorted(words("quest3-modules.txt") - words("quest3-left-out.txt")) if not NOT_IN_TEST.search(name)]
    for name in only or [name for name in wanted if name != "msm_drm"] + ["msm_drm"]:
        add(name)
    return [known[name] for name in order[len(before):]]


def dependencies(archive):
    with tarfile.open(archive) as tar:
        member = next(item for item in tar if item.name.endswith("/modules.dep"))
        lines = tar.extractfile(member).read().decode().splitlines()
    base = lambda path: pathlib.PurePosixPath(path).name
    return {base(line.split(":")[0]): [base(path) for path in line.split(":")[1].split()] for line in lines}


def header(kernel, ramdisk, options=OPTIONS, android=14, year=2026, month=10):
    version = android << 25 | (year - 2000) << 4 | month
    fields = struct.pack("<8s4I16xI1536sI", b"ANDROID!", kernel, ramdisk, version, HEADER_SIZE, 4, options.encode(), 0)
    assert len(fields) == HEADER_SIZE
    return fields.ljust(PAGE, b"\0")


def graphics(parts, firmware):
    archive = parts / "q3sgputest.tar.gz"
    files = sorted(firmware.glob("*")) if firmware.is_dir() else []
    if not archive.is_file() or not any(path.name == "a740v3_sqe.fw" for path in files):
        return []
    found = port.unpacked(archive)
    found += [("lib/firmware", b"", 0o40755)] + [(f"lib/firmware/{path.name}", path.read_bytes(), 0o100644) for path in files]
    return found


def build(kernel_path, modules_path, extra=(), steamos=False):
    kernel, drivers = port.built(kernel_path, modules_path)
    forbidden = words("quest3-left-out.txt")
    names = [pathlib.PurePosixPath(name).name for name, _, _ in drivers]
    found = [name for name in names if plain(name) in forbidden]
    if found:
        raise ValueError(f"must not be in the image: {found}")
    depends = dependencies(modules_path)
    order = load_order(names, depends)
    later = load_order(names, depends, ("gpucc_anorak", "msm_kgsl"), order) if extra else []
    needed = {*order, *later}
    own = [("init", (HERE / "init").read_bytes().replace(b"\r\n", b"\n"), 0o100755),
           ("bin/picture", (HERE / "prebuilt" / "picture").read_bytes(), 0o100755),
           ("lib/modules/quest3.order", ("\n".join(order) + "\n").encode(), 0o100644)]
    if steamos:
        text = lambda name: (HERE / name).read_bytes().replace(b"\r\n", b"\n")
        own += [("etc/steamos-start", text("steamos-start"), 0o100644), ("bin/steamos-status", text("steamos-status"), 0o100755),
                ("bin/q3nbd", (HERE / "prebuilt" / "q3nbd").read_bytes(), 0o100755)]
    if extra:
        own += [("lib/modules/quest3.graphics", ("\n".join(later) + "\n").encode(), 0o100644), *extra]
    own += [entry for entry in drivers if pathlib.PurePosixPath(entry[0]).name in needed]
    archive = b"".join(port.newc(*entry, number) for number, entry in enumerate(own, 0x7001)) + port.newc("TRAILER!!!", b"", 0, 0)
    linux, _ = port.alpine(LINUX.read_bytes())
    ramdisk = b"\0" * 4 + linux + gzip.compress(archive, 6, mtime=0)
    pages = lambda data: data + b"\0" * (-len(data) % PAGE)
    return header(len(kernel), len(ramdisk), OPTIONS + (STEAMOS if steamos else "")) + pages(kernel) + pages(ramdisk), order


def main():
    options = argparse.ArgumentParser(description="Makes the Quest 3's RAM test image. It is for fastboot boot only.")
    options.add_argument("--parts", type=pathlib.Path, default=HERE / "parts", help="folder with Image and modules.tar.gz of the quest3-kernel build")
    options.add_argument("--steamos", action="store_true", help="the image that starts SteamOS, with its disk on the PC (steamos.py)")
    options.add_argument("--out", type=pathlib.Path)
    chosen = options.parse_args()
    extra = graphics(chosen.parts, HERE / "firmware")
    image, order = build(chosen.parts / "Image", chosen.parts / "modules.tar.gz", extra, chosen.steamos)
    out = chosen.out or HERE / ("steamos.img" if chosen.steamos else "ram-test.img")
    out.write_bytes(image)
    print(f"{out}: {len(image) / 2**20:.1f} MiB, {len(order)} drivers, {'with' if extra else 'WITHOUT'} the graphics {'driver' if chosen.steamos else 'test'}")


if __name__ == "__main__":
    main()
