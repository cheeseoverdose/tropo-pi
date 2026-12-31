#!/usr/bin/env python3
# test_radio_packet.py - packet radio through the cable (pi/radio_packet.py) against a stand-in for the radio that
# answers PKT as Tropo's docs/spec/debuglink.md 3.33 says: two Pis, each with its radio, the radios on one
# channel. Connect and talk, the mailbox, a busy radio queue, packet mode kept on and let go, the APRS messages list
# copied and ours sent one at a time (delivered, failed, refused), marks read and deletes taken to the radio, firmware
# without packet radio, KISS over TCP.
#
#   python3 -m unittest discover -s tests

import os
import socket
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import ax25          # noqa: E402
import packet_store  # noqa: E402
import radio_packet  # noqa: E402


class LinkError(Exception):
    pass


class NoAnswer(LinkError):
    pass


STATUS = {1: "unknown command", 2: "bad argument", 3: "busy", 4: "unavailable", 7: "refused"}


class Clock:
    def __init__(self):
        self.t = time.time()

    def now(self):
        return self.t


class FakeRadio:
    """The radio's side of PKT, as the spec has it: packet mode kept on by POLL for 30 s, a 512 byte ring of frames
    heard, PUT into a 328 byte buffer, SEND checked and queued (two at most, 8 at once then one every 2 s), our frames
    on the air 0.3 s later; the APRS messages list (8, newest first) with its serial"""

    def __init__(self, clock, call, can_send=True, firmware=True):
        self.clock, self.call, self.can_send, self.firmware = clock, call, can_send, firmware
        self.keep_until = None
        self.kiss = False
        self.ring = []
        self.stage = bytearray(328)
        self.queue = []                 # (when it goes, frame)
        self.tokens, self.refill = 8, clock.t
        self.others = []                # the radios that hear this one
        self.rx = self.tx = self.dropped = self.lost = 0
        self.serial = 1
        self.msgs = []                  # dicts: state, read, ms, station, msgno, text; newest first
        self.pending = None             # our message being sent: (its entry, when it's delivered or fails)
        self.ops = []
        self.full_next = 0              # SENDs to answer "no room" before taking one
        self.refuse_msgs = False

    @property
    def on(self):
        return self.keep_until is not None and self.clock.t < self.keep_until

    def hear(self, frame):
        if not self.on:
            return
        if sum(len(f) + 2 for f in self.ring) + len(frame) + 2 > 512:
            self.lost += 1
            return
        self.ring.append(bytes(frame))
        self.rx += 1

    def ms(self):
        return int(self.clock.t * 1000) & 0xFFFFFFFF

    def add_msg(self, state, station, text, msgno="", read=0):
        self.msgs.insert(0, {"state": state, "read": read, "ms": self.ms(), "station": station, "msgno": msgno,
                             "text": text})
        del self.msgs[8:]
        self.serial += 1
        return self.msgs[0]

    def tick(self):
        t = self.clock.t
        if t - self.refill >= 2.0:
            self.tokens = min(8, self.tokens + int((t - self.refill) // 2))
            self.refill = t
        while self.queue and self.queue[0][0] <= t:
            _, f = self.queue.pop(0)
            self.tx += 1
            for o in self.others:
                o.hear(f)
        if self.pending is not None and t >= self.pending[1]:
            entry, _, final = self.pending
            entry["state"] = final
            self.pending = None
            self.serial += 1

    def request(self, cmd, payload):
        if cmd != radio_packet.PKT:
            raise LinkError("unknown command")
        if not self.firmware:
            raise LinkError(STATUS[4])
        op = payload[0]
        self.ops.append(op)
        if op == radio_packet.OP_POLL:
            ask = payload[1]
            if ask == 1 and not self.kiss:
                self.keep_until = self.clock.t + 30
            elif ask == 0:
                self.keep_until = None
            if not self.on:
                self.ring.clear()
                self.queue.clear()
            flags = (1 if self.on else 0) | (2 if self.kiss else 0) | (4 if self.on else 0) | \
                (16 if self.queue else 0) | (32 if self.pending else 0) | (64 if self.can_send else 0)
            c = self.call.encode()
            return struct.pack("<BBIIHBBIIIIIB", 1, flags, 144650000, 144650000 if self.can_send else 0,
                               sum(len(f) + 2 for f in self.ring), len(self.queue), self.tokens, self.rx, self.tx,
                               self.dropped, self.lost, self.serial, len(c)) + c
        if op == radio_packet.OP_READ:
            out, n, room = bytearray(), 0, 1023 - 1
            while self.ring and len(out) + 2 + len(self.ring[0]) <= room:
                f = self.ring.pop(0)
                out += struct.pack("<H", len(f)) + f
                n += 1
            return bytes([n]) + bytes(out)
        if op == radio_packet.OP_PUT:
            at = payload[1] | payload[2] << 8
            data = payload[3:]
            assert len(payload) <= 64 and at + len(data) <= 328
            self.stage[at:at + len(data)] = data
            return b""
        if op == radio_packet.OP_SEND:
            n = payload[1] | payload[2] << 8
            f = bytes(self.stage[:n])
            if not self.on:
                return b"\x01"
            try:
                frame = ax25.decode(f)
            except ax25.FrameError:
                return b"\x02"
            if frame.src[0] != self.call.split("-")[0]:
                return b"\x03"
            if not self.can_send:
                return b"\x05"
            if self.full_next or len(self.queue) >= 2 or self.tokens == 0:
                self.full_next = max(0, self.full_next - 1)
                return b"\x06"
            self.tokens -= 1
            self.queue.append((self.clock.t + 0.3, f))
            return b"\x00"
        if op == radio_packet.OP_MSGS:
            out = bytearray([len(self.msgs)])
            for m in self.msgs:
                out += struct.pack("<BBII", m["state"], m["read"], m["ms"], max(0, self.ms() - m["ms"]) // 1000)
                for k in ("station", "msgno", "text"):
                    v = m[k].encode()
                    out += bytes([len(v)]) + v
            return bytes(out)
        if op == radio_packet.OP_MSG_SEND:
            opts, n = payload[1], payload[2] | payload[3] << 8
            line = bytes(self.stage[:n]).decode()
            to, text = line.split(" ", 1)
            if self.refuse_msgs:
                raise LinkError(STATUS[7])
            if opts & 2:
                text += " @36.8485S 174.7633E"
            if self.pending is not None:
                self.pending[0]["state"] = 4        # replaced: no more tries
            entry = self.add_msg(1 if opts & 1 else 3, to.upper(), text, "7" if opts & 1 else "", read=1)
            if opts & 1:
                final = 5 if "reject" in text else 4 if "nobody" in text else 2
                self.pending = (entry, self.clock.t + 3.0, final)
            return b""
        if op in (radio_packet.OP_MSG_READ, radio_packet.OP_MSG_DEL):
            idx, ms = payload[1], struct.unpack_from("<I", payload, 2)[0]
            if idx >= len(self.msgs) or self.msgs[idx]["ms"] != ms:
                raise LinkError(STATUS[2])
            if op == radio_packet.OP_MSG_DEL:
                del self.msgs[idx]
            else:
                self.msgs[idx]["read"] |= 1
            self.serial += 1
            return b""
        raise LinkError(STATUS[2])


class Pi:
    """One Pi: its store, its driver on its radio"""

    def __init__(self, clock, radio, folder, name):
        self.radio = radio
        self.store = packet_store.Store(os.path.join(folder, name + ".db"))
        self.status = {}
        self.logs = []
        self.drv = radio_packet.Driver(radio.request, self.store, self.status.update, self.log, now=clock.now,
                                       link_error=LinkError, no_answer=NoAnswer, kiss_port=0, wall=clock.now)
        self.drv.reset("radio-" + name)

    def log(self, *a):
        self.logs.append(" ".join(str(x) for x in a))

    def loop(self, clock):
        self.drv.tick()
        if self.drv.due(clock.t):
            self.drv.step(clock.t)

    def term(self, kind=None):
        out = []
        for r in self.store.term_after(0, 5000):
            if kind is not None and r["kind"] != kind:
                continue
            if r["cont"] and out:
                out[-1] += r["text"]
            else:
                out.append(r["text"])
        return out


class TestOffAtBoot(unittest.TestCase):
    """Packet mode starts off each time the Pi starts: the setting doesn't outlast a start of the Pi, only a restart of
    the services"""

    def test_off_at_boot(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(packet_store, "boot_id", return_value="boot-1"):
            path = os.path.join(d, "packet.db")
            s = packet_store.Store(path)
            s.set_settings({"on": True, "mailbox": False})
            s.close()
            s = packet_store.Store(path)                    # the services restarted: as it was
            self.assertTrue(s.settings()["on"])
            s.close()
            with mock.patch.object(packet_store, "boot_id", return_value="boot-2"):
                s = packet_store.Store(path)                # the Pi started again: off, the rest kept
                self.assertEqual((s.settings()["on"], s.settings()["mailbox"]), (False, False))
                s.set_settings({"on": True})
                s.close()
                s = packet_store.Store(path)
                self.assertTrue(s.settings()["on"])
                s.close()


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.ra = FakeRadio(self.clock, "ZL1ABC-7")
        self.rb = FakeRadio(self.clock, "ZL2XYZ-9")
        self.ra.others, self.rb.others = [self.rb], [self.ra]
        self.a = Pi(self.clock, self.ra, self.tmp.name, "a")
        self.b = Pi(self.clock, self.rb, self.tmp.name, "b")

    def tearDown(self):
        for p in (self.a, self.b):
            if p.drv.kiss is not None:
                p.drv.kiss.stop()
                p.drv.kiss.join(2)
            p.store.close()
        self.tmp.cleanup()

    def run_for(self, seconds, step=0.05):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            for p in (self.a, self.b):
                p.loop(self.clock)
            self.ra.tick()
            self.rb.tick()

    def until(self, cond, seconds=60):
        end = self.clock.t + seconds
        while self.clock.t < end and not cond():
            self.run_for(0.25)
        return cond()

    def both_on(self):
        for p in (self.a, self.b):
            p.store.set_settings({"on": True})
        self.assertTrue(self.until(lambda: self.ra.on and self.rb.on, 5))


class TestDriver(Bench):
    def test_connect_and_talk(self):
        self.both_on()
        self.assertEqual(self.a.status["packet"]["call"], "ZL1ABC-7")
        self.assertEqual(self.a.status["packet"]["term_call"], "ZL1ABC")
        self.assertEqual(self.a.store.get("mycall"), "ZL1ABC")
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ", "via": ""})
        self.assertTrue(self.until(lambda: self.a.status["packet"]["term"]["state"] == "connected", 30))
        self.a.store.add_cmd("line", {"text": "Hello from the hut"})
        long = "".join("Line %02d of the long one\r" % i for i in range(20))
        self.b.drv.engine.term.send(long)
        self.assertTrue(self.until(lambda: "Hello from the hut" in self.b.term("rx") and
                                   len(self.a.term("rx")) >= 20, 120))
        self.assertEqual(self.a.term("rx"), ["Line %02d of the long one" % i for i in range(20)])
        self.assertIn("*** Connected to ZL2XYZ", self.a.term("sys"))
        # Every request a single debug link payload: PUT pieces of 61 bytes at most (FakeRadio asserts it)
        self.assertIn(radio_packet.OP_PUT, self.ra.ops)
        heard = {h["call"] for h in self.a.store.heard_list()}
        self.assertIn("ZL2XYZ", heard)
        self.assertTrue(self.a.store.frames_after(0))
        self.a.store.add_cmd("disconnect")
        self.assertTrue(self.until(lambda: self.b.status["packet"]["term"]["state"] == "disconnected", 30))

    def test_mailbox(self):
        self.both_on()
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ-1"})
        self.assertTrue(self.until(lambda: self.a.status["packet"]["term"]["state"] == "connected", 30))
        self.assertTrue(self.until(lambda: self.b.status["packet"]["mailbox_users"] == ["ZL1ABC"], 10))
        for line in ("S ZL2XYZ", "Track report", "The ridge is clear.", "/EX", "B"):
            self.a.store.add_cmd("line", {"text": line})
        self.assertTrue(self.until(lambda: self.a.status["packet"]["term"]["state"] == "disconnected", 120))
        mail = self.b.store.list_mail()
        self.assertEqual([(m["from"], m["to"], m["subject"]) for m in mail], [("ZL1ABC", "ZL2XYZ", "Track report")])
        self.assertEqual(self.b.store.get_mail(mail[0]["id"])["body"], "The ridge is clear.")
        self.assertEqual(self.b.store.mail_unread("ZL2XYZ"), 1)
        self.assertIn("ZL1ABC connected to your mailbox", self.b.term("mbx"))

    def test_queue_full_and_refused(self):
        self.both_on()
        self.ra.full_next = 3           # "no room" three times: the frame waits and goes after
        self.a.store.add_cmd("line", {"text": "CQ CQ de ZL1ABC"})
        self.assertTrue(self.until(lambda: "CQ CQ de ZL1ABC" in self.b.term("ui"), 10))
        sends = self.ra.ops.count(radio_packet.OP_SEND)
        self.assertEqual(sends, 4)
        # A channel that can't take our frames: said once on the terminal, reported for the panel
        self.ra.can_send = False
        self.a.store.add_cmd("line", {"text": "Anyone?"})
        self.a.store.add_cmd("line", {"text": "Anyone at all?"})
        self.run_for(3)
        said = [t for t in self.a.term("sys") if "didn't send it" in t]
        self.assertEqual(len(said), 1)
        self.assertIn("can't send packet", said[0])
        self.assertIn("can't send packet", self.a.status["packet"]["refused"])

    def test_keep_alive_and_off(self):
        self.both_on()
        self.run_for(70)
        self.assertTrue(self.ra.on)     # POLLs keep it on past the radio's 30 s
        polls = self.ra.ops.count(radio_packet.OP_POLL)
        self.assertGreater(polls, 30)
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ"})
        self.assertTrue(self.until(lambda: self.a.status["packet"]["term"]["state"] == "connected", 30))
        self.a.store.set_settings({"on": False})
        self.run_for(3)
        self.assertFalse(self.ra.on)    # POLL with 0: off at once, not after 30 s
        self.assertEqual(self.a.status["packet"]["term"]["state"], "disconnected")
        self.assertTrue(self.a.term("sys")[-1].endswith("packet was turned off"))
        self.a.store.add_cmd("line", {"text": "still there?"})
        self.run_for(1)
        self.assertEqual(self.a.term("sys")[-1], "*** Packet is off: turn it on first")
        # Off, the radio is only asked how it is, every 4 s, for the messages list
        ops = len(self.ra.ops)
        self.run_for(20)
        self.assertEqual(set(self.ra.ops[ops:]), {radio_packet.OP_POLL})
        self.assertLessEqual(len(self.ra.ops) - ops, 6)

    def test_radio_gone(self):
        self.both_on()
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ"})
        self.assertTrue(self.until(lambda: self.a.status["packet"]["term"]["state"] == "connected", 30))
        self.a.drv.reset(None)
        self.run_for(1)
        self.assertEqual(self.a.status["packet"]["term"]["state"], "disconnected")
        self.assertTrue(self.a.term("sys")[-1].endswith("the radio stopped answering on the cable"))
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ"})
        self.run_for(1)
        self.assertEqual(self.a.term("sys")[-1], "*** The radio isn't answering on the programming cable")

    def test_no_packet_firmware(self):
        self.ra.firmware = False
        self.a.store.set_settings({"on": True})
        self.run_for(10)
        self.assertIs(self.a.status["packet"]["supported"], False)
        self.assertEqual(self.ra.ops, [])       # unavailable: asked once (raised before it was counted), never again
        self.assertFalse(self.a.drv.due(self.clock.t))
        self.a.store.add_cmd("connect", {"call": "ZL2XYZ"})
        self.run_for(1)
        self.assertIn("no packet radio", self.a.term("sys")[-1])


class TestAprsMessages(Bench):
    def msgs(self, station):
        return [(m["dir"], m["text"], m["state"]) for m in self.a.store.aprs_thread(station)]

    def test_send_one_at_a_time(self):
        s = self.a.store
        s.aprs_queue("zl2xyz-9", "Camp at the hut tonight")
        s.aprs_queue("ZL2XYZ-9", "Bring the stove", ack=False)
        s.aprs_queue("ZL3BOB", "nobody home?")
        self.run_for(1)
        self.assertEqual(self.ra.ops.count(radio_packet.OP_MSG_SEND), 1)   # the second waits for the first
        self.assertEqual(self.msgs("ZL2XYZ-9")[0][2], "sending")
        self.assertTrue(self.until(lambda: self.msgs("ZL2XYZ-9")[0][2] == "delivered", 10))
        self.assertTrue(self.until(lambda: self.msgs("ZL2XYZ-9")[1][2] == "sent", 10))
        self.assertTrue(self.until(lambda: self.msgs("ZL3BOB")[0][2] == "failed", 15))
        self.assertEqual(self.ra.ops.count(radio_packet.OP_MSG_SEND), 3)
        conv = s.aprs_conversations()
        self.assertEqual([c["station"] for c in conv], ["ZL3BOB", "ZL2XYZ-9"])
        # Again: a new message, same text
        s.aprs_again(s.aprs_thread("ZL3BOB")[0]["id"])
        self.assertTrue(self.until(lambda: len(self.msgs("ZL3BOB")) == 2 and self.msgs("ZL3BOB")[1][2] == "failed",
                                   15))

    def test_position_and_refused(self):
        s = self.a.store
        s.aprs_queue("ZL2XYZ-9", "Here now", pos=True)
        self.assertTrue(self.until(lambda: self.msgs("ZL2XYZ-9")[0][2] == "delivered", 10))
        self.assertEqual(self.msgs("ZL2XYZ-9")[0][1], "Here now @36.8485S 174.7633E")
        self.assertEqual(len(s.aprs_thread("ZL2XYZ-9")), 1)     # matched, not listed twice
        self.ra.refuse_msgs = True
        s.aprs_queue("ZL2XYZ-9", "And again")
        self.assertTrue(self.until(lambda: self.msgs("ZL2XYZ-9")[1][2] == "failed", 5))
        self.assertIn("callsign and APRS frequency", s.aprs_thread("ZL2XYZ-9")[1]["error"])
        with self.assertRaises(ValueError):
            s.aprs_queue("ZL2XYZ-9", "x" * 48, pos=True)
        with self.assertRaises(ValueError):
            s.aprs_queue("ZL2XYZ-9", "a {b}")
        with self.assertRaises(ValueError):
            s.aprs_queue("not a call", "hi")

    def test_everyone(self):
        """Those to everyone are a conversation of their own, whoever they are from; ours ask nobody for an answer"""
        s = self.a.store
        s.aprs_queue("qst", "Tea at four")          # (however it is said: ALL, QST and CQ are everyone)
        self.assertTrue(self.until(lambda: self.msgs("ALL") == [("out", "Tea at four", "sent")], 10), self.msgs("ALL"))
        self.assertEqual(s.aprs_thread("ALL")[0]["ack"], 0)
        self.ra.add_msg(0, "ZL4KEA", "The gate is open", "")
        self.ra.msgs[0]["read"] = 2                 # (as a LilyGO radio says it: not read yet, to everyone)
        self.ra.add_msg(0, "ZL4KEA", "Only for you", "14")
        self.run_for(5)
        self.assertEqual([(m["dir"], m["station"], m["text"], m["read"]) for m in s.aprs_thread("ALL")], [("out", "ALL", "Tea at four", 1), ("in", "ZL4KEA", "The gate is open", 0)])
        self.assertEqual([m["text"] for m in s.aprs_thread("ZL4KEA")], ["Only for you"])
        c = {c["station"]: c for c in s.aprs_conversations()}
        self.assertEqual(sorted(c), ["ALL", "ZL4KEA"])
        self.assertEqual([c["ALL"][k] for k in ("everyone", "last_from", "last_dir", "count", "unread")], [True, "ZL4KEA", "in", 2, 1])
        self.assertEqual([c["ZL4KEA"][k] for k in ("everyone", "last_from", "count", "unread")], [False, "ZL4KEA", 1, 1])
        self.assertEqual([m["text"] for m in s.aprs_incoming()], ["Only for you"])      # (the camera answers nobody who asks everyone)
        # Read here: on the radio too, and that alone
        s.aprs_read("ALL")
        self.assertTrue(self.until(lambda: [m["read"] & 1 for m in self.ra.msgs if m["text"] in ("The gate is open", "Only for you")] == [0, 1], 5), self.ra.msgs)
        self.assertEqual(s.aprs_unread(), 1)
        s.aprs_delete("ALL")
        self.assertTrue(self.until(lambda: [m["text"] for m in self.ra.msgs] == ["Only for you"], 10), self.ra.msgs)
        self.assertEqual([c["station"] for c in s.aprs_conversations()], ["ZL4KEA"])

    def test_a_store_from_before(self):
        """One that knew of no messages to everyone: it learns of them, and keeps what it has"""
        import sqlite3
        path = os.path.join(self.tmp.name, "old.db")
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE aprs (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, station TEXT NOT NULL, msgno TEXT, text TEXT NOT NULL, state TEXT NOT NULL, "
                   "read INTEGER NOT NULL DEFAULT 0, ack INTEGER, pos INTEGER, error TEXT, radio TEXT, radio_ms INTEGER, radio_read INTEGER, handed_t REAL, want_read INTEGER DEFAULT 0, "
                   "want_del INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0)")
        db.execute("INSERT INTO aprs (t, dir, station, text, state) VALUES (1, 'in', 'ZL4KEA', 'Hello', 'received')")
        db.commit()
        db.close()
        for _ in range(2):
            s = packet_store.Store(path)
            self.assertEqual([(c["station"], c["everyone"], c["count"]) for c in s.aprs_conversations()], [("ZL4KEA", False, 1)])
            s.close()

    def test_heard_read_deleted(self):
        s = self.a.store
        self.ra.add_msg(0, "ZL4KEA", "Are you on the ridge?", "12")
        self.ra.add_msg(0, "ZL4KEA", "Reply when you can", "13")
        self.ra.add_msg(0, "ZL5TUI", "Weather is turning", "1")
        self.run_for(5)
        self.assertEqual(s.aprs_unread(), 3)
        self.assertEqual([m["text"] for m in s.aprs_thread("ZL4KEA")], ["Are you on the ridge?", "Reply when you can"])
        # Read on the phone: marked read on the radio too
        s.aprs_read("ZL4KEA")
        self.assertTrue(self.until(lambda: sum(m["read"] for m in self.ra.msgs) == 2, 5))
        self.assertEqual(s.aprs_unread(), 1)
        # Read on the radio: read here too
        self.ra.msgs[0]["read"] = 1
        self.ra.serial += 1
        self.assertTrue(self.until(lambda: s.aprs_unread() == 0, 10))
        # A conversation deleted on the phone goes from the radio's list too, and stays gone
        s.aprs_delete(station="ZL4KEA")
        self.assertTrue(self.until(lambda: [m["station"] for m in self.ra.msgs] == ["ZL5TUI"], 10))
        self.run_for(10)
        self.assertEqual([c["station"] for c in s.aprs_conversations()], ["ZL5TUI"])
        # The radio restarted: its list empty, its clock from 0; the history stays
        self.ra.msgs = []
        self.ra.serial = 1
        self.a.drv.reset("radio-a")
        self.run_for(5)
        self.assertEqual([c["station"] for c in s.aprs_conversations()], ["ZL5TUI"])
        # The Pi restarted: the radio's list read again, nothing doubled
        self.ra.add_msg(0, "ZL5TUI", "Still there?", "2")
        self.run_for(5)
        self.a.drv = radio_packet.Driver(self.ra.request, s, self.a.status.update, self.a.log, now=self.clock.now,
                                         link_error=LinkError, no_answer=NoAnswer, wall=self.clock.now)
        self.a.drv.reset("radio-a")
        self.run_for(5)
        self.assertEqual([m["text"] for m in s.aprs_thread("ZL5TUI")], ["Weather is turning", "Still there?"])


class TestKiss(Bench):
    def test_kiss_tcp(self):
        self.a.store.set_settings({"kiss_tcp": True})
        self.run_for(0.5)
        port = self.a.drv.kiss.srv.getsockname()[1]
        c = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            self.assertTrue(self.until(lambda: self.a.drv.kiss.count() == 1 or time.sleep(0.01), 5))
            self.assertTrue(self.until(lambda: self.ra.on, 5))      # an app connected: packet mode on
            self.rb.keep_until = self.clock.t + 1000
            # A frame from the app goes out through the radio
            f = ax25.encode(ax25.Frame(("APZ001", 0), ("ZL1ABC", 5), ax25.u_control(ax25.UI), b"!from the app"))
            c.sendall(radio_packet.kiss_encode(f))
            self.assertTrue(self.until(lambda: (time.sleep(0.005) or True) and any(
                fr == f for fr in self.rb.ring) or self.rb.rx > 0, 5))
            # A frame heard goes to the app
            g = ax25.encode(ax25.Frame(("CQ", 0), ("ZL9ZZZ", 0), ax25.u_control(ax25.UI), b"hello app"))
            self.ra.hear(g)
            self.run_for(0.5)
            c.settimeout(2)
            got = b""
            while got.count(b"\xc0") < 2:
                got += c.recv(1024)
            frames, _ = radio_packet.kiss_frames(got)
            self.assertEqual(frames, [g])
        finally:
            c.close()

    def test_kiss_codec(self):
        f = bytes([0xC0, 0x01, 0xDB, 0x02])
        enc = radio_packet.kiss_encode(f)
        self.assertEqual(enc, b"\xc0\x00\xdb\xdc\x01\xdb\xdd\x02\xc0")
        frames, rest = radio_packet.kiss_frames(enc + b"\xc0\x00ab")
        self.assertEqual((frames, rest), ([f], b"\xc0\x00ab"))
        frames, rest = radio_packet.kiss_frames(b"\xc0\x01xyz\xc0")      # not a data frame (TXDELAY): skipped
        self.assertEqual(frames, [])


if __name__ == "__main__":
    unittest.main()
