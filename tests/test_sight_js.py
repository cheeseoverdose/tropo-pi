#!/usr/bin/env python3
# test_sight_js.py - the Sight page's arithmetic (pi/sight.js, lib): the camera's line from the phone's W3C angles
# (level, up, down, flat, any roll about the line itself, against a rotation built another way), an iPhone's alpha put
# on north by its compass heading, readings averaged across north, the camera's tilt in the phone found from one mark
# sighted upright and upside down and then taken out in both, and what the page shows. Needs node; skipped without
# it.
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
const path = require("path");
const L = require(path.join(process.argv[process.argv.length - 1], "sight.js")).lib;
const R = Math.PI / 180, out = {};
const mul = (a, b) => a.map((row, i) => b[0].map((_, j) => row.reduce((s, _, k) => s + a[i][k] * b[k][j], 0)));
const rx = t => [[1, 0, 0], [0, Math.cos(t * R), -Math.sin(t * R)], [0, Math.sin(t * R), Math.cos(t * R)]];
const ry = t => [[Math.cos(t * R), 0, Math.sin(t * R)], [0, 1, 0], [-Math.sin(t * R), 0, Math.cos(t * R)]];
const rz = t => [[Math.cos(t * R), -Math.sin(t * R), 0], [Math.sin(t * R), Math.cos(t * R), 0], [0, 0, 1]];
// The W3C angles of a rotation (cos beta not 0)
function euler(m) {
  const beta = Math.asin(m[2][1]) / R;
  return [Math.atan2(-m[0][1], m[1][1]) / R, beta, Math.atan2(-m[2][0], m[2][2]) / R];
}
// A phone pointing its back along a bearing (clockwise from north) and an elevation, rolled about that line
function pose(bearing, elev, roll) {
  // upright, facing north, then turned and tipped: about the vertical (counterclockwise is -bearing), about the
  // phone's x (up), and about its own line of sight (z)
  return mul(mul(mul(rz(-bearing), rx(90 + elev)), rz(roll || 0)), [[1, 0, 0], [0, 1, 0], [0, 0, 1]]);
}
out.north = L.camera(0, 90, 0);
out.east = L.camera(270, 90, 0);
out.up10 = L.camera(0, 100, 0);
out.down15 = L.camera(0, 75, 0);
out.flat = L.camera(0, 0, 0);
out.rolls = [];
for (const [b, e, r] of [[30, 5, 0], [30, 5, 20], [210, -12, -35], [123.4, 20, 90], [300, -40, 170], [5, 0.5, -90]]) {
  const [a, be, g] = euler(pose(b, e, r));
  const c = L.camera(a, be, g);
  out.rolls.push([b, e, r, c.bearing, c.angle]);
}
out.matrix = (() => {
  const m = L.matrix(37, 61, -23), w = mul(mul(rz(37), rx(61)), ry(-23));
  return Math.max(...m.flat().map((x, i) => Math.abs(x - w.flat()[i])));
})();
// An iPhone: its heading as measured (the turn about the vertical once the tilt is out the shortest way), back to
// alpha from north
out.ios = [];
for (const [a, b, g] of [[0, 90, 0], [40, 90, 15], [300, 60, -30], [123, 110, 25], [10, 20, 5]]) {
  const half = 2 * Math.atan2(Math.sin(b * R / 2) * Math.sin(g * R / 2), Math.cos(b * R / 2) * Math.cos(g * R / 2)) / R;
  const heading = L.wrap360(360 - (a + half));
  out.ios.push([a, L.iosAlpha(heading, b, g), heading, L.camera(L.iosAlpha(heading, b, g), b, g).bearing]);
}
// Across north: the mean is north, not south
const at = (brg, el) => [Math.sin(brg * R) * Math.cos(el * R), Math.cos(brg * R) * Math.cos(el * R), Math.sin(el * R)];
out.mean = L.meanVector([at(359.5, 2), at(0.5, 2), at(359.5, 2), at(0.5, 2)]);
out.empty = L.meanVector([]);
// The camera's tilt, 0.8 degrees toward the phone's top: a mark at 5 degrees up, bearing 40
const tilt = 0.8, mark = 5;
const up = euler(pose(40, mark - tilt, 0)), down = euler(pose(40, mark + tilt, 180));
const m1 = L.camera(...up).angle, m2 = L.camera(...down).angle;
out.flip = { m1, m2, tilt: L.tiltFromFlip(m1, m2),
  fixedUp: L.angles(L.sightVector(...up, tilt)), fixedDown: L.angles(L.sightVector(...down, tilt)),
  topUp: Math.sin(up[1] * R), topDown: Math.sin(down[1] * R) };
out.fmt = [L.fmtBearing(7.04), L.fmtBearing(359.97), L.fmtBearing(87.66), L.fmtAngle(12.44), L.fmtAngle(-3.06),
  L.fmtAngle(0.02)];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestSight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = subprocess.run(["node", "-e", SCRIPT, PI], capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise RuntimeError(p.stderr)
        cls.o = json.loads(p.stdout)

    def near(self, a, b, d=1e-6):
        self.assertLess(abs(a - b), d, (a, b))

    def bearing_near(self, a, b, d=1e-6):
        self.assertLess(abs((a - b + 180) % 360 - 180), d, (a, b))

    def test_level_up_down(self):
        o = self.o
        self.bearing_near(o["north"]["bearing"], 0)
        self.near(o["north"]["angle"], 0)
        self.bearing_near(o["east"]["bearing"], 90)     # alpha counts counterclockwise: 270 is east
        self.near(o["up10"]["angle"], 10)
        self.near(o["down15"]["angle"], -15)
        self.near(o["flat"]["angle"], -90)              # flat on its back, the camera looks at the ground
        self.assertLess(o["flat"]["level"], 1e-9)

    def test_any_roll(self):
        # The line of sight's bearing and angle don't change as the phone turns about it, landscape or upside down
        for b, e, r, cb, ce in self.o["rolls"]:
            with self.subTest(bearing=b, elevation=e, roll=r):
                self.bearing_near(cb, b, 1e-6)
                self.near(ce, e, 1e-6)

    def test_matrix(self):
        self.assertLess(self.o["matrix"], 1e-12)        # Rz(alpha) Rx(beta) Ry(gamma), as the W3C has it

    def test_iphone(self):
        for a, back, heading, cam in self.o["ios"]:
            with self.subTest(alpha=a):
                self.bearing_near(back, a, 1e-6)
        a, back, heading, cam = self.o["ios"][0]        # upright: the heading is where the camera looks
        self.bearing_near(cam, heading, 1e-6)
        a, back, heading, cam = self.o["ios"][1]        # upright and turned about the vertical too: the same
        self.bearing_near(cam, heading, 1e-6)

    def test_mean_across_north(self):
        m = self.o["mean"]
        self.bearing_near(m["bearing"], 0, 1e-6)
        self.near(m["angle"], 2, 1e-3)                  # (the mean of two lines lies a hair above them)
        self.assertLess(abs(m["spread"] - 0.4996), 0.01)
        self.assertEqual(m["n"], 4)
        self.assertIsNone(self.o["empty"])

    def test_tilt_calibration(self):
        f = self.o["flip"]
        self.near(f["m1"], 4.2, 1e-6)                   # upright, the back of the phone reads low by the tilt
        self.near(f["m2"], 5.8, 1e-6)                   # upside down, high by it
        self.near(f["tilt"], 0.8, 1e-9)
        self.near(f["fixedUp"]["angle"], 5, 1e-6)       # with it taken out, the mark either way up
        self.near(f["fixedDown"]["angle"], 5, 1e-6)
        self.bearing_near(f["fixedUp"]["bearing"], 40, 1e-6)
        self.bearing_near(f["fixedDown"]["bearing"], 40, 1e-6)
        self.assertGreater(f["topUp"], 0.7)             # which way up the page tells by
        self.assertLess(f["topDown"], -0.7)

    def test_format(self):
        self.assertEqual(self.o["fmt"], ["007.0\u00b0", "000.0\u00b0", "087.7\u00b0", "+12.4\u00b0", "\u22123.1\u00b0",
                                         "0.0\u00b0"])


if __name__ == "__main__":
    unittest.main()
