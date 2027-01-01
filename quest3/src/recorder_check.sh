#!/bin/sh
set -e
cd "$(dirname "$0")"
out=$(mktemp -d)
${CC:-clang} -g -fsanitize=undefined -Wall -DFAKE -o "$out/check" recorder.c recorder_check.c recorder_fake.c -lpthread
for size in "3840 2160" "1920 1080" "1280 720"; do
  "$out/check" $size 40 "$out/out.h264"
  python3 - "$out/out.h264" <<'P'
import sys
data = open(sys.argv[1], "rb").read()
mark = b"\0\0\0\1"
want = mark + b"\x67\1\2\3" + mark + b"\x68\4" + b"".join(mark + bytes([0x41 if n else 0x65, n, 0x80]) for n in range(40))
sys.exit(None if data == want else f"wrong packets: {data[:60].hex()}")
P
done
rm -r "$out"
echo "Steam's calls reach the video chip"
