// view.js - the 3D sea floor's camera and picture (index.html): which squares of the surface to draw and how finely
// (terrain.js), where a finger points on the ground, and what is drawn over it: tracks, the shoreline, the water, you.
"use strict";
const M4 = {
  mul(a, b) {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        let s = 0;
        for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
        o[c * 4 + r] = s;
      }
    }
    return o;
  },
  lens(tx, ty, n, f, oy) {
    const o = new Float32Array(16);
    o[0] = 1 / tx;
    o[5] = 1 / ty;
    o[9] = -oy;
    o[10] = -(f + n) / (f - n);
    o[11] = -1;
    o[14] = -2 * f * n / (f - n);
    return o;
  }
};

class View {
  constructor(canvas, url, onChange) {
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: false, powerPreference: "high-performance" });
    if (!gl) throw new Error("webgl2");
    this.gl = gl;
    this.cv = canvas;
    this.land = new Terrain(gl, url, onChange);
    this.stretch = 2;
    this.show = { bed: true, lines: true, reserve: true, water: false, real: true };
    this.reserve = [];
    this.lines = [];
    this.moving = false;
    this.stray = 3; // how far, in dots, the mesh may stray from the ground: about a third of that on the whole
    this.me = null;
    this.pick = null;
    this.sea = 0;
    this.edged = false;
    this.lift = 0; // how far above the middle of the screen the camera's own middle is, as a share of half of it
    this.setup();
    this.size(1, 1, 1);
    // The camera: what it looks at (metres from the middle of the scene), how far off, which way it faces (0 north) and
    // how far it is tilted up from straight down
    this.cam = { x: 0, y: 0, z: 0, dist: 15000, yaw: 0, tilt: 1 };
  }
  program(v, f) {
    const gl = this.gl, p = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
      const x = gl.createShader(t);
      gl.shaderSource(x, s);
      gl.compileShader(x);
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(x));
      gl.attachShader(p, x);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
    const u = {};
    for (let i = 0, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0; i < n; i++) {
      const a = gl.getActiveUniform(p, i).name.replace("[0]", "");
      u[a] = gl.getUniformLocation(p, a);
    }
    return { p, u };
  }
  // A patch of a square, 128 cells wide, drawn n to a side; its edges hang down a little so no gap shows beside a
  // coarser one
  mesh(n) {
    const gl = this.gl, v = [], q = [], id = (x, y) => y * (n + 1) + x;
    for (let y = 0; y <= n; y++) for (let x = 0; x <= n; x++) v.push(x, y, 0, 0);
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        const a = id(x, y);
        q.push(a, a + n + 1, a + 1, a + 1, a + n + 1, a + n + 2);
      }
    }
    const at = [k => [k, 0], k => [k, n], k => [0, k], k => [n, k]]; // along each side
    for (const side of [0, 1, 2, 3]) {
      const s = v.length / 4;
      for (let k = 0; k <= n; k++) v.push(...at[side](k), 1, 0);
      for (let k = 0; k < n; k++) {
        const a = id(...at[side](k)), b = side < 2 ? a + 1 : a + n + 1;
        q.push(a, s + k, b, b, s + k, s + k + 1);
      }
    }
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array(v), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 4, gl.UNSIGNED_BYTE, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(q), gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    return { vao, count: q.length };
  }
  setup() {
    const gl = this.gl;
    this.ground = [false, true].map(holes => this.program(GROUND_V, ground(holes)));
    this.plain = this.program(PLAIN_V, PLAIN_F);
    this.thin = this.program(LINE_V, LINE_F);
    for (const l of this.lines) l.vao = null;
    this.corner = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.corner);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 1, -1, 0, 1, 1, 1]), gl.STATIC_DRAW);
    this.patch = Object.fromEntries([128, 64, 32, 16, 8].map(n => [n, this.mesh(n)]));
    this.free = gl.createVertexArray();
    this.freeBuf = gl.createBuffer();
    gl.bindVertexArray(this.free);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.freeBuf);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
    gl.bindVertexArray(null);
  }
  // The phone took the graphics chip's memory away and gave it back: everything again (the squares from the browser's
  // own store)
  restore() {
    this.setup();
    for (const t of this.land.tiles) if (t.h) this.land.drop(t, true);
  }
  // The picture's size on the page, the dots to each of its points, and how many there are with the map at rest
  size(w, h, dpr, full = dpr) {
    this.w = w;
    this.h = h;
    this.dpr = dpr;
    this.full = full;
    const a = Math.round(w * dpr), b = Math.round(h * dpr);
    if (this.cv.width !== a) this.cv.width = a;
    if (this.cv.height !== b) this.cv.height = b;
    const s = Math.tan(19 * Math.PI / 180) / Math.min(w, h);
    this.tx = s * w;
    this.ty = s * h;
  }
  // Where the eye is and which way it looks, from the camera
  aim() {
    const c = this.cam, sy = Math.sin(c.yaw), cy = Math.cos(c.yaw), st = Math.sin(c.tilt), ct = Math.cos(c.tilt);
    const f = this.fwd = [sy * st, cy * st, -ct], r = this.right = [cy, -sy, 0], u = this.up = [sy * ct, cy * ct, st];
    const e = this.eye = [c.x - f[0] * c.dist, c.y - f[1] * c.dist, c.z - f[2] * c.dist];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], near = Math.max(1.5, c.dist * 0.04);
    const v = new Float32Array([r[0], u[0], -f[0], 0, r[1], u[1], -f[1], 0, r[2], u[2], -f[2], 0,
      -dot(r, e), -dot(u, e), dot(f, e), 1]);
    this.m = M4.mul(M4.lens(this.tx, this.ty, near, Math.max(c.dist + 45000, c.dist * 2.4), this.lift), v);
  }
  get middle() { return [this.w / 2, this.h / 2 * (1 - this.lift)]; }
  // How far off, in metres, the ground has faded by two thirds
  get far() { return Math.max(26000, this.cam.dist * 2.6); }
  // A place in the scene to the screen: [x, y, how far in front]
  project(x, y, z) {
    const m = this.m, w = m[3] * x + m[7] * y + m[11] * z + m[15];
    return [(0.5 + 0.5 * (m[0] * x + m[4] * y + m[8] * z + m[12]) / w) * this.w,
      (0.5 - 0.5 * (m[1] * x + m[5] * y + m[9] * z + m[13]) / w) * this.h, w];
  }
  // Metres to a dot of the screen, that far in front
  metres(w) { return w * this.ty * 2 / this.h; }
  ray(px, py) {
    const a = (2 * px / this.w - 1) * this.tx, b = (1 - 2 * py / this.h - this.lift) * this.ty;
    const d = [0, 1, 2].map(i => this.fwd[i] + this.right[i] * a + this.up[i] * b), l = Math.hypot(...d);
    return d.map(v => v / l);
  }
  groundAt(x, y, finest) {
    const r = this.land.at(x + SCENE.cx, y + SCENE.cy, finest);
    return r ? r.h * this.stretch : null;
  }
  // The ground under a point of the screen, or null
  hit(px, py, finest = 0) {
    const d = this.ray(px, py), e = this.eye, top = (SCENE.top || 360) * this.stretch, open = !!SCENE.open;
    const reach = open ? 2.5 * SCENE.side : 60000;
    const ground = (t, f) => this.groundAt(e[0] + d[0] * t, e[1] + d[1] * t, f);
    let t = Math.max(0, d[2] < 0 && e[2] > top ? (e[2] - top) / -d[2] : 0), was = t;
    for (let i = 0; i < (open ? 420 : 260) && t < reach; i++) {
      const z = e[2] + d[2] * t, g = ground(t, Math.max(finest, 2));
      // (where nobody has sounded, a map with open sea in it has the sea's own level for a finger to take hold of)
      const gap = g === null ? (open ? z : z < -700 * this.stretch ? -1 : 60) : z - g;
      if (gap < 0) {
        if (g === null) return open && d[2] < 0 ? [e[0] - d[0] * e[2] / d[2], e[1] - d[1] * e[2] / d[2], 0, null] : null;
        for (let k = 0; k < 24; k++) {
          const m = (was + t) / 2, h = ground(m, finest);
          if (h !== null && e[2] + d[2] * m < h) t = m;
          else was = m;
        }
        // In past the edge of what was measured: a few metres further, so that what is said of the place holds beside it
        for (const more of ground(was, finest) === null ? [6, 3, 1] : []) {
          const q = t + more / Math.max(0.01, Math.hypot(d[0], d[1])), g = ground(q, finest);
          if (g !== null) return [e[0] + d[0] * q, e[1] + d[1] * q, g];
        }
        return [e[0] + d[0] * t, e[1] + d[1] * t, e[2] + d[2] * t];
      }
      was = t;
      t += Math.max(2, gap * 0.45, t * 0.002);
    }
    return null;
  }
  // Whether a place can be seen, or there is ground in the way (ease: how lightly that is taken, for what shows already)
  seen(x, y, z, ease = 1) {
    const e = this.eye, d = [x - e[0], y - e[1], z - e[2]], slack = Math.hypot(...d) * 0.004 * ease;
    for (let i = 1; i < 26; i++) {
      const t = 1 - Math.pow(i / 26, 1.7), g = this.groundAt(e[0] + d[0] * t, e[1] + d[1] * t, 3);
      if (g !== null && g > e[2] + d[2] * t + slack) return false;
    }
    return true;
  }
  // Which patches to draw, nearest first: from squares whose cells come to about a dot, each with the coarsest mesh
  // that strays from the ground by no more than shows (the island is allowed twice as much as the sea floor). [{t: the
  // square, col, row, n: its mesh, to a side, lo, skirt, holes, sea, land: what it has, fine, closed}]
  choose() {
    const T = this.land, e = this.eye, m = this.m, list = [], Z = this.stretch, r = this.span;
    const whole = this.h * this.full / 2 / this.ty, focal = this.h * this.dpr / 2 / this.ty; // dots: at rest, and now
    T.frame++;
    T.spare = this.moving ? 1 : 99;
    // the four sides of the picture and the plane right before the eye
    const planes = [[0, 1], [0, -1], [1, 1], [1, -1], [2, 1]].map(([b, s]) =>
      [0, 1, 2, 3].map(i => m[i * 4 + 3] + s * m[i * 4 + b]));
    const out = this.outside = (x0, y0, z0, x1, y1, z1) => { // (thinLines asks it too)
      for (const [a, b, c, d] of planes) {
        if (a * (a > 0 ? x1 : x0) + b * (b > 0 ? y1 : y0) + c * (c > 0 ? z1 : z0) + d < 0) return true;
      }
      return false;
    };
    const off = (x0, y0, z0, x1, y1, z1) => Math.max(1, Math.hypot(Math.max(x0 - e[0], 0, e[0] - x1),
      Math.max(y0 - e[1], 0, e[1] - y1), Math.max(z0 - e[2], 0, e[2] - z1)));
    // the quarter of a place nearest the eye: 1 for its east, 2 for its south
    const first = (x, y) => (e[0] > x ? 1 : 0) + (e[1] < y ? 2 : 0);
    const patch = (t, col, row) => {
      const p = row * 4 + col, lo = t.mm[2 * p], hi = t.mm[2 * p + 1], s = t.side / 4, u = t.step, o = t.zero;
      if (lo > hi) return;
      const a = t.x - SCENE.cx + col * s, b = t.y + t.side - SCENE.cy - (row + 1) * s;
      const low = lo * u - o, high = hi * u - o;
      if (out(a, b, low * Z, a + s, b + s, high * Z)) return;
      const dots = focal / off(a, b, low * Z, a + s, b + s, high * Z); // to a metre, at its nearest
      const sea = low < HIGH_WATER, land = high >= HIGH_WATER;
      const most = (sea ? this.stray : 2 * this.stray) / (u * Z * dots);
      let k = 3;
      while (k >= 0 && t.off[4 * p + k] > most) k--;
      const n = k < 0 ? 128 : 64 >> k;
      const closed = sea && !!r && a < r[2] && a + s > r[0] && b < r[3] && b + s > r[1];
      const skirt = Math.max(3 * t.cell, (high - low) * Z * 0.12);
      list.push({ t, col, row, n, lo: low, skirt, holes: !!t.holes[p], sea, land, fine: t.cell * dots > 2.2, closed });
    };
    const visit = t => {
      t.used = T.frame;
      const x0 = t.x - SCENE.cx, y0 = t.y - SCENE.cy, zl = t.lo * Z, zh = t.hi * Z, half = t.side / 2;
      if (out(x0, y0, zl, x0 + t.side, y0 + t.side, zh)) return;
      const d = off(x0, y0, zl, x0 + t.side, y0 + t.side, zh), finer = t.l > T.finest && t.cell * whole / d > 1.25;
      const near = first(x0 + half, y0 + half);
      for (const q of [near, near ^ 1, near ^ 2, near ^ 3]) {
        const c = finer ? T.tile(t.l - 1, t.i * 2 + (q & 1), t.j * 2 + 1 - (q >> 1)) : null;
        if (c && T.ready(c)) { visit(c); continue; }
        if (c) T.want(c, d - c.side * 4);
        const x = q & 1, y = q >> 1, k = first(x0 + (x + 0.5) * half, y0 + t.side - (y + 0.5) * half);
        for (const g of [k, k ^ 1, k ^ 2, k ^ 3]) patch(t, x * 2 + (g & 1), y * 2 + (g >> 1));
      }
    };
    const root = T.tile(LEVELS - 1, 0, 0);
    if (!root) return list;
    if (T.ready(root)) visit(root);
    else T.want(root, -1e9);
    T.pump();
    this.missing = T.going;
    return list;
  }
  // The marine reserve: its corners, and the square they lie in
  set reserve(r) {
    this.ring = r;
    const x = r.map(p => p[0]), y = r.map(p => p[1]);
    this.span = r.length ? [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)] : null;
  }
  get reserve() { return this.ring; }
  // What every patch has in common, for one of the ground's two programs
  common(g) {
    const gl = this.gl, u = g.u, c = v => v.map(x => x / 255), Z = this.stretch, me = this.me;
    gl.useProgram(g.p);
    gl.uniformMatrix4fv(u.uM, false, this.m);
    gl.uniform1i(u.uH, 0);
    gl.uniform1i(u.uK, 1);
    gl.uniform1i(u.uL, 2);
    gl.uniform3fv(u.uEye, this.eye);
    gl.uniform1f(u.uDpr, this.dpr);
    gl.uniform1f(u.uPx, this.ty * 2 / (this.h * this.dpr));
    gl.uniform1f(u.uFar, this.far);
    gl.uniform1f(u.uDim, Math.max(this.cam.dist * 2.6, Math.min(26000, this.cam.dist * PAL.dim)));
    gl.uniform1f(u.uLw, this.dpr * PAL.bold);
    gl.uniform1f(u.uRealGain, PAL.real);
    gl.uniform3fv(u.uSky, c(PAL.sky));
    // (the plain map's sea: the colour that the deepest tint has where the sea floor lies flat, light and glow and all)
    const deep = this.show.tint === false ? PAL.plain : PAL.tints[7], glow = this.show.lit === false ? 0 : PAL.glow * 0.075;
    gl.uniform3fv(u.uBlank, c(deep.map((q, i) => q + PAL.ink[i] * [0.55, 0.85, 1][i] * glow)));
    gl.uniform3fv(u.uRing, c(PAL.ring));
    gl.uniform3fv(u.uLandLit, PAL.landlit);
    gl.uniform3fv(u.uLake, PAL.lake.flatMap(c));
    gl.uniform4f(u.uHatch, ...c(PAL.hatch.slice(0, 3)), PAL.hatch[3]);
    gl.uniform4fv(u.uLit, this.show.lit === false ? [0, 1, 1, 0] : [...PAL.lit, PAL.glow]);
    // (show.tint false: the seabed's shading without its colours, one tone for every depth; show.lit false: its colours, flat)
    gl.uniform3fv(u.uTint, (this.show.tint === false ? PAL.tints.map(() => PAL.plain) : PAL.tints).flatMap(c));
    gl.uniform1fv(u.uEdge, PAL.edges);
    gl.uniform3fv(u.uInk, c(PAL.ink));
    gl.uniform3fv(u.uLand, c(PAL.land));
    gl.uniform3fv(u.uClosed, c(PAL.closed));
    gl.uniform1f(u.uReal, this.show.real ? 1 : 0);
    if (this.span) gl.uniform2fv(u.uR, this.ring.flat());
    const around = (q, px) => q ? [q.x, q.y, px * this.metres(this.project(q.x, q.y, q.z * Z)[2]), 1] : [0, 0, 0, 0];
    gl.uniform4fv(u.uMe, around(me && me.floor !== null && { x: me.x, y: me.y, z: me.floor }, 13));
    gl.uniform4fv(u.uPick, around(this.pick, 9));
  }
  // Some of the patches, one way (part: shaders.js): those a program that leaves nothing out can draw first
  patches(list, part, faint, cut) {
    const gl = this.gl, Z = this.stretch;
    for (const holes of [false, true]) {
      const g = this.ground[holes ? 1 : 0], u = g.u;
      let was = null, on = null;
      for (const p of list) {
        if (!!(p.holes || cut && p.sea && p.land) !== holes) continue;
        const t = p.t;
        if (!on) {
          gl.useProgram(g.p);
          gl.uniform1i(u.uPart, part);
          gl.uniform1f(u.uFaint, faint);
          on = {};
        }
        if (t !== was) {
          was = t;
          for (const i of [0, 1, 2]) {
            gl.activeTexture(gl.TEXTURE0 + i);
            gl.bindTexture(gl.TEXTURE_2D, t.on[i]);
          }
        }
        if (on.fine !== p.fine) gl.uniform1f(u.uFine, p.fine ? 1 : 0);
        if (on.closed !== p.closed) {
          const red = p.closed && this.show.reserve;
          gl.uniform4f(u.uShow, this.show.lines ? 1 : 0, red ? 1 : 0, 1, this.edged ? 1 : 0);
        }
        on = p;
        gl.uniform4f(u.uAt, t.x - SCENE.cx, t.y + t.side - SCENE.cy, t.cell, p.lo);
        gl.uniform4f(u.uZ, t.step, t.zero, Z, p.skirt);
        gl.uniform2i(u.uFrom, EDGE + p.col * 128, EDGE + p.row * 128);
        gl.uniform1i(u.uStride, 128 / p.n);
        const mesh = this.patch[p.n];
        gl.bindVertexArray(mesh.vao);
        gl.drawElements(gl.TRIANGLES, mesh.count, gl.UNSIGNED_SHORT, 0);
        this.drawn += mesh.count / 3;
      }
    }
  }
  draw() {
    this.aim();
    const gl = this.gl, list = this.choose(), show = this.show;
    gl.viewport(0, 0, this.cv.width, this.cv.height);
    gl.clearColor(PAL.sky[0] / 255, PAL.sky[1] / 255, PAL.sky[2] / 255, 1);
    // (before the wipe: with it off the old depths stay, and a still view draws its ground behind itself)
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.disable(gl.BLEND);
    this.drawn = 0;
    for (const g of this.ground) this.common(g);
    if (show.bed !== false) this.patches(list, 0, 1);
    else {
      // The seabed as lines alone: first its shape, unseen, to know what is behind what; then the lines behind other
      // ground, faintly (left out where the phone has enough to do), those in front of it, and the land
      const sea = list.filter(p => p.sea);
      this.patches(sea, 1, 1, true);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      gl.depthFunc(gl.GREATER);
      if (this.dpr > 0.8 * this.full) this.patches(sea, 2, 0.3);
      gl.depthFunc(gl.LEQUAL);
      this.patches(sea, 2, 1);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      this.patches(list.filter(p => p.land), 3, 1, true);
    }
    this.thinLines();
    this.over();
    gl.bindVertexArray(null);
    this.land.tidy();
  }
  // Long lines on the ground as thinLines has them, h metres up, from the map's own: [[x, y], ...] on the survey's grid,
  // going on from the last place to the first, or not where a 0 comes before them. Close in they are whole, and simpler
  // from farther off, where one too small to be seen is left out. Each is in parts of up to 128 pieces with the box they
  // lie in ([the first piece, how many, west, south, east, north]), so that only what is in view is drawn
  static coast(list, h, how) {
    const rings = list.map(l => (l[0] === 0 ? l.slice(1) : [...l, l[0]]).map(([x, y]) => [x - SCENE.cx, y - SCENE.cy]));
    // from how far off, up to how far, and how far it may stray, all in metres
    const sets = [[0, 90000, 0], [90000, 300000, 110], [300000, 600000, 380], [600000, 1e9, 800]];
    // which of a run of places say how it goes, to within so much: the farthest out from the straight way, then the same
    // for the two halves
    const simple = (p, off) => {
      const n = p.length, keep = new Uint8Array(n), todo = [[0, n - 1]];
      keep[0] = keep[n - 1] = 1;
      while (todo.length) {
        const [a, b] = todo.pop(), [ax, ay] = p[a], dx = p[b][0] - ax, dy = p[b][1] - ay, l2 = dx * dx + dy * dy;
        let most = off * off, at = 0;
        for (let i = a + 1; i < b; i++) {
          const ux = p[i][0] - ax, uy = p[i][1] - ay, t = l2 ? Math.max(0, Math.min(1, (ux * dx + uy * dy) / l2)) : 0;
          const e = (ux - t * dx) ** 2 + (uy - t * dy) ** 2;
          if (e > most) { most = e; at = i; }
        }
        if (at) { keep[at] = 1; todo.push([a, at], [at, b]); }
      }
      return p.filter((_, i) => keep[i]);
    };
    const box = p => p.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)],
      [Infinity, Infinity, -Infinity, -Infinity]);
    return sets.map(([from, upto, off]) => {
      const lines = [];
      let n = 0;
      for (const r of rings) {
        if (r.length < 2) continue;
        let l = r;
        if (off) {
          const b = box(r), m = r.length >> 1;
          if (Math.max(b[2] - b[0], b[3] - b[1]) < 3 * off) continue;
          // (its two halves on their own: from a place round to the same one again there is no straight way)
          l = [...simple(r.slice(0, m + 1), off), ...simple(r.slice(m), off).slice(1)];
        }
        lines.push(l);
        n += l.length - 1;
      }
      const data = new Float32Array(6 * n), parts = [];
      let k = 0;
      for (const l of lines) {
        for (let i = 1; i < l.length; i++, k++) {
          let q = parts[parts.length - 1];
          if (!q || i === 1 && q[1] > 32 || q[1] >= 128) parts.push(q = [k, 0, Infinity, Infinity, -Infinity, -Infinity]);
          q[1]++;
          for (const [x, y] of [l[i - 1], l[i]]) {
            q[2] = Math.min(q[2], x);
            q[3] = Math.min(q[3], y);
            q[4] = Math.max(q[4], x);
            q[5] = Math.max(q[5], y);
          }
          data.set([...l[i - 1], h, ...l[i], h], 6 * k);
        }
      }
      return { data, parts, from, upto, ...how };
    });
  }
  // Lines on the ground: {data: x, y, z of each end of each piece, colour, width in points, near: how far to bring them
  // forward, from, upto: from how far off and up to how far they show, shown(), parts: (coast)}
  thinLines() {
    const gl = this.gl, u = this.thin.u;
    gl.useProgram(this.thin.p);
    gl.uniformMatrix4fv(u.uM, false, this.m);
    gl.uniform2f(u.uScreen, this.cv.width / 2, this.cv.height / 2);
    gl.uniform4f(u.uEye, ...this.eye, this.far);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    for (const l of this.lines) {
      if (!l.data || !l.data.length || this.cam.dist > l.upto || this.cam.dist <= (l.from || 0) || !l.shown()) continue;
      if (!l.vao) {
        l.vao = gl.createVertexArray();
        l.buf = gl.createBuffer();
        l.fresh = true;
      }
      gl.bindVertexArray(l.vao);
      if (l.fresh) {
        l.fresh = false;
        gl.bindBuffer(gl.ARRAY_BUFFER, this.corner);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, l.buf);
        gl.bufferData(gl.ARRAY_BUFFER, l.data, gl.STATIC_DRAW);
        for (const i of [1, 2]) {
          gl.enableVertexAttribArray(i);
          gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 24, (i - 1) * 12);
          gl.vertexAttribDivisor(i, 1);
        }
      }
      const wide = l.width * this.dpr / 2 * Math.min(1, 9000 / this.cam.dist + 0.35);
      gl.uniform3f(u.uHow, wide, this.stretch, l.near);
      gl.uniform4fv(u.uC, l.colour);
      if (!l.parts) { gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, l.data.length / 6); continue; }
      // the parts that may be in view, those one after the other in one go
      const z = l.data[2] * this.stretch;
      let at = -1, n = 0;
      const go = () => {
        if (n) {
          for (const i of [1, 2]) gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 24, at * 24 + (i - 1) * 12);
          gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
        }
        n = 0;
      };
      gl.bindBuffer(gl.ARRAY_BUFFER, l.buf);
      for (const [first, many, w, s, e, no] of l.parts) {
        if (this.outside(w, s, z, e, no, z)) { go(); continue; }
        if (!n) at = first;
        n += many;
      }
      go();
    }
    gl.bindVertexArray(null);
  }
  // Everything that isn't ground: shapes made afresh for each picture, [x, y, z, r, g, b, a] to a corner
  over() {
    const gl = this.gl, u = this.plain.u, sea = this.sea * this.stretch, me = this.me, all = this.show.water;
    gl.useProgram(this.plain.p);
    gl.uniformMatrix4fv(u.uM, false, this.m);
    gl.bindVertexArray(this.free);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    const put = (v, near = 0, fade = [0, 0, 0, 0]) => {
      if (!v.length) return;
      gl.uniform1f(u.uNear, near);
      gl.uniform4fv(u.uFade, fade);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.freeBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.DYNAMIC_DRAW);
      gl.drawArrays(gl.TRIANGLES, 0, v.length / 7);
    };
    if (all || me && !me.ashore) { // the water: all of it, or a patch round you
      const r = all ? 12000 : Math.max(260, this.cam.dist * 0.9), x = all ? 0 : me.x, y = all ? 0 : me.y;
      const q = (i, j) => [x + i * r, y + j * r, sea, 0.1, 0.42, 0.72, all ? 0.24 : 0.13];
      const v = [...q(-1, -1), ...q(1, -1), ...q(-1, 1), ...q(-1, 1), ...q(1, -1), ...q(1, 1)];
      put(v, 0, [x, y, r, all ? 0 : 1]);
    }
    if (me) put(this.marker(), 0.0002);
  }
  // You: an arrow as big as a boat close to, and never too small to see, on the water or the ground, with a line
  // straight down to the sea floor marked every 10 m; round while it isn't known which way you're heading, grey once
  // the radio has lost where it is
  marker() {
    const m = this.me, Z = this.stretch, z = m.z * Z, out = [], px = this.metres(this.project(m.x, m.y, z)[2]);
    const s = Math.max(4.5, 15 * px), S = Math.sin(m.heading), C = Math.cos(m.heading), up = s * 0.06;
    const p = (a, b, c) => [m.x + (a * C + b * S) * s, m.y + (-a * S + b * C) * s, z + up + c * s];
    const tri = (a, b, c, k) => { for (const q of [a, b, c]) out.push(...q, ...k); };
    if (!m.ashore && m.floor !== null) {
      const r = this.right;
      const line = (z0, z1, half, k) => {
        const a = [m.x - r[0] * half, m.y - r[1] * half], b = [m.x + r[0] * half, m.y + r[1] * half];
        tri([...a, z0], [...b, z0], [...a, z1], k);
        tri([...a, z1], [...b, z0], [...b, z1], k);
      };
      line(m.floor * Z, z, 0.9 * px, [1, 1, 1, 0.95]);
      for (let d = 10; d < m.z - m.floor; d += 10) {
        const q = z - d * Z, big = d % 50 === 0;
        line(q - 0.7 * px, q + 0.7 * px, (big ? 9 : 5) * px, [1, 1, 1, big ? 1 : 0.8]);
      }
    }
    const q = (a, b) => p(a * 1.28, b * 1.28, -0.03), white = [1, 1, 1, 1]; // the white round it
    const k = m.lost ? [[0.62, 0.66, 0.70], [0.42, 0.46, 0.50], [0.36, 0.40, 0.44], [0.54, 0.58, 0.62]] :
      [[0.40, 0.72, 1], [0.20, 0.45, 0.78], [0.16, 0.38, 0.70], [0.27, 0.58, 0.95]];
    if (m.heading === null) {
      const n = 20, rim = (i, r) => [r * Math.cos(2 * Math.PI * i / n), r * Math.sin(2 * Math.PI * i / n)];
      for (let i = 0; i < n; i++) tri(q(0, 0), q(...rim(i, 0.84)), q(...rim(i + 1, 0.84)), white);
      for (let i = 0; i < n; i++) {
        const side = [0, 1, 2, 3][Math.floor(4 * i / n)];
        tri(p(0, 0, 0.42), p(...rim(i, 0.8), 0), p(...rim(i + 1, 0.8), 0), [...k[side], 1]);
      }
      return out;
    }
    const tip = p(0, 1.25, 0), l = p(-0.82, -0.9, 0), r = p(0.82, -0.9, 0), n = p(0, -0.48, 0), top = p(0, -0.1, 0.42);
    tri(q(0, 1.32), q(-0.92, -1.02), q(0, -0.5), white);
    tri(q(0, 1.32), q(0, -0.5), q(0.92, -1.02), white);
    tri(tip, l, top, [...k[0], 1]);
    tri(l, n, top, [...k[1], 1]);
    tri(n, r, top, [...k[2], 1]);
    tri(r, tip, top, [...k[3], 1]);
    return out;
  }
}
