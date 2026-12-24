// shaders.js - how the 3D sea floor is drawn, on the phone's graphics chip (view.js runs these): the sea-floor map's
// Dark colours, black water, bright blue depth lines, blue shallows, dark land; or the island as it is, green bush and
// bare rock. A line every 10 m, then 5 m and 1 m as you get closer, each as wide on the screen near and far. With the
// seabed's surface off, the lines alone.
"use strict";
const DARK = {
  edges: [0, 2, 5, 10, 20, 30, 50], // where one tint gives way to the next, metres deep
  // what dries, 0-2, 2-5, 5-10, 10-20, 20-30, 30-50, deeper. (The flat map's water past 50 m is black. Here that left nothing
  // between the lines to tell a rise from a hollow by, so the two deepest are a dark navy: enough for the light to show on)
  tints: [[52, 74, 40], [22, 78, 138], [14, 60, 116], [8, 44, 94], [4, 30, 70], [2, 18, 46], [1, 12, 34], [0, 10, 30]],
  ink: [70, 180, 255], land: [58, 40, 12], closed: [255, 70, 70],
  // the light on the sea floor: level ground is its tint as it is, and what leans to the light or away from it is this much
  // lighter or darker (the gain), between the least and the most of it. Gentle ground is all there is down deep
  lit: [1.7, 0.25, 1.85],
  // the sea floor with its shading and without its colours: this one tone for every depth, so its shape shows between the lines
  plain: [2, 15, 40],
  dim: 8 // close in, the distance darkens from this many times the view's own distance on: one rise stands out from the next
};
const HIGH_WATER = 2.1; // metres above chart datum: high water at springs, where the land starts
const MID_X = (SCENE.x + SCENE.side / 2 - SCENE.cx).toFixed(1); // the middle of the square it all lies in
const MID_Y = (SCENE.y + SCENE.side / 2 - SCENE.cy).toFixed(1);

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
const ground = holes => `#version 300 es
${holes ? "#define HOLES" : ""}
precision highp float; precision highp int; precision highp usampler2D; precision mediump sampler2D;
in vec2 vT; in vec3 vP; in float vS; out vec4 o;
uniform usampler2D uH, uK; uniform sampler2D uL; uniform vec4 uAt, uZ; uniform vec3 uEye;
uniform float uDpr, uFar, uDim, uPx, uReal, uFine, uFaint; uniform int uPart; uniform vec4 uLit;
uniform vec4 uShow;                     // lines, the reserve, fine lines, the scene's own edge
uniform vec4 uMe, uPick;                // a ring on the ground: x, y, its radius (m), on
uniform vec2 uR[7]; uniform vec3 uTint[8]; uniform float uEdge[7]; uniform vec3 uInk, uLand, uClosed;
const vec3 NIGHT = vec3(0.0, 0.012, 0.028);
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
// the lines at a height: how strongly to ink this dot, w metres of height across
float lines(float h, float w, float guess, float coarse) {
  float broken = guess > 0.5 ? step(0.45, fract((vP.x + vP.y * 0.6) / 9.0)) : 1.0;
  float m1 = line(h, 1.0, w, 0.45 * uDpr) * smoothstep(0.17, 0.085, w) * uShow.z * (1.0 - coarse) * 0.50;
  float m5 = line(h, 5.0, w, 0.52 * uDpr) * smoothstep(0.95, 0.5, w) * 0.78 * mix(1.0, 0.6, coarse);
  float m10 = line(h, 10.0, w, 0.62 * uDpr) * smoothstep(2.9, 1.5, w) * mix(1.0, 0.75, coarse);
  float m50 = line(h, 50.0, w, 0.95 * uDpr) * smoothstep(17.0, 9.0, w);
  return max(max(m1, m5), max(m10, m50)) * broken;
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
  float far = distance(uEye, vP), fog = far / uFar, dim = far / uDim;
  fog = max(1.0 - exp(-fog * fog), min(0.35, 1.0 - exp(-dim * dim)));
  float graze = max(length(dFdx(vP.xy)), length(dFdy(vP.xy))) / (far * uPx);
  float clean = vS > 0.0005 ? 0.0 : smoothstep(16.0, 8.0, graze);       // no lines on a face seen edge on
  float guess = kind == 5u || kind == 7u ? 1.0 : 0.0, coarse = kind == 6u ? 1.0 : 0.0;
  float ringed = max(ring(uMe), ring(uPick));
  float rim = 1.0 - uShow.w * smoothstep(6900.0, 8050.0, max(abs(vP.x - ${MID_X}), abs(vP.y - ${MID_Y})));
  if (uPart == 1) {                     // the seabed's shape, to know what is behind it; and nothing of it to see
#ifdef HOLES
    if (!sea || kind == 8u) discard;
#endif
    o = vec4(NIGHT, 1.0);
    return;
  }
  if (uPart == 2) {                     // its lines alone, over that: those behind other ground faintly (uFaint)
    float a = 0.0;
    vec3 c = uInk;
    if (sea && kind != 8u) {
      if (uShow.x > 0.5) a = clean * lines(h, w, guess, coarse);
      if (uShow.y > 0.5) {
        vec2 q = closed(clean);
        float r = max(q.x, q.y);
        c = mix(c, uClosed, r / max(r + a * (1.0 - r), 1e-4));
        a = r + a * (1.0 - r);
      }
      c = mix(c, vec3(1.0), ringed);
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
  if (kind == 8u) {                     // a lake
    c = uReal > 0.5 ? vec3(0.030, 0.105, 0.095) : vec3(0.008, 0.055, 0.10);
    float e = KIND(2,0) != 8u || KIND(-2,0) != 8u || KIND(0,2) != 8u || KIND(0,-2) != 8u ? 1.0 : 0.0;
    if (uReal < 0.5) c = mix(c, uInk * 0.7, e);
  } else if (sea) {
    float d = -h;
    c = uTint[0];
    for (int k = 0; k < 7; k++) c = mix(c, uTint[k + 1], smoothstep(-0.7, 0.7, (d - uEdge[k]) / w));
    // the light on its tint (uLit: how strongly, the least and the most of it), and over that a glow in the lines' own blue,
    // faint on the flat and stronger on what faces the light (uLit.w: 0 with the shading off, when the tints are flat)
    c = c * clamp(1.0 + uLit.x * (min(lit, 1.7) - 1.0), uLit.y, uLit.z) + uLit.w * uInk * vec3(0.55, 0.85, 1.0) * (0.075 * lit * lit +
      0.085 * crest * smoothstep(0.0, 0.8, abs(crest)) + 0.07 * smoothstep(0.12, 0.75, steep) * lit);
    if (uShow.x > 0.5) c = mix(c, uInk, clean * lines(h, w, guess, coarse) * (0.62 + 0.38 * min(lit, 1.2)));
    if (guess > 0.5) c = mix(c, vec3(0.45, 0.5, 0.55), 0.10 * step(0.5, fract((vP.x - vP.y) / 6.0)));
  } else if (uReal > 0.5 && kind != 7u) {
    // the island as it is: bush where the laser found treetops above the ground, bare rock where it's steep, sand and
    // grass where it isn't
    vec4 q = vec4(BUSH(-1.5,-1.5), BUSH(1.5,-1.5), BUSH(-1.5,1.5), BUSH(1.5,1.5)) * 51.0;
    float tall = BUSH(0,0) * 51.0, mean = dot(q, vec4(0.25));
    vec2 t = vec2(q.y + q.w - q.x - q.z, q.x + q.y - q.z - q.w) / (6.0 * uAt.z) * 0.42;
    float slope = length(s), bush = smoothstep(0.8, 3.2, tall), low = h - ${HIGH_WATER.toFixed(2)};
    float sun = max(dot(normalize(vec3(-s * uZ.z - t * min(1.0, 1.6 / max(length(t), 1e-3)), 1.0)), L), 0.0) / L.z;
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
    c = mix(c, leaf, bush);
    c *= (0.30 + 0.72 * min(sun, 1.7)) * 0.92;
  } else {
    c = uLand * (0.30 + 0.85 * min(lit, 1.8)) + vec3(0.05, 0.035, 0.012) * crest;
    if (kind == 7u) {                   // an islet nobody has measured: hatched, its height a guess
      if (uReal > 0.5) c = mix(vec3(0.50, 0.45, 0.37), vec3(0.16, 0.22, 0.09), smoothstep(6.0, 11.0, h)) *
        (0.35 + 0.65 * min(lit, 1.7));
      c = mix(c, vec3(0.45, 0.42, 0.38), 0.22 * step(0.5, fract((vP.x - vP.y) / 6.0)));
    }
  }
  if (uShow.y > 0.5 && sea && kind != 8u) {
    vec2 q = closed(clean);
    c = mix(mix(c, uClosed, q.x), uClosed, q.y);
  }
  c = mix(c, vec3(1.0), ringed);
  o = vec4(mix(c * rim, NIGHT, fog), 1.0);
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
void main() {
  vec4 p = uM * vec4(a.xy, a.z * uHow.y, 1.0), q = uM * vec4(b.xy, b.z * uHow.y, 1.0);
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
precision highp float; uniform vec4 uC; out vec4 o; void main() { o = uC; }`;
