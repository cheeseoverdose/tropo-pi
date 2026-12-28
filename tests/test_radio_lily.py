#!/usr/bin/env python3
# test_radio_lily.py - a LilyGO radio on the cable in place of the DM-32UV, without one and without its firmware's
# simulator (test_radio_lily_sim.py has that): the messages handed over whole and fetched whole (pi/radio_lily.py's Engine)
# with a radio that is busy, says no, starts again or is unplugged half way; its settings read and changed (Control); and
# what the panel makes of it: the link's channel, its limits, /api/board.
#
#   python3 -m unittest discover -s tests

import json
import os
import sys
import tempfile
import time
import unittest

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
from fake_lily import SETTINGS, Board, FakeLily  # noqa: E402
from radio_link import LinkError, NoAnswer      # noqa: E402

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
        self.t, self.st, self.right = 100.0, {}, True
        self.radio = Board()
        self.c = radio_lily.Control(self.radio.request, lambda **kw: self.st.update(kw), lambda *a: None, lambda: self.t,
                                    lambda: 1.8e9, LinkError, NoAnswer, battery=True, clock_ok=lambda: self.right)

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


if __name__ == "__main__":
    unittest.main()
