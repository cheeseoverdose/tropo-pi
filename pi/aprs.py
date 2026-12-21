# aprs.py - APRS in the frames the radio hears, for the APRS page: where each station is, what it is (its symbol), how
# it moves, what it says (comment, status) and its weather; objects and items (a repeater, an event) and what an iGate
# passes on from the internet. packet.py hands it every UI frame heard; packet_store.py keeps the stations.
#
# Written from the APRS Protocol Reference 1.0.1 and its 1.1 and 1.2 addenda (aprs.org): positions plain (with
# ambiguity), compressed and Mic-E, the data extensions (course and speed, PHG, range), altitude, the !DAO! extra
# digits, objects, items, status reports, weather (with a position and without), raw NMEA and third-party traffic.
# Messages, telemetry and queries are left out: the radio's own APRS keeps the messages (radio_packet.py).

import re

KNOT_KMH = 1.852
MPH_KMH = 1.609344
FOOT_M = 0.3048
TEXT_MAX = 200

# The station's symbol: (table, code) -> (what it is, a picture for the map). The primary table's, then the alternate
# table's that are sure; any other shows its code. The alternate table's take an overlay (a digit or a letter) on the
# picture: an iGate is the gateway with an I on it
PRIMARY = {
    "!": ("Police", "🚓"), "#": ("Digipeater", "★"), "$": ("Phone", "☎️"), "%": ("DX cluster", None),
    "&": ("HF gateway", "◆"), "'": ("Small plane", "🛩️"), "(": ("Satellite station", "🛰️"), ")": ("Wheelchair", "♿"),
    "*": ("Snowmobile", "🛷"), "+": ("Red Cross", "➕"), ",": ("Scouts", "⚜️"), "-": ("House", "🏠"),
    ".": ("X", "✖️"), "/": ("Dot", "🔴"), ":": ("Fire", "🔥"), ";": ("Campsite", "⛺"), "<": ("Motorcycle", "🏍️"),
    "=": ("Train", "🚂"), ">": ("Car", "🚗"), "?": ("File server", "🖥️"), "@": ("Hurricane forecast", "🌀"),
    "A": ("Aid station", "⛑️"), "B": ("BBS", "🗄️"), "C": ("Canoe", "🛶"), "E": ("Eyeball", "👁️"), "F": ("Tractor", "🚜"),
    "G": ("Grid square", None), "H": ("Hotel", "🏨"), "I": ("TCP/IP station", "🌐"), "K": ("School", "🏫"),
    "L": ("PC user", "💻"), "M": ("MacAPRS", "💻"), "N": ("NTS station", None), "O": ("Balloon", "🎈"),
    "P": ("Police", "🚓"), "R": ("Motorhome", "🚐"), "S": ("Space shuttle", "🚀"), "T": ("SSTV", "📺"),
    "U": ("Bus", "🚌"), "V": ("ATV", "📺"), "W": ("Weather service", "🌦️"), "X": ("Helicopter", "🚁"),
    "Y": ("Yacht", "⛵"), "Z": ("WinAPRS", "💻"), "[": ("Walker", "🚶"), "\\": ("DF station", "🔺"),
    "]": ("Post office", "📮"), "^": ("Large plane", "✈️"), "_": ("Weather station", "🌦️"), "`": ("Dish", "📡"),
    "a": ("Ambulance", "🚑"), "b": ("Bicycle", "🚲"), "c": ("Incident command", "⛑️"), "d": ("Fire station", "🚒"),
    "e": ("Horse", "🐎"), "f": ("Fire truck", "🚒"), "g": ("Glider", "🪂"), "h": ("Hospital", "🏥"),
    "i": ("Island (IOTA)", "🏝️"), "j": ("Jeep", "🚙"), "k": ("Truck", "🛻"), "l": ("Laptop", "💻"),
    "m": ("Mic-E repeater", "📶"), "n": ("Node", None), "o": ("Emergency operations", "🏛️"), "p": ("Dog", "🐕"),
    "q": ("Grid square", None), "r": ("Repeater", "📶"), "s": ("Boat", "🛥️"), "t": ("Truck stop", "⛽"),
    "u": ("Semi truck", "🚛"), "v": ("Van", "🚐"), "w": ("Water station", "💧"), "x": ("xAPRS", "💻"),
    "y": ("House with a beam", "🏠"),
}
ALTERNATE = {
    "!": ("Emergency", "🆘"), "#": ("Digipeater", "★"), "&": ("Gateway", "◆"), "-": ("House (HF)", "🏠"),
    ">": ("Car", "🚗"), "_": ("Weather station", "🌦️"), "k": ("SUV", "🚙"), "s": ("Boat", "🛥️"), "v": ("Van", "🚐"),
    "u": ("Truck", "🛻"),
}
GATEWAYS = {"I": "iGate", "R": "Receive-only iGate", "T": "iGate (one hop)", "2": "iGate (two hops)"}
MICE_STD = ("Off duty", "En route", "In service", "Returning", "Committed", "Special", "Priority")


def symbol(sym):
    """(what it is, the map's picture, the overlay) for a symbol "/>" or "\\&" or "I&" (an overlay on the alternate
    table); the picture is None where there is none (the map shows the code)"""
    if not sym or len(sym) != 2:
        return "Station", None, None
    table, code = sym
    if table == "/":
        what, icon = PRIMARY.get(code, ("APRS symbol /" + code, None))
        return what, icon, None
    overlay = None if table == "\\" else table
    what, icon = ALTERNATE.get(code, ("APRS symbol \\" + code, None))
    if code == "&" and overlay in GATEWAYS:
        what = GATEWAYS[overlay]
    return what, icon, overlay


# --- Small pieces ---
def b91(text):
    v = 0
    for c in text:
        o = ord(c) - 33
        if not 0 <= o <= 90:
            raise ValueError("not base 91")
        v = v * 91 + o
    return v


def _text(s):
    """Free text (a comment, a status): UTF-8 when it is, else Latin-1, without control characters"""
    raw = s.encode("latin-1", "replace")
    try:
        out = raw.decode("utf-8")
    except UnicodeDecodeError:
        out = raw.decode("latin-1")
    out = "".join(c for c in out if c >= " " and c != "\x7f")
    return " ".join(out.split())[:TEXT_MAX]


TIMESTAMP = re.compile(r"\d{6}[zh/]")
LAT = re.compile(r"(\d{2})([0-9 ]{2})\.([0-9 ]{2})([NS])")
LON = re.compile(r"(\d{3})([0-9 ]{2})\.([0-9 ]{2})([EW])")
SYM_TABLE = re.compile(r"[/\\0-9A-Z]")
CSE_SPD = re.compile(r"([0-9 .]{3})/([0-9 .]{3})")
PHG = re.compile(r"PHG(\d)(\d)(\d)(\d)")
RNG = re.compile(r"RNG(\d{4})")
DFS = re.compile(r"DFS\d{4}")
AREA = re.compile(r"T\d\d/C\d\d")
ALT = re.compile(r"/A=(-\d{5}|\d{6})")
DAO = re.compile(r"!([Ww])([\x21-\x7b ])([\x21-\x7b ])!")
B91_TELEMETRY = re.compile(r"\|[!-{]{4,14}\|")
AMB_UNIT = {0: 0, 1: 10, 2: 100, 3: 1000, 4: 6000}     # ambiguity: what it leaves out, in hundredths of a minute


def _minutes(mm, hh, amb):
    """Minutes from their digits ("03", "5 "), spaces where they are left out (position ambiguity): the middle of what
    they could be"""
    return _centre(int(mm.replace(" ", "0")) * 100 + int(hh.replace(" ", "0")), amb)


def _centre(hundredths, amb):
    unit = AMB_UNIT[amb]
    if unit:
        hundredths = hundredths // unit * unit + unit / 2
    return hundredths / 100.0


def _ambiguity(mm, hh):
    digits = mm + hh
    n = len(digits) - len(digits.rstrip(" "))
    return n if " " not in digits.rstrip(" ") else None


# --- Positions ---
def _plain(t, i):
    """A plain position at t[i:] ("4903.50N/07201.75W-"): its fields and where the rest starts, or None"""
    la, lo = LAT.fullmatch(t[i:i + 8]), LON.fullmatch(t[i + 9:i + 18])
    if not la or not lo or len(t) < i + 19 or not SYM_TABLE.fullmatch(t[i + 8]):
        return None
    amb = _ambiguity(la.group(2), la.group(3))
    if amb is None:
        return None
    lat_d, lon_d = int(la.group(1)), int(lo.group(1))
    lat_m = _minutes(la.group(2), la.group(3), amb)
    lon_m = _minutes(lo.group(2).replace(" ", "0"), lo.group(3).replace(" ", "0"), amb)
    if lat_d > 90 or lon_d > 180 or lat_m >= 60 or lon_m >= 60:
        return None
    lat = (lat_d + lat_m / 60) * (1 if la.group(4) == "N" else -1)
    lon = (lon_d + lon_m / 60) * (1 if lo.group(4) == "E" else -1)
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return {"lat": lat, "lon": lon, "amb": amb, "sym": t[i + 8] + t[i + 18], "ext": True, "dao": True}, i + 19


def _compressed(t, i):
    """A compressed position at t[i:] ("/5L!!<*e7>7P["): 13 characters"""
    if len(t) < i + 13:
        return None
    table = t[i]
    if not (table in "/\\" or "A" <= table <= "Z" or "a" <= table <= "j"):
        return None
    try:
        y, x = b91(t[i + 1:i + 5]), b91(t[i + 5:i + 9])
    except ValueError:
        return None
    if "a" <= table <= "j":
        table = chr(ord(table) - ord("a") + ord("0"))       # an overlay digit
    p = {"lat": 90 - y / 380926.0, "lon": -180 + x / 190463.0, "amb": 0, "sym": table + t[i + 9]}
    if abs(p["lat"]) > 90 or abs(p["lon"]) > 180:
        return None
    c, s, kind = t[i + 10], t[i + 11], ord(t[i + 12]) - 33
    if c != " " and 33 <= ord(s) <= 123 and 0 <= kind <= 90:
        cv, sv = ord(c) - 33, ord(s) - 33
        if (kind >> 3) & 3 == 2:                            # from a GGA sentence: the altitude
            p["alt"] = round(1.002 ** (cv * 91 + sv) * FOOT_M)
        elif 0 <= cv <= 89:
            p["speed"] = round((1.08 ** sv - 1) * KNOT_KMH, 1)
            if p["speed"]:
                p["course"] = cv * 4 or 360
        elif cv == 90:
            p["range_km"] = round(2 * 1.08 ** sv * MPH_KMH, 1)
    return p, i + 13


def _position(t, i):
    if i < len(t) and t[i].isdigit():
        return _plain(t, i)
    return _compressed(t, i)


# --- Weather ---
WX_WIDTH = {"g": 3, "t": 3, "r": 3, "p": 3, "P": 3, "h": 2, "b": 5, "L": 3, "l": 3, "s": 3, "#": 3, "c": 3}


def _num(v):
    v = v.strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else None


def _weather(t, wind=None, positionless=False):
    """The weather fields at the start of t (after a position's wind, or a report without one): (the weather, the rest)"""
    w = {}
    if wind:
        d, s = _num(wind[0]), _num(wind[1])
        if d is not None and 0 <= d <= 360:
            w["wind_dir"] = d % 360
        if s is not None:
            w["wind_kmh"] = round(s * MPH_KMH)
    i = 0
    while i < len(t):
        k = t[i]
        n = WX_WIDTH.get(k)
        if n is None or (k == "c" and not positionless):
            break
        v = t[i + 1:i + 1 + n]
        if len(v) < n or not re.fullmatch(r"[-0-9 .]+", v):
            break
        x = _num(v)
        i += 1 + n
        if x is None:
            continue
        if k == "c" and 0 <= x <= 360:
            w["wind_dir"] = x % 360
        elif k == "s" and positionless:
            w["wind_kmh"] = round(x * MPH_KMH)
        elif k == "g":
            w["gust_kmh"] = round(x * MPH_KMH)
        elif k == "t" and -99 <= x <= 199:
            w["temp_c"] = round((x - 32) / 1.8, 1)
        elif k == "r":
            w["rain_1h_mm"] = round(x * 0.254, 1)
        elif k == "p":
            w["rain_24h_mm"] = round(x * 0.254, 1)
        elif k == "P":
            w["rain_today_mm"] = round(x * 0.254, 1)
        elif k == "h" and 0 <= x <= 100:
            w["humidity"] = 100 if x == 0 else x
        elif k == "b" and x > 0:
            w["pressure_hpa"] = round(x / 10.0, 1)
        elif k in "Ll":
            w["sun_wm2"] = x + (1000 if k == "l" else 0)
    return w, t[i:]


# --- What follows a position ---
def _rest(p, t):
    """The data extension (course and speed, PHG, range) or a weather station's weather, then the comment, with the
    altitude, the !DAO! digits and any telemetry taken out of it"""
    ext, dao = p.pop("ext", False), p.pop("dao", False)
    if p["sym"][1] == "_":
        wind = None
        m = CSE_SPD.match(t)
        if ext and m:
            wind, t = (m.group(1), m.group(2)), t[7:]
        elif "course" in p:                 # compressed: the wind where a course and speed go
            p["wx_wind"] = (p.pop("course") % 360, p.pop("speed"))
        wx, t = _weather(t, wind)
        if "wx_wind" in p:
            d, s = p.pop("wx_wind")
            wx.setdefault("wind_dir", d)
            wx.setdefault("wind_kmh", round(s))
        if wx:
            p["wx"] = wx
    elif ext:
        m = CSE_SPD.match(t)
        if m:
            c, s = _num(m.group(1)), _num(m.group(2))
            if c is not None and 1 <= c <= 360:
                p["course"] = c
            if s is not None and (c or s):
                p["speed"] = round(s * KNOT_KMH, 1)
            t = t[7:]
        elif PHG.match(t):
            m = PHG.match(t)
            pw, h, g, d = (int(x) for x in m.groups())
            p["phg"] = "%d W, %d dB aerial %d m above the land around, %s" % (
                pw * pw, g, round(10 * 2 ** h * FOOT_M), "all round" if d == 0 else "beamed %d°" % (d * 45))
            t = t[7:]
        elif RNG.match(t):
            p["range_km"] = round(int(t[3:7]) * MPH_KMH, 1)
            t = t[7:]
        elif DFS.match(t) or AREA.match(t):
            t = t[7:]
    m = ALT.search(t)
    if m:
        p["alt"] = round(int(m.group(1)) * FOOT_M)
        t = t[:m.start()] + t[m.end():]
    m = DAO.search(t)
    if m:
        if dao and not p["amb"]:
            _dao(p, m)
        t = t[:m.start()] + t[m.end():]
    t = B91_TELEMETRY.sub("", t)
    p["comment"] = _text(t)
    return p


def _dao(p, m):
    """!DAO!: a third and fourth decimal of the minutes, away from the equator and from Greenwich"""
    for key, c in (("lat", m.group(2)), ("lon", m.group(3))):
        if c == " ":
            continue
        if m.group(1) == "W":
            if not c.isdigit():
                continue
            extra = int(c) * 0.001
        else:
            extra = round((ord(c) - 33) * 1.1) * 0.0001
        sign = -1 if p[key] < 0 else 1
        p[key] = sign * (abs(p[key]) + extra / 60)


# --- Mic-E (the position in the destination address: Kenwood, Yaesu and the rest) ---
MICE_DST = re.compile(r"[0-9A-LP-Z]{6}")


def _mice(dst, t):
    d = dst.split("-")[0]
    if not MICE_DST.fullmatch(d) or len(t) < 9:
        return None
    digits, bits, custom = [], [], False
    for i, c in enumerate(d):
        if "0" <= c <= "9":
            digits.append(c), bits.append(0)
        elif "A" <= c <= "J":
            digits.append(chr(ord(c) - 17)), bits.append(1)
            custom = custom or i < 3
        elif c == "K":
            digits.append(" "), bits.append(1)
            custom = custom or i < 3
        elif c == "L":
            digits.append(" "), bits.append(0)
        elif "P" <= c <= "Y":
            digits.append(chr(ord(c) - 32)), bits.append(1)
        else:                                   # Z
            digits.append(" "), bits.append(1)
    s = "".join(digits)
    if not s[:2].isdigit():
        return None
    amb = _ambiguity(s[2:4], s[4:6])
    if amb is None:
        return None
    lat_d, lat_m = int(s[:2]), _minutes(s[2:4], s[4:6], amb)
    if lat_d > 89 or lat_m >= 60:
        return None
    lat = (lat_d + lat_m / 60) * (1 if bits[3] else -1)
    b = [ord(c) for c in t[1:7]]
    deg = b[0] - 28 + (100 if bits[4] else 0)
    if 180 <= deg <= 189:
        deg -= 80
    elif 190 <= deg <= 199:
        deg -= 190
    mins = b[1] - 28
    if mins >= 60:
        mins -= 60
    hund = b[2] - 28
    if not (0 <= deg <= 179 and 0 <= mins <= 59 and 0 <= hund <= 99):
        return None
    lon = (deg + _centre(mins * 100 + hund, amb) / 60) * (-1 if bits[5] else 1)
    sp, dc, se = b[3] - 28, b[4] - 28, b[5] - 28
    if not (0 <= sp <= 99 and 0 <= dc <= 99 and 0 <= se <= 99):
        return None
    knots = sp * 10 + dc // 10
    if knots >= 800:
        knots -= 800
    course = (dc % 10) * 100 + se
    if course >= 400:
        course -= 400
    if not SYM_TABLE.fullmatch(t[8]):
        return None
    p = {"lat": lat, "lon": lon, "amb": amb, "sym": t[8] + t[7], "dao": True}
    if 1 <= course <= 360:
        p["course"] = course
    if knots and knots < 800:
        p["speed"] = round(knots * KNOT_KMH, 1)
    v = bits[0] * 4 + bits[1] * 2 + bits[2]
    p["mice"] = "Emergency" if v == 0 else ("Custom %d" % (7 - v)) if custom else MICE_STD[7 - v]
    text = t[9:]
    # The radio's type: a first character, and a last one or two (TH-D72 "=", TH-D74 "^", Yaesu's two)
    if text[:1] in (">", "]"):
        text = text[1:]
        if text[-1:] in ("=", "^"):
            text = text[:-1]
    elif text[:1] in ("`", "'"):
        text = text[1:]
        if len(text) >= 2 and text[-2] in "_|":
            text = text[:-2]
    m = re.match(r"([!-{]{3})\}", text)
    if m:
        p["alt"] = b91(m.group(1)) - 10000
        text = text[4:]
    return _rest(p, text)


# --- NMEA ---
def _nmea_angle(v, hemi, deg_digits):
    if not re.fullmatch(r"\d{%d}\d{2}(\.\d+)?" % deg_digits, v or "") or hemi not in ("N", "S", "E", "W"):
        return None
    x = int(v[:deg_digits]) + float(v[deg_digits:]) / 60
    return -x if hemi in ("S", "W") else x


def _nmea(t):
    f = t.split("*")[0].split(",")
    kind = f[0][2:] if len(f[0]) == 5 else ""          # GPRMC, GNGGA: the talker, then the sentence
    p = None
    if kind == "RMC" and len(f) >= 9 and f[2] == "A":
        p = {"lat": _nmea_angle(f[3], f[4], 2), "lon": _nmea_angle(f[5], f[6], 3)}
        if re.fullmatch(r"\d+(\.\d+)?", f[7] or ""):
            p["speed"] = round(float(f[7]) * KNOT_KMH, 1)
        if re.fullmatch(r"\d+(\.\d+)?", f[8] or "") and p.get("speed"):
            p["course"] = round(float(f[8])) % 360 or 360
    elif kind == "GGA" and len(f) >= 10 and f[6] not in ("", "0"):
        p = {"lat": _nmea_angle(f[2], f[3], 2), "lon": _nmea_angle(f[4], f[5], 3)}
        if re.fullmatch(r"-?\d+(\.\d+)?", f[9] or ""):
            p["alt"] = round(float(f[9]))
    elif kind == "GLL" and len(f) >= 7 and f[6] == "A":
        p = {"lat": _nmea_angle(f[1], f[2], 2), "lon": _nmea_angle(f[3], f[4], 3)}
    if not p or p["lat"] is None or p["lon"] is None:
        return None
    p.update(amb=0, sym=None, comment="")
    return p


# --- The packet ---
OTHER_TYPES = ":?{}<%#*,&+.[\\]^|~\x1c\x1d"    # messages, queries and the rest: nothing for the map


def parse(src, dst, info, _depth=0):
    """What a UI frame's information field (bytes) says, from src to dst ("ZL1ABC-9", "APDR16"), or None when it isn't
    APRS with something for the map or the list. A dict: call (the station, or the object's or item's name), kind
    ("station", "object", "item"), by (an object's or item's sender), killed; lat, lon (degrees, or none: a status
    or weather alone), amb (how many digits it leaves out: 0 to 4), sym ("/>": table and code), course (degrees),
    speed (km/h), alt (m), range_km, phg, comment, status, wx {temp_c, humidity, pressure_hpa, wind_dir, wind_kmh,
    gust_kmh, rain_1h_mm, rain_24h_mm, rain_today_mm, sun_wm2}, mice (a Mic-E message: "En route", "Emergency"),
    igate (the iGate that passed it on from the internet)"""
    if not info:
        return None
    t = bytes(info).decode("latin-1")
    k = t[0]
    p = None
    out = {"call": src, "kind": "station", "by": None, "killed": False}
    if k in "!=":
        r = _position(t, 1)
        p = r and _rest(*_pos(r, t))
    elif k in "/@":
        if TIMESTAMP.fullmatch(t[1:8]):
            r = _position(t, 8)
            p = r and _rest(*_pos(r, t))
    elif k in "`'":
        p = _mice(dst, t)
    elif k == ";":
        if len(t) >= 18 and t[10] in "*_" and TIMESTAMP.fullmatch(t[11:18]):
            name = t[1:10].strip()
            r = _position(t, 18)
            p = r and _rest(*_pos(r, t))
            if p and name:
                out.update(call=name, kind="object", by=src, killed=t[10] == "_")
            else:
                p = None
    elif k == ")":
        m = re.match(r"\)([^!_]{3,9})([!_])", t)
        if m:
            r = _position(t, m.end())
            p = r and _rest(*_pos(r, t))
            if p:
                out.update(call=m.group(1).strip(), kind="item", by=src, killed=m.group(2) == "_")
    elif k == ">":
        text = t[1:]
        if TIMESTAMP.fullmatch(text[:7]) and text[6] == "z":
            text = text[7:]
        text = _text(text)
        if text:
            p = {"status": text}
    elif k == "_":
        if re.fullmatch(r"\d{8}", t[1:9]):
            wx, rest = _weather(t[9:], positionless=True)
            if wx:
                p = {"wx": wx}
    elif k == "$":
        p = _nmea(t[1:])
    elif k == "}" and _depth == 0:
        m = re.match(r"\}([A-Za-z0-9-]{1,9})>([A-Za-z0-9-]{1,9})((?:,[A-Za-z0-9*-]{1,10})*):", t)
        if m:
            inner = parse(m.group(1).upper(), m.group(2).upper(), info[m.end():], 1)
            if inner:
                inner["igate"] = src
            return inner
    elif k not in OTHER_TYPES and not t.startswith("T#"):     # (telemetry)
        at = t.find("!", 0, 41)         # a TNC's beacon text with a position in it (up to the 40th character)
        if at > 0:
            r = _position(t, at + 1)
            p = r and _rest(*_pos(r, t))
    if not p:
        return None
    out.update(p)
    if out.get("lat") is not None and not (-90 <= out["lat"] <= 90 and -180 <= out["lon"] <= 180):
        return None
    return out


def _pos(r, t):
    p, i = r
    return p, t[i:]
