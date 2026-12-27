// controls.js - fingers, mouse and keys on the 3D sea floor (index.html). One finger moves the map; two pinch, turn and
// slide it; two up or down together tilt it. What was under a finger stays under it.
"use strict";
class Controls {
  constructor(el, view, on) {
    this.el = el;
    this.v = view;
    this.on = on; // {change(), tap(x, y), grab(how: touch, drag, turn or wheel)}
    this.p = new Map(); // the fingers down
    this.mode = null;
    this.last = { t: 0, x: 0, y: 0 };
    this.run = null;
    this.keys = new Set();
    this.edge = { x: 0, y: 75, r: 4700 }; // the survey: a ring round the island
    this.home = { ...view.cam };
    el.addEventListener("pointerdown", e => this.down(e));
    el.addEventListener("pointermove", e => this.move(e));
    for (const n of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(n, e => this.up(e));
    el.addEventListener("wheel", e => this.wheel(e), { passive: false });
    el.addEventListener("contextmenu", e => e.preventDefault());
    for (const n of ["gesturestart", "gesturechange", "touchmove"]) { // the browser's own zoom
      el.addEventListener(n, e => e.preventDefault(), { passive: false });
    }
    el.addEventListener("keydown", e => this.key(e));
    el.addEventListener("keyup", e => this.keys.delete(e.key));
    el.addEventListener("blur", () => this.keys.clear());
  }
  at(e) {
    const r = this.el.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  // Turn about the ground in the middle of the screen from here on: nothing moves, only the point things turn round
  grip() {
    const v = this.v, c = v.cam;
    v.aim();
    const h = v.hit(...v.middle, 1);
    if (!h) return;
    const d = Math.hypot(h[0] - v.eye[0], h[1] - v.eye[1], h[2] - v.eye[2]);
    if (d < 10 || d > 40000) return;
    [c.x, c.y, c.z] = h;
    c.dist = d;
  }
  // Where a point of the screen meets a level: never behind you, and no further off than a few times the distance of
  // the view. Towards the horizon each step of a finger would be a longer and longer stride over the ground: from
  // where that is two and a half times what it is in the middle of the view it gets no longer, so a map held by its far
  // edge, or by the sky, goes at much the same pace as one held in the middle
  level(x, y, z) {
    const v = this.v;
    v.aim();
    const d = v.ray(x, y), near = v.cam.dist, over = q => Math.max(v.eye[2] - q, 0.12 * near), high = over(z), far = 3 * near;
    const most = Math.min(2.4, 1.2 * Math.sqrt(high / over(v.cam.z))) * near, turn = high * (1 / most - 1 / far);
    const t = -d[2] > turn ? 1 / (-d[2] / high + 1 / far) : most + (turn + d[2]) * most * most / high;
    // so far ahead; and to one side by no more than two and a half times the middle's stride either
    const [c, s] = v.right, ahead = (d[1] * c - d[0] * s) * t, aside = (d[0] * c + d[1] * s) * Math.min(t, 1.8 * near);
    return [v.eye[0] - ahead * s + aside * c, v.eye[1] + ahead * c + aside * s];
  }
  // The ground under a finger, to be kept under it; from the empty black round the survey, the level of the middle of
  // the view
  anchor(x, y) {
    const v = this.v;
    v.aim();
    const h = v.hit(x, y, 1), z = Math.min(h ? h[2] : v.cam.z, v.eye[2] - 0.12 * v.cam.dist);
    return [...this.level(x, y, z), z];
  }
  // Move the camera so that a place comes under a point of the screen
  place(a, x, y) {
    const c = this.v.cam, p = this.level(x, y, a[2]);
    c.x += a[0] - p[0];
    c.y += a[1] - p[1];
    this.keep();
  }
  // The middle of the view stays over the map: there is only black beyond it. (A big map's edge is an oblong, r metres to
  // the east and the west and ry to the north and the south)
  keep() {
    const c = this.v.cam, e = this.edge, dx = c.x - e.x, dy = c.y - e.y, r = Math.hypot(dx, dy);
    if (e.square) {
      c.x = e.x + Math.max(-e.r, Math.min(e.r, dx));
      c.y = e.y + Math.max(-(e.ry || e.r), Math.min(e.ry || e.r, dy));
      return;
    }
    if (r > e.r) {
      c.x = e.x + dx / r * e.r;
      c.y = e.y + dy / r * e.r;
    }
  }
  // The view as it may be: not too close or far, never inside the ground, and from far off never laid so flat that only
  // its edge shows
  limit() {
    const v = this.v, c = v.cam;
    if (!Object.values(c).every(Number.isFinite)) Object.assign(c, this.home);
    c.dist = Math.max(30, Math.min(this.far || 16500, c.dist));
    const low = 1.48 - 0.34 * Math.max(0, Math.min(1, (c.dist - 900) / 8000));
    c.tilt = Math.max(0, Math.min(low, c.tilt));
    c.yaw = Math.atan2(Math.sin(c.yaw), Math.cos(c.yaw));
    this.keep();
    const clear = () => { // of the ground under the eye
      v.aim();
      const g = v.groundAt(v.eye[0], v.eye[1], 1);
      return g === null || v.eye[2] > g + Math.max(4, c.dist * 0.03);
    };
    let under = null;
    for (let i = 0; i < 30 && !clear(); i++) {
      under = c.tilt;
      if (c.tilt > 0.1) c.tilt -= 0.05;
      else c.dist *= 1.1;
    }
    if (under !== null && under > c.tilt) { // lifted over it, and by no more than it takes: a step at a time would show
      let ok = c.tilt, not = under;
      for (let i = 0; i < 6; i++) {
        c.tilt = (ok + not) / 2;
        if (clear()) ok = c.tilt;
        else not = c.tilt;
      }
      c.tilt = ok;
      v.aim();
    }
  }
  changed() {
    this.limit();
    this.on.change();
  }
  stop() {
    if (!this.run) return;
    this.run.dead = true;
    this.run = null;
  }
  // Do something for a while, a frame at a time: f(0..1), or with no ms f(seconds since the last) while it returns true
  go(ms, f, done) {
    this.stop();
    const r = this.run = { dead: false };
    let t0 = 0, was = 0;
    const step = t => {
      if (r.dead) return;
      if (!t0) t0 = was = t;
      let more;
      if (ms) {
        const k = Math.min(1, (t - t0) / ms);
        f(k < 0.5 ? 4 * k * k * k : 1 - Math.pow(2 - 2 * k, 3) / 2);
        more = k < 1;
      } else {
        more = f(Math.min(0.05, (t - was) / 1000));
      }
      was = t;
      this.changed();
      if (more) { requestAnimationFrame(step); return; }
      this.run = null;
      if (done) done();
    };
    requestAnimationFrame(step);
  }
  calm() { return matchMedia("(prefers-reduced-motion: reduce)").matches; }
  // To another view: whichever of x, y, z, dist, yaw and tilt are given
  fly(to, ms = 900, done) {
    const c = this.v.cam, a = { ...c };
    const turn = to.yaw === undefined ? 0 : Math.atan2(Math.sin(to.yaw - a.yaw), Math.cos(to.yaw - a.yaw));
    this.go(this.calm() ? 1 : ms, k => {
      for (const n of ["x", "y", "z", "tilt"]) if (to[n] !== undefined) c[n] = a[n] + (to[n] - a[n]) * k;
      if (to.dist) c.dist = a.dist * Math.pow(to.dist / a.dist, k);
      c.yaw = a.yaw + turn * k;
    }, done);
  }
  // To a view of somewhere else on the map: up and away from here, over, and down on it, so that nothing rushes by however
  // close the view is at either end (van Wijk and Nuij's path). As fly, where it isn't far
  travel(to, done) {
    const c = this.v.cam, a = { ...c }, dx = to.x - a.x, dy = to.y - a.y, d = Math.hypot(dx, dy), w = a.dist, W = to.dist;
    if (d < 0.7 * Math.min(w, W)) {
      this.fly(to, 900, done);
      return;
    }
    const R = 2, r = Math.sqrt(R), bend = (b, q) => -Math.asinh((W * W - w * w + b * R * R * d * d) / (2 * q * R * d));
    const r0 = bend(1, w), S = (bend(-1, W) - r0) / r, turn = Math.atan2(Math.sin(to.yaw - a.yaw), Math.cos(to.yaw - a.yaw));
    this.go(this.calm() ? 1 : Math.max(900, Math.min(2600, 420 * S)), k => {
      const s = r * S * k + r0, u = k < 1 ? w / (R * d) * (Math.cosh(r0) * Math.tanh(s) - Math.sinh(r0)) : 1;
      c.x = a.x + dx * u;
      c.y = a.y + dy * u;
      c.dist = k < 1 ? w * Math.cosh(r0) / Math.cosh(s) : W;
      c.z = a.z + (to.z - a.z) * k;
      c.tilt = a.tilt + (to.tilt - a.tilt) * k;
      c.yaw = a.yaw + turn * k;
    }, done);
  }
  zoom(by, x = this.v.middle[0], y = this.v.middle[1], ms = 260) {
    this.grip();
    const a = this.anchor(x, y), d = this.v.cam.dist;
    this.go(ms, k => {
      this.v.cam.dist = d * Math.pow(by, k);
      this.limit();
      this.place(a, x, y);
    });
  }

  grab(how) { if (this.on.grab) this.on.grab(how); }
  down(e) {
    if (e.pointerType === "mouse" && e.button > 2) return;
    this.el.focus({ preventScroll: true });
    this.stop();
    const q = this.at(e);
    try { this.el.setPointerCapture(e.pointerId); } catch (x) { /* a made-up pointer */ }
    this.p.set(e.pointerId, { ...q, sx: q.x, sy: q.y });
    this.grab("touch");
    if (this.p.size === 1) {
      const now = performance.now(), l = this.last, c = this.v.cam;
      const again = now - l.t < 320 && Math.hypot(q.x - l.x, q.y - l.y) < 34;
      this.grip();
      this.mode = e.button === 2 || e.ctrlKey || e.shiftKey ? "orbit" : again ? "slide" : "move";
      this.start = { t: now, x: q.x, y: q.y, a: this.anchor(q.x, q.y), dist: c.dist, yaw: c.yaw, tilt: c.tilt,
        moved: false, again };
      this.track = [{ t: now, ...q }];
    } else if (this.p.size === 2) {
      this.pair();
      if (this.start) this.start.moved = true;
      this.two = { t: performance.now(), moved: false };
    }
  }
  // Two fingers from here on
  pair() {
    const [a, b] = [...this.p.values()], x = (a.x + b.x) / 2, y = (a.y + b.y) / 2, c = this.v.cam;
    for (const q of [a, b]) {
      q.sx = q.x;
      q.sy = q.y;
    }
    this.grip();
    this.mode = "pair";
    this.s2 = { d: Math.max(20, Math.hypot(a.x - b.x, a.y - b.y)), r: Math.atan2(b.y - a.y, b.x - a.x), x, y,
      a: this.anchor(x, y), dist: c.dist, yaw: c.yaw, tilt: c.tilt };
  }
  move(e) {
    const q = this.p.get(e.pointerId);
    if (!q) return;
    const n = this.at(e), c = this.v.cam, s = this.start;
    q.x = n.x;
    q.y = n.y;
    if (this.p.size >= 2) { this.move2(); return; }
    if (!s) return;
    const dx = q.x - s.x, dy = q.y - s.y;
    if (!s.moved && Math.hypot(dx, dy) < 6) return;
    if (!s.moved) {
      s.moved = true;
      if (this.mode === "move") {
        s.x = q.x;
        s.y = q.y;
        s.a = this.anchor(q.x, q.y);
      }
    }
    if (this.mode === "move") {
      this.grab("drag");
      this.place(s.a, q.x, q.y);
      this.track.push({ t: performance.now(), ...n });
      if (this.track.length > 6) this.track.shift();
    } else if (this.mode === "slide") {
      c.dist = s.dist * Math.exp(-dy * 0.009);
      this.limit();
      this.place(s.a, s.x, s.y);
    } else if (this.mode === "orbit") {
      if (Math.abs(dx) > 12) this.grab("turn");
      c.yaw = s.yaw + dx * 0.006;
      c.tilt = s.tilt - dy * 0.006;
    }
    this.changed();
  }
  // Two fingers: both up or both down is a tilt; anything else pinches, turns and slides at once
  move2() {
    const [a, b] = [...this.p.values()], w = this.s2, c = this.v.cam;
    if (!w) return;
    const ax = a.x - a.sx, ay = a.y - a.sy, bx = b.x - b.sx, by = b.y - b.sy;
    const d = Math.max(20, Math.hypot(a.x - b.x, a.y - b.y)), r = Math.atan2(b.y - a.y, b.x - a.x);
    const x = (a.x + b.x) / 2, y = (a.y + b.y) / 2;
    if (this.mode === "pair") {
      const la = Math.hypot(ax, ay), lb = Math.hypot(bx, by), least = Math.min(la, lb), most = Math.max(la, lb);
      if (most < 7) return;
      this.two.moved = true;
      const same = ay * by > 0 && least > 3 && Math.abs(ay) > 1.3 * Math.abs(ax) && Math.abs(by) > 1.3 * Math.abs(bx) &&
        Math.abs(d - w.d) < 0.6 * most;
      if (same) this.mode = "tilt";
      else if (least > 3 || most > 14) {
        this.mode = "turn";
        Object.assign(w, { d, r, x, y, a: this.anchor(x, y) });
      } else return;
    }
    if (this.mode === "tilt") {
      c.tilt = w.tilt - (ay + by) / 2 * 0.0062;
      this.changed();
      return;
    }
    let turn = Math.atan2(Math.sin(r - w.r), Math.cos(r - w.r));
    if (!w.free) { // a small twist while pinching isn't meant
      if (Math.abs(turn) >= 0.1) {
        w.free = true;
        w.r = r;
        this.grab("turn");
      }
      turn = 0;
    }
    c.dist = Math.max(30, Math.min(this.far || 16500, w.dist * w.d / d));
    c.yaw = w.yaw - turn;
    c.tilt = w.tilt;
    this.limit();
    this.place(w.a, x, y);
    this.changed();
  }
  up(e) {
    if (!this.p.has(e.pointerId)) return;
    this.p.delete(e.pointerId);
    const now = performance.now(), s = this.start;
    if (this.p.size >= 2) { this.pair(); return; }
    if (this.p.size === 1) { // one finger left: it carries on moving the map
      const q = [...this.p.values()][0], tapped = this.two && !this.two.moved && now - this.two.t < 280;
      this.grip();
      this.mode = "move";
      this.start = { t: now, x: q.x, y: q.y, a: this.anchor(q.x, q.y), moved: false, was2: true };
      this.track = [{ t: now, x: q.x, y: q.y }];
      if (tapped) this.zoom(2.1, q.x, q.y);
      return;
    }
    const mode = this.mode;
    this.mode = null;
    this.s2 = null;
    if (!s) return;
    if (!s.moved) {
      if (s.was2 || e.type !== "pointerup") { this.on.change(); return; }
      clearTimeout(this.wait);
      if (s.again) { // twice in one place: closer
        this.last.t = 0;
        this.grab("drag");
        this.zoom(1 / 2.3, s.x, s.y);
        return;
      }
      this.last = { t: now, x: s.x, y: s.y };
      if (mode === "move") this.wait = setTimeout(() => this.on.tap(s.x, s.y), e.pointerType === "mouse" ? 180 : 270);
      return;
    }
    if (mode === "move" && this.track.length > 2 && this.glide(now, s.a)) return;
    this.on.change();
  }
  // Let go of while moving: it glides on
  glide(now, a) {
    const p = this.track[0], q = this.track[this.track.length - 1], dt = q.t - p.t;
    if (now - q.t >= 60 || dt <= 8 || this.calm()) return false;
    let vx = (q.x - p.x) / dt, vy = (q.y - p.y) / dt, x = q.x, y = q.y;
    const k = Math.hypot(vx, vy), m = Math.min(1, 3 / k);
    if (!(k > 0.12)) return false;
    vx *= m;
    vy *= m;
    this.go(0, s => {
      x += vx * s * 1000;
      y += vy * s * 1000;
      const slow = Math.exp(-s * 4.2);
      vx *= slow;
      vy *= slow;
      this.place(a, x, y);
      return Math.hypot(vx, vy) > 0.02;
    });
    return true;
  }
  wheel(e) {
    e.preventDefault();
    this.stop();
    const q = this.at(e), k = e.deltaMode === 1 ? 18 : e.deltaMode === 2 ? 300 : 1, was = this.wheeling;
    this.grab("wheel");
    if (!was || Math.hypot(q.x - was.x, q.y - was.y) > 8 || performance.now() - was.t > 400) {
      this.grip();
      this.wheeling = { ...q, a: this.anchor(q.x, q.y) };
    }
    this.wheeling.t = performance.now();
    this.v.cam.dist *= Math.exp(Math.max(-90, Math.min(90, e.deltaY * k)) * (e.ctrlKey ? 0.012 : 0.0022));
    this.limit();
    this.place(this.wheeling.a, q.x, q.y);
    this.changed();
  }
  key(e) {
    const k = e.key, c = this.v.cam;
    if (e.metaKey || e.altKey) return;
    if (k === "+" || k === "=") { this.zoom(0.6); return; }
    if (k === "-" || k === "_") { this.zoom(1.67); return; }
    if (!/^(Arrow(Up|Down|Left|Right)|\[|\]|PageUp|PageDown)$/.test(k)) return;
    e.preventDefault();
    if (this.keys.has(k)) return;
    if (!this.keys.size) this.grip();
    this.keys.add(k);
    this.grab("drag");
    if (this.keys.size !== 1) return;
    this.go(0, dt => {
      const s = c.dist * 0.75 * dt, S = Math.sin(c.yaw), C = Math.cos(c.yaw), has = n => this.keys.has(n) ? 1 : 0;
      const f = has("ArrowUp") - has("ArrowDown"), r = has("ArrowRight") - has("ArrowLeft");
      c.x += (S * f + C * r) * s;
      c.y += (C * f - S * r) * s;
      c.yaw += (has("]") - has("[")) * 1.1 * dt;
      c.tilt += (has("PageUp") - has("PageDown")) * 0.8 * dt;
      return this.keys.size > 0;
    });
  }
}
