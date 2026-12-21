# test_aprs_stations.py - APRS stations heard, from the frame to the page: packet.py's engine finds the APRS in what the
# radio hears (a packet once, its copies through other digipeaters only saying it came direct; our own beacon coming
# back), packet_store.py keeps each station with its trail, and /api/aprs gives them to the APRS page.
#
#   python3 -m pytest tests/test_aprs_stations.py

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))

import ax25          # noqa: E402
import packet        # noqa: E402
import packet_store  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t


def ui(src, info, dst="APDR16", digis=()):
    return ax25.encode(ax25.Frame(ax25.parse_call(dst), ax25.parse_call(src), ax25.u_control(ax25.UI),
                                  info.encode("latin-1"), digis=digis))


TAUPO = "=3841.14S/17604.21E>"          # a car in Taupō


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.e = packet.Engine(lambda d: None, now=self.clock.now)
        self.e.set_call("ZL1ABC-7")

    def aprs(self):
        return [kw for what, kw in self.e.events() if what in ("aprs", "aprs_echo")]

    def test_a_position(self):
        self.e.receive(ui("ZL1XYZ-9", TAUPO + "On the way home"))
        [a] = self.aprs()
        self.assertEqual((a["call"], a["sym"], a["comment"], a["direct"], a["dup"], a["via"]),
                         ("ZL1XYZ-9", "/>", "On the way home", True, False, ""))
        self.assertAlmostEqual(a["lat"], -(38 + 41.14 / 60), 6)

    def test_copies(self):
        # Heard through a digipeater first, then direct, then through another: one packet, heard direct
        self.e.receive(ui("ZL1XYZ-9", TAUPO, digis=[("ZL2DIG", 0, True), ("WIDE2", 1, False)]))
        self.clock.t += 1
        self.e.receive(ui("ZL1XYZ-9", TAUPO))
        self.clock.t += 1
        self.e.receive(ui("ZL1XYZ-9", TAUPO, digis=[("ZL3DIG", 0, True), ("WIDE2", 0, True)]))
        ev = self.aprs()
        self.assertEqual([(a["dup"], a["direct"]) for a in ev], [(False, False), (True, True), (True, False)])
        self.assertEqual(ev[0]["via"], "ZL2DIG*,WIDE2-1")
        self.assertEqual(ev[2]["via"], "ZL3DIG,WIDE2*")
        self.clock.t += packet.APRS_DUP_S + 1        # the same again later: a new packet (a parked car's beacon)
        self.e.receive(ui("ZL1XYZ-9", TAUPO))
        self.assertEqual([a["dup"] for a in self.aprs()], [False])

    def test_ours(self):
        # Our own beacon repeated: which digipeater got it out. Heard direct (not repeated): nothing
        self.e.receive(ui("ZL1ABC-7", TAUPO, digis=[("ZL2DIG", 0, True), ("WIDE2", 1, False)]))
        self.e.receive(ui("ZL1ABC-7", TAUPO))
        self.assertEqual(self.aprs(), [{"via": "ZL2DIG", "t": mock.ANY}])
        # Another SSID of our callsign (the field radio's tracker, the home station) is a station like any other
        self.e.receive(ui("ZL1ABC-9", TAUPO))
        self.assertEqual([a["call"] for a in self.aprs()], ["ZL1ABC-9"])

    def test_not_aprs(self):
        self.e.receive(ui("ZL1XYZ", TAUPO, dst="CQ"))         # the channel's chat
        self.e.receive(ui("ZL1XYZ", TAUPO, dst="ZL1ABC"))     # to us
        self.e.receive(ui("ZL1XYZ", ":ZL1ABC-7 :hello{3"))       # a message: the radio's APRS has those
        self.e.receive(ui("ZL1XYZ", "hello"))
        self.assertEqual(self.aprs(), [])


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = packet_store.Store(os.path.join(self.tmp.name, "packet.db"))
        self.t = time.time() - 600

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def add(self, dt=0, **kw):
        p = {"call": "ZL1XYZ-9", "kind": "station", "by": None, "killed": False, "via": "", "direct": True, "dup": False}
        p.update(kw)
        p["t"] = self.t + dt
        self.db.add_events([("aprs", p)])

    def one(self, call="ZL1XYZ-9"):
        return next(s for s in self.db.aprs_stations() if s["call"] == call)

    def test_station_and_trail(self):
        self.add(0, lat=-38.69, lon=176.07, amb=0, sym="/>", course=90, speed=50.0, comment="Taupō")
        self.add(30, lat=-38.69, lon=176.0702, amb=0, sym="/>", course=90, speed=50.0)   # 17 m: no new point
        self.add(60, lat=-38.69, lon=176.08, amb=0, sym="/>")                             # stopped, 870 m on
        s = self.one()
        self.assertEqual((s["count"], s["what"], s["icon"], s["comment"], s["course"], s["speed"]),
                         (3, "Car", "🚗", "Taupō", None, None))      # the comment stays; course and speed are the last's
        self.assertEqual([p[:2] for p in s["trail"]], [[-38.69, 176.07], [-38.69, 176.08]])
        self.assertEqual((s["lat"], s["lon"]), (-38.69, 176.08))
        self.assertEqual(self.db.aprs_count(1.0), 1)

    def test_copies_status_weather(self):
        self.add(0, lat=-38.69, lon=176.07, amb=0, sym="/_", via="ZL2DIG*", direct=False,
                 wx={"temp_c": 18.5, "humidity": 70})
        self.assertFalse(self.one()["direct"])
        self.add(1, dup=True, direct=True)               # its copy, heard direct
        s = self.one()
        self.assertTrue(s["direct"])
        self.assertEqual((s["via"], s["count"]), ("", 1))
        self.add(5, status="Weather from Taupō")
        s = self.one()
        self.assertEqual((s["status"], s["wx"], s["lat"], s["what"]),
                         ("Weather from Taupō", {"temp_c": 18.5, "humidity": 70}, -38.69, "Weather station"))

    def test_objects(self):
        self.add(0, call="146.900", kind="object", by="ZL1XYZ", lat=-38.6, lon=176.1, amb=0, sym="/r", comment="Rptr")
        self.add(0, call="146.900", lat=-38.0, lon=176.0, amb=0, sym="/>")            # a station of the same name
        names = sorted((s["call"], s["kind"]) for s in self.db.aprs_stations())
        self.assertEqual(names, [("146.900", "object"), ("146.900", "station")])
        self.add(10, call="146.900", kind="object", by="ZL1XYZ", killed=True)          # taken away
        self.assertEqual([(s["call"], s["kind"]) for s in self.db.aprs_stations()], [("146.900", "station")])

    def test_hours_echo_clear(self):
        self.add(-7200, call="ZL1OLD", lat=-38.6, lon=176.1, amb=0, sym="/-")
        self.add(0, lat=-38.69, lon=176.07, amb=0, sym="/>")
        self.assertEqual([s["call"] for s in self.db.aprs_stations(1.0)], ["ZL1XYZ-9"])
        self.assertEqual(len(self.db.aprs_stations(24.0)), 2)
        rev = self.db.revs()["stations"]
        self.db.add_events([("aprs_echo", {"via": "ZL2DIG", "t": self.t})])
        self.assertEqual(self.db.get("aprs_echo"), {"t": self.t, "via": "ZL2DIG"})
        self.assertGreater(self.db.revs()["stations"], rev)
        self.db.aprs_clear()
        self.assertEqual((self.db.aprs_stations(), self.db.get("aprs_echo")), ([], None))

    def test_heard_with_its_position(self):
        # Packet radio > Heard: a station heard on packet carries the position it last sent on APRS (the tab's Show on
        # the map); one that sent none, or an object of the same name, gives none
        heard = lambda call: ("heard", {"call": call, "kind": "UI", "via": "", "direct": True, "text": "", "t": self.t})
        self.db.add_events([heard("ZL1XYZ-9"), heard("ZL2NOP"), heard("146.900")])
        self.add(0, lat=-38.690001234, lon=176.07, amb=0, sym="/>")
        self.add(0, call="146.900", kind="object", by="ZL1XYZ", lat=-38.6, lon=176.1, amb=0, sym="/r")
        got = {h["call"]: (h["lat"], h["lon"], h["pos_t"]) for h in self.db.heard_list()}
        self.assertEqual(got["ZL1XYZ-9"], (-38.690001, 176.07, self.t))
        self.assertEqual(got["ZL2NOP"], (None, None, None))
        self.assertEqual(got["146.900"], (None, None, None))
        self.assertEqual(self.db.heard_list()[0]["count"], 1)

    def test_trail_limit(self):
        for i in range(packet_store.TRAIL_MAX + 20):
            self.add(i, lat=-38.69, lon=176.07 + i * 0.001, amb=0, sym="/>")
        s = self.one()
        self.assertEqual(len(s["trail"]), packet_store.TRAIL_MAX)
        self.assertEqual(s["trail"][-1][1], round(176.07 + (packet_store.TRAIL_MAX + 19) * 0.001, 6))


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["TRAMPER_PI_DATA"] = self.tmp.name
        import tramper_pi
        self.tp = tramper_pi
        self.saved = (tramper_pi.PACKET_DB, tramper_pi._pkt["db"], tramper_pi.BRIDGE_STATUS)
        tramper_pi.PACKET_DB = os.path.join(self.tmp.name, "packet.db")
        tramper_pi._pkt["db"] = None
        tramper_pi.BRIDGE_STATUS = os.path.join(self.tmp.name, "status.json")
        tramper_pi._bridge_cache = (0.0, None)
        with open(tramper_pi.BRIDGE_STATUS, "w") as f:
            json.dump({"gps": {"info": {"fix": {"lat": -38.686, "lon": 176.07}, "flags": ["fix"]}},
                       "packet": {"call": "ZL1ABC-7"}}, f)
        self.c = tramper_pi.app.test_client()
        self.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def tearDown(self):
        if self.tp._pkt["db"] is not None:
            self.tp._pkt["db"].close()
        self.tp.PACKET_DB, self.tp._pkt["db"], self.tp.BRIDGE_STATUS = self.saved
        self.tp._bridge_cache = (0.0, None)
        self.tmp.cleanup()

    def test_aprs(self):
        e = packet.Engine(lambda d: None)
        e.set_call("ZL1ABC-7")
        e.receive(ui("ZL1XYZ-9", TAUPO + "Hi", digis=[("ZL2DIG", 0, True)]))
        e.receive(ui("ZL2IG-10", "}ZL1Q-7>APRS,TCPIP,ZL2IG-10*:!3900.00S/17540.00E[walking"))
        self.tp.pkt().add_events(e.events())
        j = self.c.get("/api/aprs?hours=2", base_url="http://localhost").get_json()
        by = {s["call"]: s for s in j["stations"]}
        self.assertEqual(sorted(by), ["ZL1Q-7", "ZL1XYZ-9"])
        self.assertEqual((by["ZL1XYZ-9"]["via"], by["ZL1XYZ-9"]["direct"], by["ZL1XYZ-9"]["comment"]), ("ZL2DIG*", False, "Hi"))
        self.assertEqual((by["ZL1Q-7"]["igate"], by["ZL1Q-7"]["what"]), ("ZL2IG-10", "Walker"))
        self.assertEqual(j["me"], {"lat": -38.686, "lon": 176.07, "now": True})
        self.assertEqual((j["call"], j["echo"]), ("ZL1ABC-7", None))
        self.assertEqual(self.c.get("/api/status", base_url="http://localhost").get_json()["aprs_heard"], 2)
        self.assertEqual(self.c.get("/api/aprs?hours=nope", base_url="http://localhost").status_code, 200)
        self.c.delete("/api/aprs", base_url="http://localhost")
        self.assertEqual(self.c.get("/api/aprs", base_url="http://localhost").get_json()["stations"], [])


if __name__ == "__main__":
    unittest.main()
