# packet_store.py - packet radio as the Pi keeps it, between the cable's owner (tropo_bridge.py, whose radio
# thread runs packet.py's engine through radio_packet.py) and the phone panel (tropo_pi.py): one SQLite file,
# /var/lib/tropo-pi/packet/packet.db, that both open.
#
#   term      the terminal's lines: what came in, what was typed, the link's news, the channel's unproto chat
#   frames    the monitor: every frame heard and sent, as text (the newest 3000)
#   heard     each station heard: when, how often, through which digipeaters
#   stations  each APRS station, object and item heard (aprs.py): where, what, how it moves, its comment, status and
#             weather, for the APRS page's map and list (kept 48 hours after the last heard)
#   trail     where each has been: a point each time it moved 25 m or more (the last 24 hours, at most 200 each)
#   mail      the mailbox's messages: left by stations that connected, or by the owner on the phone
#   aprs      the APRS text messages: the radio's list copied (it keeps 8), ours queued until the radio takes them
#   memos     voice memos (voice_memo.py): ours sent as packet data or on FM, how far they got, and the ones heard
#   cmds      what the panel asks the engine to do (connect, a line typed, ...), taken in order by the bridge
#   meta      the settings, our callsign, the bridge's place in the radio's list
#   revs      a counter for each table the panel shows as a list: it reads the list again when its counter moves
#
# Times are Unix seconds. Callsigns are upper case, with the SSID when it isn't 0 ("ZL1ABC-7").

import json
import math
import os
import re
import sqlite3
import time

import aprs

DEFAULT_PATH = os.environ.get("TROPO_PACKET_DB", "/var/lib/tropo-pi/packet/packet.db")
TERM_KEEP, FRAMES_KEEP = 5000, 3000
APRS_TEXT_MAX = 67                  # an APRS message's text (the radio's APRS_MSG_TEXT_MAX)
APRS_POS_LEN = 20                   # " @DD.DDDDS DDD.DDDDE": the radio adds our position to the text when asked
CALL_RE = re.compile(r"^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$")
STATIONS_KEEP_S = 48 * 3600         # an APRS station this long after it was last heard: gone
TRAIL_KEEP_S = 24 * 3600
TRAIL_STEP_M = 25.0                 # a trail's point each time it moved this far
TRAIL_MAX = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS term (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL, peer TEXT,
    text TEXT NOT NULL, cont INTEGER NOT NULL DEFAULT 0, open INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS frames (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, text TEXT NOT NULL,
    raw TEXT);
CREATE TABLE IF NOT EXISTS heard (call TEXT PRIMARY KEY, first_t REAL, last_t REAL, count INTEGER, kind TEXT,
    via TEXT, direct INTEGER, text TEXT);
CREATE TABLE IF NOT EXISTS mail (id INTEGER PRIMARY KEY, t REAL NOT NULL, frm TEXT NOT NULL, dst TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS aprs (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, station TEXT NOT NULL,
    msgno TEXT, text TEXT NOT NULL, state TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0, ack INTEGER, pos INTEGER,
    error TEXT, radio TEXT, radio_ms INTEGER, radio_read INTEGER, handed_t REAL, want_read INTEGER DEFAULT 0,
    want_del INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, grp TEXT);
CREATE INDEX IF NOT EXISTS aprs_station ON aprs (station);
CREATE TABLE IF NOT EXISTS memos (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, via TEXT NOT NULL,
    peer TEXT, dst TEXT, rec TEXT, mode TEXT, ms INTEGER, state TEXT NOT NULL, done INTEGER DEFAULT 0,
    total INTEGER DEFAULT 0, missing_ms INTEGER DEFAULT 0, error TEXT, file TEXT, note TEXT, memo INTEGER,
    read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS stations (id TEXT PRIMARY KEY, call TEXT NOT NULL, kind TEXT NOT NULL, by TEXT,
    first_t REAL NOT NULL, t REAL NOT NULL, count INTEGER NOT NULL DEFAULT 0, pos_t REAL, lat REAL, lon REAL, amb INTEGER,
    sym TEXT, course INTEGER, speed REAL, alt REAL, range_km REAL, phg TEXT, comment TEXT, mice TEXT, status TEXT,
    status_t REAL, wx TEXT, wx_t REAL, via TEXT, direct INTEGER NOT NULL DEFAULT 0, direct_t REAL, igate TEXT);
CREATE TABLE IF NOT EXISTS trail (sid TEXT NOT NULL, t REAL NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL);
CREATE INDEX IF NOT EXISTS trail_sid ON trail (sid, t);
CREATE TABLE IF NOT EXISTS cmds (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL, arg TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS revs (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""

DEFAULTS = {
    "on": False,            # packet mode on the radio: the terminal, the mailbox, unproto, heard (APRS messages: always).
                            # Off again each time the Pi starts (Store._off_at_boot): on only when you turn it on
    "mailbox": True,        # others may connect to the mailbox
    "term_ssid": 0,         # we connect as this SSID of the radio's callsign; others reach the terminal there
    "mailbox_ssid": 1,      # the mailbox's SSID
    "unproto_to": "CQ",     # a line typed with no link goes out to this, through unproto_via
    "unproto_via": "",
    "beacon": "",           # an ID beacon's text (empty: none)
    "beacon_min": 0,        # its interval in minutes (0: off)
    "kiss_tcp": False,      # the radio as a KISS TNC for apps on the Wi-Fi (TCP port 8001)
}
BEACON_MINUTES = (0, 10, 20, 30, 60)
# A message to everyone goes to this in a callsign's place; the APRS specification has every station read those to the others too.
# Such messages are a conversation of their own (grp), whoever they are from. Nobody acknowledges them
EVERYONE = "ALL"
TO_EVERYONE = (EVERYONE, "QST", "CQ")
CONV = "COALESCE(grp, station)"
MSG_STATES = ("queued", "handed", "sending", "delivered", "sent", "failed", "rejected", "unknown")


def boot_id():
    """This start of the Pi's: the kernel's boot id, new each time it starts (None where there is none)"""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


def metres(lat1, lon1, lat2, lon2):
    """How far apart two points are, near enough for a trail (degrees in, metres out)"""
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat2 - lat1) * 111195.0, (lon2 - lon1) * 111195.0 * k)


def norm_call(text):
    """A callsign as the store keeps it: upper case, -0 dropped. ValueError when it isn't one"""
    call = str(text or "").strip().upper()
    if call.endswith("-0"):
        call = call[:-2]
    if not CALL_RE.match(call):
        raise ValueError("%s isn't a callsign (like ZL1ABC or ZL1ABC-7)" % (str(text).strip() or "That"))
    return call


def norm_path(text):
    """Digipeaters, comma or space separated, at most 8: "ZL2DIG,WIDE1-1". ValueError for one that isn't a callsign"""
    parts = [p for p in re.split(r"[,\s]+", str(text or "").strip().upper()) if p and p != "VIA"]
    if len(parts) > 8:
        raise ValueError("At most 8 digipeaters")
    return ",".join(norm_call(p) for p in parts)


def aprs_text_ok(text, pos=False):
    """An APRS message's text: printable ASCII without | ~ { (APRS's own), at most 67 characters (47 with our
    position added). The cleaned text, or ValueError"""
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("Type a message first")
    bad = sorted({c for c in text if not (" " <= c <= "~") or c in "|~{"})
    if bad:
        raise ValueError("APRS messages can't carry %s" % " ".join(bad))
    most = APRS_TEXT_MAX - (APRS_POS_LEN if pos else 0)
    if len(text) > most:
        raise ValueError("At most %d characters%s" % (most, " with your position added" if pos else ""))
    return text


class Store:
    def __init__(self, path=DEFAULT_PATH):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        if "grp" not in [r["name"] for r in self.db.execute("PRAGMA table_info(aprs)")]:       # (from before messages to everyone)
            try:
                self.db.execute("ALTER TABLE aprs ADD COLUMN grp TEXT")
            except sqlite3.OperationalError:
                pass            # the other of the two programs that open it was first
        self.db.commit()
        self._writes = 0
        self._off_at_boot()

    def _off_at_boot(self):
        """Packet mode starts off each time the Pi starts, whatever it was left at: it answers stations (the mailbox,
        memos' gaps) only once you have turned it on. A restart of the services alone keeps it as it was"""
        boot = boot_id()
        if boot is None or self.get("boot") == boot:
            return
        if self.settings()["on"]:
            self.set_settings({"on": False})
        self.put("boot", boot)

    def close(self):
        self.db.close()

    # --- meta and the panel's counters ---
    def get(self, key, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (key, json.dumps(value)))
        self.db.commit()

    def _bump(self, name):
        self.db.execute("INSERT INTO revs (name, n) VALUES (?, 1) ON CONFLICT(name) DO UPDATE SET n = n + 1", (name,))

    def revs(self):
        return {r["name"]: r["n"] for r in self.db.execute("SELECT name, n FROM revs")}

    # --- settings ---
    def settings(self):
        s = dict(DEFAULTS)
        s.update({k: v for k, v in (self.get("settings") or {}).items() if k in DEFAULTS})
        return s

    def set_settings(self, new):
        s = self.settings()
        for k in ("on", "mailbox", "kiss_tcp"):
            if k in new:
                s[k] = bool(new[k])
        for k in ("term_ssid", "mailbox_ssid"):
            if k in new:
                v = int(new[k])
                if not 0 <= v <= 15:
                    raise ValueError("An SSID is 0 to 15")
                s[k] = v
        if s["term_ssid"] == s["mailbox_ssid"]:
            raise ValueError("The terminal and the mailbox need SSIDs of their own")
        if "unproto_to" in new:
            s["unproto_to"] = norm_call(new["unproto_to"] or "CQ")
        if "unproto_via" in new:
            s["unproto_via"] = norm_path(new["unproto_via"])
        if "beacon" in new:
            text = " ".join(str(new["beacon"]).split())
            if len(text) > 120 or any(not " " <= c <= "~" for c in text):
                raise ValueError("A beacon is at most 120 plain characters")
            s["beacon"] = text
        if "beacon_min" in new:
            if int(new["beacon_min"]) not in BEACON_MINUTES:
                raise ValueError("A beacon goes every 10, 20, 30 or 60 minutes, or not at all")
            s["beacon_min"] = int(new["beacon_min"])
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('settings', ?)", (json.dumps(s),))
        self._bump("settings")
        self.db.commit()
        return s

    # --- voice memos (voice_memo.py, radio_voice.py) ---
    MEMO_FIELDS = ("peer", "dst", "rec", "mode", "ms", "state", "done", "total", "missing_ms", "error", "file", "note",
                   "memo", "read")

    def memo_add(self, dir, via="packet", peer=None, to=None, rec=None, mode=None, ms=0, state="queued", total=0):
        """A memo: ours to send (dir "out": through packet or on FM; peer the station it's for, None anyone), or one heard
        (dir "in": peer who sent it, to the station it was for, "" anyone). Its id"""
        cur = self.db.execute("INSERT INTO memos (t, dir, via, peer, dst, rec, mode, ms, state, total, read) VALUES "
                              "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (time.time(), dir, via, peer, to, rec, mode, int(ms),
                                                                    state, int(total), 1 if dir == "out" else 0))
        self._bump("memos")
        self.db.commit()
        return cur.lastrowid

    def memo_set(self, mid, **kw):
        sets = [(k, v) for k, v in kw.items() if k in self.MEMO_FIELDS]
        if not sets:
            return
        self.db.execute("UPDATE memos SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k, _ in sets),
                        [v for _, v in sets] + [mid])
        self._bump("memos")
        self.db.commit()

    def memo_get(self, mid):
        r = self.db.execute("SELECT * FROM memos WHERE id = ?", (mid,)).fetchone()
        return dict(r) if r else None

    def memo_list(self, limit=200):
        return [dict(r) for r in self.db.execute("SELECT * FROM memos ORDER BY id DESC LIMIT ?", (limit,))]

    def memo_delete(self, mid):
        """The row gone; its file (a memo heard) is the caller's to remove"""
        r = self.memo_get(mid)
        self.db.execute("DELETE FROM memos WHERE id = ?", (mid,))
        self._bump("memos")
        self.db.commit()
        return r

    def memo_unread(self):
        return self.db.execute("SELECT COUNT(*) FROM memos WHERE dir = 'in' AND read = 0 AND file IS NOT NULL"
                               ).fetchone()[0]

    # --- the panel's requests to the engine ---
    def add_cmd(self, kind, arg=None):
        cur = self.db.execute("INSERT INTO cmds (t, kind, arg) VALUES (?, ?, ?)", (time.time(), kind, json.dumps(arg)))
        self.db.commit()
        return cur.lastrowid

    def take_cmds(self):
        """The commands waiting, oldest first; taken (removed) as they are read"""
        rows = self.db.execute("SELECT id, kind, arg FROM cmds ORDER BY id").fetchall()
        if not rows:
            return []
        self.db.execute("DELETE FROM cmds WHERE id <= ?", (rows[-1]["id"],))
        self.db.commit()
        return [(r["kind"], json.loads(r["arg"])) for r in rows]

    # --- what the engine reports (packet.Engine.events) ---
    def add_events(self, events):
        if not events:
            return
        heard = stations = False
        for what, kw in events:
            t = kw.get("t", time.time())
            if what == "frame":
                self.db.execute("INSERT INTO frames (t, dir, text, raw) VALUES (?, ?, ?, ?)",
                                (t, kw["dir"], kw["text"], kw.get("raw")))
            elif what == "heard":
                self.db.execute(
                    "INSERT INTO heard (call, first_t, last_t, count, kind, via, direct, text) "
                    "VALUES (?, ?, ?, 1, ?, ?, ?, ?) ON CONFLICT(call) DO UPDATE SET last_t = excluded.last_t, "
                    "count = heard.count + 1, kind = excluded.kind, via = excluded.via, direct = excluded.direct, "
                    "text = CASE WHEN excluded.text != '' THEN excluded.text ELSE heard.text END",
                    (kw["call"], t, t, kw["kind"], kw.get("via", ""), 1 if kw.get("direct") else 0, kw.get("text", "")))
                heard = True
            elif what == "aprs":
                stations = self._aprs_add(t, kw) or stations
            elif what == "aprs_echo":
                self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('aprs_echo', ?)",
                                (json.dumps({"t": t, "via": kw.get("via", "")}),))
                stations = True
            elif what == "term":
                self.db.execute("INSERT INTO term (t, kind, peer, text, cont, open) VALUES (?, ?, ?, ?, ?, ?)",
                                (t, kw["kind"], kw.get("peer"), kw["text"], 1 if kw.get("cont") else 0,
                                 1 if kw.get("open") else 0))
            elif what == "link" and kw.get("role") == "mailbox" and kw.get("state") in ("connected", "disconnected"):
                self.db.execute("INSERT INTO term (t, kind, peer, text) VALUES (?, 'mbx', ?, ?)",
                                (t, kw["peer"], "%s %s your mailbox" % (
                                    kw["peer"], "connected to" if kw["state"] == "connected" else "left")))
        if heard:
            self._bump("heard")
        if stations:
            self._bump("stations")
        self._writes += len(events)
        if self._writes > 300:
            self._writes = 0
            now = time.time()
            self.db.execute("DELETE FROM stations WHERE t < ?", (now - STATIONS_KEEP_S,))
            self.db.execute("DELETE FROM trail WHERE t < ?", (now - TRAIL_KEEP_S,))
            self.db.execute("DELETE FROM term WHERE id <= (SELECT MAX(id) FROM term) - ?", (TERM_KEEP,))
            self.db.execute("DELETE FROM frames WHERE id <= (SELECT MAX(id) FROM frames) - ?", (FRAMES_KEEP,))
        self.db.commit()

    def term_after(self, after=0, limit=400):
        """Terminal lines after id `after` (0: the newest `limit`), oldest first"""
        if after:
            rows = self.db.execute("SELECT * FROM term WHERE id > ? ORDER BY id LIMIT ?", (after, limit)).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM (SELECT * FROM term ORDER BY id DESC LIMIT ?) ORDER BY id",
                                   (limit,)).fetchall()
        return [dict(r) for r in rows]

    def term_text(self):
        """The whole terminal as a text file"""
        out = []
        for r in self.db.execute("SELECT t, kind, peer, text, cont FROM term ORDER BY id"):
            if r["cont"] and out:
                out[-1] += r["text"]
                continue
            mark = {"tx": "> ", "uitx": "> ", "ui": "[%s] " % r["peer"], "sys": "", "mbx": "* "}.get(r["kind"], "")
            out.append(time.strftime("%Y-%m-%d %H:%M:%S ", time.localtime(r["t"])) + mark + r["text"])
        return "\n".join(out) + "\n"

    def term_clear(self):
        self.db.execute("DELETE FROM term")
        self._bump("term")
        self.db.commit()

    def frames_after(self, after=0, limit=200):
        if after:
            rows = self.db.execute("SELECT id, t, dir, text FROM frames WHERE id > ? ORDER BY id LIMIT ?",
                                   (after, limit)).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM (SELECT id, t, dir, text FROM frames ORDER BY id DESC LIMIT ?) "
                                   "ORDER BY id", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def heard_list(self, limit=100):
        """The stations heard on packet, the newest first, each with the position it last sent on APRS (lat, lon and
        pos_t, None without one): the Heard tab's Show on the map"""
        out = []
        for r in self.db.execute("SELECT h.*, s.lat AS lat, s.lon AS lon, s.pos_t AS pos_t FROM heard h "
                                 "LEFT JOIN stations s ON s.id = h.call ORDER BY h.last_t DESC LIMIT ?", (limit,)):
            d = dict(r)
            if d["lat"] is not None:
                d["lat"], d["lon"] = round(d["lat"], 6), round(d["lon"], 6)
            out.append(d)
        return out

    def heard_clear(self):
        self.db.execute("DELETE FROM heard")
        self.db.execute("DELETE FROM frames")
        self._bump("heard")
        self.db.commit()

    # --- APRS stations heard (packet.Engine's "aprs" events: aprs.parse's, with via, direct and dup) ---
    def _aprs_add(self, t, p):
        """One APRS packet into its station's row (and its trail): True when something changed"""
        sid = p["call"] if p.get("kind", "station") == "station" else ";" + p["call"]
        if p.get("killed"):                 # an object or item taken away by its sender
            gone = self.db.execute("DELETE FROM stations WHERE id = ?", (sid,)).rowcount
            self.db.execute("DELETE FROM trail WHERE sid = ?", (sid,))
            return bool(gone)
        row = self.db.execute("SELECT id FROM stations WHERE id = ?", (sid,)).fetchone()
        direct = 1 if p.get("direct") else 0
        if p.get("dup"):                    # a copy: it may say the station was heard direct
            if row is None or not direct:
                return False
            self.db.execute("UPDATE stations SET direct = 1, direct_t = ?, via = ? WHERE id = ?", (t, p.get("via", ""), sid))
            return True
        if row is None:
            self.db.execute("INSERT INTO stations (id, call, kind, by, first_t, t) VALUES (?, ?, ?, ?, ?, ?)",
                            (sid, p["call"], p.get("kind", "station"), p.get("by"), t, t))
        sets = {"t": t, "by": p.get("by"), "via": p.get("via", ""), "direct": direct, "igate": p.get("igate")}
        if direct:
            sets["direct_t"] = t
        pos = p.get("lat") is not None and p.get("lon") is not None
        if pos:
            sets.update(pos_t=t, lat=p["lat"], lon=p["lon"], amb=p.get("amb", 0), course=p.get("course"),
                        speed=p.get("speed"))
            for k in ("sym", "alt", "range_km", "phg", "comment", "mice"):
                if p.get(k) not in (None, ""):
                    sets[k] = p[k]
        if p.get("status"):
            sets.update(status=p["status"], status_t=t)
        if p.get("wx"):
            sets.update(wx=json.dumps(p["wx"]), wx_t=t)
        self.db.execute("UPDATE stations SET count = count + 1, %s WHERE id = ?" % ", ".join("%s = ?" % k for k in sets),
                        list(sets.values()) + [sid])
        if pos:
            last = self.db.execute("SELECT lat, lon FROM trail WHERE sid = ? ORDER BY t DESC LIMIT 1", (sid,)).fetchone()
            if last is None or metres(last["lat"], last["lon"], p["lat"], p["lon"]) >= TRAIL_STEP_M:
                self.db.execute("INSERT INTO trail (sid, t, lat, lon) VALUES (?, ?, ?, ?)", (sid, t, p["lat"], p["lon"]))
                self.db.execute("DELETE FROM trail WHERE sid = ? AND rowid NOT IN (SELECT rowid FROM trail WHERE sid = ? "
                                "ORDER BY t DESC LIMIT ?)", (sid, sid, TRAIL_MAX))
        return True

    def aprs_stations(self, hours=24.0, now=None):
        """The APRS stations heard in the last `hours`, the newest first, each with what its symbol is (aprs.symbol),
        its weather and its trail ([lat, lon, t], oldest first)"""
        since = (now or time.time()) - hours * 3600
        out, by_id = [], {}
        for r in self.db.execute("SELECT * FROM stations WHERE t >= ? ORDER BY t DESC LIMIT 500", (since,)):
            d = dict(r)
            d["direct"] = bool(d["direct"])
            d["wx"] = json.loads(d["wx"]) if d["wx"] else None
            d["what"], d["icon"], d["overlay"] = aprs.symbol(d["sym"])
            if d["lat"] is not None:
                d["lat"], d["lon"] = round(d["lat"], 6), round(d["lon"], 6)
            d["trail"] = []
            out.append(d)
            by_id[d["id"]] = d
        if by_id:
            for r in self.db.execute("SELECT sid, t, lat, lon FROM trail WHERE t >= ? ORDER BY t", (since,)):
                d = by_id.get(r["sid"])
                if d is not None:
                    d["trail"].append([round(r["lat"], 6), round(r["lon"], 6), r["t"]])
        return out

    def aprs_count(self, hours=1.0, now=None):
        """How many with a position were heard in the last `hours`"""
        return self.db.execute("SELECT COUNT(*) FROM stations WHERE t >= ? AND lat IS NOT NULL",
                               ((now or time.time()) - hours * 3600,)).fetchone()[0]

    def aprs_clear(self):
        self.db.execute("DELETE FROM stations")
        self.db.execute("DELETE FROM trail")
        self.db.execute("DELETE FROM meta WHERE k = 'aprs_echo'")
        self._bump("stations")
        self.db.commit()

    # --- the mailbox (packet.Mailbox, and the owner on the phone) ---
    def _mail(self, r, body=False):
        m = {"id": r["id"], "t": r["t"], "from": r["frm"], "to": r["dst"], "subject": r["subject"], "read": bool(r["read"])}
        if body:
            m["body"] = r["body"]
        return m

    def add_mail(self, frm, to, subject, body):
        cur = self.db.execute("INSERT INTO mail (t, frm, dst, subject, body) VALUES (?, ?, ?, ?, ?)",
                              (time.time(), frm, to, subject or "(no subject)", body))
        self._bump("mail")
        self.db.commit()
        return cur.lastrowid

    def list_mail(self):
        return [self._mail(r) for r in self.db.execute("SELECT * FROM mail ORDER BY id")]

    def get_mail(self, mid):
        r = self.db.execute("SELECT * FROM mail WHERE id = ?", (mid,)).fetchone()
        return self._mail(r, True) if r else None

    def delete_mail(self, mid):
        n = self.db.execute("DELETE FROM mail WHERE id = ?", (mid,)).rowcount
        self._bump("mail")
        self.db.commit()
        return n > 0

    def mark_mail(self, mid, read=True):
        self.db.execute("UPDATE mail SET read = ? WHERE id = ?", (1 if read else 0, mid))
        self._bump("mail")
        self.db.commit()

    def mail_unread(self, owner):
        """Messages for the owner (any SSID of the callsign) not yet read"""
        base = (owner or "").split("-")[0]
        if not base:
            return 0
        return self.db.execute("SELECT COUNT(*) FROM mail WHERE read = 0 AND (dst = ? OR dst LIKE ?)",
                               (base, base + "-%")).fetchone()[0]

    # --- APRS messages: the radio's list, and ours waiting for it ---
    def aprs_queue(self, to, text, ack=True, pos=False):
        """One of ours for the radio to send: checked here, taken by the bridge when the radio is free. to: a callsign, or EVERYONE"""
        to = norm_call(to)
        text = aprs_text_ok(text, pos)
        grp = EVERYONE if to in TO_EVERYONE else None
        if grp:
            to, ack = grp, False
        cur = self.db.execute("INSERT INTO aprs (t, dir, station, text, state, read, ack, pos, grp) "
                              "VALUES (?, 'out', ?, ?, 'queued', 1, ?, ?, ?)", (time.time(), to, text, int(ack), int(pos), grp))
        self._bump("aprs")
        self.db.commit()
        return cur.lastrowid

    def aprs_again(self, mid):
        """A message of ours that didn't get through, queued again as a new one"""
        r = self.db.execute("SELECT * FROM aprs WHERE id = ? AND dir = 'out'", (mid,)).fetchone()
        if r is None:
            raise ValueError("No such message")
        text = r["text"]
        if r["pos"] and len(text) > APRS_TEXT_MAX - APRS_POS_LEN:
            text = text.rsplit(" @", 1)[0]     # the radio's copy carries the position it added: a new one goes on
        return self.aprs_queue(r["station"], text, bool(r["ack"]), bool(r["pos"]))

    def aprs_next(self):
        """Ours to hand to the radio now: the oldest queued, unless one is with the radio still (one at a time)"""
        busy = self.db.execute("SELECT COUNT(*) FROM aprs WHERE state = 'handed'").fetchone()[0]
        if busy:
            return None
        r = self.db.execute("SELECT * FROM aprs WHERE state = 'queued' ORDER BY id LIMIT 1").fetchone()
        return dict(r) if r else None

    def aprs_set(self, mid, **kw):
        cols = ", ".join("%s = ?" % k for k in kw)
        self.db.execute("UPDATE aprs SET %s WHERE id = ?" % cols, list(kw.values()) + [mid])
        self._bump("aprs")
        self.db.commit()

    @staticmethod
    def _same_text(ours, radio, pos):
        return radio == ours or (pos and radio.startswith(ours + " @")) or radio == ours[:APRS_TEXT_MAX]

    def aprs_import(self, radio, entries, pending, now=None):
        """The radio's messages list (radio_packet.decode_msgs: newest first) into the history. New ones added, ours
        matched with what the panel queued, states and read marks brought up to date. Returns True if anything
        changed"""
        now = now or time.time()
        changed = False
        seen = set()
        for e in reversed(entries):     # oldest first: added in the order they came
            out = e["state"] != 0
            d = "out" if out else "in"
            station = e["station"].upper()
            state = e["state_name"]
            rows = self.db.execute("SELECT * FROM aprs WHERE radio = ? AND radio_ms = ? AND dir = ? AND station = ?",
                                   (radio, e["ms"], d, station)).fetchall()
            row = next((r for r in rows if self._same_text(r["text"], e["text"], r["pos"])), None)
            if row is None and out:
                row = self.db.execute("SELECT * FROM aprs WHERE state = 'handed' AND dir = 'out' AND station = ? "
                                      "ORDER BY id", (station,)).fetchone()
                if row is not None and not self._same_text(row["text"], e["text"], row["pos"]):
                    row = None
                if row is not None:
                    self.db.execute("UPDATE aprs SET radio = ?, radio_ms = ?, msgno = ?, state = ?, text = ?, "
                                    "radio_read = ? WHERE id = ?",
                                    (radio, e["ms"], e["msgno"], state, e["text"], e["read"], row["id"]))
                    changed = True
                    seen.add(row["id"])
                    continue
            if row is None:
                cur = self.db.execute(
                    "INSERT INTO aprs (t, dir, station, msgno, text, state, read, ack, pos, radio, radio_ms, radio_read, grp)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)",
                    (now - e["age"], d, station, e["msgno"], e["text"], state, 1 if out or e["read"] else 0,
                     1 if e["msgno"] else 0, radio, e["ms"], e["read"],
                     EVERYONE if e.get("all") or out and station in TO_EVERYONE else None))
                seen.add(cur.lastrowid)
                changed = True
                continue
            seen.add(row["id"])
            if row["hidden"]:
                continue                # deleted on the phone: the radio's copy goes next (want_del)
            new_read = 1 if (row["read"] or e["read"]) else 0
            if (out and row["state"] != state) or row["read"] != new_read or row["radio_read"] != e["read"] or \
                    row["msgno"] != e["msgno"]:
                self.db.execute("UPDATE aprs SET state = ?, read = ?, radio_read = ?, msgno = ? WHERE id = ?",
                                (state if out else row["state"], new_read, e["read"], e["msgno"], row["id"]))
                changed = True
        # Ours the radio no longer lists while it sends nothing of ours: how it went is lost (the radio restarted)
        if not pending:
            for r in self.db.execute("SELECT id FROM aprs WHERE state = 'sending' AND radio = ?", (radio,)).fetchall():
                if r["id"] not in seen:
                    self.db.execute("UPDATE aprs SET state = 'unknown' WHERE id = ?", (r["id"],))
                    changed = True
        # Handed to the radio and never listed: something went wrong between the two
        for r in self.db.execute("SELECT id FROM aprs WHERE state = 'handed' AND handed_t < ?", (now - 15,)).fetchall():
            self.db.execute("UPDATE aprs SET state = 'unknown', error = 'The radio never listed it' WHERE id = ?",
                            (r["id"],))
            changed = True
        # Deleted on the phone long ago and gone from the radio since: forgotten
        self.db.execute("DELETE FROM aprs WHERE hidden = 1 AND t < ?", (now - 3 * 86400,))
        if changed:
            self._bump("aprs")
        self.db.commit()
        return changed

    def aprs_radio_jobs(self, radio):
        """Ours to do on the radio's list: marks read and deletes asked on the phone"""
        return [dict(r) for r in self.db.execute(
            "SELECT id, radio_ms, station, dir, text, want_read, want_del FROM aprs WHERE radio = ? AND "
            "(want_read = 1 OR want_del = 1) ORDER BY id", (radio,))]

    def aprs_radio_done(self, mid, deleted=False):
        if deleted:
            self.db.execute("DELETE FROM aprs WHERE id = ? AND hidden = 1", (mid,))
            self.db.execute("UPDATE aprs SET want_del = 0 WHERE id = ?", (mid,))
        else:
            self.db.execute("UPDATE aprs SET want_read = 0, radio_read = 1 WHERE id = ?", (mid,))
        self.db.commit()

    def aprs_conversations(self):
        """One for each station, and one for those to everyone (everyone: true), whose last has who it is from (last_from)"""
        rows = self.db.execute(
            "SELECT " + CONV + " AS conv, COUNT(*) AS n, SUM(CASE WHEN dir = 'in' AND read = 0 THEN 1 ELSE 0 END) AS unread, "
            "MAX(t) AS last_t, MAX(grp) AS grp FROM aprs WHERE hidden = 0 GROUP BY conv ORDER BY last_t DESC").fetchall()
        out = []
        for r in rows:
            last = self.db.execute("SELECT dir, text, state, station FROM aprs WHERE " + CONV + " = ? AND hidden = 0 "
                                   "ORDER BY t DESC, id DESC LIMIT 1", (r["conv"],)).fetchone()
            out.append({"station": r["conv"], "count": r["n"], "unread": r["unread"], "last_t": r["last_t"],
                        "last_dir": last["dir"], "last_text": last["text"], "last_state": last["state"],
                        "everyone": bool(r["grp"]), "last_from": last["station"] if last["dir"] == "in" else None})
        return out

    def aprs_thread(self, station):
        return [dict(r) for r in self.db.execute(
            "SELECT id, t, dir, station, msgno, text, state, read, ack, pos, error FROM aprs "
            "WHERE " + CONV + " = ? AND hidden = 0 ORDER BY t, id", (station.upper(),))]

    def aprs_read(self, station):
        """A conversation seen on the phone: its messages marked read, on the radio too"""
        n = self.db.execute("UPDATE aprs SET read = 1, want_read = CASE WHEN radio_ms IS NOT NULL AND "
                            "COALESCE(radio_read, 0) = 0 THEN 1 ELSE 0 END WHERE " + CONV + " = ? AND dir = 'in' AND "
                            "read = 0", (station.upper(),)).rowcount
        if n:
            self._bump("aprs")
        self.db.commit()
        return n

    def aprs_delete(self, station=None, mid=None):
        """A conversation or one message deleted on the phone: from the radio's list too, where it still is"""
        where, args = (CONV + " = ?", (station.upper(),)) if mid is None else ("id = ?", (mid,))
        self.db.execute("UPDATE aprs SET hidden = 1, want_del = 1 WHERE %s AND radio_ms IS NOT NULL" % where, args)
        self.db.execute("DELETE FROM aprs WHERE %s AND radio_ms IS NULL AND state != 'handed'" % where, args)
        self._bump("aprs")
        self.db.commit()

    def aprs_incoming(self, after=0):
        """The messages to this station that came in after the one numbered `after`, the oldest first: the camera's page
        looks through them for a photo asked for (camera.py)"""
        return [dict(r) for r in self.db.execute(
            "SELECT id, t, station, text FROM aprs WHERE dir = 'in' AND grp IS NULL AND id > ? ORDER BY id", (int(after),))]

    def aprs_incoming_last(self):
        """The number of the newest message that came in, 0 when there is none"""
        return self.db.execute("SELECT COALESCE(MAX(id), 0) FROM aprs WHERE dir = 'in'").fetchone()[0]

    def aprs_unread(self):
        return self.db.execute("SELECT COUNT(*) FROM aprs WHERE dir = 'in' AND read = 0 AND hidden = 0").fetchone()[0]
