#!/bin/sh
set -e
cd "$(dirname "$0")"
out=$(mktemp -d)
${CC:-clang} -g -fsanitize=undefined -Wall -DFAKE -o "$out/check" decoder.c decoder_check.c decoder_fake.c -lpthread
${CC:-clang} -g -fsanitize=address,undefined -Wall -o "$out/pace" decoder_pace_check.c
"$out/pace"
python3 - "$out" <<'P'
import sys
for name, wide, high in (("big", 3840, 2160), ("small", 1280, 736)):
    with open(f"{sys.argv[1]}/{name}", "wb") as file:
        for n in range(40):
            file.write(b"\0\0\0\1" + bytes([0x02, 1, 0x80, wide // 16, (high + 15) // 16, n]) + b"\x55" * (300 + n))
            file.write(b"\0\0\0\1" + bytes([0x02, 1, 0x40]) + b"\x66" * 50)
P
for form in packed plain; do
  "$out/check" hevc $form "$out/big" 3840 2160 "$out/small" 1280 736 "$out/big" 3840 2160
done
rm -r "$out"
echo "the streaming client's calls reach the video chip"
