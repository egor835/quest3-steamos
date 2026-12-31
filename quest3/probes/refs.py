import struct
import sys

import capstone

data = open(sys.argv[1], "rb").read()
sections = []
at, size, count, names = struct.unpack_from("<Q", data, 40)[0], *struct.unpack_from("<HHH", data, 58)
heads = [struct.unpack_from("<IIQQQQIIQQ", data, at + size * k) for k in range(count)]
table = heads[names]
for head in heads:
    end = data.index(b"\0", table[4] + head[0])
    sections.append((data[table[4] + head[0]:end].decode(), head[3], head[4], head[5], head[1]))
text = next(s for s in sections if s[0] == ".text")


def address(offset):
    for _, place, start, length, kind in sections:
        if kind != 8 and place and start <= offset < start + length:
            return place + offset - start
    return None


wanted = {}
for word in sys.argv[2:]:
    spot = -1
    while (spot := data.find(word.encode(), spot + 1)) >= 0:
        first = data.rfind(b"\0", 0, spot) + 1
        end = data.index(b"\0", spot)
        if (place := address(first)) and end - first < 200:
            wanted[place] = data[first:end].decode(errors="replace")
code = data[text[2]:text[2] + text[3]]
words = struct.unpack_from(f"<{len(code) // 4}I", code)
pages, starts = {}, []
for k, word in enumerate(words):
    here = text[1] + 4 * k
    if word & 0x9F000000 == 0x90000000:
        far = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
        far -= (far & 0x100000) << 1
        pages[word & 31] = ((here & ~0xFFF) + (far << 12), k)
    elif word & 0xFF800000 == 0x91000000:
        base = pages.get(word >> 5 & 31)
        if base and k - base[1] < 40:
            place = base[0] + ((word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0))
            if place in wanted:
                print(f"{here:#x} uses {wanted[place]!r}")
