#!/usr/bin/env python3
# test_radio_dgram.py - DMR data through the cable (pi/radio_dgram.py, pi/dmr_link.py, pi/dmr_store.py) against a
# stand-in for the radio that answers DGRAM as Tramper Nav Basic's docs/spec/debuglink.md 3.35 and
# docs/spec/host-dgram.md say: two Pis, each with its radio, the radios on one DMR simplex channel. The bytes on the
# cable against the firmware's own; data mode kept on and let go; a message acknowledged by the other radio and then
# by the other Pi; no answer; a Pi that isn't there; a station of another callsign; files in pieces, packed, damaged,
# a piece the other Pi missed, the 2.5 minutes on the air; a channel that can't send, a full radio queue, the radio's
# air time used up, the radio gone, data mode ending; the link test and the speed test.
#
#   python3 -m unittest discover -s tests

import io
import os
import random
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import dmr_link     # noqa: E402
import dmr_store    # noqa: E402
import radio_dgram  # noqa: E402

# What the firmware itself takes and gives on the cable, after the command byte (requests) and from the status byte
# (replies): Tramper Nav Basic's `tests/host/hostDgramTest --vectors`, whose wire test checks the same bytes against
# the real handler. Our radio is 5300001 (ZL1ABC) on 433.500 MHz, the other 5300002.
VECTORS = {
    "poll_status.req": "0002",
    "poll_status.rep": "000106000021df500060afd61960afd6190000000038020000000000000000000000000000000000000000000000"
                       "00f049020004040a065a4c31414243",
    "poll_on.req": "0001",
    "poll_on.rep": "000107000021df500060afd61960afd619000000003802000000000000000000000000000000000000000000000000f0"
                   "49020004040a065a4c31414243",
    "poll_rate34.rep": "000107000021df500060afd61960afd6190000000038020000000000000000000000000000000000000000000000"
                       "00f0490200040810065a4c31414243",
    "put.req": "0200005a4c314142432d3720545031204d20310a48656c6c6f206f76657220444d52",
    "put.rep": "00",
    "send.req": "0322df5000051006100034121f00",
    "send.rep": "000000",
    "send_off.rep": "000100",
    "read.req": "01",
    "read.rep": "0001013412000022df5000061005100111005a4c314142432d31302054503120522031",
    "read_none.rep": "000000",
    "poll_after.rep": "000107000021df500060afd61960afd61900000000380201000000000000000100000001000000000000001c020000"
                      "d647020004040a065a4c31414243",
    "send_flags.req": "0322df5000051006100335121f00",
    "send_channel.rep": "000502",
    "poll_channel.rep": "000105020021df500060afd61960afd61900000001380201000000000000000200000002000000000000001c0200"
                        "00e347020004040a065a4c31414243",
    "poll_nocall.rep": "000107000021df500060afd61960afd61900000001380201000000000000000200000002000000000000001c0200"
                       "00e547020004040a00",
    "send_nocall.rep": "000400",
    "poll_off.req": "0000",
}
V = {k: bytes.fromhex(v) for k, v in VECTORS.items()}


class LinkError(Exception):
    pass


class NoAnswer(LinkError):
    pass


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t

    def wall(self):
        return 1.8e9 + self.t


def bursts(payload_len, preambles=2, block=10):
    """A confirmed datagram's bursts on the air: the preambles, the header, the blocks (the compressed UDP header's
    9 bytes, the payload, the CRC-32; 10 bytes a block at rate 1/2, as the DM-32UV sends, 16 at rate 3/4), the
    terminator"""
    return preambles + 1 + -(-(9 + payload_len + 4) // block) + 1


class FakeRadio:
    """The radio's side of DGRAM, as the spec has it: data mode kept on by POLL for 30 s; PUT into a 568 byte buffer;
    SEND checked in the firmware's order and queued; a queued datagram on the air in its turn (60 ms a burst, at
    rate 1/2 as the DM-32UV sends), the other radio's ACK 0.4 s after it, else 3 s of waiting and again, 4 tries;
    its end kept for READ (8 at most); the datagrams heard in a ring of 1280 bytes; the air time's account"""

    def __init__(self, clock, own_id, call, firmware=True):
        self.clock, self.own_id, self.call, self.firmware = clock, own_id, call, firmware
        self.keep_until = None
        self.stage = bytearray(568)
        self.queue = []             # ours for the air, oldest first
        self.sending = None         # the one on the air or waiting for its ACK
        self.ends = []
        self.ring = []
        self.others = {}            # DMR ID -> the radio there, on the channel
        self.deaf = False           # hears nothing (out of range, or off): never acknowledges
        self.lossy = 0              # tries of each datagram to us that we don't hear before one we do
        self.tries, self.block = 4, 10      # of a confirmed datagram; the bytes of it a block carries (rate 1/2)
        self.rng, self.p_loss = None, 0.0   # a path that loses tries to us at random (random.Random, how often)
        self.deny, self.tx_deny = 0, 0
        self.hz = 438500000
        self.heard = self.lost = self.taken = self.delivered = self.failed = 0
        self.air_ms = 0
        self.budget = 150000.0
        self.last = clock.t
        self.full_next = 0          # SENDs to answer "no room" before taking one
        self.ops = []
        self.on_air = []            # every datagram of ours that went on the air: (dst, payload, try)
        self.spans = []             # ... and when: (from, to)
        self.unanswered = False     # the next request gets no answer (the cable out)

    @property
    def on(self):
        return self.keep_until is not None and self.clock.t < self.keep_until

    def _end(self, tag, how, detail=0):
        if how == radio_dgram.END_DELIVERED:
            self.delivered += 1
        else:
            self.failed += 1
        if self.on:
            self.ends.append((tag, how, detail))
            del self.ends[:-8]

    def hear(self, src, sport, dport, flags, payload):
        """A datagram for the computer behind us, acknowledged already by this radio"""
        if not self.on:
            return
        self.heard += 1
        if sum(11 + len(d[4]) for d in self.ring) + 11 + len(payload) > 1280:
            self.lost += 1
            return
        self.ring.append((src, sport, dport, flags, bytes(payload)))

    def tick(self):
        t = self.clock.t
        self.budget = min(150000.0, self.budget + (t - self.last) * 1000 / 4)
        self.last = t
        if self.keep_until is not None and not self.on:     # the computer stopped asking
            self.keep_until = None
            self.ring.clear()
            self.ends.clear()
            self.queue.clear()
        s = self.sending
        if s is None and self.queue:
            s = self.sending = self.queue.pop(0)
            s.update(tries=0, state="idle", at=t)
        if s is None:
            return
        while s["at"] <= t:
            if s["state"] == "idle":                        # key up: the datagram on the air
                s["tries"] += 1
                n = bursts(len(s["payload"]), block=self.block)
                if s["flags"] & radio_dgram.UNCONFIRMED:    # rate 1/2 always, 12 bytes a block, no terminator
                    n = 2 + 1 + -(-(9 + len(s["payload"]) + 4) // 12)
                self.air_ms += n * 60
                self.budget -= n * 60
                self.on_air.append((s["dst"], s["payload"], s["tries"]))
                self.spans.append((s["at"], s["at"] + n * 0.06))
                s.update(state="sent", at=s["at"] + n * 0.06)
            elif s["state"] == "sent" and s["flags"] & radio_dgram.UNCONFIRMED:
                o = self.others.get(s["dst"])               # on the air once: heard or not, it has gone
                if o is not None and not o.deaf and not (o.rng is not None and o.rng.random() < o.p_loss):
                    o.hear(self.own_id, s["sport"], s["dport"], 0, s["payload"])
                s.update(state="acked", at=s["at"] + 0.06)
            elif s["state"] == "sent":                      # its last burst is out: does the other radio answer?
                o = self.others.get(s["dst"])
                if o is not None and not o.deaf and s["tries"] > o.lossy and not (
                        o.rng is not None and o.rng.random() < o.p_loss):
                    o.air_ms += 3 * 60                      # its ACK
                    o.hear(self.own_id, s["sport"], s["dport"], radio_dgram.RX_CONFIRMED, s["payload"])
                    s.update(state="acked", at=s["at"] + 0.4)
                elif s["tries"] >= self.tries:
                    s.update(state="failed", at=s["at"] + 3.0)
                else:
                    s.update(state="idle", at=s["at"] + 3.0)
            else:
                self._end(s["tag"], radio_dgram.END_DELIVERED if s["state"] == "acked" else
                          radio_dgram.END_NOT_DELIVERED, 0 if s["state"] == "acked" else 1)
                self.sending = None
                return

    def request(self, cmd, payload):
        if self.unanswered:
            raise NoAnswer("no answer")
        if cmd != radio_dgram.DGRAM:
            raise LinkError("unknown command")
        if not self.firmware:
            raise LinkError("unavailable")
        op = payload[0]
        self.ops.append(op)
        if op == radio_dgram.OP_POLL:
            if len(payload) != 2 or payload[1] > 2:
                raise LinkError("bad argument")
            if payload[1] == 0:
                self.keep_until = None
                self.ring.clear()
                self.ends.clear()
                self.queue.clear()
            elif payload[1] == 1:
                if not self.on:
                    self.ring.clear()
                    self.ends.clear()
                self.keep_until = self.clock.t + 30
            flags = (1 if self.on else 0) | (2 if not self.deny else 0) | (4 if self.budget > 0 else 0)
            c = self.call.encode()
            return struct.pack("<BBBBIIIHBBHIIIIIIiBBBB", 1, flags, self.deny, self.tx_deny, self.own_id, self.hz,
                               self.hz, sum(11 + len(d[4]) for d in self.ring),
                               len(self.queue) + (1 if self.sending else 0), len(self.ends), 568, self.heard,
                               self.lost, self.taken, self.delivered, self.failed, self.air_ms, int(self.budget), 4,
                               self.tries, self.block, len(c)) + c
        if op == radio_dgram.OP_READ:
            out, room = bytearray(), 1023 - 2
            n_ends = n_dgrams = 0
            while self.ends and len(out) + 4 <= room:
                out += struct.pack("<HBB", *self.ends.pop(0))
                n_ends += 1
            while not self.ends and self.ring and len(out) + 11 + len(self.ring[0][4]) <= room:
                src, sport, dport, flags, data = self.ring.pop(0)
                out += struct.pack("<IHHBH", src, sport, dport, flags, len(data)) + data
                n_dgrams += 1
            return bytes([n_ends, n_dgrams]) + bytes(out)
        if op == radio_dgram.OP_PUT:
            at = payload[1] | payload[2] << 8
            data = payload[3:]
            if len(payload) > 64 or at + len(data) > 568:
                raise LinkError("bad argument")
            self.stage[at:at + len(data)] = data
            return b""
        if op == radio_dgram.OP_SEND:
            if len(payload) != 14:
                raise LinkError("bad argument")
            dst, sport, dport, flags, tag, n = struct.unpack_from("<IHHBHH", payload, 1)
            if not 0 < n <= 568:
                raise LinkError("bad argument")
            data = bytes(self.stage[:n])
            if not self.on:
                return bytes([radio_dgram.SEND_OFF, 0])
            if not 0 < dst <= 16776415 or dst == self.own_id or flags & ~3:
                return bytes([radio_dgram.SEND_BAD, 0])
            if not self.call:
                return bytes([radio_dgram.SEND_NO_CALL, 0])
            c = self.call.encode()
            if data[:len(c)] != c or data[len(c):len(c) + 1].isalnum():
                return bytes([radio_dgram.SEND_NOT_OURS, 0])
            if self.deny:
                return bytes([radio_dgram.SEND_CHANNEL, self.deny])
            if self.budget <= 0:
                return bytes([radio_dgram.SEND_NO_AIR, 0])
            if self.full_next or len(self.queue) >= 3:
                self.full_next = max(0, self.full_next - 1)
                return bytes([radio_dgram.SEND_FULL, 0])
            self.taken += 1
            self.queue.append({"tag": tag, "dst": dst, "sport": sport, "dport": dport, "payload": data,
                               "flags": flags})
            return bytes([radio_dgram.SEND_QUEUED, 0])
        raise LinkError("bad argument")


class Pi:
    """One Pi: its store, its driver on its radio"""

    def __init__(self, clock, radio, folder, name, features=("DMR", "DEBUGLINK", "HOST_DGRAM")):
        self.clock, self.radio = clock, radio
        self.store = dmr_store.Store(os.path.join(folder, name))
        self.st = {}
        self.logs = []
        self.features = features
        self.start()

    def start(self):
        self.driver = radio_dgram.Driver(self.radio.request, self.store, self._status,
                                         lambda *a: self.logs.append(" ".join(str(x) for x in a)),
                                         now=self.clock.now, wall=self.clock.wall, link_error=LinkError,
                                         no_answer=NoAnswer, mail_dir=self.store.folder + "-mail")
        self.driver.reset("radio-" + str(self.radio.own_id), None if self.features is None else list(self.features))

    def _status(self, **kw):
        self.st.update(kw)

    def step(self):
        d = self.driver
        d.tick()
        try:
            if d.due(self.clock.t):
                d.step(self.clock.t)
        except NoAnswer:
            d.reset(None)

    def rows(self, dir=None):
        return [m for m in self.store.list() if dir is None or m["dir"] == dir]

    def last(self, dir="out"):
        return self.rows(dir)[-1]


A_ID, B_ID, C_ID = 5300001, 5300002, 5300003


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.ra = FakeRadio(self.clock, A_ID, "ZL1ABC")
        self.rb = FakeRadio(self.clock, B_ID, "ZL1ABC")
        self.ra.others[B_ID] = self.rb
        self.rb.others[A_ID] = self.ra
        self.a = Pi(self.clock, self.ra, self.tmp.name, "a")
        self.b = Pi(self.clock, self.rb, self.tmp.name, "b")
        self.pis = [self.a, self.b]
        self.a.store.set_settings({"peer_id": B_ID})
        self.b.store.set_settings({"peer_id": A_ID})

    def run_for(self, seconds, until=None):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t = round(self.clock.t + 0.05, 2)
            for r in {p.radio for p in self.pis}:
                r.tick()
            for p in self.pis:
                p.step()
            if until is not None and until():
                return True
        return until is None

    def both_on(self):
        self.a.store.set_settings({"on": True})
        self.b.store.set_settings({"on": True})
        self.run_for(1)
        self.assertTrue(self.ra.on and self.rb.on)

    def say(self, pi, text, peer=None):
        return pi.store.add("out", peer or pi.store.settings()["peer_id"], "text", "queued", text=text,
                            bytes=len(text.encode()))

    def send_file(self, pi, name, data, photo=False):
        kind, blob = dmr_link.pack_file(name, data, photo)
        fn = pi.store.save_file(name, blob)
        return pi.store.add("out", pi.store.settings()["peer_id"], "file", "queued", name=name, file=fn, ftype=kind,
                            bytes=len(blob), orig=len(data), pieces=dmr_link.pieces(len(blob)))


class TestWire(unittest.TestCase):
    """Our side of the cable against the firmware's own bytes"""

    def test_requests(self):
        self.assertEqual(bytes([radio_dgram.OP_POLL, radio_dgram.ASK_STATUS]), V["poll_status.req"])
        self.assertEqual(bytes([radio_dgram.OP_POLL, radio_dgram.ASK_ON]), V["poll_on.req"])
        self.assertEqual(bytes([radio_dgram.OP_POLL, radio_dgram.ASK_OFF]), V["poll_off.req"])
        self.assertEqual(bytes([radio_dgram.OP_READ]), V["read.req"])
        self.assertEqual(radio_dgram.encode_put(0, b"ZL1ABC-7 TP1 M 1\nHello over DMR"), V["put.req"])
        self.assertEqual(radio_dgram.encode_send(5300002, 4101, 4102, 0, 0x1234, 31), V["send.req"])
        self.assertEqual(radio_dgram.encode_send(5300002, 4101, 4102, radio_dgram.UNCONFIRMED |
                                                 radio_dgram.LONG_PREAMBLE, 0x1235, 31), V["send_flags.req"])
        self.assertEqual(radio_dgram.DGRAM, 0x2D)

    def test_poll(self):
        st = radio_dgram.decode_poll(V["poll_status.rep"][1:])
        self.assertEqual(st, {"version": 1, "on": False, "can_send": True, "air_left": True, "deny": 0, "tx_deny": 0,
                              "own_id": 5300001, "rx_hz": 433500000, "tx_hz": 433500000, "ring": 0, "queued": 0,
                              "ends": 0, "max": 568, "heard": 0, "lost": 0, "taken": 0, "delivered": 0, "failed": 0,
                              "air_ms": 0, "budget_ms": 150000, "refill": 4, "tries": 4, "block": 10,
                              "call": "ZL1ABC"})
        self.assertTrue(radio_dgram.decode_poll(V["poll_on.rep"][1:])["on"])
        st = radio_dgram.decode_poll(V["poll_rate34.rep"][1:])      # a radio that sends rate 3/4, set to 8 tries
        self.assertEqual((st["tries"], st["block"], st["call"]), (8, 16, "ZL1ABC"))
        st = radio_dgram.decode_poll(V["poll_after.rep"][1:])
        self.assertEqual((st["heard"], st["lost"], st["taken"], st["delivered"], st["failed"]), (1, 0, 1, 1, 0))
        self.assertEqual((st["air_ms"], st["budget_ms"]), (540, 149462))
        st = radio_dgram.decode_poll(V["poll_channel.rep"][1:])
        self.assertEqual((st["on"], st["can_send"], st["deny"]), (True, False, radio_dgram.CH_NOT_SIMPLEX))
        st = radio_dgram.decode_poll(V["poll_nocall.rep"][1:])
        self.assertEqual((st["call"], st["can_send"]), ("", True))
        self.assertEqual(radio_dgram.PAYLOAD_MAX, st["max"])

    def test_read_and_send(self):
        ends, dgrams = radio_dgram.decode_read(V["read.rep"][1:])
        self.assertEqual(ends, [(0x1234, radio_dgram.END_DELIVERED, 0)])
        self.assertEqual(dgrams, [(5300002, 4102, 4101, radio_dgram.RX_CONFIRMED, b"ZL1ABC-10 TP1 R 1")])
        self.assertEqual(radio_dgram.decode_read(V["read_none.rep"][1:]), ([], []))
        self.assertEqual(tuple(V["send.rep"][1:]), (radio_dgram.SEND_QUEUED, 0))
        self.assertEqual(tuple(V["send_off.rep"][1:]), (radio_dgram.SEND_OFF, 0))
        self.assertEqual(tuple(V["send_channel.rep"][1:]), (radio_dgram.SEND_CHANNEL, radio_dgram.CH_NOT_SIMPLEX))
        self.assertEqual(tuple(V["send_nocall.rep"][1:]), (radio_dgram.SEND_NO_CALL, 0))

    def test_the_stand_in_answers_as_the_firmware(self):
        clock = Clock()
        r = FakeRadio(clock, 5300001, "ZL1ABC")
        r.hz = 433500000
        self.assertEqual(r.request(radio_dgram.DGRAM, V["poll_status.req"]), V["poll_status.rep"][1:])
        self.assertEqual(r.request(radio_dgram.DGRAM, V["send.req"]), V["send_off.rep"][1:])
        self.assertEqual(r.request(radio_dgram.DGRAM, V["poll_on.req"]), V["poll_on.rep"][1:])
        self.assertEqual(r.request(radio_dgram.DGRAM, V["put.req"]), V["put.rep"][1:])
        self.assertEqual(r.request(radio_dgram.DGRAM, V["send.req"]), V["send.rep"][1:])
        r.queue.clear()
        r._end(0x1234, radio_dgram.END_DELIVERED)
        r.hear(5300002, 4102, 4101, 1, b"ZL1ABC-10 TP1 R 1")
        self.assertEqual(r.request(radio_dgram.DGRAM, V["read.req"]), V["read.rep"][1:])
        self.assertEqual(r.request(radio_dgram.DGRAM, V["read.req"]), V["read_none.rep"][1:])
        r.deny = radio_dgram.CH_NOT_SIMPLEX
        self.assertEqual(r.request(radio_dgram.DGRAM, V["send.req"]), V["send_channel.rep"][1:])
        r.deny, r.call = 0, ""
        self.assertEqual(r.request(radio_dgram.DGRAM, V["send.req"]), V["send_nocall.rep"][1:])


class TestFormat(unittest.TestCase):
    def test_every_datagram_begins_with_the_callsign_in_plain_text(self):
        for d in (dmr_link.text_dgram("ZL1ABC", 1, "Kia ora"),
                  dmr_link.file_dgram("ZL1ABC", 2, 0, 3, 1000, 0xDEADBEEF, b"x" * 480, "P", "a photo.webp"),
                  dmr_link.file_dgram("ZL1ABC", 2, 1, 3, 1000, 0xDEADBEEF, b"x" * 480),
                  dmr_link.test_dgram("ZL1ABC", 3, 0, 14, 568), dmr_link.receipt_dgram("ZL1ABC", 2, "F", "ok")):
            self.assertTrue(d.startswith(b"ZL1ABC TP1 "))
            self.assertLessEqual(len(d), dmr_link.PAYLOAD_MAX)
            self.assertEqual(dmr_link.parse(d)["call"], "ZL1ABC")

    def test_parse(self):
        d = dmr_link.parse(dmr_link.file_dgram("ZL1ABC-7", 9, 0, 2, 600, 0x1F, b"y" * 480, "Z", "my notes.txt"))
        self.assertEqual((d["call"], d["kind"], d["num"]), ("ZL1ABC-7", "F", 9))
        self.assertEqual(d["args"], ["0", "2", "600", "0000001f", "Z", "my", "notes.txt"])
        self.assertEqual(d["body"], b"y" * 480)
        self.assertEqual(dmr_link.parse(b"ZL1ABC TP1 R 7 F miss 3")["args"], ["F", "miss", "3"])
        for bad in (b"", b"hello", b"ZL1ABC TP2 M 1\nx", b"zl1abc TP1 M 1\nx", b"ZL1ABC TP1 M 0\nx",
                    b"ZL1ABC TP1 M 70000\nx", b"ZL1ABC TP1 MM 1\nx", b"ZL1ABC TP1 M x\n", b"\xff\xfe TP1 M 1\n",
                    b"ZL1ABC" + b" " * 200 + b"TP1 M 1\n"):
            self.assertIsNone(dmr_link.parse(bad), bad)

    def test_the_longest_file_fits_its_pieces(self):
        blob = bytes(range(256)) * 64                   # 16 KB
        self.assertEqual(len(blob), dmr_link.FILE_MAX)
        n = dmr_link.pieces(len(blob))
        self.assertEqual(n, 35)
        longest = max(len(dmr_link.file_dgram("ZL1ABCD", 65535, i, n, len(blob), 0xFFFFFFFF,
                                              blob[i * 480:(i + 1) * 480], "P", "n" * dmr_link.NAME_MAX))
                      for i in range(n))
        self.assertLessEqual(longest, dmr_link.PAYLOAD_MAX)
        # ... and its time on the air with nothing lost, at rate 1/2 as the DM-32UV sends, leaves room under the 2.5
        # minutes for what is sent again; a radio that sends rate 3/4 takes two thirds of it
        self.assertTrue(110 < dmr_link.air_s(len(blob)) < 125)
        self.assertLess(dmr_link.air_s(len(blob)), dmr_link.AIR_MAX_S - 25)
        self.assertTrue(70 < dmr_link.air_s(len(blob), 16) < 85)
        # One try of the longest datagram, as the firmware's spec has it: 63 bursts at rate 1/2, 41 at rate 3/4, and
        # with the whole UDP header at rate 1/2 the 64 bursts one transmission holds
        self.assertEqual([round(dmr_link.dgram_s(568, h, b) / 0.06) for h, b in ((9, 10), (9, 16), (28, 10))],
                         [63, 41, 64])

    def test_names_and_packing(self):
        self.assertEqual(dmr_link.clean_name("../../etc/passwd"), "_.._etc_passwd")
        self.assertEqual(dmr_link.clean_name("a\nb\x00c.txt"), "a_b_c.txt")
        long = dmr_link.clean_name("x" * 80 + ".jpeg")
        self.assertTrue(long.endswith(".jpeg") and len(long.encode()) <= dmr_link.NAME_MAX)
        text = b"All good at the hut. " * 40
        kind, blob = dmr_link.pack_file("notes.txt", text)
        self.assertEqual(kind, "Z")
        self.assertLess(len(blob), len(text) // 4)
        self.assertEqual(dmr_link.unpack_file(kind, blob), text)
        self.assertEqual(blob, zlib.compress(text, 9, wbits=-15))    # raw DEFLATE, as the README says
        noise = os.urandom(300)
        self.assertEqual(dmr_link.pack_file("x.bin", noise), ("B", noise))
        self.assertEqual(dmr_link.pack_file("p.webp", b"RIFFxxxxWEBP", photo=True), ("P", b"RIFFxxxxWEBP"))
        with self.assertRaises(ValueError):
            dmr_link.unpack_file("Z", b"\x00\x01\x02 not deflate")
        with self.assertRaises(ValueError):
            dmr_link.unpack_file("Z", dmr_link.pack_file("z", b"\0" * (5 << 20))[1])   # 5 MB of nothing: too big

    def test_a_photos_size_from_its_header(self):
        def head(kind, rest):
            return b"RIFF" + struct.pack("<I", 4 + 8 + len(rest)) + b"WEBP" + kind + struct.pack("<I", len(rest)) + rest
        lossy = head(b"VP8 ", b"\x30\x01\x00\x9d\x01\x2a" + struct.pack("<HH", 640, 480 | 0x4000) + b"\0" * 20)
        lossless = head(b"VP8L", b"\x2f" + struct.pack("<I", (320 - 1) | (240 - 1) << 14) + b"\0" * 20)
        extended = head(b"VP8X", b"\x10\0\0\0" + (800 - 1).to_bytes(3, "little") + (600 - 1).to_bytes(3, "little") +
                        b"\0" * 20)
        self.assertEqual([dmr_link.webp_size(b) for b in (lossy, lossless, extended)],
                         [(640, 480), (320, 240), (800, 600)])
        for bad in (b"", b"RIFF", lossy[:29], b"JFIF" + lossy[4:], lossy[:8] + b"WAVE" + lossy[12:],
                    lossy[:12] + b"ALPH" + lossy[16:], lossy[:23] + b"\0\0\0" + lossy[26:], lossless[:20] + b"\0" +
                    lossless[21:], head(b"VP8 ", b"\x30\x01\x00\x9d\x01\x2a" + b"\0" * 24),
                    b"<html><script>alert(1)</script></html>" * 2):
            self.assertIsNone(dmr_link.webp_size(bad), bad[:30])
        try:
            from PIL import Image
        except ImportError:
            return
        for size, kw in (((333, 211), {"quality": 60}), ((97, 301), {"lossless": True}),
                         ((640, 2), {"quality": 30}), ((1, 1), {"lossless": True})):
            for mode in ("RGB", "RGBA"):
                buf = io.BytesIO()
                Image.new(mode, size, (200, 120, 40) + ((128,) if mode == "RGBA" else ())).save(buf, "WEBP", **kw)
                self.assertEqual(dmr_link.webp_size(buf.getvalue()), size, (size, kw, mode))


class TestDataMode(Base):
    def test_kept_on_and_let_go(self):
        self.run_for(6)
        self.assertFalse(self.ra.on)
        self.assertEqual(set(self.ra.ops), {radio_dgram.OP_POLL})       # off: asked how it is, nothing else
        self.assertEqual(self.a.st["dmr"]["on"], False)
        self.assertEqual((self.a.st["dmr"]["own_id"], self.a.st["dmr"]["call"]), (A_ID, "ZL1ABC"))
        self.a.store.set_settings({"on": True})
        self.run_for(1)
        self.assertTrue(self.ra.on and self.a.st["dmr"]["on"] and self.a.st["dmr"]["can_send"])
        self.run_for(120)                                               # kept on: the radio's 30 s never run out
        self.assertTrue(self.ra.on)
        self.assertIn(radio_dgram.OP_READ, self.ra.ops)
        self.a.store.set_settings({"on": False})
        self.run_for(1)
        self.assertFalse(self.ra.on)
        self.assertFalse(self.a.st["dmr"]["on"])

    def test_a_radio_left_in_data_mode_is_let_go(self):
        self.ra.keep_until = self.clock.t + 30                          # from before the Pi's service restarted
        self.run_for(11)
        self.assertFalse(self.ra.on)

    def test_firmware_without_it(self):
        old = FakeRadio(self.clock, C_ID, "ZL1ABC", firmware=False)
        c = Pi(self.clock, old, self.tmp.name, "c", features=("DMR", "DEBUGLINK"))
        self.pis.append(c)
        c.store.set_settings({"on": True})
        self.run_for(5)
        self.assertEqual(c.st["dmr"]["supported"], False)
        self.assertEqual(old.ops, [])                                   # its features say so: never asked
        # ... and one that doesn't name its features: asked once, answered "unavailable"
        d = Pi(self.clock, old, self.tmp.name, "d", features=None)
        self.pis.append(d)
        d.store.set_settings({"on": True})
        self.run_for(5)
        self.assertEqual(d.st["dmr"]["supported"], False)

    def test_firmware_that_answers_another_way(self):
        # A build whose POLL isn't the one read here (an older or a later one): left alone, said so, nothing breaks
        for how in ("short", "version"):
            with self.subTest(how=how):
                odd = FakeRadio(self.clock, C_ID, "ZL1ABC")
                real = odd.request

                def request(cmd, payload, how=how, real=real):
                    out = real(cmd, payload)
                    if payload[0] != radio_dgram.OP_POLL:
                        return out
                    return out[:40] if how == "short" else bytes([2]) + out[1:]
                odd.request = request
                c = Pi(self.clock, odd, self.tmp.name, "odd-" + how)
                self.pis.append(c)
                c.store.set_settings({"on": True, "peer_id": B_ID})
                mid = self.say(c, "hello")
                self.run_for(8)
                self.assertEqual(c.st["dmr"]["supported"], False)
                self.assertEqual(odd.ops, [radio_dgram.OP_POLL])        # asked once
                self.assertEqual(odd.on_air, [])
                self.assertEqual(c.store.msg(mid)["state"], "queued")   # it waits for a radio that can
                self.pis.remove(c)

    def test_an_answer_cut_short_is_asked_again(self):
        self.both_on()
        real = self.a.driver.request
        cut = {"n": 2}

        def request(cmd, payload):
            out = real(cmd, payload)
            if payload[0] == radio_dgram.OP_READ and cut["n"] and len(out) > 2:
                cut["n"] -= 1
                return out[:len(out) - 3]
            return out
        self.a.driver.request = request
        mid = self.say(self.a, "through a bad cable")
        self.run_for(60, lambda: self.a.store.msg(mid)["state"] in ("received", "failed"))
        self.assertEqual(cut["n"], 0)
        self.assertTrue(any("cut short" in line for line in self.a.logs), self.a.logs)
        self.assertTrue(self.ra.on)                     # the Pi went on asking: nothing stopped
        ok = self.say(self.a, "and the next one")
        self.assertTrue(self.run_for(180, lambda: self.a.store.msg(ok)["state"] == "received"))

    def test_starts_off_each_time_the_pi_starts(self):
        self.a.store.set_settings({"on": True})
        self.say(self.a, "left waiting")
        boot = dmr_store.boot_id()
        if boot is None:
            self.skipTest("no boot id here")
        self.a.store.put("boot", "another-boot")
        again = dmr_store.Store(self.a.store.folder)
        self.assertFalse(again.settings()["on"])
        self.assertEqual(dmr_store.Store(self.a.store.folder).settings()["on"], False)
        again.set_settings({"on": True})
        self.assertTrue(dmr_store.Store(self.a.store.folder).settings()["on"])  # the same start: as it was left

    def test_kept_on_after_a_restart_when_asked(self):
        if dmr_store.boot_id() is None:
            self.skipTest("no boot id here")
        self.a.store.set_settings({"on": True})
        self.b.store.set_settings({"on": True, "keep": True})       # the station at home, left on its own
        self.run_for(1)
        self.assertTrue(self.rb.on)
        # A power cut at home: the Pi starts again, and its radio with it. Nobody opens the page
        self.b.store.put("boot", "another-boot")
        self.rb.keep_until = None
        self.b.store = dmr_store.Store(self.b.store.folder)
        self.b.start()
        self.assertEqual((self.b.store.settings()["on"], self.b.store.settings()["keep"]), (True, True))
        self.run_for(3)
        self.assertTrue(self.rb.on)
        mid = self.say(self.a, "Anyone home?")
        self.assertTrue(self.run_for(15, lambda: self.a.store.msg(mid)["state"] == "received"))
        self.assertEqual(self.b.last("in")["text"], "Anyone home?")
        # Turned off by hand, it stays off through a restart, kept or not
        self.b.store.set_settings({"on": False})
        self.b.store.put("boot", "a-third-boot")
        self.assertFalse(dmr_store.Store(self.b.store.folder).settings()["on"])


class TestMessages(Base):
    def test_acknowledged_by_the_radio_then_by_the_other_pi(self):
        self.both_on()
        mid = self.say(self.a, "At the hut, all good \u2764")
        self.assertEqual(self.a.store.msg(mid)["state"], "queued")
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "acked"))
        m = self.a.store.msg(mid)
        self.assertEqual((m["done"], m["pieces"], m["rcpt"]), (1, 1, None))
        self.assertTrue(m["t_sent"] and m["t_ack"] >= m["t_sent"])
        # On the air: one datagram, beginning with our callsign in plain text, to the other radio
        dst, payload, tries = self.ra.on_air[0]
        self.assertEqual((dst, tries), (B_ID, 1))
        self.assertEqual(payload, ("ZL1ABC TP1 M %d\nAt the hut, all good \u2764" % m["num"]).encode())
        # The other Pi has it, and its receipt comes back: received
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "received"))
        m = self.a.store.msg(mid)
        self.assertEqual(m["rcpt"], 1)
        self.assertGreaterEqual(m["t_rcpt"], m["t_ack"])
        got = self.b.last("in")
        self.assertEqual((got["peer"], got["call"], got["text"], got["state"], got["read"]),
                         (A_ID, "ZL1ABC", "At the hut, all good \u2764", "received", False))
        self.assertEqual(self.rb.on_air[0][:2], (A_ID, ("ZL1ABC TP1 R %d M" % m["num"]).encode()))
        self.assertEqual(self.b.store.unread(), 1)
        self.b.store.mark_read()
        self.assertEqual(self.b.store.unread(), 0)
        # The radio's air time for it is on the message: one datagram's bursts (and its ACK of the receipt, 3 more,
        # when that came before the radio was asked)
        self.run_for(3)
        self.assertIn(self.a.store.msg(mid)["air_ms"] - bursts(len(payload)) * 60, (0, 180))

    def test_both_ways_at_once(self):
        self.both_on()
        x = self.say(self.a, "from the field")
        y = self.say(self.b, "from home")
        self.assertTrue(self.run_for(30, lambda: self.a.store.msg(x)["state"] == "received" and
                                     self.b.store.msg(y)["state"] == "received"))
        self.assertEqual(self.a.last("in")["text"], "from home")
        self.assertEqual(self.b.last("in")["text"], "from the field")

    def test_several_go_in_order(self):
        self.both_on()
        ids = [self.say(self.a, "message %d" % k) for k in range(5)]
        self.assertTrue(self.run_for(60, lambda: all(self.a.store.msg(i)["state"] == "received" for i in ids)))
        self.assertEqual([m["text"] for m in self.b.rows("in")], ["message %d" % k for k in range(5)])
        nums = [self.a.store.msg(i)["num"] for i in ids]
        self.assertEqual(nums, sorted(nums))
        self.assertEqual(len(set(nums)), 5)

    def test_no_answer_from_the_other_radio(self):
        self.both_on()
        self.rb.deaf = True
        mid = self.say(self.a, "anyone?")
        self.assertTrue(self.run_for(40, lambda: self.a.store.msg(mid)["state"] == "failed"))
        m = self.a.store.msg(mid)
        self.assertIn("didn't acknowledge", m["error"])
        self.assertIn(str(B_ID), m["error"])
        self.assertEqual([t for _, _, t in self.ra.on_air], [1, 2, 3, 4])   # the radio's four tries, no more
        self.assertEqual(self.b.rows("in"), [])
        # Sent again once the other radio hears: a new message, with a new number
        self.rb.deaf = False
        new = self.a.store.again(mid)
        self.assertIsNone(self.a.store.msg(mid))
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(new)["state"] == "received"))
        self.assertNotEqual(self.a.store.msg(new)["num"], m["num"])

    def test_a_file_to_a_radio_that_isnt_there_costs_one_pieces_tries(self):
        self.both_on()
        self.rb.deaf = True
        mid = self.send_file(self.a, "notes.bin", os.urandom(4000))
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.run_for(40)
        # Its first piece, four times; the second never went to the radio behind it
        self.assertEqual([(p.split(b"\n")[0].split()[4], t) for _, p, t in self.ra.on_air],
                         [(b"0", 1), (b"0", 2), (b"0", 3), (b"0", 4)])
        self.assertEqual(self.a.driver.tags, {})
        # ... and once one has been acknowledged, two are with the radio at a time
        self.rb.deaf = False
        again = self.a.store.again(mid)
        most = []
        self.assertTrue(self.run_for(120, lambda: most.append(len(self.a.driver.tags)) or
                                     self.a.store.msg(again)["state"] == "received"))
        self.assertEqual(max(most), 2)

    def test_a_weak_link_costs_tries_not_the_message(self):
        self.both_on()
        self.rb.lossy = 2                               # the third try is heard
        mid = self.say(self.a, "third time lucky")
        self.assertTrue(self.run_for(40, lambda: self.a.store.msg(mid)["state"] == "received"))
        self.assertEqual([t for d, _, t in self.ra.on_air if d == B_ID][:3], [1, 2, 3])
        self.assertEqual(len(self.b.rows("in")), 1)

    def test_the_other_radio_answers_but_its_pi_is_not_there(self):
        self.a.store.set_settings({"on": True})         # B's Pi has DMR data off: its radio still acknowledges
        self.run_for(1)
        mid = self.say(self.a, "hello?")
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "acked"))
        self.assertIsNone(self.a.store.msg(mid)["rcpt"])
        self.run_for(dmr_link.RECEIPT_S + 2)
        m = self.a.store.msg(mid)
        self.assertEqual((m["state"], m["rcpt"]), ("acked", 0))     # the radio has it; no receipt came
        self.assertEqual(self.b.rows(), [])

    def test_a_station_of_another_callsign(self):
        self.rb.call = "ZL2XYZ"
        self.both_on()
        mid = self.say(self.a, "Hello ZL2XYZ")
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "acked"))
        got = self.b.last("in")
        self.assertEqual((got["call"], got["text"]), ("ZL1ABC", "Hello ZL2XYZ"))
        self.run_for(dmr_link.RECEIPT_S + 2)
        self.assertEqual(self.a.store.msg(mid)["rcpt"], 0)
        self.assertEqual(self.rb.on_air, [])            # their Pi sent nothing on its own: we aren't its callsign
        # They write back: we show it, send no receipt, and know from now on that no receipt comes from there
        back = self.say(self.b, "Hello ZL1ABC")
        self.assertTrue(self.run_for(10, lambda: self.b.store.msg(back)["state"] == "acked"))
        self.assertEqual(self.a.last("in")["call"], "ZL2XYZ")
        n = len(self.ra.on_air)
        self.run_for(5)
        self.assertEqual(len(self.ra.on_air), n)
        again = self.say(self.a, "and again")
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(again)["state"] == "acked"))
        self.assertEqual(self.a.store.msg(again)["rcpt"], 0)        # at once: none is expected

    def test_the_same_one_twice_is_kept_once_and_answered_twice(self):
        self.both_on()
        link = self.b.driver.link
        d = dmr_link.text_dgram("ZL1ABC", 77, "only once")
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, d)
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, d)
        self.assertEqual([m["text"] for m in self.b.rows("in")], ["only once"])
        self.assertEqual(len(link.receipts), 2)
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, dmr_link.text_dgram("ZL1ABC", 77, "another text"))
        self.assertEqual(len(self.b.rows("in")), 2)
        # Not to our port, or not in the format: not ours
        link.receive(A_ID, dmr_link.PORT, 4007, 1, dmr_link.text_dgram("ZL1ABC", 78, "wrong port"))
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, b"\x00\x01 something else")
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, b"ZL1ABC TP1 F 5 x y z\nbroken")
        link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, b"ZL1ABC TP1 R 5")
        self.assertEqual(len(self.b.rows("in")), 2)

    def test_turned_off_while_they_wait(self):
        self.both_on()
        self.ra.deny = radio_dgram.CH_NOT_DMR           # nothing can go: they wait
        self.run_for(3)
        x, y = self.say(self.a, "one"), self.say(self.a, "two")
        self.run_for(3)
        self.assertEqual(self.a.store.msg(x)["state"], "queued")
        self.a.store.set_settings({"on": False})
        self.run_for(1)
        for i in (x, y):
            self.assertEqual((self.a.store.msg(i)["state"], self.a.store.msg(i)["error"]),
                             ("failed", "DMR data was turned off"))
        self.ra.deny = 0
        self.a.store.set_settings({"on": True})
        self.run_for(10)
        self.assertEqual(self.ra.on_air, [])            # and they don't go later by themselves


class TestFiles(Base):
    def test_a_file_in_pieces_each_acknowledged(self):
        self.both_on()
        data = ("Day %d: fine, light westerly, river low.\n" * 60 % tuple(range(60))).encode() + os.urandom(900)
        mid = self.send_file(self.a, "trip log.txt", data)
        m = self.a.store.msg(mid)
        self.assertEqual(m["ftype"], "Z")
        n = m["pieces"]
        self.assertGreaterEqual(n, 3)
        seen = []
        self.assertTrue(self.run_for(60, lambda: seen.append(self.a.store.msg(mid)["done"]) or
                                     self.a.store.msg(mid)["state"] == "received"))
        self.assertEqual(sorted(set(seen)), list(range(n + 1)))         # the page saw every piece acknowledged
        m = self.a.store.msg(mid)
        self.assertEqual((m["done"], m["rcpt"]), (n, 1))
        self.assertEqual(len([1 for d, _, _ in self.ra.on_air if d == B_ID]), n)
        # Each piece says what it is in plain text, the first its name too
        first = dmr_link.parse(self.ra.on_air[0][1])
        self.assertEqual(first["args"][:3], ["0", str(n), str(m["bytes"])])
        self.assertEqual(first["args"][4:], ["Z", "trip", "log.txt"])
        self.assertEqual(int(first["args"][3], 16), m["crc"])
        # The other Pi has the file as it was, and said so
        got = self.b.last("in")
        self.assertEqual((got["kind"], got["state"], got["name"], got["orig"], got["done"], got["pieces"]),
                         ("file", "received", "trip log.txt", len(data), n, n))
        with open(self.b.store.path(got["file"]), "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(self.rb.on_air[-1][1], ("ZL1ABC TP1 R %d F ok" % m["num"]).encode())
        # Its air time: the pieces' bursts, as the radio counted them
        self.run_for(3)
        self.assertIn(self.a.store.msg(mid)["air_ms"] -
                      sum(bursts(len(p)) for d, p, _ in self.ra.on_air if d == B_ID) * 60, (0, 180))

    def test_a_photo_and_the_progress_at_the_other_end(self):
        self.both_on()
        webp = (b"RIFF" + struct.pack("<I", 2022) + b"WEBPVP8 " + struct.pack("<I", 2010) +
                b"\x30\x01\x00\x9d\x01\x2a" + struct.pack("<HH", 400, 300) + os.urandom(2000))
        mid = self.send_file(self.a, "summit.webp", webp, photo=True)
        states = []
        self.assertTrue(self.run_for(60, lambda: states.append([r["state"] for r in self.b.rows("in")]) or
                                     self.a.store.msg(mid)["state"] == "received"))
        self.assertIn(["receiving"], states)
        got = self.b.last("in")
        self.assertEqual((got["ftype"], got["name"], got["state"]), ("P", "summit.webp", "received"))
        self.assertEqual((got["w"], got["h"]), (400, 300))      # read from it: the page keeps its place
        with open(self.b.store.path(got["file"]), "rb") as f:
            self.assertEqual(f.read(), webp)
        # Called a photo, and it isn't one: kept as it came, with no size, so the page only ever saves it
        fake = b"<html><script>alert(1)</script></html>" * 3
        mid = self.send_file(self.a, "page.webp", fake, photo=True)
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(mid)["state"] == "received"))
        got = self.b.last("in")
        self.assertEqual((got["ftype"], got["state"], got["w"], got["h"]), ("P", "received", None, None))

    def test_the_biggest_file_goes_inside_its_air_time(self):
        self.both_on()
        data = os.urandom(dmr_link.FILE_MAX)
        mid = self.send_file(self.a, "big.bin", data)
        self.assertEqual(self.a.store.msg(mid)["pieces"], 35)
        t0, air0 = self.clock.t, self.ra.air_ms
        self.assertTrue(self.run_for(400, lambda: self.a.store.msg(mid)["state"] in ("received", "failed")))
        m = self.a.store.msg(mid)
        self.assertEqual((m["state"], m["done"]), ("received", 35))
        self.assertLess(m["air_ms"], 125000)            # about 2 minutes: 34 pieces of 3.5 s and a short one
        self.assertLess(self.ra.air_ms - air0, 125000)
        took = self.clock.t - t0
        self.assertLess(took, 35 * 4.5)                 # two with the radio at once: no cable time between pieces
        with open(self.b.store.path(self.b.last("in")["file"]), "rb") as f:
            self.assertEqual(f.read(), data)

    def test_never_past_two_and_a_half_minutes_on_the_air(self):
        self.both_on()
        self.rb.lossy = 1                               # every piece twice: twice the air time
        air0 = self.ra.air_ms
        mid = self.send_file(self.a, "big.bin", os.urandom(dmr_link.FILE_MAX))
        self.assertTrue(self.run_for(900, lambda: self.a.store.msg(mid)["state"] in ("received", "failed")))
        m = self.a.store.msg(mid)
        self.assertEqual(m["state"], "failed")
        self.assertIn("wouldn't fit in 2.5 minutes on the air", m["error"])
        self.assertTrue(0 < m["done"] < 35)
        self.assertIn("%d of its 35 pieces were acknowledged" % m["done"], m["error"])
        n = len(self.ra.on_air)
        self.run_for(30)
        self.assertEqual(len(self.ra.on_air), n)        # nothing was with the radio when it stopped: nothing more goes
        used = self.ra.air_ms - air0
        self.assertLessEqual(used, 150000)
        self.assertGreater(used, 125000)                # and it went on while a piece's every try still fit
        self.assertEqual(self.a.store.msg(mid)["air_ms"], used)
        got = self.b.last("in")
        self.assertEqual(got["state"], "receiving")
        self.run_for(dmr_link.RX_IDLE_S + 5)
        got = self.b.store.msg(got["id"])
        self.assertEqual(got["state"], "failed")
        self.assertIn("stopped coming", got["error"])

    def test_the_worst_the_radio_can_do_stays_inside_them_too(self):
        # The other radio goes quiet at any moment: what our radio has then takes every try it makes, and the file
        # still isn't on the air more than 2.5 minutes. With the radio set to 8 tries, and at rate 3/4, as well
        for tries, block, lossy in ((4, 10, 0), (4, 10, 1), (4, 10, 2), (8, 10, 1), (4, 16, 2), (8, 16, 3)):
            for quiet_at in range(60, 150, 6):
                with self.subTest(tries=tries, block=block, lossy=lossy, quiet_at=quiet_at):
                    self.tearDown() if hasattr(self, "_again") else None
                    self.setUp()
                    self._again = True
                    self.ra.tries, self.ra.block, self.rb.block = tries, block, block
                    self.both_on()
                    self.rb.lossy = lossy
                    air0 = self.ra.air_ms
                    mid = self.send_file(self.a, "big.bin", os.urandom(dmr_link.FILE_MAX))
                    self.run_for(900, lambda: self.ra.air_ms - air0 >= quiet_at * 1000 or
                                 self.a.store.msg(mid)["state"] in ("received", "failed"))
                    self.rb.deaf = True
                    self.assertTrue(self.run_for(600, lambda: self.a.store.msg(mid)["state"] in ("acked", "received",
                                                                                              "failed")))
                    self.run_for(60)                    # whatever the radio still had goes
                    self.assertLessEqual(self.ra.air_ms - air0, 150000)
                    self.assertFalse(self.ra.queue or self.ra.sending)

    def test_both_ways_on_a_poor_path_everything_ends(self):
        # A third of all tries lost, both stations sending at once: every message and file ends one way or the
        # other, none is left waiting, and none is on the air more than its 2.5 minutes
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                self.setUp()
                rng = random.Random(seed)
                self.ra.rng = self.rb.rng = rng
                self.ra.p_loss = self.rb.p_loss = 0.33
                self.both_on()
                mine = []
                for pi in (self.a, self.b):
                    mine.append((pi, self.say(pi, "one from seed %d" % seed)))
                    mine.append((pi, self.send_file(pi, "notes.bin", bytes(rng.randrange(256) for _ in range(5000)))))
                    mine.append((pi, self.say(pi, "and another")))
                    mine.append((pi, self.send_file(pi, "photo.webp", bytes(rng.randrange(256) for _ in range(9000)),
                                                    photo=True)))
                done = ("received", "failed")
                self.assertTrue(self.run_for(3000, lambda: all(
                    pi.store.msg(m)["state"] in done or (pi.store.msg(m)["state"] == "acked" and
                                                        pi.store.msg(m)["rcpt"] == 0) for pi, m in mine)))
                self.run_for(10)                        # the last receipt's own end, and the radio's count after it
                rows = [pi.store.msg(m) for pi, m in mine]
                self.assertGreaterEqual(sum(r["state"] == "received" for r in rows), 6, [r["error"] for r in rows])
                for r in rows:
                    self.assertLessEqual(r["air_ms"], 150000)
                    self.assertTrue(r["state"] != "failed" or r["error"])
                for pi in (self.a, self.b):
                    self.assertEqual([r["state"] for r in pi.rows("out") if r["state"] in ("queued", "sending")], [])
                    self.assertFalse(pi.driver.link.busy())
                    self.assertEqual(pi.driver.link.side, {})
                # What came whole is what was sent
                for pi, other in ((self.a, self.b), (self.b, self.a)):
                    for r in pi.rows("out"):
                        if r["kind"] == "file" and r["state"] == "received":
                            got = [g for g in other.rows("in") if g["kind"] == "file" and g["num"] == r["num"] and
                                   g["state"] == "received"]
                            self.assertEqual(len(got), 1)
                            with open(pi.store.path(r["file"]), "rb") as f1, \
                                    open(other.store.path(got[0]["file"]), "rb") as f2:
                                self.assertEqual(dmr_link.unpack_file(r["ftype"], f1.read()), f2.read())

    def test_the_radio_says_how_it_sends(self):
        # Its rate and its tries come with POLL: the times shown and the 2.5 minutes rest on them
        self.both_on()
        self.assertEqual((self.a.driver.link.tries, self.a.driver.link.block), (4, 10))
        self.assertEqual((self.a.st["dmr"]["tries"], self.a.st["dmr"]["block"]), (4, 10))
        self.assertAlmostEqual(self.a.driver.link.worst_s(568), 4 * 64 * 0.06)
        self.ra.tries, self.ra.block = 8, 16
        self.run_for(3)
        self.assertEqual((self.a.driver.link.tries, self.a.driver.link.block), (8, 16))
        self.assertAlmostEqual(self.a.driver.link.worst_s(568), 8 * 42 * 0.06)
        self.assertEqual(self.a.st["dmr"]["block"], 16)
        self.ra.tries, self.ra.block = 0, 7            # nonsense from the radio: the DM-32UV's own, not a guess
        self.run_for(3)
        self.assertEqual((self.a.driver.link.tries, self.a.driver.link.block), (4, 10))

    def test_damaged_on_the_way_is_said_so(self):
        self.both_on()
        data = os.urandom(1000)
        mid = self.send_file(self.a, "x.bin", data)
        link = self.b.driver.link
        real = link.receive

        def spoil(src, sport, dport, flags, payload):
            d = dmr_link.parse(payload)
            if d and d["kind"] == "F" and d["args"][0] == "1":
                payload = payload[:-1] + bytes([payload[-1] ^ 0xFF])
            real(src, sport, dport, flags, payload)
        link.receive = spoil
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.assertIn("damaged", self.a.store.msg(mid)["error"])
        self.assertEqual(self.b.last("in")["state"], "failed")
        self.assertIsNone(self.b.last("in")["file"])

    def test_a_piece_the_other_pi_missed(self):
        self.both_on()
        mid = self.send_file(self.a, "x.bin", os.urandom(2000))
        link = self.b.driver.link
        real = link.receive

        def lose(src, sport, dport, flags, payload):
            d = dmr_link.parse(payload)
            if not (d and d["kind"] == "F" and d["args"][0] == "2"):
                real(src, sport, dport, flags, payload)
        link.receive = lose
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.assertEqual(self.a.store.msg(mid)["error"], "The other Pi missed 1 of its 5 pieces")
        # Sent again whole, it arrives
        link.receive = real
        new = self.a.store.again(mid)
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(new)["state"] == "received"))

    def test_what_isnt_a_file_of_ours_is_left_alone(self):
        self.both_on()
        link = self.b.driver.link
        rx = lambda d: link.receive(A_ID, dmr_link.PORT, dmr_link.PORT, 1, d)   # noqa: E731
        rx(dmr_link.file_dgram("ZL1ABC", 5, 0, 1, dmr_link.FILE_MAX + 1, 1, b"x" * 480, "B", "big"))
        rx(dmr_link.file_dgram("ZL1ABC", 5, 3, 2, 600, 1, b"x" * 120))             # piece 3 of 2
        rx(dmr_link.file_dgram("ZL1ABC", 5, 0, 2, 600, 1, b"x" * 100, "B", "short"))   # a piece of the wrong length
        rx(dmr_link.file_dgram("ZL1ABC", 5, 0, 9, 600, 1, b"x" * 480, "B", "count"))   # more pieces than its bytes
        self.assertEqual(self.b.rows("in"), [])
        for k in range(6):                              # more files at once than it keeps: the extra aren't begun
            rx(dmr_link.file_dgram("ZL1ABC", 10 + k, 0, 2, 600, 1, b"x" * 480, "B", "f%d" % k))
        self.assertEqual(len(self.b.rows("in")), dmr_link.RX_MAX)
        rx(dmr_link.file_dgram("ZL1ABC", 10, 0, 2, 600, 1, b"x" * 480, "B", "../../../etc/cron.d/evil"))
        self.assertNotIn("/", self.b.store.msg(self.b.rows("in")[0]["id"])["name"])


class TestTheRadioSaysNo(Base):
    def test_a_channel_that_cant_send(self):
        self.both_on()
        for deny, word in ((radio_dgram.CH_NOT_DMR, "DMR channel"), (radio_dgram.CH_NOT_SIMPLEX, "repeater"),
                           (radio_dgram.CH_NOT_AMATEUR, "amateur band"), (radio_dgram.CH_TX_DENIED, "transmit"),
                           (radio_dgram.CH_PRIVACY, "privacy key")):
            self.ra.deny = deny
            self.run_for(3)
            st = self.a.st["dmr"]
            self.assertEqual((st["on"], st["can_send"], st["deny"]), (True, False, deny))
            self.assertIn(word, st["why"])
        puts = self.ra.ops.count(radio_dgram.OP_PUT)
        mid = self.say(self.a, "waiting for the channel")
        self.run_for(5)
        self.assertEqual(self.a.store.msg(mid)["state"], "queued")
        self.assertEqual(self.ra.ops.count(radio_dgram.OP_PUT), puts)   # nothing was even handed to the radio
        self.ra.deny = 0
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["state"] == "received"))

    def test_the_channel_changed_under_a_file(self):
        self.both_on()
        mid = self.send_file(self.a, "x.bin", os.urandom(3000))
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["done"] >= 2))
        self.ra.deny = radio_dgram.CH_PRIVACY
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.assertIn("privacy key", self.a.store.msg(mid)["error"])
        self.assertIn("privacy key", self.a.st["dmr"]["refused"])

    def test_no_callsign_on_the_radio(self):
        self.ra.call = ""
        self.both_on()
        mid = self.say(self.a, "who am I")
        self.run_for(5)
        self.assertEqual(self.a.store.msg(mid)["state"], "queued")
        self.assertIsNone(self.a.st["dmr"]["call"])
        self.assertEqual(self.ra.on_air, [])
        self.ra.call = "ZL1ABC"
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["state"] == "received"))

    def test_a_full_radio_queue_and_air_time_used_up(self):
        self.both_on()
        self.ra.full_next = 3
        mid = self.say(self.a, "in a moment")
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["state"] == "received"))
        self.assertEqual(self.ra.full_next, 0)
        self.assertEqual(len([1 for d, _, _ in self.ra.on_air if d == B_ID]), 1)    # asked again, sent once
        self.ra.budget = -8000.0                        # 8 s over: back in 32 s
        mid = self.say(self.a, "when there is air time")
        self.run_for(10)
        self.assertEqual(self.a.store.msg(mid)["state"], "queued")
        self.assertIn("air time", self.a.st["dmr"]["refused"])
        self.assertTrue(self.run_for(60, lambda: self.a.store.msg(mid)["state"] == "received"))

    def test_the_radio_gone_under_a_file(self):
        self.both_on()
        mid = self.send_file(self.a, "x.bin", os.urandom(3000))
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["done"] >= 1))
        self.ra.unanswered = True
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.assertIn("stopped answering", self.a.store.msg(mid)["error"])
        self.assertEqual(self.a.st["dmr"]["radio"], False)

    def test_data_mode_ended_on_the_radio(self):
        self.both_on()
        mid = self.send_file(self.a, "x.bin", os.urandom(3000))
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["done"] >= 1))
        self.ra.keep_until = None                       # the radio let it go (as after its 30 s)
        self.ra.queue.clear()
        self.ra.sending = None
        self.assertTrue(self.run_for(10, lambda: self.a.store.msg(mid)["state"] == "failed"))
        self.assertIn("data mode ended on the radio", self.a.store.msg(mid)["error"].lower())
        self.run_for(0.5)
        self.assertTrue(self.ra.on)                     # and it was asked for again at once: DMR data is still on
        self.assertEqual(self.a.driver.tags, {})
        ok = self.say(self.a, "and on it goes")
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(ok)["state"] == "received"))

    def test_the_service_restarted_under_a_file(self):
        self.both_on()
        mid = self.send_file(self.a, "x.bin", os.urandom(3000))
        later = self.say(self.a, "after it")
        self.assertTrue(self.run_for(20, lambda: self.a.store.msg(mid)["done"] >= 1))
        self.a.start()                                  # a new driver on the same store
        self.assertEqual(self.a.store.msg(mid)["state"], "failed")
        self.assertIn("restarted", self.a.store.msg(mid)["error"])
        self.assertEqual(self.a.store.msg(later)["state"], "queued")    # the one that hadn't begun still goes
        self.assertTrue(self.run_for(40, lambda: self.a.store.msg(later)["state"] == "received"))


class TestTests(Base):
    def test_the_link_test(self):
        self.both_on()
        self.a.store.add_cmd("test", {"kind": "link"})
        self.assertTrue(self.run_for(20, lambda: (self.a.store.get("test") or {}).get("state") == "done"))
        t = self.a.store.get("test")
        self.assertEqual((t["kind"], t["peer"], t["pieces"], t["acked"], t["rcpt"]), ("link", B_ID, 1, 1, 1))
        self.assertTrue(0.3 < t["ack_s"] < 3 and 0 < t["rcpt_s"] < 5)
        self.assertEqual(self.b.rows(), [])             # a test leaves nothing in the other Pi's list
        self.assertTrue(self.ra.on_air[0][1].startswith(b"ZL1ABC TP1 T "))
        self.assertIn(b"KERCHUNK LINK TEST", self.ra.on_air[0][1])    # its filler is plain text
        self.run_for(3)
        self.assertEqual(self.a.store.get("test")["air_s"], round(bursts(64) * 0.06, 1))

    def test_the_speed_test(self):
        self.both_on()
        self.a.store.add_cmd("test", {"kind": "speed"})
        seen = []
        self.assertTrue(self.run_for(120, lambda: seen.append((self.a.store.get("test") or {}).get("acked")) or
                                     (self.a.store.get("test") or {}).get("state") == "done"))
        t = self.a.store.get("test")
        self.assertEqual((t["pieces"], t["acked"], t["rcpt"], t["bytes"]), (10, 10, 10, 10 * 568))
        self.assertEqual(sorted(set(x for x in seen if x is not None)), list(range(11)))
        # The stand-in's air: 3.78 s a datagram at rate 1/2 and 0.4 s for the ACK, so about 4.2 s each, 10 of them
        self.assertTrue(38 < t["ack_s"] < 46, t["ack_s"])
        self.assertEqual(t["bps"], round(t["bytes"] / t["ack_s"]))
        self.assertTrue(120 < t["bps"] < 150, t["bps"])
        self.run_for(3)
        self.assertEqual(self.a.store.get("test")["air_s"], round(10 * bursts(568) * 0.06, 1))

    def test_no_answer_and_stop(self):
        self.both_on()
        self.rb.deaf = True
        self.a.store.add_cmd("test", {"kind": "link"})
        self.assertTrue(self.run_for(40, lambda: (self.a.store.get("test") or {}).get("state") == "failed"))
        self.assertIn("didn't acknowledge", self.a.store.get("test")["error"])
        self.rb.deaf = False
        self.a.store.add_cmd("test", {"kind": "speed"})
        self.assertTrue(self.run_for(20, lambda: (self.a.store.get("test") or {}).get("acked", 0) >= 2))
        self.a.store.add_cmd("test_stop", None)
        self.run_for(1)
        t = self.a.store.get("test")
        self.assertEqual((t["state"], t["error"]), ("failed", "Stopped"))
        n = len(self.ra.on_air)
        self.run_for(20)
        self.assertLessEqual(len(self.ra.on_air) - n, 2)    # the two the radio had; no more are handed

    def test_what_a_test_needs(self):
        self.a.store.add_cmd("test", {"kind": "link"})
        self.run_for(1)
        self.assertEqual(self.a.store.get("test")["error"], "Turn DMR data on first")
        self.a.store.set_settings({"on": True, "peer_id": ""})
        self.a.store.add_cmd("test", {"kind": "link"})
        self.run_for(1)
        self.assertEqual(self.a.store.get("test")["error"], "Set your other station's DMR ID first")

    def test_the_other_pi_not_there(self):
        self.a.store.set_settings({"on": True})
        self.run_for(1)
        self.a.store.add_cmd("test", {"kind": "link"})
        self.assertTrue(self.run_for(20, lambda: (self.a.store.get("test") or {}).get("state") == "waiting"))
        self.run_for(dmr_link.RECEIPT_S + 2)
        t = self.a.store.get("test")
        self.assertEqual((t["state"], t["acked"], t["rcpt"]), ("done", 1, None))


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = dmr_store.Store(self.tmp.name)

    def test_settings(self):
        self.assertEqual(self.s.settings(), {"on": False, "keep": False, "peer_id": 0, "peer_name": ""})
        r0 = self.s.revs().get("settings")
        self.assertEqual(self.s.set_settings({"peer_id": " 530 0002 ", "peer_name": "  Home   base "}),
                         {"on": False, "keep": False, "peer_id": 5300002, "peer_name": "Home base"})
        self.assertEqual(self.s.set_settings({"keep": 1})["keep"], True)
        self.assertNotEqual(self.s.revs().get("settings"), r0)
        self.assertEqual(self.s.set_settings({"peer_id": ""})["peer_id"], 0)
        for bad in ("abc", "0x10", "16776416", "-5", "12.5"):
            with self.assertRaises(ValueError):
                self.s.set_settings({"peer_id": bad})
        self.assertEqual(self.s.settings()["peer_id"], 0)

    def test_numbers_go_round(self):
        self.assertEqual([self.s.next_num() for _ in range(3)], [1, 2, 3])
        self.s.put("num", 65534)
        self.assertEqual([self.s.next_num() for _ in range(3)], [65535, 1, 2])

    def test_delete_clear_and_again(self):
        fn = self.s.save_file("a b/c.txt", b"data")
        self.assertNotIn("/", fn)
        f = self.s.add("out", 5, "file", "failed", name="c.txt", file=fn, ftype="B", bytes=4, pieces=1, error="x")
        t = self.s.add("out", 5, "text", "sending", text="going")
        i = self.s.add("in", 5, "text", "received", text="hello", call="ZL1ABC")
        with self.assertRaises(ValueError):
            self.s.delete(t)                            # going now
        with self.assertRaises(ValueError):
            self.s.again(t)
        with self.assertRaises(ValueError):
            self.s.again(i)                             # not ours
        new = self.s.again(f)
        self.assertEqual((self.s.msg(new)["state"], self.s.msg(new)["file"], self.s.msg(new)["error"]),
                         ("queued", fn, None))
        self.assertTrue(os.path.exists(self.s.path(fn)))            # its file went with it
        self.s.set(new, state="failed")
        self.s.delete(new)
        self.assertFalse(os.path.exists(self.s.path(fn)))
        self.s.clear()
        self.assertEqual([m["id"] for m in self.s.list()], [t])     # what is going stays
        gone = self.s.add("out", 5, "file", "failed", name="c.txt", file="nothing-there", ftype="B")
        with self.assertRaises(ValueError):
            self.s.again(gone)

    def test_the_oldest_go(self):
        for k in range(dmr_store.KEEP + 20):
            self.s.add("in", 5, "text", "received", text=str(k))
        rows = self.s.list(1000)
        self.assertEqual(len(rows), dmr_store.KEEP)
        self.assertEqual(rows[-1]["text"], str(dmr_store.KEEP + 19))


if __name__ == "__main__":
    unittest.main()
