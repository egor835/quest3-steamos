import importlib.machinery
import importlib.util
import pathlib
import struct
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("translator", str(HERE / "steamos-translator"))
translator = importlib.util.module_from_spec(importlib.util.spec_from_loader("translator", loader))
loader.exec_module(translator)


def stats(*rows, version=2):
    data = struct.pack("<BBH48sIII", version, 2, 112, b"FEX-2612", 64, 4096, 0)
    for number, (thread, values) in enumerate(rows):
        after = 64 + 112 * (number + 1) if number + 1 < len(rows) else 0
        data += struct.pack("<2I13Q", after, thread, *values, *[0] * (13 - len(values)))
    return data


class TranslatorTest(unittest.TestCase):
    def test_layout(self):
        found = translator.threads(stats((5, (10, 20, 30)), (6, (1, 2, 3))))
        self.assertEqual(list(found), [5, 6])
        self.assertEqual((found[5]["translating"], found[5]["unaligned"], found[6]["signals"]), (10, 30, 2))
        self.assertIsNone(translator.threads(stats(version=3)))
        self.assertIsNone(translator.threads(b""))

    def test_broken_chain_ends(self):
        data = bytearray(stats((5, (1,)), (6, (1,))))
        struct.pack_into("<I", data, 64 + 112, 64)
        self.assertEqual(len(translator.threads(bytes(data))), 2)
        struct.pack_into("<I", data, 64 + 112, 1 << 30)
        self.assertEqual(len(translator.threads(bytes(data))), 2)

    def test_shares(self):
        old = translator.threads(stats((5, (0, 0, 0)), (6, (0, 0, 0))))
        new = translator.threads(stats((5, (19200000, 0, 400)), (6, (0, 9600000, 0))))
        said = [translator.text(*line) for line in translator.lines(old, new, 2)]
        self.assertIn("all: translating 50.0 % of a core, signals 25.0 %", said[0])
        self.assertIn("200 unaligned", said[0])
        self.assertTrue(said[1].startswith("thread 5: translating 50.0 %"))


if __name__ == "__main__":
    unittest.main()
