#!/usr/bin/env python3
# test_packet.py - packet radio on the Pi (pi/ax25.py, pi/packet.py): frames to bytes and back, and two engines
# talking through a simulated channel: connect, text both ways, a long text through the window, frames lost on the
# way, a station that doesn't answer, one that refuses, the mailbox, unproto chat, a digipeater, a busy terminal.
#
#   python3 -m unittest discover -s tests

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import ax25      # noqa: E402
import packet    # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t


class MemMail:
    """The mailbox's messages, as packet_store.Store keeps them"""

    def __init__(self):
        self.msgs, self.next = {}, 1

    def add_mail(self, frm, to, subject, body):
        mid, self.next = self.next, self.next + 1
        self.msgs[mid] = {"id": mid, "t": 1765000000.0 + mid, "from": frm, "to": to, "subject": subject, "body": body,
                          "read": False}
        return mid

    def list_mail(self):
        return [dict(m) for _, m in sorted(self.msgs.items())]

    def get_mail(self, mid):
        return dict(self.msgs[mid]) if mid in self.msgs else None

    def delete_mail(self, mid):
        return self.msgs.pop(mid, None) is not None

    def mark_mail(self, mid, read):
        if mid in self.msgs:
            self.msgs[mid]["read"] = read


class Air:
    """Two (or more) engines on one channel: what one sends, the others hear 0.4 s later, unless lost. A digipeater,
    when named, repeats a frame whose next unrepeated digipeater it is, 0.4 s later again"""

    def __init__(self, clock, loss=0.0, seed=1, digi=None):
        self.clock, self.loss, self.rng = clock, loss, random.Random(seed)
        self.engines = {}
        self.queue = []         # (when, sender name, bytes)
        self.digi = digi        # (call, ssid) of a digipeater on the channel
        self.sent = []          # (sender, Frame) every frame sent
        self.lost = 0
        self.most_out = {}      # sender -> the most I frames it had out unacknowledged

    def add(self, name, call, mail=None):
        e = packet.Engine(lambda b, n=name: self.put(n, b), now=self.clock.now, rand=lambda: 0.5, mail=mail)
        e.set_call(call)
        self.engines[name] = e
        return e

    def put(self, sender, data):
        self.sent.append((sender, ax25.decode(data)))
        self.queue.append((self.clock.t + 0.4, sender, bytes(data)))
        e = self.engines.get(sender)
        if e is not None and e.term is not None:
            self.most_out[sender] = max(self.most_out.get(sender, 0), len(e.term.unacked))

    def run(self, seconds, step=0.1):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            due = [q for q in self.queue if q[0] <= self.clock.t]
            self.queue = [q for q in self.queue if q[0] > self.clock.t]
            for _, sender, data in due:
                f = ax25.decode(data)
                if self.digi is not None:
                    nxt = next((k for k, d in enumerate(f.digis) if not d[2]), None)
                    if nxt is not None and (f.digis[nxt][0], f.digis[nxt][1]) == self.digi:
                        f.digis[nxt] = (f.digis[nxt][0], f.digis[nxt][1], True)
                        self.queue.append((self.clock.t + 0.4, "digi", ax25.encode(f)))
                for name, e in self.engines.items():
                    if name == sender:
                        continue
                    if self.loss and self.rng.random() < self.loss:
                        self.lost += 1
                        continue
                    e.receive(data)
            for e in self.engines.values():
                e.tick()

    def until(self, cond, seconds=120):
        end = self.clock.t + seconds
        while self.clock.t < end and not cond():
            self.run(0.5)
        return cond()


def term_lines(events, kind=None):
    """The terminal's lines, as the store keeps them: a line's start shown early (open) and its rest (cont) as one"""
    out = []
    for k, kw in events:
        if k != "term" or (kind is not None and kw["kind"] != kind):
            continue
        if kw.get("cont") and out:
            out[-1] += kw["text"]
        else:
            out.append(kw["text"])
    return out


class TestAx25(unittest.TestCase):
    def test_round_trip(self):
        f = ax25.Frame(("ZL2BBS", 1), ("ZL1ABC", 0), ax25.i_control(3, 5, True), b"Hello\r",
                       digis=[("ZL2DIG", 0, True), ("WIDE1", 1, False)])
        g = ax25.decode(ax25.encode(f))
        self.assertEqual((g.dst, g.src, g.ns, g.nr, g.pf, g.pid, g.info, g.command), (("ZL2BBS", 1), ("ZL1ABC", 0), 3, 5,
                                                                                       True, 0xF0, b"Hello\r", True))
        self.assertEqual(g.digis, [("ZL2DIG", 0, True), ("WIDE1", 1, False)])
        self.assertEqual(ax25.monitor(g), "ZL1ABC>ZL2BBS-1,ZL2DIG*,WIDE1-1: <I C S3 R5 P> Hello")

    def test_no_pid(self):
        for kind, name in ((ax25.SABM, "SABM"), (ax25.UA, "UA"), (ax25.DISC, "DISC"), (ax25.DM, "DM")):
            f = ax25.Frame(("ZL2BBS", 1), ("ZL1ABC", 0), ax25.u_control(kind, True), command=kind in (ax25.SABM,
                                                                                                    ax25.DISC))
            data = ax25.encode(f)
            self.assertEqual(len(data), 15)     # two addresses and the control byte: the radio takes 17 with the FCS
            g = ax25.decode(data)
            self.assertEqual((g.kind(), g.pid, g.info, g.pf), (name, None, b"", True))
        rr = ax25.decode(ax25.encode(ax25.Frame(("A1A", 0), ("B1B", 2), ax25.s_control(ax25.RR, 6, False),
                                                command=False)))
        self.assertEqual((rr.kind(), rr.nr, rr.command), ("RR", 6, False))
        self.assertEqual(ax25.monitor(rr), "B1B-2>A1A: <RR R R6>")

    def test_bad(self):
        for data in (b"", b"\x00" * 14, bytes(15), b"ABCDEFGHIJKLMNOP"):
            with self.assertRaises(ax25.FrameError):
                ax25.decode(data)
        good = ax25.encode(ax25.Frame(("A1A", 0), ("B1B", 0), ax25.u_control(ax25.UI), b"x"))
        with self.assertRaises(ax25.FrameError):
            ax25.decode(good[:14])              # no control byte
        with self.assertRaises(ax25.FrameError):
            ax25.decode(good[:15])              # a UI frame with no PID
        for bad in ("", "TOOLONGCALL", "ZL1ABC-16", "ZL1 ABC", "ZL1ABC-"):
            with self.assertRaises(ax25.FrameError):
                ax25.parse_call(bad)
        self.assertEqual(ax25.parse_call("zl1abc-15"), ("ZL1ABC", 15))
        self.assertEqual(ax25.parse_path("via ZL2DIG, wide1-1"), [("ZL2DIG", 0, False), ("WIDE1", 1, False)])


class TestLinks(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.air = Air(self.clock)
        self.mail = MemMail()
        self.a = self.air.add("a", "ZL1ABC-7")
        self.b = self.air.add("b", "ZL2XYZ", mail=self.mail)

    def connect(self):
        self.a.connect("ZL2XYZ")
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.CONNECTED, 20))
        self.assertEqual(self.b.term_state()["state"], packet.CONNECTED)

    def test_connect_talk_disconnect(self):
        self.connect()
        ev_a, ev_b = self.a.events(), self.b.events()
        self.assertIn("*** Connected to ZL2XYZ", term_lines(ev_a, "sys"))
        self.assertIn("*** Connected to ZL1ABC", term_lines(ev_b, "sys"))
        self.assertEqual(self.a.send_line("Hello Bob"), "link")
        self.b.send_line("Hi Alice\nTwo lines")
        self.air.run(10)
        self.assertEqual(term_lines(self.b.events(), "rx"), ["Hello Bob"])
        self.assertEqual(term_lines(self.a.events(), "rx"), ["Hi Alice", "Two lines"])
        self.a.disconnect()
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == self.b.term_state()["state"] ==
                                       packet.DISCONNECTED, 20))
        self.assertIn("*** Disconnected from ZL1ABC: the other station disconnected", term_lines(self.b.events(), "sys"))
        # Not connected: lines go out unproto, to CQ
        self.assertEqual(self.a.send_line("CQ from the hut"), "unproto")
        self.air.run(2)
        self.assertEqual(term_lines(self.b.events(), "ui"), ["CQ from the hut"])

    def test_long_text_in_order(self):
        self.connect()
        text = "".join("Line %03d of a long listing, the way a BBS sends it\r" % i for i in range(60))
        self.b.term.send(text)
        self.assertTrue(self.air.until(lambda: self.b.term.pending() == 0, 300))
        self.air.run(5)
        got = term_lines(self.a.events(), "rx")
        self.assertEqual(got, ["Line %03d of a long listing, the way a BBS sends it" % i for i in range(60)])
        # The window: never more than two I frames out without an acknowledgment; none longer than PACLEN
        self.assertEqual(self.air.most_out["b"], packet.WINDOW)
        sizes = [len(f.info) for s, f in self.air.sent if s == "b" and f.is_i()]
        self.assertEqual(max(sizes), packet.PACLEN)

    def test_lost_frames(self):
        self.air.loss = 0.25
        self.connect()
        text = "".join("Message %02d through a noisy channel\r" % i for i in range(30))
        self.a.term.send(text)
        self.assertTrue(self.air.until(lambda: self.a.term.pending() == 0, 900))
        self.air.loss = 0.0
        self.air.run(5)
        self.assertEqual(term_lines(self.b.events(), "rx"), ["Message %02d through a noisy channel" % i
                                                             for i in range(30)])
        self.assertGreater(self.air.lost, 3)

    def test_lossy_both_ways(self):
        # Text both ways at once over a channel losing a third of the frames, for several runs of luck: all of it
        # arrives, once, in order
        for seed in range(8):
            clock = Clock()
            air = Air(clock, loss=0.0, seed=seed)
            a = air.add("a", "ZL1ABC")
            b = air.add("b", "ZL2XYZ")
            a.connect("ZL2XYZ")
            self.assertTrue(air.until(lambda: a.term_state()["state"] == packet.CONNECTED, 30))
            air.loss = 0.33
            ta = ["A%d says line %02d" % (seed, i) for i in range(12)]
            tb = ["B%d says line %02d" % (seed, i) for i in range(12)]
            a.term.send("".join(x + "\r" for x in ta))
            b.term.send("".join(x + "\r" for x in tb))
            self.assertTrue(air.until(lambda: a.term.pending() == 0 and b.term.pending() == 0, 3000), "seed %d" % seed)
            air.loss = 0.0
            air.run(5)
            self.assertEqual(term_lines(b.events(), "rx"), ta, "seed %d" % seed)
            self.assertEqual(term_lines(a.events(), "rx"), tb, "seed %d" % seed)
            self.assertEqual((a.term_state()["state"], b.term_state()["state"]), (packet.CONNECTED, packet.CONNECTED))

    def test_idle_check_and_reset(self):
        self.connect()
        self.a.events(), self.b.events()
        before = len(self.air.sent)
        self.air.run(packet.T3_S + 15)
        polls = [f for s, f in self.air.sent[before:] if f.kind() == "RR" and f.command and f.pf]
        self.assertTrue(polls)          # an idle link is checked, and stays up
        self.assertEqual((self.a.term_state()["state"], self.b.term_state()["state"]),
                         (packet.CONNECTED, packet.CONNECTED))
        # The other end resets the link (a SABM while connected): numbering starts again, the text still gets through
        self.b.term.connect()
        self.air.run(5)
        self.assertTrue(any("reset the link" in t for t in term_lines(self.a.events(), "sys")))
        self.a.send_line("After the reset")
        self.air.run(10)
        self.assertEqual(term_lines(self.b.events(), "rx"), ["After the reset"])

    def test_no_answer(self):
        self.a.connect("ZL9NOB")
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.DISCONNECTED, 400))
        sabms = [f for s, f in self.air.sent if s == "a" and f.kind() == "SABM"]
        self.assertEqual(len(sabms), packet.N2 + 1)
        self.assertEqual(term_lines(self.a.events(), "sys")[-1], "*** No link to ZL9NOB: no answer")

    def test_refused(self):
        # B's mailbox is off: refused at once (DM)
        self.b.mailbox_on = False
        self.a.connect("ZL2XYZ-1")
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.DISCONNECTED, 20))
        self.assertIn("busy", term_lines(self.a.events(), "sys")[-1])
        # Another SSID of B's callsign may be another station of B's: left alone, no answer
        before = len(self.air.sent)
        self.a.connect("ZL2XYZ-5")
        self.air.run(15)
        self.assertEqual(self.a.term_state()["state"], packet.CONNECTING)
        self.assertFalse([f for s, f in self.air.sent[before:] if s == "b"])

    def test_busy_terminal(self):
        self.connect()
        c = self.air.add("c", "ZL3CCC")
        c.connect("ZL2XYZ")
        self.assertTrue(self.air.until(lambda: c.term_state()["state"] == packet.DISCONNECTED, 20))
        self.assertTrue(any("tried to connect while you were busy" in t for t in term_lines(self.b.events(), "sys")))
        self.assertEqual(self.b.term_state()["peer"], "ZL1ABC")

    def test_mailbox(self):
        self.a.connect("ZL2XYZ-1")
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.CONNECTED, 20))
        self.air.run(6)
        rx = term_lines(self.a.events(), "rx")
        self.assertIn("Kerchunk mailbox of ZL2XYZ. 0 messages for you. H for help.", rx)
        self.assertEqual(rx[-1], "ZL2XYZ-1>")
        for line in ("S", "Meet at the hut", "Tomorrow 9am,", "bring the stove.", "/EX", "L"):
            self.a.send_line(line)
            self.air.run(4)
        self.assertTrue(self.air.until(lambda: self.a.term.pending() == 0 and self.b.links and
                                       all(l.pending() == 0 for l in self.b.links.values()), 120))
        self.air.run(4)
        rx = term_lines(self.a.events(), "rx")
        self.assertIn("Message 1 saved for ZL2XYZ.", rx)
        self.assertTrue(any(l.startswith("1    ") and "ZL1ABC    > ZL2XYZ" in l and "Meet at the hut" in l for l in rx))
        self.assertEqual(self.mail.get_mail(1)["body"], "Tomorrow 9am,\nbring the stove.")
        # One for A left by the owner: A reads it, then deletes it
        self.mail.add_mail("ZL2XYZ", "ZL1ABC", "Re: hut", "See you there")
        for line in ("R 2", "K 2", "R 3", "B"):
            self.a.send_line(line)
            self.air.run(4)
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.DISCONNECTED, 120))
        rx = term_lines(self.a.events(), "rx")
        self.assertIn("Subject: Re: hut", rx)
        self.assertIn("See you there", rx)
        self.assertIn("Message 2 deleted.", rx)
        self.assertIn("No message 3 for you. L lists them.", rx)
        self.assertIn("73, goodbye.", rx)
        self.assertIsNone(self.mail.get_mail(2))
        # The mailbox turned off: nothing answers there
        self.b.mailbox_on = False
        self.a.connect("ZL2XYZ-1")
        self.assertTrue(self.air.until(lambda: self.a.term_state()["state"] == packet.DISCONNECTED, 20))
        self.assertIn("busy", term_lines(self.a.events(), "sys")[-1])

    def test_digipeater(self):
        air = Air(self.clock, digi=("ZL2DIG", 0))
        a = air.add("a", "ZL1ABC")
        b = air.add("b", "ZL2XYZ")
        a.connect("ZL2XYZ", via="ZL2DIG")
        self.assertTrue(air.until(lambda: a.term_state()["state"] == packet.CONNECTED, 40))
        a.send_line("Through the hill")
        air.run(10)
        self.assertEqual(term_lines(b.events(), "rx"), ["Through the hill"])
        self.assertEqual(b.term_state()["via"], "ZL2DIG")     # its answers go back the same way
        replies = [f for s, f in air.sent if s == "b"]
        self.assertTrue(replies and all(f.path == ["ZL2DIG"] for f in replies))

    def test_heard_and_monitor(self):
        self.a.send_line("Hello all")
        self.air.run(2)
        ev = self.b.events()
        heard = [kw for k, kw in ev if k == "heard"]
        frames = [kw for k, kw in ev if k == "frame"]
        self.assertEqual(heard[0]["call"], "ZL1ABC")
        self.assertEqual(heard[0]["kind"], "UI")
        self.assertEqual(frames[0]["text"], "ZL1ABC>CQ: <UI C> Hello all")
        sent = [kw for k, kw in self.a.events() if k == "frame"]
        self.assertEqual(sent[0]["dir"], "tx")


if __name__ == "__main__":
    unittest.main()
