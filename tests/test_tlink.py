# The 70 cm link's data side (pi/tlink.py): messages cut into bursts, acknowledged, sent again, put back together;
# the file format; the radio's records. Two engines talk through radios that do what the firmware does: take a DATA
# burst to their callsign, acknowledge it at once with the blocks they kept, and hand over what they heard.
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import tlink  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def header(kind, src, dst, top, nblk=0, blen=0, burst=0, bitmap=0, level=0):
    return ("H", {"kind": kind, "level": level, "top": top, "nblk": nblk, "blen": blen, "burst": burst, "flags": 0,
                  "bitmap": bitmap, "rssi": 0, "src": src, "dst": dst})


def slot_block(slot):
    return ("B", {"idx": slot[0], "burst4": 0, "msg": slot[1], "ptype": slot[2] & 15, "mflags": slot[2] >> 4,
                  "offset": slot[3] | slot[4] << 8 | slot[5] << 16, "total": slot[6] | slot[7] << 8 | slot[8] << 16,
                  "data": bytes(slot[10:10 + slot[9]])})


class Air:
    """Two stations' radios. lose(burst count, block index) -> True drops that block; quiet: no acknowledgement"""

    def __init__(self):
        self.clock = Clock()
        self.a = tlink.Engine(now=self.clock, rand=lambda: 0.0)
        self.b = tlink.Engine(now=self.clock, rand=lambda: 0.5)
        self.a.set_call("zl1aaa-7")
        self.b.set_call("ZL2BBB")
        self.tops = {id(self.a): tlink.L_SHARED, id(self.b): 6}
        self.lose = lambda n, i: False
        self.lose_ack = lambda n: False
        self.bursts = []
        self.events = {id(self.a): [], id(self.b): []}

    def step(self, src, dst):
        """One burst of src's, if it has one: on the air, heard by dst's radio, acknowledged"""
        b = src.next_burst()
        if b is None:
            return False
        n = len(self.bursts)
        self.bursts.append(b)
        src.burst_taken()
        src.burst_result(True)
        recs = [header(b["kind"], src.mycall, b["dst"], self.tops[id(src)], len(b["slots"]), b["blen"], b["no"])]
        bitmap = 0
        mine = b["dst"] in (dst.mycall, tlink.CALL_ALL)
        for i, s in enumerate(b["slots"]):
            self.assert_slot(s, b["blen"])
            if mine and not self.lose(n, i):
                recs.append(slot_block(s))
                bitmap |= 1 << i
        dst.records(recs)
        if b["kind"] == tlink.K_DATA and b["dst"] == dst.mycall and not self.lose_ack(n):
            src.records([header(tlink.K_ACK, dst.mycall, src.mycall, self.tops[id(dst)], burst=b["no"], bitmap=bitmap)])
        for e in (src, dst):
            self.events[id(e)] += e.events()
        return True

    @staticmethod
    def assert_slot(s, blen):
        off, total = s[3] | s[4] << 8 | s[5] << 16, s[6] | s[7] << 8 | s[8] << 16
        assert s[9] == len(s) - 10 == min(blen - tlink.OVER, total - off), (s[:10], blen)

    def run(self, src, dst, limit=400):
        n = 0
        while src.busy() and n < limit:
            if not self.step(src, dst):
                self.clock.t += 0.5
                src.tick()
                self.events[id(src)] += src.events()
            n += 1
        return n


class TestFormats(unittest.TestCase):
    def test_file_round_trip_and_names(self):
        blob = bytes(range(256)) * 3
        name, data = tlink.unpack_file(tlink.pack_file("../../etc/hut book.JPG", blob))
        self.assertEqual((name, data), ("hut book.JPG", blob))
        self.assertEqual(tlink.unpack_file(tlink.pack_file("", b"x"))[0], "file")
        long = tlink.pack_file("n" * 90 + ".gpx", b"x")
        self.assertLessEqual(long[1], tlink.NAME_MAX)
        self.assertTrue(tlink.unpack_file(long)[0].endswith(".gpx"))
        bad = bytearray(tlink.pack_file("a.txt", b"hello"))
        bad[-1] ^= 1
        with self.assertRaises(ValueError):
            tlink.unpack_file(bytes(bad))
        with self.assertRaises(ValueError):
            tlink.unpack_file(b"\x02\x00")

    def test_callsigns(self):
        self.assertEqual(tlink.norm_call(" zl1abc-0 "), "ZL1ABC")
        self.assertEqual(tlink.norm_call("zl1abc-15"), "ZL1ABC-15")
        for bad in ("", "ZL1ABCDE", "ZL1-16", "ZL 1A", "ZL1A-x"):
            with self.assertRaises(ValueError):
                tlink.norm_call(bad)

    def test_records(self):
        h = bytes([1, 0, 6, 2, 127, 9, 0, 5, 0, 71]) + b"ZL2BBB".ljust(10, b"\0") + b"ZL1AAA-7".ljust(10, b"\0")
        blk = bytes([1, 9, 33, 4, 0, 100, 0, 0, 150, 0, 0, 3]) + b"abc"
        raw = bytes([2, ord("H"), len(h)]) + h + bytes([ord("B"), len(blk)]) + blk
        recs = tlink.parse_records(raw)
        self.assertEqual(recs[0][1]["src"], "ZL2BBB")
        self.assertEqual((recs[0][1]["dst"], recs[0][1]["top"], recs[0][1]["bitmap"], recs[0][1]["rssi"]),
                         ("ZL1AAA-7", 6, 5, 71))
        self.assertEqual((recs[1][1]["offset"], recs[1][1]["total"], recs[1][1]["data"]), (100, 150, b"abc"))
        self.assertEqual(tlink.parse_records(b"\0"), [])
        with self.assertRaises(IndexError):
            tlink.parse_records(raw[:-2])

    def test_slot(self):
        s = tlink.encode_slot(2, 7, tlink.PT_FILE, 70000, 70050, b"x" * 50)
        self.assertEqual(struct.unpack("<BBB", s[:3]), (2, 7, 4))
        self.assertEqual(s[3] | s[4] << 8 | s[5] << 16, 70000)
        self.assertEqual((s[9], len(s)), (50, 60))


class TestEngine(unittest.TestCase):
    def test_text_delivered(self):
        air = Air()
        h = air.a.send("zl2bbb", tlink.PT_TEXT, "Tea is on at the hut".encode())
        air.run(air.a, air.b)
        self.assertEqual(len(air.bursts), 1)
        self.assertEqual(air.bursts[0]["blen"], 20 + tlink.OVER)       # a short block for a short message
        self.assertIn(("deliver", "ZL1AAA-7", "ZL2BBB", tlink.PT_TEXT, b"Tea is on at the hut", air.bursts[0]["slots"][0][1]),
                      air.events[id(air.b)])
        self.assertEqual(air.events[id(air.a)][-1][:3], ("progress", h, tlink.DELIVERED))
        self.assertFalse(air.a.busy())

    def test_file_first_burst_short_then_full(self):
        air = Air()
        blob = os.urandom(1234)
        air.a.send("ZL2BBB", tlink.PT_FILE, tlink.pack_file("pic.jpg", blob))
        air.run(air.a, air.b)
        sizes = [len(b["slots"]) for b in air.bursts]
        self.assertEqual(sizes[0], tlink.FIRST_BLOCKS)                  # a station not heard from yet
        self.assertTrue(all(n == 4 for n in sizes[1:-1]))
        got = [e for e in air.events[id(air.b)] if e[0] == "deliver"]
        self.assertEqual(len(got), 1)
        self.assertEqual(tlink.unpack_file(got[0][4]), ("pic.jpg", blob))

    def test_lost_blocks_go_again(self):
        air = Air()
        blob = bytes(i * 3 & 255 for i in range(950))
        air.lose = lambda n, i: (n, i) in ((0, 1), (2, 0), (2, 3))
        air.a.send("ZL2BBB", tlink.PT_FILE, blob)
        air.run(air.a, air.b)
        got = [e for e in air.events[id(air.b)] if e[0] == "deliver"]
        self.assertEqual([g[4] for g in got], [blob])
        self.assertTrue(any(b["flags"] & tlink.FLAG_RETRY for b in air.bursts))
        self.assertEqual(air.events[id(air.a)][-1][2], tlink.DELIVERED)

    def test_ack_lost_then_no_duplicate(self):
        air = Air()
        air.lose_ack = lambda n: n == 0
        air.a.send("ZL2BBB", tlink.PT_TEXT, b"one")
        air.run(air.a, air.b)
        self.assertEqual(len(air.bursts), 2)                             # sent again after the wait
        self.assertEqual(len([e for e in air.events[id(air.b)] if e[0] == "deliver"]), 1)
        self.assertEqual(air.events[id(air.a)][-1][2], tlink.DELIVERED)

    def test_ack_read_before_the_radio_says_the_burst_ended(self):
        # The other radio answers a quarter second after our burst: its acknowledgement can be among the records
        # before the radio's POLL says the burst went. It counts, and the late "it went" changes nothing
        clock = Clock()
        e = tlink.Engine(now=clock, rand=lambda: 0.0)
        e.set_call("ZL1AAA")
        h = e.send("ZL2BBB", tlink.PT_TEXT, b"x" * 150)
        b = e.next_burst()
        e.burst_taken()
        e.records([header(tlink.K_ACK, "ZL2BBB", "ZL1AAA", 6, burst=(b["no"] + 1) & 255, bitmap=3)])   # another burst's
        self.assertIsNone(e.next_burst())
        e.records([header(tlink.K_ACK, "ZL2BBB", "ZL1AAA", 6, burst=b["no"], bitmap=3)])
        self.assertEqual([ev[:5] for ev in e.events()], [("progress", h, tlink.SENDING, 0, 150),
                                                         ("progress", h, tlink.DELIVERED, 150, 150)])
        e.burst_result(True)
        e.burst_result(False)
        clock.t += 60
        e.tick()
        self.assertEqual(e.events(), [])
        self.assertFalse(e.busy())
        # a burst not handed to the radio yet is nobody's to acknowledge
        h = e.send("ZL2BBB", tlink.PT_TEXT, b"y")
        b = e.next_burst()
        e.records([header(tlink.K_ACK, "ZL2BBB", "ZL1AAA", 6, burst=b["no"], bitmap=1)])
        self.assertTrue(e.busy())

    def test_nobody_there_fails(self):
        air = Air()
        air.lose_ack = lambda n: True
        air.lose = lambda n, i: True
        h = air.a.send("ZL2BBB", tlink.PT_TEXT, b"hello?")
        air.run(air.a, air.b)
        self.assertEqual(len(air.bursts), tlink.MAX_TRIES)
        last = air.events[id(air.a)][-1]
        self.assertEqual(last[:3], ("progress", h, tlink.FAILED))
        self.assertIn("didn't acknowledge", last[5])

    def test_to_everyone_once_unacknowledged(self):
        air = Air()
        air.a.send("QST", tlink.PT_TEXT, b"Net at 8 on the link " * 30)
        air.run(air.a, air.b)
        self.assertTrue(all(b["kind"] == tlink.K_UI for b in air.bursts))
        self.assertEqual(sum(len(b["slots"]) for b in air.bursts), 7)
        self.assertEqual(air.events[id(air.a)][-1][2], tlink.SENT)
        self.assertEqual(len([e for e in air.events[id(air.b)] if e[0] == "deliver"]), 1)

    def test_radio_cannot_send_and_refusal(self):
        air = Air()
        h = air.a.send("ZL2BBB", tlink.PT_TEXT, b"x")
        for _ in range(tlink.MAX_TRIES):
            air.clock.t += 5
            self.assertIsNotNone(air.a.next_burst())
            air.a.burst_taken()
            air.a.burst_result(False)
        self.assertEqual(air.a.events()[-1][:3], ("progress", h, tlink.FAILED))
        h = air.a.send("ZL2BBB", tlink.PT_TEXT, b"y")
        air.clock.t += 5
        self.assertIsNotNone(air.a.next_burst())
        air.a.burst_refused("the radio has no callsign")
        self.assertEqual(air.a.events()[-1][2:6:3], (tlink.FAILED, "the radio has no callsign"))
        self.assertFalse(air.a.busy())

    def test_no_callsign_nothing_goes(self):
        e = tlink.Engine()
        e.send("ZL2BBB", tlink.PT_TEXT, b"x")
        self.assertIsNone(e.next_burst())
        with self.assertRaises(ValueError):
            e.send("ZL2BBB", tlink.PT_TEXT, b"")
        with self.assertRaises(ValueError):
            e.send("not a call!", tlink.PT_TEXT, b"x")

    def test_peers_and_speeds(self):
        air = Air()
        air.a.send("ZL2BBB", tlink.PT_TEXT, b"hi")
        air.run(air.a, air.b)
        pa, pb = air.a.peer_list(), air.b.peer_list()
        self.assertEqual((pa[0]["call"], pa[0]["top"], pa[0]["name"]), ("ZL2BBB", 6, "15 kbit/s"))
        self.assertEqual((pb[0]["call"], pb[0]["top"]), ("ZL1AAA-7", tlink.L_SHARED))
        air.clock.t += 4000
        self.assertEqual(air.a.peer_list(), [])

    def test_blocks_of_other_sizes_and_stale_partials(self):
        # A faster radio cuts a message its own way: any offsets, put together by where they go
        e = tlink.Engine(now=Clock())
        e.set_call("ZL1AAA-7")
        msg = bytes(range(200)) + b"tail"
        e.records([header(tlink.K_DATA, "ZL2BBB", "ZL1AAA-7", 6, 2, 90, 1),
                   ("B", {"idx": 1, "burst4": 1, "msg": 4, "ptype": tlink.PT_TEXT, "mflags": 0, "offset": 63,
                          "total": len(msg), "data": msg[63:126]}),
                   ("B", {"idx": 0, "burst4": 1, "msg": 4, "ptype": tlink.PT_TEXT, "mflags": 0, "offset": 0,
                          "total": len(msg), "data": msg[:63]})])
        self.assertFalse([x for x in e.events() if x[0] == "deliver"])
        e.records([header(tlink.K_DATA, "ZL2BBB", "ZL1AAA-7", 6, 1, 127, 2),
                   ("B", {"idx": 0, "burst4": 2, "msg": 4, "ptype": tlink.PT_TEXT, "mflags": 0, "offset": 126,
                          "total": len(msg), "data": msg[126:]})])
        self.assertEqual([x[4] for x in e.events() if x[0] == "deliver"], [msg])
        # Half a message, then nothing for ten minutes: dropped
        e.records([header(tlink.K_DATA, "ZL2BBB", "ZL1AAA-7", 6, 1, 127, 3),
                   ("B", {"idx": 0, "burst4": 3, "msg": 5, "ptype": tlink.PT_TEXT, "mflags": 0, "offset": 0,
                          "total": 300, "data": b"z" * 100})])
        self.assertEqual(len(e.asm), 1)
        e.now.t += tlink.PARTIAL_S + 1
        e.tick()
        self.assertEqual(e.asm, {})

    def test_air_time_estimate(self):
        self.assertAlmostEqual(tlink.air_s(100), 1.048 + 1.616, places=2)       # a block, and a burst's overheads
        self.assertGreater(tlink.air_s(20000), 200)
        self.assertLess(tlink.air_s(20000), 320)

    def test_time_on_the_air(self):
        # a burst: the lead-in, the header, its blocks; a message: a short first burst, then full ones
        self.assertAlmostEqual(tlink.burst_air_s(4, 127), 0.3 + 0.208 + 4 * 1.048, places=3)
        self.assertAlmostEqual(tlink.least_air_s(1), 0.3 + 0.208 + (64 + 16 * 28) / 2000.0, places=3)
        self.assertAlmostEqual(tlink.least_air_s(101), tlink.burst_air_s(2, 127), places=3)   # both as long as the longest
        self.assertAlmostEqual(tlink.least_air_s(600), tlink.burst_air_s(2, 127) + tlink.burst_air_s(4, 127), places=3)
        self.assertAlmostEqual(tlink.least_air_s(600, first=4), tlink.burst_air_s(4, 127) + tlink.burst_air_s(2, 127), places=3)

    def test_its_time_on_the_air_at_most(self):
        # what couldn't fit even with nothing lost isn't taken
        air = Air()
        with self.assertRaises(ValueError) as cm:
            air.a.send("ZL2BBB", tlink.PT_FILE, bytes(15000))
        self.assertIn("2 min 30 s", str(cm.exception))
        self.assertFalse(air.a.busy())
        # what fits goes, and says how long it was on the air
        blob = os.urandom(8192)
        h = air.a.send("ZL2BBB", tlink.PT_FILE, blob)
        air.run(air.a, air.b)
        last = air.events[id(air.a)][-1]
        self.assertEqual(last[:5], ("progress", h, tlink.DELIVERED, 8192, 8192))
        self.assertAlmostEqual(last[6], tlink.least_air_s(8192, first=2), delta=0.11)
        self.assertLess(last[6], 100)
        # one that keeps losing blocks stops by itself before its bursts add up to more
        air = Air()
        air.lose = lambda n, i: i in (1, 3)
        h = air.a.send("ZL2BBB", tlink.PT_FILE, os.urandom(10240))
        air.run(air.a, air.b, limit=2500)
        last = air.events[id(air.a)][-1]
        self.assertEqual(last[:3], ("progress", h, tlink.FAILED))
        self.assertIn("wouldn't fit in 2 min 30 s", last[5])
        self.assertLessEqual(last[6], tlink.AIR_MAX_S)
        self.assertGreater(last[6], tlink.AIR_MAX_S - 5)
        on_air = sum(tlink.burst_air_s(len(b["slots"]), b["blen"]) for b in air.bursts)
        self.assertAlmostEqual(on_air, last[6], delta=0.11)
        self.assertEqual([e for e in air.events[id(air.b)] if e[0] == "deliver"], [])
        # a burst the radio couldn't send wasn't on the air: it doesn't count
        e = tlink.Engine(now=Clock(), rand=lambda: 0.0)
        e.set_call("ZL1AAA")
        h = e.send("ZL2BBB", tlink.PT_TEXT, b"x")
        e.next_burst()
        e.burst_taken()
        e.burst_result(False)
        e.cancel(h)
        self.assertEqual(e.events()[-1][6], 0.0)

    def test_pictures_by_their_first_bytes(self):
        self.assertEqual(tlink.image_type(b"\xff\xd8\xff\xe0" + bytes(20)), "image/jpeg")
        self.assertEqual(tlink.image_type(b"\x89PNG\r\n\x1a\n" + bytes(20)), "image/png")
        self.assertEqual(tlink.image_type(b"RIFF\x10\x00\x00\x00WEBPVP8 "), "image/webp")
        self.assertEqual(tlink.image_type(b"GIF89a" + bytes(20)), "image/gif")
        for other in (b"", b"<svg xmlns", b"<html>", b"RIFF\x10\x00\x00\x00WAVE", b"%PDF-1.4"):
            self.assertIsNone(tlink.image_type(other))


if __name__ == "__main__":
    unittest.main()
