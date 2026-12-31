import struct
import sys

import capstone

data = open(sys.argv[1], "rb").read()
sections = []
at = struct.unpack_from("<Q", data, 40)[0]
size, count, names = struct.unpack_from("<HHH", data, 58)
heads = [struct.unpack_from("<IIQQQQIIQQ", data, at + size * k) for k in range(count)]
table = heads[names]
for head in heads:
    end = data.index(b"\0", table[4] + head[0])
    sections.append((data[table[4] + head[0]:end].decode(), head[3], head[4], head[5], head[1]))
text = next(s for s in sections if s[0] == ".text")
code = data[text[2]:text[2] + text[3]]
words = struct.unpack_from(f"<{len(code) // 4}I", code)


def offset(place):
    for _, first, start, length, kind in sections:
        if kind != 8 and first and first <= place < first + length:
            return start + place - first
    return None


def note(place):
    spot = offset(place)
    if spot is None:
        return ""
    raw = data[spot:spot + 90].split(b"\0")[0]
    if len(raw) > 3 and all(32 <= c < 127 or c == 10 for c in raw):
        return repr(raw.decode())
    return "floats " + " ".join(f"{x:.6g}" for x in struct.unpack_from("<4f", data, spot))


reader = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)


def show(first, last):
    pages = {}
    for step in reader.disasm(code[first - text[1]:last - text[1]], first):
        extra, args = "", step.op_str.split(", ")
        if step.mnemonic == "adrp":
            pages[args[0]] = int(args[1][1:], 16)
        elif step.mnemonic == "add" and len(args) == 3 and args[1] in pages and args[2][0] == "#":
            extra = note(pages[args[1]] + int(args[2][1:], 16))
        elif step.mnemonic == "ldr" and len(args) == 3 and args[1][1:] in pages and args[2][0] == "#":
            extra = note(pages[args[1][1:]] + int(args[2][1:-1], 16))
        print(f"{step.address:x} {step.mnemonic} {step.op_str}" + (f"  ; {extra}" if extra else ""))


def callers(target):
    for k, word in enumerate(words):
        if word & 0x7C000000 == 0x14000000:
            far = word & 0x3FFFFFF
            far -= (far & 0x2000000) << 1
            if text[1] + 4 * (k + far) == target:
                print(f"{target:x} from {text[1] + 4 * k:x} {'call' if word >> 31 else 'jump'}")


for what in sys.argv[2:]:
    kind, _, rest = what.partition(":")
    print(f"== {what}")
    if kind == "show":
        first, last = (int(x, 16) for x in rest.split("-"))
        show(first, last)
    elif kind == "calls":
        callers(int(rest, 16))
    elif kind == "names":
        rela = next(s for s in sections if s[0] == ".rela.dyn")
        found = []
        for k in range(rela[3] // 24):
            place, info, addend = struct.unpack_from("<QQq", data, rela[2] + 24 * k)
            if info == 1027 and (spot := offset(addend)):
                raw = data[spot:spot + 90].split(b"\0")[0]
                if raw.endswith((b"_vs", b"_ps", b"_gs", b"_hs", b"_ds", b"_cs", b".spv")) or rest and rest.encode() in raw:
                    found.append((place, raw.decode()))
        last = 0
        for place, name in sorted(found):
            print(f"{place:x} +{place - last:x} {name}")
            last = place
    elif kind == "find":
        for k, word in enumerate(words):
            here = text[1] + 4 * k
            if word & 0xFFC00000 in (0xF9000000, 0xF9400000) and (word >> 10 & 0xFFF) * 8 == int(rest, 16):
                print(f"{here:x} {'load' if word & 0x400000 else 'store'} x{word & 31} at x{word >> 5 & 31}+{rest}")
            if word & 0xFFC00000 in (0xB9000000, 0xB9400000) and (word >> 10 & 0xFFF) * 4 == int(rest, 16):
                print(f"{here:x} {'load' if word & 0x400000 else 'store'} w{word & 31} at x{word >> 5 & 31}+{rest}")
            if word & 0xFFC00000 in (0x39000000, 0x39400000) and (word >> 10 & 0xFFF) == int(rest, 16):
                print(f"{here:x} {'load' if word & 0x400000 else 'store'} byte w{word & 31} at x{word >> 5 & 31}+{rest}")
    elif kind == "hashes":
        import pathlib
        for file in sorted((pathlib.Path(sys.argv[1]).parent / "shaders").glob("*.spv")):
            raw, value = file.read_bytes(), 2166136261
            for word in struct.unpack(f"<{len(raw) // 4}I", raw):
                value = (value ^ word) * 16777619 & 0xFFFFFFFF
            print(f"{value:08x} {file.stem}")
