#!/usr/bin/env python3
# test_panel_gps.py - the phone panel's GPS tab (pi/tramper_pi.py): what the page reads (the days, and what still
# waits for a radio to delete), a day's points, and days deleted: gone from the Pi's copy at once, kept for the radio
# to delete from its own track, the cable's owner nudged; what is said of a radio on the cable, of one away, and of
# one whose firmware can't; what is refused.
#
#   python3 -m unittest discover -s tests

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tramper_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TRAMPER_PI_DATA", _TMP.name)
    os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import gps_store     # noqa: E402
import tramper_pi    # noqa: E402

DAYS = ["2026-12-10", "2026-12-11", "2026-12-13", "2026-12-20"]


def walk(day, n=30):
    t0 = gps_store.day_span(day)[0] + 9 * 3600
    return [{"lat": -37.67 + i * 1e-4, "lon": 175.14, "time": t0 + i * 20, "alt": 30 + i, "seg": i == 0}
            for i in range(n)]


class TestGps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.nudge = os.path.join(d, "nudge")
        for obj, name, value in ((tramper_pi, "GPS_DB", os.path.join(d, "gps.db")),
                                 (tramper_pi, "BRIDGE_STATUS", os.path.join(d, "bridge.json")),
                                 (tramper_pi, "run", lambda *cmd, timeout=10: (0, "active")),
                                 (gps_store, "NUDGE", self.nudge)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        s = gps_store.Store(tramper_pi.GPS_DB)
        for day in DAYS:
            s.add_points(walk(day), "uid1")
        s.put("place:uid1", [1, 5])
        s.close()
        self.bridge()

    def bridge(self, radio="uid1", forgets=True):
        st = {"gps": {"state": "up to date" if radio else "no cable",
                      "radio": {"id": radio, "board": "dm32", "forgets": forgets} if radio else None}}
        with open(tramper_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tramper_pi._bridge_cache = (0.0, None)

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
        s = gps_store.Store(tramper_pi.GPS_DB)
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
        r = tramper_pi.app.test_client().post("/api/gps/delete", json={"days": ["2026-12-13"]})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.page()["points"], 120)


if __name__ == "__main__":
    unittest.main()
