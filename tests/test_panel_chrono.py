#!/usr/bin/env python3
# test_panel_chrono.py - the phone panel's Chronograph (pi/tramper_pi.py): what the page reads (the listener's state,
# whether it is asked to listen, the string with its average, SD and spread, the temperature to put with it, what the
# radio has), Listen on and off, the Pro's code passed on, a new string, a shot dropped and kept again, and the
# average put in the radio's Velocity with its temperature, queued as the settings page's changes are; what is refused.
#
#   python3 -m unittest discover -s tests

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tramper_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TRAMPER_PI_DATA", _TMP.name)
    os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import ball_profile  # noqa: E402
import tramper_pi    # noqa: E402

BASE = "http://localhost"


class TestChrono(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.run_dir = os.path.join(d, "run-chrono")
        os.makedirs(self.run_dir)
        self.shots = os.path.join(d, "chrono", "shots.jsonl")
        os.makedirs(os.path.dirname(self.shots))
        status = os.path.join(d, "bridge.json")
        for name, value in (("CHRONO_RUN", self.run_dir), ("CHRONO_SHOTS", self.shots),
                            ("CHRONO_STRING", os.path.join(d, "ball", "chrono.json")), ("BRIDGE_STATUS", status),
                            ("BALL_DIR", os.path.join(d, "ball")),
                            ("run", lambda *cmd, timeout=10: (0, "active"))):
            p = mock.patch.object(tramper_pi, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(ball_profile, "SPOOL", os.path.join(d, "spool"))
        p.start()
        self.addCleanup(p.stop)
        tramper_pi._ball_kept.update(key=None, at=0.0, data=None)
        tramper_pi._chrono_log.update(key=None, shots=[])
        self.desc, _ = ball_profile.description()
        self.keys = [v["key"] for v in self.desc["values"]]
        self.bridge()

    def bridge(self, radio=True, sets=True, reading=14.2, radio_temp=9):
        vals = [v["def"] for v in self.desc["values"]]
        vals[self.keys.index("mv")], vals[self.keys.index("mvtemp")] = 2700, 15
        vals[self.keys.index("temp")] = radio_temp
        st = {"gps": {"state": "connected",
                      "radio": {"id": "uid1", "board": "dm32", "aims": True, "sets": sets} if radio else None},
              "ballistics": {"live": True, "serial": 5, "flags": 3, "unit": 0, "count": 64, "values": vals,
                             "read": time.time(), "radio": "uid1"} if radio else None}
        if reading is not None:
            st["reading"] = {"temp_c": reading, "rh": 60, "press_hpa": 1012, "time": time.time()}
        with open(tramper_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tramper_pi._bridge_cache = (0.0, None)
        tramper_pi._ball_kept.update(key=None, at=0.0, data=None)

    def log(self, *shots):
        with open(self.shots, "a") as f:
            for s in shots:
                f.write(json.dumps(s) + "\n")

    def get(self):
        r = self.c.get("/api/ballistics/chrono", base_url=BASE)
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def post(self, body, status=200):
        r = self.c.post("/api/ballistics/chrono", json=body, base_url=BASE)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def test_empty(self):
        j = self.get()
        self.assertEqual((j["service"], j["status"], j["listening"]), ("active", {}, None))
        self.assertEqual((j["string"]["shots"], j["string"]["stats"], j["string"]["used"]), ([], None, None))
        self.assertEqual(j["temp"], {"c": 14.2, "from": "station"})        # the weather station's, fresh
        self.assertEqual(j["radio"], {"answering": True, "copy": False, "takes": True, "mv": 2700, "mvtemp": 15,
                                      "tsens": 0})
        self.bridge(reading=None)
        self.assertEqual(self.get()["temp"], {"c": 9, "from": "radio"})    # else the calculator's own

    def test_listen(self):
        j = self.post({"op": "listen", "on": True})
        self.assertAlmostEqual(j["listening"], time.time() + tramper_pi.LISTEN_S, delta=5)
        with open(os.path.join(self.run_dir, "listen.json")) as f:
            self.assertAlmostEqual(json.load(f)["until"], j["listening"], delta=1)
        self.assertIsNotNone(self.get()["listening"])
        with open(os.path.join(self.run_dir, "status.json"), "w") as f:
            json.dump({"state": "hearing", "device": "FX Pocket D1", "battery": 80}, f)
        self.assertEqual(self.get()["status"]["device"], "FX Pocket D1")
        self.assertIsNone(self.post({"op": "listen", "on": False})["listening"])
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "listen.json")))
        self.post({"op": "listen", "on": False})                           # again: nothing to stop
        with mock.patch.object(tramper_pi, "CHRONO_RUN", os.path.join(self.tmp.name, "none")):
            self.assertIn("update the Pi", self.post({"op": "listen", "on": True}, 400)["error"])

    def test_passkey(self):
        self.post({"op": "passkey", "code": "123 456"})
        path = os.path.join(self.run_dir, "passkey")
        with open(path) as f:
            self.assertEqual(f.read(), "123456")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        for bad in ("12345", "1234567", "", "abcdef"):
            self.assertIn("6 digits", self.post({"op": "passkey", "code": bad}, 400)["error"])

    def test_string(self):
        t0 = time.time() - 100
        self.log({"t": t0, "fps": 2790, "kind": "d1", "dev": "FX Pocket D1"},
                 {"t": t0 + 10, "fps": 2801.5, "kind": "pro", "dev": "FX Pocket Pro"})
        with open(self.shots, "a") as f:
            f.write("not json\n{\"t\": \"x\", \"fps\": 1}\n")                 # spoilt lines: passed over
        self.log({"t": t0 + 20, "fps": 2783.0, "kind": "pro", "dev": "FX Pocket Pro", "missed": 1})
        s = self.get()["string"]
        self.assertEqual([(x["i"], x["fps"], x["dropped"]) for x in s["shots"]],
                         [(1, 2790, False), (2, 2801.5, False), (3, 2783.0, False)])
        st = s["stats"]
        self.assertEqual((st["n"], st["avg"], st["es"], st["lo"], st["hi"]), (3, 2791.5, 18.5, 2783.0, 2801.5))
        self.assertAlmostEqual(st["sd"], 9.3, places=1)                    # of a sample: n - 1
        self.post({"op": "drop", "t": t0 + 10})                            # a wild one
        s = self.get()["string"]
        self.assertEqual([x["dropped"] for x in s["shots"]], [False, True, False])
        self.assertEqual((s["stats"]["n"], s["stats"]["avg"]), (2, 2786.5))
        self.post({"op": "drop", "t": t0 + 10, "back": True})
        self.assertEqual(self.get()["string"]["stats"]["n"], 3)
        self.post({"op": "drop"}, 400)
        self.post({"op": "new"})
        s = self.get()["string"]
        self.assertEqual((s["shots"], s["stats"]), ([], None))             # the old ones stay in the log
        self.log({"t": time.time() + 1, "fps": 2760, "kind": "pro", "dev": "FX Pocket Pro"})
        s = self.get()["string"]
        self.assertEqual([(x["i"], x["fps"]) for x in s["shots"]], [(1, 2760)])
        self.assertIsNone(s["stats"]["sd"])                                # one shot: no SD yet
        self.post({"op": "nonesuch"}, 400)

    def test_use(self):
        t0 = time.time() - 50
        self.post({"op": "new"})
        self.assertIn("No shots", self.post({"op": "use", "temp": 14}, 400)["error"])
        self.log({"t": t0 + 60, "fps": 2790, "kind": "pro", "dev": "FX Pocket Pro"},
                 {"t": t0 + 61, "fps": 2785.4, "kind": "pro", "dev": "FX Pocket Pro"})
        j = self.post({"op": "use", "temp": 14.4})
        self.assertEqual(j["fps"], 2788)
        ops = ball_profile.peek()
        self.assertEqual([(o["index"], o["value"]) for o in ops],
                         [(self.keys.index("mv"), 2788), (self.keys.index("mvtemp"), 14)])
        used = self.get()["string"]["used"]
        self.assertEqual((used["fps"], used["temp"], used["n"]), (2788, 14, 2))
        self.post({"op": "use"})                                           # no temperature: the velocity alone
        self.assertEqual([(o["index"], o["value"]) for o in ball_profile.peek()[2:]], [(self.keys.index("mv"), 2788)])
        self.assertIn("out of range", self.post({"op": "use", "temp": 75}, 400)["error"])
        self.bridge(sets=False)
        self.assertIn("firmware", self.post({"op": "use", "temp": 14}, 400)["error"])
        self.bridge(radio=False)
        self.assertIn("cable", self.post({"op": "use", "temp": 14}, 400)["error"])
        self.assertEqual(len(ball_profile.peek()), 3)

    def test_airgun_speed(self):
        self.post({"op": "new"})
        self.log({"t": time.time() + 1, "fps": 250, "kind": "d1", "dev": "FX Pocket D1"})      # an air pistol's
        self.assertIn("300 to 4900 fps", self.post({"op": "use", "temp": 14}, 400)["error"])
        self.assertEqual(ball_profile.peek(), [])

    def test_ballistics_page(self):
        self.post({"op": "new"})
        self.log({"t": time.time() + 1, "fps": 2790, "kind": "pro", "dev": "FX Pocket Pro"})
        ch = self.c.get("/api/ballistics", base_url=BASE).get_json()["chrono"]
        self.assertEqual(ch, {"listening": False, "state": None, "avg": 2790.0, "n": 1})

    def test_only_from_the_panel(self):
        c = tramper_pi.app.test_client()                                   # a page from anywhere else
        r = c.post("/api/ballistics/chrono", json={"op": "listen", "on": True}, base_url=BASE)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "listen.json")))


if __name__ == "__main__":
    unittest.main()
