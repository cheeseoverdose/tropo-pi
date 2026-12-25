# mail_store.py - mail as the Pi keeps it: one SQLite file, /var/lib/tropo-pi/mail/mail.db, shared by the phone panel
# (tropo_pi.py), the radio's side (mail_link.py in the bridge) and, at home, the mailbox's side (mail_home.py).
# Attachments are files beside it, in files/<email>/.
#
#   msgs      the emails. In the field: "draft" (being written), "out" (waiting for the next check-in), "sent" (went to
#             the home station; then mailed or failed, as it reports), "in" (came from home). At home: "wait" (from the
#             mailbox, cut down, for the field), "held" (stays in the mailbox: not approved, a code, a newsletter,
#             encrypted), "gone" (went to the field), "send" (came from the field, for the mailbox to send), "mailed",
#             "failed"
#   approved  at home: who may write to the field (the owner's list; anyone the field writes to joins it)
#   cmds      the panel's requests for the radio's side (check in, stop)
#   meta      the settings, the check-in under way or the last one, the field's copy of what waits at home
#   revs      a counter for each list the panel shows
#
# The mailbox's app password is not in here: it is in secret.json beside it, readable by root alone, and only ever on
# the home Pi.

import json
import os
import re
import shutil
import sqlite3
import time

import mail_format as mf

DEFAULT_DIR = os.environ.get("TROPO_MAIL_DIR") or os.path.join(
    os.environ.get("TROPO_PI_DATA") or os.environ.get("TROPO_DATA") or "/var/lib/tropo-pi", "mail")
SCHEMA = """
CREATE TABLE IF NOT EXISTS msgs (id INTEGER PRIMARY KEY, box TEXT NOT NULL, t REAL NOT NULL, t_box REAL NOT NULL,
  frm TEXT, name TEXT, rcpt TEXT, subject TEXT, body TEXT, rest TEXT, more INTEGER DEFAULT 0, atts TEXT, notes TEXT,
  blob BLOB, bytes INTEGER DEFAULT 0, air_s REAL DEFAULT 0, state TEXT, error TEXT, read INTEGER DEFAULT 0,
  approve INTEGER DEFAULT 1, want INTEGER DEFAULT 0, ref TEXT, num INTEGER, why TEXT, reported INTEGER DEFAULT 0,
  msgid TEXT);
CREATE INDEX IF NOT EXISTS msgs_ref ON msgs (ref);
CREATE INDEX IF NOT EXISTS msgs_box ON msgs (box, id);
CREATE TABLE IF NOT EXISTS approved (addr TEXT PRIMARY KEY, name TEXT, t REAL, how TEXT);
CREATE TABLE IF NOT EXISTS cmds (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL, arg TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS revs (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""
DEFAULTS = {
    "role": "off",              # off, field (this Pi goes tramping), home (this Pi answers check-ins) or relay (this
                                # Pi passes check-ins on between the two)
    "home_call": "",            # field and relay: the home station, with its SSID ("ZL1ABC-10")
    "field_ssid": 7,            # field: this station's SSID for mail
    "field_call": "",           # home and relay: the field station ("ZL1ABC-7"); empty: the callsign with SSID 7
    "home_ssid": 10,            # home: its own SSID
    "relay": "off",             # field: through the relay off, auto (direct first, the relay if home doesn't answer)
                                # or always
    "relay_call": "",           # field: the relay station, with its SSID ("ZL1ABC-2")
    "relay_ssid": 2,            # relay: its own SSID
    "link": "fm",               # how a check-in travels: "fm" (packet radio on the mail channel), "dmr" (DMR
                                # data, on the DMR channel the radio is on) or "70cm" (the 70 cm link, on the
                                # link's channel). Both stations say the same
    "mhz": 144.650,             # the mail channel: the radio has to be on it
    "power": None,              # the transmit power mail goes at: None, the radio's own setting; else one of the
                                # radio's levels, 0 its lowest (radio_power.py puts it on the radio while mail has it)
    "answer": True,             # home: answer check-ins (off: it only listens)
    "address": "",              # home: the radio's mailbox (a Gmail address)
    "name": "",                 # home: your name, on what the field sends
    "imap_host": "imap.gmail.com",
    "smtp_host": "smtp.gmail.com",
    "every_min": 5,             # home: how often the mailbox is read
    "text_max": mf.TEXT_MAX,
    "email_s": mf.EMAIL_AIR_S,
    "checkin_s": mf.CHECKIN_AIR_S,
}
POWER_LEVELS = 5            # the DM-32UV's power levels: 0.5, 1, 2.5 and 5 W, and its full power
PHOTO_SIZES = {"small": 300, "medium": 380, "large": 440}
CALL_RE = re.compile(r"^[A-Z0-9]{3,6}(-(\d|1[0-5]))?$")


def _call(text, what):
    c = str(text or "").strip().upper()
    if c and not CALL_RE.match(c):
        raise ValueError("%s: a callsign with its SSID, like ZL1ABC-10" % what)
    return c


class Store:
    def __init__(self, folder=DEFAULT_DIR):
        self.folder = folder
        self.files = os.path.join(folder, "files")
        os.makedirs(self.files, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(folder, "mail.db"), timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    # --- meta, settings, the secret ---
    def get(self, key, default=None):
        r = self.db.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, key, value, bump=None):
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (key, json.dumps(value)))
        if bump:
            self._bump(bump)
        self.db.commit()

    def _bump(self, name):
        self.db.execute("INSERT INTO revs (name, n) VALUES (?, 1) ON CONFLICT(name) DO UPDATE SET n = n + 1", (name,))

    def revs(self):
        return {r["name"]: r["n"] for r in self.db.execute("SELECT name, n FROM revs")}

    def settings(self):
        s = dict(DEFAULTS)
        s.update({k: v for k, v in (self.get("settings") or {}).items() if k in DEFAULTS})
        return s

    def set_settings(self, new):
        s = self.settings()
        for k, v in new.items():
            if k not in DEFAULTS or k in ("text_max",):
                continue
            if k == "role":
                if v not in ("off", "field", "home", "relay"):
                    raise ValueError("This Pi is off, in the field, at home or a relay")
            elif k in ("home_call", "field_call", "relay_call"):
                v = _call(v, {"home_call": "The home station", "field_call": "The field station",
                              "relay_call": "The relay"}[k])
            elif k == "relay":
                if v not in ("off", "auto", "always"):
                    raise ValueError("Through the relay: off, auto or always")
            elif k == "link":
                if v not in ("fm", "dmr", "70cm"):
                    raise ValueError("Mail goes by FM packet, by DMR data or over the 70 cm link")
            elif k in ("field_ssid", "home_ssid", "relay_ssid"):
                v = int(v)
                if not 0 <= v <= 15:
                    raise ValueError("An SSID is 0 to 15")
            elif k == "mhz":
                v = round(float(v), 4)
                if not 144.0 <= v <= 148.0 and not 430.0 <= v <= 440.0:
                    raise ValueError("The mail channel is a 2 m or 70 cm frequency, like 144.650")
            elif k == "power":
                try:
                    v = None if v in (None, "", "radio") else int(v)
                except (TypeError, ValueError):
                    v = -1
                if v is not None and not 0 <= v < POWER_LEVELS:
                    raise ValueError("That isn't one of the radio's power levels")
            elif k == "answer":
                v = bool(v)
            elif k == "address":
                v = mf.norm_addr(v) if str(v).strip() else ""
            elif k == "name":
                v = re.sub(r"[\r\n<>\"]", "", str(v)).strip()[:60]
            elif k in ("imap_host", "smtp_host"):
                v = str(v).strip().lower()
                if not re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", v):
                    raise ValueError("That isn't a mail server's name")
            elif k == "every_min":
                v = max(1, min(60, int(v)))
            elif k == "email_s":
                v = max(10.0, min(mf.CHECKIN_AIR_S, float(v)))
            elif k == "checkin_s":
                v = max(20.0, min(mf.CHECKIN_AIR_S, float(v)))
            s[k] = v
        self.put("settings", s, bump="settings")
        return s

    def secret(self):
        try:
            with open(os.path.join(self.folder, "secret.json")) as f:
                return json.load(f).get("password", "")
        except (OSError, ValueError):
            return ""

    def set_secret(self, password):
        """The mailbox's app password: only in this file, readable by root alone. Spaces as Google shows them go"""
        path = os.path.join(self.folder, "secret.json")
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"password": re.sub(r"\s+", "", str(password or ""))}, f)
        os.replace(path + ".tmp", path)
        self._bump("settings")
        self.db.commit()

    # --- the panel's requests ---
    def add_cmd(self, kind, arg=None):
        self.db.execute("INSERT INTO cmds (t, kind, arg) VALUES (?, ?, ?)", (time.time(), kind, json.dumps(arg)))
        self.db.commit()

    def take_cmds(self):
        rows = self.db.execute("SELECT id, kind, arg FROM cmds ORDER BY id").fetchall()
        if rows:
            self.db.execute("DELETE FROM cmds WHERE id <= ?", (rows[-1]["id"],))
            self.db.commit()
        return [(r["kind"], json.loads(r["arg"])) for r in rows]

    # --- the emails ---
    @staticmethod
    def _row(r, full=False):
        if r is None:
            return None
        m = {k: r[k] for k in ("id", "box", "t", "t_box", "frm", "name", "subject", "more", "bytes", "air_s", "state",
                               "error", "approve", "want", "num", "why")}
        m["rcpt"] = [a for a in (r["rcpt"] or "").split(",") if a]
        m["read"] = bool(r["read"])
        m["atts"] = json.loads(r["atts"] or "[]")
        m["notes"] = json.loads(r["notes"] or "[]")
        m["has_rest"] = bool(r["rest"])
        if full:
            m["body"] = r["body"] or ""
        return m

    def add(self, box, **kw):
        now = time.time()
        cols = {"box": box, "t": kw.pop("t", None) or now, "t_box": now}
        for k, v in kw.items():
            cols[k] = json.dumps(v) if k in ("atts", "notes") else (",".join(v) if k == "rcpt" else v)
        cur = self.db.execute("INSERT INTO msgs (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
                              list(cols.values()))
        self._bump("msgs")
        self.db.commit()
        return cur.lastrowid

    def set(self, mid, **kw):
        if not kw:
            return
        if "box" in kw:
            kw["t_box"] = time.time()
        vals = [json.dumps(v) if k in ("atts", "notes") else (",".join(v) if k == "rcpt" else v) for k, v in kw.items()]
        self.db.execute("UPDATE msgs SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in kw), vals + [mid])
        self._bump("msgs")
        self.db.commit()

    def msg(self, mid, full=True):
        return self._row(self.db.execute("SELECT * FROM msgs WHERE id = ?", (mid,)).fetchone(), full)

    def raw(self, mid):
        return self.db.execute("SELECT * FROM msgs WHERE id = ?", (mid,)).fetchone()

    def box(self, *boxes, limit=200, order="id DESC"):
        q = "SELECT * FROM msgs WHERE box IN (%s) ORDER BY %s LIMIT ?" % (", ".join("?" * len(boxes)), order)
        return [self._row(r) for r in self.db.execute(q, list(boxes) + [limit])]

    def delete(self, mid):
        self.db.execute("DELETE FROM msgs WHERE id = ?", (mid,))
        shutil.rmtree(self.folder_of(mid), ignore_errors=True)
        self._bump("msgs")
        self.db.commit()

    def folder_of(self, mid):
        return os.path.join(self.files, str(int(mid)))

    def unread(self):
        return self.db.execute("SELECT COUNT(*) FROM msgs WHERE box = 'in' AND read = 0").fetchone()[0]

    def mark_read(self, mid):
        self.db.execute("UPDATE msgs SET read = 1 WHERE id = ? AND read = 0", (mid,))
        self._bump("msgs")
        self.db.commit()

    # --- the field: the draft, its attachments, what it costs on the air ---
    def draft(self, create=True):
        r = self.db.execute("SELECT * FROM msgs WHERE box = 'draft' ORDER BY id DESC LIMIT 1").fetchone()
        if r is None and create:
            return self.msg(self.add("draft", subject="", body="", atts=[], notes=[], state="draft"))
        return self._row(r, True) if r else None

    def draft_blob(self, d, field_call=""):
        """The draft as it would go: its blob, from its text and its attachments as they are now"""
        atts = []
        folder = self.folder_of(d["id"])
        for a in d["atts"]:
            with open(os.path.join(folder, a["sent_file"]), "rb") as f:
                atts.append({"name": a["name"], "kind": a["kind"], "data": f.read()})
        return mf.pack({"from": field_call, "to": d["rcpt"], "subject": d["subject"], "date": int(time.time()),
                        "approve": bool(d["approve"]), "text": d["body"], "atts": atts})

    # --- the field: what waits at home, as the last check-in told it ---
    def waiting(self):
        return self.get("waiting", {"list": [], "held": 0, "t": None})

    # --- home: the approved list ---
    def approved(self):
        return [dict(r) for r in self.db.execute("SELECT addr, name, t, how FROM approved ORDER BY addr")]

    def approved_set(self):
        return {r[0] for r in self.db.execute("SELECT addr FROM approved")}

    def approve(self, addr, name="", how="by hand"):
        a = mf.norm_addr(addr)
        self.db.execute("INSERT INTO approved (addr, name, t, how) VALUES (?, ?, ?, ?) ON CONFLICT(addr) DO UPDATE "
                        "SET name = CASE WHEN excluded.name != '' THEN excluded.name ELSE approved.name END",
                        (a, str(name or "")[:60], time.time(), how))
        self._bump("approved")
        self.db.commit()
        return a

    def unapprove(self, addr):
        self.db.execute("DELETE FROM approved WHERE addr = ?", (str(addr).strip().lower(),))
        self._bump("approved")
        self.db.commit()
