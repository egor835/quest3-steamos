import contextlib
import io
import pathlib
import random
import struct
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
import disk
import q3s_serve

BLOCK, GIGABYTE = disk.BLOCK, disk.GIGABYTE


class DiskTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = pathlib.Path(self.temporary.name) / "rootfs.img"
        self.path.write_bytes(b"".join(struct.pack(">Q", block) * 512 for block in range(100)))

    def scribble(self, target, chance, blocks, now):
        for _ in range(200):
            count = chance.randint(1, 32)
            block = chance.randrange(blocks - count)
            if chance.random() < 0.5:
                data = chance.choice((chance.randbytes(count * BLOCK), bytes(count * BLOCK)))
                target.write(block * BLOCK, data)
                now[block * BLOCK:(block + count) * BLOCK] = data
            else:
                self.assertEqual(bytes(target.read(block * BLOCK, count * BLOCK)), bytes(now[block * BLOCK:(block + count) * BLOCK]))

    def test_goes_on_from_the_old_program(self):
        chance, now = random.Random(5), bytearray(self.path.read_bytes())
        old = q3s_serve.Disk(str(self.path))
        self.scribble(old, chance, 100, now)
        old.flush()
        old.changes.close()
        old.image.close()
        with open(f"{self.path}.changes", "ab") as file:
            file.write(b"cut off")
        now += bytes(300 * BLOCK)
        fresh = disk.Disk(self.path, 400 * BLOCK)
        self.assertEqual(fresh.read(0, 400 * BLOCK), now)
        self.scribble(fresh, chance, 400, now)
        fresh.flush()
        records = fresh.count
        fresh.close()
        for damage in (None, b"", b"\1" * 80, "short"):
            index = pathlib.Path(f"{self.path}.index")
            if damage is not None:
                index.write_bytes(index.read_bytes()[:-13] if damage == "short" else damage)
            again = disk.Disk(self.path, 400 * BLOCK)
            self.assertEqual((again.count, again.read(0, 400 * BLOCK)), (records, now))
            again.close()
            self.assertEqual(index.stat().st_size, records * 8)
        smaller = disk.Disk(self.path)
        self.assertGreater(smaller.size, 100 * BLOCK)
        smaller.close()
        self.assertEqual(self.path.read_bytes(), b"".join(struct.pack(">Q", block) * 512 for block in range(100)))

    def test_empty_blocks_take_no_room(self):
        target = disk.Disk(self.path, 400 * BLOCK)
        self.addCleanup(target.close)
        target.write(200 * BLOCK, bytes(32 * BLOCK))
        self.assertEqual(target.count, 0)
        target.write(5 * BLOCK, bytes(BLOCK))
        self.assertEqual((target.count, target.read(5 * BLOCK, BLOCK)), (1, bytes(BLOCK)))
        self.assertTrue(target.valid(399 * BLOCK, BLOCK))
        self.assertFalse(target.valid(400 * BLOCK, BLOCK))

    def test_size(self):
        self.assertEqual(disk.size_for(self.path, 70 * GIGABYTE), (59 * GIGABYTE, 59 * GIGABYTE))
        self.assertEqual(disk.size_for(self.path, 20 * GIGABYTE), (59 * GIGABYTE, 9 * GIGABYTE))
        self.assertEqual(disk.size_for(self.path, 900 * GIGABYTE), (100 * GIGABYTE, 100 * GIGABYTE))


if __name__ == "__main__":
    unittest.main()
