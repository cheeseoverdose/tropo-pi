// labels.js - the names and numbers over the 3D sea floor (index.html), on a canvas of their own above the picture:
// names on a stalk over their place, spot depths on the sea floor, the most important first where there isn't room for
// all, none under a button or on another, none for a place behind a hill.
//
// To keep up with a finger, each is written once, into a sheet that is copied from after that; and while the map moves,
// which of them show is worked out a few times a second, and those that do only move with their places in between.
"use strict";
const FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

// Text written once, white or coloured with a dark edge: get() says where on which sheet it is
class Sheets {
  constructor(d) {
    this.d = d; // the screen's dots to a point
    this.side = 1024;
    this.sheets = [];
    this.at = new Map();
    this.pen = document.createElement("canvas").getContext("2d");
  }
  wide(text, size, weight) {
    this.pen.font = `${weight} ${size}px ${FONT}`;
    return this.pen.measureText(text).width;
  }
  // parts: [{text, size, weight, colour, x: from the left, y: its foot, from the top}], w x h points in all.
  // -> {c: the sheet, x, y, w, h: in its dots}
  get(key, parts, w, h) {
    let s = this.at.get(key);
    if (s) return s;
    const d = this.d, a = Math.ceil(w * d), b = Math.ceil(h * d);
    let q = this.sheets[this.sheets.length - 1];
    if (q && q.x + a > this.side) {
      q.x = 0;
      q.y += q.tall;
      q.tall = 0;
    }
    if (!q || q.y + b > this.side) {
      const c = document.createElement("canvas");
      c.width = c.height = this.side;
      q = { c, pen: c.getContext("2d"), x: 0, y: 0, tall: 0 };
      this.sheets.push(q);
    }
    const p = q.pen;
    p.setTransform(d, 0, 0, d, q.x, q.y);
    p.lineJoin = "round";
    p.lineWidth = 3.6;
    p.strokeStyle = PAL.ink2.edge;
    for (const ink of [false, true]) {
      for (const t of parts) {
        p.font = `${t.weight} ${t.size}px ${FONT}`;
        p.fillStyle = t.colour;
        if (ink) p.fillText(t.text, t.x, t.y);
        else p.strokeText(t.text, t.x, t.y);
      }
    }
    s = { c: q.c, x: q.x, y: q.y, w: a, h: b };
    this.at.set(key, s);
    q.x += a;
    q.tall = Math.max(q.tall, b);
    return s;
  }
}

class Labels {
  // How each kind of name looks: its colour, size and weight. i an island, w water, a a point, h a hill, l a lake,
  // r a reef, s a small thing, x no fishing, p a pinnacle
  static LOOK = { i: ["text", 15, 600], w: ["water", 14, 500], a: ["text", 13, 500], h: ["text", 13, 500],
    l: ["water", 13, 500], r: ["text", 14, 700], s: ["small", 12, 400], x: ["closed", 14, 700],
    p: ["text", 13, 700], t: ["text", 13, 600] };
  // How far off each rank of them still shows, metres (a name can have its own: far)
  static NEAR = [40000, 9000, 6500, 2600];

  constructor(canvas, view) {
    this.cv = canvas;
    this.v = view;
    this.pen = canvas.getContext("2d");
    this.names = []; // {name, second, x, y, kind, rank, main: the island's own, known, stands}
    this.spots = []; // {x, y, d, rank}, in order of rank
    this.pins = []; // your own points: {id, name, kind, x, y, open: its card shows}
    this.mark = null; // draws a pin: (pen, x, y, kind, open) (places.js)
    this.shown = []; // the names and pins on the screen: {n, p: where its place is, x, y: where a tap on it lands}
    this.laid = [];
    this.when = 0;
    this.most = 150; // spot depths at once
  }
  size(w, h, d) {
    this.w = w;
    this.h = h;
    const a = Math.round(w * d), b = Math.round(h * d);
    if (this.cv.width !== a) this.cv.width = a;
    if (this.cv.height !== b) this.cv.height = b;
    if (!this.ink || this.ink.d !== d) this.ink = new Sheets(d);
    this.when = 0;
  }
  // A place's height, as well as it's known so far
  height(n) {
    const v = this.v;
    if (n.sure && !v.missing && n.g !== undefined) return n.g;
    const r = v.land.at(n.x + SCENE.cx, n.y + SCENE.cy);
    n.g = r ? r.h : SCENE.open ? 0 : null; // (over sea nobody has sounded, a name sits on the water)
    n.sure = !!r && r.cell <= 4;
    return n.g;
  }
  // Other colours (shaders.js: setColours): everything written so far is written again
  recolour() {
    if (this.ink) this.ink = new Sheets(this.ink.d);
    this.plus = null;
    this.when = 0;
  }
  // Some ground has come: the heights are looked up again
  stale() {
    for (const n of [...this.names, ...this.pins]) n.sure = false;
    this.when = 0;
  }
  // Every picture: names, spots: whether they show; taken: the boxes nothing may be written on, [x0, y0, x1, y1], asked
  // for only when it matters; moving: the map is on the move
  draw({ names, spots, taken, moving }) {
    const now = performance.now(), pen = this.pen, v = this.v, Z = v.stretch, d = this.ink.d;
    if (!moving || now - this.when > 130) {
      this.lay(names, spots, taken());
      this.when = now;
    }
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.clearRect(0, 0, this.cv.width, this.cv.height);
    this.shown = [];
    const snap = q => moving ? q : Math.round(q); // sharp once it's still
    for (const q of this.laid) {
      const p = v.project(q.x, q.y, q.g * Z);
      if (p[2] <= 0) continue;
      if (q.stalk) {
        const from = [(p[0] + q.foot) * d, (p[1] - q.up + 2) * d];
        for (const [wide, colour] of [[3, PAL.ink2.stalk[0]], [1.2, PAL.ink2.stalk[1]]]) {
          pen.lineWidth = wide * d;
          pen.strokeStyle = colour;
          pen.beginPath();
          pen.moveTo(...from);
          pen.lineTo(p[0] * d, p[1] * d);
          pen.stroke();
        }
      }
      if (q.pin) {
        pen.fillStyle = PAL.ink2.dot;
        pen.beginPath();
        pen.arc(p[0] * d, p[1] * d, 2.2 * d, 0, 7);
        pen.fill();
      }
      const s = q.s;
      pen.drawImage(s.c, s.x, s.y, s.w, s.h, snap((p[0] + q.dx) * d), snap((p[1] + q.dy) * d), s.w, s.h);
      if (q.n) this.shown.push({ n: q.n, p, x: p[0] + q.dx + s.w / d / 2, y: p[1] - (q.pin ? q.up : q.up / 2) });
    }
  }
  // Which of them show, and where each sits by its place
  lay(names, spots, boxes) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, out = this.laid = [];
    const free = (a, b, c, d) => {
      for (const q of boxes) if (a < q[2] && c > q[0] && b < q[3] && d > q[1]) return false;
      boxes.push([a, b, c, d]);
      return true;
    };
    const mine = this.layPins(boxes, free), seen = [];
    if (names) {
      for (const n of this.names) {
        if (n.shown && !n.shown()) continue;
        const g = this.height(n);
        if (g === null) continue;
        const p = v.project(n.x, n.y, g * Z);
        if (n.main && p[2] < 3800) continue;
        if (n.far && v.cam.dist < 6000) continue; // (the towns of the rough map round it: only from far enough off to see them)
        if (p[2] <= 0 || p[2] > (n.far || Labels.NEAR[n.rank])) continue;
        if (p[0] < -40 || p[0] > W + 40 || p[1] < -10 || p[1] > H + 40) continue;
        seen.push([n, p, g]);
      }
    }
    seen.sort((a, b) => a[0].rank - b[0].rank || (b[0].known || 0) - (a[0].known || 0) ||
      (b[0].stands || 0) - (a[0].stands || 0) || a[1][2] - b[1][2]);
    for (const [n, p, g] of seen) {
      if (n.kind === "+") { // a rock: a cross on it
        if (!v.seen(n.x, n.y, g * Z + 2)) continue;
        out.push({ x: n.x, y: n.y, g, s: this.cross(), dx: -7, dy: -7, up: 0, n: null });
        continue;
      }
      const [hue, small, weight] = Labels.LOOK[n.kind] || Labels.LOOK.a, big = n.kind === "i" && n.rank === 0, colour = PAL.ink2[hue];
      const size = big ? 18 : small, size2 = n.kind === "p" ? 13.5 : 12.5, weight2 = n.kind === "p" ? 600 : 400;
      const flat = n.kind === "w" || n.kind === "x", up = flat ? 0 : big ? 34 : 17;
      if (!n.wide) {
        n.wide1 = this.ink.wide(n.name, size, weight);
        n.wide2 = n.second ? this.ink.wide(n.second, size2, weight2) : 0;
        n.wide = Math.max(n.wide1, n.wide2);
      }
      const wide = n.wide, tall = size + (n.second ? 15 : 0), y = p[1] - up;
      if (y - tall < 2 || p[0] < -20 || p[0] > W + 20) continue;
      if (!n.main && !v.seen(n.x, n.y, g * Z + 3)) continue;
      // straight above it, or to one side if something is in the way; all of it on the screen
      let x = null;
      for (const side of flat ? [0] : [0, -wide * 0.55 - 6, wide * 0.55 + 6]) {
        const to = p[0] + side, q = Math.max(wide / 2 + 5, Math.min(W - wide / 2 - 5, to));
        if (Math.abs(q - to) >= (up ? wide / 2 : 40)) continue;
        if (!free(q - wide / 2 - 4, y - tall - 2, q + wide / 2 + 4, y + 3)) continue;
        x = q;
        break;
      }
      if (x === null) continue;
      const w = wide + 8, h = tall + 10, foot = n.second ? h - 19 : h - 5;
      const parts = [{ text: n.name, size, weight, colour, x: (w - n.wide1) / 2, y: foot }];
      const two = { text: n.second, size: size2, weight: weight2, colour, x: (w - n.wide2) / 2, y: h - 5 };
      if (n.second) parts.push(two);
      const s = this.ink.get(n.kind + n.rank + n.name + "/" + (n.second || ""), parts, w, h);
      const bend = Math.max(-wide / 2, Math.min(wide / 2, x - p[0])) * 0.5;
      out.push({ x: n.x, y: n.y, g, s, dx: x - p[0] - w / 2, dy: -up - 1 - (h - 5), up, stalk: up > 0, foot: bend, n });
    }
    if (spots) this.laySpots(free, out);
    out.push(...mine);
  }
  // Your own points: all their pins, on stalks, the names of those there's room for; over everything else, and kept
  // clear of by it
  layPins(boxes, free) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, R = 10, UP = 27, out = [], here = [];
    for (const n of this.pins) {
      const g = this.height(n) || 0, p = v.project(n.x, n.y, g * Z);
      if (p[2] <= 0 || p[0] < -30 || p[0] > W + 30 || p[1] < -10 || p[1] > H + UP + 20) continue;
      if (n.open || v.seen(n.x, n.y, g * Z + 3)) here.push([n, p, g]);
    }
    // the nearer over the further, the open one over them all
    here.sort((a, b) => (a[0].open ? 1 : 0) - (b[0].open ? 1 : 0) || b[1][2] - a[1][2]);
    for (const [n, p, g] of here) {
      const s = this.pin(n.kind, n.open), half = s.w / this.ink.d / 2;
      out.push({ x: n.x, y: n.y, g, s, dx: -half, dy: -UP - half, up: UP, stalk: true, foot: 0, pin: true, n });
      boxes.push([p[0] - R - 3, p[1] - UP - R - 3, p[0] + R + 3, p[1] - UP + R + 3]);
    }
    for (const [n, p, g] of here.slice().reverse()) {
      if (!n.name) continue;
      const wide = this.ink.wide(n.name, 13, 700), y = p[1] - UP, r = R + (n.open ? 7 : 0);
      for (const [dx, dy] of [[r + 6, 5], [-r - 6 - wide, 5], [-wide / 2, -r - 7], [-wide / 2, r + 16]]) {
        const x = p[0] + dx;
        if (x < 2 || x + wide > W - 2 || y + dy < 14 || !free(x - 3, y + dy - 13, x + wide + 3, y + dy + 4)) continue;
        const s = this.ink.get("mine/" + n.name, [{ text: n.name, size: 13, weight: 700, colour: PAL.ink2.text, x: 4, y: 17 }],
          wide + 8, 23);
        out.push({ x: n.x, y: n.y, g, s, dx: dx - 4, dy: dy - UP - 17, up: 0, n: null });
        break;
      }
    }
    return out;
  }
  pin(kind, open) {
    const d = this.ink.d, key = kind + (open ? "+" : "") + d;
    if (!this.drawn) this.drawn = new Map();
    if (this.drawn.has(key)) return this.drawn.get(key);
    const c = document.createElement("canvas"), pen = c.getContext("2d"), side = Math.ceil(38 * d);
    c.width = c.height = side;
    pen.scale(d, d);
    if (this.mark) this.mark(pen, 19, 19, kind, !!open);
    const s = { c, x: 0, y: 0, w: side, h: side };
    this.drawn.set(key, s);
    return s;
  }
  laySpots(free, out) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, k = H / (2 * v.ty), high = v.cam.dist;
    let left = this.most;
    for (const s of this.spots) {
      const size = 1024 >> s.rank; // each is the shallowest of a square this many metres across
      // (they are in order of rank: none closer together than this fits)
      if (left <= 0 || size * k / Math.max(1, high * 0.35) < 62) break;
      const p = v.project(s.x, s.y, -s.d * Z);
      if (p[2] <= 0 || size * k / p[2] < 62 || p[0] < 4 || p[0] > W - 4 || p[1] < 8 || p[1] > H - 4) continue;
      const whole = String(Math.floor(s.d + 1e-6));
      const tenth = s.d >= 31 ? "" : String(Math.floor((s.d * 10 + 1e-6) % 10));
      const wide = whole.length * 7.4 + (tenth ? 5.6 : 0);
      if (!free(p[0] - wide / 2 - 5, p[1] - 8, p[0] + wide / 2 + 5, p[1] + 8)) continue;
      if (!v.seen(s.x, s.y, -s.d * Z + 1.5)) continue;
      left--;
      const colour = PAL.ink2.spot, parts = [{ text: whole, size: 13, weight: 500, colour, x: 4, y: 15 }];
      if (tenth) parts.push({ text: tenth, size: 10, weight: 500, colour, x: 4.5 + whole.length * 7.4, y: 18 });
      const ink = this.ink.get("." + whole + "." + tenth, parts, wide + 10, 23);
      out.push({ x: s.x, y: s.y, g: -s.d, s: ink, dx: -wide / 2 - 4, dy: -10.5, up: 0, n: null });
    }
  }
  cross() {
    const d = this.ink.d;
    if (this.plus && this.plus.d === d) return this.plus;
    const c = document.createElement("canvas"), pen = c.getContext("2d");
    c.width = c.height = Math.ceil(14 * d);
    pen.scale(d, d);
    for (const [wide, colour] of [[3.4, PAL.ink2.cross[0]], [1.5, PAL.ink2.cross[1]]]) {
      pen.lineWidth = wide;
      pen.strokeStyle = colour;
      pen.beginPath();
      pen.moveTo(3, 7);
      pen.lineTo(11, 7);
      pen.moveTo(7, 3);
      pen.lineTo(7, 11);
      pen.stroke();
    }
    return this.plus = { c, d, x: 0, y: 0, w: c.width, h: c.height };
  }
}
