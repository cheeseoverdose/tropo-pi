// shaders.js - how the 3D sea floor is drawn, on the phone's graphics chip (view.js runs these): the sea-floor map's
// Dark colours, black water, bright blue depth lines, blue shallows, dark land; or the island as it is, green bush and
// bare rock. A line every 10 m, then 5 m and 1 m as you get closer, and every 50 m and 250 m from far off, each as wide
// on the screen near and far. Where the sea floor is only an estimate from a coarse grid its lines are paler and fewer. With the
// seabed's surface off, the lines alone.
"use strict";
// The colours it can be shown in. Dark: the sea-floor map's own dark set, for the shade and the night. Bright: the flat
// map's light set, pale water and dark lines, as a paper chart has them. High contrast: white shallows and black lines,
// a little bolder, for the sun straight on the glass. PAL is the one in use (setColours)
const EDGES = [0, 2, 5, 10, 20, 30, 50]; // where one tint gives way to the next, metres deep
const COLOURS = { dark: {
  name: "Dark",
  edges: EDGES,
  // what dries, 0-2, 2-5, 5-10, 10-20, 20-30, 30-50, deeper. (The flat map's water past 50 m is black. Here that left nothing
  // between the lines to tell a rise from a hollow by, so the two deepest are a dark navy: enough for the light to show on)
  tints: [[52, 74, 40], [22, 78, 138], [14, 60, 116], [8, 44, 94], [4, 30, 70], [2, 18, 46], [1, 12, 34], [0, 10, 30]],
  ink: [70, 180, 255], land: [58, 40, 12], closed: [255, 70, 70],
  // the light on the sea floor: level ground is its tint as it is, and what leans to the light or away from it is this much
  // lighter or darker (the gain), between the least and the most of it. Gentle ground is all there is down deep
  lit: [1.7, 0.25, 1.85],
  // the sea floor with its shading and without its colours: this one tone for every depth, so its shape shows between the lines
  plain: [2, 15, 40],
  dim: 8, // close in, the distance darkens from this many times the view's own distance on: one rise stands out from the next
  sky: [0, 3, 7], glow: 1, // what is behind it all and what the distance fades to; the lines' own light on what faces it
  landlit: [0.30, 0.85, 1], // the land when it isn't in its real colours: its tone in the shade, how much the light adds, its crests
  real: 1, ring: [255, 255, 255], lake: [[8, 27, 24], [2, 14, 26]], hatch: [115, 128, 140, 0.10], bold: 1,
  shore: [0.90, 0.95, 0.98, 0.9], track: [0.93, 0.90, 0.81, 0.85],
  ink2: { text: "#fff", water: "#8ccbff", small: "#d8d3c6", closed: "#ff6a6a", edge: "rgba(0,0,0,.9)", spot: "#ebf0f5",
    stalk: ["rgba(0,0,0,.6)", "rgba(255,255,255,.85)"], dot: "#fff", cross: ["#000", "#fff"] }
}, bright: {
  name: "Bright",
  edges: EDGES,
  tints: [[230, 232, 196], [214, 241, 243], [191, 230, 241], [168, 216, 238], [144, 199, 233], [121, 182, 226], [101, 165, 217],
    [84, 147, 203]],
  ink: [8, 34, 100], land: [226, 222, 204], closed: [200, 16, 16],
  lit: [0.55, 0.60, 1.10], plain: [198, 222, 238], dim: 8, sky: [222, 234, 242], glow: 0, landlit: [0.52, 0.44, 0],
  real: 1.18, ring: [14, 34, 94], lake: [[20, 60, 62], [150, 205, 232]], hatch: [8, 34, 100, 0.10], bold: 1,
  shore: [0.08, 0.18, 0.39, 0.9], track: [0.93, 0.90, 0.81, 0.85],
  ink2: { text: "#0e225e", water: "#0b4a9e", small: "#4a3a22", closed: "#c81010", edge: "rgba(255,255,247,.95)", spot: "#0e225e",
    stalk: ["rgba(255,255,255,.75)", "rgba(14,34,94,.9)"], dot: "#0e225e", cross: ["#fffff7", "#0c143c"] }
}, sharp: {
  name: "High contrast",
  edges: EDGES,
  tints: [[240, 226, 170], [255, 255, 255], [232, 244, 255], [206, 230, 252], [176, 212, 246], [144, 192, 238], [112, 170, 228],
    [84, 148, 216]],
  ink: [0, 0, 0], land: [236, 236, 230], closed: [220, 0, 0],
  lit: [0.45, 0.70, 1.06], plain: [214, 230, 244], dim: 8, sky: [255, 255, 255], glow: 0, landlit: [0.60, 0.36, 0],
  real: 1.25, ring: [0, 0, 0], lake: [[20, 60, 62], [176, 212, 246]], hatch: [0, 0, 0, 0.12], bold: 1.3,
  shore: [0, 0, 0, 0.95], track: [0.98, 0.96, 0.88, 0.95],
  ink2: { text: "#000", water: "#002a7a", small: "#3a2a12", closed: "#d00000", edge: "rgba(255,255,255,1)", spot: "#000",
    stalk: ["rgba(255,255,255,.8)", "rgba(0,0,0,.95)"], dot: "#000", cross: ["#fff", "#000"] }
} };
let PAL = COLOURS.dark;
function setColours(k) { PAL = COLOURS[k] || COLOURS.dark; }
const HIGH_WATER = 2.1; // metres above chart datum: high water at springs, where the land starts
// The middle of the square it all lies in, and how far from it the picture fades where the map says its edge should
const MID = () => [(SCENE.x + SCENE.side / 2 - SCENE.cx).toFixed(1), (SCENE.y + SCENE.side / 2 - SCENE.cy).toFixed(1),
  (0.4211 * SCENE.side).toFixed(1), (0.4913 * SCENE.side).toFixed(1)];

// The ground: a patch of a square, its corners lifted to their heights. A mesh coarser than the cells takes the mean of
// those round each corner, or a cliff would turn into spikes (reader.js reckons with the same mesh)
const GROUND_V = `#version 300 es
#define EDGE ${EDGE.toFixed(1)}
precision highp float; precision highp int; precision highp usampler2D;
layout(location=0) in vec4 a;           // column, row, 1 for the skirt round a patch's edge
uniform usampler2D uH; uniform ivec2 uFrom; uniform int uStride; uniform vec4 uAt, uZ; uniform mat4 uM;
out vec2 vT; out vec3 vP; out float vS;
void main() {
  ivec2 t = uFrom + ivec2(a.xy) * uStride;
  float h = 0.0, w = 0.0;
  int s = min(uStride / 2, ${EDGE});
  for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
    if (s == 0 && (i != 0 || j != 0)) continue;
    uint v = texelFetch(uH, t + ivec2(i, j) * s, 0).r;
    float k = float((2 - abs(i)) * (2 - abs(j)));
    if (v != 65535u) { h += (float(v) * uZ.x - uZ.y) * k; w += k; }
  }
  h = w > 0.0 ? h / w : uAt.w;
  vS = a.z;
  vT = vec2(t);
  vP = vec3(uAt.x + (float(t.x) - EDGE) * uAt.z, uAt.y - (float(t.y) - EDGE) * uAt.z, h * uZ.z);
  gl_Position = uM * vec4(vP - vec3(0, 0, a.z * uZ.w), 1.0);
}`;

// ... and its colour, for every dot. Two programs of it: a phone's graphics chip skips what is hidden behind nearer
// ground only while nothing in the program can leave a dot out, so just the patches with holes in them get the one
// that can.
// uPart: 0 all of it; with the seabed's surface off, 1 its shape alone, in the black behind it, 2 its lines, 3 the land
// (White Island's middle, from the middle that everything is drawn from. A function: the map's own middle comes with about.json)
const ashy = () => `vec2(${(516200 - SCENE.cx).toFixed(1)}, ${(5847400 - SCENE.cy).toFixed(1)})`;
const ground = holes => `#version 300 es
${holes ? "#define HOLES" : ""}
precision highp float; precision highp int; precision highp usampler2D; precision mediump sampler2D;
in vec2 vT; in vec3 vP; in float vS; out vec4 o;
uniform usampler2D uH, uK; uniform sampler2D uL; uniform vec4 uAt, uZ; uniform vec3 uEye;
uniform float uDpr, uFar, uDim, uPx, uReal, uFine, uFaint, uLw, uRealGain; uniform int uPart; uniform vec4 uLit, uHatch;
uniform vec3 uSky, uRing, uLandLit, uLake[2];
uniform vec4 uShow;                     // lines, the reserve, fine lines, the scene's own edge
uniform vec4 uMe, uPick;                // a ring on the ground: x, y, its radius (m), on
uniform vec3 uBlank;                    // the sea whose depth isn't known, one colour
uniform vec2 uR[7]; uniform vec3 uTint[8]; uniform float uEdge[7]; uniform vec3 uInk, uLand, uClosed;
#define KIND(x,y) texelFetch(uK, ivec2(vT + 0.5) + ivec2(x, y), 0).r
#define BUSH(x,y) texture(uL, uv + vec2(x, y) / ${SIDE}.0).a
float line(float v, float every, float w, float half_) {
  float e = abs(fract(v / every + 0.5) - 0.5) * every;
  return 1.0 - smoothstep(half_ - 0.55, half_ + 0.55, e / w);
}
float ring(vec4 q) {
  float d = distance(vP.xy, q.xy), w = max(fwidth(d), 1e-4);
  return q.w * (1.0 - smoothstep(0.9 * uDpr, 0.9 * uDpr + 1.0, abs(d - q.z) / w));
}
float seg(vec2 p, vec2 a, vec2 b) {
  vec2 d = b - a;
  return distance(p, a + d * clamp(dot(p - a, d) / dot(d, d), 0.0, 1.0));
}
// how much of the ground here is bare ash, crater floor and pale ground: of the four cells round it, each by how near it is
vec3 cover() {
  ivec2 i = ivec2(floor(vT));
  vec2 f = vT - vec2(i);
#define COVER(x,y) texelFetch(uK, i + ivec2(x, y), 0).r
  uvec4 k = uvec4(COVER(0,0), COVER(1,0), COVER(0,1), COVER(1,1));
  vec4 w = vec4((1.0 - f.x) * (1.0 - f.y), f.x * (1.0 - f.y), (1.0 - f.x) * f.y, f.x * f.y);
  return vec3(dot(w, vec4(equal(k, uvec4(12u)))), dot(w, vec4(equal(k, uvec4(13u)))), dot(w, vec4(equal(k, uvec4(14u)))));
}
// the height here from the four round it, or where a cell is several dots wide from the sixteen, along a smooth curve
#define AT(x,y) texelFetch(uH, i + ivec2(x, y), 0).r
#ifdef HOLES
float val(uint v, float d) { return v == 65535u ? d : float(v); }
#else
#define val(v, d) float(v)
#endif
float height(ivec2 i, vec2 f, vec4 c) {
  if (uFine < 0.5) return mix(mix(c.x, c.y, f.x), mix(c.z, c.w, f.x), f.y);
  vec2 q = 1.0 - f, f2 = f * f, f3 = f2 * f;
  vec4 bx = vec4(q.x*q.x*q.x, 3.0*f3.x - 6.0*f2.x + 4.0, -3.0*f3.x + 3.0*f2.x + 3.0*f.x + 1.0, f3.x) / 6.0;
  vec4 by = vec4(q.y*q.y*q.y, 3.0*f3.y - 6.0*f2.y + 4.0, -3.0*f3.y + 3.0*f2.y + 3.0*f.y + 1.0, f3.y) / 6.0;
  return dot(by, vec4(
    dot(bx, vec4(val(AT(-1,-1), c.x), val(AT(0,-1), c.x), val(AT(1,-1), c.y), val(AT(2,-1), c.y))),
    dot(bx, vec4(val(AT(-1,0), c.x), c.x, c.y, val(AT(2,0), c.y))),
    dot(bx, vec4(val(AT(-1,1), c.z), c.z, c.w, val(AT(2,1), c.w))),
    dot(bx, vec4(val(AT(-1,2), c.z), val(AT(0,2), c.z), val(AT(1,2), c.w), val(AT(2,2), c.w)))));
}
// The depth lines at a height: how strongly to ink this dot, w metres of height across and "far" metres off.
// How many there are goes by how big a stretch of sea is in the picture. Each sort is there up to one distance and gone by
// another: every metre close in, then every 5, 10 and 50, and from 40 km or so only every 250. Of the whole bay there are
// none, but for the shore's: its colours and its shape say enough. (With the seabed's surface switched off the lines are all
// there is of it, so every 50 m stays for half as far again and every 250 for three times as far.) In deep water the close-set sorts go sooner, as on a chart.
// A big screen has room for more, so it keeps each a little longer. And a sort shows only where it has room, 13 points of the
// screen to the next line, and is gone by 7 (18 and 10 in deep water). How steep it is for that is the slope over twenty
// cells, or most of the mean of three some four cells round where that is more (rough ground, small tops), so the lines
// come and go by the region and not from dot to dot.
// An estimate's (a coarse grid, run in between old soundings) are paler than a survey's; so are ships' sonar's every 100 m
float upto(float off, float full, float gone) { return 1.0 - smoothstep(full, gone, off); }
float lines(float h, float w, float guess, float coarse, float far) {
  float off = far / clamp(sqrt(0.00175 / (uPx * uDpr)), 0.9, 1.6);
  float main_ = uPart == 2 ? off * 0.35 : off, half_ = uPart == 2 ? off * 0.65 : off;   // (2: the lines alone)
  if (main_ > 68000.0) return 0.0;
  float t = 0.0, wide = max(length(dFdx(vP.xy)), length(dFdy(vP.xy))) * uDpr;           // metres to a point
  float est = coarse > 0.0 ? 1.0 : 0.0, deep = smoothstep(60.0, 120.0, -h), deeper = smoothstep(220.0, 420.0, -h);
  float near = 1.0 - smoothstep(1200.0, 2400.0, off);
  float m1 = line(h, 1.0, w, 0.45 * uLw) * uShow.z * 0.50 * (1.0 - est) * upto(off, mix(2400.0, 1200.0, deep), mix(4600.0, 2400.0, deep));
  float m5 = line(h, 5.0, w, mix(0.52, 0.45, est) * uLw) * mix(0.78, 0.42, est) * upto(off, mix(3600.0, 2400.0, deep), mix(7000.0, 4600.0, deep));
  float m10 = line(h, 10.0, w, mix(0.62, 0.52, est) * uLw) * mix(1.0, 0.58, est) * upto(off, mix(15000.0, 6500.0, deep), mix(30000.0, 13000.0, deep));
  float m50 = line(h, 50.0, w, mix(0.95, 0.62, est) * uLw) * mix(1.0, 0.70, est) * upto(half_, mix(26000.0, 14000.0, deeper), mix(46000.0, 28000.0, deeper));
  float m250 = line(h, 250.0, w, mix(1.00, 0.75, est) * uLw) * mix(1.0, 0.82, est) * upto(main_, 34000.0, 64000.0);
  float m1000 = line(h, 1000.0, w, 0.90 * uLw) * 0.90 * upto(main_, 38000.0, 68000.0);
  if (max(max(max(m1, m5), max(m10, m50)), max(m250, m1000)) <= 0.0) return 0.0;        // none here: most of the picture
  for (int k = 0; k < 3; k++) {
    vec2 o = k == 0 ? vec2(3.5, 1.5) : k == 1 ? vec2(-3.0, 2.0) : vec2(-0.5, -3.5);
    vec2 l = (textureLod(uL, (vT + 0.5 + o) / ${SIDE}.0, 0.0).rg * 255.0 - 128.0) / 127.0;
    t += length(l / (1.02 - abs(l)));
  }
  ivec2 p = ivec2(vT + 0.5), a = clamp(p - 10, 0, ${SIDE - 1}), b = clamp(p + 10, 0, ${SIDE - 1});
  uvec4 q = uvec4(texelFetch(uH, ivec2(a.x, p.y), 0).r, texelFetch(uH, ivec2(b.x, p.y), 0).r, texelFetch(uH, ivec2(p.x, a.y), 0).r, texelFetch(uH, ivec2(p.x, b.y), 0).r);
  float slope = any(equal(q, uvec4(65535u))) ? 0.0 : length(vec2(float(q.y) - float(q.x), float(q.w) - float(q.z)) / vec2(b - a)) * uZ.x / uAt.z;
  float s = max(slope, 0.18 * t) * wide;               // metres of height to a point
#define ROOM(every) smoothstep(every / mix(7.0, 10.0, deep), every / mix(13.0, 18.0, deep), s)
  float own = near * (1.0 - est);                      // close in a survey's fine lines go by the ground right here
  m1 *= mix(ROOM(1.0), smoothstep(0.17, 0.085, w), near);
  m5 *= mix(ROOM(5.0), smoothstep(0.95, 0.5, w), own);
  m10 *= mix(ROOM(10.0), smoothstep(2.9, 1.5, w), own);
  m50 *= ROOM(50.0);
  m250 *= ROOM(250.0);
  m1000 *= ROOM(1000.0);
  float broken = guess > 0.5 ? step(0.45, fract((vP.x + vP.y * 0.6) / 9.0)) : 1.0, pale = coarse > 0.0 && coarse < 0.75 ? 1.2 : 1.0;
  return max(max(max(m1, m5), max(m10, m50)), max(m250, m1000)) * broken * pale * mix(1.0, 0.75, smoothstep(12000.0, 40000.0, off) * (1.0 - est));
}
// the marine reserve: how red this dot is, for its edge (y) and for the bars across it (x)
vec2 closed(float clean) {
  bool in_ = false;
  float e = 1e9;
  vec2 p = vP.xy;
  for (int k = 0, j = 6; k < 7; j = k++) {
    if ((uR[k].y > p.y) != (uR[j].y > p.y) &&
        p.x < (uR[j].x - uR[k].x) * (p.y - uR[k].y) / (uR[j].y - uR[k].y) + uR[k].x) in_ = !in_;
    if (k > 0) e = min(e, seg(p, uR[j], uR[k]));
  }
  float ew = max(length(vec2(dFdx(p.x), dFdx(p.y))) + length(vec2(dFdy(p.x), dFdy(p.y))), 1e-3) * 0.6;
  float gap = 130.0 * exp2(clamp(ceil(log2(ew * 0.42 * uDpr)), 0.0, 5.0));
  float bar = abs(fract((p.x + p.y) / gap) - 0.5) * gap * 0.7071;
  return vec2(in_ ? 0.50 * clean * (1.0 - smoothstep(0.35 * uDpr, 0.35 * uDpr + 1.0, bar / ew)) *
    step(0.45, fract((p.x - p.y) / (gap * 0.45))) : 0.0,
    0.95 * (1.0 - smoothstep(1.0 * uDpr, 1.0 * uDpr + 1.0, e / ew)));
}
void main() {
  vec2 b = floor(vT), f = vT - b; ivec2 i = ivec2(b);
  uvec4 n = uvec4(AT(0,0), AT(1,0), AT(0,1), AT(1,1));
#ifdef HOLES
  if (any(equal(n, uvec4(65535u)))) discard;
#endif
  float h = height(i, f, vec4(n)) * uZ.x - uZ.y, w = max(fwidth(h), 1e-4);
  bool sea = h < ${HIGH_WATER.toFixed(2)};
  uint kind = KIND(0,0);
#ifdef HOLES
  // the plain map round the surveys: its sea has one colour and no lines, and so has what is between it and the land; its
  // land is coloured as rough land is
#define CELL(x,y) texelFetch(uK, i + ivec2(x, y), 0).r
  bool blank = sea && any(equal(uvec4(CELL(0,0), CELL(1,0), CELL(0,1), CELL(1,1)), uvec4(252u)));
  if (kind == 251u || kind == 252u) kind = 9u;
#else
  const bool blank = false;
#endif
  float far = distance(uEye, vP), fog = far / uFar, dim = far / uDim;
  fog = max(1.0 - exp(-fog * fog), min(0.35, 1.0 - exp(-dim * dim)));
  float wide = max(length(dFdx(vP.xy)), length(dFdy(vP.xy))), graze = wide / (far * uPx);       // wide: metres to a dot
  float clean = vS > 0.0005 ? 0.0 : smoothstep(16.0, 8.0, graze);       // no lines on a face seen edge on
  float guess = kind == 5u || kind == 7u ? 1.0 : 0.0, coarse = kind == 6u || kind == 11u ? 1.0 : kind == 10u ? 0.5 : 0.0;
  float ringed = max(ring(uMe), ring(uPick));
  float rim = 1.0 - uShow.w * smoothstep(${MID()[2]}, ${MID()[3]}, max(abs(vP.x - ${MID()[0]}), abs(vP.y - ${MID()[1]})));
  if (uPart == 1) {                     // the seabed's shape, to know what is behind it; and nothing of it to see
#ifdef HOLES
    if (!sea || kind == 8u) discard;
#endif
    o = vec4(uSky, 1.0);
    return;
  }
  if (uPart == 2) {                     // its lines alone, over that: those behind other ground faintly (uFaint)
    float a = 0.0;
    vec3 c = uInk;
    if (sea && kind != 8u) {
      if (uShow.x > 0.5 && !blank) a = clean * lines(h, w, guess, coarse, far);
      if (uShow.y > 0.5) {
        vec2 q = closed(clean);
        float r = max(q.x, q.y);
        c = mix(c, uClosed, r / max(r + a * (1.0 - r), 1e-4));
        a = r + a * (1.0 - r);
      }
      c = mix(c, uRing, ringed);
      a = max(a, ringed);
    }
    o = vec4(c, a * uFaint * rim * (1.0 - fog));
    return;
  }
#ifdef HOLES
  if (uPart == 3 && sea && kind != 8u) discard;
#endif
  vec2 uv = (vT + 0.5) / ${SIDE}.0;
  vec3 lean = (texture(uL, uv).rgb * 255.0 - 128.0) / 127.0;
  vec2 s = lean.xy / (1.02 - abs(lean.xy));
  vec3 up = normalize(vec3(-s * uZ.z, 1.0)), L = normalize(vec3(-0.62, 0.55, 0.62));
  float lit = max(dot(up, L), 0.0) / L.z, steep = 1.0 - up.z, crest = lean.z;
  vec3 c;
  if (kind == 8u || kind == 15u) {      // a lake; White Island's is a milky green
    c = uReal < 0.5 ? uLake[1] : kind == 8u ? uLake[0] : vec3(0.73, 0.83, 0.78) * uRealGain;
    float e = KIND(2,0) != kind || KIND(-2,0) != kind || KIND(0,2) != kind || KIND(0,-2) != kind ? 1.0 : 0.0;
    if (uReal < 0.5) c = mix(c, uInk * 0.7, e);
  } else if (blank) {
    c = uBlank;
  } else if (sea) {
    float d = -h;
    c = uTint[0];
    for (int k = 0; k < 7; k++) c = mix(c, uTint[k + 1], smoothstep(-0.7, 0.7, (d - uEdge[k]) / w));
    // the light on its tint (uLit: how strongly, the least and the most of it), and over that a glow in the lines' own blue,
    // faint on the flat and stronger on what faces the light (uLit.w: 0 with the shading off, when the tints are flat)
    c = c * clamp(1.0 + uLit.x * (min(lit, 1.7) - 1.0), uLit.y, uLit.z) + uLit.w * uInk * vec3(0.55, 0.85, 1.0) * (0.075 * lit * lit +
      0.085 * crest * smoothstep(0.0, 0.8, abs(crest)) + 0.07 * smoothstep(0.12, 0.75, steep) * lit);
    if (uShow.x > 0.5) c = mix(c, uInk, clean * lines(h, w, guess, coarse, far) * (0.62 + 0.38 * min(lit, 1.2)));
    if (guess > 0.5) c = mix(c, uHatch.rgb, uHatch.a * step(0.5, fract((vP.x - vP.y) / 6.0)));
  } else if (uReal > 0.5 && kind == 9u) {
    // land known only as a rough shape: bush, darker the higher it is, and bare rock where it is steep
    vec3 leaf = mix(vec3(0.150, 0.215, 0.085), vec3(0.100, 0.160, 0.070), smoothstep(40.0, 420.0, h));
    c = mix(leaf, vec3(0.50, 0.45, 0.37), smoothstep(0.75, 1.25, length(s))) * (0.30 + 0.72 * min(lit, 1.7)) * 0.92;
  } else if (uReal > 0.5 && kind != 7u) {
    // the island as it is: bush where the laser found treetops above the ground, bare rock where it's steep, sand and
    // grass where it isn't
    vec4 q = vec4(BUSH(-1.5,-1.5), BUSH(1.5,-1.5), BUSH(-1.5,1.5), BUSH(1.5,1.5)) * 51.0;
    float tall = BUSH(0,0) * 51.0, mean = dot(q, vec4(0.25));
    vec2 t = vec2(q.y + q.w - q.x - q.z, q.x + q.y - q.z - q.w) / (6.0 * uAt.z) * 0.42;
    float slope = length(s), bush = smoothstep(0.8, 3.2, tall), low = h - ${HIGH_WATER.toFixed(2)};
    vec3 face = normalize(vec3(-s * uZ.z - t * min(1.0, 1.6 / max(length(t), 1e-3)), 1.0));
    float sun = min(max(dot(face, L), 0.0) / L.z, 1.7), lamp = 0.30 + 0.72 * sun;
    float crown = clamp((tall - mean) * 0.16, -0.6, 0.6);
    float patchy = 0.5 + 0.5 * sin(vP.x * 0.011 + sin(vP.y * 0.017) * 1.7) *
      sin(vP.y * 0.013 + sin(vP.x * 0.009) * 2.1);
    vec3 leaf = mix(vec3(0.115, 0.185, 0.070), vec3(0.235, 0.305, 0.115),
                    clamp(0.40 * patchy + 0.55 * crown + 0.25, 0.0, 1.0));
    vec3 rock = mix(vec3(0.47, 0.42, 0.34), vec3(0.62, 0.57, 0.48),
                    clamp(0.5 + crest * 0.6 + 0.25 * sin(h * 0.9 + vP.x * 0.02), 0.0, 1.0));
    vec3 sand = vec3(0.66, 0.59, 0.46), grass = mix(vec3(0.27, 0.32, 0.13), vec3(0.36, 0.37, 0.17), patchy);
    float bare = smoothstep(0.55, 1.05, slope), beach = smoothstep(4.5, 2.5, low) * smoothstep(0.34, 0.16, slope);
    float wave = smoothstep(9.0, 3.0, low) * (1.0 - beach);
    c = mix(mix(grass, sand, beach), rock, max(bare, wave));
    vec2 away = vP.xy - ${ashy()};
    if (max(abs(away.x), abs(away.y)) < 1700.0) {
      // White Island, as it is in photos from the air: bare ash, brown-grey and paler on the ridges than in the gullies, rusty in the
      // north-east; dark rock where it is steep and by the water; the crater's grey floor; and pale sand and crusts
      vec3 share = cover();
      float grain = 0.5 + 0.25 * sin(vP.x * 0.071 + 2.3 * sin(vP.y * 0.043)) + 0.25 * sin(vP.y * 0.087 + 1.9 * sin(vP.x * 0.037));
      float band = 0.5 + 0.5 * sin(h * 0.42 + 2.0 * sin(vP.x * 0.021) + 1.6 * sin(vP.y * 0.017));
      vec3 ash = mix(vec3(0.41, 0.35, 0.32), vec3(0.73, 0.64, 0.575), clamp(0.56 + 0.62 * crest + 0.22 * (grain - 0.5) + 0.12 * (patchy - 0.5), 0.0, 1.0));
      ash = mix(ash, ash * vec3(1.00, 0.87, 0.79), smoothstep(560.0, 140.0, distance(away, vec2(735.0, 285.0))));
      ash = mix(ash, mix(vec3(0.39, 0.35, 0.34), vec3(0.53, 0.40, 0.34), band * 0.8), smoothstep(0.95, 1.7, slope) * 0.8);
      vec3 bed = mix(vec3(0.46, 0.44, 0.43), vec3(0.62, 0.59, 0.56), clamp(0.3 + 0.55 * grain + 0.5 * crest, 0.0, 1.0));
      vec3 pale = mix(vec3(0.83, 0.77, 0.66), vec3(0.79, 0.76, 0.62), grain);
      float sum = share.x + share.y + share.z;
      if (sum > 0.0) {
        vec3 g = (ash * share.x + bed * share.y + pale * share.z) / sum;
        g = mix(g, vec3(0.38, 0.35, 0.33), max(wave * 0.75, beach * 0.45) * (share.x + share.y) / sum);
        c = mix(c, g, sum);
      }
      // (its crater opens to the south-east, away from the light: some comes back at it from there)
      lamp = 0.36 + 0.48 * sun + 0.36 * max(dot(face, vec3(0.70, -0.45, 0.55)), 0.0);
    }
    c = mix(c, leaf, bush);
    c *= lamp * 0.92 * uRealGain;
  } else {
    c = uLand * (uLandLit.x + uLandLit.y * min(lit, 1.8)) + vec3(0.05, 0.035, 0.012) * crest * uLandLit.z;
    if (kind == 7u) {                   // an islet nobody has measured: hatched, its height a guess
      if (uReal > 0.5) c = mix(vec3(0.50, 0.45, 0.37), vec3(0.16, 0.22, 0.09), smoothstep(6.0, 11.0, h)) *
        (0.35 + 0.65 * min(lit, 1.7)) * uRealGain;
      c = mix(c, vec3(0.45, 0.42, 0.38), 0.22 * step(0.5, fract((vP.x - vP.y) / 6.0)));
    }
  }
  if (uShow.y > 0.5 && sea && kind != 8u) {
    vec2 q = closed(clean);
    c = mix(mix(c, uClosed, q.x), uClosed, q.y);
  }
  c = mix(c, uRing, ringed);
  o = vec4(mix(c * rim, uSky, fog), 1.0);
}`;

// Flat colour, for the water and for you
const PLAIN_V = `#version 300 es
precision highp float;
layout(location=0) in vec3 p; layout(location=1) in vec4 c; uniform mat4 uM; uniform float uNear;
out vec4 vC; out vec3 vP;
void main() {
  vC = c; vP = p;
  gl_Position = uM * vec4(p, 1.0);
  gl_Position.z -= uNear * gl_Position.w;
}`;
const PLAIN_F = `#version 300 es
precision highp float;
in vec4 vC; in vec3 vP; uniform vec4 uFade; out vec4 o;
void main() {
  float a = vC.a;
  if (uFade.w > 0.0) a *= 1.0 - smoothstep(uFade.z * 0.55, uFade.z, distance(vP.xy, uFade.xy));
  o = vec4(vC.rgb, a);
}`;

// Lines on the ground that keep their width on the screen: a stretched square for each piece
const LINE_V = `#version 300 es
precision highp float;
layout(location=0) in vec2 k; layout(location=1) in vec3 a; layout(location=2) in vec3 b;
uniform mat4 uM; uniform vec2 uScreen;
uniform vec3 uHow;                      // width in dots, stretch, how far to bring it forward
uniform vec4 uEye;                      // the eye, and how far off the ground fades
out float vA;
void main() {
  vec4 p = uM * vec4(a.xy, a.z * uHow.y, 1.0), q = uM * vec4(b.xy, b.z * uHow.y, 1.0);
  float far = distance(uEye.xyz, k.x < 0.5 ? vec3(a.xy, a.z * uHow.y) : vec3(b.xy, b.z * uHow.y)) / uEye.w;
  vA = exp(-far * far) * smoothstep(1.4, 0.9, far);     // a line goes with the ground it lies on, and a little sooner
  const float near = 0.5;
  if (p.w < near && q.w < near) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  if (p.w < near) p = mix(p, q, (near - p.w) / (q.w - p.w));
  else if (q.w < near) q = mix(q, p, (near - q.w) / (p.w - q.w));
  vec2 d = (q.xy / q.w - p.xy / p.w) * uScreen;
  float l = length(d);
  d = l > 1e-5 ? d / l : vec2(1.0, 0.0);
  vec4 o = k.x < 0.5 ? p : q;
  o.xy += (vec2(-d.y, d.x) * k.y + d * (k.x - 0.5)) * uHow.x / uScreen * o.w;
  o.z -= uHow.z * o.w;
  gl_Position = o;
}`;
const LINE_F = `#version 300 es
precision highp float; uniform vec4 uC; in float vA; out vec4 o; void main() { o = vec4(uC.rgb, uC.a * vA); }`;
