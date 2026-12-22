#!/usr/bin/env python3
# test_sat_js.py - the Satellites page's sums (pi/sat.js) against two independent references (tests/sat_ref.json says
# how they were made): its SGP4 against the reference implementation's positions and velocities for eight kinds of
# orbit, out to a week from the epoch and a day before it (a millimetre), a satellite that has come down, and a
# geostationary one left alone; where to point and how fast the range changes, and every pass over three places in two
# days (the rise and set to a second, the top to a hundredth of a degree), against Skyfield; Doppler's sign and size;
# the Sun's place at the solstices and equinoxes; the grid locator both ways; elements that don't read. Needs node;
# skipped without it.
#
#   python3 -m unittest discover -s tests

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.join(HERE, "..", "pi")

SCRIPT = r"""
const path = require("path"), dir = process.argv[process.argv.length - 2], refFile = process.argv[process.argv.length - 1];
const SAT = require(path.join(dir, "sat.js")), ref = require(refFile);
const out = { rv: { worstR: 0, worstV: 0, n: 0, nulls: 0, mismatch: 0 }, look: { az: 0, el: 0, km: 0, rate: 0, n: 0 },
  passes: { n: 0, missed: 0, extra: 0, t: 0, top: 0, tca: 0 } };
const recs = {}, obs = {};
for (const [k, [l1, l2]] of Object.entries(ref.sats)) recs[k] = SAT.tle(l1, l2);
out.errors = Object.entries(recs).filter(([, r]) => r.error).map(([k]) => k);
out.geo = { deep: recs.geo.deep, period: recs.geo.period, sgp4: SAT.sgp4(recs.geo, 10), passes: SAT.passes(recs.geo, SAT.observer(0, 80, 0), ref.t0 * 1000).length };
for (const [k, rows] of Object.entries(ref.rv)) rows.forEach((q, i) => {
  const p = SAT.sgp4(recs[k], ref.times[i]);
  if (!p || !q) { if (!!p !== !!q) out.rv.mismatch++; else out.rv.nulls++; return; }
  out.rv.worstR = Math.max(out.rv.worstR, Math.hypot(p.r[0] - q[0], p.r[1] - q[1], p.r[2] - q[2]));
  out.rv.worstV = Math.max(out.rv.worstV, Math.hypot(p.v[0] - q[3], p.v[1] - q[4], p.v[2] - q[5]));
  out.rv.n++;
});
for (const [k, p] of Object.entries(ref.places)) obs[k] = SAT.observer(p[0], p[1], p[2]);
for (const [k, pk, u, az, el, km, rate] of ref.look) {
  const l = SAT.look(recs[k], obs[pk], u * 1000);
  let daz = Math.abs(l.az - az); if (daz > 180) daz = 360 - daz;
  out.look.az = Math.max(out.look.az, daz * Math.cos(el * Math.PI / 180));
  out.look.el = Math.max(out.look.el, Math.abs(l.el - el)); out.look.km = Math.max(out.look.km, Math.abs(l.range - km));
  out.look.rate = Math.max(out.look.rate, Math.abs(l.rate - rate)); out.look.n++;
}
for (const [key, rows] of Object.entries(ref.passes)) {
  const [k, pk] = key.split("/");
  const mine = SAT.passes(recs[k], obs[pk], ref.t0 * 1000, { hours: 48, most: 100 }).filter(p => !p.up && p.los / 1000 <= ref.t0 + 2 * 86400 - 1);
  const theirs = rows.filter(r => r[0] >= ref.t0 + 1 && r[2] <= ref.t0 + 2 * 86400 - 1);
  for (const r of theirs) {
    const m = mine.find(p => Math.abs(p.tca / 1000 - r[1]) < 120);
    if (!m) { if (r[3] > 0.3) out.passes.missed++; continue; }
    m.seen = true; out.passes.n++;
    out.passes.t = Math.max(out.passes.t, Math.abs(m.aos / 1000 - r[0]), Math.abs(m.los / 1000 - r[2]));
    out.passes.tca = Math.max(out.passes.tca, Math.abs(m.tca / 1000 - r[1]));
    out.passes.top = Math.max(out.passes.top, Math.abs(m.max - r[3]));
    if (m.path.length !== 25 || m.path.some(q => !(q[1] >= 0 && q[1] <= m.max + 0.01)) || !(m.azAos >= 0 && m.azAos < 360)) out.passes.badPath = key;
  }
  out.passes.extra += mine.filter(p => !p.seen && p.max > 0.3).length;
}
// A pass under way: found with its real start, and marked
{ const r = ref.passes["iss/nz"].find(x => x[0] >= ref.t0 + 1), mid = (r[0] + r[2]) / 2 * 1000;
  const p = SAT.passes(recs.iss, obs.nz, mid, { hours: 1 })[0];
  out.under = { up: p.up, aos: Math.abs(p.aos / 1000 - r[0]), los: Math.abs(p.los / 1000 - r[2]) };
  out.minEl = SAT.passes(recs.iss, obs.nz, ref.t0 * 1000, { hours: 48, minEl: 30, most: 100 }).every(q => q.max >= 30);
  out.most = SAT.passes(recs.iss, obs.nz, ref.t0 * 1000, { hours: 48, most: 3 }).length; }
// Doppler: a satellite coming closer (a negative range rate) is heard high and has to be sent to low
out.doppler = { down: SAT.doppler(436795000, -7, false), up: SAT.doppler(145850000, -7, true), still: SAT.doppler(436795000, 0, false),
  away: SAT.doppler(436795000, 7, false) };
// The Sun: its declination at 2026's equinoxes and solstices (the unit vector's z is its sine)
const jd = (y, m, d, h) => Date.UTC(y, m - 1, d, h) / 86400000 + 2440587.5, dec = v => Math.asin(v[2]) * 180 / Math.PI;
out.sun = [dec(SAT.sun(jd(2026, 3, 20, 14.77))), dec(SAT.sun(jd(2026, 6, 21, 8.4))), dec(SAT.sun(jd(2026, 9, 23, 0.1))), dec(SAT.sun(jd(2026, 12, 21, 20.83)))];
out.lit = { noon: SAT.look(recs.iss, obs.nz, ref.t0 * 1000).lit !== undefined };
out.grid = [SAT.grid(-37.98, 176.71), SAT.grid(52.02, 5.01), SAT.grid(0, 0), SAT.fromGrid("RF82ia"), SAT.fromGrid("jo22"), SAT.fromGrid("nonsense"), SAT.fromGrid("RF82")];
out.compass = [SAT.compass(0), SAT.compass(359), SAT.compass(90), SAT.compass(202.5), SAT.compass(348)];
const [l1, l2] = ref.sats.iss;
out.bad = [SAT.tle(l1.slice(0, 68) + (l1[68] === "0" ? "1" : "0"), l2).error, SAT.tle(l1.slice(1), l2).error, SAT.tle(l2, l1).error,
  SAT.tle(l1, l2.slice(0, 52) + "  abc      " + l2.slice(63)).error, SAT.tle(undefined, l2).error];
out.epoch = recs.iss.epoch; out.norad = recs.iss.norad;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestSatJs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = subprocess.run(["node", "-e", SCRIPT, os.path.abspath(PI), os.path.join(HERE, "sat_ref.json")],
                           capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            raise AssertionError(p.stderr[-2000:])
        cls.o = json.loads(p.stdout)

    def test_the_model_matches_the_reference_implementation(self):
        o = self.o
        self.assertEqual(o["errors"], [])
        self.assertEqual(o["rv"]["n"], 63)
        self.assertEqual(o["rv"]["nulls"], 1)                   # the low orbit a week on: down in both
        self.assertEqual(o["rv"]["mismatch"], 0)
        self.assertLess(o["rv"]["worstR"], 1e-6)                # kilometres: a millimetre
        self.assertLess(o["rv"]["worstV"], 1e-9)

    def test_a_high_orbit_is_left_alone(self):
        g = self.o["geo"]
        self.assertTrue(g["deep"])
        self.assertAlmostEqual(g["period"], 1436.1, delta=0.5)
        self.assertIsNone(g["sgp4"])
        self.assertEqual(g["passes"], 0)

    def test_where_to_point(self):
        k = self.o["look"]
        self.assertEqual(k["n"], 60)
        self.assertLess(k["az"], 0.06)      # degrees on the sky
        self.assertLess(k["el"], 0.03)
        self.assertLess(k["km"], 1.0)
        self.assertLess(k["rate"], 0.01)    # km/s: 15 Hz at 435 MHz

    def test_the_passes(self):
        p = self.o["passes"]
        self.assertEqual((p["n"], p["missed"], p["extra"]), (186, 0, 0))
        self.assertLess(p["t"], 1.0)        # rise and set, seconds
        self.assertLess(p["tca"], 3.0)      # the top is flat: its moment is looser than its height
        self.assertLess(p["top"], 0.01)     # degrees
        self.assertNotIn("badPath", p)
        u = self.o["under"]
        self.assertTrue(u["up"])
        self.assertLess(u["aos"], 1.0)
        self.assertLess(u["los"], 1.0)
        self.assertTrue(self.o["minEl"])
        self.assertEqual(self.o["most"], 3)

    def test_doppler(self):
        d = self.o["doppler"]
        self.assertEqual(d["still"], 436795000)
        self.assertAlmostEqual(d["down"] - 436795000, 436795000 * 7 / 299792.458, delta=1)     # about +10.2 kHz
        self.assertAlmostEqual(d["up"] - 145850000, -145850000 * 7 / 299792.458, delta=1)      # about -3.4 kHz
        self.assertLess(d["away"], 436795000)

    def test_the_sun(self):
        s = self.o["sun"]
        self.assertAlmostEqual(s[0], 0.0, delta=0.06)
        self.assertAlmostEqual(s[1], 23.44, delta=0.02)
        self.assertAlmostEqual(s[2], 0.0, delta=0.06)
        self.assertAlmostEqual(s[3], -23.44, delta=0.02)
        self.assertTrue(self.o["lit"]["noon"])

    def test_the_grid_locator(self):
        g = self.o["grid"]
        self.assertEqual(g[:3], ["RF82ia", "JO22ma", "JJ00aa"])
        self.assertAlmostEqual(g[3]["lat"], -37.98, delta=0.03)
        self.assertAlmostEqual(g[3]["lon"], 176.71, delta=0.05)
        self.assertEqual((g[4]["lat"], g[4]["lon"]), (52.5, 5.0))
        self.assertIsNone(g[5])
        self.assertEqual((g[6]["lat"], g[6]["lon"]), (-37.5, 177.0))
        self.assertEqual(self.o["compass"], ["N", "N", "E", "SSW", "NNW"])

    def test_elements_that_dont_read(self):
        self.assertTrue(all(isinstance(e, str) and e for e in self.o["bad"]), self.o["bad"])
        self.assertEqual(self.o["norad"], 25544)
        self.assertEqual(self.o["epoch"], 1797854400000)        # 26355.5: 21 December 2026, 12:00 UTC


if __name__ == "__main__":
    unittest.main()
