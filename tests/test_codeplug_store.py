#!/usr/bin/env python3
# test_codeplug_store.py - the codeplug backups on the Pi (pi/codeplug_store.py): kept per radio, the same codeplug not
# kept twice (a turned VFO is the same codeplug), the newest 30, what a person recognizes one by, damaged and odd names.
#
#   python3 -m unittest discover -s tests

import gzip
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import codeplug_store as cs  # noqa: E402


def image(name=b"ZL1ABC", dmr_id=5301234, channels=3, extra=b""):
    img = bytearray(b"\xff" * cs.IMAGE_SIZE)
    img[cs.GENERAL:cs.GENERAL + 8] = name.ljust(8, b"\xff")
    img[cs.GENERAL + 8:cs.GENERAL + 12] = bytes.fromhex("%08d" % dmr_id)
    for i, at in enumerate(cs.BANK_BITMAPS):
        img[at:at + 16] = b"\x00" * 16
    img[cs.BANK0_BITMAP] = (1 << channels) - 1
    img[0x9B000:0x9B000 + len(extra)] = extra
    return img


class TestCodeplugStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cs.ROOT = os.path.join(self.tmp.name, "codeplug")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_same_new(self):
        m, new = cs.add("abc123", image(), "automatic", firmware="b0c7aef5", board="DM-32UV", now=1000)
        self.assertTrue(new)
        self.assertEqual((m["name"], m["dmr_id"], m["channels"]), ("ZL1ABC", 5301234, 3))
        meta, img = cs.read("abc123", m["id"])
        self.assertEqual(img, bytes(image()))
        # the VFO turned: the same codeplug
        vfo = image()
        vfo[cs.VFO_A[0] + 16] = 0x42
        m2, new = cs.add("abc123", vfo, "automatic", now=2000)
        self.assertFalse(new)
        self.assertEqual(m2["id"], m["id"])
        self.assertEqual(cs.backups("abc123")[0]["checked"], 2000)
        # a channel more: a new backup, newest first
        m3, new = cs.add("abc123", image(channels=4), "by hand", now=3000)
        self.assertTrue(new)
        self.assertEqual([b["id"] for b in cs.backups("abc123")], [m3["id"], m["id"]])
        self.assertEqual(cs.newest_image("abc123"), bytes(image(channels=4)))
        # another radio keeps its own
        cs.add("def456", image(name=b"ZL2XYZ"), "automatic", now=4000)
        self.assertEqual(cs.radios(), ["abc123", "def456"])
        self.assertEqual(len(cs.backups()), 3)

    def test_keep_newest(self):
        for i in range(12):
            cs.add("r1", image(extra=bytes([i + 1])), "automatic", keep=5, now=1000 + i)
        b = cs.backups("r1")
        self.assertEqual(len(b), 5)
        self.assertEqual(b[0]["time"], 1011)
        self.assertEqual(len(os.listdir(os.path.join(cs.ROOT, "r1"))), 10)

    def test_damaged_and_odd(self):
        m, _ = cs.add("r1", image(), "automatic", now=1000)
        with gzip.open(os.path.join(cs.ROOT, "r1", m["id"] + ".bin.gz"), "wb") as f:
            f.write(b"something else")
        with self.assertRaises(cs.StoreError):
            cs.read("r1", m["id"])
        for uid, bid in (("../etc", m["id"]), ("r1", "../../x"), ("r1", "20260101-000000-zzzzzzzz")):
            with self.assertRaises(cs.StoreError):
                cs.read(uid, bid)
        self.assertEqual(cs.backups("nobody"), [])
        self.assertIsNone(cs.newest_image("nobody"))

    def test_summary_blank(self):
        s = cs.summary(b"\xff" * cs.IMAGE_SIZE)
        self.assertEqual(s, {"channels": 0})


if __name__ == "__main__":
    unittest.main()
