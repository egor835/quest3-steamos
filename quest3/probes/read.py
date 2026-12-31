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
