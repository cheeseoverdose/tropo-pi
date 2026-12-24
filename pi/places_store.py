# places_store.py - the places you put on the map yourself (the panel: hold a spot on the GPS or APRS map): a fishing
# mark, a dive site, a rock, where the boat was anchored. Each has a place, a name, a kind and a note. One SQLite file,
# /var/lib/tropo-pi/places/places.db: the Pi's own, on every phone and computer that opens the panel. Nothing copies
# them to a radio, and an update of the Pi or a new map leaves them alone. GPX files out and in, so they can go to a
# plotter or a phone's map app and come back (tropo_pi.py serves all of it).
#
# Positions are kept as the rest of the Pi keeps them: integers in 10^-7 degree. Times are Unix seconds.

import math
import os
import sqlite3
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

DEFAULT_PATH = os.environ.get("TROPO_PLACES_DB", "/var/lib/tropo-pi/places/places.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS places (
    id INTEGER PRIMARY KEY AUTOINCREMENT, lat INTEGER NOT NULL, lon INTEGER NOT NULL, name TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT 'spot', made REAL NOT NULL, changed REAL NOT NULL);
"""

# What a place can be: its key (kept, and in a GPX file's <type>), what the panel calls it, and what a GPX file's <sym> says
# for map apps that draw by it (Garmin's names, which most of them know)
KINDS = (("spot", "Spot", "Flag, Blue"), ("fish", "Fishing spot", "Fishing Area"), ("dive", "Dive site", "Diver Down Flag 1"),
         ("rock", "Rock or reef", "Shipwreck"), ("anchor", "Anchorage", "Anchor"), ("camp", "Camp or hut", "Campground"),
         ("hazard", "Hazard", "Danger Area"))
KEYS = tuple(k for k, _, _ in KINDS)
# A GPX file from somewhere else: the words in its <sym> that say what a place is
SYMS = (("fish", "fish"), ("dive", "dive"), ("scuba", "dive"), ("wreck", "rock"), ("reef", "rock"), ("rock", "rock"),
        ("anchor", "anchor"), ("moor", "anchor"), ("camp", "camp"), ("lodg", "camp"), ("hut", "camp"), ("tent", "camp"),
        ("danger", "hazard"), ("skull", "hazard"), ("hazard", "hazard"))
NAME_MAX, NOTE_MAX, MOST = 40, 500, 2000
SAME_M = 10.0       # a place in a GPX file with the name of one that is here, and this near it, is that one
SAME_SPOT_M = 1.0   # and one with no name, when it is on the very spot of one that is here
FILE_MAX = 2 << 20


def distance_m(lat1, lon1, lat2, lon2):
    """Meters between two places given in degrees"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1.0, a)))


def _text(value, most, lines=False):
    """What somebody typed, as it is kept: no control characters (a note keeps its line breaks), no space at its ends"""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("That isn't text")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    keep = "\n" if lines else ""
    value = "".join(c if c.isprintable() or c in keep else " " for c in value)
    if not lines:
        value = " ".join(value.split())
    return value.strip()[:most].strip()


def _degrees(value, most, what):
    """A latitude or longitude in 10^-7 degree, as an integer"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > most * 10000000:
        raise ValueError("Where? (%s)" % what)
    return int(round(value))


class Store:
    def __init__(self, path=DEFAULT_PATH):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    @staticmethod
    def _row(r):
        return dict(zip(("id", "lat", "lon", "name", "note", "kind", "made", "changed"), r))

    def all(self):
        """Every place, the newest first"""
        return [self._row(r) for r in self.db.execute(
            "SELECT id, lat, lon, name, note, kind, made, changed FROM places ORDER BY made DESC, id DESC")]

    def get(self, pid):
        r = self.db.execute("SELECT id, lat, lon, name, note, kind, made, changed FROM places WHERE id = ?",
                            (pid,)).fetchone()
        return self._row(r) if r else None

    def version(self):
        """Changes whenever a place is added, changed or deleted: a page that has this needn't ask for them again"""
        n, last, top = self.db.execute("SELECT COUNT(*), COALESCE(MAX(changed), 0), COALESCE(MAX(id), 0) FROM places").fetchone()
        return "%d-%d-%d" % (n, int(last * 1000), top)

    def _name(self, name):
        """A name for a place that was given none: Spot 1, Spot 2..., the first that isn't taken"""
        name = _text(name, NAME_MAX)
        if name:
            return name
        taken = {r[0] for r in self.db.execute("SELECT name FROM places WHERE name LIKE 'Spot %'")}
        n = 1
        while "Spot %d" % n in taken:
            n += 1
        return "Spot %d" % n

    def add(self, lat, lon, name="", note="", kind="spot", now=None):
        """A new place: (lat, lon) in 10^-7 degree. Returns it. ValueError with the reason if it can't be"""
        lat, lon = _degrees(lat, 90, "latitude"), _degrees(lon, 180, "longitude")
        if kind not in KEYS:
            raise ValueError("What kind of place?")
        now = time.time() if now is None else now
        with self.db:
            if self.db.execute("SELECT COUNT(*) FROM places").fetchone()[0] >= MOST:
                raise ValueError("The Pi keeps %d points of interest at the most: delete some first" % MOST)
            cur = self.db.execute("INSERT INTO places (lat, lon, name, note, kind, made, changed) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (lat, lon, self._name(name), _text(note, NOTE_MAX, True), kind, now, now))
        return self.get(cur.lastrowid)

    def change(self, pid, name=None, note=None, kind=None, lat=None, lon=None, now=None):
        """Change what is given of a place (the rest stays). Returns it as it now is, or None if there's no such place"""
        was = self.get(pid)
        if was is None:
            return None
        new = dict(was)
        if name is not None:
            new["name"] = _text(name, NAME_MAX) or was["name"]
        if note is not None:
            new["note"] = _text(note, NOTE_MAX, True)
        if kind is not None:
            if kind not in KEYS:
                raise ValueError("What kind of place?")
            new["kind"] = kind
        if (lat is None) != (lon is None):
            raise ValueError("Where? (both the latitude and the longitude)")
        if lat is not None:
            new["lat"], new["lon"] = _degrees(lat, 90, "latitude"), _degrees(lon, 180, "longitude")
        if new != was:
            new["changed"] = time.time() if now is None else now
            with self.db:
                self.db.execute("UPDATE places SET lat = ?, lon = ?, name = ?, note = ?, kind = ?, changed = ? WHERE id = ?",
                                (new["lat"], new["lon"], new["name"], new["note"], new["kind"], new["changed"], pid))
        return new

    def delete(self, pid):
        with self.db:
            return self.db.execute("DELETE FROM places WHERE id = ?", (pid,)).rowcount > 0

    # --- GPX: out to a map app or a plotter, and in from one ---
    def gpx(self, name="Tropo places"):
        """Every place as a GPX 1.1 file of waypoints: the note in <desc>, the kind in <type> (and <sym>, for map apps)"""
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<gpx version="1.1" creator="Tropo Pi" xmlns="http://www.topografix.com/GPX/1/1">',
               "<metadata><name>%s</name></metadata>" % escape(name)]
        syms = {k: s for k, _, s in KINDS}
        for p in sorted(self.all(), key=lambda p: (p["made"], p["id"])):
            when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p["made"]))
            desc = "<desc>%s</desc>" % escape(p["note"]) if p["note"] else ""
            out.append('<wpt lat="%.7f" lon="%.7f"><time>%s</time><name>%s</name>%s<sym>%s</sym><type>%s</type></wpt>' % (
                p["lat"] / 1e7, p["lon"] / 1e7, when, escape(p["name"]), desc, escape(syms[p["kind"]]), p["kind"]))
        out.append("</gpx>")
        return "\n".join(out) + "\n"

    def add_gpx(self, data, now=None):
        """The waypoints of a GPX file as places. One that is here already (the same name, within SAME_M; with no name,
        on the very spot) is passed over, and so is one the file has twice. All of the new ones or none: more than the
        Pi keeps is refused before any is added. Returns {"added": how many, "same": how many were here}. ValueError
        if it isn't a GPX file, or has none"""
        if len(data) > FILE_MAX:
            raise ValueError("That file is too big for a list of points (2 MB at the most)")
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise ValueError("That isn't a GPX file")
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise ValueError("That isn't a GPX file")

        def tag(e):
            return e.tag.rsplit("}", 1)[-1].lower()

        if tag(root) != "gpx":
            raise ValueError("That isn't a GPX file")
        found = []
        for w in root:
            if tag(w) != "wpt":
                continue
            try:
                lat, lon = float(w.get("lat")), float(w.get("lon"))
            except (TypeError, ValueError):
                continue
            if not (abs(lat) <= 90 and abs(lon) <= 180):
                continue
            f = {tag(c): (c.text or "") for c in w}
            kind = f.get("type", "").strip().lower()
            if kind not in KEYS:
                sym = (f.get("sym", "") + " " + kind).lower()
                kind = next((k for word, k in SYMS if word in sym), "spot")
            found.append((lat, lon, f.get("name", ""), f.get("desc") or f.get("cmt") or "", kind))
        if not found:
            raise ValueError("That file has no waypoints in it")
        have = [(p["lat"] / 1e7, p["lon"] / 1e7, p["name"].lower()) for p in self.all()]
        here, new, same = len(have), [], 0
        for lat, lon, name, note, kind in found:
            name = _text(name, NAME_MAX)
            if any((n == name.lower() and distance_m(lat, lon, la, lo) <= SAME_M) if name else
                   distance_m(lat, lon, la, lo) <= SAME_SPOT_M for la, lo, n in have):
                same += 1
                continue
            new.append((lat, lon, name, note, kind))
            have.append((lat, lon, name.lower()))
        if here + len(new) > MOST:
            raise ValueError("That file has %d new points, and the Pi keeps %d at the most (it has %d): delete some first"
                             % (len(new), MOST, here))
        now = time.time() if now is None else now
        for lat, lon, name, note, kind in new:
            self.add(round(lat * 1e7), round(lon * 1e7), name, note, kind, now)
        return {"added": len(new), "same": same}
