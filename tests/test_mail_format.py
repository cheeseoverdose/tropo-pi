#!/usr/bin/env python3
# test_mail_format.py - an email as it goes over the radio (pi/mail_format.py): packed and unpacked whole, the
# dictionary's worth, what the air time works out to, names and addresses tidied, damage caught.
#
#   python3 -m unittest discover -s tests

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import mail_format as mf  # noqa: E402


class TestPack(unittest.TestCase):
    def test_round_trip(self):
        e = {"from": "Mum <mum@example.com>", "to": ["a@example.com", "b@example.org"], "subject": "Hut tonight?",
             "date": 1765900000, "more": 120, "approve": True, "notes": ["[map.pdf, 2 MB, not sent]"],
             "text": "Hi love,\n\nAre you at the hut tonight? Weather looks fine tomorrow.\n\nxx",
             "atts": [{"name": "photo.webp", "kind": "photo", "data": b"RIFF....WEBPVP8 " + bytes(300)},
                      {"name": "route.gpx", "kind": "file", "data": mf.pack_file(b"<gpx>" * 50)}]}
        got = mf.unpack(mf.pack(e))
        for k in ("from", "to", "subject", "date", "more", "approve", "notes", "text"):
            self.assertEqual(got[k], e[k], k)
        self.assertEqual([(a["name"], a["kind"], a["data"]) for a in got["atts"]],
                         [(a["name"], a["kind"], a["data"]) for a in e["atts"]])
        self.assertEqual(mf.unpack_file(got["atts"][1]["data"]), b"<gpx>" * 50)

    def test_dictionary_helps_short_emails(self):
        text = ("Hi Mum, all good here. Walked to the hut today, the river crossing was fine. Weather forecast "
                "for tomorrow is rain, so we will stay the night. Love you xx")
        with_dict = len(mf.deflate(text.encode(), mf.DICT))
        without = len(mf.deflate(text.encode()))
        self.assertLess(with_dict, without * 0.85)
        self.assertEqual(mf.unpack(mf.pack({"subject": "Hi", "text": text}))["text"], text)

    def test_damage_caught(self):
        blob = mf.pack({"subject": "Hi", "text": "Hello there " * 20})
        for bad in (b"", b"M1", b"XX" + blob[2:], blob[:6], blob[:-1] + b"\x05"):
            with self.assertRaises(mf.FormatError):
                mf.unpack(bad)
        with self.assertRaises(mf.FormatError):
            mf.inflate(b"\xff\xff\xff\xff")

    def test_air_time(self):
        # A full piece's frame stays under the radio's 328 bytes; the budget's bytes fit their seconds
        self.assertLessEqual(mf.AX25_HEAD + mf.FRAME_HEAD + mf.PIECE, 328)
        for s in (10, 60, 150):
            n = mf.bytes_for(s)
            self.assertLessEqual(mf.air_s(n), s)
            self.assertGreater(mf.air_s(n + 2 * mf.PIECE), s)
        self.assertEqual(mf.pieces(1), 1)
        self.assertEqual(mf.pieces(mf.PIECE), 1)
        self.assertEqual(mf.pieces(mf.PIECE + 1), 2)
        # About 6.7 KB of an email in its minute on the air at 1200 baud
        self.assertTrue(6000 < mf.bytes_for(mf.EMAIL_AIR_S) < 7500)

    def test_names_and_addresses(self):
        self.assertEqual(mf.clean_name("../../etc/passwd"), "_.._etc_passwd")
        self.assertEqual(mf.clean_name(".hidden"), "hidden")
        long = "a" * 100 + ".jpeg"
        self.assertTrue(mf.clean_name(long).endswith(".jpeg"))
        self.assertLessEqual(len(mf.clean_name(long).encode()), mf.NAME_MAX)
        self.assertEqual(mf.norm_addr("Sam <Sam.Smith@Example.COM>"), "sam.smith@example.com")
        self.assertEqual(mf.parse_addrs("a@x.nz; b@y.com, a@x.nz"), ["a@x.nz", "b@y.com"])
        for bad in ("", "nobody", "a@b", "a b@c.com"):
            with self.assertRaises(ValueError):
                mf.parse_addrs(bad)


if __name__ == "__main__":
    unittest.main()
