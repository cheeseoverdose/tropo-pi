// sat.js - the Satellites page's sums, done on the phone: where a satellite is (SGP4, the model Keplerian elements are
// made for), when it passes over a place, where to point, and what its Doppler shift does to the uplink and the
// downlink. The Pi keeps the elements (sat_store.py) and the phone's own clock gives the time, so the passes are
// right in the field with no internet, whatever the Pi's clock says.
//
//   SAT.tle(l1, l2)                 the two lines read: a record for the calls below, or one with .error
//   SAT.look(rec, obs, ms)          {az, el (degrees), range (km), rate (km/s, away is positive), lit} at a Unix ms
//   SAT.passes(rec, obs, ms, opt)   the passes from then on: [{aos, tca, los (ms), max, azAos, azMax, azLos, up,
//                                   path: [[az, el]...], litAos, litMax, litLos}]; opt: hours (24), minEl (0), most (20)
//   SAT.doppler(hz, rate, up)       the frequency to set: a downlink as it arrives, or (up) the uplink that arrives
//                                   on the satellite's own frequency
//   SAT.observer(lat, lon, altM)    a place for the calls above
//   SAT.grid(lat, lon), SAT.fromGrid(text)   a Maidenhead locator and back (the middle of its square)
//
// The model: SGP4 as in Spacetrack Report 3 and its 2006 revision (Vallado, Crawford, Hujsak, Kelso), near-Earth
// satellites only: one with a period of 225 minutes or more (a geostationary one) is .deep, and is not worked out.
// Coordinates: the elements' own frame turned by Greenwich sidereal time, without polar motion: a few hundred metres
// at the most, under what the elements themselves are good for.
// Tests: tests/test_sat_js.py (positions against the reference implementation, passes, Doppler, the grid).
"use strict";
const SAT = (() => {
  const PI = Math.PI, TWO_PI = 2 * PI, D2R = PI / 180, R2D = 180 / PI;
  // WGS-72, as the elements are made with
  const RE = 6378.135, XKE = 0.0743669161331734, J2 = 0.001082616, J3 = -0.00000253881, J4 = -0.00000165597,
    J3OJ2 = J3 / J2, X2O3 = 2 / 3, VKMPS = RE * XKE / 60;
  // WGS-84, for the place on the ground
  const A84 = 6378.137, E2 = 0.00669437999014, OMEGA = 7.29211514670698e-5, C_KMS = 299792.458;
  const mod2pi = x => { x %= TWO_PI; return x < 0 ? x + TWO_PI : x; };

  function jday(y, mo, d, h, mi, s) {
    return 367 * y - Math.floor(7 * (y + Math.floor((mo + 9) / 12)) * 0.25) + Math.floor(275 * mo / 9) + d + 1721013.5 +
      ((s / 60 + mi) / 60 + h) / 24;
  }
  const checksum = l => { let n = 0; for (let i = 0; i < 68; i++) { const c = l[i]; if (c >= "0" && c <= "9") n += +c; else if (c === "-") n++; }
    return n % 10 === +l[68]; };

  function tle(l1, l2) {
    const bad = why => ({ error: why });
    if (typeof l1 !== "string" || typeof l2 !== "string" || l1.length !== 69 || l2.length !== 69 || l1[0] !== "1" || l2[0] !== "2")
      return bad("not two 69-character lines");
    if (!checksum(l1) || !checksum(l2)) return bad("the checksum");
    const f = (l, a, b) => parseFloat(l.slice(a, b));
    const yy = parseInt(l1.slice(18, 20), 10), days = f(l1, 20, 32);
    const mant = parseFloat((l1[53] === "-" ? "-" : "") + "0." + l1.slice(54, 59).replace(/ /g, "0")),
      exp = parseInt(l1.slice(59, 61), 10);
    const r = { norad: parseInt(l1.slice(2, 7), 10), bstar: mant * Math.pow(10, exp || 0),
      inclo: f(l2, 8, 16) * D2R, nodeo: f(l2, 17, 25) * D2R, ecco: parseFloat("0." + l2.slice(26, 33).replace(/ /g, "0")),
      argpo: f(l2, 34, 42) * D2R, mo: f(l2, 43, 51) * D2R, revs: f(l2, 52, 63) };
    if (![yy, days, r.bstar, r.inclo, r.nodeo, r.ecco, r.argpo, r.mo, r.revs].every(Number.isFinite) || r.revs <= 0)
      return bad("a field that isn't a number");
    const year = yy < 57 ? 2000 + yy : 1900 + yy;
    r.jd = jday(year, 1, 1, 0, 0, 0) + days - 1;
    r.epoch = (r.jd - 2440587.5) * 86400000;       // Unix ms
    r.no = r.revs * TWO_PI / 1440;                 // radians a minute (Kozai's mean motion)
    return init(r);
  }

  function init(s) {
    const eccsq = s.ecco * s.ecco, omeosq = 1 - eccsq, rteosq = Math.sqrt(omeosq), cosio = Math.cos(s.inclo),
      cosio2 = cosio * cosio, sinio = Math.sin(s.inclo);
    const ak = Math.pow(XKE / s.no, X2O3), d1 = 0.75 * J2 * (3 * cosio2 - 1) / (rteosq * omeosq);
    let del = d1 / (ak * ak);
    const adel = ak * (1 - del * del - del * (1 / 3 + 134 * del * del / 81));
    del = d1 / (adel * adel);
    const no = s.no / (1 + del);                  // the mean motion with Kozai's correction taken out
    const ao = Math.pow(XKE / no, X2O3), po = ao * omeosq, con42 = 1 - 5 * cosio2, con41 = -con42 - cosio2 - cosio2,
      posq = po * po, rp = ao * (1 - s.ecco);
    s.period = TWO_PI / no;                        // minutes
    s.deep = s.period >= 225;
    s.perigee = (rp - 1) * RE; s.apogee = (ao * (1 + s.ecco) - 1) * RE;
    if (s.deep) return s;
    if (!(omeosq >= 0) || !(no > 0) || s.ecco >= 1) return { error: "elements out of range" };
    s.isimp = rp < 220 / RE + 1;
    let sfour = 78 / RE + 1, qzms24 = Math.pow((120 - 78) / RE, 4);
    const perige = (rp - 1) * RE;
    if (perige < 156) {
      sfour = perige - 78;
      if (perige < 98) sfour = 20;
      qzms24 = Math.pow((120 - sfour) / RE, 4);
      sfour = sfour / RE + 1;
    }
    const pinvsq = 1 / posq, tsi = 1 / (ao - sfour), eta = ao * s.ecco * tsi, etasq = eta * eta, eeta = s.ecco * eta,
      psisq = Math.abs(1 - etasq), coef = qzms24 * Math.pow(tsi, 4), coef1 = coef / Math.pow(psisq, 3.5);
    const cc2 = coef1 * no * (ao * (1 + 1.5 * etasq + eeta * (4 + etasq)) +
      0.375 * J2 * tsi / psisq * con41 * (8 + 3 * etasq * (8 + etasq)));
    const cc1 = s.bstar * cc2;
    let cc3 = 0;
    if (s.ecco > 1e-4) cc3 = -2 * coef * tsi * J3OJ2 * no * sinio / s.ecco;
    const x1mth2 = 1 - cosio2;
    const cc4 = 2 * no * coef1 * ao * omeosq * (eta * (2 + 0.5 * etasq) + s.ecco * (0.5 + 2 * etasq) -
      J2 * tsi / (ao * psisq) * (-3 * con41 * (1 - 2 * eeta + etasq * (1.5 - 0.5 * eeta)) +
        0.75 * x1mth2 * (2 * etasq - eeta * (1 + etasq)) * Math.cos(2 * s.argpo)));
    const cc5 = 2 * coef1 * ao * omeosq * (1 + 2.75 * (etasq + eeta) + eeta * etasq);
    const cosio4 = cosio2 * cosio2, temp1 = 1.5 * J2 * pinvsq * no, temp2 = 0.5 * temp1 * J2 * pinvsq,
      temp3 = -0.46875 * J4 * pinvsq * pinvsq * no;
    const mdot = no + 0.5 * temp1 * rteosq * con41 + 0.0625 * temp2 * rteosq * (13 - 78 * cosio2 + 137 * cosio4);
    const argpdot = -0.5 * temp1 * con42 + 0.0625 * temp2 * (7 - 114 * cosio2 + 395 * cosio4) +
      temp3 * (3 - 36 * cosio2 + 49 * cosio4);
    const xhdot1 = -temp1 * cosio;
    const nodedot = xhdot1 + (0.5 * temp2 * (4 - 19 * cosio2) + 2 * temp3 * (3 - 7 * cosio2)) * cosio;
    const omgcof = s.bstar * cc3 * Math.cos(s.argpo);
    let xmcof = 0;
    if (s.ecco > 1e-4) xmcof = -X2O3 * coef * s.bstar / eeta;
    const nodecf = 3.5 * omeosq * xhdot1 * cc1, t2cof = 1.5 * cc1;
    const xlcof = -0.25 * J3OJ2 * sinio * (3 + 5 * cosio) / (Math.abs(cosio + 1) > 1.5e-12 ? 1 + cosio : 1.5e-12);
    const aycof = -0.5 * J3OJ2 * sinio, delmo = Math.pow(1 + eta * Math.cos(s.mo), 3), sinmao = Math.sin(s.mo),
      x7thm1 = 7 * cosio2 - 1;
    let d2 = 0, d3 = 0, d4 = 0, t3cof = 0, t4cof = 0, t5cof = 0;
    if (!s.isimp) {
      const cc1sq = cc1 * cc1;
      d2 = 4 * ao * tsi * cc1sq;
      const temp = d2 * tsi * cc1 / 3;
      d3 = (17 * ao + sfour) * temp;
      d4 = 0.5 * temp * ao * tsi * (221 * ao + 31 * sfour) * cc1;
      t3cof = d2 + 2 * cc1sq;
      t4cof = 0.25 * (3 * d3 + cc1 * (12 * d2 + 10 * cc1sq));
      t5cof = 0.2 * (3 * d4 + 12 * cc1 * d3 + 6 * d2 * d2 + 15 * cc1sq * (2 * d2 + cc1sq));
    }
    Object.assign(s, { nou: no, con41, x1mth2, x7thm1, cc1, cc4, cc5, mdot, argpdot, nodedot, omgcof, xmcof, nodecf,
      t2cof, xlcof, aycof, delmo, sinmao, eta, d2, d3, d4, t3cof, t4cof, t5cof });
    return s;
  }

  // Position (km) and velocity (km/s) in the elements' frame, t minutes from their epoch; null when the model fails
  // (a satellite that has come down)
  function sgp4(s, t) {
    if (s.deep || s.error) return null;
    const xmdf = s.mo + s.mdot * t, argpdf = s.argpo + s.argpdot * t, nodedf = s.nodeo + s.nodedot * t, t2 = t * t;
    let argpm = argpdf, mm = xmdf, nodem = nodedf + s.nodecf * t2, tempa = 1 - s.cc1 * t, tempe = s.bstar * s.cc4 * t,
      templ = s.t2cof * t2;
    if (!s.isimp) {
      const delomg = s.omgcof * t, delmtemp = 1 + s.eta * Math.cos(xmdf),
        delm = s.xmcof * (delmtemp * delmtemp * delmtemp - s.delmo), temp = delomg + delm;
      mm = xmdf + temp; argpm = argpdf - temp;
      const t3 = t2 * t, t4 = t3 * t;
      tempa = tempa - s.d2 * t2 - s.d3 * t3 - s.d4 * t4;
      tempe = tempe + s.bstar * s.cc5 * (Math.sin(mm) - s.sinmao);
      templ = templ + s.t3cof * t3 + t4 * (s.t4cof + t * s.t5cof);
    }
    let nm = s.nou, em = s.ecco;
    const am = Math.pow(XKE / nm, X2O3) * tempa * tempa;
    nm = XKE / Math.pow(am, 1.5);
    em -= tempe;
    if (em >= 1 || em < -0.001 || !(am > 0)) return null;
    if (em < 1e-6) em = 1e-6;
    mm += s.nou * templ;
    let xlm = mm + argpm + nodem;
    nodem = mod2pi(nodem); argpm = mod2pi(argpm); xlm = mod2pi(xlm); mm = mod2pi(xlm - argpm - nodem);
    const sinip = Math.sin(s.inclo), cosip = Math.cos(s.inclo);
    const axnl = em * Math.cos(argpm);
    let temp = 1 / (am * (1 - em * em));
    const aynl = em * Math.sin(argpm) + temp * s.aycof, xl = mm + argpm + nodem + temp * s.xlcof * axnl;
    const u = mod2pi(xl - nodem);
    let eo1 = u, tem5 = 9999.9, sineo1 = 0, coseo1 = 0;
    for (let k = 0; k < 10 && Math.abs(tem5) >= 1e-12; k++) {
      sineo1 = Math.sin(eo1); coseo1 = Math.cos(eo1);
      tem5 = (u - aynl * coseo1 + axnl * sineo1 - eo1) / (1 - coseo1 * axnl - sineo1 * aynl);
      if (Math.abs(tem5) >= 0.95) tem5 = tem5 > 0 ? 0.95 : -0.95;
      eo1 += tem5;
    }
    const ecose = axnl * coseo1 + aynl * sineo1, esine = axnl * sineo1 - aynl * coseo1, el2 = axnl * axnl + aynl * aynl,
      pl = am * (1 - el2);
    if (pl < 0) return null;
    const rl = am * (1 - ecose), rdotl = Math.sqrt(am) * esine / rl, rvdotl = Math.sqrt(pl) / rl,
      betal = Math.sqrt(1 - el2);
    temp = esine / (1 + betal);
    const sinu = am / rl * (sineo1 - aynl - axnl * temp), cosu = am / rl * (coseo1 - axnl + aynl * temp);
    let su = Math.atan2(sinu, cosu);
    const sin2u = (cosu + cosu) * sinu, cos2u = 1 - 2 * sinu * sinu;
    temp = 1 / pl;
    const temp1 = 0.5 * J2 * temp, temp2 = temp1 * temp;
    const mrt = rl * (1 - 1.5 * temp2 * betal * s.con41) + 0.5 * temp1 * s.x1mth2 * cos2u;
    su -= 0.25 * temp2 * s.x7thm1 * sin2u;
    const xnode = nodem + 1.5 * temp2 * cosip * sin2u, xinc = s.inclo + 1.5 * temp2 * cosip * sinip * cos2u,
      mvt = rdotl - nm * temp1 * s.x1mth2 * sin2u / XKE, rvdot = rvdotl + nm * temp1 * (s.x1mth2 * cos2u + 1.5 * s.con41) / XKE;
    if (mrt < 1) return null;
    const sinsu = Math.sin(su), cossu = Math.cos(su), snod = Math.sin(xnode), cnod = Math.cos(xnode),
      sini = Math.sin(xinc), cosi = Math.cos(xinc), xmx = -snod * cosi, xmy = cnod * cosi,
      ux = xmx * sinsu + cnod * cossu, uy = xmy * sinsu + snod * cossu, uz = sini * sinsu,
      vx = xmx * cossu - cnod * sinsu, vy = xmy * cossu - snod * sinsu, vz = sini * cossu, r = mrt * RE;
    return { r: [r * ux, r * uy, r * uz],
      v: [(mvt * ux + rvdot * vx) * VKMPS, (mvt * uy + rvdot * vy) * VKMPS, (mvt * uz + rvdot * vz) * VKMPS] };
  }

  // Greenwich mean sidereal time (radians) at a Julian date
  function gmst(jd) {
    const t = (jd - 2451545) / 36525;
    let s = -6.2e-6 * t * t * t + 0.093104 * t * t + (876600 * 3600 + 8640184.812866) * t + 67310.54841;
    s = (s % 86400) / 240 * D2R;
    return s < 0 ? s + TWO_PI : s;
  }

  function observer(lat, lon, altM) {
    const phi = lat * D2R, lam = lon * D2R, h = (altM || 0) / 1000, sp = Math.sin(phi), cp = Math.cos(phi),
      c = 1 / Math.sqrt(1 - E2 * sp * sp);
    return { lat, lon, alt: altM || 0, sp, cp, sl: Math.sin(lam), cl: Math.cos(lam),
      x: (A84 * c + h) * cp * Math.cos(lam), y: (A84 * c + h) * cp * Math.sin(lam), z: (A84 * c * (1 - E2) + h) * sp };
  }

  // The Sun's direction in the elements' frame (a unit vector), to a hundredth of a degree: enough to say whether a
  // satellite is in the Earth's shadow
  function sun(jd) {
    const t = (jd - 2451545) / 36525, m = (357.5291092 + 35999.05034 * t) * D2R,
      lam = (280.460 + 36000.771 * t + 1.914666471 * Math.sin(m) + 0.019994643 * Math.sin(2 * m)) * D2R,
      eps = (23.439291 - 0.0130042 * t) * D2R;
    return [Math.cos(lam), Math.cos(eps) * Math.sin(lam), Math.sin(eps) * Math.sin(lam)];
  }
  // In sunlight? (the shadow taken as a cylinder the Earth's width: within seconds of the real edge for these orbits)
  function lit(r, jd) {
    const s = sun(jd), d = r[0] * s[0] + r[1] * s[1] + r[2] * s[2];
    if (d >= 0) return true;
    const px = r[0] - d * s[0], py = r[1] - d * s[1], pz = r[2] - d * s[2];
    return px * px + py * py + pz * pz > RE * RE;
  }

  function look(rec, obs, ms) {
    const jd = ms / 86400000 + 2440587.5, p = sgp4(rec, (ms - rec.epoch) / 60000);
    if (!p) return null;
    const g = gmst(jd), cg = Math.cos(g), sg = Math.sin(g);
    const xe = cg * p.r[0] + sg * p.r[1], ye = -sg * p.r[0] + cg * p.r[1], ze = p.r[2];
    const vxe = cg * p.v[0] + sg * p.v[1] + OMEGA * ye, vye = -sg * p.v[0] + cg * p.v[1] - OMEGA * xe, vze = p.v[2];
    const rx = xe - obs.x, ry = ye - obs.y, rz = ze - obs.z, range = Math.sqrt(rx * rx + ry * ry + rz * rz);
    const south = obs.sp * obs.cl * rx + obs.sp * obs.sl * ry - obs.cp * rz, east = -obs.sl * rx + obs.cl * ry,
      up = obs.cp * obs.cl * rx + obs.cp * obs.sl * ry + obs.sp * rz;
    let az = Math.atan2(east, -south) * R2D;
    if (az < 0) az += 360;
    return { az, el: Math.asin(up / range) * R2D, range, rate: (rx * vxe + ry * vye + rz * vze) / range,
      lit: lit(p.r, jd), lat: Math.atan2(ze, Math.sqrt(xe * xe + ye * ye)) * R2D, lon: Math.atan2(ye, xe) * R2D,
      height: Math.sqrt(xe * xe + ye * ye + ze * ze) - A84 };
  }

  // The passes from ms on. A pass under way comes first, with up: true and its real start (found back to 40 minutes)
  function passes(rec, obs, ms, opt) {
    opt = opt || {};
    const hours = opt.hours || 24, minEl = opt.minEl || 0, most = opt.most || 20, STEP = 30000, out = [];
    if (!rec || rec.error || rec.deep) return out;
    const el = t => { const l = look(rec, obs, t); return l ? l.el : NaN; };
    const cross = (lo, hi) => {                    // where the elevation passes 0 between lo and hi, to half a second
      const rising = el(lo) < 0;
      for (let k = 0; k < 20 && hi - lo > 500; k++) { const mid = (lo + hi) / 2; if ((el(mid) < 0) === rising) lo = mid; else hi = mid; }
      return Math.round((lo + hi) / 2);
    };
    const end = ms + hours * 3600000;
    let t = ms, e0 = el(t), aos = null, up = false;
    if (Number.isNaN(e0)) return out;
    if (e0 >= 0) {                                 // above the horizon now: back to where it rose
      let b = t;
      for (let k = 0; k < 80 && el(b - STEP) >= 0; k++) b -= STEP;
      aos = el(b - STEP) < 0 ? cross(b - STEP, b) : b - STEP;
      up = true;
    }
    while (t < end + 3600000 && out.length < most) {
      const t1 = t + STEP, e1 = el(t1);
      if (Number.isNaN(e1)) break;
      if (aos === null && e0 < 0 && e1 >= 0) { aos = cross(t, t1); if (aos > end) break; }
      else if (aos !== null && e0 >= 0 && e1 < 0) {
        const los = cross(t, t1);
        let a = aos, b = los;                      // the highest point: the elevation has one top between rise and set
        for (let k = 0; k < 40 && b - a > 1000; k++) {
          const m1 = a + (b - a) / 3, m2 = b - (b - a) / 3;
          if (el(m1) < el(m2)) a = m1; else b = m2;
        }
        const tca = Math.round((a + b) / 2), top = look(rec, obs, tca), la = look(rec, obs, aos), ll = look(rec, obs, los);
        if (top && la && ll && top.el >= minEl) {
          const path = [], N = 24;
          for (let k = 0; k <= N; k++) { const l = look(rec, obs, aos + (los - aos) * k / N); if (l) path.push([l.az, Math.max(0, l.el)]); }
          out.push({ aos, tca, los, max: top.el, azAos: la.az, azMax: top.az, azLos: ll.az, up, path,
            litAos: la.lit, litMax: top.lit, litLos: ll.lit, range: top.range });
        }
        aos = null; up = false;
        if (t1 > end) break;
      }
      t = t1; e0 = e1;
    }
    return out;
  }

  // What to set: a downlink as it reaches us (up false), or the uplink to send so that it reaches the satellite on
  // its own frequency (up true). rate: km/s, positive while the satellite moves away
  const doppler = (hz, rate, up) => Math.round(hz * (up ? 1 + rate / C_KMS : 1 - rate / C_KMS));

  function grid(lat, lon) {
    let x = (lon + 180) % 360, y = lat + 90;
    if (x < 0) x += 360;
    y = Math.max(0, Math.min(179.99999, y));
    const A = "A".charCodeAt(0);
    return String.fromCharCode(A + Math.floor(x / 20), A + Math.floor(y / 10)) + Math.floor(x % 20 / 2) + Math.floor(y % 10) +
      String.fromCharCode(97 + Math.floor(x % 2 * 12), 97 + Math.floor(y % 1 * 24));
  }
  function fromGrid(text) {
    const g = String(text || "").trim().toUpperCase();
    if (!/^[A-R]{2}[0-9]{2}([A-X]{2})?$/.test(g)) return null;
    const c = i => g.charCodeAt(i) - 65;
    let lon = c(0) * 20 - 180 + (+g[2]) * 2, lat = c(1) * 10 - 90 + (+g[3]);
    if (g.length === 6) { lon += c(4) / 12 + 1 / 24; lat += c(5) / 24 + 1 / 48; } else { lon += 1; lat += 0.5; }
    return { lat, lon };
  }
  const compass = az => ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"][Math.round(az / 22.5) % 16];

  return { tle, sgp4, look, passes, doppler, observer, grid, fromGrid, compass, gmst, sun };
})();
if (typeof module !== "undefined") module.exports = SAT;
