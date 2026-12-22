# sat_calc.py - where a satellite is, worked out on the Pi itself: the sums of the page's sat.js again, in Python, for
# the bridge. The Satellites page does its own on the phone (its clock, its screen); the satellites' Auto
# (radio_sat.py) has to know when one of the radio's ten rises and sets with no page open at all.
#
#   tle(l1, l2)                    the two lines read: a record for the calls below (ValueError says why not)
#   look(rec, obs, t)              {"az", "el" (degrees), "range" (km), "rate" (km/s, away is positive)} at Unix time
#                                  t, or None where the model fails (a satellite that has come down, a high orbit)
#   pass_now(rec, obs, t)          the pass under way at t: {"top" (degrees), "tca", "los" (Unix s)}, or None when it
#                                  is below the horizon. The top to a hundredth of a degree; the set to half a minute
#   observer(lat, lon, alt_m)      a place for the calls above
#   doppler(hz, rate, up)          the frequency to set, as sat.js works it out
#
# The model: SGP4 as in Spacetrack Report 3 and its 2006 revision (Vallado, Crawford, Hujsak, Kelso), near-Earth
# satellites only: one with a period of 225 minutes or more (a geostationary one) is "deep", and is not worked out.
# Coordinates: the elements' own frame turned by Greenwich sidereal time, without polar motion. The same steps as
# sat.js in the same IEEE doubles: the two agree far below what the elements themselves are good for.
# Tests: tests/test_sat_calc.py (the same two references as the page's sums: tests/sat_ref.json).

import math

TWO_PI = 2 * math.pi
D2R, R2D = math.pi / 180, 180 / math.pi
# WGS-72, as the elements are made with
RE, XKE, J2, J3, J4 = 6378.135, 0.0743669161331734, 0.001082616, -0.00000253881, -0.00000165597
J3OJ2, X2O3, VKMPS = J3 / J2, 2 / 3, RE * XKE / 60
# WGS-84, for the place on the ground
A84, E2, OMEGA, C_KMS = 6378.137, 0.00669437999014, 7.29211514670698e-5, 299792.458
STEP_S = 30.0               # a pass is looked along in steps of this
PASS_STEPS = 80             # ... this many at the most each way (40 minutes: longer than any near-Earth pass)


def _mod2pi(x):
    x = math.fmod(x, TWO_PI)
    return x + TWO_PI if x < 0 else x


def _jday(y, mo, d, h, mi, s):
    return 367 * y - math.floor(7 * (y + math.floor((mo + 9) / 12)) * 0.25) + math.floor(275 * mo / 9) + d + \
        1721013.5 + ((s / 60 + mi) / 60 + h) / 24


def _checksum(line):
    n = 0
    for c in line[:68]:
        if "0" <= c <= "9":
            n += int(c)
        elif c == "-":
            n += 1
    return line[68].isdigit() and n % 10 == int(line[68])


def tle(l1, l2):
    """The two lines of a Keplerian element set, read: a record for look() and pass_now(). ValueError: why not"""
    if not (isinstance(l1, str) and isinstance(l2, str) and len(l1) == 69 and len(l2) == 69 and
            l1[0] == "1" and l2[0] == "2"):
        raise ValueError("not two 69-character lines")
    if not (_checksum(l1) and _checksum(l2)):
        raise ValueError("the checksum")
    try:
        yy, days = int(l1[18:20]), float(l1[20:32])
        mant = float(("-" if l1[53] == "-" else "") + "0." + l1[54:59].replace(" ", "0"))
        try:
            exp = int(l1[59:61])
        except ValueError:
            exp = 0
        s = {"norad": int(l1[2:7]), "bstar": mant * math.pow(10.0, exp),
             "inclo": float(l2[8:16]) * D2R, "nodeo": float(l2[17:25]) * D2R,
             "ecco": float("0." + l2[26:33].replace(" ", "0")),
             "argpo": float(l2[34:42]) * D2R, "mo": float(l2[43:51]) * D2R, "revs": float(l2[52:63])}
    except ValueError:
        raise ValueError("a field that isn't a number")
    if not all(math.isfinite(v) for v in s.values()) or not math.isfinite(days) or s["revs"] <= 0:
        raise ValueError("a field that isn't a number")
    year = 2000 + yy if yy < 57 else 1900 + yy
    s["jd"] = _jday(year, 1, 1, 0, 0, 0) + days - 1
    s["epoch"] = (s["jd"] - 2440587.5) * 86400.0        # Unix seconds
    s["no"] = s["revs"] * TWO_PI / 1440                 # radians a minute (Kozai's mean motion)
    try:
        return _init(s)
    except (ArithmeticError, ValueError):
        raise ValueError("elements out of range")


def _init(s):
    ecco, inclo, argpo, bstar = s["ecco"], s["inclo"], s["argpo"], s["bstar"]
    eccsq = ecco * ecco
    omeosq = 1 - eccsq
    rteosq = math.sqrt(omeosq)
    cosio = math.cos(inclo)
    cosio2 = cosio * cosio
    sinio = math.sin(inclo)
    ak = math.pow(XKE / s["no"], X2O3)
    d1 = 0.75 * J2 * (3 * cosio2 - 1) / (rteosq * omeosq)
    dl = d1 / (ak * ak)
    adel = ak * (1 - dl * dl - dl * (1 / 3 + 134 * dl * dl / 81))
    dl = d1 / (adel * adel)
    no = s["no"] / (1 + dl)                             # the mean motion with Kozai's correction taken out
    ao = math.pow(XKE / no, X2O3)
    po = ao * omeosq
    con42 = 1 - 5 * cosio2
    con41 = -con42 - cosio2 - cosio2
    posq = po * po
    rp = ao * (1 - ecco)
    s["period"] = TWO_PI / no                           # minutes
    s["deep"] = s["period"] >= 225
    s["perigee"], s["apogee"] = (rp - 1) * RE, (ao * (1 + ecco) - 1) * RE
    if s["deep"]:
        return s
    if not (omeosq >= 0) or not (no > 0) or ecco >= 1:
        raise ValueError("elements out of range")
    isimp = rp < 220 / RE + 1
    sfour, qzms24 = 78 / RE + 1, ((120 - 78) / RE) ** 4
    perige = (rp - 1) * RE
    if perige < 156:
        sfour = perige - 78
        if perige < 98:
            sfour = 20
        qzms24 = ((120 - sfour) / RE) ** 4
        sfour = sfour / RE + 1
    pinvsq = 1 / posq
    tsi = 1 / (ao - sfour)
    eta = ao * ecco * tsi
    etasq = eta * eta
    eeta = ecco * eta
    psisq = abs(1 - etasq)
    coef = qzms24 * tsi ** 4
    coef1 = coef / math.pow(psisq, 3.5)
    cc2 = coef1 * no * (ao * (1 + 1.5 * etasq + eeta * (4 + etasq)) +
                        0.375 * J2 * tsi / psisq * con41 * (8 + 3 * etasq * (8 + etasq)))
    cc1 = bstar * cc2
    cc3 = -2 * coef * tsi * J3OJ2 * no * sinio / ecco if ecco > 1e-4 else 0.0
    x1mth2 = 1 - cosio2
    cc4 = 2 * no * coef1 * ao * omeosq * (
        eta * (2 + 0.5 * etasq) + ecco * (0.5 + 2 * etasq) -
        J2 * tsi / (ao * psisq) * (-3 * con41 * (1 - 2 * eeta + etasq * (1.5 - 0.5 * eeta)) +
                                   0.75 * x1mth2 * (2 * etasq - eeta * (1 + etasq)) * math.cos(2 * argpo)))
    cc5 = 2 * coef1 * ao * omeosq * (1 + 2.75 * (etasq + eeta) + eeta * etasq)
    cosio4 = cosio2 * cosio2
    temp1 = 1.5 * J2 * pinvsq * no
    temp2 = 0.5 * temp1 * J2 * pinvsq
    temp3 = -0.46875 * J4 * pinvsq * pinvsq * no
    mdot = no + 0.5 * temp1 * rteosq * con41 + 0.0625 * temp2 * rteosq * (13 - 78 * cosio2 + 137 * cosio4)
    argpdot = -0.5 * temp1 * con42 + 0.0625 * temp2 * (7 - 114 * cosio2 + 395 * cosio4) + \
        temp3 * (3 - 36 * cosio2 + 49 * cosio4)
    xhdot1 = -temp1 * cosio
    nodedot = xhdot1 + (0.5 * temp2 * (4 - 19 * cosio2) + 2 * temp3 * (3 - 7 * cosio2)) * cosio
    omgcof = bstar * cc3 * math.cos(argpo)
    xmcof = -X2O3 * coef * bstar / eeta if ecco > 1e-4 else 0.0
    nodecf = 3.5 * omeosq * xhdot1 * cc1
    t2cof = 1.5 * cc1
    xlcof = -0.25 * J3OJ2 * sinio * (3 + 5 * cosio) / (1 + cosio if abs(cosio + 1) > 1.5e-12 else 1.5e-12)
    aycof = -0.5 * J3OJ2 * sinio
    delmo = (1 + eta * math.cos(s["mo"])) ** 3
    sinmao = math.sin(s["mo"])
    x7thm1 = 7 * cosio2 - 1
    d2 = d3 = d4 = t3cof = t4cof = t5cof = 0.0
    if not isimp:
        cc1sq = cc1 * cc1
        d2 = 4 * ao * tsi * cc1sq
        temp = d2 * tsi * cc1 / 3
        d3 = (17 * ao + sfour) * temp
        d4 = 0.5 * temp * ao * tsi * (221 * ao + 31 * sfour) * cc1
        t3cof = d2 + 2 * cc1sq
        t4cof = 0.25 * (3 * d3 + cc1 * (12 * d2 + 10 * cc1sq))
        t5cof = 0.2 * (3 * d4 + 12 * cc1 * d3 + 6 * d2 * d2 + 15 * cc1sq * (2 * d2 + cc1sq))
    s.update(isimp=isimp, nou=no, con41=con41, x1mth2=x1mth2, x7thm1=x7thm1, cc1=cc1, cc4=cc4, cc5=cc5, mdot=mdot,
             argpdot=argpdot, nodedot=nodedot, omgcof=omgcof, xmcof=xmcof, nodecf=nodecf, t2cof=t2cof, xlcof=xlcof,
             aycof=aycof, delmo=delmo, sinmao=sinmao, eta=eta, d2=d2, d3=d3, d4=d4, t3cof=t3cof, t4cof=t4cof,
             t5cof=t5cof)
    return s


def sgp4(s, t):
    """Position (km) and velocity (km/s) in the elements' frame, t minutes from their epoch: ((x, y, z), (vx, vy,
    vz)), or None when the model fails (a satellite that has come down) or the orbit is a high one"""
    if s.get("deep"):
        return None
    try:
        return _sgp4(s, t)
    except (ArithmeticError, ValueError):       # where JavaScript's sums give NaN and its tests then say no
        return None


def _sgp4(s, t):
    xmdf = s["mo"] + s["mdot"] * t
    argpdf = s["argpo"] + s["argpdot"] * t
    nodedf = s["nodeo"] + s["nodedot"] * t
    t2 = t * t
    argpm, mm, nodem = argpdf, xmdf, nodedf + s["nodecf"] * t2
    tempa, tempe, templ = 1 - s["cc1"] * t, s["bstar"] * s["cc4"] * t, s["t2cof"] * t2
    if not s["isimp"]:
        delomg = s["omgcof"] * t
        delmtemp = 1 + s["eta"] * math.cos(xmdf)
        delm = s["xmcof"] * (delmtemp * delmtemp * delmtemp - s["delmo"])
        temp = delomg + delm
        mm, argpm = xmdf + temp, argpdf - temp
        t3 = t2 * t
        t4 = t3 * t
        tempa = tempa - s["d2"] * t2 - s["d3"] * t3 - s["d4"] * t4
        tempe = tempe + s["bstar"] * s["cc5"] * (math.sin(mm) - s["sinmao"])
        templ = templ + s["t3cof"] * t3 + t4 * (s["t4cof"] + t * s["t5cof"])
    nm, em = s["nou"], s["ecco"]
    am = math.pow(XKE / nm, X2O3) * tempa * tempa
    em -= tempe
    if em >= 1 or em < -0.001 or not (am > 0):
        return None
    nm = XKE / math.pow(am, 1.5)
    if em < 1e-6:
        em = 1e-6
    mm += s["nou"] * templ
    xlm = mm + argpm + nodem
    nodem, argpm, xlm = _mod2pi(nodem), _mod2pi(argpm), _mod2pi(xlm)
    mm = _mod2pi(xlm - argpm - nodem)
    sinip, cosip = math.sin(s["inclo"]), math.cos(s["inclo"])
    axnl = em * math.cos(argpm)
    temp = 1 / (am * (1 - em * em))
    aynl = em * math.sin(argpm) + temp * s["aycof"]
    xl = mm + argpm + nodem + temp * s["xlcof"] * axnl
    u = _mod2pi(xl - nodem)
    eo1, tem5, sineo1, coseo1 = u, 9999.9, 0.0, 0.0
    k = 0
    while k < 10 and abs(tem5) >= 1e-12:
        sineo1, coseo1 = math.sin(eo1), math.cos(eo1)
        tem5 = (u - aynl * coseo1 + axnl * sineo1 - eo1) / (1 - coseo1 * axnl - sineo1 * aynl)
        if abs(tem5) >= 0.95:
            tem5 = 0.95 if tem5 > 0 else -0.95
        eo1 += tem5
        k += 1
    ecose = axnl * coseo1 + aynl * sineo1
    esine = axnl * sineo1 - aynl * coseo1
    el2 = axnl * axnl + aynl * aynl
    pl = am * (1 - el2)
    if pl < 0:
        return None
    rl = am * (1 - ecose)
    rdotl = math.sqrt(am) * esine / rl
    rvdotl = math.sqrt(pl) / rl
    betal = math.sqrt(1 - el2)
    temp = esine / (1 + betal)
    sinu = am / rl * (sineo1 - aynl - axnl * temp)
    cosu = am / rl * (coseo1 - axnl + aynl * temp)
    su = math.atan2(sinu, cosu)
    sin2u, cos2u = (cosu + cosu) * sinu, 1 - 2 * sinu * sinu
    temp = 1 / pl
    temp1 = 0.5 * J2 * temp
    temp2 = temp1 * temp
    mrt = rl * (1 - 1.5 * temp2 * betal * s["con41"]) + 0.5 * temp1 * s["x1mth2"] * cos2u
    su -= 0.25 * temp2 * s["x7thm1"] * sin2u
    xnode = nodem + 1.5 * temp2 * cosip * sin2u
    xinc = s["inclo"] + 1.5 * temp2 * cosip * sinip * cos2u
    mvt = rdotl - nm * temp1 * s["x1mth2"] * sin2u / XKE
    rvdot = rvdotl + nm * temp1 * (s["x1mth2"] * cos2u + 1.5 * s["con41"]) / XKE
    if mrt < 1:
        return None
    sinsu, cossu, snod, cnod = math.sin(su), math.cos(su), math.sin(xnode), math.cos(xnode)
    sini, cosi = math.sin(xinc), math.cos(xinc)
    xmx, xmy = -snod * cosi, cnod * cosi
    ux, uy, uz = xmx * sinsu + cnod * cossu, xmy * sinsu + snod * cossu, sini * sinsu
    vx, vy, vz = xmx * cossu - cnod * sinsu, xmy * cossu - snod * sinsu, sini * cossu
    r = mrt * RE
    return ((r * ux, r * uy, r * uz),
            ((mvt * ux + rvdot * vx) * VKMPS, (mvt * uy + rvdot * vy) * VKMPS, (mvt * uz + rvdot * vz) * VKMPS))


def gmst(jd):
    """Greenwich mean sidereal time (radians) at a Julian date"""
    t = (jd - 2451545) / 36525
    s = -6.2e-6 * t * t * t + 0.093104 * t * t + (876600 * 3600 + 8640184.812866) * t + 67310.54841
    s = math.fmod(s, 86400) / 240 * D2R
    return s + TWO_PI if s < 0 else s


def observer(lat, lon, alt_m=0):
    phi, lam, h = lat * D2R, lon * D2R, (alt_m or 0) / 1000
    sp, cp = math.sin(phi), math.cos(phi)
    c = 1 / math.sqrt(1 - E2 * sp * sp)
    return {"lat": lat, "lon": lon, "alt": alt_m or 0, "sp": sp, "cp": cp, "sl": math.sin(lam), "cl": math.cos(lam),
            "x": (A84 * c + h) * cp * math.cos(lam), "y": (A84 * c + h) * cp * math.sin(lam),
            "z": (A84 * c * (1 - E2) + h) * sp}


def look(rec, obs, t):
    """Where the satellite is from the place, at Unix time t: azimuth and elevation in degrees, range in km and how
    fast it changes in km/s (away is positive). None where the model fails"""
    p = sgp4(rec, (t - rec["epoch"]) / 60.0)
    if p is None:
        return None
    r, v = p
    g = gmst(t / 86400.0 + 2440587.5)
    cg, sg = math.cos(g), math.sin(g)
    xe, ye, ze = cg * r[0] + sg * r[1], -sg * r[0] + cg * r[1], r[2]
    vxe, vye, vze = cg * v[0] + sg * v[1] + OMEGA * ye, -sg * v[0] + cg * v[1] - OMEGA * xe, v[2]
    rx, ry, rz = xe - obs["x"], ye - obs["y"], ze - obs["z"]
    rng = math.sqrt(rx * rx + ry * ry + rz * rz)
    south = obs["sp"] * obs["cl"] * rx + obs["sp"] * obs["sl"] * ry - obs["cp"] * rz
    east = -obs["sl"] * rx + obs["cl"] * ry
    up = obs["cp"] * obs["cl"] * rx + obs["cp"] * obs["sl"] * ry + obs["sp"] * rz
    az = math.atan2(east, -south) * R2D
    if az < 0:
        az += 360
    return {"az": az, "el": math.asin(max(-1.0, min(1.0, up / rng))) * R2D, "range": rng,
            "rate": (rx * vxe + ry * vye + rz * vze) / rng}


def pass_now(rec, obs, t):
    """The pass under way at Unix time t, or None when the satellite is below the horizon (or isn't worked out): its
    top elevation in degrees and when ("top", "tca"), and when it sets ("los", to half a minute: whoever needs the
    moment looks again as it nears)"""
    def el(at):
        k = look(rec, obs, at)
        return k["el"] if k is not None else -90.0
    if el(t) < 0:
        return None
    lo = hi = t
    for _ in range(PASS_STEPS):                     # back to where it rose
        if el(lo - STEP_S) < 0:
            break
        lo -= STEP_S
    for _ in range(PASS_STEPS):                     # on to where it sets
        hi += STEP_S
        if el(hi) < 0:
            break
    a, b = lo - STEP_S, hi                          # the highest point: one top between the rise and the set
    for _ in range(40):
        if b - a <= 1.0:
            break
        m1, m2 = a + (b - a) / 3, b - (b - a) / 3
        if el(m1) < el(m2):
            a = m1
        else:
            b = m2
    tca = (a + b) / 2
    return {"top": el(tca), "tca": tca, "los": hi}


def doppler(hz, rate, up):
    """What to set: a downlink as it reaches us, or (up) the uplink to send so that it reaches the satellite on its
    own frequency. rate: km/s, positive while the satellite moves away"""
    return int(math.floor(hz * (1 + rate / C_KMS if up else 1 - rate / C_KMS) + 0.5))
