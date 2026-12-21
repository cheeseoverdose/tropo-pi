#!/usr/bin/env python3
# test_radio_link_ball.py - the cable's owner and the ballistics settings page (pi/radio_link.py with
# pi/ball_profile.py): each change sent three times once the radio answers and takes them, then the profile read back
# twice; refused for firmware that doesn't take them; waiting for a radio and given up after ball_profile.WAIT_S; the
# profile read with the debug link's CPKV GET, none saved being the radio's defaults; read once a radio answers and
# often while the page is open. With BALL: the calculator as it is now twice a second, the head alone when nothing
# changed (and the status left alone), the chart's rows when the page wants them and they are new. The saved profiles:
# an operation sent in turn with the settings, refused for firmware without them, the profiles read (a CPKV GET a
# slot) when the radio first says its book counter and again only when it moves. The Pi's own copy (ball_copy.py):
# the radio's state and profiles taken into it, read once a minute while the page is closed; changes for a radio that
# went away kept in it; what waited in it sent first when the radio answers, a saved profile by its name, the page's
# own changes held till then.
#
#   python3 -m unittest discover -s tests

import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import ball_copy     # noqa: E402
import ball_profile  # noqa: E402
import radio_link    # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ball_profile import book_record, rows_reply, state_reply  # noqa: E402


class Port:
    def __init__(self):
        self.out = []

    def write(self, data):
        self.out.append(data)

    def flush(self):
        pass


class TestBall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.spool = mock.patch.object(ball_profile, "SPOOL", self.tmp.name)
        self.spool.start()
        for p in (mock.patch.object(ball_copy, "DIR", os.path.join(self.tmp.name, "copy")),
                  mock.patch.object(ball_copy, "engine", return_value=None)):    # no calculator on the Pi
            p.start()
            self.addCleanup(p.stop)
        self.st = {}
        self.r = radio_link.RadioLink(None, None, self.st.update, lambda *a: None)
        self.port = Port()

    def tearDown(self):
        self.spool.stop()
        self.tmp.cleanup()

    def radio(self, features=("FM", "BALL_AIM", "BALL_SET")):
        self.r.ser = self.port
        self.r.features = list(features)
        self.r.radio = {"id": "uid1", "board": "DM-32UV", "firmware": "x", "aims": True,
                        "sets": ball_profile.FEATURE in features}

    def test_sent_three_times_then_read(self):
        self.radio()
        s1, s2 = ball_profile.put([(7, 200), (2, 505)])
        with mock.patch("time.sleep"):
            self.r._flush_ball()
        want = [ball_profile.sentence(s1, 7, 200).encode()] * 3 + [ball_profile.sentence(s2, 2, 505).encode()] * 3
        self.assertEqual(self.port.out, want)
        self.assertEqual(ball_profile.peek(), [])
        self.assertEqual((self.st["ball_set"]["count"], self.st["ball_set"]["error"]), (2, None))
        self.assertEqual(len(self.r.ball_reads), 2)                     # read back, twice
        now = time.monotonic()
        self.assertFalse(self.r._ball_due(now))
        self.assertTrue(self.r._ball_due(now + 1.1))
        self.r._flush_ball()                                            # nothing waiting: nothing more
        self.assertEqual(len(self.port.out), 6)

    def test_profiles_in_turn(self):
        self.radio(features=("FM", "BALL_AIM", "BALL_SET", "BALL_LIVE", "BALL_BOOK"))
        s1 = ball_profile.put([(7, 200)])[0]
        s2 = ball_profile.put_op("save", 0, "Tikka 308")
        with mock.patch("time.sleep"):
            self.r._flush_ball()
        want = [ball_profile.sentence(s1, 7, 200).encode()] * 3 + \
            [ball_profile.op_sentence(s2, "S", 0, "Tikka 308").encode()] * 3
        self.assertEqual(self.port.out, want)
        self.assertEqual((self.st["ball_set"]["count"], self.st["ball_set"]["error"]), (2, None))

    def test_profiles_old_firmware(self):
        self.radio()                                                    # settings, but no saved profiles
        s1 = ball_profile.put([(7, 200)])[0]
        ball_profile.put_op("load", 2)
        with mock.patch("time.sleep"):
            self.r._flush_ball()
        self.assertEqual(self.port.out, [ball_profile.sentence(s1, 7, 200).encode()] * 3)
        self.assertIn("firmware", self.st["ball_set"]["error"])

    def test_old_firmware(self):
        self.radio(features=("FM", "BALL_AIM"))
        ball_profile.put([(7, 200)])
        self.r._flush_ball()
        self.assertEqual(self.port.out, [])
        self.assertEqual(ball_profile.peek(), [])
        self.assertIn("firmware", self.st["ball_set"]["error"])

    def test_waits_for_the_radio(self):
        ball_profile.put([(7, 200)])
        self.r._flush_ball()                                            # no cable: it waits
        self.assertEqual(len(ball_profile.peek()), 1)
        self.r.ser = self.port                                          # the cable, no radio answering yet
        self.r._flush_ball()
        self.assertEqual(len(ball_profile.peek()), 1)
        with mock.patch("time.time", return_value=time.time() + ball_profile.WAIT_S + 1):
            self.r._flush_ball()
        self.assertEqual(ball_profile.peek(), [])
        self.assertEqual(self.st["ball_set"]["error"], "No radio answered on the cable")
        self.assertEqual(self.port.out, [])

    def test_dry_run(self):
        logged = []
        self.r.log = lambda *a: logged.append(" ".join(map(str, a)))
        self.r.dry_run = True
        ball_profile.put([(7, 200)])
        self.r._flush_ball()
        self.assertEqual(ball_profile.peek(), [])
        self.assertTrue(any(line.startswith("$PTNBS,") for line in logged))

    def test_read(self):
        self.radio()
        rec = bytes([3, 2]) + struct.pack("<hh", 5, -1)
        asked = []

        def request(cmd, payload=b""):
            asked.append((cmd, payload))
            return struct.pack("<H", len(rec)) + rec
        self.r._request = request
        self.r._ball_read()
        self.assertEqual(asked, [(radio_link.CPKV, struct.pack("<BHH", 1, 0x000A, 0))])
        self.assertEqual((self.st["ballistics"]["rec"], self.st["ballistics"]["radio"]), (rec.hex(), "uid1"))

        def none_saved(cmd, payload=b""):
            raise radio_link.LinkError("unavailable")
        self.r._request = none_saved
        self.r._ball_read()
        self.assertEqual(self.st["ballistics"]["rec"], "")              # the radio's defaults

        def busy(cmd, payload=b""):
            raise radio_link.LinkError("busy")
        self.r._request = busy
        with self.assertRaises(radio_link.LinkError):
            self.r._ball_read()

    def test_when(self):
        self.r.radio, self.r.features = None, []
        self.assertFalse(self.r._ball_due(time.monotonic()))
        self.radio()
        self.r.ball_next = time.monotonic() + 2.0                       # once a radio answers
        self.assertFalse(self.r._ball_due(time.monotonic()))
        self.assertTrue(self.r._ball_due(time.monotonic() + 2.1))
        self.r.ball_next, self.r.ball_last = None, time.monotonic()
        self.assertFalse(self.r._ball_due(time.monotonic() + 60))      # the page closed: no more
        ball_profile.watch()
        self.assertFalse(self.r._ball_due(time.monotonic() + 1))
        self.assertTrue(self.r._ball_due(time.monotonic() + radio_link.BALL_READ_EVERY_S + 0.1))
        self.r.features = ["FM"]                                        # no calculator: never
        self.assertFalse(self.r._ball_due(time.monotonic() + 60))


class TestLive(TestBall):
    """The same cable's owner with a radio that gives the calculator as it is now (BALL_LIVE)"""

    def radio(self, features=("FM", "BALL_AIM", "BALL_SET", "BALL_LIVE")):
        super().radio(features)

    def test_read(self):
        pass                                # CPKV's: the live state's are below

    def test_when(self):
        self.radio()
        self.r.ball_next, self.r.ball_last = None, time.monotonic()
        self.assertFalse(self.r._ball_due(time.monotonic() + 30))      # the page closed: once a minute, for the copy
        self.assertTrue(self.r._ball_due(time.monotonic() + radio_link.BALL_IDLE_S + 0.01))
        ball_profile.watch()
        self.assertFalse(self.r._ball_due(time.monotonic() + 0.3))
        self.assertTrue(self.r._ball_due(time.monotonic() + radio_link.BALL_POLL_S + 0.01))   # twice a second

    def fake(self, replies):
        self.asked = []

        def request(cmd, payload=b""):
            self.asked.append((cmd, payload))
            return replies.pop(0)(cmd, payload)
        self.r._request = request

    def test_live(self):
        self.radio()
        writes = []
        self.r.status = lambda **kw: (writes.append(kw), self.st.update(kw))
        self.fake([lambda c, p: state_reply(flags=0x03),
                   lambda c, p: state_reply(flags=0x03, head_only=True),
                   lambda c, p: state_reply(serial=78, flags=0x0B, values=[5] * 64),
                   lambda c, p: rows_reply(serial=78)])
        self.r._ball_read()                                             # the first: all of it, the status written
        self.assertEqual(self.asked[0], (ball_profile.CMD, ball_profile.state_request(ball_profile.WANT_EFFECT)))
        b = self.st["ballistics"]
        self.assertEqual((b["serial"], b["flags"], b["live"], b["radio"], b["values"][0]), (77, 0x03, True, "uid1", -20))
        self.assertTrue(b["main"].startswith("Up 1.4 mil"))
        self.assertEqual(len(writes), 1)
        self.r._ball_read()                                             # nothing new: the head alone, nothing written
        self.assertEqual(self.asked[1][1], ball_profile.state_request(ball_profile.WANT_EFFECT, (77, 0x03)))
        self.assertEqual(len(writes), 1)
        ball_profile.watch(ball_profile.WANT_EFFECT | ball_profile.WANT_DOPE)   # the page shows the chart
        self.r._ball_read()                                             # a change on the radio, the chart worked out
        self.assertEqual(self.asked[3], (ball_profile.CMD, bytes([ball_profile.OP_ROWS])))
        b = self.st["ballistics"]
        self.assertEqual((b["serial"], b["values"][0], len(b["rows"]["rows"]), b["rows"]["serial"]), (78, 5, 2, 78))
        self.assertEqual(len(writes), 2)

    def test_book(self):
        self.radio()
        self.r.features.append(ball_profile.BOOK_FEATURE)
        rec = book_record("Tikka 308", {7: 200})

        def slot(n):
            def answer(c, p):
                self.assertEqual((c, p), (radio_link.CPKV, struct.pack("<BHH", radio_link.CPKV_GET,
                                                                     ball_profile.BOOK_KEY + n, 0)))
                if n == 2:
                    return struct.pack("<H", len(rec)) + rec
                raise radio_link.LinkError("unavailable")
            return answer
        reads = [slot(n) for n in range(ball_profile.BOOK_SLOTS)]
        self.fake([lambda c, p: state_reply(flags=0x03, book=40)] + reads +
                  [lambda c, p: state_reply(flags=0x03, book=40, head_only=True),     # the same: not read again
                   lambda c, p: state_reply(flags=0x03, book=41, head_only=True)] + reads)  # moved: read again
        self.r._ball_read()
        bk = self.st["ball_book"]
        self.assertEqual((bk["book"], bk["radio"], bk["slots"][2], bk["slots"][0]), (40, "uid1", rec.hex(), None))
        self.assertEqual(len(self.asked), 1 + ball_profile.BOOK_SLOTS)
        self.r._ball_read()
        self.assertEqual(len(self.asked), 2 + ball_profile.BOOK_SLOTS)
        self.r._ball_read()
        self.assertEqual(len(self.asked), 3 + 2 * ball_profile.BOOK_SLOTS)
        self.assertEqual(self.st["ball_book"]["book"], 41)

    def test_no_book_without_the_feature(self):
        self.radio()                                                    # a version 2 head, the feature missing
        self.fake([lambda c, p: state_reply(flags=0x03, book=40)])
        self.r._ball_read()
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("ball_book", self.st)

    def test_said_again(self):
        self.radio()
        self.fake([lambda c, p: state_reply(flags=0x03), lambda c, p: state_reply(flags=0x03, head_only=True)])
        self.r._ball_read()
        first = self.st["ballistics"]["read"]
        self.r.ball_said -= radio_link.BALL_STATUS_S + 1               # a while on: said again, fresh
        with mock.patch("time.time", return_value=first + 6):
            self.r._ball_read()
        self.assertEqual(self.st["ballistics"]["read"], first + 6)

    def test_not_loaded(self):
        self.radio()
        self.fake([lambda c, p: state_reply(flags=0x00, head_only=True)])
        self.r._ball_read()
        self.assertIsNone(self.st["ballistics"]["values"])

    def test_quick(self):
        self.radio()
        self.fake([])
        ball_profile.put([(7, 200)])
        with mock.patch("time.sleep"):
            self.r._flush_ball()
        now = time.monotonic()
        self.assertTrue(self.r._ball_due(now + 0.2))                    # read back a moment on, not seconds
        self.r.ball_reads, self.r.ball_last = [], now
        ball_profile.watch()
        self.assertFalse(self.r._ball_due(now + 0.3))
        self.assertTrue(self.r._ball_due(now + radio_link.BALL_POLL_S + 0.01))


if __name__ == "__main__":
    unittest.main()


class TestCopy(TestLive):
    """The Pi's own copy of the calculator (ball_copy.py) with the cable's owner"""

    def test_follows(self):
        """Each new state and saved profiles read: into the copy, the record as the radio stores it"""
        self.radio()
        self.r.features.append(ball_profile.BOOK_FEATURE)
        rec = book_record("Tikka 308", {7: 200})

        def slot(n):
            def answer(c, p):
                if n == 0:
                    return struct.pack("<H", len(rec)) + rec
                raise radio_link.LinkError("unavailable")
            return answer
        self.fake([lambda c, p: state_reply(flags=0x03, book=40, values=[5] * 64)] +
                  [slot(n) for n in range(ball_profile.BOOK_SLOTS)])
        with mock.patch.object(self.r, "_ball_record_version", return_value=3):
            self.r._ball_read()
        c = ball_copy.load()
        self.assertEqual(c["record"], ball_copy.record_of([5] * 64, 3))
        self.assertEqual((c["book"][0], c["radio"], c["by"]), (rec.hex(), "uid1", "radio"))
        self.assertTrue(c["state"]["main"].startswith("Up 1.4 mil"))

    def waiting(self, changes):
        for n, ch in enumerate(changes):
            ch.setdefault("id", n + 1)
        ball_copy._write("waiting.json", {"changes": changes, "next": len(changes) + 1})

    def test_sent_first(self):
        """The radio back: what waited goes first, a profile's operation to the slot the radio has under its name;
        the page's own changes held till then, and the radio's state not taken over what waits"""
        self.radio()
        self.r.features.append(ball_profile.BOOK_FEATURE)
        self.waiting([{"kind": "set", "index": 7, "value": 200},
                      {"kind": "op", "op": "S", "slot": 1, "name": "", "target": "Tikka 308"},
                      {"kind": "op", "op": "D", "slot": 2, "name": "", "target": "Gone"}])
        ball_profile.put([(15, 300)])                                   # the page's, since: after them
        self.r._flush_ball()
        self.assertEqual(self.port.out, [])
        self.assertFalse(self.r._copy_due())                            # not before its profiles are read
        self.r.book_slots = [None, None, book_record("Tikka 308", {7: 100}).hex()] + [None] * 5
        self.assertTrue(self.r._copy_due())
        with mock.patch("time.sleep"):
            self.r._copy_send()
        lines = [x.decode() for x in self.port.out]
        self.assertEqual(len(lines), 6)                                 # two, each three times
        self.assertRegex(lines[0], r"^\$PTNBS,\d+,7,200\*")
        self.assertRegex(lines[3], r"^\$PTNBP,\d+,S,3,\*")              # Tikka 308 is in slot 3 on the radio
        self.assertEqual(ball_copy.waiting()["changes"], [])
        self.assertEqual(ball_copy.notes()["left"],
                         ["Gone wasn't deleted: the radio has no profile by that name now"])
        self.assertEqual((self.st["ball_set"]["waited"], self.st["ball_set"]["left"][0][:4]), (2, "Gone"))
        self.assertFalse(self.r._copy_due())
        with mock.patch("time.sleep"):
            self.r._flush_ball()                                        # now the page's
        self.assertRegex(self.port.out[-1].decode(), r"^\$PTNBS,\d+,15,300\*")

    def test_no_book(self):
        """A radio whose firmware keeps no saved profiles: the settings sent, the operations left out, said"""
        self.radio()
        self.waiting([{"kind": "set", "index": 7, "value": 200},
                      {"kind": "op", "op": "S", "slot": 0, "name": "New", "target": None}])
        self.assertTrue(self.r._copy_due())
        with mock.patch("time.sleep"):
            self.r._copy_send()
        self.assertEqual(len(self.port.out), 3)
        self.assertEqual(ball_copy.waiting()["changes"], [])
        self.assertIn("doesn't keep saved profiles", ball_copy.notes()["left"][0])

    def test_kept_without_the_radio(self):
        """The radio gone with the page's changes waiting: kept in the copy, to wait for it there"""
        ball_profile.put([(7, 200)])
        ball_profile.put_op("save", 0, "New")
        with mock.patch.object(ball_copy, "apply", return_value=["", ""]) as ap, \
                mock.patch("time.time", return_value=time.time() + ball_profile.WAIT_S + 1):
            self.r._flush_ball()
        self.assertEqual(ap.call_args[0][0], [{"kind": "set", "index": 7, "value": 200},
                                              {"kind": "op", "op": "S", "slot": 0, "name": "New"}])
        self.assertEqual(ball_profile.peek(), [])
        self.assertTrue(self.st["ball_set"]["kept"])
        self.assertIsNone(self.st["ball_set"]["error"])
