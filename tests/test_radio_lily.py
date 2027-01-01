#!/usr/bin/env python3
# test_radio_lily.py - a LilyGO radio on the cable in place of the DM-32UV, without one and without its firmware's
# simulator (test_radio_lily_sim.py has that): the messages handed over whole and fetched whole (pi/radio_lily.py's Engine)
# with a radio that is busy, says no, starts again or is unplugged half way; its settings read and changed (Control); and
# what the panel makes of it: the link's channel, its limits, /api/board.
#
#   python3 -m unittest discover -s tests

import copy
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["TROPO_PI_DATA"] = TMP.name
os.environ["TROPO_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gps_store     # noqa: E402
import link_store    # noqa: E402
import packet_store  # noqa: E402
import radio_link    # noqa: E402
import radio_lily    # noqa: E402
import tlink         # noqa: E402
import tropo_pi      # noqa: E402
from fake_lily import STARS, NOT_TOLD, SETTINGS, SETTINGS_DECK, SETTINGS_DECK_433, SETTINGS_P4, SETTINGS_RELAY, STATE, STATE_DECK, STATE_P4, STATE_RELAY, Board, FakeDeck, FakeLily, FakeP4, FakeRelay  # noqa: E402
from radio_link import LinkError, NoAnswer      # noqa: E402

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.t = 100.0
        self.radio = Board()
        self.e = radio_lily.Engine(lambda: self.t, LinkError, NoAnswer)
        self.e.next_peers = 1e9

    def turn(self, n=1, dt=0.1):
        for _ in range(n):
            self.t += dt
            if self.e.due(self.t):
                self.e.step(self.t, self.radio.link)
        return self.e.events()

    def test_a_file_goes_whole(self):
        data = os.urandom(60000)
        h = self.e.send("zl2xyz-9", 4, data, air_max=30)
        self.turn(6)
        self.assertEqual(self.radio.got, [("ZL2XYZ-9", 4, 1, 30000, data)])
        self.assertLess(self.radio.asked.count(radio_lily.OP_DATA), 61)
        self.radio.jobs[h][:5] = [radio_lily.ST_SENDING, 6, 20000, 60000, 9000]
        self.assertEqual(self.turn(5), [("progress", h, tlink.SENDING, 20000, 60000, None, 9.0)])
        self.assertEqual(self.turn(5), [])                                  # nothing new, nothing said
        self.radio.jobs[h][:5] = [radio_lily.ST_DELIVERED, 6, 60000, 60000, 41000]
        self.assertEqual(self.turn(5), [("progress", h, tlink.DELIVERED, 60000, 60000, None, 41.0)])
        self.assertFalse(self.e.busy())

    def test_to_everyone_isnt_acknowledged(self):
        h = self.e.send("QST", 5, b"hello all")
        self.turn(2)
        self.assertEqual([g[:3] for g in self.radio.got], [("QST", 5, 0)])
        self.radio.jobs[h][0] = radio_lily.ST_SENT
        self.assertEqual(self.turn(5)[-1][2], tlink.SENT)

    def test_full_radio_is_tried_again(self):
        self.radio.busy = 2
        self.e.send("ZL2XYZ-9", 5, b"one")
        self.turn(4)
        self.assertEqual(self.radio.got, [])
        self.turn(12)
        self.assertEqual(len(self.radio.got), 1)

    def test_the_radio_says_why_not(self):
        self.radio.say = "It wouldn't fit in 2 min 30 s on the air"
        h = self.e.send("ZL2XYZ-9", 4, b"x" * 5000)
        self.assertEqual(self.turn(1), [("progress", h, tlink.FAILED, 0, 5000, self.radio.say, 0.0)])

    def test_it_starts_again_half_way(self):
        data = os.urandom(50000)
        self.e.send("ZL2XYZ-9", 4, data)
        self.turn(1)
        self.assertEqual(len(self.radio.buf), 24000)
        self.radio.restart()
        self.turn(12)
        self.assertEqual([g[4] for g in self.radio.got], [data])
        # and gone from its list, after it was handed over: said so, not waited for
        self.radio.restart()
        ev = self.turn(5)
        self.assertEqual((ev[-1][2], ev[-1][5]), (tlink.FAILED, "The radio started again before it had gone"))

    def test_it_never_takes_it(self):
        self.e.send("ZL2XYZ-9", 4, b"x" * 50000)
        ev = []
        for _ in range(40):
            ev += self.turn(1)
            self.radio.restart()
        self.assertEqual([x[2] for x in ev], [tlink.FAILED])
        self.assertIn("didn't take it", ev[0][5])

    def test_unplugged(self):
        """No answer isn't a no: it is radio_link's to deal with"""
        self.e.send("ZL2XYZ-9", 5, b"one")
        self.radio.dead = True
        with self.assertRaises(NoAnswer):
            self.turn(1)
        self.assertTrue(self.e.busy())

    def test_stop(self):
        a = self.e.send("ZL2XYZ-9", 5, b"not handed over yet")
        self.e.cancel(a)
        self.assertEqual([(x[1], x[2], x[5]) for x in self.e.events()], [(a, tlink.FAILED, "Stopped")])
        b = self.e.send("ZL2XYZ-9", 5, b"going")
        self.turn(2)
        self.e.cancel(b)
        self.assertEqual([(x[1], x[2], x[5]) for x in self.turn(5)], [(b, tlink.FAILED, "Stopped")])
        c = self.e.send("ZL2XYZ-9", 5, b"it had just ended")
        self.turn(2)
        self.radio.jobs[c][0] = radio_lily.ST_DELIVERED
        self.e.cancel(c)
        self.assertEqual([(x[1], x[2]) for x in self.turn(5)], [(c, tlink.DELIVERED)])

    def test_out_of_air_and_no_ack(self):
        a, b = self.e.send("ZL2XYZ-9", 5, b"a"), self.e.send("ZL2XYZ-9", 5, b"b")
        self.turn(3)
        self.radio.jobs[a][0], self.radio.jobs[b][0] = radio_lily.ST_NO_AIR, radio_lily.ST_FAILED
        why = {x[1]: x[5] for x in self.turn(5)}
        self.assertIn("2 min 30 s", why[a])
        self.assertEqual(why[b], "ZL2XYZ-9 didn't acknowledge it")

    def test_what_came_is_fetched(self):
        big = os.urandom(30000)
        self.radio.came("ZL2XYZ-9", 5, b"first", age=600)
        self.radio.came("ZL2XYZ-9", 4, big)
        self.e.polled(2, 0)
        ev = self.turn(8)
        self.assertEqual([(x[0], x[1], x[2], x[3], x[4], x[6]) for x in ev],
                         [("deliver", "ZL2XYZ-9", "ZL0TST-7", 5, b"first", 600), ("deliver", "ZL2XYZ-9", "ZL0TST-7", 4, big, 0)])
        self.assertEqual(self.radio.held, [])       # it was told they are safe here, and forgot them

    def test_one_pushed_out_while_it_was_fetched(self):
        self.radio.came("ZL2XYZ-9", 4, os.urandom(60000))
        self.radio.came("ZL2XYZ-9", 5, b"newer")
        self.e.polled(2, 0)
        self.turn(1)
        self.radio.held.pop(0)
        with self.assertRaises(LinkError):
            self.turn(1)
        self.e.polled(1, 0)
        self.assertEqual([x[4] for x in self.turn(3)], [b"newer"])

    def test_stations_and_one_coming_in(self):
        self.e.next_peers = 0
        self.turn(1)
        self.assertEqual(self.e.peer_list(), [{"call": "ZL2XYZ-9", "top": 6, "level": 3, "age": 12, "rssi": -101, "name": tlink.level_name(6)}])
        self.assertEqual((self.e.fits, self.e.fits_new), ({"ZL2XYZ-9": 40000}, 220000))
        self.e.polled(0, 1)
        self.assertEqual(self.turn(1), [("receiving", "ZL2XYZ-9", 0, 500, 2000, 4)])
        self.e.seen = True
        self.turn(1)
        self.assertEqual((self.radio.seen, self.e.seen), (1, False))


class TestControl(unittest.TestCase):
    def setUp(self):
        self.t, self.st, self.right, self.looking = 100.0, {}, True, False
        self.radio = Board()
        self.c = radio_lily.Control(self.radio.request, lambda **kw: self.st.update(kw), lambda *a: None, lambda: self.t,
                                    lambda: 1.8e9, LinkError, NoAnswer, battery=True, clock_ok=lambda: self.right,
                                    looked=lambda: self.looking)

    def turns(self, n=6, dt=1.0):
        for _ in range(n):
            self.t += dt
            if self.c.due(self.t):
                self.c.step(self.t)

    def found(self):
        self.c.reset("id", ["LINK_MSG", "BOARD"], {"board": "T-BEAM-SUPREME", "radio": "SX1262, 865 MHz"})

    def test_a_dm32uv_has_none(self):
        self.c.reset("id", ["NAV"], {})
        self.assertFalse(self.c.due(1e9))
        self.assertIsNone(self.st["board"])

    def test_read_and_changed(self):
        self.found()
        self.turns()
        b = self.st["board"]
        self.assertEqual((b["on"], b["name"], b["radio"], b["settings"], b["state"]["gps"]),
                         (True, "T-BEAM-SUPREME", "SX1262, 865 MHz", SETTINGS, "looking"))
        self.assertEqual((self.radio.host, self.radio.time), (1, 1800000000000))    # on a battery; and the time from here
        self.c.command("board_set", {"call": "ZL2TDK", "ssid": 99})
        self.assertTrue(self.c.busy())
        self.turns(1)
        b = self.st["board"]
        self.assertEqual((b["settings"]["call"], b["settings"]["ssid"]), ("ZL2TDK", 7))
        self.assertEqual((b["result"]["error"], b["result"]["refused"]), (None, [{"field": "ssid", "why": "0 to 15"}]))

    def test_a_long_change_goes_in_parts(self):
        self.found()
        new = {"replies": ["é" * 60] * 8, "beacon_text": "x" * 40, "call": "ZL2TDK"}
        self.c.command("board_set", dict(new, **{"replies": ["y" * 80] * 8, "f%d" % 1: "z" * 400}))
        self.turns(3)
        self.assertGreater(len(self.radio.puts), 1)
        self.assertEqual(self.st["board"]["settings"]["call"], "ZL2TDK")

    def test_changed_from_another_page(self):
        self.found()
        self.turns()
        self.radio.settings["freq_mhz"] = "866.0000"        # the link page's channel buttons
        self.turns(3)
        self.assertEqual(self.st["board"]["settings"]["freq_mhz"], "865.0000")
        self.c.stale()
        self.turns(2)
        self.assertEqual(self.st["board"]["settings"]["freq_mhz"], "866.0000")

    def test_the_time_isnt_given_when_it_isnt_known(self):
        self.right = False
        self.found()
        self.turns()
        self.assertIsNone(self.radio.time)

    def test_its_satellites_only_while_looked_at(self):
        self.c.reset("id", ["LINK_MSG", "BOARD", "SKY"], {"board": "T-DECK"})
        self.turns(20)
        self.assertNotIn(2, self.radio.gets)
        self.looking = True
        self.turns(20)
        self.assertEqual((self.st["sky"]["word"], self.st["sky"]["sky"]), ("3D fix", STARS))
        self.assertAlmostEqual(self.st["sky"]["at"], self.t, delta=2)
        n = self.radio.gets.count(2)
        self.assertGreater(n, 13)                           # (each second, and what else is read goes on beside it)
        self.assertGreater(self.radio.gets[-20:].count(1), 1)
        self.looking = False
        self.turns(20)
        self.assertEqual(self.radio.gets.count(2), n)
        self.c.reset(None)
        self.assertIsNone(self.st["sky"])
        # a firmware from before it could isn't asked
        self.looking = True
        self.found()
        self.turns(20)
        self.assertEqual((self.radio.gets.count(2), self.st["sky"]), (n, None))

    def test_gone(self):
        self.found()
        self.turns()
        self.radio.dead = True
        with self.assertRaises(NoAnswer):
            self.turns(10)
        self.c.reset(None)
        self.assertIsNone(self.st["board"])
        self.c.command("board_set", {"call": "ZL2TDK"})
        self.assertFalse(self.st["board"]["on"])
        self.assertIn("isn't on the cable", self.st["board"]["result"]["error"])


class TestOnTheCable(unittest.TestCase):
    """The bridge's own loop with the radio on a serial port"""

    def until(self, what, secs=15):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            try:
                v = what()
            except (KeyError, TypeError):
                v = None
            if v:
                return v
            time.sleep(0.05)
        self.fail("%s\n%s" % (self.st, "\n".join(self.log[-20:])))

    def test_all_of_it(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st, self.log = {}, []
        gps, link = gps_store.Store(os.path.join(tmp.name, "g.db")), link_store.Store(os.path.join(tmp.name, "link"))
        with FakeLily() as r:
            r.came("ZL2XYZ-9", 5, "At the hut".encode(), age=90)
            rl = radio_link.RadioLink(r.port, gps, lambda **kw: self.st.update(kw), lambda *a: self.log.append(" ".join(map(str, a))),
                                      clock=False, packet_store=packet_store.Store(os.path.join(tmp.name, "p.db")), backups=False, link_store=link)
            rl.start()
            self.addCleanup(setattr, rl, "want", "/nowhere")        # (it goes on: not on the next test's port, which has the same name)
            self.until(lambda: self.st["gps"]["state"] == "up to date")
            self.assertEqual({k: self.st["gps"]["radio"][k] for k in ("board", "radio", "lily", "id")},
                             {"board": "T-BEAM-SUPREME", "radio": "SX1262, 865 MHz", "lily": True, "id": r.uid.hex()})
            self.assertEqual(self.st["gps"]["summary"]["points"], 40)
            self.assertEqual(self.st["gps"]["info"]["fix"]["sats"], 14)
            self.until(lambda: self.st["board"]["settings"]["call"] == "ZL0TST" and self.st["board"]["state"])
            m = self.until(lambda: link.list())[0]
            self.assertEqual((m["dir"], m["peer"], m["text"]), ("in", "ZL2XYZ-9", "At the hut"))
            mid = link.add("out", "ZL2XYZ-9", "text", "queued", text="On my way", bytes=9)
            self.until(lambda: r.got)
            self.assertEqual(r.got[0][:3] + r.got[0][4:], ("ZL2XYZ-9", 5, 1, b"On my way"))
            next(iter(r.jobs.values()))[0] = radio_lily.ST_DELIVERED
            self.until(lambda: link.msg(mid)["state"] == "delivered")
            link.add_cmd("hz", 866500000)
            self.until(lambda: self.st["link"]["hz"] == 866500000 and self.st["board"]["settings"]["freq_mhz"] == "866.5000")


class TestP4(unittest.TestCase):
    """A T-Display P4 on the bridge's cable: its port's two control lines, its speed, its own settings"""

    until = TestOnTheCable.until

    def bridge(self, r):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st, self.log = {}, []
        rl = radio_link.RadioLink(r.port, gps_store.Store(os.path.join(tmp.name, "g.db")), lambda **kw: self.st.update(kw),
                                  lambda *a: self.log.append(" ".join(map(str, a))), clock=False, backups=False,
                                  packet_store=packet_store.Store(os.path.join(tmp.name, "p.db")), link_store=link_store.Store(os.path.join(tmp.name, "link")))
        rl.start()
        self.addCleanup(setattr, rl, "want", "/nowhere")
        return rl

    def test_found_and_put_up(self):
        with FakeP4() as r:
            rl = self.bridge(r)
            self.until(lambda: self.st["board"]["settings"]["own"] and self.st["board"]["state"])
            self.assertEqual({k: self.st["gps"]["radio"][k] for k in ("board", "radio", "lily", "id")},
                             {"board": "T-DISPLAY-P4", "radio": "SX1262, 433 MHz", "lily": True, "id": r.uid.hex()})
            self.assertEqual((r.bauds, rl.ser.baudrate), ([921600], 921600))
            self.assertEqual(self.st["board"]["state"]["own"][0], ["Antenna", "The one inside the case"])
            rl.lily.command("board_set", {"night": True, "sleep_s": 31, "brightness": 3})
            b = self.until(lambda: self.st["board"]["result"] and self.st["board"])
            self.assertEqual([x["field"] for x in b["result"]["refused"]], ["sleep_s"])
            own = radio_lily.own_rows(b["settings"])
            self.assertEqual([own[k]["value"] for k in ("night", "sleep_s", "brightness")], [True, 120, 3])
            # it starts again, at the speed it always starts at: found again, and put up again
            r.baud, r.last_good = 115200, 0.0
            self.until(lambda: len(r.bauds) == 2 and self.st["gps"]["radio"] and rl.ser.baudrate == 921600, 20)

    def test_the_program_starts_again(self):
        """... while the radio is still at the faster speed: it can't read the first that comes, goes back, and hears the next"""
        with FakeP4() as r:
            r.baud, r.last_good = 921600, time.monotonic() - 2.0
            t = time.monotonic()
            self.bridge(r)
            self.until(lambda: self.st["gps"]["radio"])
            self.assertLess(time.monotonic() - t, 5.0)

    def test_a_chip_that_cant(self):
        with FakeP4(chip=115200) as r:
            rl = self.bridge(r)
            self.until(lambda: self.st["gps"]["state"] == "up to date", 25)
            self.assertEqual((r.bauds, rl.ser.baudrate), ([921600], 115200))       # (tried once, and not again)
            self.assertTrue(any("isn't heard at 921600" in x for x in self.log))

    def test_one_that_wont(self):
        """Its firmware says no to the speed: it is used as it is"""
        with FakeP4() as r:
            r.speed = lambda baud: (_ for _ in ()).throw(LinkError("REFUSED"))
            rl = self.bridge(r)
            self.until(lambda: self.st["gps"]["state"] == "up to date")
            self.assertEqual((r.bauds, rl.ser.baudrate), ([], 115200))

    def test_its_lines_stay_off(self):
        """DTR and RTS are its BOOT button and its reset: off before the port is opened. Any other port's are as they were"""
        import serial
        seen = []

        class Port:
            def __init__(self, port, baud, **kw):
                self.dtr = self.rts = True
                seen.append((port, baud))

            def open(self):
                seen.append((self.port, self.dtr, self.rts))

        was = serial.Serial, radio_link.port_ids
        try:
            serial.Serial = Port
            for ids, lines in (((0x1A86, 0x55D3), False), ((0x1A86, 0x7523), True), ((0x303A, 0x1001), True), ((None, None), True)):
                radio_link.port_ids = lambda name, ids=ids: ids
                radio_link.open_port("/dev/ttyACM7")
                self.assertEqual(seen[-2:], [(None, 115200), ("/dev/ttyACM7", lines, lines)], ids)
        finally:
            serial.Serial, radio_link.port_ids = was

    def test_what_its_own_can_be(self):
        own = radio_lily.own_rows(SETTINGS_P4)
        self.assertEqual(list(own), ["brightness", "night", "sleep_s", "saver", "gps_stays"])
        for k, good, bad in (("brightness", (1, 16), (0, 17, True, "3", 2.0, None)), ("night", (True, False), (0, 1, "true", None)),
                             ("sleep_s", (0, 30, 120), (31, -1, True, "30", None, [30]))):
            for v in good:
                self.assertTrue(radio_lily.own_ok(own[k], v), (k, v))
            for v in bad:
                self.assertFalse(radio_lily.own_ok(own[k], v), (k, v))
        self.assertFalse(radio_lily.own_ok({"id": "x", "kind": "a kind to come"}, 1))
        for none in (None, {}, {"own": None}, {"own": [{"head": "x"}]}, {"own": [{"rows": [1, {}]}]}):
            self.assertEqual(radio_lily.own_rows(none), {})


class TestDeck(unittest.TestCase):
    """A T-Deck on the bridge's cable: it is told which radio is inside it"""

    until, bridge = TestOnTheCable.until, TestP4.bridge

    def test_told_from_here(self):
        with FakeDeck(told=False) as r:
            rl = self.bridge(r)
            b = self.until(lambda: self.st["board"]["settings"] and self.st["board"]["state"] and self.st["board"])
            self.assertEqual({k: self.st["gps"]["radio"][k] for k in ("board", "radio", "lily", "id")},
                             {"board": "T-DECK", "radio": "SX1262, 433 MHz", "lily": True, "id": r.uid.hex()})
            self.assertEqual((b["radio"], b["state"]["own"][0]), ("SX1262, 433 MHz", NOT_TOLD))
            self.until(lambda: self.st["link"]["hz"] == 432650000)
            rl.lily.command("board_set", {"deck": 1, "freq_mhz": "926.500"})
            b = self.until(lambda: self.st["board"]["result"] and self.st["board"])
            self.assertEqual((b["result"]["refused"], b["radio"], b["settings"]["freq_mhz"]), ([], "SX1262, 865 MHz", "926.500"))
            # ... and so the rest of what is said of the radio, without its plug having been out
            self.until(lambda: self.st["gps"]["radio"]["radio"] == "SX1262, 865 MHz" and self.st["link"]["hz"] == 926500000)
            self.until(lambda: self.st["board"]["state"]["own"][0] != NOT_TOLD)
            self.assertEqual(self.st["gps"]["radio"]["board"], "T-DECK")
            # it goes, and comes back as what it is by now
            r.dead = True
            self.until(lambda: self.st["gps"]["state"] == "no answer")
            r.dead = False
            self.until(lambda: (self.st["gps"].get("radio") or {}).get("radio") == "SX1262, 865 MHz")


class TestRelay(unittest.TestCase):
    """A relay on a T3-S3 on the bridge's cable: it has no GPS, and some of its settings are words"""

    until, bridge = TestOnTheCable.until, TestP4.bridge

    def test_on_the_cable(self):
        with FakeRelay() as r:
            rl = self.bridge(r)
            b = self.until(lambda: self.st["board"]["settings"] and self.st["board"]["state"] and self.st["board"])
            self.assertEqual({k: self.st["gps"]["radio"][k] for k in ("board", "radio", "lily", "gps", "forgets")},
                             {"board": "T3-S3", "radio": "SX1262, 865 MHz", "lily": True, "gps": False, "forgets": False})
            self.assertEqual(b["state"]["hears"][0], {"call": "ZL2XYZ-9", "rssi": -92, "ago_s": 12})
            # it says that it has nowhere to keep a track, and that isn't something wrong with it
            self.until(lambda: self.st["gps"]["info"])
            self.assertEqual((self.st["gps"]["state"], self.st["gps"]["error"], self.st["gps"]["info"]["fix"]), ("connected", None, None))
            self.until(lambda: self.st["link"]["hz"] == 865000000 and self.st["link"]["whole"])
            rl.lily.command("board_set", {"place": "-37.78701, 175.27930", "wifi_ssid": "Whānau", "wifi_pw": "not so secret", "ap_pw": "x" * 64, "call": "RUAPEH"})
            b = self.until(lambda: self.st["board"]["result"] and self.st["board"])
            self.assertEqual([x["field"] for x in b["result"]["refused"]], ["ap_pw"])
            own = radio_lily.own_rows(b["settings"])
            self.assertEqual([own[k]["value"] for k in ("place", "wifi_ssid", "wifi_pw", "ap_pw")], ["-37.78701, 175.27930", "Whānau", "", "35091237"])
            self.assertEqual((r.secrets, b["settings"]["call"]), ({"wifi_pw": "not so secret"}, "RUAPEH"))

    def test_a_radio_with_a_gps(self):
        """... and with no room for a track all the same: that is something wrong"""
        with FakeRelay() as r:
            r.version = r.version.replace(b"features=", b"features=NAV,")
            self.bridge(r)
            self.until(lambda: self.st["gps"]["info"] and self.st["gps"]["error"])
            self.assertEqual((self.st["gps"]["radio"]["gps"], self.st["gps"]["error"]), (True, "The radio has no navigation storage"))

    def test_what_its_own_can_be(self):
        own = radio_lily.own_rows(SETTINGS_RELAY)
        self.assertEqual(list(own), ["passes", "place", "ap_on", "ap_pw", "wifi_on", "wifi_ssid", "wifi_pw"])
        for k, good, bad in (("place", ("", "-37.78701, 175.27930", "x" * 40), ("x" * 41, None, 3, True, ["x"])), ("ap_pw", ("x" * 63,), ("x" * 64, "a\nb", "a\0")),
                             ("wifi_ssid", ("Whānau", "a" * 32, "ā" * 16), ("a" * 33, "ā" * 17)), ("wifi_pw", ("", " with spaces ", "p" * 63), ("p" * 64, 12345678))):
            for v in good:
                self.assertTrue(radio_lily.own_ok(own[k], v), (k, v))
            for v in bad:
                self.assertFalse(radio_lily.own_ok(own[k], v), (k, v))


class TestPanel(unittest.TestCase):
    """The panel with a T-Beam Supreme on the cable, as the bridge's status file has it"""

    LINK = {"radio": "id", "supported": True, "on": True, "whole": True, "hz": 865000000, "call": "ZL0TST-7",
            "fits": {"": 220000, "ZL2XYZ-9": 40000}}

    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"

    def setUp(self):
        db = tropo_pi.tlink_db()
        for t in ("msgs", "cmds", "peers"):
            db.db.execute("DELETE FROM " + t)
        db.db.commit()
        db.set_settings({"on": False, "keep": False, "to": ""})
        db.put("whole", None)
        tropo_pi.pkt().take_cmds()
        self.bridge(link=self.LINK, board={"on": True, "name": "T-BEAM-SUPREME", "radio": "SX1262, 865 MHz",
                                           "settings": SETTINGS, "state": {"gps": "fix"}, "result": None})

    def tearDown(self):
        tropo_pi.tlink_db().put("whole", None)
        os.remove(tropo_pi.BRIDGE_STATUS)
        tropo_pi._bridge_cache = (0.0, None)

    def bridge(self, **st):
        os.makedirs(os.path.dirname(tropo_pi.BRIDGE_STATUS), exist_ok=True)
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tropo_pi._bridge_cache = (0.0, None)

    def ask(self, path, body=None, **kw):
        r = self.c.get(path, base_url="http://localhost") if body is None and not kw else \
            self.c.post(path, json=body, base_url="http://localhost", **kw)
        return r.get_json()

    def test_its_settings(self):
        r = self.ask("/api/board")
        self.assertEqual((r["board"]["name"], r["board"]["settings"]["call"]), ("T-BEAM-SUPREME", "ZL0TST"))
        self.assertTrue(self.ask("/api/board", {"settings": {"call": "ZL2TDK", "power_dbm": 14}})["ok"])
        self.assertEqual(tropo_pi.pkt().take_cmds(), [("board_set", {"call": "ZL2TDK", "power_dbm": 14})])
        for bad in ({}, {"version": "x"}, {"call": 7}, {"power_dbm": True}, {"replies": ["x"] * 9}, {"replies": [1]}):
            self.assertFalse(self.ask("/api/board", {"settings": bad})["ok"], bad)
        self.bridge(link=None, board=None)
        self.assertIn("isn't answering", self.ask("/api/board", {"settings": {"call": "ZL2TDK"}})["error"])
        self.assertEqual(tropo_pi.pkt().take_cmds(), [])

    def test_a_p4s_own(self):
        self.bridge(link=dict(self.LINK, hz=432650000), board={"on": True, "name": "T-DISPLAY-P4", "radio": "SX1262, 433 MHz",
                                                               "settings": SETTINGS_P4, "state": STATE_P4, "result": None})
        self.assertTrue(self.ask("/api/board", {"settings": {"night": True, "brightness": 5, "sleep_s": 0, "call": "ZL2TDK"}})["ok"])
        self.assertEqual(tropo_pi.pkt().take_cmds(), [("board_set", {"night": True, "brightness": 5, "sleep_s": 0, "call": "ZL2TDK"})])
        for bad in ({"night": 1}, {"brightness": 17}, {"brightness": True}, {"sleep_s": 31}, {"turns": 1}, {"own": []}):
            self.assertFalse(self.ask("/api/board", {"settings": bad})["ok"], bad)
        r = self.ask("/api/tlink")
        self.assertEqual((r["channel"]["default"], r["channel"]["ranges"], r["channel"]["text"]), (432650000, [[430000000, 440000000]], "430 to 440 MHz"))
        self.assertEqual(self.ask("/api/tlink/hz", {"mhz": "433.5"})["hz"], 433500000)
        self.assertFalse(self.ask("/api/tlink/hz", {"mhz": "865"})["ok"])
        self.bridge(link=self.LINK, board={"on": True, "name": "T-BEAM-SUPREME", "settings": SETTINGS, "state": {}, "result": None})
        self.assertFalse(self.ask("/api/board", {"settings": {"night": True}})["ok"])        # (that is the P4's)

    def test_the_link_is_on_by_itself(self):
        r = self.ask("/api/tlink")
        self.assertEqual((r["channel"]["default"], r["channel"]["ranges"], r["channel"]["spots"][0]["what"]),
                         (865000000, [[864250000, 867750000], [915250000, 927750000]], "Licence-free (default)"))
        self.assertEqual(r["limits"]["file"], 220000)
        self.assertTrue(self.ask("/api/status")["tlink_on"])
        self.assertTrue(self.ask("/api/tlink/send", {"to": "ZL2XYZ-9", "text": "hello"})["ok"])
        self.assertEqual(self.ask("/api/tlink")["limits"]["file"], 40000)      # what gets to that station now
        self.assertFalse(self.ask("/api/tlink/hz", {"mhz": "432.65"})["ok"])
        self.assertIn("864.25", self.ask("/api/tlink/hz", {"mhz": "870"})["error"])
        self.assertEqual(self.ask("/api/tlink/hz", {"mhz": "866.5"})["hz"], 866500000)
        self.assertEqual(self.ask("/api/tlink/hz", {"default": True})["hz"], 865000000)

    def test_it_waits_for_the_radio(self):
        """The radio off the cable: a message to it waits, when it was a LilyGO one that was there last; a DM-32UV's
        link is as it was set"""
        self.bridge(link={"radio": None})
        self.assertFalse(self.ask("/api/tlink/send", {"to": "ZL2XYZ-9", "text": "hello"})["ok"])
        tropo_pi.tlink_db().put("whole", True)
        self.assertTrue(self.ask("/api/tlink/send", {"to": "ZL2XYZ-9", "text": "hello"})["ok"])
        self.bridge(link={"radio": "id", "supported": True, "on": False, "hz": 432650000})
        self.assertFalse(self.ask("/api/tlink/send", {"to": "ZL2XYZ-9", "text": "hello"})["ok"])

    def test_the_page_has_it(self):
        page = self.c.get("/", base_url="http://localhost").get_data(as_text=True)
        for said in ('id="s-lily"', 'data-go="s-lily"', "KIND.pick", "function drawKind"):
            self.assertIn(said, page)


@unittest.skipUnless(sync_playwright, "needs playwright")
class TestItsPage(unittest.TestCase):
    """The radio's own page in Chrome, with a T-Display P4: what it says of itself drawn, changed and saved; and with a T-Beam
    on the cable after it nothing of the P4's is left"""

    def setUp(self):
        from werkzeug.serving import make_server
        p = mock.patch.object(tropo_pi, "run", lambda *cmd, timeout=10: (0, "active"))      # (the page sets the Pi's clock)
        p.start()
        self.addCleanup(p.stop)
        srv = make_server("127.0.0.1", 0, tropo_pi.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = "http://127.0.0.1:%d/" % srv.server_port
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        for kw in ({}, {"channel": "chrome"}):
            try:
                b = pw.chromium.launch(args=["--no-sandbox"], **kw)
                break
            except Error:
                continue
        else:
            self.skipTest("needs a Chrome or Chromium")
        self.addCleanup(b.close)
        self.page = b.new_page(viewport={"width": 390, "height": 800}, device_scale_factor=2)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        tropo_pi.pkt().take_cmds()
        self.addCleanup(lambda: os.path.exists(tropo_pi.BRIDGE_STATUS) and os.remove(tropo_pi.BRIDGE_STATUS))

    def bridge(self, name, radio, settings, state, result=None):
        os.makedirs(os.path.dirname(tropo_pi.BRIDGE_STATUS), exist_ok=True)
        with open(tropo_pi.BRIDGE_STATUS + ".new", "w") as f:
            json.dump({"gps": {"state": "up to date", "radio": {"id": "x", "board": name, "radio": radio, "lily": True, "gps": name != "T3-S3"}},
                       "board": {"on": True, "name": name, "radio": radio, "settings": settings, "state": state, "result": result}}, f)
        os.replace(tropo_pi.BRIDGE_STATUS + ".new", tropo_pi.BRIDGE_STATUS)
        tropo_pi._bridge_cache = (0.0, None)

    def now(self):
        return dict(self.page.evaluate("[...document.querySelectorAll('#ly-now > div')].map(e => e.textContent)"
                                       ".reduce((a, t, i) => (i % 2 ? a[a.length - 1].push(t) : a.push([t]), a), [])"))

    def test_a_p4(self):
        g, own = self.page, copy.deepcopy(SETTINGS_P4)
        self.bridge("T-DISPLAY-P4", "SX1262, 433 MHz", own, STATE_P4)
        g.goto(self.url + "#lily")
        g.wait_for_function("document.body.classList.contains('lily')")
        g.evaluate("go('s-lily')")
        g.wait_for_selector("#lo-brightness")
        self.assertEqual({k: v for k, v in self.now().items() if k in ("Antenna", "Its card", "Tropo P4", "Battery")},
                         {"Antenna": "The one inside the case", "Its card": "28.0 GB free of 128 GB", "Tropo P4": "0.1", "Battery": "67 %, 3.91 V, charging"})
        self.assertEqual(g.evaluate("[...document.querySelectorAll('#ly-own h2')].map(e => e.textContent)"), ["Its screen", "Its battery"])
        self.assertEqual(g.evaluate("['lo-brightness', 'lo-sleep_s', 'lo-saver'].map(i => $(i).value)"), ["12", "120", "0"])
        self.assertEqual((g.is_checked("#lo-night"), g.is_disabled("#ly-save")), (False, True))
        for there, what in ((False, "#ly-contrast"), (False, "#ly-flip"), (False, "#ly-usb_charge"), (True, "#ly-track_m"), (True, "#ly-call")):
            self.assertEqual(g.is_visible(what), there, what)
        self.assertEqual(g.text_content("#ly-oh"), "Its track")
        # changed, while the radio's own go on being read
        g.click("#lo-night")
        g.evaluate("(v) => { const e = $('lo-brightness'); e.value = v; e.dispatchEvent(new Event('input')); }", 4)
        g.select_option("#lo-sleep_s", "0")
        own_rows = radio_lily.own_rows(own)
        own_rows["saver"]["value"] = 2                      # on the radio itself, meanwhile
        self.bridge("T-DISPLAY-P4", "SX1262, 433 MHz", own, STATE_P4)
        g.wait_for_function("$('lo-saver').value === '2'")
        self.assertEqual((g.is_checked("#lo-night"), g.input_value("#lo-brightness"), g.text_content("label:has(#lo-brightness) b")), (True, "4", "4"))
        g.click("#ly-save")
        g.wait_for_function("LY.asked > 0")
        self.assertEqual(tropo_pi.pkt().take_cmds(), [("board_set", {"night": True, "brightness": 4, "sleep_s": 0})])
        # it takes two of them
        own_rows["night"]["value"], own_rows["brightness"]["value"] = True, 4
        self.bridge("T-DISPLAY-P4", "SX1262, 433 MHz", own, STATE_P4,
                    {"t": time.time() + 1, "error": None, "refused": [{"field": "sleep_s", "why": "Not one of the choices there are"}]})
        g.wait_for_function("!LY.saved")
        self.assertEqual(g.text_content("#ly-err"), "Not one of the choices there are. The rest is saved.")
        self.assertEqual(g.evaluate("[...LY.dirty]"), ["sleep_s"])
        if os.environ.get("PICS"):
            g.locator("#s-lily").screenshot(path=os.path.join(os.environ["PICS"], "p4-page.png"))
        # a T-Beam after it
        g.evaluate("LY.dirty.clear()")
        self.bridge("T-BEAM-SUPREME", "SX1262, 865 MHz", SETTINGS, STATE)
        g.wait_for_function("!document.querySelector('#lo-night')")
        self.assertEqual((g.is_visible("#ly-contrast"), g.text_content("#ly-oh"), self.now().get("Tropo Beam")), (True, "Its screen, track and battery", "0.1"))
        self.assertNotIn("Antenna", self.now())
        self.assertEqual(self.errors, [])

    def test_a_t_deck(self):
        """One that hasn't been told which radio is inside it asks that first, with nothing chosen; from then on it is a setting like the others"""
        g, asks = self.page, dict(copy.deepcopy(SETTINGS_DECK), **copy.deepcopy(SETTINGS_DECK_433))
        asks["own"][0]["first"], radio_lily.own_rows(asks)["deck"]["value"] = True, 0
        self.bridge("T-DECK", "SX1262, 433 MHz", asks, dict(STATE_DECK, own=[NOT_TOLD] + STATE_DECK["own"]))
        g.goto(self.url + "#lily")
        g.wait_for_function("document.body.classList.contains('lily')")
        g.evaluate("go('s-lily')")
        g.wait_for_selector("#ly-first #lo-deck")
        now = self.now()
        self.assertEqual((now["Which T-Deck"], now["Radio inside"], now["Its map"]), ("Not chosen yet", "SX1262, 433 MHz", "Topo50 and Topo250, North Island"))
        self.assertEqual(g.evaluate("[$('lo-deck').value, $('lo-deck').selectedOptions[0].textContent, $('ly-save').disabled]"), ["", "Choose", True])
        self.assertEqual(g.evaluate("[$('ly-freq_mhz').value, $('ly-range').textContent]"), ["432.650", "430 to 440 MHz"])
        g.fill("#ly-call", "ZL2TDK")
        g.select_option("#lo-deck", "1")
        if os.environ.get("PICS"):
            g.locator("#s-lily").screenshot(path=os.path.join(os.environ["PICS"], "deck-asks.png"))
        # its answer is slow: it is asked again meanwhile, and what was chosen stays
        g.click("#ly-save")
        g.wait_for_function("LY.asked > 0")
        self.assertEqual(tropo_pi.pkt().take_cmds(), [("board_set", {"call": "ZL2TDK", "deck": 1})])
        g.wait_for_timeout(1000)
        self.assertEqual(g.input_value("#lo-deck"), "1")
        # it says so: the question goes to its place among the others, with the answer in it, and all the rest is that band's
        told = dict(copy.deepcopy(SETTINGS_DECK), call="ZL2TDK")
        self.bridge("T-DECK", "SX1262, 865 MHz", told, STATE_DECK, {"t": time.time() + 1, "error": None, "refused": []})
        g.wait_for_function("!LY.saved")
        self.assertEqual(g.evaluate("[$('ly-first').childElementCount, !!document.querySelector('#ly-own #lo-deck'), $('lo-deck').value, [...LY.dirty].length, $('ly-save').disabled]"),
                         [0, True, "1", 0, True])
        self.assertEqual(g.evaluate("[$('ly-freq_mhz').value, $('ly-spots').childElementCount, $('ly-calling').selectedOptions[0].textContent]"), ["865.000", 2, "LoRa SF7 (the usual one)"])
        self.assertEqual((self.now()["Radio inside"], "Which T-Deck" in self.now()), ("SX1262, 865 MHz", False))
        self.assertEqual(g.evaluate("[...document.querySelectorAll('#ly-own h2')].map(e => e.textContent)"), ["Which T-Deck it is", "Its screen", "When a message comes"])
        if os.environ.get("PICS"):
            g.locator("#s-lily").screenshot(path=os.path.join(os.environ["PICS"], "deck-page.png"))
        self.assertEqual(self.errors, [])

    def test_a_relay(self):
        """What it is called goes by its own words, some of its settings are words, and its place can be the one where this is"""
        g, own = self.page, copy.deepcopy(SETTINGS_RELAY)
        self.bridge("T3-S3", "SX1262, 865 MHz", own, STATE_RELAY)
        g.goto(self.url + "#lily")
        g.wait_for_function("document.body.classList.contains('lily')")
        g.evaluate("go('s-lily')")
        g.wait_for_selector("#lo-place")
        now = self.now()
        self.assertEqual((g.text_content("#ttl"), now["Battery"], now["Passed on"], now["It hears"], now["Tropo Relay"]),
                         ("T3-S3 relay", "67 %, 3.91 V", "31 for everybody, 12 for one station", "ZL2XYZ-9, -92 dBm, 12 s ago", "0.1"))
        self.assertEqual(now[""], "ZL1ABC-7, -108 dBm, 2 min ago")
        for no in ("GPS", "Unread on it"):
            self.assertNotIn(no, now)
        self.assertEqual(g.evaluate("api('/api/gps/status?who=radio')"), {"receivers": []})    # (nor is there a GPS of it to look at)
        label = "(id) => $(id).closest('.check, .field').querySelector('span').textContent"
        self.assertEqual([g.evaluate(label, i) for i in ("ly-call", "ly-ssid", "ly-blink", "ly-beacon_text")],
                         ["Its name: 3 to 6 letters and digits. It needs no callsign", "A number after it", "Blink the light when it passes something on", "Its text"])
        self.assertEqual((g.text_content("#ly-oh"), g.is_visible("#ly-track_m"), g.is_visible("#ly-replies"), g.is_visible("#ly-usb_charge")), ("Its screen", False, False, False))
        self.assertEqual(g.evaluate("['place', 'ap_pw', 'wifi_ssid', 'wifi_pw'].map(i => [$('lo-' + i).type, $('lo-' + i).value, $('lo-' + i).maxLength])"),
                         [["text", "", 40], ["text", "35091237", 63], ["text", "", 32], ["text", "", 63]])
        # its place: with none known here it stays as it is, and then the one where this is
        here = g.locator("#ly-own button", has_text="Use my position")
        g.evaluate("gfix = null")
        here.click()
        self.assertEqual((g.input_value("#lo-place"), g.is_disabled("#ly-save")), ("", True))
        g.evaluate("gfix = { lat: -37.7870104, lon: 175.2793 }")
        here.click()
        self.assertEqual((g.input_value("#lo-place"), g.is_disabled("#ly-save")), ("-37.78701, 175.27930", False))
        g.fill("#lo-wifi_ssid", " Home ")
        g.fill("#lo-wifi_pw", " a password ")
        if os.environ.get("PICS"):
            g.locator("#s-lily").screenshot(path=os.path.join(os.environ["PICS"], "relay-page.png"))
        g.click("#ly-save")
        g.wait_for_function("LY.asked > 0")
        self.assertEqual(tropo_pi.pkt().take_cmds(), [("board_set", {"place": "-37.78701, 175.27930", "wifi_ssid": "Home", "wifi_pw": " a password "})])
        # it takes them: the password goes from the page with that
        rows = radio_lily.own_rows(own)
        rows["place"]["value"] = "-37.78701, 175.27930"
        self.bridge("T3-S3", "SX1262, 865 MHz", own, STATE_RELAY, {"t": time.time() + 1, "error": None, "refused": []})
        g.wait_for_function("!LY.saved")
        self.assertEqual(g.evaluate("[$('lo-place').value, $('lo-wifi_ssid').value, $('lo-wifi_pw').value, LY.dirty.size]"), ["-37.78701, 175.27930", "", "", 0])
        # a T-Beam after it: its own words again
        self.bridge("T-BEAM-SUPREME", "SX1262, 865 MHz", SETTINGS, STATE)
        g.wait_for_function("!document.querySelector('#lo-place')")
        self.assertEqual([g.evaluate(label, i) for i in ("ly-call", "ly-blink")], ["Callsign: letters and digits, no SSID", "Blink the light for messages"])
        self.assertTrue("GPS" in self.now() and "It hears" not in self.now() and g.text_content("#ly-oh") == "Its screen, track and battery")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
