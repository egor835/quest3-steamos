import pathlib
import re
import struct
import sys
import tarfile


def versions(module):
    if module[:4] != b"\x7fELF":
        return {}
    table = struct.unpack_from("<Q", module, 40)[0]
    size, count, names = struct.unpack_from("<HHH", module, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", module, table + at * size) for at in range(count)]
    text = sections[names][4]
    found = {}
    for name, _, _, _, start, length, *_ in sections:
        if module[text + name:module.index(b"\0", text + name)] == b"__versions":
            for at in range(start, start + length, 64):
                found[module[at + 8:at + 64].split(b"\0")[0].decode()] = struct.unpack_from("<Q", module, at)[0] & 0xFFFFFFFF
    return found


def release(module):
    return re.search(rb"vermagic=(\S+)", module)[1].decode()


def accepted(archive):
    known, kernel = {}, None
    with tarfile.open(archive) as files:
        for item in files:
            if item.isfile() and item.name.endswith(".ko"):
                module = files.extractfile(item).read()
                known.update(versions(module))
                kernel = kernel or release(module)
    return known, kernel


def problems(module, archive):
    known, kernel = accepted(archive)
    needs = versions(module)
    wrong = [f"{name} has another version" for name, number in needs.items() if name in known and known[name] != number]
    if release(module) != kernel:
        wrong.append(f"made for {release(module)}, the kernel is {kernel}")
    if "module_layout" not in needs:
        wrong.append("no list of versions")
    return wrong, len([name for name in needs if name in known]), [name for name in needs if name not in known]


if __name__ == "__main__":
    wrong, same, unknown = problems(pathlib.Path(sys.argv[1]).read_bytes(), sys.argv[2])
    print(f"{same} functions have the same version, no other driver uses: {' '.join(unknown) or 'none'}")
    sys.exit("; ".join(wrong) or 0)
