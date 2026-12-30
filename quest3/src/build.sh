#!/bin/sh
set -e
cd "$(dirname "$0")"
clang --target=aarch64-linux-gnu -O2 -Wall -Wextra -ffreestanding -fno-stack-protector -fno-builtin -static -nostdlib -fuse-ld=lld \
  -idirafter "${HEADERS:-/usr/include}" -idirafter "${HEADERS:-/usr/include}/$(uname -m)-linux-gnu" -Wl,-z,noexecstack -Wl,--build-id=none -s -o ../prebuilt/picture picture.c
