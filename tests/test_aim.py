#!/usr/bin/env python3
# test_aim.py - an aim for the radio's ballistic calculator (pi/aim.py): the sentence as the radio's own test reads it
# (tramper-nav-basic: tests/host/compassTest.c takes this very line), its fields left empty, what is refused, the spool
# the panel leaves it in, and whether a rangefinder is connected.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import aim  # noqa: E402


class TestSentence(unittest.TestCase):
    def test_the_radios_line(self):
        self.assertEqual(aim.sentence(41823, "P", 87.6, "T", -12.4), "$PTNBA,41823,P,87.6,T,-12.4,*52\r\n")

    def test_fields(self):
        self.assertEqual(aim.sentence(5, "P", None, "T", 3.6), "$PTNBA,5,P,,,3.6,*" +
                         aim.checksum("PTNBA,5,P,,,3.6,") + "\r\n")
        line = aim.sentence(7, "R", None, "T", -8.24, 412.55)
        self.assertTrue(line.startswith("$PTNBA,7,R,,,-8.2,412.6*"))
        self.assertTrue(aim.sentence(8, "P", 359.96, "M").startswith("$PTNBA,8,P,0.0,M,,*"))     # 360.0 is 0
        self.assertTrue(aim.sentence(123456, "P", 10.0).startswith("$PTNBA,23456,"))     # five digits at most

    def test_checksum(self):
        self.assertEqual(aim.checksum("GPGGA,"), "%02X" % (ord("G") ^ ord("P") ^ ord("G") ^ ord("G") ^ ord("A") ^
                                                           ord(",")))
        body = aim.sentence(1, "P", 1.0, "T", 1.0)[1:].split("*")[0]
        x = 0
        for ch in body:
            x ^= ord(ch)
        self.assertTrue(aim.sentence(1, "P", 1.0, "T", 1.0).endswith("*%02X\r\n" % x))

    def test_refused(self):
        for args in ((1, "P"), (1, "P", 361.0), (1, "P", -1.0), (1, "P", None, "T", 90.5), (1, "P", None, "T", None, 0),
                     (1, "P", None, "T", None, 10000), (1, "X", 10.0), (1, "P", 10.0, "Q")):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    aim.sentence(*args)


class TestSpool(unittest.TestCase):
    def test_put_peek_drop(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(aim.peek(d))
            seq = aim.put("P", 87.6, "T", -12.4, spool=d)
            j = aim.peek(d)
            self.assertEqual((j["seq"], j["source"], j["bearing"], j["ref"], j["incline"], j["range"]),
                             (seq, "P", 87.6, "T", -12.4, None))
            self.assertFalse(os.path.exists(os.path.join(d, "aim.json.part")))
            seq2 = aim.put("R", None, "T", -8.2, 412, spool=d)   # the newest only, a new number however soon
            self.assertNotEqual(seq2, seq)
            self.assertEqual(aim.peek(d)["source"], "R")
            aim.drop(d)
            self.assertIsNone(aim.peek(d))
            aim.drop(d)                                         # twice: nothing to do
            with open(os.path.join(d, "aim.json"), "w") as f:
                f.write("{not json")
            self.assertIsNone(aim.peek(d))
            with self.assertRaises(ValueError):
                aim.put("P", None, "T", None, spool=d)
            with self.assertRaises(ValueError):
                aim.put("Z", 1.0, "T", None, spool=d)

    def test_rangefinder(self):
        self.assertFalse(aim.rangefinder_connected({}))
        self.assertFalse(aim.rangefinder_connected(None))
        self.assertFalse(aim.rangefinder_connected({"rangefinder": {"connected": False}}))
        self.assertTrue(aim.rangefinder_connected({"rangefinder": {"connected": True, "name": "LRF"}}))


if __name__ == "__main__":
    unittest.main()
