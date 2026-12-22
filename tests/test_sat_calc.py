#!/usr/bin/env python3
# test_sat_calc.py - the Pi's own satellite sums (pi/sat_calc.py: the page's sat.js again, for the bridge) against the
# same two independent references as the page's (tests/sat_ref.json says how they were made): its SGP4 against the
# reference implementation's positions and velocities for eight kinds of orbit (a millimetre), a satellite that has
# come down, a geostationary one left alone; where to point and how fast the range changes, against Skyfield; the
# pass under way at any moment of every reference pass over three places in two days (its top to a hundredth of a
# degree, its set to the half minute it promises) and none between the passes; Doppler's sign and size; elements
# that don't read.
#
#   python3 -m unittest discover -s tests

import json
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import sat_calc as sc  # noqa: E402

with open(os.path.join(HERE, "sat_ref.json"), encoding="utf-8") as f:
    REF = json.load(f)
RECS = {k: sc.tle(l1, l2) for k, (l1, l2) in REF["sats"].items()}
OBS = {k: sc.observer(*p) for k, p in REF["places"].items()}


class TestSatCalc(unittest.TestCase):
    def test_the_model_matches_the_reference_implementation(self):
        worst_r = worst_v = 0.0
        n = nulls = 0
        for k, rows in REF["rv"].items():
            for q, t in zip(rows, REF["times"]):
                p = sc.sgp4(RECS[k], t)
                self.assertEqual(p is None, q is None, (k, t))
                if p is None:
                    nulls += 1
                    continue
                worst_r = max(worst_r, math.dist(p[0], q[:3]))
                worst_v = max(worst_v, math.dist(p[1], q[3:]))
                n += 1
        self.assertEqual((n, nulls), (63, 1))           # the low orbit a week on: down in both
        self.assertLess(worst_r, 1e-6)                  # kilometres: a millimetre
        self.assertLess(worst_v, 1e-9)

    def test_a_high_orbit_is_left_alone(self):
        g = RECS["geo"]
        self.assertTrue(g["deep"])
        self.assertAlmostEqual(g["period"], 1436.1, delta=0.5)
        self.assertIsNone(sc.sgp4(g, 10))
        self.assertIsNone(sc.look(g, sc.observer(0, 80, 0), REF["t0"]))
        self.assertIsNone(sc.pass_now(g, sc.observer(0, 80, 0), REF["t0"]))

    def test_where_to_point(self):
        az = el = km = rate = 0.0
        for k, pk, t, raz, rel, rkm, rrate in REF["look"]:
            got = sc.look(RECS[k], OBS[pk], t)
            d = abs(got["az"] - raz)
            az = max(az, min(d, 360 - d) * math.cos(math.radians(rel)))
            el, km, rate = max(el, abs(got["el"] - rel)), max(km, abs(got["range"] - rkm)), \
                max(rate, abs(got["rate"] - rrate))
        self.assertEqual(len(REF["look"]), 60)
        self.assertLess(az, 0.06)           # degrees on the sky
        self.assertLess(el, 0.03)
        self.assertLess(km, 1.0)
        self.assertLess(rate, 0.01)         # km/s: 15 Hz at 435 MHz

    def test_the_pass_under_way(self):
        n = 0
        top = los = tca = 0.0
        for key, rows in REF["passes"].items():
            k, pk = key.split("/")
            rows = [r for r in rows if r[3] > 0.3]
            for r in rows:
                rise, peak, sets, high = r
                for at in (rise + 2, peak, sets - 2, rise + (sets - rise) * 0.3):
                    p = sc.pass_now(RECS[k], OBS[pk], at)
                    self.assertIsNotNone(p, (key, r, at))
                    top = max(top, abs(p["top"] - high))
                    tca = max(tca, abs(p["tca"] - peak))
                    self.assertGreaterEqual(p["los"], sets - 0.6, (key, r, at))     # never before it has set
                    los = max(los, p["los"] - sets)
                    n += 1
                self.assertIsNone(sc.pass_now(RECS[k], OBS[pk], rise - 5), (key, r))
                self.assertIsNone(sc.pass_now(RECS[k], OBS[pk], sets + 5), (key, r))
        self.assertGreater(n, 700)
        self.assertLess(top, 0.01)          # degrees
        self.assertLess(tca, 3.0)           # the top is flat: its moment is looser than its height
        self.assertLessEqual(los, sc.STEP_S + 0.6)

    def test_doppler(self):
        self.assertEqual(sc.doppler(436795000, 0, False), 436795000)
        # A satellite coming closer (a negative range rate) is heard high and has to be sent to low
        self.assertAlmostEqual(sc.doppler(436795000, -7, False) - 436795000, 436795000 * 7 / 299792.458, delta=1)
        self.assertAlmostEqual(sc.doppler(145850000, -7, True) - 145850000, -145850000 * 7 / 299792.458, delta=1)
        self.assertLess(sc.doppler(436795000, 7, False), 436795000)

    def test_elements_that_dont_read(self):
        l1, l2 = REF["sats"]["iss"]
        for a, b in ((l1[:68] + ("1" if l1[68] == "0" else "0"), l2), (l1[1:], l2), (l2, l1), (None, l2),
                     (l1, l2[:52] + "  abc      " + l2[63:])):
            with self.assertRaises(ValueError):
                sc.tle(a, b)
        rec = RECS["iss"]
        self.assertEqual(rec["norad"], 25544)
        self.assertLess(abs(rec["epoch"] - REF["t0"]), 2 * 86400)     # a Unix time, in seconds

    def test_the_same_numbers_as_the_page(self):
        """sat.js and this are the same sums: where both run (node here), they agree to a micrometre"""
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("needs node")
        script = ("const SAT = require(process.argv[1]), ref = require(process.argv[2]), out = [];"
                  "for (const [k, [a, b]] of Object.entries(ref.sats)) { const r = SAT.tle(a, b);"
                  " for (const t of ref.times) { const p = SAT.sgp4(r, t); out.push(p ? [...p.r, ...p.v] : null); } }"
                  "console.log(JSON.stringify(out));")
        p = subprocess.run(["node", "-e", script, os.path.join(HERE, "..", "pi", "sat.js"),
                            os.path.join(HERE, "sat_ref.json")], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        theirs = json.loads(p.stdout)
        mine = [sc.sgp4(RECS[k], t) for k in REF["sats"] for t in REF["times"]]
        self.assertEqual(len(mine), len(theirs))
        for m, q in zip(mine, theirs):
            self.assertEqual(m is None, q is None)
            if m is not None:
                self.assertLess(math.dist(m[0], q[:3]), 1e-9)
                self.assertLess(math.dist(m[1], q[3:]), 1e-12)


if __name__ == "__main__":
    unittest.main()
