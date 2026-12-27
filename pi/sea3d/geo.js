"use strict";
// geo.js - where things are on the 3D sea floor (index.html) and how high the water is. Positions are WGS84 (what a GPS
// gives) and UTM zone 60 south (the ship survey's own grid), in metres.
const Geo = (() => {
  const a = 6378137,
    f = 1 / 298.257223563,
    k0 = 0.9996,
    E0 = 5e5,
    N0 = 1e7,
    L0 = (177 * Math.PI) / 180,
    R = Math.PI / 180;
  const n = f / (2 - f),
    n2 = n * n,
    n3 = n2 * n,
    n4 = n3 * n,
    A = (a / (1 + n)) * (1 + n2 / 4 + n4 / 64),
    e = Math.sqrt(f * (2 - f));
  const al = [
    n / 2 - (2 * n2) / 3 + (5 * n3) / 16 + (41 * n4) / 180,
    (13 * n2) / 48 - (3 * n3) / 5 + (557 * n4) / 1440,
    (61 * n3) / 240 - (103 * n4) / 140,
    (49561 * n4) / 161280
  ];
  const be = [
    n / 2 - (2 * n2) / 3 + (37 * n3) / 96 - n4 / 360,
    n2 / 48 + n3 / 15 - (437 * n4) / 1440,
    (17 * n3) / 480 - (37 * n4) / 840,
    (4397 * n4) / 161280
  ];
  return {
    // a GPS position to the survey's grid (Krüger's series: good to a millimetre here)
    toXY(lat, lon) {
      const s = Math.sin(lat * R),
        l = lon * R - L0,
        t = Math.sinh(Math.atanh(s) - e * Math.atanh(e * s));
      const xi = Math.atan2(t, Math.cos(l)),
        et = Math.asinh(Math.sin(l) / Math.hypot(t, Math.cos(l)));
      let x = et,
        y = xi;
      for (let j = 0; j < 4; j++) {
        const q = 2 * (j + 1);
        x += al[j] * Math.cos(q * xi) * Math.sinh(q * et);
        y += al[j] * Math.sin(q * xi) * Math.cosh(q * et);
      }
      return [E0 + k0 * A * x, N0 + k0 * A * y];
    },
    toLL(x, y) {
      const xi = (y - N0) / (k0 * A),
        et = (x - E0) / (k0 * A);
      let u = xi,
        v = et;
      for (let j = 0; j < 4; j++) {
        const q = 2 * (j + 1);
        u -= be[j] * Math.sin(q * xi) * Math.cosh(q * et);
        v -= be[j] * Math.cos(q * xi) * Math.sinh(q * et);
      }
      const t0 = Math.sin(u) / Math.hypot(Math.sinh(v), Math.cos(u));
      let t = t0;
      for (let i = 0; i < 5; i++) {
        const s = Math.sinh(e * Math.atanh((e * t) / Math.hypot(1, t))),
          ti = t * Math.hypot(1, s) - s * Math.hypot(1, t);
        t += (((t0 - ti) / Math.hypot(1, ti)) * (1 + (1 - e * e) * t * t)) / ((1 - e * e) * Math.hypot(1, t));
      }
      return [Math.atan(t) / R, (L0 + Math.atan2(Math.sinh(v), Math.cos(u))) / R];
    },
    // How far the grid's north is east of true north, in radians: a true bearing less this is the grid's
    lean(lat, lon) {
      return Math.atan(Math.tan(lon * R - L0) * Math.sin(lat * R));
    },
    // degrees and decimal minutes, as on a chart plotter
    text(x, y) {
      const ll = this.toLL(x, y),
        one = (v, p, m) => {
          const s = Math.round(Math.abs(v) * 60000), // thousandths of a minute
            d = Math.floor(s / 60000);
          return d + "°" + ((s - d * 60000) / 1000).toFixed(3).padStart(6, "0") + "′" + (v < 0 ? m : p);
        };
      return one(ll[0], "N", "S") + "  " + one(ll[1], "E", "W");
    }
  };
})();

// The height of the sea above chart datum on any day: Tauranga's tide as the sum of its waves (tides.json: its tidal
// constants, worked back out of LINZ's own table for 2027), moved to the open coast as LINZ says to. At Moturiki
// Island, the nearest place to Mayor Island that LINZ gives a correction for, high water is 23 minutes earlier and low
// water 17, and a tide is 1.18 times as far from the mean level. Against LINZ's tables for 2027 and June 2028 the highs
// and lows come within 3 minutes and 9 cm, 5 cm of which is the table's own rounding (tests/test_sea3d_js.py).
const Tide = (() => {
  const HIGH = -23 * 60000, LOW = -17 * 60000, RATIO = 1.18, MEAN = 1.1, TAURANGA = 1.13;
  const R = Math.PI / 180, DAY = 86400000, HOUR = 3600000, STEP_MS = 10 * 60000;
  // How the moon's node, once round in 18.6 years, swells each kind of wave and holds it back: 1 and its share of the
  // node's cosine, and degrees of its sine
  const NODE = {
    "-": [1, 0, 0], MM: [1, -0.13, 0], MF: [1.043, 0.414, -23.7], O1: [1.009, 0.187, 10.8], K1: [1.006, 0.115, -8.9],
    M2: [1, -0.037, -2.1], K2: [1.024, 0.286, -17.7], J1: [1.013, 0.198, -12.9], OO1: [1.122, 0.636, -36.7]
  };
  // Degrees a day of the sun's hour, the moon, the sun, and the nearest points of the moon's path and the sun's
  const RATE = [360, 13.17639648, 0.98564736, 0.11140353, 0.00004708];
  let known = null, rows = [];

  // What the waves come to about a time: [{p: its angle then (radians), w: radians a ms, a, b: its cosine and sine}]
  function waves(ms) {
    const d = ms / DAY + 2440587.5 - 2451545; // days from noon on 1 January 2000
    const moon = 218.3164477 + RATE[1] * d, sun = 280.4664567 + RATE[2] * d, near = 83.3532465 + RATE[3] * d;
    const node = (125.0445479 - 0.05295377 * d) * R, p1 = 282.93768 + RATE[4] * d, hour = 360 * ((d + 0.5) % 1);
    return known.waves.map(([, l, s, h, p, q, rule, a, b]) => {
      let f = 1, u = 0;
      for (const k of rule.split(" ")) {
        // (half of M2's, for the third-day wave)
        if (k === "M2/2") {
          f *= Math.sqrt(1 - 0.037 * Math.cos(node));
          u -= 1.05 * Math.sin(node);
          continue;
        }
        const n = NODE[k];
        f *= n[0] + n[1] * Math.cos(node);
        u += n[2] * Math.sin(node);
      }
      const angle = l * (hour + sun - moon) + s * moon + h * sun + p * near + q * p1 + u;
      const speed = l * (RATE[0] + RATE[2] - RATE[1]) + s * RATE[1] + h * RATE[2] + p * RATE[3] + q * RATE[4];
      return { p: (angle % 360) * R, w: (speed * R) / DAY, a: a * f, b: b * f };
    });
  }
  // The highs and lows at Tauranga from one time to another: [{t, h, high}]
  function turns(from, to) {
    const mid = (from + to) / 2, all = waves(mid), out = [];
    const sum = (t, one) => all.reduce((v, k) => v + one(k, k.p + k.w * (t - mid)), 0);
    const height = t => known.mean + sum(t, (k, q) => k.a * Math.cos(q) + k.b * Math.sin(q));
    const slope = t => sum(t, (k, q) => k.w * (k.b * Math.cos(q) - k.a * Math.sin(q)));
    let was = slope(from);
    for (let t = from + STEP_MS; t <= to; t += STEP_MS) {
      const now = slope(t);
      if (was * now < 0 || was === 0) {
        let a = t - STEP_MS, b = t;
        for (let i = 0; i < 14; i++) {
          const m = (a + b) / 2;
          if (slope(m) * was > 0) a = m;
          else b = m;
        }
        out.push({ t: (a + b) / 2, h: height((a + b) / 2), high: was > 0 });
      }
      was = now;
    }
    return out;
  }
  return {
    MEAN,
    turns,
    // tides.json: {mean, waves: [[its name, how it goes with the moon's day, the moon, the sun and their nearest
    // points, the node's rule, its cosine and sine in metres], ...]}
    load(t) {
      known = t && t.waves && t.waves.length ? t : null;
      rows = [];
    },
    // {h: metres above chart datum, known: false where there are no constants (then the mean level), next: the next
    // high or low {t, h, high}, after: the one after it, rising}
    at(ms) {
      if (!known || !Number.isFinite(ms)) return { h: MEAN, known: false };
      if (rows.length < 4 || ms < rows[0].t || ms >= rows[rows.length - 3].t) {
        rows = turns(ms - 20 * HOUR, ms + 52 * HOUR).map(q => (
          { t: q.t + (q.high ? HIGH : LOW), h: MEAN + RATIO * (q.h - TAURANGA), high: q.high }));
      }
      for (let i = 1; i < rows.length - 1; i++) {
        const a = rows[i - 1], b = rows[i];
        if (ms >= a.t && ms < b.t) {
          const h = a.h + ((b.h - a.h) * (1 - Math.cos((Math.PI * (ms - a.t)) / (b.t - a.t)))) / 2;
          return { h, known: true, next: b, after: rows[i + 1], rising: b.high };
        }
      }
      return { h: MEAN, known: false };
    }
  };
})();

if (typeof module !== "undefined") module.exports = { Geo, Tide }; // the tests
