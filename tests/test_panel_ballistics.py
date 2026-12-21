#!/usr/bin/env python3
# test_panel_ballistics.py - the phone panel's Ballistics (pi/tramper_pi.py): the Sight page and its script served,
# the Pi's certificate authority for the phone, what the pages read (the declination where the phone or the radio is,
# whether the radio takes aims, a rangefinder, HTTPS), and an aim from the phone: its bearing made true by the
# declination where the phone is, or where the radio is, magnetic with neither; its angle left out while a rangefinder
# is connected (the reader's own status taken as the bridge's); what is refused; and nothing sent but from the panel's
# page. And the settings page: the profile
# described and the radio's values, kept for the radio off the cable; a change checked and queued, or refused. Its
# saved profiles: each slot's name and what it is, the one in use and whether it changed, kept for the radio off the
# cable; an operation checked and queued, or refused; the long poll answering when they move. And with the radio away
# and the Pi's own copy of its calculator (ball_copy.py, with a firmware checkout's engine): the copy shown and changed,
# a setting, a saved profile's operation and the Sight's aim worked out on the Pi and waiting for the radio.
#
#   python3 -m unittest discover -s tests

import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["TRAMPER_PI_DATA"] = TMP.name
os.environ["TRAMPER_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
os.environ["AIM_SPOOL"] = os.path.join(TMP.name, "aim")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import aim         # noqa: E402
import ball_copy   # noqa: E402
import ball_profile  # noqa: E402
import certs       # noqa: E402
import tramper_pi  # noqa: E402
import wmm         # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ball_profile import book_record  # noqa: E402

BASE = "http://localhost"
HAMILTON = (-37.787, 175.279)


def bridge(fix=None, aims=True, rangefinder=None, radio=True):
    """The cable owner's status: the radio answering (its firmware taking aims or not), its last fix, a rangefinder"""
    st = {"gps": {"state": "connected" if radio else "no cable",
                  "radio": {"id": "x", "board": "dm32", "firmware": "f4d4137", "aims": aims} if radio else None,
                  "info": {"fix": {"lat": fix[0], "lon": fix[1], "age_ms": 900} if fix else None}}}
    if rangefinder is not None:
        st["rangefinder"] = {"connected": rangefinder}
    with open(tramper_pi.BRIDGE_STATUS, "w") as f:
        json.dump(st, f)
    tramper_pi._bridge_cache = (0.0, None)


class TestPanelBallistics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def setUp(self):
        aim.drop()
        bridge()

    def post(self, body):
        return self.c.post("/api/ballistics/aim", json=body, base_url=BASE)

    def get(self, path):
        return self.c.get(path, base_url=BASE)

    def test_pages(self):
        r = self.get("/sight")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'src="/sight.js"', r.data)
        r.close()
        r = self.get("/sight.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r.content_type)
        r.close()
        r = self.get("/")
        self.assertIn(b'id="s-ball"', r.data)
        self.assertIn(b'data-go="s-ball"', r.data)
        r.close()

    def test_state(self):
        j = self.get("/api/ballistics").get_json()
        self.assertIsNone(j["declination"])                     # no fix and no phone: none
        self.assertEqual(j["radio"]["takes_aims"], True)
        self.assertFalse(j["rangefinder"])
        bridge(fix=HAMILTON)
        j = self.get("/api/ballistics").get_json()
        self.assertEqual(j["declination_from"], "radio")
        self.assertAlmostEqual(j["declination"], wmm.declination(*HAMILTON), places=1)
        self.assertTrue(19 < j["declination"] < 23)               # Waikato: about 21 east
        j = self.get("/api/ballistics?lat=-46.41&lon=168.35").get_json()     # the phone in Southland
        self.assertEqual(j["declination_from"], "phone")
        self.assertTrue(24 < j["declination"] < 28)
        bridge(aims=False, rangefinder=True)
        j = self.get("/api/ballistics").get_json()
        self.assertFalse(j["radio"]["takes_aims"])
        self.assertTrue(j["rangefinder"])
        bridge(radio=False)
        j = self.get("/api/ballistics").get_json()
        self.assertFalse(j["radio"]["answering"])
        self.assertEqual(self.get("/api/ballistics?lat=95&lon=10").status_code, 400)

    def test_aim_true(self):
        bridge(fix=HAMILTON)
        d = round(wmm.declination(*HAMILTON), 2)
        j = self.post({"magnetic": 67.0, "incline": -12.4}).get_json()
        self.assertTrue(j["ok"])
        self.assertEqual((j["ref"], j["angle_from"], j["declination_from"]), ("T", "phone", "radio"))
        self.assertAlmostEqual(j["bearing"], round(67.0 + d, 1), places=1)
        a = aim.peek()
        self.assertEqual((a["seq"], a["source"], a["ref"], a["incline"], a["range"]), (j["seq"], "P", "T", -12.4, None))
        self.assertAlmostEqual(a["bearing"], 67.0 + d, places=6)
        self.assertTrue(aim.sentence(a["seq"], a["source"], a["bearing"], a["ref"], a["incline"]).startswith(
            "$PTNBA,%d,P,%.1f,T,-12.4,*" % (a["seq"] % 100000, round(67.0 + d, 1))))
        # The phone's own position first; across north
        j = self.post({"magnetic": 350.0, "incline": 2, "lat": -46.41, "lon": 168.35}).get_json()
        self.assertEqual(j["declination_from"], "phone")
        self.assertTrue(14 < j["bearing"] < 18)                   # 350 + about 26 east

    def test_aim_magnetic(self):
        j = self.post({"magnetic": 67.04, "incline": 3.6}).get_json()       # no fix, no phone position
        self.assertEqual((j["ref"], j["bearing"], j["declination"]), ("M", 67.0, None))
        self.assertEqual(aim.peek()["ref"], "M")

    def test_rangefinder_reader(self):
        """The reader's status (rangefinder.py) is the bridge's "rangefinder": connected, its angle is the radio's"""
        rf_run = os.path.join(TMP.name, "rf-run")
        os.makedirs(rf_run, exist_ok=True)
        p = mock.patch.object(tramper_pi, "RF_RUN", rf_run)
        p.start()
        self.addCleanup(p.stop)

        def reader(updated=None, **st):
            st["updated"] = time.time() if updated is None else updated
            with open(os.path.join(rf_run, "status.json"), "w") as f:
                json.dump(st, f)
            tramper_pi._bridge_cache = (0.0, None)
        last = {"t": time.time() - 30, "range_m": 63.2, "incline": 4}
        reader(state="connected", connected=True, device="Helix 1.5K", addr="E4:1D:B2:0B:57:9F", last=last,
               readings=1, error=None)
        j = self.get("/api/ballistics").get_json()
        self.assertTrue(j["rangefinder"])
        self.assertEqual((j["rf"]["device"], j["rf"]["last"]["range_m"]), ("Helix 1.5K", 63.2))
        self.assertTrue(tramper_pi.bridge_status()["rangefinder"]["connected"])     # the More page's too
        j = self.post({"magnetic": 120.0, "incline": 8.0}).get_json()
        self.assertEqual((j["angle_from"], j["incline"]), ("rangefinder", None))
        # Looking for it: the phone's angle again
        reader(state="looking", connected=False, device=None)
        j = self.get("/api/ballistics").get_json()
        self.assertFalse(j["rangefinder"])
        self.assertEqual(j["rf"]["state"], "looking")
        self.assertEqual(self.post({"magnetic": 120.0, "incline": 8.0}).get_json()["angle_from"], "phone")
        # A status the reader stopped rewriting: it isn't running
        reader(state="connected", connected=True, updated=time.time() - 120)
        j = self.get("/api/ballistics").get_json()
        self.assertFalse(j["rangefinder"])
        self.assertIsNone(j["rf"])
        os.remove(os.path.join(rf_run, "status.json"))
        tramper_pi._bridge_cache = (0.0, None)
        self.assertIsNone(self.get("/api/ballistics").get_json()["rf"])

    def test_rangefinder_takes_the_angle(self):
        bridge(fix=HAMILTON, rangefinder=True)
        j = self.post({"magnetic": 120.0, "incline": 8.0}).get_json()
        self.assertEqual(j["angle_from"], "rangefinder")
        self.assertIsNone(j["incline"])
        a = aim.peek()
        self.assertIsNone(a["incline"])
        self.assertIsNotNone(a["bearing"])
        # With nothing else to send, nothing goes
        aim.drop()
        r = self.post({"incline": 8.0})
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(aim.peek())

    def test_refused(self):
        for body in ({}, {"magnetic": 400}, {"magnetic": -5}, {"incline": 95}, {"magnetic": "north"},
                     {"incline": "nan"}, {"magnetic": 10, "lat": 120, "lon": 0}, {"magnetic": "inf"}):
            with self.subTest(body=body):
                r = self.post(body)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])
        self.assertIsNone(aim.peek())

    def test_only_from_the_panel(self):
        c = tramper_pi.app.test_client()                # a page from anywhere else: no X-Tramper
        r = c.post("/api/ballistics/aim", json={"magnetic": 10.0, "incline": 1.0}, base_url=BASE)
        self.assertEqual(r.status_code, 403)
        self.assertIsNone(aim.peek())

    @unittest.skipUnless(shutil.which("openssl"), "needs openssl")
    def test_certificate(self):
        self.assertEqual(self.get("/tramper-ca.crt").status_code, 404)        # not made yet
        self.assertNotIn("fingerprint", self.get("/api/ballistics").get_json()["tls"])
        certs.ensure(tramper_pi.TLS_DIR, ["tramper.local", "10.42.0.1"])
        r = self.get("/tramper-ca.crt")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content_type, "application/x-x509-ca-cert")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertEqual(r.data, certs.ca_der(tramper_pi.TLS_DIR))
        r.close()
        tls = self.get("/api/ballistics").get_json()["tls"]
        self.assertEqual(tls["fingerprint"], certs.fingerprint(tramper_pi.TLS_DIR))
        self.assertTrue(tls["ca"].startswith("Kerchunk "))
        for name in ("ca.key", "server.key"):           # never served
            self.assertEqual(self.get("/" + name).status_code, 404)
            self.assertEqual(self.get("/tls/" + name).status_code, 404)


def bridge_ball(rec=None, sets=True, radio=True):
    """The cable's owner with the profile read (rec), the radio answering and taking settings or not"""
    st = {"gps": {"state": "connected" if radio else "no cable",
                  "radio": {"id": "uid1", "board": "dm32", "firmware": "f4", "aims": True, "sets": sets}
                  if radio else None}}
    if rec is not None:
        st["ballistics"] = {"rec": rec.hex(), "length": len(rec), "read": time.time(), "radio": "uid1"}
    with open(tramper_pi.BRIDGE_STATUS, "w") as f:
        json.dump(st, f)
    tramper_pi._bridge_cache = (0.0, None)


class BallPage(unittest.TestCase):
    """The settings page's client, an empty spool and nothing kept (as the Pi starts), a profile with zero 250 m"""

    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.spool = mock.patch.object(ball_profile, "SPOOL", self.tmp.name)
        self.spool.start()
        shutil.rmtree(tramper_pi.BALL_DIR, ignore_errors=True)
        tramper_pi._ball_kept.update(key=None, at=0.0, data=None)         # nothing read: as the Pi starts
        self.desc, _ = ball_profile.description()
        vals = [v["def"] for v in self.desc["values"]]
        vals[7] = 250
        self.rec = bytes([3, len(vals)]) + b"".join(struct.pack("<h", v) for v in vals)

    def tearDown(self):
        self.spool.stop()
        self.tmp.cleanup()

    def get(self, q=""):
        return self.c.get("/api/ballistics/profile" + q, base_url=BASE)

    def post(self, changes):
        return self.c.post("/api/ballistics/set", json={"changes": changes}, base_url=BASE)


class TestBallSettings(BallPage):
    def test_profile(self):
        bridge_ball(self.rec)
        j = self.get().get_json()
        self.assertEqual(j["description"]["record"]["key"], 10)
        self.assertEqual(j["source"], "copy")                           # no build on this Pi: the copy
        self.assertEqual(j["values"][7], 250)
        self.assertEqual((j["live"], j["answering"], j["takes"], j["newer"], j["pending"]), (True, True, True, False, 0))
        self.assertNotIn("description", self.get("?desc=0").get_json())
        self.assertTrue(ball_profile.watched())                         # the page asked: read often now
        bridge_ball(None, radio=False)                                  # off the cable: as last read
        j = self.get().get_json()
        self.assertEqual((j["values"][7], j["live"], j["answering"], j["takes"]), (250, False, False, False))
        bridge_ball(b"")                                                # none saved: the radio's defaults
        self.assertEqual(self.get().get_json()["values"][7], self.desc["values"][7]["def"])
        newer = bytes([4]) + self.rec[1:]                               # a record newer than the Pi knows
        bridge_ball(newer)
        j = self.get().get_json()
        self.assertEqual((j["newer"], j["takes"]), (True, False))

    def test_never_read(self):
        bridge_ball(None)
        j = self.get().get_json()
        self.assertIsNone(j["values"])
        self.assertIsNone(j["read"])

    def test_set(self):
        bridge_ball(self.rec)
        r = self.post([{"key": "zero", "value": 200}])
        self.assertEqual(r.status_code, 200, r.get_json())
        ops = ball_profile.peek()
        self.assertEqual([(o["index"], o["value"]) for o in ops], [(7, 200)])
        self.assertEqual(r.get_json()["seqs"], [ops[0]["seq"]])
        self.assertEqual(self.get("?desc=0").get_json()["pending"], 1)
        nine = [c["value"] for c in self.desc["calibres"] if c["text"] == "9mm Luger"][0]
        r = self.post([{"key": "cal", "value": nine}])         # a pistol's calibre: a rifle's or a pistol's alike
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_refused(self):
        bridge_ball(self.rec)
        for changes in ([], [{"key": "zero", "value": 5}], [{"key": "cal", "value": 99}], [{"key": "zero"}],
                        [{"key": "nonesuch", "value": 1}], ["zero"], [{"key": "zero", "value": 200}] * 9):
            with self.subTest(changes=changes):
                r = self.post(changes)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])
        self.assertEqual(ball_profile.peek(), [])
        bridge_ball(self.rec, sets=False)
        self.assertIn("firmware", self.post([{"key": "zero", "value": 200}]).get_json()["error"])
        bridge_ball(self.rec, radio=False)
        self.assertIn("cable", self.post([{"key": "zero", "value": 200}]).get_json()["error"])
        c = tramper_pi.app.test_client()                                # a page from anywhere else
        r = c.post("/api/ballistics/set", json={"changes": [{"key": "zero", "value": 200}]}, base_url=BASE)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(ball_profile.peek(), [])


def bridge_live(serial=77, flags=0x03, values=None, rows=None, main="Up 1.4 mil = 14 clicks", drop=None, book=None,
                keeps=True):
    """The cable's owner with the calculator as it is now (BALL); with drop, the Kestrel's reading too ({"time", ...});
    with book, the saved profiles as read ({"book": counter, "slots": [record hex or None] x 8})"""
    desc, _ = ball_profile.description()
    st = {"gps": {"state": "connected",
                  "radio": {"id": "uid1", "board": "dm32", "firmware": "f4", "aims": True, "sets": True,
                            "book": keeps}},
          "ballistics": {"live": True, "serial": serial, "flags": flags, "unit": 0, "count": 64,
                         "values": values or [v["def"] for v in desc["values"]], "main": main, "effect": "",
                         "sensor": "22.6\u00b0 59% 1012hPa", "read": time.time(), "radio": "uid1", "rows": rows}}
    if drop is not None:
        st.update(state="connected", drop="D3 - 2735", reading=drop)
    if book is not None:
        st["ball_book"] = dict(book, read=time.time(), radio="uid1")
    with open(tramper_pi.BRIDGE_STATUS + ".part", "w") as f:
        json.dump(st, f)
    os.replace(tramper_pi.BRIDGE_STATUS + ".part", tramper_pi.BRIDGE_STATUS)
    tramper_pi._bridge_cache = (0.0, None)


class TestBallLive(TestBallSettings):
    """The same page with a radio that gives its calculator as it is now: its values, texts and chart, and a long
    poll that answers when the radio's calculator changes"""

    def test_live(self):
        vals = [v["def"] for v in self.desc["values"]]
        vals[7] = 300
        bridge_live(values=vals)
        j = self.get().get_json()
        self.assertEqual((j["values"][7], j["serial"], j["flags"], j["live"]), (300, 77, 3, True))
        self.assertEqual((j["main"], j["sensor"]), ("Up 1.4 mil = 14 clicks", "22.6\u00b0 59% 1012hPa"))
        self.assertNotIn("rows", j)
        rows = {"serial": 77, "flags": 0x0B, "unit": 0, "rows": [{"m": 100, "ok": True, "up": -150, "wind": 0,
                                                                   "fps": 2600, "ftlb": 2100, "tof_ms": 120}]}
        bridge_live(flags=0x0B, rows=rows)
        j = self.get("?desc=0&dope=1").get_json()
        self.assertEqual(j["rows"]["rows"][0]["m"], 100)
        self.assertEqual(ball_profile.watched(), ball_profile.WANT_EFFECT | ball_profile.WANT_DOPE)

    def test_kestrel(self):
        """The weather's source by its name when the Pi can tell: its own Kestrel's fresh reading is what the radio
        reads; not when it's stale, another's (an APRS station's), or there's no DROP"""
        now = time.time()
        bridge_live()
        self.assertIsNone(self.get("?desc=0").get_json()["sensor_from"])                       # no DROP
        bridge_live(drop={"temp_c": 22.57, "rh": 59.39, "press_hpa": 1012.1, "time": now})
        self.assertEqual(self.get("?desc=0").get_json()["sensor_from"], "Kestrel")
        bridge_live(drop={"temp_c": 18.2, "rh": 59.39, "press_hpa": 1012.1, "time": now})
        self.assertIsNone(self.get("?desc=0").get_json()["sensor_from"])                       # another's
        bridge_live(drop={"temp_c": 22.57, "rh": 59.39, "press_hpa": 1012.1, "time": now - 600})
        self.assertIsNone(self.get("?desc=0").get_json()["sensor_from"])                       # stale
        st = {"drop": "D3", "reading": {"temp_c": None, "rh": 59.1, "press_hpa": None, "time": now}}
        self.assertEqual(tramper_pi.sensor_from(st, "59% 1012hPa"), "Kestrel")                 # no temperature
        self.assertIsNone(tramper_pi.sensor_from(st, "71%"))
        self.assertIsNone(tramper_pi.sensor_from(st, ""))
        st["reading"]["temp_c"] = -3.2
        self.assertEqual(tramper_pi.sensor_from(st, "-3.2\u00b0 59%"), "Kestrel")                # below freezing

    def test_long_poll(self):
        bridge_live()
        with mock.patch.object(tramper_pi, "BALL_WAIT_S", 0.6):
            t0 = time.monotonic()
            j = self.get("?desc=0&wait=1&since=77&flags=3").get_json()          # nothing changes: answered late
            self.assertGreaterEqual(time.monotonic() - t0, 0.55)
            self.assertEqual(j["serial"], 77)
            threading.Timer(0.15, lambda: bridge_live(serial=78, main="Up 1.5 mil = 15 clicks")).start()
            t0 = time.monotonic()
            j = self.get("?desc=0&wait=1&since=77&flags=3").get_json()          # the radio changed: at once
            self.assertLess(time.monotonic() - t0, 0.5)
            self.assertEqual((j["serial"], j["main"]), (78, "Up 1.5 mil = 15 clicks"))
            t0 = time.monotonic()
            self.get("?desc=0&wait=1&since=70&flags=3")                         # the page is behind: at once
            self.assertLess(time.monotonic() - t0, 0.3)
            t0 = time.monotonic()
            self.get("?desc=0&wait=1&since=78&flags=3&dope=1&rows=-1")          # no rows, none had: it waits
            self.assertGreaterEqual(time.monotonic() - t0, 0.55)

    def book(self, counter=40):
        """Two profiles saved, in slots 1 and 3: a .308's zeroed at 100 m and a 6.5's at 200 m"""
        idx = {v["key"]: v["index"] for v in self.desc["values"]}
        cal = {c["text"]: c["value"] for c in self.desc["calibres"]}
        a = book_record("Tikka 308", {idx["cal"]: cal[".308 Win"], idx["load"]: -1, idx["zero"]: 100})
        b = book_record("Creedmoor", {idx["cal"]: cal["6.5 Creedmoor"], idx["load"]: -1, idx["zero"]: 200})
        return {"book": counter, "slots": [a.hex(), None, b.hex()] + [None] * 5}

    def test_book(self):
        idx = {v["key"]: v["index"] for v in self.desc["values"]}
        cal = {c["text"]: c["value"] for c in self.desc["calibres"]}
        vals = [v["def"] for v in self.desc["values"]]
        vals[idx["cal"]], vals[idx["load"]], vals[idx["zero"]], vals[idx["profile"]] = cal[".308 Win"], -1, 100, 1
        bridge_live(values=vals, book=self.book())
        j = self.get("?desc=0").get_json()
        b = j["book"]
        self.assertTrue(j["keeps"])
        self.assertEqual([s and s["name"] for s in b["slots"]], ["Tikka 308", None, "Creedmoor"] + [None] * 5)
        self.assertEqual(b["slots"][0]["what"], ".308 Win, Own load, zero 100 m")
        self.assertEqual((b["active"], b["changed"], b["book"], b["max"], b["name_max"]), (1, False, 40, 8, 16))
        vals[idx["zero"]] = 150                                         # a value it keeps changed on the radio
        bridge_live(values=vals, book=self.book())
        self.assertTrue(self.get("?desc=0").get_json()["book"]["changed"])
        vals[idx["zero"]], vals[idx["range"]] = 100, 500                # one it doesn't keep: no change
        bridge_live(values=vals, book=self.book())
        self.assertFalse(self.get("?desc=0").get_json()["book"]["changed"])
        vals[idx["profile"]] = 2                                        # a slot that's empty: none in use
        bridge_live(values=vals, book=self.book())
        self.assertEqual(self.get("?desc=0").get_json()["book"]["active"], 0)
        bridge_live(values=vals)                                        # not read this time: as last read
        self.assertEqual(self.get("?desc=0").get_json()["book"]["slots"][2]["name"], "Creedmoor")

    def test_book_ops(self):
        bridge_live(book=self.book())
        post = lambda body: self.c.post("/api/ballistics/profiles", json=body, base_url=BASE)  # noqa: E731
        r = post({"op": "save", "slot": 0, "name": " Sako 85 "})
        self.assertEqual(r.status_code, 200, r.get_json())
        r = post({"op": "load", "slot": 3})
        self.assertEqual(r.status_code, 200, r.get_json())
        ops = ball_profile.peek()
        self.assertEqual([(o["op"], o["slot"], o["name"]) for o in ops], [("S", 0, "Sako 85"), ("L", 3, "")])
        for body in ({"op": "load", "slot": 2}, {"op": "rename", "slot": 1, "name": ""}, {"op": "save", "slot": 0},
                     {"op": "fire", "slot": 1}, {"op": "delete", "slot": 9}, {"op": "rename", "slot": 1, "name": "a,b"}):
            with self.subTest(body=body):
                r = post(body)
                self.assertEqual(r.status_code, 400, r.get_json())
        full = self.book()
        full["slots"] = [full["slots"][0]] * 8
        bridge_live(book=full)
        r = post({"op": "save", "slot": 0, "name": "Ninth"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("8 profiles at most", r.get_json()["error"])
        bridge_live(book=self.book(), keeps=False)                      # older firmware: none kept
        r = post({"op": "load", "slot": 1})
        self.assertIn("firmware", r.get_json()["error"])
        self.assertEqual(len(ball_profile.peek()), 2)

    def test_book_long_poll(self):
        bridge_live(book=self.book(40))
        with mock.patch.object(tramper_pi, "BALL_WAIT_S", 0.6):
            threading.Timer(0.15, lambda: bridge_live(book=self.book(41))).start()
            t0 = time.monotonic()
            j = self.get("?desc=0&wait=1&since=77&flags=3&book=40").get_json()  # a profile saved: at once
            self.assertLess(time.monotonic() - t0, 0.5)
            self.assertEqual(j["book"]["book"], 41)

    def test_set_live(self):
        vals = [v["def"] for v in self.desc["values"]]
        bridge_live(values=vals)
        r = self.post([{"key": "zero", "value": 200}])
        self.assertEqual(r.status_code, 200, r.get_json())
        with mock.patch.object(tramper_pi, "BALL_WAIT_S", 2.0):
            t0 = time.monotonic()
            threading.Timer(0.2, ball_profile.take).start()                    # the cable's owner takes it
            j = self.get("?desc=0&wait=1&since=77&flags=3").get_json()
            self.assertLess(time.monotonic() - t0, 1.0)                         # its pending count changed
            self.assertEqual(j["pending"], 0)


ENGINE = os.path.join(os.environ.get("RFOUNDRY_CHECKOUT", ""), "tests", "host", "ballEngine")


@unittest.skipUnless(os.environ.get("RFOUNDRY_CHECKOUT") and os.access(ENGINE, os.X_OK),
                     "needs RFOUNDRY_CHECKOUT with tests/host/ballEngine built")
class TestBallCopy(BallPage):
    """The radio away, the Pi's own copy of its calculator in its place"""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: ENGINE})
        p.start()
        self.addCleanup(p.stop)
        tramper_pi._engine_kept.update(at=-1e9, path=None)
        vals = [v["def"] for v in self.desc["values"]]
        vals[7] = 250
        ball_copy.take("uid1", ball_copy.record_of(vals, 3), [book_record("Tikka 308", {7: 100}).hex()] + [None] * 7,
                       has={"sets": True, "book": True})
        bridge_ball(None, radio=False)

    def test_shown(self):
        j = self.get().get_json()
        self.assertEqual((j["copy"], j["answering"], j["takes"], j["keeps"], j["waiting"]), (True, False, True, True, 0))
        self.assertEqual(j["values"][7], 250)
        self.assertTrue(j["main"])
        self.assertEqual(j["book"]["slots"][0]["name"], "Tikka 308")
        bridge_ball(self.rec)                                           # the radio back: its own again
        j = self.get().get_json()
        self.assertEqual((j["copy"], j["answering"]), (False, True))

    def test_changed(self):
        serial = self.get().get_json()["serial"]
        r = self.post([{"key": "zero", "value": 200}])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual((r.get_json()["seqs"], ball_profile.peek()), ([], []))  # nothing for the cable's owner
        j = self.get("?desc=0").get_json()
        self.assertEqual((j["values"][7], j["waiting"]), (200, 1))
        self.assertNotEqual(j["serial"], serial)
        r = self.c.post("/api/ballistics/profiles", json={"op": "save", "slot": 0, "name": "Sako 85"}, base_url=BASE)
        self.assertEqual((r.status_code, r.get_json()["kept"], r.get_json()["said"]),
                         (200, True, "From the Pi: Saved Sako 85"))
        j = self.get("?desc=0").get_json()
        self.assertEqual([s and s["name"] for s in j["book"]["slots"][:2]], ["Tikka 308", "Sako 85"])
        self.assertEqual((j["book"]["active"], j["waiting"]), (2, 2))
        r = self.c.post("/api/ballistics/profiles", json={"op": "load", "slot": 5}, base_url=BASE)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "No such profile"))
        for bad in ([{"key": "zero", "value": 5}], [{"key": "cal", "value": 99}]):
            self.assertEqual(self.post(bad).status_code, 400)
        self.assertEqual(self.get("?desc=0").get_json()["waiting"], 2)

    def test_aim(self):
        """The Sight's aim: worked out on the Pi, its angle waiting for the radio as a setting"""
        incl = [v["index"] for v in self.desc["values"] if v["key"] == "incl"][0]
        r = self.c.post("/api/ballistics/aim", json={"magnetic": 10.0, "incline": -6.0, "lat": HAMILTON[0],
                                                     "lon": HAMILTON[1]}, base_url=BASE)
        self.assertEqual((r.status_code, r.get_json()["kept"], r.get_json()["seq"]), (200, True, None))
        self.assertIsNone(aim.peek())
        j = self.get("?desc=0").get_json()
        self.assertEqual(j["values"][incl], -6)
        self.assertIn((incl, -6), [(c["index"], c["value"]) for c in ball_copy.waiting()["changes"]])

    def test_old_firmware(self):
        """A copy from firmware that takes no settings or keeps no profiles: neither from here"""
        ball_copy.take("uid1", has={"sets": False, "book": False})
        j = self.get().get_json()
        self.assertEqual((j["copy"], j["takes"], j["keeps"]), (True, False, False))
        self.assertIn("firmware", self.post([{"key": "zero", "value": 200}]).get_json()["error"])
        r = self.c.post("/api/ballistics/profiles", json={"op": "save", "slot": 0, "name": "X"}, base_url=BASE)
        self.assertIn("firmware", r.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
