# Messages and files over the 70 cm link, the Pi's side end to end (pi/radio_tlink.py, pi/tlink.py, pi/link_store.py):
# two Pis, each with a radio on its cable that does what the firmware's LINK command does (docs/spec/link-data.md):
# keeps data mode on while asked, takes PUT pieces into its staging area, checks and queues a SEND, hands over every
# header heard and the blocks of bursts to its callsign, and acknowledges those bursts itself.
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import link_store   # noqa: E402
import radio_tlink  # noqa: E402
import tlink        # noqa: E402


class LinkError(Exception):
    pass


class Radio:
    """The firmware's side of LINK, as its spec has it"""

    def __init__(self, call, air, top=0):
        self.call, self.air, self.top = call, air, top
        self.hz = 432650000         # the link's channel, as its APRS settings have it
        self.on = False
        self.on_channel = True
        self.stage = bytearray(4 * 112)
        self.queued = None
        self.ring = []
        self.last, self.serial = 0, 0
        self.counts = dict(headers=0, blocks=0, bad=0, sent=0, taken=0, acks=0, lost=0)
        self.requests = []
        air.radios.append(self)

    def request(self, cmd, payload=b""):
        if cmd == radio_tlink.APRS:     # its APRS settings: the link's channel set (debuglink.md, APRS SET)
            op, field, value = struct.unpack("<BBI", payload)
            assert (op, field) == (radio_tlink.APRS_OP_SET, radio_tlink.APRS_F_LINK_HZ), (op, field)
            self.hz = value or 432650000
            return b""
        assert cmd == radio_tlink.LINK and len(payload) <= 64, (cmd, len(payload))
        self.requests.append(payload[0])
        op = payload[0]
        if op == radio_tlink.OP_POLL:
            if payload[1] == radio_tlink.ASK_ON:
                self.on = True
            elif payload[1] == radio_tlink.ASK_OFF:
                self.on, self.queued, self.ring = False, None, []
            flags = (1 if self.on else 0) | (2 if self.on and self.on_channel else 0) | (4 if self.on_channel else 0) | \
                (8 if self.queued else 0)
            c = self.counts
            call = self.call.encode()
            return struct.pack("<BBIHBBBB7IBBBB", 1, flags, self.hz, sum(len(r) for r in self.ring), self.last,
                               self.serial, 4, 100, c["headers"], c["blocks"], c["bad"], c["sent"], c["taken"],
                               c["acks"], c["lost"], self.top, 0, 0, len(call)) + call
        if op == radio_tlink.OP_READ:
            out, n = b"", 0
            while self.ring and len(out) + len(self.ring[0]) <= 1000:
                out += self.ring.pop(0)
                n += 1
            return bytes([n]) + out
        if op == radio_tlink.OP_PUT:
            (at,) = struct.unpack_from("<H", payload, 1)
            data = payload[3:]
            if not self.on or self.queued or at + len(data) > len(self.stage):
                raise LinkError("refused")
            self.stage[at:at + len(data)] = data
            return b""
        if op == radio_tlink.OP_SEND:
            kind, burst, flags, nblk, blen = payload[1:6]
            dst = payload[6:].decode()
            if not self.on:
                return bytes([radio_tlink.SEND_OFF])
            if not self.call:
                return bytes([radio_tlink.SEND_NO_CALL])
            if self.queued:
                return bytes([radio_tlink.SEND_BUSY])
            blocks = []
            for i in range(nblk):
                s = self.stage[i * 112:(i + 1) * 112]
                off, total = s[3] | s[4] << 8 | s[5] << 16, s[6] | s[7] << 8 | s[8] << 16
                if kind not in (1, 2) or not 1 <= nblk <= 4 or not 28 <= blen <= 127 or total == 0 or off >= total or \
                        s[9] != min(blen - 27, total - off) or (s[2] & 15) == 0:
                    return bytes([radio_tlink.SEND_BAD])
                blocks.append(bytes([s[0], burst & 15, s[1], s[2] & 15, s[2] >> 4]) + bytes(s[3:9]) + bytes([s[9]]) +
                              bytes(s[10:10 + s[9]]))
            self.queued = {"kind": kind, "dst": dst, "burst": burst, "flags": flags, "blen": blen, "blocks": blocks}
            return bytes([radio_tlink.SEND_QUEUED])
        if op == radio_tlink.OP_CANCEL:
            if self.queued:
                self.queued, self.last = None, radio_tlink.LAST_FAILED
                self.serial = (self.serial + 1) & 255
            return b""
        raise LinkError("bad argument")

    def hear_header(self, kind, src, dst, top, nblk=0, blen=0, burst=0, bitmap=0):
        if not (self.on and self.on_channel):
            return False
        self.counts["headers"] += 1
        p = bytes([kind, 0, top, nblk, blen, burst, 0, bitmap & 255, bitmap >> 8, 0]) + \
            src.encode().ljust(10, b"\0") + dst.encode().ljust(10, b"\0")
        self.ring.append(bytes([ord("H"), len(p)]) + p)
        return True

    def hear_block(self, block):
        self.counts["blocks"] += 1
        self.ring.append(bytes([ord("B"), len(block)]) + block)


class Air:
    def __init__(self):
        self.radios = []
        self.lose = lambda src, burst_count, i: False
        self.bursts = 0
        self.can_send = True
        self.ack_after = 0.0        # the acknowledgement's header is heard this long after the burst
        self.later = []             # [(when, what to do)]
        self.clock = None

    def run(self):
        """Every burst waiting goes out (unless the channel is busy), is heard, and is acknowledged"""
        now = self.clock() if self.clock else 0.0
        due = [x for x in self.later if x[0] <= now]
        self.later = [x for x in self.later if x[0] > now]
        for _, fn in due:
            fn()
        for r in self.radios:
            b = r.queued
            if b is None or not r.on_channel:
                continue
            r.queued = None
            r.serial = (r.serial + 1) & 255
            if not self.can_send:
                r.last = radio_tlink.LAST_FAILED
                continue
            r.last = radio_tlink.LAST_SENT
            r.counts["sent"] += 1
            n = self.bursts
            self.bursts += 1
            for o in self.radios:
                if o is r or not o.hear_header(b["kind"], r.call, b["dst"], r.top, len(b["blocks"]), b["blen"], b["burst"]):
                    continue
                mine = b["dst"] == o.call and b["kind"] == 1
                if not mine and not (b["kind"] == 2 and b["dst"] == "QST"):
                    continue
                bitmap = 0
                for i, blk in enumerate(b["blocks"]):
                    if not self.lose(r.call, n, i):
                        o.hear_block(blk)
                        bitmap |= 1 << blk[0]
                if mine:
                    o.counts["taken"] += 1
                    o.counts["acks"] += 1
                    def ack(o=o, r=r, b=b, bitmap=bitmap):
                        for x in self.radios:
                            if x is not o:
                                x.hear_header(3, o.call, r.call, o.top, burst=b["burst"], bitmap=bitmap)
                    if self.ack_after > 0:
                        self.later.append((now + self.ack_after, ack))
                    else:
                        ack()


class Station:
    def __init__(self, call, air, clock, top=0):
        self.dir = tempfile.mkdtemp()
        self.store = link_store.Store(self.dir)
        self.radio = Radio(call, air, top)
        self.status = {}
        self.logs = []
        self.driver = radio_tlink.Driver(self.radio.request, self.store, lambda **kw: self.status.update(kw),
                                         lambda *a: self.logs.append(" ".join(str(x) for x in a)),
                                         now=clock, wall=clock, link_error=LinkError)
        self.driver.reset("radio-" + call, ["LINK_DATA"])

    def spin(self, clock):
        self.driver.tick()
        for _ in range(4):
            if self.driver.due(clock()):
                self.driver.step(clock())

    def close(self):
        self.store.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestLinkEndToEnd(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.air = Air()
        self.air.clock = self.clock
        self.a = Station("ZL1AAA-7", self.air, self.clock)
        self.b = Station("ZL2BBB", self.air, self.clock, top=6)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def run_for(self, seconds, step=0.05):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.a.spin(self.clock)
            self.b.spin(self.clock)
            self.air.run()
            self.clock.t += step

    def both_on(self):
        for s in (self.a, self.b):
            s.store.set_settings({"on": True})
        self.run_for(1.0)

    def test_off_until_turned_on(self):
        self.run_for(6.0)
        self.assertFalse(self.a.radio.on)
        self.assertEqual(self.a.status["link"]["supported"], True)
        self.assertFalse(self.a.status["link"]["on"])
        self.both_on()
        self.assertTrue(self.a.radio.on and self.b.radio.on)
        link = self.a.status["link"]
        self.assertEqual((link["on"], link["on_channel"], link["call"], link["hz"], link["top"], link["note"]),
                         (True, True, "ZL1AAA-7", 432650000, "1 kbit/s (FM radio)", None))
        self.a.store.set_settings({"on": False})
        self.run_for(1.0)
        self.assertFalse(self.a.radio.on)

    def test_text_both_ways(self):
        self.both_on()
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="Tea is on at the hut")
        self.run_for(4.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "delivered")
        got = [m for m in self.b.store.list() if m["dir"] == "in"]
        self.assertEqual([(m["peer"], m["text"], m["state"]) for m in got], [("ZL1AAA-7", "Tea is on at the hut", "received")])
        self.assertEqual(self.b.store.unread(), 1)
        mid = self.b.store.add("out", "zl1aaa-7".upper(), "text", "queued", text="On my way")
        self.run_for(4.0)
        self.assertEqual(self.b.store.msg(mid)["state"], "delivered")
        self.assertEqual([m["text"] for m in self.a.store.list() if m["dir"] == "in"], ["On my way"])
        # each has heard the other, and how fast it can go
        self.run_for(6.0)
        self.assertEqual([(p["call"], p["name"]) for p in self.a.store.peers()], [("ZL2BBB", "15 kbit/s")])
        self.assertEqual([(p["call"], p["name"]) for p in self.b.store.peers()], [("ZL1AAA-7", "1 kbit/s (FM radio)")])

    def test_file_with_losses(self):
        self.both_on()
        blob = os.urandom(3210)
        stem = self.a.store.save_file("ridge.jpg", blob)
        mid = self.a.store.add("out", "ZL2BBB", "file", "queued", name="ridge.jpg", bytes=len(blob), file=stem)
        self.air.lose = lambda src, n, i: (n, i) in ((1, 2), (3, 0), (3, 1), (5, 3))
        self.run_for(60.0)
        m = self.a.store.msg(mid)
        self.assertEqual((m["state"], m["error"]), ("delivered", None))
        got = [x for x in self.b.store.list() if x["dir"] == "in"]
        self.assertEqual([(x["kind"], x["name"], x["bytes"], x["state"]) for x in got], [("file", "ridge.jpg", 3210, "received")])
        with open(self.b.store.path(got[0]["file"]), "rb") as f:
            self.assertEqual(f.read(), blob)
        self.assertGreater(self.air.bursts, 9)
        # every request fitted the debug link's 64 bytes (the radio model checks), and the pieces went as PUTs
        self.assertIn(radio_tlink.OP_PUT, self.a.radio.requests)

    def test_acknowledged_after_the_radio_said_it_went(self):
        # the other order: the radio's POLL says the burst went, then the acknowledgement is read
        self.both_on()
        self.air.ack_after = 0.7
        blob = os.urandom(700)
        stem = self.a.store.save_file("notes.txt", blob)
        mid = self.a.store.add("out", "ZL2BBB", "file", "queued", name="notes.txt", bytes=len(blob), file=stem)
        self.run_for(20.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "delivered")
        self.assertEqual(self.air.bursts, 3)            # 2 blocks, then 4, then the last 2: none sent twice
        got = [x for x in self.b.store.list() if x["dir"] == "in"]
        with open(self.b.store.path(got[0]["file"]), "rb") as f:
            self.assertEqual(f.read(), blob)

    def test_acknowledgement_too_late_goes_again(self):
        # an acknowledgement that comes after the wait for it is over isn't the next burst's: the blocks go again, and
        # the other station doesn't take the message twice
        self.both_on()
        self.air.ack_after = tlink.ACK_WAIT_S + 1.0
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="once only")
        self.run_for(90.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "failed")
        self.assertEqual(self.air.bursts, tlink.MAX_TRIES)
        self.assertEqual([m["text"] for m in self.b.store.list() if m["dir"] == "in"], ["once only"])

    def test_nobody_answers(self):
        self.a.store.set_settings({"on": True})
        self.run_for(1.0)
        mid = self.a.store.add("out", "ZL9ZZZ", "text", "queued", text="Anyone?")
        self.run_for(60.0)
        m = self.a.store.msg(mid)
        self.assertEqual(m["state"], "failed")
        self.assertIn("didn't acknowledge", m["error"])
        self.assertEqual(self.air.bursts, tlink.MAX_TRIES)

    def test_to_everyone(self):
        self.both_on()
        mid = self.a.store.add("out", "QST", "text", "queued", text="Net at 8 tonight")
        self.run_for(4.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "sent")
        self.assertEqual([m["text"] for m in self.b.store.list()], ["To everyone: Net at 8 tonight"])

    def test_off_channel_waits_and_says_why(self):
        self.both_on()
        self.a.radio.on_channel = False
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="later")
        self.run_for(8.0)
        self.assertIn(self.a.store.msg(mid)["state"], ("queued", "sending"))
        self.assertEqual(self.air.bursts, 0)
        self.assertEqual(self.a.status["link"]["note"], "Put the radio on the link's channel: 432.650 MHz, FM, 25 kHz")
        self.a.radio.on_channel = True
        self.run_for(8.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "delivered")
        self.assertIsNone(self.a.status["link"]["note"])

    def test_busy_channel_then_gives_up(self):
        self.both_on()
        self.air.can_send = False
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="x")
        self.run_for(40.0)
        m = self.a.store.msg(mid)
        self.assertEqual(m["state"], "failed")
        self.assertIn("channel stayed busy", m["error"])

    def test_stop_and_turn_off(self):
        self.both_on()
        blob = os.urandom(5000)
        stem = self.a.store.save_file("big.bin", blob)
        mid = self.a.store.add("out", "ZL2BBB", "file", "queued", name="big.bin", bytes=len(blob), file=stem)
        self.run_for(2.0)
        self.assertEqual(self.a.store.msg(mid)["state"], "sending")
        self.assertGreater(self.a.store.msg(mid)["done"], 0)
        self.a.store.add_cmd("stop", mid)
        self.run_for(1.0)
        self.assertEqual((self.a.store.msg(mid)["state"], self.a.store.msg(mid)["error"]), ("failed", "Stopped"))
        # failed ones go again as new messages; turning the link off fails what waits
        again = self.a.store.again(mid)
        self.assertIsNotNone(again)
        self.a.store.set_settings({"on": False})
        self.run_for(1.0)
        self.assertEqual(self.a.store.msg(again)["state"], "failed")
        self.assertIn("turned off", self.a.store.msg(again)["error"])

    def test_no_callsign_on_the_radio(self):
        self.a.radio.call = ""
        self.a.store.set_settings({"on": True})
        self.run_for(1.0)
        self.assertIn("no callsign", self.a.status["link"]["note"])
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="x")
        self.run_for(3.0)
        self.assertEqual(self.air.bursts, 0)
        self.assertIn(self.a.store.msg(mid)["state"], ("queued", "sending"))

    def test_firmware_without_it(self):
        s = Station("ZL3CCC", self.air, self.clock)
        self.addCleanup(s.close)
        s.driver.reset("radio-x", ["PACKET"])
        s.store.set_settings({"on": True})
        for _ in range(40):
            s.spin(self.clock)
            self.clock.t += 0.1
        self.assertEqual(s.status["link"]["supported"], False)
        self.assertEqual(s.radio.requests, [])

    def test_broken_file_is_said(self):
        self.both_on()
        bad = bytearray(tlink.pack_file("a.txt", b"hello there"))
        bad[-1] ^= 0xFF
        self.a.driver.engine.send("ZL2BBB", tlink.PT_FILE, bytes(bad))
        self.run_for(4.0)
        got = self.b.store.list()
        self.assertEqual((got[0]["state"], got[0]["kind"]), ("failed", "file"))
        self.assertIn("didn't arrive whole", got[0]["error"])


class TestStore(unittest.TestCase):
    def test_settings_and_clear(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = link_store.Store(d)
        self.addCleanup(st.close)
        self.assertEqual(st.settings(), {"on": False, "keep": False, "to": ""})
        self.assertEqual(st.set_settings({"to": " zl2bbb-0 ", "keep": 1})["to"], "ZL2BBB")
        with self.assertRaises(ValueError):
            st.set_settings({"to": "not a callsign"})
        stem = st.save_file("../x/photo one.jpg", b"abc")
        self.assertTrue(stem.endswith("-photo one.jpg") and os.path.dirname(st.path(stem)) == st.files)
        a = st.add("in", "ZL2BBB", "file", "received", name="photo one.jpg", bytes=3, file=stem)
        b = st.add("out", "ZL2BBB", "text", "queued", text="x")
        st.clear()
        self.assertEqual([m["id"] for m in st.list()], [b])
        self.assertFalse(os.path.exists(st.path(stem)))
        self.assertIsNone(st.msg(a))
        self.assertTrue(st.delete(b))
        self.assertEqual(st.take_cmds(), [("stop", b)])


class TestLinkChannel(unittest.TestCase):
    """The link's channel set from the panel: the radio is told over the cable, and says where it is"""

    def setUp(self):
        self.clock = Clock()
        self.air = Air()
        self.air.clock = self.clock
        self.a = Station("ZL1AAA-7", self.air, self.clock)
        self.b = Station("ZL2BBB", self.air, self.clock, top=6)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def run_for(self, seconds, step=0.05):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.a.spin(self.clock)
            self.b.spin(self.clock)
            self.air.run()
            self.clock.t += step

    def test_the_radio_is_told_and_says_where_it_is(self):
        self.run_for(1.0)
        self.assertEqual(self.a.status["link"]["hz"], 432650000)
        self.a.store.add_cmd("hz", 432575000)
        self.run_for(1.0)
        self.assertEqual((self.a.radio.hz, self.a.status["link"]["hz"]), (432575000, 432575000))
        self.assertEqual(self.b.radio.hz, 432650000)                    # the other station's stays where it was
        self.assertTrue(any("432.5750 MHz" in line for line in self.a.logs), self.a.logs)
        # with the link off too: it is the radio's setting, not the data mode's
        self.assertFalse(self.a.radio.on)

    def test_not_while_something_is_going(self):
        for s in (self.a, self.b):
            s.store.set_settings({"on": True})
        self.run_for(1.0)
        mid = self.a.store.add("out", "ZL2BBB", "text", "queued", text="x" * 500, bytes=500)
        self.run_for(0.3)
        self.assertEqual(self.a.store.msg(mid)["state"], "sending")
        self.a.store.add_cmd("hz", 432550000)
        self.run_for(0.5)
        self.assertEqual(self.a.radio.hz, 432650000)                    # left alone: the message is still going
        self.run_for(30)
        self.assertEqual(self.a.store.msg(mid)["state"], "delivered")


if __name__ == "__main__":
    unittest.main()
