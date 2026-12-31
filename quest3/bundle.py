import struct

try:
    from compression.zstd import decompress as unzstd
except ImportError:
    try:
        import zstandard

        def unzstd(data):
            return zstandard.ZstdDecompressor().decompressobj().decompress(data)
    except ImportError:
        unzstd = None

INDEX, ZSTD = 0x96824d9c7b129ff9, 6


class Squash:
    def __init__(self, path):
        self.f = open(path, "rb")
        sb = self.f.read(96)
        if sb[:4] != b"hsqs":
            raise ValueError("%s: not a squashfs bundle (verity or crypt bundles are not supported)" % path)
        (_, _, _, self.bs, self.frags, comp, _, _, _, major, _, self.root, _, _, _, self.inode_start,
         self.dir_start, self.frag_start, _) = struct.unpack("<IIIIIHHHHHHQQQQQQQQ", sb[:96])
        if major != 4 or comp != ZSTD:
            raise ValueError("squashfs v%d compression %d: only v4 zstd is supported" % (major, comp))
        self.inodes = self.table(self.inode_start, self.dir_start)
        self.dirs = self.table(self.dir_start, self.frag_start)

    def meta(self, pos):
        self.f.seek(pos)
        h = struct.unpack("<H", self.f.read(2))[0]
        n = h & 0x7FFF
        raw = self.f.read(n)
        return (raw if h & 0x8000 else unzstd(raw)), pos + 2 + n

    def table(self, start, end):
        out, starts, pos = bytearray(), {}, start
        while pos < end:
            starts[pos - start] = len(out)
            d, nxt = self.meta(pos)
            out += d
            pos = nxt
        return bytes(out), starts

    def data(self, pos, size):
        self.f.seek(pos)
        raw = self.f.read(size & 0xFFFFFF)
        return raw if size & 0x1000000 else unzstd(raw)

    def fragment(self, idx):
        self.f.seek(self.frag_start + 8 * (idx // 512))
        ptr = struct.unpack("<Q", self.f.read(8))[0]
        ents, _ = self.meta(ptr)
        start, size = struct.unpack_from("<QI", ents, 16 * (idx % 512))
        return start, size

    def read_root_file(self, name):
        buf, starts = self.dirs
        ibuf, istarts = self.inodes
        ino = istarts[self.root >> 16] + (self.root & 0xFFFF)
        typ = struct.unpack_from("<H", ibuf, ino)[0]
        if typ == 1:
            start, _, size, off = struct.unpack_from("<IIHH", ibuf, ino + 16)
        elif typ == 8:
            _, size, start, _, _, off = struct.unpack_from("<IIIIHH", ibuf, ino + 16)
        else:
            raise ValueError("squashfs: root is not a directory")
        p, end = starts[start] + off, starts[start] + off + size - 3
        want, found = name.encode(), None
        while p < end and found is None:
            count, start, _ = struct.unpack_from("<III", buf, p)
            p += 12
            for _ in range(count + 1):
                eoff, _, _, nlen = struct.unpack_from("<HhHH", buf, p)
                n = buf[p + 8:p + 9 + nlen]
                p += 8 + nlen + 1
                if n == want:
                    found = (start << 16) | eoff
                    break
        if found is None:
            raise ValueError("%s not in the bundle" % name)
        o = istarts[found >> 16] + (found & 0xFFFF)
        typ = struct.unpack_from("<H", ibuf, o)[0]
        if typ == 2:
            blocks_at, (start, frag, foff, size) = o + 32, struct.unpack_from("<IIII", ibuf, o + 16)
        elif typ == 9:
            start, size, _, _, frag, foff, _ = struct.unpack_from("<QQQIIII", ibuf, o + 16)
            blocks_at = o + 56
        else:
            raise ValueError("%s: not a regular file (inode type %d)" % (name, typ))
        nblk = size // self.bs if frag != 0xFFFFFFFF else -(-size // self.bs)
        out, pos = bytearray(), start
        for i in range(nblk):
            sz = struct.unpack_from("<I", ibuf, blocks_at + 4 * i)[0]
            out += self.data(pos, sz) if sz & 0xFFFFFF else bytes(self.bs)
            pos += sz & 0xFFFFFF
        if frag != 0xFFFFFFFF:
            fstart, fsize = self.fragment(frag)
            out += self.data(fstart, fsize)[foff:foff + size - len(out)]
        return bytes(out[:size])


def read_bundle(raucb):
    s = Squash(raucb)
    try:
        return s.read_root_file("manifest.raucm").decode(), s.read_root_file("rootfs.img.caibx")
    finally:
        s.f.close()


def chunks(index):
    size, kind = struct.unpack_from("<QQ", index, 0)
    if kind != INDEX:
        raise ValueError("this is not a list of chunks")
    at, before, found = size + 16, 0, []
    while at + 40 <= len(index):
        end = struct.unpack_from("<Q", index, at)[0]
        if end <= before:
            break
        found.append((before, end - before, index[at + 8:at + 40].hex()))
        before, at = end, at + 40
    return before, found
