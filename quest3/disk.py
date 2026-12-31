import array
import os
import pathlib
import shutil
import struct
import sys

BLOCK = 4096
RECORD = 8 + BLOCK
GIGABYTE = 1 << 30
LARGEST, LEFT_FREE = 100 * GIGABYTE, 10 * GIGABYTE
NUMBER = struct.Struct(">Q")
EMPTY = bytes(BLOCK)


class Disk:
    def __init__(self, path, size=None):
        path = str(path)
        self.image = open(path, "rb", buffering=0)
        self.image_size = os.fstat(self.image.fileno()).st_size
        self.size = max(size or 0, self.image_size)
        open(path + ".changes", "ab").close()
        open(path + ".index", "ab").close()
        self.changes = open(path + ".changes", "r+b", buffering=0)
        self.index = open(path + ".index", "r+b", buffering=0)
        self.count = os.path.getsize(path + ".changes") // RECORD
        blocks = self.known()
        self.size = max(self.size, (max(blocks) + 1) * BLOCK if blocks else 0)
        self.where = array.array("I", bytes(4 * (self.size // BLOCK)))
        for number, block in enumerate(blocks, 1):
            self.where[block] = number

    def known(self):
        blocks = array.array("Q")
        stored = self.index.read(self.count * 8) if self.count else b""
        blocks.frombytes(stored[:len(stored) // 8 * 8])
        if sys.byteorder == "little":
            blocks.byteswap()
        last = len(blocks)
        if any(self.number(at) != blocks[at] for at in {0, last // 3, last // 2, last - 1} if 0 <= at < last):
            blocks, last = array.array("Q"), 0
        if last < self.count:
            if self.count - last > 100000:
                print(f"Making an index of SteamOS's changes, once: {(self.count - last) * BLOCK >> 20} MB ...", flush=True)
            fresh = array.array("Q", (self.number(at) for at in range(last, self.count)))
            blocks.extend(fresh)
            self.index.seek(last * 8)
            self.index.truncate()
            self.put(self.index, b"".join(map(NUMBER.pack, fresh)))
        return blocks

    def close(self):
        for file in (self.image, self.changes, self.index):
            file.close()

    def number(self, at):
        self.changes.seek(at * RECORD)
        return NUMBER.unpack(self.changes.read(8))[0]

    @staticmethod
    def put(file, data):
        view = memoryview(data)
        while view:
            view = view[file.write(view):]

    @staticmethod
    def take(file, at, count):
        file.seek(at)
        data = file.read(count)
        while len(data) < count:
            more = file.read(count - len(data))
            if not more:
                raise OSError(f"{file.name} ends too early")
            data += more
        return data

    def valid(self, offset, length):
        return offset % BLOCK == 0 and length % BLOCK == 0 and offset + length <= self.size

    def original(self, offset, length):
        there = max(0, min(length, self.image_size - offset))
        return (self.take(self.image, offset, there) if there else b"") + bytes(length - there)

    def read(self, offset, length):
        first, last = offset // BLOCK, (offset + length) // BLOCK
        parts, block = [], first
        while block < last:
            record, end = self.where[block], block + 1
            if record:
                while end < last and self.where[end] == record + end - block:
                    end += 1
                data = self.take(self.changes, (record - 1) * RECORD, (end - block) * RECORD)
                parts += [data[at + 8:at + RECORD] for at in range(0, len(data), RECORD)]
            else:
                while end < last and not self.where[end]:
                    end += 1
                parts.append(self.original(block * BLOCK, (end - block) * BLOCK))
            block = end
        return b"".join(parts)

    def write(self, offset, data):
        fresh, blocks = [], []
        for at in range(0, len(data), BLOCK):
            block, piece = (offset + at) // BLOCK, data[at:at + BLOCK]
            record = self.where[block]
            if record:
                self.changes.seek((record - 1) * RECORD + 8)
                self.put(self.changes, piece)
            elif block * BLOCK < self.image_size or piece != EMPTY:
                blocks.append(block)
                fresh.append(NUMBER.pack(block) + piece)
        if fresh:
            self.changes.seek(self.count * RECORD)
            self.put(self.changes, b"".join(fresh))
            self.index.seek(self.count * 8)
            self.put(self.index, b"".join(map(NUMBER.pack, blocks)))
            for block in blocks:
                self.count += 1
                self.where[block] = self.count

    def flush(self):
        os.fsync(self.changes.fileno())
        os.fsync(self.index.fileno())


def size_for(path, free=None):
    path = pathlib.Path(path)
    known = path.with_name(path.name + ".size")
    image = path.stat().st_size
    try:
        before = int(known.read_text())
    except (OSError, ValueError):
        before = image
    changes = path.with_name(path.name + ".changes")
    used = changes.stat().st_size if changes.exists() else 0
    if free is None:
        free = shutil.disk_usage(path.parent).free
    possible = min(LARGEST, (used + free - LEFT_FREE) * 99 // 100) // GIGABYTE * GIGABYTE
    size = max(before, image, possible)
    known.write_text(str(size))
    return size, possible
