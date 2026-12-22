#!/usr/bin/env python3
# sat_store.py - the amateur satellites on the Pi, for the panel's Satellites page: which ones there are, their
# frequencies, tones and modes, which are working, and their Keplerian elements, so the phone can work out the passes
# and the radio can be given the ones to track.
#
#   The list      sat_catalog.json, beside this file: the satellites AMSAT's pages list, with every mode's uplink,
#                 downlink, tone and notes (its "as_of" says when it was read). Your own frequencies for a satellite
#                 (settings.json) go on top of it, and a satellite AMSAT's status page knows that the list doesn't is
#                 shown with what AMSAT says of it.
#   Working?      AMSAT's status page, https://status.amsat.org: the reports operators sent in the last 3 days, by
#                 satellite and mode, through its API (summary.php and catalog.php, two requests a check; AMSAT asks
#                 for no more than one check every 5 minutes, a User-Agent that says who asks, and the credit
#                 "Satellite status data: AMSAT, https://status.amsat.org"; the data is CC BY 4.0). Only the counts
#                 are asked for and kept: no operator's callsign or place.
#   Elements      AMSAT's daily Keplerian bulletin (https://www.amsat.org/tle/daily-bulletin.txt), ARISS's for the ISS
#                 when they are newer, CelesTrak's for a listed satellite the bulletin lacks, and any you paste in.
#   The radio     up to ten satellites with a frequency profile each (RadioFoundry's satellite tracking,
#                 docs/spec/satellite.md in the firmware): bundle() makes what radio_tools.py's sat command installs.
#
# Everything fetched stays in TROPO_PI_DATA/sat, for the field. Nothing here transmits.
#
#   python3 sat_store.py fetch [--force]     what tropo-fetch.timer runs: elements twice a day, the status each time
#   python3 sat_store.py list                what is kept

import calendar
import datetime
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("TROPO_PI_DATA") or os.environ.get("TROPO_DATA") or "/var/lib/tropo-pi"
ROOT = os.path.join(DATA, "sat")
CATALOG = os.environ.get("TROPO_SAT_CATALOG", os.path.join(HERE, "sat_catalog.json"))
KEPS_URL = os.environ.get("TROPO_SAT_KEPS", "https://www.amsat.org/tle/daily-bulletin.txt")
ISS_URL = os.environ.get("TROPO_SAT_ISS", "https://live.ariss.org/iss.txt")
CELESTRAK_URL = os.environ.get("TROPO_SAT_CELESTRAK", "https://celestrak.org/NORAD/elements/gp.php")
STATUS_API = os.environ.get("TROPO_SAT_STATUS", "https://status.amsat.org/api/v1")
STATUS_CREDIT = "Satellite status data: AMSAT, https://status.amsat.org"
USER_AGENT = "TropoPi/1.0 (amateur radio satellite page on a Raspberry Pi; +https://github.com/cheeseoverdose/tropo-pi)"
STATUS_HOURS = 72               # the reports asked for: three days
STATUS_EVERY_S = 50 * 60        # the timer's check (it runs every hour)
STATUS_MIN_S = 5 * 60           # AMSAT's ask: no more often, whoever taps Update
KEPS_EVERY_S = 11 * 3600        # the bulletin is daily; twice a day finds it the same day
BACK_OFF_S = 30 * 60            # after a 429 or a 5xx from a server
TIMEOUT_S = 30
TEXT_MAX = 2 << 20
STALE_DAYS = 14                 # elements this old: the page warns, as the radio's pass list does
RADIO_MAX_DAYS = 30             # ... and the radio's installer takes none older
RADIO_MOST = 10                 # the radio's inventory
NAME_MAX = 48                   # bytes of a name in it
# The amateur bands the DM-32UV works: New Zealand's 2 m and 70 cm. A profile outside them isn't loaded
RADIO_BANDS = ((144000000, 148000000), (430000000, 440000000))
REPORTS = ("Heard", "Crew Active", "Telemetry Only", "Not Heard")
# What the radio tracks until you choose: the FM repeaters with elements and both frequencies in its bands
DEFAULT_CHOSEN = [{"id": i, "tr": "fm"} for i in ("ISS", "SO-50", "AO-91", "AO-123", "PO-101", "RS95S", "CAS-3H")]
KINDS = ("fm", "linear", "digi", "sstv", "ssdv", "beacon", "tlm", "other")

_lock = threading.Lock()        # one fetch at a time in this process
_busy = {"since": None, "what": ""}
_cat = {"mtime": None, "data": None}


class FetchError(Exception):
    def __init__(self, text, back_off=False):
        super().__init__(text)
        self.back_off = back_off


def log_print(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _path(name):
    return os.path.join(ROOT, name)


def _read(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(name, data):
    os.makedirs(ROOT, exist_ok=True)
    tmp = _path(name) + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _path(name))


# --- The list ---------------------------------------------------------------------------------------------------------

def catalog():
    """sat_catalog.json, read again when the file changes"""
    try:
        m = os.stat(CATALOG).st_mtime
    except OSError:
        return {"as_of": None, "credit": "", "satellites": []}
    if _cat["mtime"] != m:
        with open(CATALOG, encoding="utf-8") as f:
            data = json.load(f)
        _cat["mtime"], _cat["data"] = m, data
    return _cat["data"]


def settings():
    s = _read("settings.json", {})
    out = {"chosen": DEFAULT_CHOSEN, "custom": {}, "place": None, "follow": True, "min_el": 10, "auto": False}
    if isinstance(s.get("chosen"), list):
        out["chosen"] = [c for c in s["chosen"] if isinstance(c, dict) and isinstance(c.get("id"), str)][:RADIO_MOST]
    if isinstance(s.get("custom"), dict):
        out["custom"] = s["custom"]
    if isinstance(s.get("place"), dict) and _num(s["place"].get("lat")) and _num(s["place"].get("lon")):
        out["place"] = s["place"]
    out["follow"] = s.get("follow", True) is not False
    out["auto"] = s.get("auto") is True
    if _num(s.get("min_el")):
        out["min_el"] = max(0, min(45, int(s["min_el"])))
    return out


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _hz(v, what):
    """A frequency from the page: MHz as a number or text, or nothing"""
    if v is None or v == "":
        return None
    try:
        mhz = float(str(v).replace(",", "."))
    except ValueError:
        raise ValueError("%s: a frequency in MHz, like 145.850" % what)
    if not 1.0 <= mhz <= 30000.0:
        raise ValueError("%s: a frequency in MHz, like 145.850" % what)
    return int(round(mhz * 1e5)) * 10


def set_place(lat, lon, alt=None, name="", src="typed", now=None):
    if not (_num(lat) and _num(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("A place needs a latitude from -90 to 90 and a longitude from -180 to 180")
    s = _read("settings.json", {})
    s["place"] = {"lat": round(float(lat), 5), "lon": round(float(lon), 5),
                  "alt": int(alt) if _num(alt) and -500 <= alt <= 9000 else 0,
                  "name": str(name or "")[:40], "src": src, "t": int(now or time.time())}
    _write("settings.json", s)
    return s["place"]


def save_settings(j):
    """What the page sets: {"chosen": [{"id", "tr"}...]}, {"custom": {"id", "up", "down", "tone"}} (MHz and Hz; no
    frequencies takes yours off), {"place": {"lat", "lon", "alt", "name"}}, {"follow": bool}, {"min_el": degrees},
    {"auto": bool} (the radio tuned by itself as its satellites rise: radio_sat.py, in the bridge, reads it)"""
    s = _read("settings.json", {})
    recs = keps()["records"]
    sats = {x["id"]: x for x in merged(s.get("custom") if isinstance(s.get("custom"), dict) else {},
                                       _read("status.json", {}).get("names") or {}, recs)}
    for r in recs.values():                 # one with elements only can be given frequencies of your own
        if r.get("name"):
            sats.setdefault(r["name"], {"id": r["name"], "tr": []})
    if "chosen" in j:
        chosen = []
        for c in j["chosen"] if isinstance(j["chosen"], list) else []:
            sat = sats.get(c.get("id") if isinstance(c, dict) else None)
            if sat is None:
                raise ValueError("No such satellite in the list")
            tr = c.get("tr") or next((t["id"] for t in sat["tr"] if two_way(t)), None)
            if tr not in [t["id"] for t in sat["tr"]]:
                raise ValueError("%s has no such mode" % sat["id"])
            if sat["id"] not in [x["id"] for x in chosen]:
                chosen.append({"id": sat["id"], "tr": tr})
        if len(chosen) > RADIO_MOST:
            raise ValueError("The radio tracks %d satellites at the most" % RADIO_MOST)
        s["chosen"] = chosen
    if "custom" in j:
        c = j["custom"] if isinstance(j["custom"], dict) else {}
        sid = c.get("id")
        if sid not in sats:
            raise ValueError("No such satellite in the list")
        custom = s["custom"] if isinstance(s.get("custom"), dict) else {}
        up, down = _hz(c.get("up"), "Uplink"), _hz(c.get("down"), "Downlink")
        if up is None and down is None:
            custom.pop(sid, None)
            # Chosen for the radio with them: back to the list's own mode, or off the radio's ten if it has none
            listed = next((t["id"] for t in sats[sid]["tr"] if t["id"] != "mine" and two_way(t)), None)
            chosen = s.get("chosen") if isinstance(s.get("chosen"), list) else DEFAULT_CHOSEN
            s["chosen"] = [dict(x, tr=listed) if x.get("id") == sid and x.get("tr") == "mine" else x for x in chosen
                           if not (x.get("id") == sid and x.get("tr") == "mine" and listed is None)]
        else:
            if up is None or down is None:
                raise ValueError("Your own frequencies need an uplink and a downlink (or neither, to take them off)")
            try:
                tone = float(str(c.get("tone") or 0).replace(",", "."))
            except ValueError:
                raise ValueError("Tone: a CTCSS tone in Hz, like 67.0, or nothing")
            if tone and not 60.0 <= tone <= 260.0:
                raise ValueError("Tone: a CTCSS tone in Hz, like 67.0, or nothing")
            custom[sid] = {"up": up, "down": down, "tone": int(round(tone * 10))}
        s["custom"] = custom
    if "follow" in j:
        s["follow"] = bool(j["follow"])
    if "auto" in j:
        s["auto"] = j["auto"] is True
    if "min_el" in j:
        if not _num(j["min_el"]) or not 0 <= j["min_el"] <= 45:
            raise ValueError("The lowest pass to list: 0 to 45 degrees")
        s["min_el"] = int(j["min_el"])
    _write("settings.json", s)
    if isinstance(j.get("place"), dict):
        p = j["place"]
        set_place(p.get("lat"), p.get("lon"), p.get("alt"), p.get("name"), p.get("src") or "typed")
    return settings()


def two_way(t):
    """A mode with an uplink and a downlink: what a radio's frequency profile is"""
    return bool(t.get("up")) and bool(t.get("down"))


def _split(name):
    """AMSAT's status names, "AO-123_[FM]": the satellite and the mode ("AO-123", "FM")"""
    m = re.fullmatch(r"(.+?)_\[(.+)\]", name or "")
    if not m:
        return (name or "").replace("_", " ").strip(), ""
    return m.group(1), m.group(2).replace("_", " ")


def _kind(mode):
    u = mode.upper()
    if "FM" in u or "CREW" in u:
        return "fm"
    if "DIGI" in u:
        return "digi"
    if "SSTV" in u:
        return "sstv"
    if "SSDV" in u or "DATV" in u or "DVB" in u:
        return "ssdv"
    if "TLM" in u:
        return "tlm"
    return "linear" if re.fullmatch(r"[A-Z]/[A-Z]|NB", u) else "other"


def merged(custom=None, status_names=None, recs=None):
    """The list with your own frequencies on it, what AMSAT's status page knows that the list doesn't, and a
    satellite with elements only (recs) that you gave frequencies of your own"""
    custom = settings()["custom"] if custom is None else custom
    out, by_id, known = [], {}, set()
    for src in catalog().get("satellites", []):
        s = dict(src, tr=[dict(t) for t in src.get("tr", [])])
        mine = custom.get(s["id"])
        if isinstance(mine, dict) and mine.get("up") and mine.get("down"):
            s["tr"].insert(0, {"id": "mine", "kind": "fm", "label": "Your own frequencies", "up": int(mine["up"]),
                               "down": int(mine["down"]), "tone": int(mine.get("tone") or 0)})
        out.append(s)
        for key in [s["id"]] + list(s.get("also", [])):
            by_id[key.upper()] = s
        known.update(t["amsat"] for t in s["tr"] if t.get("amsat"))
    for name, info in sorted((status_names or {}).items()):
        if name in known:
            continue
        base, mode = _split(name)
        s = by_id.get(base.upper())
        if s is None:
            norad = info.get("norad") if isinstance(info, dict) else None
            s = {"id": base, "norad": norad if isinstance(norad, int) and 0 < norad <= 99999 else None, "full": "",
                 "tr": [], "listed": "amsat"}
            mine = custom.get(base)
            if isinstance(mine, dict) and mine.get("up") and mine.get("down"):
                s["tr"].append({"id": "mine", "kind": "fm", "label": "Your own frequencies", "up": int(mine["up"]),
                                "down": int(mine["down"]), "tone": int(mine.get("tone") or 0)})
            out.append(s)
            by_id[base.upper()] = s
        tid = re.sub(r"[^a-z0-9]+", "-", mode.lower()).strip("-") or "mode"
        while tid in [t["id"] for t in s["tr"]]:
            tid += "x"
        s["tr"].append({"id": tid, "kind": _kind(mode), "label": mode or "Reports", "amsat": name, "auto": True})
    for norad, r in sorted((recs or {}).items()):
        name = r.get("name") or ""
        mine = custom.get(name)
        if name and name.upper() not in by_id and isinstance(mine, dict) and mine.get("up") and mine.get("down"):
            s = {"id": name, "norad": int(norad), "full": "", "listed": "elements",
                 "tr": [{"id": "mine", "kind": "fm", "label": "Your own frequencies", "up": int(mine["up"]),
                         "down": int(mine["down"]), "tone": int(mine.get("tone") or 0)}]}
            out.append(s)
            by_id[name.upper()] = s
    return out


# --- Keplerian elements -----------------------------------------------------------------------------------------------

def _checksum_ok(line):
    return line[68].isdigit() and (sum(int(c) for c in line[:68] if c.isdigit()) + line[:68].count("-")) % 10 == \
        int(line[68])


def tle_epoch(line1):
    """The epoch of line 1 (columns 19 to 32: year and day of the year with its fraction) as Unix seconds"""
    yy, day = int(line1[18:20]), float(line1[20:32])
    if not 1.0 <= day < 367.0:
        raise ValueError("the epoch's day")
    return calendar.timegm((2000 + yy if yy < 57 else 1900 + yy, 1, 1, 0, 0, 0)) + (day - 1.0) * 86400.0


def tle_pair(name, line1, line2):
    """One satellite's two lines, checked: {"norad", "name", "l1", "l2", "epoch"}; ValueError says what is wrong"""
    if len(line1) != 69 or len(line2) != 69 or line1[:2] != "1 " or line2[:2] != "2 ":
        raise ValueError("not two 69-character lines")
    if not all(32 <= ord(c) < 127 for c in line1 + line2):
        raise ValueError("characters that don't belong")
    if not line1[2:7].strip().isdigit() or line1[2:7] != line2[2:7]:
        raise ValueError("the catalog number")      # a letter there (a number over 99999): the radio takes none
    if not (_checksum_ok(line1) and _checksum_ok(line2)):
        raise ValueError("the checksum")
    try:
        epoch = tle_epoch(line1)
        incl, raan, argp, anom = (float(line2[a:b]) for a, b in ((8, 16), (17, 25), (34, 42), (43, 51)))
        motion = float(line2[52:63])
        int(line2[26:33])           # the eccentricity's seven digits
    except ValueError:
        raise ValueError("a field that isn't a number")
    if not (0 <= incl <= 180 and 0 <= raan <= 360 and 0 <= argp <= 360 and 0 <= anom <= 360 and 0 < motion < 18):
        raise ValueError("a field out of range")
    name = re.sub(r"\s+", " ", "".join(c for c in name if 32 <= ord(c) < 127)).strip()
    return {"norad": int(line1[2:7]), "name": name[:40], "l1": line1, "l2": line2, "epoch": round(epoch, 3)}


def parse_elements(text):
    """Every valid set in a bulletin or a pasted text, two lines or three (a name line first): (sets, how many pairs
    were refused). Header and footer lines go by"""
    lines = [ln.rstrip("\r\n").rstrip() for ln in text.splitlines()]
    out, bad, i = {}, 0, 0
    while i < len(lines) - 1:
        a, b = lines[i], lines[i + 1]
        if a.startswith("1 ") and b.startswith("2 "):
            name = lines[i - 1].strip() if i > 0 and not lines[i - 1].startswith(("1 ", "2 ")) else ""
            if name[:2] == "0 ":            # the three-line form some sites write
                name = name[2:]
            try:
                r = tle_pair(name if len(name) <= 40 else "", a, b)
                if r["norad"] not in out or r["epoch"] > out[r["norad"]]["epoch"]:
                    out[r["norad"]] = r
            except ValueError:
                bad += 1
            i += 2
        else:
            i += 1
    return out, bad


def keps():
    k = _read("keps.json", {})
    k.setdefault("records", {})
    return k


def _keep(new, src, now):
    """New sets into what is kept: a set replaces an older one, never a newer one"""
    k = keps()
    recs, n = k["records"], 0
    for norad, r in new.items():
        old = recs.get(str(norad))
        if old is None or r["epoch"] > old.get("epoch", 0) or (r["epoch"] == old.get("epoch") and src != "pasted"):
            name = r["name"] or (old or {}).get("name") or ""
            if old is None or (old.get("l1"), old.get("l2")) != (r["l1"], r["l2"]):
                n += 1
            recs[str(norad)] = {"name": name, "l1": r["l1"], "l2": r["l2"], "epoch": r["epoch"], "src": src,
                                "got": int(now)}
    return k, n


def paste(text, now=None):
    """Elements typed or pasted into the page: kept when valid and newer than what is there"""
    now = now or time.time()
    if len(text or "") > 200000:
        raise ValueError("That is too much text for Keplerian elements")
    new, bad = parse_elements(text or "")
    if not new:
        raise ValueError("No valid Keplerian elements in that: two 69-character lines for each satellite, as AMSAT "
                         "and CelesTrak publish them" +
                         (" (%d set%s failed the checks)" % (bad, "" if bad == 1 else "s") if bad else ""))
    future = [r for r in new.values() if r["epoch"] > now + 3 * 86400]
    if future:
        raise ValueError("Elements dated more than 3 days ahead of the Pi's clock: is the Pi's date right?")
    with _lock:
        k, n = _keep(new, "pasted", now)
        _write("keps.json", k)
    return {"sets": len(new), "changed": n, "refused": bad}


def _get(url, accept=None):
    if urllib.parse.urlsplit(url).scheme != "https":
        raise FetchError("%s: not an https address" % url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept or "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            if urllib.parse.urlsplit(r.geturl()).scheme != "https":
                raise FetchError("%s: sent on to an address that isn't https" % url)
            data = r.read(TEXT_MAX + 1)
    except urllib.error.HTTPError as e:
        raise FetchError("%s: HTTP %d" % (urllib.parse.urlsplit(url).netloc, e.code),
                         back_off=e.code == 429 or e.code >= 500)
    except (urllib.error.URLError, OSError, ValueError):
        raise FetchError("no answer from %s: is the Pi on the internet?" % urllib.parse.urlsplit(url).netloc)
    if len(data) > TEXT_MAX:
        raise FetchError("%s: more than %d bytes" % (urllib.parse.urlsplit(url).netloc, TEXT_MAX))
    return data.decode("utf-8", "replace")


def fetch_keps(now=None, log=log_print, get=None):
    """AMSAT's bulletin, then ARISS's ISS set and CelesTrak's for a listed satellite the bulletin lacks (neither of
    those two failing stops the rest). Returns what changed"""
    now = now or time.time()
    get = get or _get
    text = get(KEPS_URL)
    new, bad = parse_elements(text)
    if len(new) < 10:
        raise FetchError("AMSAT's bulletin had %d element set(s): not kept" % len(new))
    m = re.search(r"\$(ORB[0-9A-Za-z.]{3,12})", text)
    with _lock:
        k, n = _keep(new, "amsat", now)
        k.update(fetched=int(now), bulletin=m.group(1) if m else None, source=KEPS_URL, sets=len(new), refused=bad)
        _write("keps.json", k)
    log("AMSAT's Keplerian bulletin%s: %d sets, %d new or changed%s" % (
        " " + m.group(1) if m else "", len(new), n, ", %d refused" % bad if bad else ""))
    extra = 0
    try:
        iss, _ = parse_elements(get(ISS_URL))
        iss = {i: r for i, r in iss.items() if i == 25544}
        if iss:
            with _lock:
                k, c = _keep(iss, "ariss", now)
                _write("keps.json", k)
            extra += c
            if c:
                log("ARISS's elements for the ISS are newer: kept")
    except FetchError as e:
        log("ARISS's ISS elements: %s" % e)
    have = keps()["records"]
    want = sorted({s["norad"] for s in catalog().get("satellites", []) if s.get("norad")} - {int(i) for i in have})
    if want:
        try:
            more, _ = parse_elements(get(CELESTRAK_URL + "?CATNR=%s&FORMAT=TLE" % ",".join(str(i) for i in want[:40])))
            more = {i: r for i, r in more.items() if i in want}
            if more:
                with _lock:
                    k, c = _keep(more, "celestrak", now)
                    _write("keps.json", k)
                extra += c
                log("CelesTrak had %d of the %d the bulletin lacks" % (len(more), len(want)))
        except FetchError as e:
            log("CelesTrak, for %d the bulletin lacks: %s" % (len(want), e))
    return {"sets": len(new), "changed": n + extra, "refused": bad}


# --- Working? AMSAT's status page -------------------------------------------------------------------------------------

def _iso(t):
    """An ISO 8601 time with its offset as Unix seconds, or None"""
    if not isinstance(t, str) or not t:
        return None
    try:
        d = datetime.datetime.fromisoformat(t.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())


def fetch_status(now=None, log=log_print, get=None):
    """The status page's catalog (each name, its catalog number, its last report) and its summary of the last
    STATUS_HOURS (how many reports of each kind, and the newest): counts only, no operator's callsign or place"""
    now = now or time.time()
    get = get or _get
    try:
        cat = json.loads(get(STATUS_API + "/catalog.php?include_stats=true", "application/json"))
        summ = json.loads(get(STATUS_API + "/summary.php?hours=%d" % STATUS_HOURS, "application/json"))
    except ValueError:
        raise FetchError("AMSAT's status page sent something that isn't its data")
    if not isinstance(cat, dict) or not isinstance(summ, dict) or not isinstance(cat.get("data"), list) or \
            not isinstance(summ.get("data"), list):
        raise FetchError("AMSAT's status page sent something that isn't its data")
    names, counts = {}, {}
    for e in cat["data"][:1000]:
        if isinstance(e, dict) and isinstance(e.get("name"), str) and 0 < len(e["name"]) <= 64:
            norad = e.get("norad_cat_id")
            names[e["name"]] = {"display": str(e.get("display_name") or "")[:64],
                                "norad": norad if isinstance(norad, int) and not isinstance(norad, bool) else None,
                                "last": _iso(e.get("latest_observation_time") or e.get("latest_reported_time")),
                                "n": e.get("report_count") if isinstance(e.get("report_count"), int) else None}
    for e in summ["data"][:4000]:
        if not isinstance(e, dict) or not isinstance(e.get("name"), str) or e.get("report") not in REPORTS:
            continue
        n = e.get("report_count")
        if not isinstance(n, int) or isinstance(n, bool) or n <= 0 or len(e["name"]) > 64:
            continue
        counts.setdefault(e["name"], {})[e["report"]] = [
            n, _iso(e.get("latest_observation_time") or e.get("latest_reported_time"))]
    if not names:
        raise FetchError("AMSAT's status page listed no satellites: not kept")
    meta = summ.get("meta") if isinstance(summ.get("meta"), dict) else {}
    st = {"fetched": int(now), "hours": meta.get("hours") if isinstance(meta.get("hours"), int) else STATUS_HOURS,
          "api": str(meta.get("api_version") or "")[:12], "names": names, "sum": counts}
    with _lock:
        _write("status.json", st)
    log("AMSAT's status page: %d satellite modes, %d with reports in the last %d h" % (
        len(names), len(counts), st["hours"]))
    return {"modes": len(names), "reported": len(counts)}


def verdict(c, last=None):
    """What a mode's reports say: {"v": working | mixed | telemetry | quiet | none, "h", "t", "n" (heard, telemetry
    only, not heard), "heard": when last heard, "last": the newest report of any kind}. The newest report decides
    between heard and not heard"""
    def one(*keys):
        n, t = 0, None
        for k in keys:
            v = c.get(k) if isinstance(c, dict) else None
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], int):
                n += v[0]
                if isinstance(v[1], int) and (t is None or v[1] > t):
                    t = v[1]
        return n, t
    h, ht = one("Heard", "Crew Active")
    tl, tt = one("Telemetry Only")
    nh, nt = one("Not Heard")
    newest = max([x for x in (ht, tt, nt, last) if isinstance(x, int)], default=None)
    if h and (not nh or (ht or 0) >= (nt or 0)):
        v = "working"
    elif h:
        v = "mixed"
    elif tl and (not nh or (tt or 0) >= (nt or 0)):
        v = "telemetry"
    elif nh:
        v = "quiet"
    else:
        v = "none"
    return {"v": v, "h": h, "t": tl, "n": nh, "heard": ht, "last": newest}


# --- What the page shows ----------------------------------------------------------------------------------------------

def state():
    return _read("state.json", {})


def _note(key, text):
    s = state()
    if text:
        s[key] = text
    else:
        s.pop(key, None)
    _write("state.json", s)


def view(now=None, fix=None):
    """Everything the Satellites page draws. fix: the radio's GPS position now ({"lat", "lon", "alt"}), which
    becomes the place the passes are worked out for while "follow" is on"""
    now = now or time.time()
    cfg = settings()
    if fix and cfg["follow"] and _num(fix.get("lat")) and _num(fix.get("lon")):
        p = cfg["place"]
        if p is None or p.get("src") != "radio" or abs(p["lat"] - fix["lat"]) > 0.01 or \
                abs(p["lon"] - fix["lon"]) > 0.01 or now - p.get("t", 0) > 3600:
            cfg["place"] = set_place(fix["lat"], fix["lon"], fix.get("alt"), "The radio's GPS", "radio", now)
    k, st, recs = keps(), _read("status.json", {}), None
    recs = k["records"]
    names, counts = st.get("names") or {}, st.get("sum") or {}
    sats, used = [], set()
    for s in merged(cfg["custom"], names, recs):
        for t in s["tr"]:
            a = t.get("amsat")
            if a and (a in names or a in counts):
                t["st"] = verdict(counts.get(a) or {}, (names.get(a) or {}).get("last"))
        r = recs.get(str(s["norad"])) if s.get("norad") else None
        if r:
            used.add(str(s["norad"]))
            s["tle"] = {"l1": r["l1"], "l2": r["l2"], "epoch": r["epoch"], "src": r.get("src"), "name": r.get("name")}
        sats.append(s)
    others = [{"norad": int(i), "name": r.get("name") or "#" + i, "l1": r["l1"], "l2": r["l2"], "epoch": r["epoch"],
               "src": r.get("src")} for i, r in sorted(recs.items(), key=lambda x: (x[1].get("name") or "").upper())
              if i not in used]
    by_id = {s["id"]: s for s in sats}
    chosen = []
    for c in cfg["chosen"]:
        s = by_id.get(c["id"])
        if s is None:
            continue
        t = next((t for t in s["tr"] if t["id"] == c.get("tr")), None) or next((t for t in s["tr"] if two_way(t)), None)
        ok, why = loadable(s, t, now)
        chosen.append({"id": s["id"], "tr": t["id"] if t else None, "ok": ok, "why": why})
    e = state()
    cat = catalog()
    return {"now": int(now), "sats": sats, "others": others, "chosen": chosen, "most": RADIO_MOST,
            "place": cfg["place"], "follow": cfg["follow"], "min_el": cfg["min_el"], "auto": cfg["auto"],
            "keps": {"fetched": k.get("fetched"), "bulletin": k.get("bulletin"), "sets": len(recs),
                     "error": e.get("keps_error"), "stale_days": STALE_DAYS, "radio_days": RADIO_MAX_DAYS},
            "status": {"fetched": st.get("fetched"), "hours": st.get("hours") or STATUS_HOURS,
                       "error": e.get("status_error"), "credit": STATUS_CREDIT, "url": "https://status.amsat.org/"},
            "list": {"as_of": cat.get("as_of"), "credit": cat.get("credit")},
            "busy": _busy["since"] is not None, "radio": _read("radio.json", {}) or None,
            "bands": [list(b) for b in RADIO_BANDS]}


def in_bands(hz):
    return any(lo <= hz <= hi for lo, hi in RADIO_BANDS)


def loadable(s, t, now=None):
    """Whether the radio can be given this satellite with this mode's frequencies, and if not, why"""
    now = now or time.time()
    if t is None or not two_way(t):
        return False, "No uplink and downlink to give the radio"
    if not s.get("norad") or not 0 < s["norad"] <= 99999:
        return False, "No catalog number yet"
    r = keps()["records"].get(str(s["norad"]))
    if r is None:
        return False, "No Keplerian elements on the Pi"
    if now - r["epoch"] > RADIO_MAX_DAYS * 86400:
        return False, "Its elements are over %d days old" % RADIO_MAX_DAYS
    if r["epoch"] - now > 86400:
        return False, "Its elements are dated ahead of the Pi's clock"
    if not (in_bands(t["up"]) and in_bands(t["down"])):
        return False, "A frequency outside the radio's 2 m and 70 cm bands"
    if t.get("kind") not in ("fm", "digi"):
        return False, "Not an FM mode: the radio tracks in FM"
    return True, ""


def bundle(now=None):
    """What the radio is given: {"records": [...], "profiles": [...]} in RadioFoundry's installer's form
    (tools/satellite_tle.py install_records), and "left": the chosen ones that can't go, each with why"""
    now = now or time.time()
    v = view(now)
    by_id = {s["id"]: s for s in v["sats"]}
    records, profiles, left, names = [], [], [], []
    for c in v["chosen"]:
        s = by_id[c["id"]]
        if not c["ok"]:
            left.append({"id": s["id"], "why": c["why"]})
            continue
        t = next(t for t in s["tr"] if t["id"] == c["tr"])
        name = s["id"].encode("ascii", "replace").decode()[:NAME_MAX]
        records.append({"catalog_id": s["norad"], "name": name, "line1": s["tle"]["l1"], "line2": s["tle"]["l2"]})
        profiles.append({"catalog_id": s["norad"], "rx_hz": int(t["down"]), "tx_hz": int(t["up"]),
                         "tx_tone_tenths": int(t.get("tone") or 0)})
        names.append(name)
    return {"records": records, "profiles": profiles, "left": left, "names": names, "made": int(now)}


def radio_seen(result, now=None):
    """What a read or a load found in the radio, kept for the page"""
    r = {"time": int(now or time.time()), "uid": result.get("uid"), "capacity": result.get("capacity"),
         "inventory": result.get("inventory") or [], "profiles": result.get("profiles") or []}
    _write("radio.json", r)
    return r


# --- Fetching ---------------------------------------------------------------------------------------------------------

def fetch(force=False, what=("keps", "status"), log=log_print, now=None, get=None):
    """What is due, or with force everything asked for (the status never more often than AMSAT asks). Errors are
    kept for the page and the other fetch still runs. Returns {"keps": ..., "status": ...} of what ran"""
    now = now or time.time()
    out = {}
    with _lock:
        if _busy["since"] is not None:
            return {"busy": True}
        _busy["since"], _busy["what"] = now, ",".join(what)
    try:
        e = state()
        if "keps" in what and now >= e.get("keps_wait", 0) and \
                (force or now - (keps().get("fetched") or 0) >= KEPS_EVERY_S):
            try:
                out["keps"] = fetch_keps(now, log, get)
                _note("keps_error", None)
            except FetchError as x:
                log("Keplerian elements: %s" % x)
                _note("keps_error", str(x))
                if x.back_off:
                    _note("keps_wait", now + BACK_OFF_S)
                out["keps"] = {"error": str(x)}
        if "status" in what and now >= e.get("status_wait", 0):
            age = now - (_read("status.json", {}).get("fetched") or 0)
            if age >= (STATUS_MIN_S if force else STATUS_EVERY_S):
                try:
                    out["status"] = fetch_status(now, log, get)
                    _note("status_error", None)
                except FetchError as x:
                    log("AMSAT's status page: %s" % x)
                    _note("status_error", str(x))
                    if x.back_off:
                        _note("status_wait", now + BACK_OFF_S)
                    out["status"] = {"error": str(x)}
            elif force:
                out["status"] = {"waited": int(STATUS_MIN_S - age)}
    finally:
        _busy["since"] = None
    return out


def fetch_in_background(what=("keps", "status"), log=log_print):
    """The page's Update: started here, its outcome in view()"""
    if _busy["since"] is not None:
        return False
    threading.Thread(target=fetch, kwargs={"force": True, "what": what, "log": log}, daemon=True,
                     name="sat-fetch").start()
    return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["fetch"]:
        r = fetch(force="--force" in argv)
        return 1 if any(isinstance(v, dict) and v.get("error") for v in r.values() if not isinstance(v, bool)) else 0
    if argv[:1] == ["list"]:
        v = view()
        for s in v["sats"]:
            t = s.get("tle")
            print("%-14s %-6s %s  %s" % (s["id"], s.get("norad") or "-",
                                         "elements %.1f d old" % ((v["now"] - t["epoch"]) / 86400) if t else
                                         "no elements        ",
                                         "; ".join("%s: %s" % (x["label"], (x.get("st") or {}).get("v", "?"))
                                                   for x in s["tr"])))
        print("%d satellites, %d more with elements only" % (len(v["sats"]), len(v["others"])))
        return 0
    print(__doc__ or "usage: sat_store.py fetch [--force] | list")
    return 2


if __name__ == "__main__":
    sys.exit(main())
