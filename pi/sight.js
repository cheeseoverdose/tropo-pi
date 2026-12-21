// sight.js - the Sight page (sight.html, More > Ballistics): the phone's rear camera with a reticle, and the bearing
// and the angle up or down to what the reticle covers, from the phone's motion sensors and compass. Send averages them
// over a second and a half and hands them to the Pi (POST /api/ballistics/aim), which makes the bearing true and sends
// both to the radio's ballistic calculator (with the radio away, to the Pi's own copy of it: they go to the radio when
// it's back). While a rangefinder is connected to the Pi its angle is the one used: the phone's is shown, not sent.
//
// The sensors: the W3C angles alpha, beta, gamma (intrinsic Z-X'-Y''), alpha from magnetic north where the browser
// gives it so (Android Chrome: deviceorientationabsolute); an iPhone's alpha counts from wherever it faced at the start,
// so its compass heading (webkitCompassHeading) puts it on north. The line of sight is the camera's, out of the back of
// the phone, whichever way up the phone is held; calibration takes out the camera's own tilt in the phone and a bearing
// error, both kept on this phone. The arithmetic is lib, for the tests (tests/test_sight_js.py, with node).
(function () {
"use strict";

const R = Math.PI / 180;

function wrap360(d) {
  d %= 360;
  return d < 0 ? d + 360 : d;
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

// The phone's frame to the earth's (x east, y north, z up) for alpha, beta, gamma: R = Rz(alpha) Rx(beta) Ry(gamma)
function matrix(alpha, beta, gamma) {
  const a = alpha * R, b = beta * R, g = gamma * R;
  const ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b), cg = Math.cos(g), sg = Math.sin(g);
  return [
    [ca * cg - sa * sb * sg, -sa * cb, ca * sg + sa * sb * cg],
    [sa * cg + ca * sb * sg, ca * cb, sa * sg - ca * sb * cg],
    [-cb * sg, sb, cb * cg],
  ];
}

// The line of sight in the earth's frame: out of the back of the phone (-z), tilted toward the phone's top by the
// camera's own tilt in it (degrees, from the calibration)
function sightVector(alpha, beta, gamma, tilt) {
  const m = matrix(alpha, beta, gamma), t = (tilt || 0) * R;
  const d = [0, Math.sin(t), -Math.cos(t)];
  return [0, 1, 2].map(i => m[i][0] * d[0] + m[i][1] * d[1] + m[i][2] * d[2]);
}

// A line's bearing (clockwise from where alpha counts from) and its angle above level, degrees; how level it is
// (1 level, 0 straight up or down: no bearing there)
function angles(v) {
  const h = Math.hypot(v[0], v[1]);
  return { bearing: wrap360(Math.atan2(v[0], v[1]) / R), angle: Math.atan2(v[2], h) / R, level: h };
}

function camera(alpha, beta, gamma) {
  return angles(sightVector(alpha, beta, gamma, 0));
}

// An iPhone's alpha from north: its compass heading is the turn about the vertical left once the tilt is taken out
// the shortest way, which is the camera's bearing plus its roll about the line of sight (measured on an iPhone:
// AR.js locar, pull request 39), so alpha = 360 - heading - 2 atan2(sin(beta/2) sin(gamma/2), cos(beta/2) cos(gamma/2))
function iosAlpha(heading, beta, gamma) {
  const b = beta * R / 2, g = gamma * R / 2;
  return wrap360(360 - heading - 2 * Math.atan2(Math.sin(b) * Math.sin(g), Math.cos(b) * Math.cos(g)) / R);
}

// Lines averaged: the mean's angles and how far the lines lay from it (the root mean square, degrees)
function meanVector(vs) {
  const s = [0, 0, 0];
  for (const v of vs)
    for (let i = 0; i < 3; i++) s[i] += v[i];
  const n = Math.hypot(s[0], s[1], s[2]);
  if (!vs.length || n === 0)
    return null;
  const m = s.map(x => x / n);
  let sq = 0;
  for (const v of vs) {
    const c = clamp(v[0] * m[0] + v[1] * m[1] + v[2] * m[2], -1, 1);
    sq += Math.acos(c) ** 2;
  }
  return Object.assign(angles(m), { v: m, spread: Math.sqrt(sq / vs.length) / R, n: vs.length });
}

// The camera's tilt in the phone (toward its top) from one mark sighted twice, the phone upright and then upside down
// about the line of sight: without the calibration the line out of the back reads low by the tilt upright and high
// by it upside down
function tiltFromFlip(upright, upsideDown) {
  return (upsideDown - upright) / 2;
}

function fmtBearing(b) {
  const t = Math.round(wrap360(b) * 10) / 10;
  return (t >= 360 ? 0 : t).toFixed(1).padStart(5, "0") + "\u00b0";
}

function fmtAngle(a) {
  const t = Math.round(a * 10) / 10;
  return (t > 0 ? "+" : t < 0 ? "\u2212" : "") + Math.abs(t).toFixed(1) + "\u00b0";
}

const lib = { matrix, sightVector, angles, camera, iosAlpha, meanVector, tiltFromFlip, wrap360, fmtBearing, fmtAngle };
if (typeof module !== "undefined" && module.exports)
  module.exports = { lib };
if (typeof window === "undefined")
  return;

// --- The page ---

const $ = id => document.getElementById(id);
const CAL_KEY = "tramper-sight-cal";
const TICK_MS = 20;             // the readings are sampled this often (see tick)
const SMOOTH = 0.12;            // the readout's share of each sample (about a sixth of a second)
const SEND_MS = 1500;           // Send averages this long
const STILL_MS = 500;           // the steadiness shown: over this long

let cal = { tilt: 0, bearing: 0 };
try {
  cal = Object.assign(cal, JSON.parse(localStorage.getItem(CAL_KEY) || "{}"));
} catch (e) { /* private browsing, or never set */ }

const S = {
  ori: null,                    // the newest reading: {alpha (from north), beta, gamma, acc}
  shown: null,                  // the readout's smoothed line
  recent: [],                   // [time, line, the line out of the back untilted, the phone's top up] of the last STILL_MS
  collect: null,                // Send's samples while it averages
  decl: null, declFrom: null,   // the declination, degrees east, and whose position it is for
  phonePos: null,               // the phone's own position, when the Pi had none
  status: null,                 // GET /api/ballistics
  zoom: 1, track: null, hwZoom: null,
  lastSeq: null, lastSent: null,
  absolute: false,
  flip: null,                   // the angle calibration's first sighting: {angle, up}
};

function saveCal() {
  try {
    localStorage.setItem(CAL_KEY, JSON.stringify(cal));
  } catch (e) { /* kept for this visit only */ }
  calText();
}

function toast(msg, ms) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("on");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("on"), ms || 3500);
}

async function api(path, body) {
  const r = await fetch(path, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Tramper": "1" }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({ ok: false, error: "The Pi answered " + r.status }));
  if (!r.ok || j.ok === false)
    throw new Error(j.error || "The Pi answered " + r.status);
  return j;
}

// --- The sensors ---

function reading(alpha, beta, gamma, acc) {
  if (alpha == null || beta == null || gamma == null)
    return;
  S.ori = { alpha, beta, gamma, acc };
}

// The newest reading, sampled at a steady rate rather than per event: a browser sends an orientation event only when
// the reading changes (Chrome: by a tenth of a degree), so a phone held still or braced sends few or none, and the
// reading in hand is then the phone's own to within that. The readout, the steadiness and Send's average all come
// from these samples, each the same share of time.
function tick() {
  const o = S.ori;
  if (!o)
    return;
  const v = sightVector(o.alpha, o.beta, o.gamma, cal.tilt);
  const now = performance.now();
  S.shown = S.shown ? norm(S.shown.map((x, i) => x + SMOOTH * (v[i] - x))) : v;
  S.recent.push([now, v, sightVector(o.alpha, o.beta, o.gamma, 0), Math.sin(o.beta * R)]);
  while (S.recent.length && now - S.recent[0][0] > STILL_MS)
    S.recent.shift();
  if (S.collect)
    S.collect.push(v);
}

function norm(v) {
  const n = Math.hypot(v[0], v[1], v[2]) || 1;
  return v.map(x => x / n);
}

function onAbsolute(e) {
  S.absolute = true;
  reading(e.alpha, e.beta, e.gamma, null);
}

function onRelative(e) {
  if (S.absolute)
    return;                     // Android sends both: the absolute one counts
  if (typeof e.webkitCompassHeading === "number" && e.webkitCompassHeading >= 0)
    reading(iosAlpha(e.webkitCompassHeading, e.beta, e.gamma), e.beta, e.gamma, e.webkitCompassAccuracy);
  else if (e.absolute)
    reading(e.alpha, e.beta, e.gamma, null);
  else
    S.noCompass = true;
}

async function startSensors() {
  // An iPhone asks first, from the tap itself (before anything is waited for)
  const asks = [];
  if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function")
    asks.push(DeviceOrientationEvent.requestPermission());
  if (typeof DeviceMotionEvent !== "undefined" && typeof DeviceMotionEvent.requestPermission === "function")
    asks.push(DeviceMotionEvent.requestPermission());
  const answers = await Promise.all(asks.map(p => p.catch(() => "denied")));
  if (answers.some(a => a !== "granted"))
    throw new Error("Motion and orientation not allowed: Settings > Apps > Safari > Motion & Orientation Access");
  if ("ondeviceorientationabsolute" in window)
    window.addEventListener("deviceorientationabsolute", onAbsolute);
  window.addEventListener("deviceorientation", onRelative);
}

// --- The camera ---

async function startCamera() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } },
  });
  const v = $("cam");
  v.srcObject = stream;
  await v.play().catch(() => {});
  S.track = stream.getVideoTracks()[0];
  const caps = S.track && S.track.getCapabilities ? S.track.getCapabilities() : {};
  S.hwZoom = caps && caps.zoom ? caps.zoom : null;     // the camera's own zoom where the browser offers it
}

function setZoom(z) {
  S.zoom = z;
  let css = z;
  if (S.hwZoom && S.track) {
    const hw = clamp(z, S.hwZoom.min || 1, S.hwZoom.max || 1);
    S.track.applyConstraints({ advanced: [{ zoom: hw }] }).catch(() => {});
    css = z / hw;               // the rest digitally
  }
  $("cam").style.transform = css > 1 ? "scale(" + css + ")" : "";
  for (const b of document.querySelectorAll("#zoom button"))
    b.classList.toggle("on", Number(b.dataset.z) === z);
  drawReticle();
}

// The reticle: a fine cross with a gap round the middle, its arms thicker out to the edges, a ring, a red dot at the
// center (the camera picture's center); dark edges so it shows on snow and in the bush alike. The upright arms stop at
// the readouts and the buttons, to leave them clear (drawn again when those change size)
function drawReticle() {
  const c = $("ret"), dpr = window.devicePixelRatio || 1, w = window.innerWidth, h = window.innerHeight;
  c.width = Math.round(w * dpr);
  c.height = Math.round(h * dpr);
  c.style.width = w + "px";
  c.style.height = h + "px";
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const x = w / 2, y = h / 2, gap = 9, ring = Math.min(w, h) * 0.18, arm = Math.max(w, h);
  const tr = $("top").getBoundingClientRect(), br = $("bottom").getBoundingClientRect();
  const up = Math.min(y - ring, tr.height ? tr.bottom : 0), down = Math.max(y + ring, br.height ? br.top : h);
  const lines = [[x - arm, y, x - gap, y], [x + gap, y, x + arm, y], [x, up, x, y - gap], [x, y + gap, x, down]];
  const pass = (color, width) => {
    g.strokeStyle = color;
    g.lineWidth = width;
    g.beginPath();
    for (const [a, b, c2, d] of lines) {
      g.moveTo(a, b);
      g.lineTo(c2, d);
    }
    g.stroke();
    g.beginPath();
    g.arc(x, y, ring, 0, 2 * Math.PI);
    g.stroke();
  };
  pass("rgba(0,0,0,0.65)", 3);
  pass("rgba(255,255,255,0.95)", 1);
  // the posts: thick from a third of the ring out, for the eye to find the middle
  g.lineCap = "butt";
  for (const [col, wd] of [["rgba(0,0,0,0.65)", 6], ["rgba(255,255,255,0.95)", 4]]) {
    g.strokeStyle = col;
    g.lineWidth = wd;
    g.beginPath();
    g.moveTo(x - arm, y); g.lineTo(x - ring, y);
    g.moveTo(x + ring, y); g.lineTo(x + arm, y);
    g.moveTo(x, y + ring); g.lineTo(x, down);
    g.stroke();
  }
  g.fillStyle = "rgba(0,0,0,0.7)";
  g.beginPath();
  g.arc(x, y, 2.6, 0, 2 * Math.PI);
  g.fill();
  g.fillStyle = "#ff3b30";
  g.beginPath();
  g.arc(x, y, 1.7, 0, 2 * Math.PI);
  g.fill();
}

// --- What it reads ---

function trueBearing(magnetic) {
  return wrap360(magnetic + (S.decl || 0) + (cal.bearing || 0));
}

function steadiness() {
  const m = meanVector(S.recent.map(r => r[1]));
  return m ? m.spread : null;
}

function render() {
  requestAnimationFrame(render);
  if (!S.shown) {
    $("brg").textContent = "\u2013";
    $("ang").textContent = "\u2013";
    return;
  }
  const a = angles(S.shown);
  const lrf = S.status && S.status.rangefinder;
  $("brg").textContent = a.level < 0.17 ? "straight up or down" : fmtBearing(trueBearing(a.bearing));
  $("brgref").textContent = S.decl == null ? "magnetic" : "true";
  $("ang").textContent = fmtAngle(a.angle);
  $("ang").classList.toggle("dim", !!lrf);
  $("angnote").textContent = lrf ? "the rangefinder's is used" : "";
  const sp = steadiness();
  const steady = $("steady");
  steady.textContent = sp == null ? "" : sp < 0.15 ? "Steady" : sp < 0.5 ? "Nearly steady" : "Hold still";
  steady.className = sp == null ? "" : sp < 0.15 ? "good" : sp < 0.5 ? "warn" : "bad";
  const acc = S.ori && S.ori.acc;
  const c = $("compass");
  if (acc == null) {
    c.textContent = "";
  } else if (acc < 0) {
    c.textContent = "Compass not calibrated: move the phone in a figure 8";
    c.className = "bad";
  } else {
    c.textContent = "Compass \u00b1" + Math.round(acc) + "\u00b0" + (acc > 15 ? ": move the phone in a figure 8" : "");
    c.className = acc <= 10 ? "good" : acc <= 15 ? "warn" : "bad";
  }
}

function declText() {
  const d = $("decl");
  if (S.decl == null) {
    d.textContent = "Declination unknown: the bearing is from magnetic north";
    return;
  }
  d.textContent = "Declination " + Math.abs(S.decl).toFixed(1) + "\u00b0 " + (S.decl >= 0 ? "E" : "W") +
    (S.declFrom === "phone" ? " (this phone's position)" : " (the radio's GPS)");
}

function calText() {
  const parts = [];
  if (cal.tilt)
    parts.push("camera tilt " + fmtAngle(cal.tilt));
  if (cal.bearing)
    parts.push("bearing " + fmtAngle(cal.bearing));
  $("calnow").textContent = parts.length ? "Calibrated: " + parts.join(", ") : "Not calibrated";
}

function radioText() {
  const r = S.status && S.status.radio, el = $("radio");
  if (!S.status) {
    el.textContent = "The Pi isn't answering";
    el.className = "bad";
  } else if (!r.answering && r.copy) {
    el.textContent = "Radio away: the Pi works it out" + (S.status.rangefinder ? ", the rangefinder's angle" : "");
    el.className = "warn";
  } else if (!r.answering) {
    el.textContent = r.service && r.service !== "active" ? "The bridge is stopped (More > Weather station)" :
      r.cable ? "No radio answering on the cable" : "No programming cable";
    el.className = "bad";
  } else if (!r.takes_aims) {
    el.textContent = "The radio's firmware doesn't take aims yet: update it";
    el.className = "warn";
  } else {
    el.textContent = "Radio ready" + (S.status.rangefinder ? ", the rangefinder's angle" : "");
    el.className = "good";
  }
}

async function poll() {
  try {
    const q = S.phonePos ? "?lat=" + S.phonePos[0] + "&lon=" + S.phonePos[1] : "";
    S.status = await api("/api/ballistics" + q);
    S.decl = S.status.declination;
    S.declFrom = S.status.declination_from;
    const a = S.status.aim;
    if (S.lastSeq != null && a && a.seq === S.lastSeq && S.lastSent !== a.sent) {
      S.lastSent = a.sent;
      if (a.error)
        toast(a.error, 6000);
      else
        toast("Sent to the radio");
      S.lastSeq = null;
    }
  } catch (e) {
    S.status = null;
  }
  radioText();
  declText();
  if (S.status && S.decl == null && !S.phonePos && !S.askedPos)
    phonePosition();
}

// The phone's position, for the declination, only when the Pi knows none (the radio's GPS copy)
function phonePosition() {
  S.askedPos = true;
  if (!navigator.geolocation)
    return;
  navigator.geolocation.getCurrentPosition(p => {
    S.phonePos = [p.coords.latitude.toFixed(4), p.coords.longitude.toFixed(4)];
    poll();
  }, () => {}, { maximumAge: 600000, timeout: 20000 });
}

// --- Send ---

async function send() {
  if (S.collect)
    return;
  if (!S.shown) {
    toast("No reading from the phone's sensors yet");
    return;
  }
  const btn = $("send");
  btn.disabled = true;
  btn.textContent = "Hold still\u2026";
  S.collect = [];
  await new Promise(r => setTimeout(r, SEND_MS));
  const samples = S.collect;
  S.collect = null;
  btn.disabled = false;
  btn.textContent = "Send";
  const m = meanVector(samples);
  if (!m || m.n < 5) {
    toast("Too few readings: try again");
    return;
  }
  if (m.spread > 1.0) {
    toast("It moved too much (\u00b1" + m.spread.toFixed(1) + "\u00b0): brace the phone and try again", 5000);
    return;
  }
  const body = { incline: Math.round(m.angle * 10) / 10 };
  if (m.level >= 0.17 && S.ori && (S.absolute || S.ori.acc != null))
    body.magnetic = Math.round(wrap360(m.bearing + (cal.bearing || 0)) * 10) / 10;
  if (S.phonePos) {
    body.lat = Number(S.phonePos[0]);
    body.lon = Number(S.phonePos[1]);
  }
  try {
    const j = await api("/api/ballistics/aim", body);
    S.lastSeq = j.seq;
    S.lastSent = null;
    const parts = [];
    if (j.bearing != null)
      parts.push(fmtBearing(j.bearing) + (j.ref === "T" ? " true" : " magnetic"));
    if (j.incline != null)
      parts.push(fmtAngle(j.incline));
    else if (j.angle_from === "rangefinder")
      parts.push("the rangefinder's angle");
    $("last").textContent = (j.kept ? "Worked out on the Pi: " : "Sent ") + parts.join(", ") +
      " (\u00b1" + m.spread.toFixed(1) + "\u00b0)";
    toast(j.kept ? "On the Pi, for the radio when it's back: " + parts.join(", ") : "Sending: " + parts.join(", "));
  } catch (e) {
    toast(e.message, 6000);
  }
}

// --- Calibration ---

function calOpen(on) {
  $("cal").hidden = !on;
  document.body.classList.toggle("calibrating", on);
  S.flip = null;
  $("flipstep").textContent = "1. The phone upright, the reticle on the mark: tap On the mark";
  calText();
}

function flipTap() {
  const m = meanVector(S.recent.map(r => r[2]));
  const top = S.recent.length ? S.recent.reduce((s, r) => s + r[3], 0) / S.recent.length : 0;
  if (!m || m.spread > 0.3) {
    toast("Hold still on the mark, then tap");
    return;
  }
  if (Math.abs(top) < 0.7) {
    toast("Hold the phone upright (portrait), or upside down");
    return;
  }
  const here = { angle: m.angle, up: top > 0 };
  if (S.flip == null || S.flip.up === here.up) {
    S.flip = here;
    $("flipstep").textContent = "2. Turn the phone " + (here.up ? "upside down" : "the right way up") +
      ", the reticle on the same mark: tap On the mark";
    return;
  }
  const t = here.up ? tiltFromFlip(here.angle, S.flip.angle) : tiltFromFlip(S.flip.angle, here.angle);
  if (Math.abs(t) > 5) {
    toast("That's " + fmtAngle(t) + ": more than a camera is tilted. Aim at the same mark both times", 6000);
    S.flip = null;
    $("flipstep").textContent = "1. The phone upright, the reticle on the mark: tap On the mark";
    return;
  }
  cal.tilt = Math.round(t * 100) / 100;
  saveCal();
  S.flip = null;
  $("flipstep").textContent = "Done: the camera's tilt is " + fmtAngle(cal.tilt);
}

function bearingSet() {
  const want = Number($("known").value);
  if (!(want >= 0 && want <= 360) || $("known").value === "") {
    toast("Type the mark's true bearing, 0 to 360");
    return;
  }
  const m = meanVector(S.recent.map(r => r[1]));
  if (!m || m.spread > 0.5 || m.level < 0.17) {
    toast("Hold still on the mark, then tap");
    return;
  }
  const measured = wrap360(m.bearing + (S.decl || 0));
  let off = wrap360(want - measured);
  if (off > 180)
    off -= 360;
  cal.bearing = Math.round(off * 10) / 10;
  saveCal();
  toast("Bearing offset " + fmtAngle(cal.bearing));
}

function calReset() {
  cal = { tilt: 0, bearing: 0 };
  saveCal();
  toast("Calibration cleared");
}

// --- Start ---

async function start() {
  $("go").disabled = true;
  $("startnote").textContent = "";
  try {
    await startSensors();       // first: an iPhone asks only from the tap itself
  } catch (e) {
    $("startnote").textContent = e.message;
    $("go").disabled = false;
    return;
  }
  try {
    await startCamera();
  } catch (e) {
    $("startnote").textContent = "The camera: " + (e.message || e.name) +
      ". Allow it for this site (Settings > Apps > Safari > Camera, or the address bar's lock in Chrome).";
    $("go").disabled = false;
    return;
  }
  if (navigator.wakeLock)
    navigator.wakeLock.request("screen").catch(() => {});
  setInterval(tick, TICK_MS);
  $("start").hidden = true;
  setZoom(1);
  setTimeout(() => {
    if (!S.ori)
      toast(S.noCompass ? "This browser gives no compass: only the angle" : "No reading from the motion sensors",
        6000);
  }, 3000);
}

function init() {
  if (!window.isSecureContext) {
    $("insecure").hidden = false;
    $("httpsgo").href = "https://" + location.hostname + "/sight";
    $("start").hidden = true;
    return;
  }
  calText();
  drawReticle();
  window.addEventListener("resize", drawReticle);
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => drawReticle());
    ro.observe($("top"));
    ro.observe($("bottom"));
  }
  $("go").addEventListener("click", start);
  $("send").addEventListener("click", send);
  for (const b of document.querySelectorAll("#zoom button"))
    b.addEventListener("click", () => setZoom(Number(b.dataset.z)));
  $("calopen").addEventListener("click", () => calOpen(true));
  $("calclose").addEventListener("click", () => calOpen(false));
  $("fliptap").addEventListener("click", flipTap);
  $("bset").addEventListener("click", bearingSet);
  $("calreset").addEventListener("click", calReset);
  $("panel").href = "http://" + location.hostname + "/#ball";
  poll();
  setInterval(poll, 3000);
  requestAnimationFrame(render);
}

document.addEventListener("DOMContentLoaded", init);
})();
