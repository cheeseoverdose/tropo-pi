// places.js - your own points of interest on the 3D sea floor (index.html): the same ones as on the panel's GPS and
// APRS maps, kept on the Pi (places_store.py, /api/places), so every phone and computer has them. One is added from the
// card a tap on the map brings up, or from the list and a tap; a tap on its pin opens it: its note, the depth there,
// Edit, Move, Delete.
"use strict";
const Places = (() => {
  const COLOUR = { spot: "#8e44d6", fish: "#0a8f6a", dive: "#f4f6f7", rock: "#6b4f35", anchor: "#1f55d0", camp: "#d96f00",
    hazard: "#15191c" }; // as map.js has them
  const R = 10, EVERY = 15000;
  const $ = id => document.getElementById(id);
  let A = null; // the page's own parts (app.js, attach)
  let list = [], kinds = [], v = null, most = 2000, nameMax = 40, noteMax = 500, asked = 0;
  // What the card is doing with one of them: open (its id), form ({id, or null for a new one, lat, lon, kind}: it is
  // being typed in), moving (its id: the next tap is where it goes), placing (the next tap is where a new one goes)
  let open = null, form = null, moving = null, placing = false;

  const title = k => (kinds.find(q => q[0] === k) || [k, "Spot"])[1];
  const get = id => list.find(p => p.id === id);
  const byName = () => list.slice().sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
  // On the map's own grid, metres from its middle, and whether it is on the map at all
  const at = p => {
    const [x, y] = Geo.toXY(p.lat * 1e-7, p.lon * 1e-7);
    return { x: x - SCENE.cx, y: y - SCENE.cy };
  };
  const onMap = p => {
    const q = at(p), x = q.x + SCENE.cx - SCENE.x, y = q.y + SCENE.cy - SCENE.y;
    return x >= 0 && x < SCENE.side && y >= 0 && y < SCENE.side;
  };
  const degrees = (x, y) => {
    const ll = Geo.toLL(x + SCENE.cx, y + SCENE.cy);
    return { lat: Math.round(ll[0] * 1e7), lon: Math.round(ll[1] * 1e7) };
  };

  // --- On the Pi ---
  function take(j) {
    if (j.v) v = j.v;
    if (!j.places) return;
    list = j.places;
    if (j.kinds) {
      kinds = j.kinds;
      most = j.most;
      nameMax = j.name_max;
      noteMax = j.note_max;
    }
    pins();
    panelFill();
    if (open !== null && !form && !get(open)) quit(); // deleted on another phone
  }
  async function load(again) {
    if (!again && Date.now() - asked < EVERY) return;
    asked = Date.now();
    take(await A.api("/api/places" + (v && kinds.length ? "?v=" + encodeURIComponent(v) : "")));
  }

  // --- On the map ---
  // The labels draw them (labels.js): each on a stalk over its spot, the one in the form where and as it will be
  function pins() {
    const all = list.filter(onMap).map(p => ({ id: p.id, name: p.name, kind: p.kind, ...at(p), open: open === p.id }));
    if (form) {
      const it = { id: form.id === null ? "new" : form.id, name: form.name || "", kind: form.kind, ...at(form), open: true };
      const i = all.findIndex(p => p.id === form.id);
      if (i < 0) all.push(it);
      else all[i] = it;
    }
    A.labels.pins = A.show.places ? all : all.filter(p => p.open);
    A.labels.when = 0;
    A.dirty();
  }
  // A disc in its kind's colour, ringed in white with a dark edge, a white picture of the kind in it; the open one has
  // a ring round it (map.js draws the same)
  function mark(pen, x, y, kind, ringed) {
    const line = (...p) => {
      pen.beginPath();
      p.forEach(([a, b], i) => i ? pen.lineTo(x + a, y + b) : pen.moveTo(x + a, y + b));
      pen.closePath();
    };
    const disc = (r, a = 0) => {
      pen.beginPath();
      pen.arc(x, y + a, r, 0, 7);
    };
    const stroke = (wide, colour) => {
      pen.lineWidth = wide;
      pen.strokeStyle = colour;
      pen.stroke();
    };
    const fill = colour => {
      pen.fillStyle = colour;
      pen.fill();
    };
    pen.save();
    pen.lineCap = pen.lineJoin = "round";
    if (ringed) {
      disc(R + 5);
      stroke(3, "#fff");
      disc(R + 7);
      stroke(1, "rgba(0,0,0,.7)");
    }
    disc(R + 1.5);
    fill("rgba(0,0,0,.55)");
    disc(R);
    fill(COLOUR[kind] || COLOUR.spot);
    stroke(1.6, "#fff");
    if (kind === "fish") { // swimming left
      pen.beginPath();
      pen.ellipse(x - 1.5, y, 4.6, 2.7, 0, 0, 7);
      fill("#fff");
      line([2.2, 0], [6.2, -3.2], [6.2, 3.2]);
      fill("#fff");
    } else if (kind === "dive") { // the diver's flag: red, a white band from its top corner
      pen.beginPath();
      pen.rect(x - 6.4, y - 4.6, 12.8, 9.2);
      fill("#d92b2b");
      pen.clip();
      line([-7.8, -3.2], [-5, -6], [7.8, 3.2], [5, 6]);
      fill("#fff");
    } else if (kind === "rock") { // standing out of the water
      line([-5.6, 3.8], [-1.6, -4.6], [1, -0.6], [2.6, -2.4], [5.6, 3.8]);
      fill("#fff");
    } else if (kind === "anchor") {
      pen.beginPath();
      pen.moveTo(x, y - 3.4);
      pen.lineTo(x, y + 5);
      pen.moveTo(x - 2.6, y - 1.4);
      pen.lineTo(x + 2.6, y - 1.4);
      pen.moveTo(x - 5, y + 1.4);
      pen.quadraticCurveTo(x - 4.4, y + 5.2, x, y + 5.2);
      pen.quadraticCurveTo(x + 4.4, y + 5.2, x + 5, y + 1.4);
      stroke(1.6, "#fff");
      disc(1.5, -4.8);
      stroke(1.3, "#fff");
    } else if (kind === "camp") { // a tent
      line([-6, 4.4], [0, -5], [6, 4.4]);
      fill("#fff");
      line([-1.8, 4.6], [0, 0.6], [1.8, 4.6]);
      fill(COLOUR.camp);
    } else if (kind === "hazard") { // !
      line([-1.5, -5.6], [1.5, -5.6], [0.9, 1.6], [-0.9, 1.6]);
      fill("#ffd23f");
      disc(1.4, 4.4);
      fill("#ffd23f");
    } else {
      disc(3);
      fill("#fff");
    }
    pen.restore();
  }
  // The same pin as a picture for the page (the list, the kinds to pick from)
  function icon(kind) {
    const c = document.createElement("canvas"), d = Math.min(devicePixelRatio || 1, 3), side = 2 * R + 6;
    c.width = c.height = Math.round(side * d);
    c.style.width = c.style.height = side + "px";
    c.className = "pin";
    const pen = c.getContext("2d");
    pen.scale(d, d);
    mark(pen, side / 2, side / 2, kind, false);
    return c;
  }

  // --- The card ---
  // Nothing of ours is going on any more: the card has gone to something else, or been put away
  function left() {
    if (!A) return;
    A.card.classList.remove("top");
    if (open === null && !form && moving === null && !placing) return;
    open = form = moving = null;
    placing = false;
    pins();
  }
  function quit() {
    left();
    A.shut();
  }
  const head = (kind, words) => {
    const h = A.el("h2", undefined, "mine");
    h.append(icon(kind), A.el("span", words));
    return h;
  };
  // One of them: what it is, its note, and the water over it now
  async function card(id) {
    const p = get(id);
    if (!p) return;
    left();
    open = id;
    pins();
    const q = at(p), on = onMap(p);
    const draw = () => {
      const parts = [head(p.kind, p.name), A.el("p", title(p.kind), "what")];
      if (p.note) parts.push(A.el("p", p.note, "note"));
      parts.push(...on ? A.depth(q.x, q.y) : [A.el("p", "It's outside this map.")]);
      const row = A.el("div", undefined, "row");
      row.append(A.button("Edit", () => edit(id)), A.button("Move", () => move(id)));
      if (on) row.append(A.button("Go closer", () => A.closer(q.x, q.y)));
      row.append(A.button("Delete", () => ask(id)));
      parts.push(row);
      A.fill(parts, quit);
    };
    A.pick(null);
    draw();
    if (!on) return;
    await A.sure(q.x, q.y); // the finest depths there may still be on their way
    if (open === id && !form && moving === null && !A.card.hidden && !A.card.querySelector(".bad")) draw();
  }
  function ask(id) {
    const p = get(id), row = A.el("div", undefined, "row");
    const yes = A.button("Delete", async () => {
      yes.disabled = true;
      try {
        const j = await A.api("/api/places/" + id, { method: "DELETE" });
        quit();
        take(j);
        A.say("Deleted", 2500);
      } catch (e) {
        A.say(e.message);
        card(id);
        load(true).catch(() => {});
      }
    }, "bad");
    row.append(yes, A.button("Keep it", () => card(id)));
    A.fill([head(p.kind, "Delete “" + p.name + "”?"), row], () => card(id));
  }
  // New (id null) at a spot, or one that is here: its name, what it is, a note. On a phone the card goes to the top
  // while it's filled in, clear of the keyboard
  async function edit(id, spot, called = "") {
    try { if (!kinds.length) await load(true); } catch (e) { A.say(e.message); return; }
    const p = id === null ? null : get(id);
    if (id !== null && !p) return;
    if (!p && list.length >= most) { A.say("The Pi keeps " + most + " points and has them: delete one first"); return; }
    left();
    open = id;
    const f = form = { id, lat: p ? p.lat : spot.lat, lon: p ? p.lon : spot.lon, kind: p ? p.kind : "spot",
      name: p ? p.name : called.slice(0, nameMax) };
    const name = A.el("input"), note = A.el("textarea"), box = A.el("div", undefined, "kinds"), what = A.el("b");
    const top = head(f.kind, p ? "Edit point" : "New point"), says = A.el("p", "What it is: ", "what");
    name.type = "text";
    name.maxLength = nameMax;
    name.autocomplete = "off";
    name.setAttribute("autocapitalize", "words");
    name.setAttribute("enterkeyhint", "done");
    name.setAttribute("aria-label", "Name");
    name.placeholder = p ? "Name" : "A name, or leave it: Spot " + (list.length + 1);
    name.value = f.name;
    note.rows = 2;
    note.maxLength = noteMax;
    note.placeholder = "A note: depth, tide, what bites…";
    note.setAttribute("aria-label", "Note");
    note.value = p ? p.note : "";
    box.setAttribute("role", "radiogroup");
    box.setAttribute("aria-label", "What it is");
    says.append(what);
    const choose = k => {
      f.kind = k;
      what.textContent = title(k);
      top.replaceChild(icon(k), top.firstChild);
      for (const b of box.children) b.setAttribute("aria-checked", String(b.dataset.k === k));
      pins();
    };
    for (const [k, t] of kinds) {
      const b = A.button("", () => choose(k));
      b.dataset.k = k;
      b.title = t;
      b.setAttribute("role", "radio");
      b.setAttribute("aria-label", t);
      b.append(icon(k));
      box.append(b);
    }
    choose(f.kind);
    name.addEventListener("keydown", e => { if (e.key === "Enter") name.blur(); }); // Done: the keyboard goes
    const back = () => { if (p) card(id); else quit(); };
    const save = A.button(p ? "Save" : "Add", async () => {
      save.disabled = true;
      const body = { name: name.value.trim(), note: note.value.trim(), kind: f.kind };
      if (!p) Object.assign(body, { lat: f.lat, lon: f.lon });
      try {
        const j = await A.api("/api/places" + (p ? "/" + id : ""), { body });
        form = null;
        take(j);
        card(j.place.id);
        A.say(p ? "Saved" : "“" + j.place.name + "” is on the map", 2500);
      } catch (e) {
        save.disabled = false;
        A.say(e.message);
      }
    }, "go");
    const row = A.el("div", undefined, "row");
    row.append(save, A.button("Cancel", back));
    A.pick(null);
    A.fill([top, name, says, box, note, row], back);
    A.card.classList.add("top");
    if (!p && matchMedia("(pointer: fine)").matches) name.focus(); // a keyboard: straight into its name
  }
  const HOW = "Tap the map where it should be. Zoom in first to be exact.";
  function move(id) {
    const p = get(id), row = A.el("div", undefined, "row");
    left();
    open = moving = id;
    pins();
    row.append(A.button("Cancel", () => card(id)));
    A.fill([head(p.kind, "Move “" + p.name + "”"), A.el("p", HOW), row], () => card(id));
  }
  // A new one from the list's button: the next tap on the map is where it goes
  function aim() {
    panel(false);
    left();
    A.pick(null);
    placing = true;
    const row = A.el("div", undefined, "row");
    row.append(A.button("Cancel", quit));
    A.fill([A.el("h2", "New point"), A.el("p", HOW), row], quit);
  }
  // A tap on the map while one is being placed or moved
  async function tapped(x, y) {
    const spot = degrees(x, y), id = moving;
    if (placing) { edit(null, spot); return; }
    moving = null;
    try {
      take(await A.api("/api/places/" + id, { body: spot }));
      A.say("Moved", 2500);
    } catch (e) {
      A.say(e.message);
      load(true).catch(() => {});
    }
    card(id);
  }

  // --- The list ---
  function panel(on) {
    $("mine").hidden = !on;
    $("mineon").setAttribute("aria-expanded", String(on));
    if (on) {
      panelFill();
      load(true).catch(e => A.say(e.message));
    }
    A.labels.when = 0;
    A.dirty();
  }
  function panelFill() {
    const n = list.length;
    $("minen").textContent = n ? String(n) : "";
    $("minen").hidden = !n;
    if ($("mine").hidden) return;
    $("minenone").hidden = n > 0;
    $("minelist").replaceChildren(...byName().map(p => {
      const b = A.button("", () => {
        panel(false);
        if (onMap(p)) A.look(at(p));
        card(p.id);
      }, "line"), words = A.el("span"), says = title(p.kind) + (onMap(p) ? "" : " · outside this map");
      words.append(A.el("b", p.name), A.el("small", says + (p.note ? " · " + p.note.split("\n")[0] : "")));
      b.append(icon(p.kind), words);
      return b;
    }));
  }

  return {
    // The page's own parts: api, labels, show, card, el, button, fill, shut, say, dirty, pick, depth(x, y), sure, look,
    // closer, others: what closes when the list opens
    attach(parts) {
      A = parts;
      A.labels.mark = mark;
      $("mineon").addEventListener("click", () => {
        const on = $("mine").hidden;
        A.others();
        panel(on);
      });
      $("mineadd").addEventListener("click", aim);
      load(true).catch(e => console.warn(e));
      setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 5000);
      document.addEventListener("visibilitychange", () => { if (!document.hidden) load(true).catch(() => {}); });
    },
    add(x, y, called) { edit(null, degrees(x, y), called); }, // here, with what the map calls it for a name
    card, left, panel, pins, tapped,
    get busy() { return placing || moving !== null; }, // the next tap on the map is ours
    get typing() { return !!form; }
  };
})();
