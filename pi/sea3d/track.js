// track.js - where you've been, on the 3D sea floor: a line on the water's surface, kept a day at a time the way the
// Pi's GPS page keeps the radio's track (gps_store.py). On the Pi it IS that track: the radio writes it, the Pi copies
// it, this page draws the days of it that come onto this map, and a day deleted here goes from the Pi and the radio just
// as one deleted on the GPS page does. Behind the boat the line is carried on from the positions the page hears each
// second, until the Pi's copy has caught up. A page with no Pi (the one in Claude, where "you" are pretend) keeps its
// days in the browser.
//
// Track: the sums, the same for both (a day's pieces, how long they are, what a day is called). Track.Browser and
// Track.Pi: where the days are kept. Track.Layer: the line itself, its switch in Layers and the list of its days there.
"use strict";
class Track {
  static GAP_S = 600; // more than ten minutes between two points: a new piece (as gps_store.py counts a day's pieces)
  static JUMP_M = 3000; // ... or more than this far apart: no boat got there in one step
  static STEP_M = 15; // in the browser a point is kept once you are this far from the last one kept
  static MOST = 12000; // ... and this many points in all: the oldest day goes first
  static DAYS = 60; // the newest days drawn (every day is listed)
  static KEY = "seafloor3d.track";

  // The local day a time (Unix seconds) falls in: "2026-12-25"
  static day(t) {
    const d = new Date(t * 1000), p = n => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }
  // What a day is called on its line: Today, Yesterday, or "Fri 25 Dec" (with its year when that isn't this one)
  static name(day, now = new Date()) {
    const [y, m, d] = day.split("-").map(Number), date = new Date(y, m - 1, d);
    const days = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - date) / 86400000);
    if (days === 0) return "Today";
    if (days === 1) return "Yesterday";
    return date.toLocaleDateString([], Object.assign({ weekday: "short", day: "numeric", month: "short" },
      y === now.getFullYear() ? {} : { year: "numeric" }));
  }
  static far(m) {
    return m < 1000 ? Math.round(m / 10) * 10 + " m" : (m / 1000).toFixed(m < 100000 ? 1 : 0) + " km";
  }
  static clock(t) {
    return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  }
  // A day's points, oldest first, [t, x, y, fresh] each (seconds; metres on the map; fresh: not carried on from the
  // one before), as the pieces of line they make: [[x, y, x, y, ...], ...]. A point by itself is no line
  static pieces(rows) {
    const out = [];
    let cur = null, was = null;
    for (const r of rows) {
      if (!was || r[3] || r[0] - was[0] > Track.GAP_S || Math.hypot(r[1] - was[1], r[2] - was[2]) > Track.JUMP_M) {
        cur = [];
        out.push(cur);
      }
      cur.push(r[1], r[2]);
      was = r;
    }
    return out.filter(p => p.length >= 4);
  }
  // How long they are together, in metres
  static length(pieces) {
    let d = 0;
    for (const p of pieces) for (let i = 2; i < p.length; i += 2) d += Math.hypot(p[i] - p[i - 2], p[i + 1] - p[i - 1]);
    return d;
  }
}

// The days kept in this browser: {v: 1, days: {"2026-12-25": [[t, x, y, fresh], ...]}} under Track.KEY
Track.Browser = class {
  constructor(storage, now = () => Date.now() / 1000) {
    this.storage = storage;
    this.now = now;
    this.days = {};
    this.last = null; // the last point kept
    this.unsaved = 0;
    try {
      const v = JSON.parse(storage.getItem(Track.KEY) || "null");
      for (const [day, rows] of Object.entries((v && v.v === 1 && v.days) || {})) {
        if (!/^\d{4}-\d\d-\d\d$/.test(day) || !Array.isArray(rows)) continue;
        const ok = rows.filter(r => Array.isArray(r) && r.length >= 3 && r.slice(0, 3).every(Number.isFinite));
        if (ok.length) this.days[day] = ok.map(r => [r[0], r[1], r[2], r[3] ? 1 : 0]);
      }
    } catch (e) { /* nothing was kept, or it can't be read: an empty track */ }
    const days = Object.keys(this.days).sort(); // (carried on from where it ended, if that is where you still are)
    if (days.length) this.last = this.days[days[days.length - 1]].slice(-1)[0];
  }
  goes() { return "this browser."; }
  get stays() { return ""; }
  get count() {
    let n = 0;
    for (const d in this.days) n += this.days[d].length;
    return n;
  }
  // You are here now. fresh: not carried on from where you were (put there by hand, a trip begun). Gives the point
  // back when it is kept, null when you have hardly moved
  add(x, y, fresh, t = this.now()) {
    const was = this.last;
    if (was && !fresh && Math.hypot(x - was[1], y - was[2]) < Track.STEP_M) return null;
    const row = [Math.round(t), Math.round(x * 10) / 10, Math.round(y * 10) / 10, fresh || !was ? 1 : 0];
    const day = Track.day(t);
    (this.days[day] = this.days[day] || []).push(row);
    this.last = row;
    this.trim();
    if (++this.unsaved >= 40) this.save();
    return row;
  }
  // No more than MOST points: the oldest day goes, and when there is only the one day, every other point of it
  trim() {
    while (this.count > Track.MOST) {
      const days = Object.keys(this.days).sort();
      if (days.length > 1) {
        delete this.days[days[0]];
        continue;
      }
      const rows = this.days[days[0]], kept = [];
      let fresh = 0;
      rows.forEach((r, i) => { // (a piece still starts where it did)
        fresh = fresh || r[3];
        if (i % 2 === 0 || i === rows.length - 1) {
          kept.push([r[0], r[1], r[2], fresh]);
          fresh = 0;
        }
      });
      this.days[days[0]] = kept;
    }
  }
  save() {
    this.unsaved = 0;
    try {
      this.storage.setItem(Track.KEY, JSON.stringify({ v: 1, days: this.days }));
      return true;
    } catch (e) {
      return false; // this browser keeps nothing: the track lasts as long as the page is open
    }
  }
  // The days there are, newest first: {day, points, dist_m, first_t, last_t}
  async list() {
    return Object.keys(this.days).sort().reverse().map(day => {
      const rows = this.days[day];
      return { day, points: rows.length, dist_m: Track.length(Track.pieces(rows)), first_t: rows[0][0],
        last_t: rows[rows.length - 1][0] };
    });
  }
  async points(day) { return (this.days[day] || []).slice(); }
  async remove(days) {
    let n = 0;
    for (const d of days) {
      if (!this.days[d]) continue;
      delete this.days[d];
      n++;
    }
    this.last = null; // what comes next is a new piece
    this.save();
    return { deleted: n, said: "" };
  }
};

// The radio's own track as the Pi keeps it. api(url, how) asks the Pi (/api/gps, /api/gps/day/<day>, /api/gps/delete);
// toXY(lat, lon) gives metres on the map; box is the map itself in degrees, [south, west, north, east]
Track.Pi = class {
  constructor(api, toXY, box) {
    this.api = api;
    this.toXY = toXY;
    this.box = box;
    this.link = null; // what the Pi last said of the radio on its cable
  }
  // Where a deleted day goes from, as the GPS page says it (one: a single day)
  goes(one) {
    const radio = (this.link || {}).radio;
    return radio && radio.forgets ? "the Pi and the radio." :
      radio ? "the Pi. The radio needs a firmware update (More > Firmware on the Pi's panel) before it can delete " +
        "days: after that " + (one ? "it goes" : "they go") + " from the radio too." :
      "the Pi now, and from the radio the next time it's on the cable.";
  }
  get stays() { return " Waypoints and courses stay."; }
  // The days that come onto this map, newest first
  async list() {
    const j = await this.api("/api/gps"), [s, w, n, e] = this.box, k = 1e-7;
    this.link = j.link || null;
    return (j.days || []).filter(d => d.max_lat * k >= s && d.min_lat * k <= n && d.max_lon * k >= w && d.min_lon * k <= e)
      .map(d => ({ day: d.day, points: d.points, dist_m: d.dist_m || 0, first_t: d.first_t, last_t: d.last_t }));
  }
  async points(day) {
    const j = await this.api("/api/gps/day/" + day);
    return (j.points || []).map(p => {
      const [x, y] = this.toXY(p[1] * 1e-7, p[2] * 1e-7);
      return [p[0], x, y, p[4] ? 1 : 0];
    });
  }
  async remove(days) {
    const j = await this.api("/api/gps/delete", { body: { days } }), f = j.forgets || { here: {}, away: {} };
    const it = j.deleted === 1 ? "it" : "them";
    return { deleted: j.deleted, said: f.here.days && !f.firmware ? ". The radio is deleting " + it + " too" :
      f.here.days ? " from the Pi. Still on the radio until its firmware is updated" :
      f.away.days ? " from the Pi. The radio deletes " + it + " when it's next on the cable" : "" };
  }
};

// The line on the water, its switch and its days. o: {store, view, show (the page's switches: show.track is this one's),
// keep() (they are kept), dirty() (draw again), say(text, ms), panel (the Layers panel), after (the id of the switch its
// own goes under), colours() (which set of colours: dark, bright or sharp), middle ({cx, cy}: what the map is measured
// from), every (seconds between looks for new points in the store; 0: only when something is done), none (what the list
// says while there is no day), note (what it says under them)}
Track.Layer = class {
  static COLOUR = { dark: [1.0, 0.70, 0.16, 0.95], bright: [0.80, 0.10, 0.48, 0.95], sharp: [0.74, 0.0, 0.42, 1.0] };
  constructor(o) {
    this.o = o;
    this.days = []; // as the store lists them
    this.rows = new Map(); // day -> its points, for the days drawn
    this.tail = []; // the points heard since the store was last read
    this.end = null; // the store's newest point
    this.sea = null; // the water's height the lines were laid at
    this.stale = this.tailStale = this.moved = false; // to lay again: the days, what was heard since, the ground under them
    this.asking = null; // the day being asked about ("*": all of them), and busy while one goes
    this.busy = false;
    const line = () => ({ data: null, colour: Track.Layer.COLOUR.dark, width: 2.6, near: 0.0007, upto: 1e9,
      shown: () => !!o.show.track });
    this.old = line();
    this.new = line();
    o.view.lines.push(this.old, this.new);
    this.build();
    this.hue();
    this.load();
    if (o.every) {
      setInterval(() => { if (!document.hidden && o.show.track && !this.busy) this.load(); }, o.every * 1000);
    }
  }
  hue() {
    this.old.colour = this.new.colour = Track.Layer.COLOUR[this.o.colours()] || Track.Layer.COLOUR.dark;
  }
  // The store read again: its days, and the points of those drawn that are new to the page or have grown
  async load() {
    const o = this.o, turn = this.turn = (this.turn || 0) + 1;
    let days;
    try {
      days = await o.store.list();
    } catch (e) {
      return false; // the Pi is out of reach: what is drawn stays
    }
    const had = new Map(this.days.map(d => [d.day, d.points])), drawn = days.slice(0, Track.DAYS);
    for (const d of drawn) {
      if (this.rows.has(d.day) && had.get(d.day) === d.points) continue;
      try {
        const rows = await o.store.points(d.day);
        if (turn !== this.turn) return false; // asked again meanwhile: that one has it
        this.rows.set(d.day, rows);
      } catch (e) { /* that day another time */ }
    }
    if (turn !== this.turn) return false;
    for (const day of [...this.rows.keys()]) if (!drawn.some(d => d.day === day)) this.rows.delete(day);
    this.days = days;
    // (the newest point the store has: what was heard up to then is in it, and what was heard since is carried on from it)
    this.end = null;
    for (const rows of this.rows.values()) {
      const r = rows[rows.length - 1];
      if (r && (!this.end || r[0] > this.end[0])) this.end = r;
    }
    if (this.end) this.tail = this.tail.filter(r => r[0] > this.end[0]);
    this.stale = true;
    this.list();
    o.dirty();
    return true;
  }
  // You are here now (metres on the map; t: Unix seconds; fresh: not carried on from where you were). A store that
  // keeps what the page tells it (the browser's) is told; the Pi's has it from the radio
  at(x, y, fresh, t = Date.now() / 1000) {
    const o = this.o, was = this.tail[this.tail.length - 1];
    let row;
    if (o.store.add) {
      row = o.store.add(x, y, fresh, t);
      if (!row) return;
    } else {
      if (was && !fresh && Math.hypot(x - was[1], y - was[2]) < 4) return;
      row = [t, x, y, fresh ? 1 : 0];
    }
    this.tail.push(row);
    if (this.tail.length > 4000) this.tail.splice(0, 1000); // (a page left open all day: the store has the rest)
    this.tailStale = true;
    o.dirty();
  }
  // What was heard and isn't the store's (a practice trip on the Pi): gone
  drop() {
    if (!this.tail.length) return;
    this.tail = [];
    this.tailStale = true;
    this.o.dirty();
  }
  // The ground has changed under it (a square came): the heights are worked out again once every square has
  ground() { this.moved = true; }
  // Before each picture, with the water's height then: the lines laid on it. On the water they lie on its surface;
  // ashore, on the ground (a landing, a walk up the beach)
  lay(sea) {
    const o = this.o, v = o.view;
    if (!o.show.track) return;
    const tide = this.sea === null || Math.abs(sea - this.sea) > 0.03;
    if (this.stale || tide || this.moved && !v.missing) {
      this.stale = this.moved = false;
      this.tailStale = true;
      this.sea = sea;
      const all = [];
      for (const day of [...this.rows.keys()].sort()) for (const p of Track.pieces(this.rows.get(day))) all.push(p);
      this.put(this.old, all);
    }
    if (this.tailStale && this.sea !== null) {
      this.tailStale = false;
      // (carried on from the store's last point, when that is where you came from)
      this.put(this.new, Track.pieces(this.end ? [this.end, ...this.tail] : this.tail));
    }
  }
  put(line, pieces) {
    const o = this.o, land = o.view.land, sea = this.sea, out = [];
    const z = (x, y) => {
      const r = land.at(x + o.middle.cx, y + o.middle.cy);
      return r && r.h > sea + 0.1 ? r.h + 0.7 : sea + 0.12;
    };
    for (const p of pieces) {
      let az = z(p[0], p[1]);
      for (let i = 2; i < p.length; i += 2) {
        const bz = z(p[i], p[i + 1]);
        out.push(p[i - 2], p[i - 1], az, p[i], p[i + 1], bz);
        az = bz;
      }
    }
    line.data = out.length ? new Float32Array(out) : null;
    line.fresh = true;
  }

  // ---- in the Layers panel: the switch, and the days with their Delete ------------------------------------------
  build() {
    const o = this.o, el = (tag, text, cls) => {
      const e = document.createElement(tag);
      if (text !== undefined) e.textContent = text;
      if (cls) e.className = cls;
      return e;
    };
    this.el = el;
    const css = el("style");
    css.textContent = "#trk { border-bottom:1px solid var(--line); padding-bottom:4px; } " +
      "#trk summary { display:flex; align-items:center; gap:8px; min-height:40px; cursor:pointer; list-style:none; " +
      "font-size:14px; color:var(--dim2); } #trk summary::-webkit-details-marker { display:none; } " +
      "#trk summary::after { content:'›'; margin-left:auto; font-size:20px; transition:transform .15s; } " +
      "#trk[open] summary::after { transform:rotate(90deg); } " +
      "#trk summary i { flex:none; width:22px; height:4px; border-radius:2px; } " +
      "#trk-days > div { display:flex; align-items:center; gap:10px; min-height:52px; padding:6px 0; " +
      "border-top:1px solid var(--line); } " +
      "#trk-days span { flex:1; } #trk-days b, #trk-days small { display:block; } " +
      "#trk-days small, #trk p { font-size:14px; color:var(--dim2); } #trk p { margin:8px 0; } " +
      "#trk-days .ask { display:block; } #trk-days .ask p { margin:4px 0 10px; font-size:15px; color:var(--fg); } " +
      "#trk-days .ask button { margin-right:8px; } #trk-all { margin-top:6px; } " +
      "#trk button.bad { background:#5b2626; } #trk button:disabled { opacity:.55; }";
    document.head.append(css);
    // the switch
    const sw = el("label", "My track", "sw"), box = el("input");
    sw.htmlFor = box.id = "s-track";
    box.type = "checkbox";
    box.checked = !!o.show.track;
    sw.append(box);
    box.addEventListener("change", () => {
      o.show.track = box.checked;
      o.keep();
      this.stale = true;
      o.dirty();
    });
    const under = document.getElementById(o.after);
    (under.closest("label") || under).after(sw);
    // its days, folded under it: a line that says how many there are, and unfolds to them
    const sec = this.sec = el("details"), head = el("summary"), chip = this.chip = el("i");
    sec.id = "trk";
    this.sum = el("span");
    head.append(chip, this.sum);
    this.none = el("p", o.none);
    this.box = el("div");
    this.box.id = "trk-days";
    this.all = el("button", "Delete all days");
    this.all.type = "button";
    this.all.id = "trk-all";
    this.all.addEventListener("click", () => this.ask("*"));
    sec.append(head, this.none, this.box, this.all, el("p", o.note));
    sw.after(sec);
    sec.addEventListener("toggle", () => { if (!sec.open && this.asking) this.ask(null); });
    this.list();
  }
  // The list as it is now
  list() {
    const o = this.o, el = this.el, days = this.days, c = this.old.colour;
    this.chip.style.background = "rgb(" + c.slice(0, 3).map(v => Math.round(v * 255)).join(",") + ")";
    this.none.hidden = days.length > 0;
    this.sum.textContent = !days.length ? "No track yet" : (days.length === 1 ? "1 day" : days.length + " days") + " · " +
      Track.far(days.reduce((a, d) => a + (d.dist_m || 0), 0));
    this.all.hidden = days.length < 2 || this.asking === "*";
    this.all.disabled = this.busy;
    const button = (text, f, cls) => {
      const b = el("button", text, cls);
      b.type = "button";
      b.disabled = this.busy;
      b.addEventListener("click", f);
      return b;
    };
    const ask = (what, one, days_) => {
      const row = el("div", undefined, "ask");
      row.append(el("p", "Delete " + what + "? " + (one ? "It goes" : "Their tracks go") + " from " +
        o.store.goes(one) + o.store.stays + " This can't be undone."));
      row.append(button("Delete", () => this.remove(days_), "bad"), button("Keep " + (one ? "it" : "them"), () => this.ask(null)));
      return row;
    };
    const rows = [];
    if (this.asking === "*" && days.length) rows.push(ask("all " + days.length + " days", false, days.map(d => d.day)));
    for (const d of days) {
      if (this.asking === d.day) {
        const n = Track.name(d.day);
        rows.push(ask(n === "Today" || n === "Yesterday" ? n.toLowerCase() + "'s track" : "the track of " + n, true, [d.day]));
        continue;
      }
      const row = el("div"), words = el("span");
      words.append(el("b", Track.name(d.day)),
        el("small", Track.far(d.dist_m) + " · " + Track.clock(d.first_t) + " to " + Track.clock(d.last_t)));
      const del = button("Delete", () => this.ask(d.day));
      del.setAttribute("aria-label", "Delete " + Track.name(d.day));
      row.append(words, del);
      rows.push(row);
    }
    this.box.replaceChildren(...rows);
  }
  ask(day) {
    this.asking = day;
    this.list();
  }
  async remove(days) {
    const o = this.o;
    if (this.busy) return;
    this.busy = true;
    this.list();
    try {
      const j = await o.store.remove(days);
      if (days.includes(Track.day(Date.now() / 1000))) this.tail = []; // today's: what was heard of it goes too
      for (const d of days) this.rows.delete(d);
      this.asking = null;
      this.tailStale = this.stale = true;
      o.say("Deleted " + (j.deleted === 1 ? "1 day" : j.deleted + " days") + (j.said || ""), 4000);
    } catch (e) {
      o.say(e.message, 5000);
    }
    this.busy = false;
    await this.load();
    this.list();
    o.dirty();
  }
};
if (typeof module !== "undefined") module.exports = Track; // the tests
