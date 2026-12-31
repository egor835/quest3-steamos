import json
import pathlib
import posixpath
import re
import struct
import subprocess
import sys

import probe

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "quest3s"))
TARGET = HERE / "tracking"
FOLDERS = ["/system/bin", "/system/lib64", "/system/etc", "/system_ext/bin", "/system_ext/lib64", "/system_ext/etc", "/vendor/bin", "/vendor/lib64", "/vendor/etc", "/vendor/dsp",
           "/vendor/lib/rfsa", "/odm/bin", "/odm/lib64", "/odm/etc", "/product/etc"]
SINGLE = ["/system/build.prop", "/vendor/build.prop"]
APEX = ["com.android.runtime", "com.android.vndk.v34", "com.android.art", "com.android.i18n", "com.android.os.statsd"]
ALSO = ["libdtofcameratal.so", "libsyncboss.so", "libtrackingengines.so"]
PERSIST = re.compile(r"calibration/(online/)?[\w.-]+\.(json|bin|txt)|pulsar/pulsar_host_address\.bin|IPD_(MIN|MID|MAX)(_ADC)?")
MANIFEST = re.compile(r"/(system|system_ext|vendor|odm)/etc/vintf/(manifest/)?[^/]*\.xml")


def port():
    source = (HERE.parent / "quest3s" / "pack_island.py").read_text(encoding="utf-8")
    names = {"__name__": "pack_island"}
    exec(compile(source.replace("from elftools.elf.elffile import ELFFile", "ELFFile = None"), "pack_island", "exec"), names)
    return names


def needed(data):
    if data[:6] != b"\x7fELF\x02\x01":
        return []
    start, size, count = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
    parts = [struct.unpack_from("<IIQQQQQQ", data, start + n * size) for n in range(count)]
    where = lambda address: next(address - part[3] + part[2] for part in parts if part[0] == 1 and part[3] <= address < part[3] + part[5])
    dynamic = next((part for part in parts if part[0] == 2), None)
    if not dynamic:
        return []
    entries = []
    for at in range(dynamic[2], dynamic[2] + dynamic[5], 16):
        kind, value = struct.unpack_from("<qQ", data, at)
        if not kind:
            break
        entries.append((kind, value))
    table = where(dict(entries).get(5, 0)) if any(kind == 1 for kind, _ in entries) else 0
    return [data[table + value:data.index(b"\0", table + value)].decode() for kind, value in entries if kind == 1]


def listing(text):
    found = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([-l])\S*\|(\d+)\|(\d+)\|(.+)", line.strip())
        if match:
            path, _, link = match[4].partition(" -> ")
            clean = lambda name: name.strip("`'\"")
            found[clean(path)] = {"type": "symlink" if match[1] == "l" else "file", "mode": int(match[2], 8), "size": int(match[3]), "target": clean(link) or None}
    return found


class Headset:
    def __init__(self, adb, serial):
        self.adb = [adb, "-s", serial]
        self.files, self.taken, self.bytes, self.problems = {}, set(), 0, []

    def shell(self, line, seconds=180):
        return probe.ask(*self.adb, "shell", line, seconds=seconds)

    def look(self):
        for folder in [*FOLDERS, *(f"/apex/{name}" for name in APEX)]:
            self.files |= listing(self.shell(f"find {folder}/ \\( -type f -o -type l \\) -exec stat -c '%A|%a|%s|%N' {{}} + 2>/dev/null").replace("//", "/"))
        for path in SINGLE:
            self.files |= listing(self.shell(f"stat -c '%A|%a|%s|%N' {path}"))

    def fetch(self, path, target, size):
        if target.is_file() and target.stat().st_size == size:
            return target.read_bytes()
        try:
            data = subprocess.run([*self.adb, "exec-out", f"cat '{path}'"], capture_output=True, timeout=300).stdout
        except subprocess.TimeoutExpired:
            data = b""
        if len(data) != size:
            self.problems.append(f"{path}: got {len(data)} of {size} bytes")
            return b""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return data

    def take(self, path, deny):
        for _ in range(10):
            entry = self.files.get(path)
            if not entry:
                self.problems.append(f"{path}: not on this headset")
                return None, b""
            if entry["type"] == "file":
                break
            self.taken.add(path)
            path = posixpath.normpath(posixpath.join(posixpath.dirname(path), entry["target"]))
        if deny.search(path):
            return None, b""
        data = self.fetch(path, TARGET / "files" / path.lstrip("/"), entry["size"])
        if path not in self.taken:
            self.taken.add(path)
            self.bytes += len(data)
            if len(self.taken) % 50 == 0:
                print(f"  {len(self.taken)} files, {self.bytes >> 20} MB")
        return path, data


def collect(headset, port):
    files, deny = headset.files, port["DENY"]
    for path, target in port["LINKS"].items():
        files[path] = {"type": "symlink", "mode": 0o777, "size": 0, "target": target}
    for folders, line in port["PROGRAMS"]:
        program = line.split()[0]

        def find(name, why):
            hit = name if name in files else next((f"{folder}/{name}" for folder in folders if f"{folder}/{name}" in files), None)
            if not hit:
                headset.problems.append(f"{program}: {name} not found (for {why})")
            return hit
        todo, seen = [], set()
        for name in line.split() + (ALSO if program.startswith("/odm/") else []):
            todo += [path for path in files if posixpath.dirname(path) == name[:-2]] if name.endswith("/*") else [find(name, "its list")]
        while todo:
            path = todo.pop()
            if not path or path in seen:
                continue
            seen.add(path)
            real, data = headset.take(path, deny)
            if real:
                seen.add(real)
                todo += [find(name, real) for name in needed(data)]
        print(f"  {program}: {len(seen)} files")
    for tree in port["TREES"]:
        for path in [path for path in files if path.startswith(tree + "/")] or [tree]:
            headset.take(path, deny)
    for model in port["MODELS"]:
        if f"/system/etc/{model}" in files:
            headset.taken.add(f"/system/etc/{model}")
    for path in list(files):
        if MANIFEST.fullmatch(path) and "matrix" not in path:
            headset.take(path, deny)


def calibration(headset):
    names = headset.shell("cd /mnt/vendor/persist && find calibration pulsar IPD_* -type f 2>/dev/null").split()
    copied = []
    for name in names:
        if PERSIST.fullmatch(name):
            source = f"/mnt/vendor/persist/{name}"
            size = headset.shell(f"stat -c %s {source}").strip()
            if size.isdigit() and headset.fetch(source, TARGET / "persist" / name, int(size)):
                copied.append(name)
    return copied


def main():
    adb = probe.locate("adb")
    if not adb:
        return "adb was not found."
    ready = probe.attached(adb, "device")
    if len(ready) != 1:
        return f"{len(ready)} headsets in Quest OS, exactly one is needed."
    headset = Headset(adb, ready[0])
    if headset.shell("getprop ro.product.device").strip() != "eureka":
        return "This is not a Quest 3."
    print("Looking at the headset's files (this only reads) ...")
    headset.look()
    print(f"  {len(headset.files)} files listed. Copying what Meta's tracking needs ...")
    collect(headset, port())
    copied = calibration(headset)
    TARGET.mkdir(exist_ok=True)
    build = headset.shell("getprop ro.build.version.incremental").strip()
    (TARGET / "inventory.json").write_text(json.dumps({"build": build, "files": headset.files, "taken": sorted(headset.taken)}, indent=0), encoding="utf-8")
    report = [f"Quest OS build {build}", f"{len(headset.taken)} files, {headset.bytes >> 20} MB", f"calibration: {', '.join(copied) or 'NONE'}", "", *(headset.problems or ["no problems"])]
    (TARGET / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report[:3]))
    print(f"{len(headset.problems)} things were not found or not readable, they are in {TARGET / 'report.txt'}." if headset.problems else "Everything was found.")
    print("The files belong to Meta and Qualcomm, and the calibration is your headset's own: keep the folder to yourself.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
