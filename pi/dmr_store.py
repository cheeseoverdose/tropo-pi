# dmr_store.py - DMR data as the Pi keeps it, between the cable's owner (kestrel_serial_bridge.py, whose radio thread
# runs dmr_link.py through radio_dgram.py) and the phone panel (tramper_pi.py): one SQLite file,
# /var/lib/tramper-pi/dmr/dmr.db, that both open. The files sent and received are beside it, in files/.
#
#   msgs   the messages and files, ours and those heard. Ours: "queued" (waiting for the radio), "sending" (its
#          pieces are going: done of pieces acknowledged by the other radio), "acked" (the other radio acknowledged
#          every piece; rcpt says whether the other Pi's receipt came: none yet, 1 it came, 0 it didn't in time),
#          "received" (the other Pi's receipt: it has it, checked), "failed" (error says why). Heard: "receiving"
#          (a file's pieces coming), "received", "failed"
#   cmds   what the panel asks the link to do (a test, stop it), taken in order by the bridge
#   meta   the settings, the test under way or the last one, the next message number
#   revs   a counter for each list the panel shows: it reads the list again when its counter moves
#
# Times are Unix seconds. A station is its radio's DMR ID; its callsign is kept as it was heard.

import json
import os
import re
import sqlite3
import time

DEFAULT_DIR = os.environ.get("TRAMPER_DMR_DIR") or os.path.join(
    os.environ.get("TRAMPER_PI_DATA") or os.environ.get("TRAMPER_DATA") or "/var/lib/tramper-pi", "dmr")
SCHEMA = """
CREATE TABLE IF NOT EXISTS msgs (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, peer INTEGER NOT NULL,
  call TEXT, kind TEXT NOT NULL, text TEXT, name TEXT, bytes INTEGER DEFAULT 0, orig INTEGER DEFAULT 0, file TEXT,
  ftype TEXT, w INTEGER, h INTEGER, num INTEGER, crc INTEGER, state TEXT NOT NULL, error TEXT, pieces INTEGER DEFAULT 1,
  done INTEGER DEFAULT 0, t_sent REAL, t_ack REAL, t_rcpt REAL, rcpt INTEGER, air_ms INTEGER DEFAULT 0,
  read INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS msgs_state ON msgs (dir, state);
CREATE TABLE IF NOT EXISTS cmds (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL, arg TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS revs (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""
DEFAULTS = {
    "on": False,            # data mode on the radio. Off again each time the Pi starts (_off_at_boot), like packet
    "keep": False,          # ... unless this is set: a station left on its own comes back by itself after a power cut
    "peer_id": 0,           # your other station: its radio's DMR ID (0: not set)
    "peer_name": "",        # what you call it ("Home")
}
ID_MAX = 16776415           # a radio's own DMR ID at most
KEEP = 300                  # messages and files kept: the oldest go
FIELDS = ("peer", "call", "kind", "text", "name", "bytes", "orig", "file", "ftype", "w", "h", "num", "crc", "state",
          "error", "pieces", "done", "t_sent", "t_ack", "t_rcpt", "rcpt", "air_ms", "read")
LIVE = ("queued", "sending")    # ours still to go: a start of the bridge finds none left from the one before


def boot_id():
    """This start of the Pi's: the kernel's boot id, new each time it starts (None where there is none)"""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


def norm_id(value, what="A DMR ID"):
    """A radio's DMR ID as a number; ValueError saying what's wrong"""
    text = re.sub(r"[\s]", "", str(value if value is not None else ""))
    if not text.isdigit():
        raise ValueError("%s is a number, like 5300123" % what)
    n = int(text)
    if not 1 <= n <= ID_MAX:
        raise ValueError("%s is 1 to %d" % (what, ID_MAX))
    return n


class Store:
    def __init__(self, folder=DEFAULT_DIR):
        self.folder = folder
        self.files = os.path.join(folder, "files")
        os.makedirs(self.files, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(folder, "dmr.db"), timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.commit()
        self._off_at_boot()

    def _off_at_boot(self):
        """Data mode starts off each time the Pi starts, whatever it was left at: the Pi answers a station (its
        receipts) only once you have turned it on. With "keep" set it stays as it was left, for a station on its own
        (it comes back by itself after a power cut). A restart of the services alone keeps it as it was either way"""
        boot = boot_id()
        if boot is None or self.get("boot") == boot:
            return
        st = self.settings()
        if st["on"] and not st["keep"]:
            self.set_settings({"on": False})
        self.put("boot", boot)

    def close(self):
        self.db.close()

    # --- meta and the panel's counters ---
    def get(self, key, default=None):
        row = self.db.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value, bump=None):
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (key, json.dumps(value)))
        if bump:
            self._bump(bump)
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
        if "on" in new:
            s["on"] = bool(new["on"])
        if "keep" in new:
            s["keep"] = bool(new["keep"])
        if "peer_id" in new:
            s["peer_id"] = norm_id(new["peer_id"], "Your other station's DMR ID") if str(new["peer_id"] or "").strip(
                ) not in ("", "0") else 0
        if "peer_name" in new:
            s["peer_name"] = " ".join(str(new["peer_name"] or "").split())[:24]
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('settings', ?)", (json.dumps(s),))
        self._bump("settings")
        self.db.commit()
        return s

    def next_num(self):
        """The next message's number, 1 to 65535 in turn: with our DMR ID it names one message or file of ours"""
        n = int(self.get("num", 0)) % 65535 + 1
        self.put("num", n)
        return n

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

    # --- the messages and files ---
    @staticmethod
    def _row(r):
        if r is None:
            return None
        m = {k: r[k] for k in ("id", "t", "dir") + FIELDS}
        m["read"] = bool(r["read"])
        return m

    def add(self, dir, peer, kind, state, **kw):
        cols = {"t": kw.pop("t", None) or time.time(), "dir": dir, "peer": int(peer), "kind": kind, "state": state}
        cols.update({k: v for k, v in kw.items() if k in FIELDS})
        cur = self.db.execute("INSERT INTO msgs (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
                              list(cols.values()))
        self._bump("msgs")
        self.db.commit()
        self._prune()
        return cur.lastrowid

    def set(self, mid, **kw):
        kw = {k: v for k, v in kw.items() if k in FIELDS}
        if not kw:
            return
        self.db.execute("UPDATE msgs SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in kw),
                        list(kw.values()) + [mid])
        self._bump("msgs")
        self.db.commit()

    def msg(self, mid):
        return self._row(self.db.execute("SELECT * FROM msgs WHERE id = ?", (mid,)).fetchone())

    def list(self, limit=200):
        """The newest messages and files, oldest first (a conversation reads down the page)"""
        rows = self.db.execute("SELECT * FROM msgs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in reversed(rows)]

    def next_out(self):
        """Ours waiting for the radio, the oldest"""
        return self._row(self.db.execute(
            "SELECT * FROM msgs WHERE dir = 'out' AND state = 'queued' ORDER BY id LIMIT 1").fetchone())

    def find_out(self, peer, num):
        """Ours to that station with that number, still waiting for its receipt (the newest)"""
        return self._row(self.db.execute(
            "SELECT * FROM msgs WHERE dir = 'out' AND peer = ? AND num = ? AND state IN ('sending', 'acked') "
            "ORDER BY id DESC LIMIT 1", (int(peer), int(num))).fetchone())

    def find_in(self, peer, num, since):
        """One heard from that station with that number since then: the same one again (its receipt was lost)"""
        return self._row(self.db.execute(
            "SELECT * FROM msgs WHERE dir = 'in' AND peer = ? AND num = ? AND t >= ? ORDER BY id DESC LIMIT 1",
            (int(peer), int(num), since)).fetchone())

    def fail_live(self, why):
        """Ours that were going when the bridge stopped: they aren't any more"""
        n = self.db.execute("UPDATE msgs SET state = 'failed', error = ? WHERE dir = 'out' AND state = 'sending'",
                            (why,)).rowcount
        n += self.db.execute("UPDATE msgs SET state = 'failed', error = ? WHERE dir = 'in' AND state = 'receiving'",
                             ("It stopped coming",)).rowcount
        if n:
            self._bump("msgs")
        self.db.commit()
        return n

    def fail_queued(self, why):
        """Ours still waiting for the radio when data mode was turned off: they don't go later by themselves"""
        if self.db.execute("UPDATE msgs SET state = 'failed', error = ? WHERE dir = 'out' AND state = 'queued'",
                           (why,)).rowcount:
            self._bump("msgs")
        self.db.commit()

    def again(self, mid):
        """One of ours that failed (or whose receipt never came), queued again as a new one. Its id, or ValueError"""
        m = self.msg(mid)
        if m is None or m["dir"] != "out":
            raise ValueError("That one has gone")
        if m["state"] in LIVE:
            raise ValueError("It is still going")
        if m["kind"] == "file" and not (m["file"] and os.path.exists(self.path(m["file"]))):
            raise ValueError("Its file has gone: send it again from your phone")
        new = self.add("out", m["peer"], m["kind"], "queued", text=m["text"], name=m["name"], bytes=m["bytes"],
                       orig=m["orig"], file=m["file"], ftype=m["ftype"], w=m["w"], h=m["h"], pieces=m["pieces"])
        self.db.execute("DELETE FROM msgs WHERE id = ?", (mid,))    # its file is the new one's now
        self._bump("msgs")
        self.db.commit()
        return new

    def path(self, name):
        return os.path.join(self.files, os.path.basename(str(name)))

    def save_file(self, name, data):
        """A file's bytes into files/, under a name of its own there. The name it got"""
        stem = re.sub(r"[^A-Za-z0-9._-]", "_", str(name))[-60:] or "file"
        fn = "%d-%s" % (int(time.time() * 1000), stem)
        with open(self.path(fn), "wb") as f:
            f.write(data)
        return fn

    def delete(self, mid):
        m = self.msg(mid)
        if m is None:
            return
        if m["dir"] == "out" and m["state"] == "sending":
            raise ValueError("It is going now: wait for it, or turn DMR data off to stop it")
        self._drop_file(m["file"])
        self.db.execute("DELETE FROM msgs WHERE id = ?", (mid,))
        self._bump("msgs")
        self.db.commit()

    def clear(self):
        """Everything but what is going or coming now"""
        for r in self.db.execute("SELECT file FROM msgs WHERE state NOT IN ('sending', 'receiving', 'queued')"):
            self._drop_file(r["file"])
        self.db.execute("DELETE FROM msgs WHERE state NOT IN ('sending', 'receiving', 'queued')")
        self._bump("msgs")
        self.db.commit()

    def _drop_file(self, name):
        if name:
            try:
                os.remove(self.path(name))
            except OSError:
                pass

    def _prune(self):
        old = self.db.execute("SELECT id, file FROM msgs WHERE state NOT IN ('sending', 'receiving', 'queued') "
                              "ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP,)).fetchall()
        for r in old:
            self._drop_file(r["file"])
            self.db.execute("DELETE FROM msgs WHERE id = ?", (r["id"],))
        if old:
            self.db.commit()

    def unread(self):
        return self.db.execute("SELECT COUNT(*) FROM msgs WHERE dir = 'in' AND read = 0 AND state = 'received'"
                               ).fetchone()[0]

    def mark_read(self):
        if self.db.execute("UPDATE msgs SET read = 1 WHERE dir = 'in' AND read = 0").rowcount:
            self._bump("msgs")
        self.db.commit()
