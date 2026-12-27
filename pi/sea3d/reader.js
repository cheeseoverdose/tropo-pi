// reader.js - reads the 3D sea floor's squares (terrain.js asks), away from the page's own work so a finger never waits
// for one: run as a worker, two of them. A square's file is a grey PNG three squares high: the high bytes of its
// heights, their low bytes, then what each cell is. A height is kept as what is left when it's guessed from the three
// beside it. What the picture needs of a square is worked out here once, not for every dot of every picture: its depths
// evened out for the lines, which way each cell leans for the light, and how few triangles each part can do with. An old
// browser, whose worker can't unpack a PNG, has the page load this as a script and read them itself.
"use strict";
const SquareReader = (() => {
  const CELLS = 512, EDGE = 6, S = CELLS + 1 + 2 * EDGE, NONE = 65535; // as in terrain.js

  // A grey PNG's bytes, S wide and three times as high
  async function bytes(buf) {
    const v = new DataView(buf), u = new Uint8Array(buf), parts = [];
    let i = 8, w = 0, h = 0;
    while (i + 8 <= u.length) {
      const n = v.getUint32(i), t = v.getUint32(i + 4);
      if (t === 0x49484452) { // IHDR
        w = v.getUint32(i + 8);
        h = v.getUint32(i + 12);
        if (u[i + 16] !== 8 || u[i + 17] !== 0) throw new Error("not the kind of picture expected");
      }
      if (t === 0x49444154) parts.push(u.subarray(i + 8, i + 8 + n)); // IDAT
      i += 12 + n;
    }
    if (w !== S || h !== 3 * S) throw new Error("not the size expected");
    const packed = new Blob(parts).stream().pipeThrough(new DecompressionStream("deflate"));
    const raw = new Uint8Array(await new Response(packed).arrayBuffer());
    if (raw.length !== h * (w + 1)) throw new Error("not all there");
    const out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) {
      const f = raw[y * (w + 1)], a = y * (w + 1) + 1, o = y * w, up = o - w;
      if (f === 0) { out.set(raw.subarray(a, a + w), o); continue; }
      for (let x = 0; x < w; x++) {
        const l = x ? out[o + x - 1] : 0, t = y ? out[up + x] : 0, c = x && y ? out[up + x - 1] : 0;
        let p = 0;
        if (f === 1) p = l;
        else if (f === 2) p = t;
        else if (f === 3) p = (l + t) >> 1;
        else {
          const q = l + t - c, d = Math.abs(q - l), e = Math.abs(q - t), g = Math.abs(q - c);
          p = d <= e && d <= g ? l : e <= g ? t : c;
        }
        out[o + x] = raw[a + x] + p;
      }
    }
    return out;
  }

  // The heights the lines are drawn through: the survey's noise taken off (a mean over about six cells each way), but
  // none moved by more than the survey itself may be out: 0.1 m in the shallows and 0.2 m deeper down, and more only
  // where a cell stands for a big piece of ground. An estimate (kinds 6 and 11) and ships' sonar on a coarse grid (10) may be out by
  // a hundredth of the depth and more, and their noise makes a tangle of the lines: they may move by that much
  function even(h, k, level, step, zero) {
    const n = S * S, lim = [0, 0, 0.2, 0.35, 0.6, 1, 2, 4, 8, 16, 32, 64][level];
    const a = new Float32Array(n), w = new Float32Array(n), b = new Float32Array(n), v = new Float32Array(n);
    for (let i = 0; i < n; i++) if (h[i] !== NONE) { a[i] = h[i]; w[i] = 1; }
    // five cells in a row added up, along each row or down each column
    const pass = (src, out, jump, line) => {
      for (let q = 0; q < S; q++) {
        const o = q * line;
        let t = 0;
        for (let i = 0; i <= 2; i++) t += src[o + i * jump];
        for (let i = 0; i < S; i++) {
          out[o + i * jump] = t;
          if (i + 3 < S) t += src[o + (i + 3) * jump];
          if (i >= 2) t -= src[o + (i - 2) * jump];
        }
      }
    };
    const round = () => { pass(a, b, 1, S); pass(b, a, S, 1); pass(w, v, 1, S); pass(v, w, S, 1); };
    for (let r = 0; r < 3; r++) round();
    // (the shipping lane's old sonar, kind 254, is good to a metre and a half in the shallows and rougher the deeper it is: past 100 m down it is
    // evened over twice as far, all the way by 300 m)
    let near = null;
    if (k.includes(254)) {
      near = new Float32Array(n);
      for (let i = 0; i < n; i++) near[i] = a[i] / w[i];
      for (let r = 0; r < 7; r++) round();
    }
    const out = new Uint16Array(n);
    for (let i = 0; i < n; i++) {
      const d = h[i];
      // (the plain map's land and sea, kinds 251 and 252, have no lines on them, and their shore is where the two meet:
      // they stay as they are, and so does land that is only a rough shape, from squares of 128 m on)
      if (d === NONE || k[i] === 252 || k[i] === 251 || level > 6 && k[i] === 9) { out[i] = d; continue; }
      const deep = zero - d * step, rough = k[i] === 6 || k[i] === 10 || k[i] === 11 ? 0.5 + Math.max(0, deep) * 0.01 : k[i] === 254 ? 0.2 + Math.max(0, deep) * 0.008 : 0;
      const most = Math.max(rough, lim || Math.min(0.2, 0.1 + Math.max(0, deep - 30) * 0.0015));
      const t = near ? k[i] === 254 ? Math.min(1, Math.max(0, (deep - 100) / 200)) : 0 : 1;
      const m = (near ? near[i] * (1 - t) + a[i] / w[i] * t : a[i] / w[i]) - d, q = most / step;
      out[i] = Math.round(d + (m > q ? q : m < -q ? -q : m));
    }
    return out;
  }

  // What the light needs of each cell, as four bytes the graphics chip can run together between cells: how it leans to
  // the east and the north (a slope s as s / (1 + |s|)), how it stands up from what is round it, and the height of the
  // bush on it (a fifth of a metre a step)
  function leans(h, k, level, step) {
    const out = new Uint8Array(4 * S * S), cell = 1 << level, u = step / cell, turn = v => 128 + 127 * v;
    out.fill(128);
    for (let y = 0; y < S; y++) {
      const n = y ? -S : 0, s = y < S - 1 ? S : 0;
      for (let x = 0, i = y * S; x < S; x++, i++) {
        out[4 * i + 3] = k[i] >= 16 && k[i] < 251 ? k[i] - 16 : 0;
        const c = h[i];
        if (c === NONE) continue;
        const w = x ? -1 : 0, e = x < S - 1 ? 1 : 0, at = j => h[j] === NONE ? c : h[j];
        const nw = at(i + n + w), nn = at(i + n), ne = at(i + n + e), ww = at(i + w), ee = at(i + e);
        const sw = at(i + s + w), ss = at(i + s), se = at(i + s + e);
        // half of it from the cells beside it, half with those at the corners as well: crisp, with the noise held down
        const a = (0.55 * (ee - ww) / 2 + 0.45 * (ne - nw + 4 * (ee - ww) + se - sw) / 12) * u;
        const b = (0.55 * (nn - ss) / 2 + 0.45 * (nw - sw + 4 * (nn - ss) + ne - se) / 12) * u;
        const up = (4 * (4 * c - ww - ee - nn - ss) + 2 * (nn + ss + ee + ww) - 2 * (nw + ne + sw + se)) / 6 * u / 0.9;
        out[4 * i] = turn(a / (1 + Math.abs(a)));
        out[4 * i + 1] = turn(b / (1 + Math.abs(b)));
        out[4 * i + 2] = turn(up > 1 ? 1 : up < -1 ? -1 : up);
      }
    }
    return out;
  }

  // For each sixteenth of a square: its lowest and highest, whether it has holes, and how far (in heights) a mesh of 64,
  // 32, 16 and 8 to a side strays from it, so that each is drawn with no more triangles than it shows (view.js)
  // (plain: which have any of the plain map's cells, and so go with those that have holes: view.js)
  function parts(h, v, k) {
    const mm = new Uint16Array(32), holes = new Uint8Array(16), off = new Float32Array(64), side = CELLS / 4;
    for (let q = 0; q < 16; q++) {
      const x0 = EDGE + (q & 3) * side, y0 = EDGE + (q >> 2) * side;
      let lo = NONE, hi = 0;
      for (let y = y0; y <= y0 + side; y++) {
        for (let i = y * S + x0, e = i + side; i <= e; i++) {
          const d = h[i];
          if (d === NONE || k[i] === 252 || k[i] === 251) holes[q] = 1;
          if (d === NONE) continue;
          if (d < lo) lo = d;
          if (d > hi) hi = d;
        }
      }
      mm[2 * q] = lo;
      mm[2 * q + 1] = hi;
      if (lo > hi) continue;
      for (let r = 0; r < 4; r++) {
        const jump = 2 << r, n = side / jump, half = Math.min(jump >> 1, EDGE), m = new Float32Array((n + 1) ** 2);
        // its corners as the mesh has them: the mean of the cells round each (view.js, the ground's own program)
        for (let y = 0; y <= n; y++) {
          for (let x = 0; x <= n; x++) {
            const o = (y0 + y * jump) * S + x0 + x * jump;
            let a = 0, w = 0;
            for (let j = -1; j <= 1; j++) {
              for (let i = -1; i <= 1; i++) {
                const d = v[o + (j * S + i) * half];
                if (d === NONE) continue;
                const g = (2 - Math.abs(i)) * (2 - Math.abs(j));
                a += d * g;
                w += g;
              }
            }
            m[y * (n + 1) + x] = w ? a / w : lo;
          }
        }
        let sum = 0, num = 0;
        for (let y = 0; y < side; y += 3) {
          for (let x = 0; x < side; x += 3) {
            const d = v[(y0 + y) * S + x0 + x];
            if (d === NONE) continue;
            const i = Math.floor(x / jump), j = Math.floor(y / jump), a = x / jump - i, b = y / jump - j;
            const o = j * (n + 1) + i;
            const g = (m[o] * (1 - a) + m[o + 1] * a) * (1 - b) + (m[o + n + 1] * (1 - a) + m[o + n + 2] * a) * b - d;
            sum += g * g;
            num++;
          }
        }
        off[4 * q + r] = num ? 2.5 * Math.sqrt(sum / num) : 0;
      }
    }
    return { mm, holes, off };
  }

  // From the bytes: {h: the heights, k: what each cell is, even, lean, mm, holes, off}
  function heights(p, level, step, zero) {
    const n = S * S, h = new Uint16Array(n), k = p.slice(2 * n);
    for (let y = 0, i = 0; y < S; y++) {
      for (let x = 0, run = 0; x < S; x++, i++) {
        const z = p[i] << 8 | p[n + i];
        run += z & 1 ? -((z + 1) >> 1) : z >> 1;
        h[i] = (y ? h[i - S] : 0) + run;
      }
    }
    const v = even(h, k, level, step, zero);
    return { h, k, even: v, lean: leans(h, k, level, step), ...parts(h, v, k) };
  }
  return { bytes, heights };
})();

if (typeof document === "undefined" && typeof postMessage === "function") {
  onmessage = async e => {
    const { id, buf, level, step, zero } = e.data;
    try {
      const r = SquareReader.heights(await SquareReader.bytes(buf), level, step, zero);
      postMessage({ id, r }, Object.values(r).map(a => a.buffer));
    } catch (x) {
      postMessage({ id, bad: String(x) });
    }
  };
}
if (typeof module !== "undefined") module.exports = SquareReader; // the tests
