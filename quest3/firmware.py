import pathlib
import re
import sys

import probe

HERE = pathlib.Path(__file__).resolve().parent
FOLDER = "/vendor/firmware"
WANTED = re.compile(r"a740v3_(sqe\.fw|zap\.(b\d\d|mdt|mbn|elf))|gmu_gen70200\.bin")
NEEDED = {"a740v3_sqe.fw", "a740v3_zap.mdt", "gmu_gen70200.bin"}


def main():
    adb = probe.locate("adb")
    if not adb:
        return "adb was not found."
    ready = probe.attached(adb, "device")
    if len(ready) != 1:
        return f"{len(ready)} headsets in Quest OS, exactly one is needed."
    shell = lambda line: probe.ask(adb, "-s", ready[0], "shell", line)
    if shell("getprop ro.product.device").strip() != "eureka":
        return "This is not a Quest 3."
    target = HERE / "firmware"
    target.mkdir(exist_ok=True)
    names = [name for name in shell(f"ls {FOLDER}").split() if WANTED.fullmatch(name)]
    for name in names:
        probe.ask(adb, "-s", ready[0], "pull", f"{FOLDER}/{name}", str(target / name))
        size = shell(f"stat -L -c %s {FOLDER}/{name}").strip()
        if not (target / name).is_file() or str((target / name).stat().st_size) != size:
            return f"{name} was not copied completely, please try again."
    missing = NEEDED - set(names)
    if missing:
        return f"Not on this headset: {', '.join(sorted(missing))}"
    print(f"{len(names)} files for the graphics chip copied to {target}. They belong to Qualcomm: keep the folder to yourself.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
