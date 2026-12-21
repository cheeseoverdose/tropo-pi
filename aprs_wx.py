# aprs_wx.py - build APRS weather packets, and convert between station
# pressure and sea-level pressure.
#
# Pressure convention used by this project:
#   - The station converts its measured STATION pressure to sea level using
#     the standard-atmosphere formula and its altitude, and sends that in b.
#   - It sends its altitude in the comment as /A=nnnnnn (feet).
#   - The DM-32UV reverses the same formula with the same /A= altitude and
#     gets the station pressure back exactly, whatever the GPS altitude error.
# The altitude is rounded to whole feet BEFORE converting, so both ends use
# exactly the same number.
#
# Runs on MicroPython (Pico W) and on normal Python.

_FT_PER_M = 3.28084


def alt_feet(alt_m):
    return int(round(alt_m * _FT_PER_M))


def _factor(alt_ft):
    alt_m = alt_ft / _FT_PER_M
    return (1.0 - alt_m / 44330.77) ** 5.25588


def station_to_sealevel(station_hpa, alt_ft):
    return station_hpa / _factor(alt_ft)


def sealevel_to_station(slp_hpa, alt_ft):
    """What the DM-32UV firmware does with b and /A= from a packet."""
    return slp_hpa * _factor(alt_ft)


def _lat(lat):
    h = "N" if lat >= 0 else "S"
    lat = abs(lat)
    d = int(lat)
    m = round((lat - d) * 60, 2)
    if m >= 60:
        d, m = d + 1, m - 60
    return "{:02d}{:05.2f}{}".format(d, m, h)


def _lon(lon):
    h = "E" if lon >= 0 else "W"
    lon = abs(lon)
    d = int(lon)
    m = round((lon - d) * 60, 2)
    if m >= 60:
        d, m = d + 1, m - 60
    return "{:03d}{:05.2f}{}".format(d, m, h)


def _n3(v):
    return "..." if v is None else "{:03d}".format(int(round(v)))


def _temp(temp_c):
    if temp_c is None:
        return "..."
    f = int(round(temp_c * 9 / 5 + 32))
    f = max(-99, min(999, f))
    return "-{:02d}".format(-f) if f < 0 else "{:03d}".format(f)


def wx_info(lat, lon, alt_m, temp_c=None, rh=None, station_hpa=None,
            wind_dir=None, wind_mph=None, gust_mph=None, comment=""):
    """APRS info field: position weather report with /A= altitude."""
    ft = alt_feet(alt_m)
    s = "!" + _lat(lat) + "/" + _lon(lon) + "_"
    s += _n3(wind_dir) + "/" + _n3(wind_mph)
    s += "g" + _n3(gust_mph)
    s += "t" + _temp(temp_c)
    if rh is not None:
        h = int(round(rh))
        h = max(1, min(100, h))
        s += "h" + ("00" if h == 100 else "{:02d}".format(h))
    if station_hpa is not None:
        slp = station_to_sealevel(station_hpa, ft)
        s += "b{:05d}".format(int(round(slp * 10)))
    s += "/A={:06d}".format(max(0, ft))
    if comment:
        s += " " + comment
    return s


def wx_packet(call, info, dest="APRS", path=""):
    """Full TNC2 text line, e.g. for Direwolf or a KISS encoder."""
    head = call + ">" + dest + ("," + path if path else "")
    return head + ":" + info


def parse_wx(info):
    """Pull t, h, b and /A= back out of an info field (the radio's side).
    Returns dict with temp_c, rh, slp_hpa, alt_ft, station_hpa (when known)."""
    out = {}
    # weather fields live between the '_' symbol and the /A= or comment
    i = info.find("_")
    body = info[i:] if i >= 0 else info
    k = body.find("/A=")
    if k < 0:
        k = body.find(" ")
    wx = body if k < 0 else body[:k]

    def grab(text, tag, n):
        i = text.find(tag)
        if i < 0:
            return None
        v = text[i + len(tag):i + len(tag) + n]
        if "." in v or " " in v:
            return None
        try:
            return int(v)
        except ValueError:
            return None

    body = wx
    t = None
    j = body.find("t")
    if j >= 0:
        try:
            t = int(body[j + 1:j + 4])
        except ValueError:
            t = None
    if t is not None:
        out["temp_c"] = (t - 32) * 5 / 9
    h = grab(wx, "h", 2)
    if h is not None:
        out["rh"] = 100 if h == 0 else h
    b = grab(wx, "b", 5)
    if b is not None:
        out["slp_hpa"] = b / 10
    a = grab(info, "/A=", 6)
    if a is not None:
        out["alt_ft"] = a
    if "slp_hpa" in out and "alt_ft" in out:
        out["station_hpa"] = sealevel_to_station(out["slp_hpa"], out["alt_ft"])
    return out


if __name__ == "__main__":
    # quick self-test
    info = wx_info(-39.1297, 175.6358, 1978.0, temp_c=6.4, rh=62,
                   station_hpa=797.0, wind_dir=225, wind_mph=4, gust_mph=7,
                   comment="Pico W WX")
    print(wx_packet("ZL1XXX-13", info))
    back = parse_wx(info)
    print(back)
    print("station pressure round trip: 1008.2 ->", round(back["station_hpa"], 2))
