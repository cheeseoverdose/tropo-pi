#!/usr/bin/env python3
# test_sat_radio.py - the satellites and the radio. First the panel's routes (pi/radio_panel.py's /api/sat...) through
# Flask's test client, with the fetches and the radio job's tool stood in for: the page's view, the place following
# the radio's GPS, the settings, elements pasted in, Update now, and Load into the radio and Read the radio as jobs
# (the bundle the tool is handed, what it found kept for the page, nothing loadable refused before the cable is
# taken), and Tune the radio to it: the ask handed to the bridge (pi/radio_sat.py carries it out: tests/
# test_radio_sat.py), or refused here when the bridge couldn't carry it out now. Then the job itself (pi/radio_tools.py sat) with RadioFoundry's real installer against a simulated DM-32UV
# with satellite tracking (fake_radio.py over cpsSimSat: the firmware's own inventory store behind its own SATELLITE
# command): an empty radio read, the store's bundle loaded and read back, replaced by another, a profile outside
# the radio's bands refused with the radio left as it was, and a radio whose firmware has no satellite tracking.
#
# The second half needs a Tropo checkout with cpsSim and cpsSimSat built (make -C tests/host cpsSim cpsSimSat):
#   RFOUNDRY_CHECKOUT=../tropo python3 -m unittest discover -s tests

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
os.environ.setdefault("TROPO_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import radio_panel     # noqa: E402
import sat_store as ss  # noqa: E402
import tropo_pi        # noqa: E402
from fake_radio import FakeRadio  # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
CPSSIM = os.path.join(CHECKOUT, "tests", "host", "cpsSim")
CPSSIM_SAT = os.path.join(CHECKOUT, "tests", "host", "cpsSimSat")
WITH_SAT = "FM,DMR,CPS_FAST,HOSTLINK,DEBUGLINK,SATELLITE_TLE"
NAMES = {25544: "ISS", 27607: "SO-50", 43017: "AO-91", 61781: "AO-123", 43678: "PO-101", 67291: "RS95S (QMR-KWT-2)",
         40908: "LILACSAT-2", 7530: "AO-07", 44909: "RS-44", 24278: "FO-29", 14781: "UO-11", 43804: "Suomi 100"}


def ck(line):
    return line + str((sum(int(c) for c in line if c.isdigit()) + line.count("-")) % 10)


def bulletin(now):
    """A bulletin in AMSAT's layout whose elements are six hours old: the radio's installer goes by today's date"""
    t = time.gmtime(now - 6 * 3600)
    day = "%02d%03d.%08d" % (t.tm_year % 100, t.tm_yday, int((t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec) / 86400.0 * 1e8))
    out = "SB KEPS @ AMSAT $ORB26356.1\n\n"
    for i, (norad, name) in enumerate(NAMES.items()):
        l1 = "1 %05dU 98067A   %s  .00001000  00000-0  10000-3 0  999" % (norad, day)
        l2 = "2 %05d %8.4f %8.4f 0005000  10.0000  20.0000 %11.8f12345" % (norad, 51.64 + i, 30.0 * i, 15.5 - 0.2 * i)
        out += "%s\n%s\n%s\n" % (name, ck(l1), ck(l2))
    return out + "/EX\n"


def web(now):
    cat = {"data": [{"id": 1, "name": "SO-50_[FM]", "display_name": "SO-50 [FM]", "norad_cat_id": 27607,
                     "report_count": 9, "latest_observation_time": "2026-12-21T17:00:00Z"}], "meta": {"api_version": "1.5"}}
    summ = {"data": [{"name": "SO-50_[FM]", "report": "Heard", "report_count": 6,
                      "latest_observation_time": "2026-12-21T17:00:00Z"}], "meta": {"hours": 72}}

    def get(url, accept=None):
        if "daily-bulletin" in url:
            return bulletin(now)
        if "catalog.php" in url:
            return json.dumps(cat)
        if "summary.php" in url:
            return json.dumps(summ)
        raise ss.FetchError("no such page here: " + url)
    return get


class SatCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_was, ss.ROOT = ss.ROOT, os.path.join(self.tmp.name, "sat")
        self.now = time.time()
        ss.fetch(force=True, get=web(self.now), log=lambda *a: None, now=self.now)

    def tearDown(self):
        ss.ROOT = self.root_was
        self.tmp.cleanup()


class TestRoutes(SatCase):
    def setUp(self):
        super().setUp()
        self.calls, self.result, self.bridge = [], None, []
        self.saved = (radio_panel.tool, radio_panel.bridge_active, radio_panel.bridge_ctl,
                      radio_panel.radio_link.find_port, radio_panel.BRIDGE_STATUS, ss._get)
        radio_panel.BRIDGE_STATUS = os.path.join(self.tmp.name, "status.json")
        radio_panel.bridge_active = lambda: True
        radio_panel.bridge_ctl = self.bridge.append
        radio_panel.radio_link.find_port = lambda: "loop://"
        radio_panel.jobs.job = None
        ss._get = web(self.now)

        def tool(job, *args, **kw):
            args = [str(a) for a in args]
            bundle = None
            if "--bundle" in args:
                with open(args[args.index("--bundle") + 1]) as f:
                    bundle = json.load(f)
            self.calls.append((args, bundle))
            if isinstance(self.result, Exception):
                raise self.result
            if bundle is None:
                return self.result or {"uid": "1234abcd", "capacity": 10, "loaded": None, "inventory": [], "profiles": []}
            return {"uid": "1234abcd", "capacity": 10, "loaded": len(bundle["records"]), "profiles": bundle["profiles"],
                    "inventory": [[r["catalog_id"], int(ss.tle_epoch(r["line1"]))] for r in bundle["records"]]}
        radio_panel.tool = tool
        # The panel's own side (tropo_pi.py): its commands for the bridge, and the bridge's status as it reads it
        self.saved_tp = (tropo_pi.PACKET_DB, tropo_pi._pkt["db"], tropo_pi.BRIDGE_STATUS)
        tropo_pi.PACKET_DB, tropo_pi._pkt["db"] = os.path.join(self.tmp.name, "packet.db"), None
        tropo_pi.BRIDGE_STATUS = radio_panel.BRIDGE_STATUS
        self.status({"gps": {"radio": {"id": "1234abcd", "board": "DM-32UV", "firmware": "b0c7aef5"}}})
        self.c = tropo_pi.app.test_client()

    def tearDown(self):
        (radio_panel.tool, radio_panel.bridge_active, radio_panel.bridge_ctl, radio_panel.radio_link.find_port,
         radio_panel.BRIDGE_STATUS, ss._get) = self.saved
        if tropo_pi._pkt["db"] is not None:
            tropo_pi._pkt["db"].close()
        tropo_pi.PACKET_DB, tropo_pi._pkt["db"], tropo_pi.BRIDGE_STATUS = self.saved_tp
        tropo_pi._bridge_cache = (0.0, None)
        radio_panel.cable.owner = None
        super().tearDown()

    def status(self, st):
        with open(radio_panel.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tropo_pi._bridge_cache = (0.0, None)

    def get(self, path="/api/sat"):
        return self.c.get(path, base_url="http://localhost")

    def post(self, path, body=None, headers=None):
        return self.c.post(path, json=body or {}, base_url="http://localhost",
                           headers={"X-Tropo": "1"} if headers is None else headers)

    def finish(self):
        for _ in range(300):
            j = radio_panel.jobs.status()
            if j and not j["running"]:
                return j
            time.sleep(0.02)
        self.fail("the job didn't finish")

    def test_the_page_and_its_script(self):
        v = self.get().get_json()
        self.assertEqual(sorted(v), sorted(["now", "sats", "others", "chosen", "most", "place", "follow", "min_el", "keps",
                                            "status", "list", "busy", "radio", "bands", "radio_now", "auto"]))
        self.assertFalse(v["auto"])                     # the radio is never sent anywhere unasked
        self.assertTrue(v["radio_now"])
        self.assertEqual((v["keps"]["sets"], v["keps"]["bulletin"], v["most"]), (12, "ORB26356.1", 10))
        self.assertIsNone(v["place"])
        with self.get("/sat.js") as js:
            self.assertEqual(js.status_code, 200)
            self.assertIn(b"const SAT =", js.data)
        with self.get("/") as r:
            page = r.data
        for piece in (b'id="s-sat"', b'data-go="s-sat"', b'<script src="/sat.js">', b'id="st-load"', b'id="sd-track"',
                      b'id="st-auto"', b'id="st-track"'):
            self.assertIn(piece, page)

    def test_the_place_follows_the_radios_gps(self):
        fix = {"lat": -38.5, "lon": 176.25, "alt": 420, "time": 1, "age_ms": 500}
        self.status({"gps": {"radio": {"id": "x"}, "info": {"flags": ["ready"], "fix": fix}}})
        self.assertIsNone(self.get().get_json()["place"])                       # a last position, but no fix now
        self.status({"gps": {"radio": {"id": "x"}, "info": {"flags": ["ready", "fix"], "fix": fix}}})
        p = self.get().get_json()["place"]
        self.assertEqual((p["lat"], p["lon"], p["alt"], p["src"]), (-38.5, 176.25, 420, "radio"))
        self.status({})
        v = self.get().get_json()
        self.assertEqual(v["place"]["src"], "radio")                            # kept when the radio is gone
        self.assertFalse(v["radio_now"])

    def test_settings_and_pasting(self):
        self.assertEqual(self.post("/api/sat/settings", {"follow": False}, headers={}).status_code, 403)
        r = self.post("/api/sat/settings", {"chosen": [{"id": "SO-50"}, {"id": "ISS", "tr": "aprs"}],
                                            "place": {"lat": -41.3, "lon": 174.8, "alt": 20}, "min_el": 5})
        self.assertEqual(r.status_code, 200)
        v = self.get().get_json()
        self.assertEqual([(c["id"], c["tr"], c["ok"]) for c in v["chosen"]], [("SO-50", "fm", True), ("ISS", "aprs", True)])
        self.assertEqual((v["place"]["lat"], v["place"]["src"], v["min_el"]), (-41.3, "typed", 5))
        r = self.post("/api/sat/settings", {"chosen": [{"id": "NOPE"}]})
        self.assertEqual((r.status_code, r.get_json()["ok"]), (400, False))
        self.assertIn("No such satellite", r.get_json()["error"])
        r = self.post("/api/sat/paste", {"text": "not elements"})
        self.assertEqual(r.status_code, 400)
        day = time.strftime("%y%j", time.gmtime(self.now)) + ".00000000"
        l1 = ck("1 70123U 98067A   %s  .00001000  00000-0  10000-3 0  999" % day)
        l2 = ck("2 70123  97.4000 120.0000 0005000  10.0000  20.0000 15.2000000012345")
        r = self.post("/api/sat/paste", {"text": "NEW-1\n%s\n%s\n" % (l1, l2)}).get_json()
        self.assertEqual((r["sets"], r["changed"]), (1, 1))
        self.assertIn("NEW-1", [o["name"] for o in self.get().get_json()["others"]])

    def test_tune_the_radio_to_it(self):
        sees = {"gps": {"radio": {"id": "1234abcd"}}, "sat_radio": {"radio": True, "built": True, "can_track": True,
                                                                  "tracking": False, "inventory": [[27607, 1]]}}
        self.status(sees)
        r = self.post("/api/sat/track", {"id": "SO-50"})
        self.assertEqual((r.status_code, r.get_json()["ok"]), (200, True))
        cmds = tropo_pi.pkt().take_cmds()                # what the bridge takes (radio_packet.py hands it on)
        self.assertEqual([(k, a["norad"], a["name"]) for k, a in cmds], [("sat_track", 27607, "SO-50")])
        self.assertLess(abs(cmds[0][1]["t"] - time.time()), 5)      # with its time: carried out now or not at all
        self.assertEqual(self.post("/api/sat/track", {"stop": True}).status_code, 200)
        self.assertEqual([k for k, _ in tropo_pi.pkt().take_cmds()], ["sat_stop"])
        # Refused here, with nothing left waiting for the bridge
        for body, words in (({"id": "NOPE"}, "No such satellite"), ({}, "No such satellite"),
                            ({"id": "SO-132"}, "no catalog number yet")):
            r = self.post("/api/sat/track", body)
            self.assertEqual(r.status_code, 400, body)
            self.assertIn(words, r.get_json()["error"])
        self.assertEqual(self.post("/api/sat/track", {"id": "SO-50"}, headers={}).status_code, 403)
        self.status({"gps": {"radio": None}, "sat_radio": {"radio": False}})        # the radio switched off
        for body in ({"id": "SO-50"}, {"stop": True}):
            r = self.post("/api/sat/track", body)
            self.assertEqual(r.status_code, 400)
            self.assertIn("isn't answering on the programming cable", r.get_json()["error"])
        self.status({})                                                             # the bridge not running
        self.assertEqual(self.post("/api/sat/track", {"id": "SO-50"}).status_code, 400)
        self.status(sees)
        radio_panel.cable.owner = "job"                                             # a load has the cable
        r = self.post("/api/sat/track", {"id": "SO-50"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("busy with a radio job", r.get_json()["error"])
        radio_panel.cable.owner = None
        self.assertEqual(tropo_pi.pkt().take_cmds(), [])

    def test_tune_by_itself_is_a_setting(self):
        self.assertFalse(ss.settings()["auto"])
        self.assertEqual(self.post("/api/sat/settings", {"auto": True}).status_code, 200)
        self.assertTrue(self.get().get_json()["auto"])
        self.assertTrue(ss.settings()["auto"])           # where the bridge reads it (radio_sat.py)
        self.post("/api/sat/settings", {"min_el": 20})   # another setting leaves it
        self.assertTrue(ss.settings()["auto"])
        self.post("/api/sat/settings", {"auto": "yes"})  # only a plain true turns it on
        self.assertFalse(ss.settings()["auto"])

    def test_update_now(self):
        ss._write("keps.json", {"records": {}})
        self.assertTrue(self.post("/api/sat/update", {"what": "keps"}).get_json()["started"])
        for _ in range(200):
            v = self.get().get_json()
            if not v["busy"] and v["keps"]["sets"]:
                break
            time.sleep(0.02)
        self.assertEqual(v["keps"]["sets"], 12)
        self.assertIsNone(v["keps"]["error"])

    def test_load_into_the_radio(self):
        self.post("/api/sat/settings", {"chosen": [{"id": "SO-50"}, {"id": "ISS"}, {"id": "SO-132"}, {"id": "AO-91"}]})
        self.assertEqual(self.post("/api/sat/radio", {"op": "wipe"}).status_code, 400)
        self.assertEqual(self.post("/api/sat/radio", {"op": "load"}).status_code, 200)
        j = self.finish()
        self.assertIsNone(j["error"])
        args, bundle = self.calls[0]
        self.assertEqual(args[:3], ["--port", "loop://", "sat"])
        self.assertEqual([r["catalog_id"] for r in bundle["records"]], [27607, 25544, 43017])
        self.assertEqual(bundle["profiles"][0], {"catalog_id": 27607, "rx_hz": 436795000, "tx_hz": 145850000,
                                                 "tx_tone_tenths": 670})
        self.assertEqual(sorted(bundle), ["profiles", "records"])
        self.assertFalse(os.path.exists(args[args.index("--bundle") + 1]))       # the bundle file is gone again
        self.assertIn("3 satellites now: SO-50, ISS, AO-91", j["result"]["note"])
        self.assertIn("Left out: SO-132 (no catalog number yet)", j["result"]["note"])
        self.assertEqual(self.bridge, ["stop", "start"])                        # the cable taken and given back
        v = self.get().get_json()
        self.assertEqual([r[0] for r in v["radio"]["inventory"]], [27607, 25544, 43017])
        self.assertEqual(v["radio"]["uid"], "1234abcd")

    def test_read_the_radio(self):
        self.result = {"uid": "1234abcd", "capacity": 10, "loaded": None, "inventory": [[25544, 1797854400]],
                       "profiles": [{"catalog_id": 25544, "rx_hz": 437800000, "tx_hz": 145990000, "tx_tone_tenths": 670}]}
        self.post("/api/sat/radio", {"op": "read"})
        j = self.finish()
        self.assertEqual(self.calls[0], (["--port", "loop://", "sat"], None))
        self.assertEqual(j["result"]["note"], "The radio holds 1 satellite.")
        self.assertEqual(self.get().get_json()["radio"]["inventory"], [[25544, 1797854400]])

    def test_nothing_that_can_go(self):
        self.post("/api/sat/settings", {"chosen": [{"id": "SO-132"}, {"id": "TEVEL2-1"}]})
        self.post("/api/sat/radio", {"op": "load"})
        j = self.finish()
        self.assertIn("None of the chosen satellites can go to the radio", j["error"])
        self.assertIn("SO-132: no catalog number yet", j["error"])
        self.assertEqual((self.calls, self.bridge), ([], []))                   # the cable was never taken
        self.post("/api/sat/settings", {"chosen": []})
        radio_panel.jobs.job = None
        self.post("/api/sat/radio", {"op": "load"})
        self.assertIn("Choose the satellites", self.finish()["error"])

    def test_the_tools_error_reaches_the_page(self):
        self.result = radio_panel.JobError("The radio's firmware has no satellite tracking: install the newest build "
                                           "(More > Firmware)", code="firmware")
        self.post("/api/sat/radio", {"op": "read"})
        j = self.finish()
        self.assertIn("no satellite tracking", j["error"])
        self.assertEqual(self.bridge, ["stop", "start"])
        self.assertIsNone(self.get().get_json()["radio"])


def tools(*args):
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "pi", "radio_tools.py"), "--tools", CHECKOUT]
                       + list(args), capture_output=True, text=True, timeout=120)
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
    return lines[-1] if lines else {"error": p.stdout + p.stderr}


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM_SAT, os.X_OK),
                     "needs RFOUNDRY_CHECKOUT with tests/host/cpsSimSat built")
class TestTheRadiosInstaller(SatCase):
    def bundle(self, chosen):
        ss.save_settings({"chosen": chosen})
        b = ss.bundle(self.now)
        path = os.path.join(self.tmp.name, "bundle.json")
        with open(path, "w") as f:
            json.dump({"records": b["records"], "profiles": b["profiles"]}, f)
        return path, b

    def test_read_load_replace(self):
        with FakeRadio(CPSSIM_SAT, features=WITH_SAT) as radio:
            r = tools("--port", radio.port, "sat")["result"]
            self.assertEqual((r["capacity"], r["inventory"], r["profiles"], r["loaded"]), (10, [], [], None))
            self.assertEqual(r["uid"], "303132333435363738393a3b")

            path, b = self.bundle([{"id": i} for i in ("SO-50", "ISS", "AO-91", "AO-123", "PO-101", "RS95S", "CAS-3H")])
            self.assertEqual(len(b["records"]), 7)
            r = tools("--port", radio.port, "sat", "--bundle", path)["result"]
            self.assertEqual(r["loaded"], 7)
            epochs = {x["catalog_id"]: int(ss.tle_epoch(x["line1"])) for x in b["records"]}
            self.assertEqual(dict(map(tuple, r["inventory"])), epochs)
            self.assertEqual(r["profiles"], sorted(b["profiles"], key=lambda p: p["catalog_id"]))

            again = tools("--port", radio.port, "sat")["result"]               # read back by itself
            self.assertEqual((again["inventory"], again["profiles"]), (r["inventory"], r["profiles"]))

            # The ISS by its APRS digipeater instead (145.825 both ways) and one other: the rest are gone
            path, b = self.bundle([{"id": "ISS", "tr": "aprs"}, {"id": "SO-50"}])
            r = tools("--port", radio.port, "sat", "--bundle", path)["result"]
            self.assertEqual(sorted(i for i, _ in r["inventory"]), [25544, 27607])
            self.assertEqual(r["profiles"][0], {"catalog_id": 25544, "rx_hz": 145825000, "tx_hz": 145825000,
                                                "tx_tone_tenths": 0})

    def test_outside_the_radios_bands(self):
        with FakeRadio(CPSSIM_SAT, features=WITH_SAT) as radio:
            path, _ = self.bundle([{"id": "SO-50"}])
            self.assertEqual(tools("--port", radio.port, "sat", "--bundle", path)["result"]["loaded"], 1)
            with open(path) as f:
                data = json.load(f)
            data["profiles"][0]["tx_hz"] = 29472000                             # a 10 m uplink, past the Pi's own check
            with open(path, "w") as f:
                json.dump(data, f)
            end = tools("--port", radio.port, "sat", "--bundle", path)
            self.assertIn("bands", end["error"])
            r = tools("--port", radio.port, "sat")["result"]                   # the radio is as it was
            self.assertEqual([i for i, _ in r["inventory"]], [27607])
            self.assertEqual(r["profiles"][0]["tx_hz"], 145850000)

    def test_nothing_in_the_bundle(self):
        with FakeRadio(CPSSIM_SAT, features=WITH_SAT) as radio:
            path = os.path.join(self.tmp.name, "empty.json")
            with open(path, "w") as f:
                json.dump({"records": [], "profiles": []}, f)
            self.assertIn("No satellite to load", tools("--port", radio.port, "sat", "--bundle", path)["error"])

    @unittest.skipUnless(CHECKOUT and os.access(CPSSIM, os.X_OK), "needs tests/host/cpsSim built")
    def test_a_radio_without_satellite_tracking(self):
        with FakeRadio(CPSSIM) as radio:                                        # a build before it was in
            end = tools("--port", radio.port, "sat")
            self.assertIn("no satellite tracking", end["error"])
            self.assertEqual(end.get("code"), "firmware")


if __name__ == "__main__":
    unittest.main()
