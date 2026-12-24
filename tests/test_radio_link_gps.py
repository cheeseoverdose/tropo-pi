#!/usr/bin/env python3
# test_radio_link_gps.py - the GPS copy and the days deleted on the panel, inside the cable's owner (pi/radio_link.py,
# pi/gps_store.py): the track copied into days; a day deleted from the copy asked of the radio (NAV FORGET), a span at
# a time, and kept until the radio says it has done it; a radio whose firmware can't, one that is busy, one that
# started again in the middle; nothing of a deleted day taken back from a copy that starts over. With a firmware
# checkout's simulated radio (tests/host/navSim: the real navigation core), end to end: the copy, a day deleted, the
# radio's own track without it, the walk going on.
#
#   RFOUNDRY_CHECKOUT=../tropo python3 -m unittest tests.test_radio_link_gps

import os
import select
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import gps_store         # noqa: E402
import radio_link        # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
NAVSIM = os.path.join(CHECKOUT, "tests", "host", "navSim")
EPOCH = radio_link.EPOCH


class Radio:
    """A radio on the cable: PING, VERSION with its features, INFO_CHIP, and NAV with a track of two days and FORGET
    as the firmware has it: queued, done after a few asks, counted"""

    def __init__(self, features="FM,DMR,NAV_FORGET,DEBUGLINK", lag=2):
        self.features, self.lag = features, lag
        day = gps_store.day_span("2026-12-20")[0]
        # (radio seconds, lat, lon): 40 points on the 20th from 09:00, 30 on the 21st
        self.pts = [(day + 9 * 3600 + i * 20 - EPOCH, -378000000 + i, 1752000000) for i in range(40)] + \
                   [(day + 86400 + 9 * 3600 + i * 20 - EPOCH, -378100000 + i, 1752000000) for i in range(30)]
        self.gone = set()               # the slots deleted
        self.queue, self.done, self.asks = [], 0, 0
        self.busy = False
        self.refuses = None             # FORGET answered with this error
        self.drops = False              # its storage refuses: what waits goes, nothing is deleted
        self.forgets = []               # the spans asked for
        self.reqs = []

    def restart(self):
        self.queue, self.done = [], 0

    def request(self, cmd, payload=b"", timeout=None):
        self.reqs.append((cmd, bytes(payload)))
        if cmd == radio_link.PING:
            return b"tropo"
        if cmd == radio_link.VERSION:
            return ("board=dm32\ngit=abc123\nfeatures=%s\n" % self.features).encode()
        if cmd == radio_link.INFO_CHIP:
            return bytes(6) + bytes(range(12))
        if cmd != radio_link.NAV:
            raise radio_link.LinkError("unknown command")
        op, n = payload[0], len(self.pts)
        if op == radio_link.NAV_INFO:
            return struct.pack("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", 1, 0x01, 0, 0, n, 1000, 1, 0, 1, n - 1, 0, 0, -32768,
                               0, 0xFFFF, 0xFFFF, 0, 0, 0, radio_link.NAV_NONE, 0x7F, 0, 0, 0, 0, -32768, -32768, 0, 0)
        if op == radio_link.NAV_TRACK:
            seq, idx = struct.unpack_from("<IH", payload, 1)
            start = 0 if seq == radio_link.NAV_NONE else idx + 1
            body, cut, last = b"", start > 0 and (start - 1) in self.gone, start - 1
            for i in range(start, min(n, start + 25)):
                last = i
                if i in self.gone:
                    cut = True
                    continue
                t, lat, lon = self.pts[i]
                body += struct.pack("<iiIhB", lat, lon, t, 100, 1 if cut or i == 0 else 0)
                cut = False
            count = len(body) // 15
            flags = (radio_link.MORE if count and last < n - 1 else 0) | \
                (radio_link.FROM_OLDEST if seq == radio_link.NAV_NONE else 0)
            return struct.pack("<BBIH", flags, count, 1 if last >= 0 else radio_link.NAV_NONE,
                               last if last >= 0 else 0xFFFF) + body
        if op in (radio_link.NAV_WPTS, radio_link.NAV_COURSES):
            return struct.pack("<HB", radio_link.SLOT_END, 0)
        if op == radio_link.NAV_FORGET:
            if "NAV_FORGET" not in self.features:
                raise radio_link.LinkError("bad argument")
            a, b = struct.unpack_from("<II", payload, 1)
            if self.refuses:
                raise radio_link.LinkError(self.refuses)
            if (a, b) != (0, 0):
                if self.busy:
                    raise radio_link.LinkError("busy")
                self.forgets.append((a, b))
                self.queue.append((a, b))
                self.asks = 0
            elif self.queue and self.drops:
                self.queue = []
            elif self.queue:
                self.asks += 1
                if self.asks >= self.lag:   # the housekeeping task got there
                    a, b = self.queue.pop(0)
                    self.gone |= {i for i, p in enumerate(self.pts) if a <= p[0] < b}
                    self.done = (self.done + 1) & 0xFFFF
                    self.asks = 0
            return struct.pack("<BH", len(self.queue), self.done)
        raise radio_link.LinkError("bad argument")


class Serial:
    def write(self, data):
        pass

    def flush(self):
        pass


class TestForgets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(gps_store, "NUDGE", os.path.join(self.tmp.name, "nudge"))
        p.start()
        self.addCleanup(p.stop)
        self.store = gps_store.Store(os.path.join(self.tmp.name, "g.db"))
        self.addCleanup(self.store.close)
        self.status, self.logged = {}, []

    def link(self, radio):
        rl = radio_link.RadioLink(None, self.store, self.status.update, lambda *a: self.logged.append(" ".join(map(str, a))),
                                  clock=False, backups=False)
        rl.ser, rl.link = Serial(), radio
        rl._find_radio()
        rl._sync()
        return rl

    def days(self):
        return [d["day"] for d in self.store.summary()["days"]]

    def asked(self, radio):
        return [p for c, p in radio.reqs if c == radio_link.NAV and p[0] == radio_link.NAV_FORGET]

    def test_copied(self):
        radio = Radio()
        rl = self.link(radio)
        self.assertEqual(self.days(), ["2026-12-21", "2026-12-20"])
        self.assertEqual((self.store.summary()["points"], self.status["gps"]["state"]), (70, "up to date"))
        self.assertTrue(self.status["gps"]["radio"]["forgets"])
        self.assertEqual(self.asked(radio), [])         # nothing deleted: nothing asked
        rl._sync()
        self.assertEqual(self.asked(radio), [])

    def test_deleted(self):
        """A day deleted on the panel: asked of the radio as its own seconds, then asked about until it is done"""
        radio = Radio()
        rl = self.link(radio)
        self.store.delete_days(["2026-12-20"])
        self.assertEqual(self.days(), ["2026-12-21"])
        rl._sync()
        day = gps_store.day_span("2026-12-20")[0]
        self.assertEqual(radio.forgets, [(day + 9 * 3600 - EPOCH, day + 9 * 3600 + 39 * 20 + 1 - EPOCH)])
        self.assertEqual(len(self.store.forgets("000102030405060708090a0b")), 1)     # not yet: the radio is at it
        self.assertLess(rl.next_info - time.monotonic(), radio_link.FORGET_EVERY_S + 0.1)    # asked again soon
        rl._sync()
        self.assertEqual(len(self.store.forgets()), 1)
        rl._sync()
        self.assertEqual(self.store.forgets(), [])
        self.assertEqual(radio.gone, set(range(40)))
        self.assertEqual(len(radio.forgets), 1)
        self.assertTrue(any("deleted 1 day" in line for line in self.logged), self.logged)
        # A copy that starts over (its place lost): the day doesn't come back, the radio has none of it
        self.store.put("place:000102030405060708090a0b", None)
        rl._sync()
        self.assertEqual((self.days(), self.store.summary()["points"]), (["2026-12-21"], 30))
        n = len(self.asked(radio))
        rl._sync()
        self.assertEqual(len(self.asked(radio)), n)     # and nothing more is asked

    def test_firmware_without(self):
        """Firmware that can't: nothing asked, the span kept, and the radio's points of it not taken back"""
        radio = Radio(features="FM,DMR,DEBUGLINK")
        rl = self.link(radio)
        self.assertFalse(self.status["gps"]["radio"]["forgets"])
        self.store.delete_days(["2026-12-20"])
        rl._sync()
        self.assertEqual((self.asked(radio), len(self.store.forgets())), ([], 1))
        self.store.put("place:000102030405060708090a0b", None)
        rl._sync()
        self.assertEqual((self.days(), self.store.summary()["points"]), (["2026-12-21"], 30))
        # Updated: asked then
        radio.features = "FM,DMR,NAV_FORGET,DEBUGLINK"
        rl._find_radio()
        for _ in range(3):
            rl._sync()
        self.assertEqual((self.store.forgets(), radio.gone), ([], set(range(40))))

    def test_busy_and_restarted(self):
        """As many wait on the radio as may: asked again. The radio started again before it was done: asked again"""
        radio = Radio(lag=3)
        rl = self.link(radio)
        self.store.delete_days(["2026-12-21"])
        radio.busy = True
        rl._sync()
        self.assertEqual((radio.forgets, len(self.store.forgets())), ([], 1))
        radio.busy = False
        rl._sync()
        self.assertEqual(len(radio.forgets), 1)
        rl._sync()                              # asked about: not yet
        radio.restart()
        rl._sync()                              # none waiting, not done: it started again
        self.assertEqual(len(self.store.forgets()), 1)
        rl._sync()
        self.assertEqual(len(radio.forgets), 2)
        for _ in range(3):
            rl._sync()
        self.assertEqual((self.store.forgets(), radio.gone), ([], set(range(40, 70))))

    def test_in_vain(self):
        """A radio whose storage refuses (it takes the request and deletes nothing): asked three times, then left a
        while, the panel told; asked again after, and when it deletes, nothing is said any more. One that says it
        can't is left the same way, and the copy goes on meanwhile"""
        radio = Radio(lag=1)
        rl = self.link(radio)
        self.store.delete_days(["2026-12-20"])
        radio.drops = True
        for _ in range(12):
            rl._sync()
        self.assertEqual(len(radio.forgets), radio_link.FORGET_TRIES)
        self.assertEqual(len(self.store.forgets()), 1)
        self.assertTrue(self.status["gps"]["forget_failed"])
        self.assertEqual(self.status["gps"]["state"], "up to date")
        self.assertEqual(sum("didn't delete" in line for line in self.logged), 1, self.logged)
        self.assertGreater(rl.forget_from - time.monotonic(), radio_link.FORGET_AGAIN_S - 5)
        n = len(self.asked(radio))
        rl._sync()
        self.assertEqual(len(self.asked(radio)), n)             # not asked meanwhile
        # The while over, and the radio's storage well again: deleted, and no more said of it
        radio.drops, rl.forget_from = False, 0.0
        for _ in range(3):
            rl._sync()
        self.assertEqual((self.store.forgets(), radio.gone), ([], set(range(40))))
        self.assertIsNone(self.status["gps"]["forget_failed"])
        # One that says it can't
        self.store.delete_days(["2026-12-21"])
        radio.refuses = "unavailable"
        rl._sync()
        rl._sync()
        self.assertTrue(self.status["gps"]["forget_failed"])
        self.assertEqual((len(self.store.forgets()), self.status["gps"]["state"]), (1, "up to date"))
        self.assertEqual(sum("didn't delete" in line for line in self.logged), 2, self.logged)
        # The radio found again (switched off and on): asked at once. Busy for ever (its storage has failed): left too
        radio.refuses = None
        radio.busy = True
        rl._find_radio()
        self.assertIsNone(self.status["gps"]["forget_failed"])
        for _ in range(radio_link.FORGET_BUSY - 1):
            rl._sync()
        self.assertIsNone(self.status["gps"]["forget_failed"])
        rl._sync()
        self.assertTrue(self.status["gps"]["forget_failed"])
        self.assertEqual(sum("didn't delete" in line for line in self.logged), 3, self.logged)
        radio.busy, rl.forget_from = False, 0.0
        for _ in range(3):
            rl._sync()
        self.assertEqual(self.store.forgets(), [])
        self.assertIsNone(self.status["gps"]["forget_failed"])

    def test_in_turn(self):
        """Two spans (a day kept between them would split them; here two deletes): one at a time, oldest first"""
        radio = Radio(lag=1)
        rl = self.link(radio)
        self.store.delete_days(["2026-12-21"])
        self.store.delete_days(["2026-12-20"])
        for _ in range(4):
            rl._sync()
        self.assertEqual(self.store.forgets(), [])
        self.assertEqual([a for a, b in radio.forgets], [radio.pts[40][0], radio.pts[0][0]])
        self.assertEqual(self.days(), [])
        # Its count wrapped past the ticket: still told apart
        radio.done = 0xFFFF
        self.store.add_points([{"lat": -37.8, "lon": 175.2, "time": radio.pts[5][0] + EPOCH, "alt": 1, "seg": True}])
        self.store.delete_days(["2026-12-20"])
        rl._sync()
        self.assertEqual(rl.forget["ticket"], 0)
        rl._sync()
        self.assertEqual(self.store.forgets(), [])

    def test_another_radio(self):
        """A span is kept for each radio the Pi has copied from: one that never had the day is asked all the same"""
        radio = Radio()
        rl = self.link(radio)
        self.store.put("place:feedfacefeedfacefeedface", None)
        self.store.delete_days(["2026-12-20"])
        for _ in range(3):
            rl._sync()
        self.assertEqual(self.store.forgets("000102030405060708090a0b"), [])
        self.assertEqual(len(self.store.forgets("feedfacefeedfacefeedface")), 1)
        none, one = {"days": 0, "spans": 0}, {"days": 1, "spans": 1}
        self.assertEqual(self.store.waiting("000102030405060708090a0b"), {"here": none, "away": one})
        self.assertEqual(self.store.waiting("feedfacefeedfacefeedface"), {"here": one, "away": none})
        self.assertEqual(self.store.waiting(), {"here": none, "away": one})


class TestWatched(unittest.TestCase):
    """While a map follows the radio (the 3D sea floor asks the panel each second, and the panel touches a file), the
    cable's owner asks the radio where it is each second, by itself; with nobody looking, only with the copy every ten"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name in ("NUDGE", "WATCH"):
            p = mock.patch.object(gps_store, name, os.path.join(self.tmp.name, name.lower()))
            p.start()
            self.addCleanup(p.stop)
        self.store = gps_store.Store(os.path.join(self.tmp.name, "g.db"))
        self.addCleanup(self.store.close)
        self.status = {}
        self.radio = Radio()
        self.rl = radio_link.RadioLink(None, self.store, self.status.update, lambda *a: None, clock=False, backups=False)
        self.rl.ser, self.rl.link = Serial(), self.radio
        self.rl._find_radio()
        self.rl._sync()

    def infos(self):
        return sum(1 for c, p in self.radio.reqs if c == radio_link.NAV and p[0] == radio_link.NAV_INFO)

    def test_nobody_looking(self):
        self.assertFalse(gps_store.watched())
        self.assertFalse(self.rl._fix_due(time.monotonic() + 60))       # however long it has been

    def test_each_second_while_a_map_follows(self):
        rl, n = self.rl, self.infos()
        gps_store.watch()
        self.assertTrue(gps_store.watched())
        self.assertFalse(rl._fix_due(rl.next_fix - 0.01))               # the copy has just asked: not again yet
        self.assertTrue(rl._fix_due(rl.next_fix))
        before = time.monotonic()
        rl._where()
        self.assertEqual(self.infos(), n + 1)                           # the one question, nothing of the copy with it
        self.assertEqual([p[0] for c, p in self.radio.reqs[-1:]], [radio_link.NAV_INFO])
        self.assertAlmostEqual(rl.next_fix - before, radio_link.FIX_EVERY_S, delta=0.2)
        self.assertLess(radio_link.FIX_EVERY_S, radio_link.INFO_EVERY_S)
        self.assertGreaterEqual(time.monotonic(), self.status["gps"]["info_at"])    # when it was read, for the panel
        self.assertIn("fix", self.status["gps"]["info"])

    def test_the_map_is_closed(self):
        gps_store.watch()
        self.assertTrue(self.rl._fix_due(self.rl.next_fix))
        old = time.time() - gps_store.WATCH_S - 1
        os.utime(gps_store.WATCH, (old, old))                           # nothing has asked for six seconds
        self.assertFalse(gps_store.watched())
        self.assertFalse(self.rl._fix_due(self.rl.next_fix + 60))

    def test_no_radio(self):
        gps_store.watch()
        self.rl.radio = None
        self.assertFalse(self.rl._fix_due(time.monotonic() + 60))

    def test_the_clock_was_set(self):
        gps_store.watch()
        ahead = time.time() + 3600                                      # the file from before the Pi's clock went back
        os.utime(gps_store.WATCH, (ahead, ahead))
        self.assertFalse(gps_store.watched())


class Pipe:
    """The simulated radio's standard input and output as the cable's port"""

    def __init__(self, proc):
        self.p = proc
        os.set_blocking(proc.stdout.fileno(), False)

    @property
    def in_waiting(self):
        return 0

    def reset_input_buffer(self):
        pass

    def read(self, n=1):
        r, _, _ = select.select([self.p.stdout], [], [], 0.02)
        return os.read(self.p.stdout.fileno(), 4096) if r else b""

    def write(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def flush(self):
        pass

    def line(self, text):
        time.sleep(0.08)
        self.write(text.encode() + b"\r\n")
        time.sleep(0.08)


@unittest.skipUnless(CHECKOUT and os.access(NAVSIM, os.X_OK), "needs RFOUNDRY_CHECKOUT with tests/host/navSim built")
class TestEndToEnd(unittest.TestCase):
    """The cable's owner and the firmware's own navigation core (navSim), in real time"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # The simulated walk starts at 23:06 UTC and goes on past midnight: two days on a clock set to UTC
        was = os.environ.get("TZ")

        def back():
            if was is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = was
            time.tzset()
        os.environ["TZ"] = "UTC"
        time.tzset()
        self.addCleanup(back)
        for p in (mock.patch.object(gps_store, "NUDGE", os.path.join(self.tmp.name, "nudge")),
                  mock.patch.object(radio_link, "INFO_EVERY_S", 60.0)):     # only a nudge brings the next look
            p.start()
            self.addCleanup(p.stop)
        self.proc = subprocess.Popen([NAVSIM, "4000"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
        self.addCleanup(self.proc.kill)
        self.pipe = Pipe(self.proc)
        self.db = os.path.join(self.tmp.name, "g.db")
        self.status, self.logged = {}, []
        self.rl = radio_link.RadioLink(None, gps_store.Store(self.db), self.status.update,
                                       lambda *a: self.logged.append(" ".join(map(str, a))), clock=False, backups=False)
        self.rl.ser, self.rl.link = self.pipe, radio_link.Link(self.pipe)
        self.panel = gps_store.Store(self.db)       # the panel's own connection to the same file
        self.addCleanup(self.panel.close)

    def wait(self, what, cond, seconds=20, nudge=False):
        """Until cond() holds. nudge: the cable's owner is nudged meanwhile, again and again: in a run of every
        test, links other tests left running take a nudge for theirs (on the Pi there is one link)"""
        end, n = time.monotonic() + seconds, 0
        while time.monotonic() < end:
            if cond():
                return
            if nudge and n % 6 == 0:
                gps_store.nudge()
            n += 1
            time.sleep(0.05)
        self.fail("not within %d s: %s (the link said: %s)" % (seconds, what, self.logged[-6:]))

    def copied(self):
        """A look at the radio now (a nudge), until the copy is up to date again"""
        before = self.status.get("gps", {}).get("copied")
        self.wait("the copy", lambda: self.status.get("gps", {}).get("copied") not in (None, before) and
                  self.status["gps"]["state"] == "up to date", nudge=True)

    def test_day_deleted(self):
        self.rl.start()
        self.wait("the first copy", lambda: self.status.get("gps", {}).get("state") == "up to date")
        s = self.panel.summary()
        days = [d["day"] for d in s["days"]]
        self.assertEqual(days, ["2026-12-08", "2026-12-07"])
        first, second = s["days"][1]["points"], s["days"][0]["points"]
        self.assertTrue(first > 100 and second > 20 and s["points"] == first + second, s)
        rid = self.status["gps"]["radio"]["id"]
        self.assertTrue(self.status["gps"]["radio"]["forgets"])
        kept = self.panel.day_points("2026-12-08")

        # The first day deleted on the panel: gone from the Pi at once, and from the radio a moment after
        self.assertEqual(self.panel.delete_days(["2026-12-07"])["points"], first)
        self.assertEqual(len(self.panel.forgets(rid)), 1)
        self.wait("the radio's delete", lambda: self.panel.forgets() == [], nudge=True)
        self.assertEqual([d["day"] for d in self.panel.summary()["days"]], ["2026-12-08"])

        # A copy that starts over brings none of it back: the radio's track hasn't it
        self.panel.put("place:" + rid, None)
        self.copied()
        s = self.panel.summary()
        self.assertEqual(([d["day"] for d in s["days"]], s["points"]), (["2026-12-08"], second))
        self.assertEqual(self.panel.day_points("2026-12-08"), kept)
        self.assertEqual(self.status["gps"]["info"]["oldest"][0] > 1, first >= 255)     # its room given back

        # The walk goes on: the new points come, on the day that was kept
        self.pipe.line("$SIM,walk,300")
        self.copied()
        s = self.panel.summary()
        self.assertEqual([d["day"] for d in s["days"]], ["2026-12-08"])
        self.assertGreater(s["points"], second)

        # The rest deleted too: the radio's track is empty, and the next walk is a new track
        self.panel.delete_days(["2026-12-08"])
        self.wait("the radio's delete", lambda: self.panel.forgets() == [], nudge=True)
        self.copied()
        self.assertEqual((self.panel.summary()["points"], self.status["gps"]["info"]["newest"]), (0, None))
        self.pipe.line("$SIM,walk,200")
        self.copied()
        s = self.panel.summary()
        self.assertEqual(len(s["days"]), 1)
        self.assertTrue(0 < s["points"] < 40 and s["days"][0]["segs"] == 1, s)


if __name__ == "__main__":
    unittest.main()
