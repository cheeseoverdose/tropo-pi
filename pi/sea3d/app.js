// app.js - the 3D sea floor's page (index.html): gets the map from the Pi, draws it when something changes, says how
// deep it is under a tap, and keeps you on the water: where the radio says (radio.js), on a practice trip, or where you
// tapped. Your points of interest are in places.js.
"use strict";
{
  const $ = id => document.getElementById(id), map = $("map"), card = $("card"), hint = $("hint");
  const el = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const button = (text, f, cls) => {
    const b = el("button", text, cls);
    b.type = "button";
    b.addEventListener("click", f);
    return b;
  };
  const m1 = v => (Math.round(v * 10) / 10).toFixed(1), mb = b => Math.round(b / 1e6);
  const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
  const sorry = text => {
    $("sorry").hidden = false;
    $("sorry").firstChild.textContent = text;
  };
  let hush = 0;
  const say = (text, ms = 5000) => {
    hint.textContent = text;
    hint.classList.remove("gone");
    clearTimeout(hush);
    hush = setTimeout(() => hint.classList.add("gone"), ms);
  };
  async function api(url, how = {}) {
    const q = { method: how.method || (how.body ? "POST" : "GET"), headers: { "X-Tropo": "1" } };
    if (how.body) {
      q.headers["Content-Type"] = "application/json";
      q.body = JSON.stringify(how.body);
    }
    const stop = new AbortController(), late = setTimeout(() => stop.abort(), how.wait || 12000);
    q.signal = stop.signal;
    let r, j;
    try {
      r = await fetch(url, q);
      j = await r.json().catch(() => ({}));
    } catch (e) {
      throw new Error("The Pi isn't answering. Are you still on its Wi-Fi?");
    } finally {
      clearTimeout(late);
    }
    if (!r.ok || j.ok === false) throw new Error(j.error || "The Pi answered " + r.status);
    return j;
  }

  // What this phone or computer had last time: what shows, the stretch, how fine a moving picture it keeps up with
  const kept = (() => {
    try { return JSON.parse(localStorage.getItem("sea3d") || "{}") || {}; } catch (e) { return {}; }
  })();
  // (bed: the seabed's colours; shade: the light and shade on it. The shading alone is its shape in one dark tone)
  const show = Object.assign({ bed: true, shade: true, lines: true, spots: true, names: true, places: true, track: true,
    reserve: true, water: false, real: true }, kept.show);
  const keep = () => {
    try {
      const v = { show, stretch: view.stretch, pace: pace.i, visits: kept.visits, at: (sites[site] || [])[0], colours };
      localStorage.setItem("sea3d", JSON.stringify(v));
    } catch (e) { /* nothing is kept here, then */ }
  };

  // Which colours the map is in (shaders.js: COLOURS): dark, or bright or sharp for the sun
  let colours = COLOURS[kept.colours] ? kept.colours : "dark";
  setColours(colours);
  let view, ctl, labels, folder = "", tracks = [], ready = false;
  let pick = null; // the spot tapped, marked on the ground
  // You: {x, y, heading, going, z: the water's height or the ground's, floor, kind, ashore, tide, lost}, or null; how
  // you came to be there: "radio", "trip", "put" or null; and whether the map goes with you: {turn: course up, soft:
  // how far it has eased in, mine: you have set the view yourself}
  let me = null, mode = null, follow = null;
  let hidden = false; // you had yourself taken off the map: the radio doesn't put you back by itself
  // Where you've been (track.js): the radio's own track, the days of it that come onto this map, as a line on the water
  let wake = null;
  let touched = -1e9; // when the map was last touched
  // A map of more than one place (about.json: places, each [name, a second name, east, north, how far off, facing, tilt],
  // and for one to be seen whole how wide and how tall that is, metres) and which of them the page is at: kept, so it
  // opens where it was left
  let sites = [], site = 0;
  // The wrecks that have names on the map, to go to as well: what is said of each, and from where it is looked at (how far
  // off, facing which way, tilted how much). One that isn't here yet goes by what its name on the map says
  const WRECKS = {
    "Taioma wreck": ["Off Motiti Island", 260, 0.6, 0.95],
    "Rena wreck": ["Astrolabe Reef", 1300, 0.4, 0.95],
    "HMS Buffalo wreck": ["Whitianga, 1840", 2800, 3.9, 0.95],
    "Manaia wreck": ["Slipper Island, 1926", 1200, 0.4, 0.95],
  };
  let sunk = [], wreck = null; // [{title, name, says, x, y, dist, yaw, tilt}], and the one gone to last, until a place is
  const start = () => {
    if (wreck) {
      const r = view.land.at(wreck.x + SCENE.cx, wreck.y + SCENE.cy), z = Math.max(-60, Math.min(0, r ? r.h : -10));
      return { x: wreck.x, y: wreck.y, z, dist: wreck.dist, yaw: wreck.yaw, tilt: wreck.tilt };
    }
    const p = sites[site];
    if (p) {
      const wide = map.clientWidth, high = map.clientHeight, one = Math.min(wide, high) / (2 * Math.tan(19 * Math.PI / 180));
      const dist = p[7] ? Math.max(p[7] / wide, p[8] / high) * one : p[4]; // (from as far as this screen's shape asks)
      return { x: p[2] - SCENE.cx, y: p[3] - SCENE.cy, z: -60, dist, yaw: p[5], tilt: p[6] };
    }
    return map.clientWidth < map.clientHeight ? { x: 150, y: -350, z: -60, dist: 13200, yaw: 0.42, tilt: 0.80 } :
      { x: 250, y: -350, z: -60, dist: 13000, yaw: 0.42, tilt: 0.98 };
  };

  // --- Drawing, only when something has changed -------------------------------------------------------------------
  // On the move the ground is drawn with as many dots as the phone keeps up with (pace.js); a moment after it stops,
  // with every one the screen has. Going along with the radio isn't as much work (a few pictures a second), so more of
  // them
  const pace = new Pace(kept.pace), fine = Math.min(devicePixelRatio || 1, 2);
  let coarse = 1, rest = 0, was = null, asked = false, sailing = false;
  const dirty = () => {
    if (asked) return;
    asked = true;
    requestAnimationFrame(frame);
  };
  // The middle of the view keeps clear of what is open along the bottom: the card, and on a phone held upright Layers and
  // your points (index.html). So what you were looking at is what shows above them, and what a finger there takes hold of
  const upright = matchMedia("(max-width:760px) and (min-height:481px)");
  const sheet = () => {
    if (map.clientWidth > 760) return 0;
    let tall = card.hidden || card.classList.contains("top") ? 0 : card.offsetHeight + 26;
    if (upright.matches) for (const e of [$("panel"), $("mine")]) if (!e.hidden) tall = Math.max(tall, e.offsetHeight + 14);
    return Math.min(0.55, tall / map.clientHeight);
  };
  const byHand = () => !!(ctl.run || ctl.p.size || mode === "trip" || Math.abs(sheet() - view.lift) > 0.002);
  const dots = k => {
    coarse = k;
    view.size(map.clientWidth, map.clientHeight, fine * k, fine);
  };
  function frame(t) {
    asked = false;
    if (!ready) return;
    const hand = byHand(), moving = hand || sailing, gap = sheet() - view.lift;
    view.lift = Math.abs(gap) > 0.002 ? view.lift + gap * 0.22 : sheet();
    clearTimeout(rest);
    if (moving) {
      if (!view.moving) pace.start();
      if (hand && pace.tick(t)) keep();
      const k = hand ? pace.scale : Math.min(1, pace.scale * 1.4);
      if (coarse !== k) dots(k);
      rest = setTimeout(still, 140);
    } else if (coarse !== 1) dots(1);
    view.moving = moving;
    view.stray = moving ? 5 : 3;
    paint(moving);
    if (Math.abs(sheet() - view.lift) > 0.002) dirty();
  }
  function still() {
    if (byHand() || sailing) rest = setTimeout(still, 140);
    else if (view.moving) dirty();
  }
  // Names on their way in or out: they are drawn again on their own, over the picture as it is
  let wrote = null, faint = false;
  const again = () => {
    if (asked || faint) return;
    faint = true;
    requestAnimationFrame(() => {
      faint = false;
      if (!asked && ready && wrote) labels.draw({ ...wrote, same: true });
    });
  };
  function paint(moving) {
    view.sea = Tide.at(Date.now()).h;
    if (me) settle();
    for (const k of ["lines", "reserve", "water", "real"]) view.show[k] = show[k];
    Object.assign(view.show, { bed: show.bed || show.shade, tint: show.bed, lit: show.shade });
    view.me = me;
    view.pick = pick;
    if (tracks.old && !view.missing) drape();
    if (wake) wake.lay(view.sea);
    view.draw();
    wrote = { names: show.names || show.spots || show.reserve, spots: show.spots, taken, moving };
    labels.draw(wrote);
    $("north").firstChild.style.transform = "rotate(" + (-view.cam.yaw * 180 / Math.PI) + "deg)";
    const flat = view.cam.tilt < 0.12;
    if ($("flat").textContent !== (flat ? "3D" : "2D")) {
      $("flat").textContent = flat ? "3D" : "2D";
      $("flat").setAttribute("aria-label", flat ? "Tilt it" : "Look straight down");
    }
    scale();
  }
  // Nothing is written under a button, or on you
  function taken() {
    const boxes = [], box = map.getBoundingClientRect(), one = e => {
      const r = e.getBoundingClientRect();
      if (r.width) boxes.push([r.left - box.left - 2, r.top - box.top - 2, r.right - box.left + 2, r.bottom - box.top + 2]);
    };
    for (const id of ["open", "mineon", "panel", "mine", "card"]) if (!$(id).hidden) one($(id));
    for (const id of ["btns", "foot"]) for (const e of $(id).children) one(e);
    if (me) {
      const p = view.project(me.x, me.y, me.z * view.stretch);
      if (p[2] > 0) boxes.push([p[0] - 20, p[1] - 20, p[0] + 20, p[1] + 20]);
    }
    return boxes;
  }
  function fit() {
    const w = map.clientWidth, h = map.clientHeight;
    if (!w || !h) return;
    document.documentElement.style.setProperty("--tall", h + "px");
    const least = Math.min(w, h), lies = w > h;
    if (was && was.lies !== lies && matchMedia("(pointer: coarse)").matches) { // the phone was turned: as near as it was
      view.cam.dist *= least / was.least;
      ctl.limit();
    }
    was = { least, lies };
    dots(1);
    labels.size(w, h, Math.min(devicePixelRatio || 1, 3));
    dirty();
  }
  function scale() {
    const px = view.metres(view.cam.dist), s = $("scale");
    let n = 1;
    for (const k of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000]) if (k / px < 90) n = k;
    const text = n >= 1000 ? n / 1000 + " km" : n + " m", wide = Math.round(n / px);
    if (s.dataset.v === text + wide) return;
    s.dataset.v = text + wide;
    s.replaceChildren(el("span", text));
    s.firstChild.style.minWidth = wide + "px";
  }

  // --- What is where ----------------------------------------------------------------------------------------------
  const FROM = { 1: "Ship sonar, 2012: good to about 0.2 m", 2: "Laser from a plane, 2024: good to about 0.35 m",
    3: "Laser from a plane", 4: "A small gap in the survey, closed from its edges",
    5: "No survey here: a guess between the surveyed depths and the shore", 6: "A coarse grid: an estimate, not a survey",
    7: "No height measured here: the outline is LINZ's, the height a guess", 8: "Lake",
    9: "A rough shape only, from a coarse height model", 10: "Ships' sonar, a depth every 60 to 120 m",
    11: "The world's ocean grid: an estimate, not a survey", 254: "Ship sonar, 1999 to 2004: good to about 1.7 m" };
  // A map with more surveys than one says what each is and where (about.json: surveys, [west, south, east, north, words,
  // kind]): a box speaks for one kind of depth, a ship's unless it says another (6: which coarse grid an estimate is from)
  let surveys = [];
  const whence = (x, y, kind) => {
    const s = surveys.find(q => (q[5] || KIND.SHIP) === kind &&
      x + SCENE.cx >= q[0] && y + SCENE.cy >= q[1] && x + SCENE.cx <= q[2] && y + SCENE.cy <= q[3]);
    return s ? s[4] : FROM[kind];
  };
  // An estimate isn't told to the decimetre, nor is ships' sonar that is good to a metre or two only
  const est = (r, v) => estimated(r.kind) ? "About " + Math.round(v) : inMetres(r.kind) ? String(Math.round(v)) : m1(v);
  const inside = (x, y) => { // the marine reserve
    const r = view.reserve;
    let c = false;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const a = r[i], b = r[j];
      if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
    }
    return c;
  };
  const here = (x, y) => Geo.text(x + SCENE.cx, y + SCENE.cy), at = (x, y) => view.land.at(x + SCENE.cx, y + SCENE.cy);
  const sure = (x, y) => view.land.sure(x + SCENE.cx, y + SCENE.cy);
  const big = (n, what) => {
    const d = el("div", undefined, "big");
    d.append(el("b", n), el("span", what));
    return d;
  };
  const rows = lines => {
    const d = el("div", undefined, "rows");
    for (const [k, v] of Object.entries(lines)) {
      if (!v) continue;
      const q = el("div", v);
      q.dataset.k = k;
      d.append(q);
    }
    return d;
  };
  const row = (...buttons) => {
    const d = el("div", undefined, "row");
    d.append(...buttons.filter(Boolean));
    return d;
  };
  const tideWords = w => (w.h < 0 ? "−" : "") + m1(Math.abs(w.h)) + " m of tide" +
    (w.known ? (w.rising ? ", rising" : ", falling") : " (its mean)");
  const degrees = a => String(Math.round((a * 180 / Math.PI + 720) % 360) % 360).padStart(3, "0") + "°";
  // Where the radio is, a place's distance and bearing (true) from it
  function fromYou(x, y) {
    if (!me || mode !== "radio") return "";
    const d = Math.hypot(x - me.x, y - me.y), f = radio.fix;
    if (d < 5) return "";
    const far = d < 995 ? Math.round(d) + " m" : (d / 1000).toFixed(d < 9950 ? 2 : 1) + " km";
    return far + " from you, at " + degrees(Math.atan2(x - me.x, y - me.y) + Geo.lean(f.lat, f.lon)) + " true";
  }
  // Round the surveys is a plain map of the rest of the island, and nothing more is to be seen of it from close in. Whether
  // r, what the map has at a place (Terrain.at), is of that: as near to it as its own cells are worth is this far off
  const plainAt = r => !!r && r.cell > 16 && (unknown(r.kind) || r.kind === KIND.ROUGH || r.kind === KIND.LAKE);
  const PLAIN_OFF = 15000, PLAIN_TILT = 0.8;
  // The depth or height at a place, in words: r is what the map has there (Terrain.at), more is for the lines under it
  function depth(x, y, r = at(x, y), more = {}) {
    // (the plain map round the surveys, or off it all: where it is, and no more)
    if (!r || unknown(r.kind)) return [rows({ ...more, away: fromYou(x, y), at: here(x, y) })];
    const w = Tide.at(Date.now()), now = w.h - r.h, parts = [], over = v => v - Tide.MEAN;
    const about = r.kind === KIND.ROUGH || r.kind === KIND.LAKE && plainAt(r); // (a height from a coarse model)
    const height = (about ? "About " + Math.round(over(r.h)) : m1(over(r.h))) + " m";
    if (r.kind === KIND.LAKE) parts.push(big(height, "lake level, above the sea"));
    else if (r.h > HIGH_WATER) parts.push(big(height, "above the sea"));
    else if (r.h > 0) {
      parts.push(big(est(r, r.h) + " m", estimated(r.kind) ? "dries at low tide: an estimate" : "dries at low tide"),
        el("p", now > 0 ? "Under " + est(r, now).toLowerCase() + " m of water now." : "Dry now."));
    } else parts.push(big(est(r, -r.h) + " m", estimated(r.kind) ? "deep: an estimate, not a survey" : "deep on the chart"));
    parts.push(rows({ now: r.h <= 0 ? est(r, now) + " m of water now, with " + tideWords(w) : "", ...more,
      away: fromYou(x, y), at: here(x, y), from: whence(x, y, r.kind) }));
    if (r.h <= HIGH_WATER && inside(x, y)) parts.push(el("p", "Marine reserve: no fishing", "no"));
    return parts;
  }

  // --- The card at the bottom -------------------------------------------------------------------------------------
  // What it shows now: "spot" (a tap), "you", "why" (why you aren't on the map), "mine" (places.js), or "" for nothing
  let shows = "";
  function fill(what, parts, close) {
    if (what !== "mine") Places.left();
    const x = button("", close);
    x.id = "shut";
    x.setAttribute("aria-label", "Close");
    x.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    card.setAttribute("aria-live", what === "you" ? "off" : "polite"); // (its figures change each second)
    card.replaceChildren(...parts, x);
    if (shows !== what) card.scrollTop = 0;
    card.hidden = false;
    shows = what;
    hint.classList.add("gone");
    labels.when = 0;
    dirty();
  }
  function shut() {
    Places.left();
    pick = null;
    shows = "";
    card.hidden = true;
    labels.when = 0;
    dirty();
  }
  function closer(x, y) {
    const plain = plainAt(at(x, y));
    follow = null;
    marks();
    ctl.fly({ x, y, z: view.groundAt(x, y, 0) || 0, dist: Math.min(view.cam.dist * 0.4, plain ? PLAIN_OFF : 900),
      tilt: Math.max(view.cam.tilt, plain ? PLAIN_TILT : 1.02) }, 1100);
  }

  let putting = false; // the next tap is where you want to be
  async function tap(px, py) {
    if (!$("panel").hidden || !$("mine").hidden) {
      panel(false);
      Places.panel(false);
      return;
    }
    if (Places.typing) { // the keyboard goes; what was typed stays
      if (document.activeElement) document.activeElement.blur();
      return;
    }
    view.aim();
    if (Places.busy || putting) {
      const h = view.hit(px, py, 0);
      if (!h) return;
      if (putting) put(h[0], h[1]);
      else Places.tapped(h[0], h[1]);
      return;
    }
    // A name or a pin under the finger, your own first; else the ground
    const near = labels.shown.map(s => ({ n: s.n, d: Math.hypot(s.x - px, s.y - py) - (s.n.id === undefined ? 0 : 8) }))
      .filter(s => s.d < 26 && s.n.kind !== "x").sort((a, b) => a.d - b.d)[0];
    if (near && near.n.id !== undefined) {
      if (near.n.id !== "new") Places.card(near.n.id);
      return;
    }
    const h = near ? [near.n.x, near.n.y] : view.hit(px, py, 0);
    if (!h) {
      if (shows !== "you") shut();
      return;
    }
    const p = pick = { x: h[0], y: h[1], z: (at(...h) || { h: 0 }).h, name: near && near.n }, one = JSON.stringify(at(...h));
    spot(p);
    const r = await sure(p.x, p.y); // the finest there is has come
    if (pick !== p || shows !== "spot" || !r || JSON.stringify(r) === one) return;
    p.z = r.h;
    spot(p);
  }
  function spot(p) {
    const n = p.name, r = at(p.x, p.y), title = n && (n.title || n.name), parts = depth(p.x, p.y, r, {
      stands: n && n.stands ? "Stands " + m1(n.stands) + " m above the low ground round it" : "",
      known: n && n.known === 0 ? "No published name found: called after the nearest place" : "" });
    if (n) parts.unshift(el("h2", title + (!n.title && n.second ? " (" + n.second + ")" : "")));
    if (r) {
      parts.push(row(button("Save as a point", () => Places.add(p.x, p.y, title), "go"),
        button("Go closer", () => closer(p.x, p.y)), mode !== "radio" && button("Put me here", () => put(p.x, p.y))));
    }
    fill("spot", parts, shut);
  }

  // --- You --------------------------------------------------------------------------------------------------------
  // At sea you're on the water as it is now, chart datum plus the tide; ashore you're on the ground as the laser
  // measured it. The radio's own height isn't used: a GPS's is often out by more than the depth of a bay
  function settle() {
    const r = at(me.x, me.y), w = Tide.at(Date.now());
    me.floor = r && r.kind !== KIND.BLANK ? r.h : null; // null: how deep it is there isn't known
    me.kind = r ? r.kind : 0;
    me.plain = plainAt(r);
    me.tide = w;
    me.ashore = !!r && r.h > w.h;
    me.z = me.ashore ? r.h : w.h;
  }
  const radio = new Radio(() => api("/api/gps/now", { wait: 4000 }), heard, SCENE);
  // Whether that is on the map, or near enough
  const onMap = ({ x, y }, e = ctl.edge) => e.square ?
    Math.abs(x - e.x) < e.r + 800 && Math.abs(y - e.y) < (e.ry || e.r) + 800 : Math.hypot(x - e.x, y - e.y) < e.r + 800;
  // Ashore away from the surveys, as at home, or on the plain map's sea: there the map doesn't go to you by itself
  const away = r => !r || unknown(r.kind) || r.kind === KIND.ROUGH || r.kind === KIND.LAKE;
  function heard(fresh) {
    if (!ready || !view.land.got) return;
    const f = radio.fix;
    if (fresh && radio.live && wake && mode !== "trip" && onMap(f)) wake.at(f.x, f.y, false);
    if (radio.live && !mode && !hidden && onMap(f)) {
      board(); // (and the map goes there, unless you're busy with it, or it was opened a long way from the water it's for)
      const asked = shows === "why";
      if (performance.now() - touched > 8000 && (asked || !shows && !away(at(me.x, me.y)))) centre();
      else if (asked) you();
    } else if (mode === "radio") {
      if (radio.live && !onMap(f)) leave();
      else {
        const lost = !radio.live && radio.age(performance.now()) > 5;
        if (me.lost !== lost) dirty();
        me.lost = lost;
        if (fresh) {
          view.land.hold(f.x + SCENE.cx, f.y + SCENE.cy);
          sail();
        }
      }
    }
    if (shows === "you") live();
    else if (shows === "why") why();
  }
  // On the map where the radio is
  function board() {
    const a = radio.at;
    pick = null;
    hidden = false;
    mode = "radio";
    me = { x: a.x, y: a.y, heading: a.heading, going: radio.fix.going, lost: false };
    drawn = null;
    view.land.hold(a.x + SCENE.cx, a.y + SCENE.cy);
    settle();
    marks();
    sail();
  }
  // While the radio is on the move, or the map is catching up with it: a picture for every half dot anything moves, and
  // none for a boat that lies still
  let drawn = null;
  function sail() {
    if (sailing) return;
    sailing = true;
    let then = 0;
    const step = now => {
      if (mode !== "radio") { sailing = false; dirty(); return; }
      const dt = then ? Math.min(0.1, (now - then) / 1000) : 0, c = view.cam, on = radio.step(now, dt), a = radio.at;
      then = now;
      Object.assign(me, { x: a.x, y: a.y, heading: a.heading, going: radio.fix.going });
      const more = chase(dt), px = view.metres(c.dist), was = drawn;
      const far = was ? Math.hypot(c.x - was.x, c.y - was.y) / px + Math.abs(wrap(c.yaw - was.yaw)) * 300 +
        Math.hypot(a.x - was.ax, a.y - was.ay) / px + Math.abs(a.heading - was.h) * 15 : 1;
      if (far > 0.5) {
        drawn = { x: c.x, y: c.y, yaw: c.yaw, ax: a.x, ay: a.y, h: a.heading };
        dirty();
      }
      if (on || more || !dt) { requestAnimationFrame(step); return; }
      sailing = false; // (a moment later still() sharpens the last of them)
    };
    requestAnimationFrame(step);
  }
  // The map goes with you, eased, so neither a new position nor a turn jerks it. -> true while it's still catching up
  function chase(dt) {
    if (!follow) return false;
    if (ctl.p.size || ctl.run) return true;
    const c = view.cam, z = me.z * view.stretch;
    follow.soft = Math.min(1, follow.soft + dt * 0.7);
    const q = Math.min(1, dt * 1.6 * follow.soft), off = [me.x - c.x, me.y - c.y, z - c.z], from = { ...c };
    c.x += off[0] * Math.min(1, q * 3);
    c.y += off[1] * Math.min(1, q * 3);
    c.z += off[2] * Math.min(1, q * 2);
    if (follow.turn && me.going && me.heading !== null) { // (a degree or two of a GPS's wobble doesn't turn it)
      const turn = wrap(me.heading - c.yaw);
      if (Math.abs(turn) > 0.07) follow.turning = true;
      if (Math.abs(turn) < 0.01) follow.turning = false;
      if (follow.turning) c.yaw += turn * q;
    } else follow.turning = false;
    if (mode === "trip" && !follow.mine) {
      c.dist *= Math.pow(780 / c.dist, q);
      c.tilt += (1.13 - c.tilt) * q;
    }
    ctl.limit();
    // (at the edge of the map it can't come any nearer)
    const px = view.metres(c.dist), moved = Math.hypot(c.x - from.x, c.y - from.y, c.z - from.z);
    return !!follow.turning || Math.hypot(...off) > 0.6 * px && (moved > 0.002 * px || follow.soft < 0.3);
  }
  function centre() {
    const turn = mode !== "put";
    follow = { turn, soft: 0 };
    ctl.fly({ x: me.x, y: me.y, z: me.z * view.stretch, dist: Math.min(view.cam.dist, me.plain ? PLAIN_OFF : 1100),
      tilt: Math.max(view.cam.tilt, me.plain ? PLAIN_TILT : 1.05), yaw: turn && me.going && me.heading !== null ? me.heading : undefined },
      mode === "trip" ? 1 : 1100, () => { if (mode === "radio") sail(); });
    you();
  }
  const marks = () => $("gps").setAttribute("aria-pressed", String(!!follow));
  function put(x, y) {
    stop();
    putting = false;
    pick = null;
    follow = null;
    mode = "put";
    const m = me = { x, y, heading: view.cam.yaw, going: false };
    settle();
    you();
    sure(x, y).then(() => { if (me === m && shows === "you") you(); });
  }
  // Off the map: the radio has gone too far away; or by hand, and then (hide) the radio doesn't put you back by itself
  function leave(byHand, hide) {
    stop();
    me = mode = follow = null;
    hidden = !!hide;
    marks();
    if (shows === "you") {
      if (byHand) shut();
      else why();
    }
    dirty();
  }

  const long = s => s < 90 ? Math.round(s) + " seconds" : s < 5400 ? Math.round(s / 60) + " minutes" :
    Math.round(s / 3600) + " hours";
  const REASON = { off: "the radio's link isn't running on the Pi", "no cable": "the radio isn't on the cable",
    looking: "the radio isn't answering", "no answer": "the radio isn't answering", connected: "the radio has no GPS signal",
    lost: "the Pi isn't answering" };
  // The figures under you: the big one, what it is, and the lines under it
  function figures() {
    const lines = { how: "", warn: "", go: "", sats: "", at: here(me.x, me.y) }, f = radio.fix;
    if (mode === "trip") lines.go = "12 knots, heading " + degrees(me.heading) + " (pretend, at 8 times the speed)";
    if (mode === "radio") {
      const kn = Math.round(f.kmh / 1.852);
      if (me.lost) {
        const age = radio.age(performance.now());
        lines.warn = "This is where you were " + long(age) + " ago: " + (REASON[radio.state] || "no new position") + ".";
      } else {
        lines.go = !f.going ? "Not moving" : kn + (kn === 1 ? " knot" : " knots") + ", heading " +
          degrees(f.course * Math.PI / 180) + " true";
        if (f.hdop >= 4) lines.warn = "The radio's position is rough just now: it could be well out.";
        if (f.sats) lines.sats = f.sats + " satellites";
      }
    }
    // (on the plain map round the surveys. The tide is Tauranga's, and not that of the other coasts: nothing is said of it)
    if (!me.kind || unknown(me.kind)) {
      return { big: !me.kind ? "Off the map" : me.kind === KIND.BARE ? "Ashore" : "At sea", what: "", lines };
    }
    if (me.ashore) {
      const lake = me.kind === KIND.LAKE, high = me.z - Tide.MEAN;
      lines.how = me.kind === KIND.ISLET ? "This islet's height is a guess" : lake ? "" :
        me.kind === KIND.ROUGH ? "The land here is a rough shape only" : "Standing on the laser-measured ground";
      return { big: (me.kind === KIND.ROUGH || me.plain ? "About " + Math.round(high) : m1(high)) + " m",
        what: "above the sea: you're " + (lake ? "on a lake" : "ashore"), lines };
    }
    const guess = me.kind === KIND.GUESS, rough = estimated(me.kind), round = inMetres(me.kind);
    const m = v => rough ? "about " + Math.round(v) : round ? String(Math.round(v)) : m1(v), down = me.z - me.floor;
    if (guess && !lines.warn) lines.warn = "No survey here: a guess between the surveyed depths and the shore";
    // (over an estimate that is said even when the radio's position is rough too: it is the depth that can't be trusted)
    if (rough) {
      lines.warn = (lines.warn ? lines.warn + " " : "") +
        "The depth here is an estimate from a coarse grid, not a survey: the real depth can be metres out.";
    }
    lines.how = (me.floor > 0 ? "Dries " + m(me.floor) + " m at low tide; " : m(-me.floor) + " m on the chart + ") +
      tideWords(me.tide);
    return { big: (rough ? "About " + Math.round(down) : round ? Math.round(down) : (guess ? "About " : "") + m1(down)) + " m",
      what: "from you to the sea floor", lines,
      no: inside(me.x, me.y) };
  }
  // Your card
  let made = ""; // which lines and buttons it has
  const parted = t => [mode, !!follow, !!t.no, radio.live && onMap(radio.fix), ...Object.keys(t.lines).filter(k => t.lines[k])].join();
  function you() {
    settle();
    pick = null;
    const t = figures(), parts = [big(t.big, t.what), rows(t.lines)], buttons = [];
    if (t.no) parts.push(el("p", "Marine reserve: no fishing", "no"));
    if (!follow) buttons.push(button("Centre", centre, "go"));
    if (mode === "radio") {
      buttons.push(button("Save this spot", () => Places.add(me.x, me.y)), button("Hide me", () => leave(true, true)));
    } else {
      if (radio.live && onMap(radio.fix)) buttons.push(button("Use the radio", () => { stop(); board(); centre(); }));
      if (mode === "put") buttons.push(button("Practice trip", trip));
      else buttons.push(button("Stop", () => { stop(); mode = "put"; me.going = false; follow = null; you(); }));
      buttons.push(button("Remove", () => leave(true)));
    }
    parts.push(row(...buttons));
    marks();
    made = parted(t);
    fill("you", parts, () => {
      shows = "";
      card.hidden = true;
      labels.when = 0;
      dirty();
    });
  }
  // The same card with its figures kept up to date, without making its buttons afresh under a finger
  function live() {
    settle();
    const t = figures();
    if (parted(t) !== made) { you(); return; }
    card.querySelector(".big b").textContent = t.big;
    card.querySelector(".big span").textContent = t.what;
    for (const q of card.querySelector(".rows").children) {
      if (q.textContent !== t.lines[q.dataset.k]) q.textContent = t.lines[q.dataset.k];
    }
  }
  // Why you aren't on the map, and what to do about it
  const WHY = {
    off: ["The radio's link isn't running on the Pi", "Start it in More, Weather station: it looks after the cable."],
    "no cable": ["The radio isn't on the cable", "Plug its programming cable into the Pi, and this map follows it."],
    looking: ["Asking the radio where it is…", "This takes a few seconds."],
    "no answer": ["The radio isn't answering", "The cable is in. Is the radio on, and its plug pushed all the way in?"],
    connected: ["The radio has no position yet", "Give it a clear view of the sky for a minute or two."],
    lost: ["The Pi isn't answering", "Are you still on its Wi-Fi?"]
  };
  function why() {
    let [head, text] = WHY[radio.state] || WHY.looking;
    const f = radio.fix;
    if (radio.live && !onMap(f)) {
      const x = f.x - ctl.edge.x, y = f.y - ctl.edge.y, km = Math.round(Math.hypot(x, y) / 1000);
      const way = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
      head = "You're off this map";
      text = `The radio is ${km} km ${way[Math.round(Math.atan2(x, y) / (Math.PI / 4) + 8) % 8]} of ` +
        `${SCENE.open ? "the middle of this map" : "the island"}. ` +
        "The map goes with you by itself once you're out there.";
    } else if (radio.live) {
      board();
      centre();
      return;
    }
    const same = q => card.querySelector(q[0]).textContent === q[1];
    if (shows === "why" && [["h2", head], ["p", text]].every(same)) return;
    fill("why", [el("h2", head), el("p", text), row(button("Take a practice trip", trip),
      button("Tap where I am", () => {
        shut();
        putting = true;
        say("Tap the map where you want to be", 8000);
      }))], shut);
  }

  // The practice trip: round the island at eight times 12 knots, along a smooth line through these places
  const PATH = [[-37.3131, 176.2592], [-37.3115, 176.2650], [-37.3090, 176.2800], [-37.3045, 176.2875],
    [-37.2930, 176.2935], [-37.2829, 176.3030], [-37.2760, 176.2900], [-37.2660, 176.2810], [-37.2594, 176.2697],
    [-37.2620, 176.2560], [-37.2660, 176.2400], [-37.2730, 176.2265], [-37.2860, 176.2215], [-37.2995, 176.2250],
    [-37.3080, 176.2400], [-37.3135, 176.2520]];
  // -> a function of the seconds gone by since it was last asked: {x, y, heading}
  function walker() {
    const pts = PATH.map(q => Geo.toXY(...q)).map(q => [q[0] - SCENE.cx, q[1] - SCENE.cy]), n = pts.length, line = [];
    for (let i = 0; i < n; i++) {
      const [a, b, c, d] = [n - 1, 0, 1, 2].map(k => pts[(i + k) % n]);
      for (let k = 0; k < 40; k++) {
        const t = k / 40;
        line.push([0, 1].map(j => 0.5 * (2 * b[j] + (c[j] - a[j]) * t + (2 * a[j] - 5 * b[j] + 4 * c[j] - d[j]) * t * t +
          (3 * b[j] - a[j] - 3 * c[j] + d[j]) * t * t * t)));
      }
    }
    const next = i => line[(i + 1) % line.length], len = i => Math.hypot(next(i)[0] - line[i][0], next(i)[1] - line[i][1]);
    let i = 0, gone = 0, heading = null;
    return dt => {
      gone += 6.17 * 8 * dt;
      while (gone > len(i)) {
        gone -= len(i);
        i = (i + 1) % line.length;
      }
      const a = line[i], b = next(i), k = gone / Math.max(1e-6, len(i)), want = Math.atan2(b[0] - a[0], b[1] - a[1]);
      heading = heading === null ? want : heading + wrap(want - heading) * Math.min(1, dt * 5);
      return { x: a[0] + (b[0] - a[0]) * k, y: a[1] + (b[1] - a[1]) * k, heading };
    };
  }
  let tripping = null;
  function trip() {
    stop();
    pick = null;
    const walk = walker(), t = tripping = {};
    let then = 0, told = 0;
    if (wake) wake.drop(); // (what the radio said so far is in the Pi's copy, or will be)
    mode = "trip";
    me = { ...walk(0), going: true };
    follow = { turn: true, soft: 0 };
    you();
    const step = now => {
      if (tripping !== t) return;
      const dt = then ? Math.min(0.1, (now - then) / 1000) : 0, first = !then;
      then = now;
      Object.assign(me, walk(dt));
      settle();
      if (wake) wake.at(me.x, me.y, first);
      chase(dt);
      if (now - told > 250) {
        told = now;
        if (shows === "you") live();
      }
      dirty();
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function stop() {
    if (tripping && wake) wake.drop(); // a practice trip's line goes with it
    tripping = null;
  }

  // --- Buttons ----------------------------------------------------------------------------------------------------
  const panel = on => {
    $("panel").hidden = !on;
    $("open").setAttribute("aria-expanded", String(on));
    if (on) tideText();
    if (on && wake) wake.load(); // (today's may have grown)
    labels.when = 0;
    dirty();
  };
  function tideText() {
    const w = Tide.at(Date.now()), when = t => new Date(t).toLocaleTimeString("en-NZ",
      { hour: "numeric", minute: "2-digit", timeZone: "Pacific/Auckland" });
    $("tide").textContent = w.known ? `The sea is ${m1(w.h)} m above chart datum now, ${w.rising ? "rising" : "falling"} ` +
      `to ${m1(w.next.h)} m at ${when(w.next.t)}, then ${m1(w.after.h)} m at ${when(w.after.t)}. Worked out from LINZ's ` +
      "Tauranga tides and moved to the open coast at Moturiki, the nearest place LINZ gives a correction for. Swell and " +
      "weather aren't in it." :
      `The tide didn't load, so the sea is drawn at its mean, ${m1(Tide.MEAN)} m above chart datum.`;
  }
  // The whole island again, from wherever you've got to
  function whole(fly = true) {
    const c = start();
    c.z *= view.stretch;
    ctl.home = { ...c };
    if (!fly) { Object.assign(view.cam, c); return; }
    follow = null;
    marks();
    if (shows === "you") you();
    ctl.travel(c);
  }
  // The places to go to and the wrecks, at the top of the Layers list: a tap flies there, and the whole-view button comes
  // back to it
  function go() {
    const line = (name, says, here, f) => {
      const b = el("button", undefined, "line"), w = el("span");
      w.append(el("b", name), el("small", says || ""));
      b.append(w);
      b.setAttribute("aria-pressed", String(here));
      b.addEventListener("click", () => {
        f();
        keep();
        go();
        panel(false);
        whole();
      });
      return b;
    };
    $("go").hidden = sites.length < 2;
    $("golist").replaceChildren(...sites.map((p, i) => line(p[0], p[1], i === site && !wreck, () => {
      site = i;
      wreck = null;
    })));
    $("wreckhead").hidden = !sunk.length;
    $("wrecklist").replaceChildren(...sunk.map(w => line(w.name, w.says, w === wreck, () => { wreck = w; })));
  }
  function wire() {
    $("all").addEventListener("click", () => whole());
    $("open").addEventListener("click", () => {
      Places.panel(false);
      panel($("panel").hidden);
    });
    $("in").addEventListener("click", () => ctl.zoom(0.55));
    $("out").addEventListener("click", () => ctl.zoom(1.8));
    $("north").addEventListener("click", () => {
      if (follow) follow.turn = false;
      else ctl.grip();
      ctl.fly({ yaw: 0 }, 600);
    });
    $("flat").addEventListener("click", () => {
      if (follow) follow.mine = true;
      else ctl.grip();
      ctl.fly({ tilt: view.cam.tilt < 0.12 ? 1.0 : 0 }, 800);
    });
    $("gps").addEventListener("click", () => {
      putting = false;
      if (me && !follow) centre();
      else if (me) {
        // A second tap lets the map go: you stay on it, and it stops going after you (your card then has Centre on it again)
        follow = null;
        marks();
        if (shows === "you") you();
        dirty();
      } else {
        hidden = false;
        why();
      }
    });
    for (const k of ["bed", "shade", "lines", "spots", "names", "places", "reserve", "water", "real"]) {
      $("s-" + k).checked = show[k];
      $("s-" + k).addEventListener("change", e => {
        show[k] = e.target.checked;
        keep();
        if (k === "places") Places.pins();
        if (k === "real") hues();
        labels.when = 0;
        dirty();
      });
    }
    const s = $("stretch"), set = v => {
      view.cam.z *= v / view.stretch;
      view.stretch = v;
      $("stretchv").textContent = v + "×";
      ctl.limit();
      dirty();
    };
    s.value = kept.stretch || 2;
    set(+s.value || 2);
    s.addEventListener("input", () => set(+s.value));
    s.addEventListener("change", keep);
    document.addEventListener("keydown", e => {
      if (e.key !== "Escape") return;
      if (!$("panel").hidden || !$("mine").hidden) {
        panel(false);
        Places.panel(false);
      } else if (!card.hidden) $("shut").click();
    });
    $("hues").replaceChildren(...Object.entries(COLOURS).map(([k, c]) => {
      const b = el("button", c.name);
      b.dataset.k = k;
      b.addEventListener("click", () => {
        colours = k;
        keep();
        hues();
      });
      return b;
    }));
    hues();
  }
  // The map in the colours chosen: the ground, the lines over it, the names, and the key to the depths
  function hues() {
    setColours(colours);
    document.body.classList.toggle("light", colours !== "dark");
    for (const b of $("hues").children) b.setAttribute("aria-pressed", String(b.dataset.k === colours));
    $("key").replaceChildren(...["0", "2", "5", "10", "20", "30", "50+"].map((t, i) => {
      const d = el("div"), c = el("i");
      c.style.cssText = `display:block;background:rgb(${PAL.tints[i + 1]});border-top-color:rgb(${PAL.ink})`;
      d.append(c, el("span", t));
      return d;
    }));
    if (view) {
      // (tracks on land that isn't in its real colours: dark on the pale land of the sunlight sets)
      if (view.lines[0]) view.lines[0].colour = show.real || colours === "dark" ? PAL.track : [0.30, 0.20, 0.10, 0.9];
      for (const l of view.lines) if (l.shore) l.colour = PAL.shore;
    }
    if (wake) {
      wake.hue();
      wake.list();
    }
    if (labels) labels.recolour();
    dirty();
  }

  // --- The map from the Pi ----------------------------------------------------------------------------------------
  const get = async name => {
    const r = await fetch(folder + name);
    if (!r.ok) throw new Error(name + ": " + r.status);
    return r.json();
  };
  // The Pi hasn't got it: how the fetch goes, until it has
  function none(j) {
    const f = j.fetch, left = $("nonesay"), bar = $("nonebar");
    $("none").hidden = false;
    $("get").disabled = f.running || j.read_only || !j.size;
    $("get").hidden = f.running || !j.size;
    bar.hidden = !f.running;
    if (f.running && f.total) bar.firstChild.style.width = 100 * f.done / f.total + "%";
    left.className = f.error && !f.running ? "bad" : "";
    left.textContent = f.running ? `Getting it: ${mb(f.done)} of ${mb(f.total)} MB` :
      j.read_only ? "The Pi's SD card is read-only: undo that first (the README says how), then get the map." :
        !j.size ? "This version of the Pi doesn't come with one. Update the Pi in More, Raspberry Pi." :
          f.error ? f.error + "." : "";
    const how = `It's ${mb(j.size)} MB. The Pi gets it by itself while it has the internet: plug it into your router by ` +
      "Ethernet. After that it works anywhere.";
    if (!f.running && !j.read_only && j.size) left.textContent += (left.textContent ? " " : "") + how;
  }
  $("get").addEventListener("click", async () => {
    $("get").disabled = true;
    try { none({ ...await api("/api/maps/3d/fetch", { method: "POST" }), read_only: false }); } catch (e) { say(e.message); }
  });
  async function wanted() {
    for (;;) {
      let j = null;
      try { j = await api("/api/maps/3d"); } catch (e) { if ($("none").hidden) throw e; }
      if (j && j.map) {
        $("none").hidden = true;
        return j.map;
      }
      if (j) none(j);
      await new Promise(ok => setTimeout(ok, 1200));
    }
  }
  // The walking tracks: laid on the ground as it is known so far, a dash every 13 m
  function drape() {
    tracks.old = false;
    const out = [], put = (x, y) => {
      const r = view.land.at(x, y);
      out.push(x - SCENE.cx, y - SCENE.cy, r ? r.h + 0.7 : 0);
    };
    for (const l of tracks) {
      for (let i = 1; i < l.length; i++) {
        const a = l[i - 1], b = l[i], n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / 13));
        for (let k = 0; k < n; k++) {
          for (const q of [k / n, (k + 0.62) / n]) put(a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q);
        }
      }
    }
    view.lines[0].data = new Float32Array(out);
    view.lines[0].fresh = true;
  }
  // Its names, soundings and lines: any that don't come are left out
  async function dress() {
    const files = ["names", "pinnacles", "reserve", "tides", "tracks", "sources", "shore"];
    const [names, tops, reserve, tides, walks, sources, shore] = await Promise.all(files.map(f =>
      get(f + ".json").catch(e => { console.warn(e); return []; })));
    const from = (x, y) => ({ x: x - SCENE.cx, y: y - SCENE.cy });
    Tide.load(tides);
    view.reserve = reserve.map(q => [q[1] - SCENE.cx, q[2] - SCENE.cy]);
    // (a reef that has a top of its own is named there)
    const all = names.filter(q => !tops.some(p => p[0] && p[0] === q[0])).map(([name, second, x, y, kind, rank, far]) =>
      ({ name, second, ...from(x, y), kind, rank, far, main: kind === "i" && rank === 0, shown: () => show.names }));
    for (const [name, known, x, y, d, stands, rank] of tops) {
      const second = (d < 31 ? d.toFixed(1) : String(Math.floor(d))) + " m";
      all.push({ name: name ? "▲ " + name : "▲", second, title: name || "A pinnacle", known, ...from(x, y), kind: "p", rank, stands,
        shown: () => show.names || show.spots });
    }
    if (reserve.length) {
      all.push({ name: "Tūhua Marine Reserve", second: "No fishing", ...from(...Geo.toXY(-37.2578, 176.2520)), kind: "x",
        rank: 0, shown: () => show.reserve });
    }
    labels.names = all;
    sunk = all.filter(n => / wreck$/.test(n.title || n.name)).map(n => {
      const title = n.title || n.name, [says, dist, yaw, tilt] = WRECKS[title] || [n.second, 1200, 0.4, 0.95];
      return { title, name: title.slice(0, -6), says, x: n.x, y: n.y, dist, yaw, tilt };
    }).sort((a, b) => a.name.localeCompare(b.name));
    go();
    tracks = walks;
    tracks.old = true;
    view.lines.push({ data: null, colour: PAL.track, width: 1.5, near: 0.0005, upto: 6500, shown: () => show.names },
      ...View.coast(shore, HIGH_WATER + 0.3, { colour: PAL.shore, width: 1.7, near: 0.0004, shown: () => true, shore: true }));
    if (!wake) {
      // (the map itself in degrees: the days of the radio's track that come onto it are the ones drawn and listed)
      const ll = [[0, 0], [1, 0], [0, 1], [1, 1]].map(c => Geo.toLL(SCENE.x + c[0] * SCENE.side, SCENE.y + c[1] * SCENE.side));
      const box = [Math.min(...ll.map(q => q[0])), Math.min(...ll.map(q => q[1])), Math.max(...ll.map(q => q[0])),
        Math.max(...ll.map(q => q[1]))];
      const store = new Track.Pi(api, (lat, lon) => {
        const q = Geo.toXY(lat, lon);
        return [q[0] - SCENE.cx, q[1] - SCENE.cy];
      }, box);
      wake = new Track.Layer({ store, view, show, keep, dirty, say, panel: $("panel"), after: "s-places", colours: () => colours,
        middle: SCENE, every: 30,
        none: "No track on this map yet. With the radio on its cable the Pi copies the radio's own track by itself, and " +
          "each day you were out here shows as a line on the water.",
        note: "The radio's own track, a day at a time: the days of it that come onto this map, the same ones as on the " +
          "Pi's GPS page. Behind you the line is carried on from where the radio says you are, until the Pi has copied " +
          "that stretch." });
    }
    hues();
    view.edged = sources.some(q => /NIWA/.test(q[0]));
    $("sources").replaceChildren(...sources.map(([a, b]) => {
      const q = el("p");
      q.append(el("b", a), " " + b);
      return q;
    }));
    labels.when = 0;
    dirty();
  }
  function lights() { // the phone's graphics chip: its memory can be taken away while the page is in the background
    let lost = 0;
    $("gl").addEventListener("webglcontextlost", e => {
      e.preventDefault();
      ready = false;
      say("The phone took the picture away to save memory. Bringing it back…", 60000);
      lost = setTimeout(() => sorry("The 3D picture stopped, most likely for lack of memory. Close other tabs or apps and " +
        "reload this page."), 8000);
    });
    $("gl").addEventListener("webglcontextrestored", () => {
      clearTimeout(lost);
      view.land.keep = Math.max(30, Math.round(view.land.keep * 0.6));
      view.restore();
      ready = true;
      hint.classList.add("gone");
      fit();
    });
  }
  (async () => {
    let its;
    try { its = await wanted(); } catch (e) { sorry(e.message + " Then reload this page."); return; }
    $("place").textContent = its.title || "";
    folder = "/maps/3d/" + its.v + "/";
    let about = {};
    try { about = await get("about.json"); } catch (e) { console.warn(e); }
    setWorld(about.world);
    sites = about.places || [];
    surveys = about.surveys || [];
    // (the place is kept by its name, so a list that grows doesn't move it. It was kept by its number, when all that was
    // surveyed was the sixth; and that was called Coromandel to Tauranga until it went on to White Island)
    const was = kept.at || (kept.site === 5 ? "Coromandel to Tauranga" : (sites[kept.site | 0] || [])[0]);
    const now = was === "Coromandel to Tauranga" ? "Coromandel to White Island" : was;
    site = Math.max(0, sites.findIndex(p => p[0] === now));
    try {
      view = new View($("gl"), folder + "t/", () => {
        labels.stale();
        if (tracks.length) tracks.old = true;
        if (wake) wake.ground();
        if (view.land.failed > 5 && !view.land.told) say("The Pi isn't answering. Are you still on its Wi-Fi?", 8000);
        view.land.told = view.land.failed > 5;
        dirty();
      });
    } catch (e) {
      sorry(e.message === "webgl2" ? "This browser can't draw 3D here. Try it in Safari or Chrome, up to date." :
        "The 3D picture couldn't start: " + e.message);
      return;
    }
    labels = new Labels($("ink"), view);
    labels.again = again;
    lights();
    ctl = new Controls(map, view, { change: dirty, tap, grab: how => {
      touched = performance.now();
      hint.classList.add("gone");
      if (!follow) return;
      if (how === "drag") {
        follow = null;
        marks();
        if (shows === "you") you();
      } else {
        follow.mine = true;
        if (how === "turn") follow.turn = false;
      }
    } });
    if (SCENE.open) ctl.far = about.world.far || Math.max(16500, SCENE.side * 0.47);
    // (how far the view may be taken: a ring round all that the map draws, or an oblong that far each way, and ry up and down)
    const ring = about.world && about.world.ring;
    if (ring) ctl.edge = { x: ring[0] - SCENE.cx, y: ring[1] - SCENE.cy, r: ring[2], square: !!ring[3], ry: ring[4] };
    go();
    Places.attach({ api, labels, show, card, el, button, fill: (parts, close) => fill("mine", parts, close), shut, say, dirty,
      pick: p => { pick = p; }, depth, sure, closer, others: () => panel(false), look: q => {
        follow = null;
        marks();
        const plain = plainAt(at(q.x, q.y));
        ctl.fly({ x: q.x, y: q.y, z: view.groundAt(q.x, q.y, 0) || 0, dist: Math.min(view.cam.dist, plain ? PLAIN_OFF : 1500),
          tilt: Math.max(view.cam.tilt, plain ? PLAIN_TILT : 0.95) }, 1000);
      } });
    wire();
    fit();
    whole(false);
    new ResizeObserver(fit).observe(map);
    say("Loading the sea floor…", 60000);
    try { view.land.index(await get("tiles.json")); } catch (e) {
      sorry("The map didn't load. Are you still on the Pi's Wi-Fi? Reload this page to try again.");
      return;
    }
    ready = true;
    dirty();
    await dress();
    const greet = () => {
      if (view.land.got < 6 || view.missing) { setTimeout(greet, 150); return; }
      hint.classList.add("gone");
      radio.start();
      kept.visits = (kept.visits || 0) + 1;
      keep();
      if (kept.visits > 3) return;
      say(matchMedia("(pointer: coarse)").matches ? "One finger moves it. Two fingers pinch, turn and tilt. Tap for the depth." :
        "Drag to move, right-drag to turn and tilt, scroll to zoom. Click for the depth.", 9000);
    };
    greet();
    labels.spots = (await get("spots.json").catch(e => { console.warn(e); return []; })).map(([x, y, d, rank, whole]) =>
      ({ x: x - SCENE.cx, y: y - SCENE.cy, d, rank, whole }));
    labels.when = 0;
    dirty();
    setInterval(() => { // the tide goes on
      if (document.hidden) return;
      if (shows === "you" && mode === "put") live();
      if (!$("panel").hidden) tideText();
      dirty();
    }, 20000);
  })().catch(e => {
    console.error(e);
    sorry("Something went wrong starting the map: " + e.message);
  });

  // For trying it from outside
  window.sea3d = { pace, radio, show, tap, get view() { return view; }, get ctl() { return ctl; }, get labels() { return labels; },
    get me() { return me; }, get mode() { return mode; }, get follow() { return follow; }, get pick() { return pick; },
    get wake() { return wake; },
    get shows() { return shows; }, get coarse() { return coarse; }, get sailing() { return sailing; }, dirty, trip, put };
}
