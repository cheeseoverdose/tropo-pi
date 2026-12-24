// radio.js - where the radio is, for the 3D sea floor (index.html): asked of the Pi each second while the page shows
// (/api/gps/now), and moved on between one answer and the next at the speed and course it had, as the boat is.
"use strict";
class Radio {
  static AHEAD = 4; // seconds it is moved on for without a new position
  static GOING = 3; // km/h: slower than this, a GPS's course and speed are only its wobble
  // ask() gets the Pi's answer; told(fresh) is called after each one, fresh: there's a new position in it
  constructor(ask, told, middle) {
    this.ask = ask;
    this.told = told;
    this.middle = middle; // {cx, cy}: what everything on the map is measured from
    this.state = null; // off, no cable, looking, no answer or connected, as the Pi says; lost: the Pi doesn't answer
    this.live = false; // the last position is where the radio is now
    this.fix = null; // {lat, lon, x, y, kmh, course, sats, hdop, vx, vy: metres a second, heading, t: when, in page time}
    this.at = null; // where it is drawn: {x, y, heading: radians on the map's grid, null until it has been on the move}
    this.misses = 0;
  }
  start() {
    document.addEventListener("visibilitychange", () => { if (!document.hidden) this.turn(); });
    this.turn();
  }
  async turn() {
    clearTimeout(this.next);
    if (this.asking || document.hidden) return;
    this.asking = true;
    const from = performance.now();
    let j = null;
    try { j = await this.ask(); } catch (e) { /* counted below */ }
    this.asking = false;
    this.hear(j, performance.now());
    const every = this.state === "connected" || this.misses ? 1000 : 2500;
    this.next = setTimeout(() => this.turn(), Math.max(250, every - (performance.now() - from)));
  }
  // The Pi's answer, or null when none came: {state, live, age: of the position in seconds, fix}
  hear(j, now) {
    if (!j) {
      this.misses++;
      if (this.misses >= 3) {
        this.state = "lost";
        this.live = false;
      }
      this.told(false);
      return;
    }
    this.misses = 0;
    this.state = j.state;
    this.live = !!(j.live && j.fix);
    const f = j.fix, was = this.fix, t = f ? now - j.age * 1000 : 0;
    const fresh = !!f && (!was || t > was.t + 250 || f.lat !== was.lat || f.lon !== was.lon);
    if (fresh) {
      const [x, y] = Geo.toXY(f.lat, f.lon), going = f.speed_kmh >= Radio.GOING && f.course !== null;
      const heading = going ? f.course * Math.PI / 180 - Geo.lean(f.lat, f.lon) : null, v = going ? f.speed_kmh / 3.6 : 0;
      this.fix = { lat: f.lat, lon: f.lon, x: x - this.middle.cx, y: y - this.middle.cy, kmh: f.speed_kmh,
        course: f.course, sats: f.sats, hdop: f.hdop, vx: going ? v * Math.sin(heading) : 0,
        vy: going ? v * Math.cos(heading) : 0, heading, going, t };
      if (!this.at) this.at = { x: this.fix.x, y: this.fix.y, heading };
    }
    this.told(fresh);
  }
  // How long ago the last position was true, in seconds
  age(now) { return this.fix ? Math.max(0, now - this.fix.t) / 1000 : Infinity; }
  // On by dt seconds, to now. -> true while there is more to come: it's on the move, or not where it should be yet
  step(now, dt) {
    const a = this.at, f = this.fix;
    if (!a) return false;
    const age = this.age(now), on = this.live && f.going && age < Radio.AHEAD, s = this.live ? Math.min(age, Radio.AHEAD) : 0;
    const x = f.x + f.vx * s, y = f.y + f.vy * s, off = Math.hypot(x - a.x, y - a.y), k = 1 - Math.exp(-dt / 0.7);
    // At once where it's a long way (the page was away), or only the wobble of a radio that isn't moving
    const now_ = off > 400 || !f.going && off < 4;
    if (now_) {
      a.x = x;
      a.y = y;
    } else {
      if (on) {
        a.x += f.vx * dt;
        a.y += f.vy * dt;
      }
      a.x += (x - a.x) * k;
      a.y += (y - a.y) * k;
    }
    let turn = 0;
    if (f.heading !== null) {
      if (a.heading === null) a.heading = f.heading;
      turn = Math.atan2(Math.sin(f.heading - a.heading), Math.cos(f.heading - a.heading));
      a.heading += turn * (1 - Math.exp(-dt * 2.5));
    }
    return on || !now_ && Math.hypot(x - a.x, y - a.y) > 0.3 || Math.abs(turn) > 0.02;
  }
}
if (typeof module !== "undefined") module.exports = Radio; // the tests
