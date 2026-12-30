import pathlib
import re
import sys

CONFIG = pathlib.Path(__file__).resolve().parent.parent / "config"
MUST_BE_OFF = ["META_SWD_DIRECTFD", "META_SWD_DEBUG", "USB_PDFU"]
MUST_BE_ON = """
DEVTMPFS USER_NS PID_NS IPC_NS SYSVIPC FHANDLE BTRFS_FS BLK_DEV_NBD USB_CONFIGFS_ACM USB_CONFIGFS_NCM
AK09973 AS5510 REGULATOR_SGM62110 SND_SOC_AK4333 SND_SOC_MAX98388 CHARGER_CYPD3177 QCOM_KGSL SYNCBOSS_SPI
""".split()


def plain(name):
    return re.sub(r"\.ko$", "", pathlib.PurePath(name).name).replace("-", "_")


def words(name):
    return {plain(word) for word in (CONFIG / name).read_text().split()}


def check_config(path):
    settings = dict(re.findall(r"^CONFIG_(\w+)=(.*)$", pathlib.Path(path).read_text(), re.M))
    problems = [f"{name} must be off" for name in MUST_BE_OFF if name in settings]
    problems += [f"{name} is missing" for name in MUST_BE_ON if settings.get(name) not in ("y", "m")]
    if 'eureka' not in settings.get("META_DTS_DIR", ""):
        problems.append("these are not the settings of a Quest 3")
    return problems


def check_modules(stage, builtin):
    left_out = words("quest3-left-out.txt")
    removed = [path for path in pathlib.Path(stage).rglob("*.ko") if plain(path) in left_out]
    for path in removed:
        path.unlink()
    print("left out:", " ".join(sorted(plain(path) for path in removed)) or "nothing")
    have = {plain(path) for path in pathlib.Path(stage).rglob("*.ko")}
    have |= {plain(line) for line in pathlib.Path(builtin).read_text().split()}
    missing = sorted(words("quest3-modules.txt") - left_out - have)
    print(f"{len(have)} drivers")
    return [f"driver {name} is missing" for name in missing]


def main():
    kind, *paths = sys.argv[1:]
    problems = {"config": check_config, "modules": check_modules}[kind](*paths)
    for problem in problems:
        print("PROBLEM:", problem)
    print(kind, "failed" if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
