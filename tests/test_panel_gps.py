#!/usr/bin/env python3
# test_panel_gps.py - the phone panel's GPS tab (pi/tropo_pi.py): what the page reads (the days, and what still
# waits for a radio to delete), a day's points, and days deleted: gone from the Pi's copy at once, kept for the radio
# to delete from its own track, the cable's owner nudged; what is said of a radio on the cable, of one away, and of
# one whose firmware can't; what is refused. Where the radio is now, and how its GPS does (the GPS status page).
#
#   python3 -m unittest discover -s tests

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"), os.path.dirname(os.path.abspath(__file__))]
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import gps_store     # noqa: E402
import tropo_pi    # noqa: E402
from fake_lily import SKY, SKY_NONE, STARS     # noqa: E402

DAYS = ["2026-12-10", "2026-12-11", "2026-12-13", "2026-12-20"]


def walk(day, n=30):
    t0 = gps_store.day_span(day)[0] + 9 * 3600
    return [{"lat": -37.67 + i * 1e-4, "lon": 175.14, "time": t0 + i * 20, "alt": 30 + i, "seg": i == 0}
            for i in range(n)]


class TestGps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.nudge = os.path.join(d, "nudge")
        for obj, name, value in ((tropo_pi, "GPS_DB", os.path.join(d, "gps.db")),
                                 (tropo_pi, "BRIDGE_STATUS", os.path.join(d, "bridge.json")),
                                 (tropo_pi, "run", lambda *cmd, timeout=10: (0, "active")),
                                 (gps_store, "NUDGE", self.nudge)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        s = gps_store.Store(tropo_pi.GPS_DB)
        for day in DAYS:
            s.add_points(walk(day), "uid1")
        s.put("place:uid1", [1, 5])
        s.close()
        self.bridge()

    def bridge(self, radio="uid1", forgets=True):
        st = {"gps": {"state": "up to date" if radio else "no cable",
                      "radio": {"id": radio, "board": "dm32", "forgets": forgets} if radio else None}}
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tropo_pi._bridge_cache = (0.0, None)

    def page(self):
        return self.c.get("/api/gps").get_json()

    def delete(self, days, code=200):
        r = self.c.post("/api/gps/delete", json={"days": days})
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def test_read(self):
        j = self.page()
        self.assertEqual([d["day"] for d in j["days"]], DAYS[::-1])
        self.assertEqual((j["points"], j["link"]["state"]), (120, "up to date"))
        none = {"days": 0, "spans": 0}
        self.assertEqual(j["forgets"], {"here": none, "away": none, "firmware": False})
        self.assertEqual(len(self.c.get("/api/gps/day/2026-12-20").get_json()["points"]), 30)

    def test_delete(self):
        """Two days next to each other and one apart: gone at once; two spans wait for the radio on the cable"""
        j = self.delete(["2026-12-10", "2026-12-11", "2026-12-20"])
        self.assertEqual((j["ok"], j["deleted"], j["points"]), (True, 3, 90))
        self.assertEqual(j["forgets"], {"here": {"days": 3, "spans": 2}, "away": {"days": 0, "spans": 0},
                                        "firmware": False})
        self.assertTrue(os.path.exists(self.nudge))             # the cable's owner looks now
        page = self.page()
        self.assertEqual(([d["day"] for d in page["days"]], page["points"]), (["2026-12-13"], 30))
        self.assertEqual(page["forgets"], j["forgets"])
        self.assertEqual(self.c.get("/api/gps/day/2026-12-20").status_code, 404)
        self.assertNotIn("2026-12-20", self.c.get("/gps/all.gpx").get_data(as_text=True))
        # The radio has deleted them (as the cable's owner writes it down): nothing waits
        s = gps_store.Store(tropo_pi.GPS_DB)
        for fid, _, _, _ in s.forgets("uid1"):
            s.forgot("uid1", fid)
        s.close()
        self.assertEqual(self.page()["forgets"]["here"], {"days": 0, "spans": 0})

    def test_radio_away(self):
        self.bridge(radio=None)
        j = self.delete(["2026-12-13"])
        self.assertEqual(j["forgets"], {"here": {"days": 0, "spans": 0}, "away": {"days": 1, "spans": 1},
                                        "firmware": False})
        # Another radio on the cable: still the first one's to delete
        self.bridge(radio="uid2")
        self.assertEqual(self.page()["forgets"]["away"], {"days": 1, "spans": 1})
        self.assertEqual(self.page()["forgets"]["here"], {"days": 0, "spans": 0})

    def test_old_firmware(self):
        self.bridge(forgets=False)
        j = self.delete(["2026-12-13"])
        self.assertEqual((j["forgets"]["here"], j["forgets"]["firmware"]), ({"days": 1, "spans": 1}, True))
        self.assertTrue(self.page()["forgets"]["firmware"])

    def test_refused(self):
        for body in ({}, {"days": []}, {"days": "2026-12-13"}, {"days": ["13 Dec"]}, {"days": [20261213]},
                     {"days": ["2026-12-13", "../etc"]}):
            r = self.c.post("/api/gps/delete", json=body)
            self.assertEqual((r.status_code, r.get_json()["ok"]), (400, False), body)
        self.assertEqual(self.delete(["2025-01-01"], 400)["error"], "Those days aren't on the Pi any more")
        self.assertFalse(os.path.exists(self.nudge))
        self.assertEqual(self.page()["points"], 120)
        # Only from the panel's own page
        r = tropo_pi.app.test_client().post("/api/gps/delete", json={"days": ["2026-12-13"]})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.page()["points"], 120)


class TestNow(unittest.TestCase):
    """GET /api/gps/now: where the radio is now, for a map that follows it (the 3D sea floor asks each second). What it says
    of a radio with a fix, of one that has lost it, of an old reading, of no cable and of no bridge; and that asking tells
    the cable's owner somebody is looking (gps_store.watch)"""

    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.service = "active"
        for obj, name, value in ((tropo_pi, "BRIDGE_STATUS", os.path.join(d, "bridge.json")),
                                 (tropo_pi, "run", lambda *cmd, timeout=10: (0, self.service)),
                                 (gps_store, "WATCH", os.path.join(d, "watch"))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    FIX = {"lat": -37.2829, "lon": 176.303, "speed_kmh": 22.4, "course": 141, "sats": 9, "hdop": 1.1, "alt": 3, "time": 1798000000,
           "age_ms": 400}

    def bridge(self, state="up to date", radio="uid1", flags=("ready", "fix"), fix=FIX, ago=1.0):
        gps = {"state": state, "radio": {"id": radio, "board": "dm32"} if radio else None}
        if flags is not None:
            gps["info"] = {"flags": list(flags), "fix": fix}
            gps["info_at"] = tropo_pi.time.monotonic() - ago
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:
            json.dump({"gps": gps}, f)
        tropo_pi._bridge_cache = (0.0, None)

    def now(self):
        r = self.c.get("/api/gps/now")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_a_fix(self):
        self.bridge()
        j = self.now()
        self.assertEqual((j["state"], j["live"]), ("connected", True))
        self.assertEqual(j["fix"], {k: self.FIX[k] for k in ("lat", "lon", "speed_kmh", "course", "sats", "hdop", "alt")})
        self.assertAlmostEqual(j["age"], 1.4, delta=0.3)        # a second since it was read, and 0.4 s old then

    def test_asking_is_looking(self):
        self.bridge()
        self.assertFalse(gps_store.watched())
        self.now()
        self.assertTrue(gps_store.watched())                    # the cable's owner asks the radio each second from here on

    def test_the_fix_lost(self):
        self.bridge(flags=("ready",))                           # the radio answers, and has no fix now: its last one, not live
        j = self.now()
        self.assertEqual((j["state"], j["live"]), ("connected", False))
        self.assertEqual(j["fix"]["lat"], self.FIX["lat"])

    def test_an_old_reading(self):
        self.bridge(ago=tropo_pi.GPS_NOW_S + 5)
        j = self.now()
        self.assertFalse(j["live"])
        self.assertGreater(j["age"], tropo_pi.GPS_NOW_S)

    def test_never_a_fix(self):
        self.bridge(fix=None, flags=("ready",))
        j = self.now()
        self.assertEqual((j["state"], j["live"], j["fix"], j["age"]), ("connected", False, None, None))

    def test_nothing_read_yet(self):
        self.bridge(flags=None)
        self.assertEqual((self.now()["live"], self.now()["fix"]), (False, None))

    def test_no_cable_and_no_answer(self):
        for state in ("no cable", "looking", "no answer"):
            self.bridge(state=state, radio=None)                # what it read before the cable came out is still in its file
            j = self.now()
            self.assertEqual((j["state"], j["live"]), (state, False), state)

    def test_no_bridge(self):
        self.bridge()
        for service in ("inactive", "failed"):
            self.service = service
            tropo_pi._bridge_cache = (0.0, None)
            j = self.now()
            self.assertEqual((j["state"], j["live"]), ("off", False), service)
        os.remove(tropo_pi.BRIDGE_STATUS)                       # and a Pi that never had one
        self.service = "active"
        tropo_pi._bridge_cache = (0.0, None)
        self.assertEqual((self.now()["state"], self.now()["fix"]), ("off", None))


class TestStatus(unittest.TestCase):
    """GET /api/gps/status: how the radio's GPS does, for the GPS status page: one of LilyGO's with its satellites, one whose
    firmware doesn't tell them yet, a DM-32UV; without a fix; and none where there is no GPS. Asking is looking"""
    setUpClass, setUp, FIX = TestNow.setUpClass, TestNow.setUp, TestNow.FIX
    setUpClass = classmethod(setUpClass.__func__)

    def bridge(self, board="T-BEAM-SUPREME", sky=SKY, ago=1.0, state="fix", flags=("ready", "fix"), fix=FIX, **radio):
        lily = board != "dm32"
        st = {"gps": {"state": "up to date", "radio": dict({"id": "uid1", "board": board, "lily": lily, "sky": lily}, **radio),
                      "info": {"flags": list(flags), "fix": fix}, "info_at": tropo_pi.time.monotonic() - ago}}
        if lily:
            st["board"] = {"on": True, "state": {"gps": state}}
            st["sky"] = dict(sky, at=tropo_pi.time.monotonic() - ago) if sky else None
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tropo_pi._bridge_cache = (0.0, None)

    def ask(self, who="radio"):
        r = self.c.get("/api/gps/status?who=" + who)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["receivers"]

    def test_with_its_satellites(self):
        self.bridge()
        [r] = self.ask()
        self.assertEqual((r["who"], r["board"], r["fix"], r["word"], r["used"], r["heard"], r["off_m"], r["sky"]),
                         ("radio", "T-BEAM-SUPREME", True, "3D fix", SKY["used"], SKY["heard"], 2.8, True))
        self.assertEqual(r["stars"], STARS)
        self.assertEqual(r["where"], {k: self.FIX[k] for k in ("lat", "lon", "alt", "speed_kmh", "course", "time")})
        self.assertNotIn("at", r)

    def test_no_fix(self):
        self.bridge(sky=SKY_NONE, state="looking", flags=("ready",))
        [r] = self.ask()
        self.assertEqual((r["fix"], r["word"], r["why"]), (False, "Looking", SKY_NONE["why"]))
        self.assertEqual((r["last"]["lat"], "where" in r), (self.FIX["lat"], False))
        self.bridge(sky=SKY_NONE, state="looking", flags=("ready",), fix=None)
        [r] = self.ask()
        self.assertEqual(("last" in r, "where" in r), (False, False))

    def test_from_its_position_alone(self):
        for how in ({"board": "dm32"}, {"sky": None, "board": "T-DECK"}):
            self.bridge(**how)
            [r] = self.ask()
            self.assertEqual((r["fix"], r["word"], r["used"], r["hdop"], r["off_m"], r["off_own"], r["stars"]), (True, "Fix", 9, 1.1, 4, False, []), how)
        # (and so with what it said of its satellites too long ago)
        self.bridge()
        st = json.load(open(tropo_pi.BRIDGE_STATUS))
        st["sky"]["at"] -= 60
        json.dump(st, open(tropo_pi.BRIDGE_STATUS, "w"))
        tropo_pi._bridge_cache = (0.0, None)
        self.assertEqual(self.ask()[0]["stars"], [])

    def test_no_gps_no_page(self):
        self.bridge(state="none")
        self.assertEqual(self.ask(), [])
        self.bridge(sky={"has": False, "fix": False, "word": "No GPS", "why": "", "sky": []}, state=None)
        self.assertEqual(self.ask(), [])
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:
            json.dump({"gps": {"state": "no cable", "radio": None}, "sky": dict(SKY, at=tropo_pi.time.monotonic())}, f)
        tropo_pi._bridge_cache = (0.0, None)
        self.assertEqual(self.ask(), [])
        self.bridge()
        self.service = "inactive"
        self.assertEqual(self.ask(), [])

    def test_asking_is_looking(self):
        self.bridge()
        self.assertEqual(len(self.ask("none")), 1)              # (the row on the GPS page: nothing more is asked of the radio for it)
        self.assertFalse(gps_store.watched() or gps_store.watched(gps_store.SKY))
        self.ask("tablet")
        self.assertFalse(gps_store.watched(gps_store.SKY))
        self.ask("")
        self.assertTrue(gps_store.watched() and gps_store.watched(gps_store.SKY))


if __name__ == "__main__":
    unittest.main()
