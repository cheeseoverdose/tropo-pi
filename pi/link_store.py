# link_store.py - the 70 cm link's messages and files as the Pi keeps them, between the cable's owner
# (tropo_bridge.py, whose radio thread runs tlink.py through radio_tlink.py) and the panel (tropo_pi.py):
# one SQLite file, <data>/link/link.db, that both open. The files sent and received are beside it, in files/.
#
#   msgs    the messages and files, ours and those heard. Ours: "queued" (waiting for the radio), "sending" (its blocks
#           are going: done of bytes acknowledged by the other radio), "delivered" (the other radio acknowledged every
#           block), "sent" (to everyone: on the air once, nobody acknowledges), "failed" (error says why). Heard:
#           "received". img: the file is a picture a browser shows. total: ours as it travels, in bytes (done of them
#           acknowledged). air_ms: ours on the air so far, all its bursts
#   peers   the stations whose headers the radio heard: the fastest level each has, and when
#   cmds    what the panel asks the link to do (stop a message), taken in order by the bridge
#   meta    the settings
#   revs    a counter for each list the panel shows: it reads the list again when its counter moves
#
# Times are Unix seconds. A station is its callsign, with its SSID when it has one.

import json
import os
import sqlite3
import time

import tlink

DEFAULT_DIR = os.environ.get("TROPO_LINK_DIR") or os.path.join(
    os.environ.get("TROPO_PI_DATA") or os.environ.get("TROPO_DATA") or "/var/lib/tropo-pi", "link")
SCHEMA = """
CREATE TABLE IF NOT EXISTS msgs (id INTEGER PRIMARY KEY, t REAL NOT NULL, dir TEXT NOT NULL, peer TEXT NOT NULL,
  kind TEXT NOT NULL, text TEXT, name TEXT, bytes INTEGER DEFAULT 0, file TEXT, state TEXT NOT NULL, error TEXT,
  done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, t_done REAL, read INTEGER NOT NULL DEFAULT 0,
  img INTEGER NOT NULL DEFAULT 0, air_ms INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS msgs_state ON msgs (dir, state);
CREATE TABLE IF NOT EXISTS peers (call TEXT PRIMARY KEY, top INTEGER NOT NULL, level INTEGER NOT NULL, t REAL NOT NULL);
CREATE TABLE IF NOT EXISTS cmds (id INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL, arg TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS revs (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""
DEFAULTS = {
    "on": False,            # the link's data mode on the radio. Off again each time the Pi starts, like packet radio
    "keep": False,          # ... unless this is set: a station left on its own comes back by itself after a power cut
    "to": "",               # the station the page last sent to
}
TEXT_MAX = 600              # a message's bytes of UTF-8: two bursts
FILE_MAX = 10 * 1024        # a file through an FM radio: about 125 s on the air with nothing lost, of the 2 min 30 s
                            # one message may have (tlink.AIR_MAX_S), so a few blocks can go twice
KEEP = 300                  # messages and files kept


def boot_id():
    """This start of the Pi's: the kernel's boot id, new each time it starts (None where there is none)"""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


class Store:
    def __init__(self, folder=DEFAULT_DIR):
        self.folder = folder
        self.files = os.path.join(folder, "files")
        os.makedirs(self.files, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(folder, "link.db"), timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.commit()
        self._off_at_boot()

    def _off_at_boot(self):
        """Off each time the Pi starts, whatever it was left at, unless "keep" is set (a station on its own). A
        restart of the services alone keeps it as it was either way"""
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
        for k in ("on", "keep"):
            if k in new:
                s[k] = bool(new[k])
        if "to" in new:
            s["to"] = tlink.norm_call(new["to"]) if str(new["to"] or "").strip() else ""
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('settings', ?)", (json.dumps(s),))
        self._bump("settings")
        self.db.commit()
        return s

    # --- the panel's commands for the link ---
    def add_cmd(self, kind, arg=None):
        self.db.execute("INSERT INTO cmds (t, kind, arg) VALUES (?, ?, ?)", (time.time(), kind, json.dumps(arg)))
        self.db.commit()

    def take_cmds(self):
        rows = self.db.execute("SELECT id, kind, arg FROM cmds ORDER BY id").fetchall()
        if rows:
            self.db.execute("DELETE FROM cmds WHERE id <= ?", (rows[-1]["id"],))
            self.db.commit()
        return [(r["kind"], json.loads(r["arg"]) if r["arg"] else None) for r in rows]

    # --- messages and files ---
    @staticmethod
    def _row(r):
        return dict(r) if r is not None else None

    def add(self, dir, peer, kind, state, **kw):
        cols = {"t": time.time(), "dir": dir, "peer": peer, "kind": kind, "state": state}
        cols.update(kw)
        cur = self.db.execute("INSERT INTO msgs (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
                              list(cols.values()))
        self._bump("msgs")
        self._prune()
        self.db.commit()
        return cur.lastrowid

    def set(self, mid, **kw):
        if not kw:
            return
        self.db.execute("UPDATE msgs SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in kw), list(kw.values()) + [mid])
        self._bump("msgs")
        self.db.commit()

    def msg(self, mid):
        return self._row(self.db.execute("SELECT * FROM msgs WHERE id = ?", (mid,)).fetchone())

    def list(self, limit=200):
        rows = self.db.execute("SELECT * FROM msgs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in reversed(rows)]

    def next_out(self):
        """The oldest of ours still waiting for the radio"""
        return self._row(self.db.execute(
            "SELECT * FROM msgs WHERE dir = 'out' AND state = 'queued' ORDER BY id LIMIT 1").fetchone())

    def fail_live(self, why):
        """What was going when the radio or the service went: it can't finish"""
        self.db.execute("UPDATE msgs SET state = 'failed', error = ?, t_done = ? WHERE dir = 'out' AND state = 'sending'",
                        (why, time.time()))
        self._bump("msgs")
        self.db.commit()

    def fail_queued(self, why):
        self.db.execute("UPDATE msgs SET state = 'failed', error = ?, t_done = ? WHERE dir = 'out' AND state = 'queued'",
                        (why, time.time()))
        self._bump("msgs")
        self.db.commit()

    def again(self, mid):
        """One of ours that failed, queued again as a new message; its id, or None"""
        m = self.msg(mid)
        if m is None or m["dir"] != "out" or m["state"] != "failed":
            return None
        if m["kind"] == "file" and not (m["file"] and os.path.exists(self.path(m["file"]))):
            return None
        new = self.add("out", m["peer"], m["kind"], "queued", text=m["text"], name=m["name"], bytes=m["bytes"],
                       file=m["file"], img=m["img"])
        self.db.execute("UPDATE msgs SET file = NULL WHERE id = ?", (mid,))      # the file is the new one's now
        self.db.commit()
        return new

    def path(self, name):
        return os.path.join(self.files, os.path.basename(name))

    def save_file(self, name, data):
        """The bytes kept under a name of the store's own; that name"""
        stem = "%d-%s" % (int(time.time() * 1000), tlink.clean_name(name)[-80:])
        with open(self.path(stem), "wb") as f:
            f.write(data)
        return stem

    def delete(self, mid):
        m = self.msg(mid)
        if m is None:
            return False
        if m["dir"] == "out" and m["state"] in ("queued", "sending"):
            self.add_cmd("stop", mid)
        self.db.execute("DELETE FROM msgs WHERE id = ?", (mid,))
        self._drop_file(m["file"])
        self._bump("msgs")
        self.db.commit()
        return True

    def clear(self):
        """Everything but what is still going"""
        rows = self.db.execute("SELECT id, file FROM msgs WHERE NOT (dir = 'out' AND state IN ('queued', 'sending'))").fetchall()
        self.db.execute("DELETE FROM msgs WHERE NOT (dir = 'out' AND state IN ('queued', 'sending'))")
        for r in rows:
            self._drop_file(r["file"])      # after the rows have gone: a file is kept while a message still has it
        self._bump("msgs")
        self.db.commit()

    def _drop_file(self, name):
        if name and not self.db.execute("SELECT 1 FROM msgs WHERE file = ? LIMIT 1", (name,)).fetchone():
            try:
                os.remove(self.path(name))
            except OSError:
                pass

    def _prune(self):
        rows = self.db.execute("SELECT id, file FROM msgs WHERE NOT (dir = 'out' AND state IN ('queued', 'sending')) "
                               "ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP,)).fetchall()
        for r in rows:
            self.db.execute("DELETE FROM msgs WHERE id = ?", (r["id"],))
            self._drop_file(r["file"])

    def unread(self):
        return self.db.execute("SELECT COUNT(*) FROM msgs WHERE dir = 'in' AND read = 0").fetchone()[0]

    def mark_read(self):
        if self.unread():
            self.db.execute("UPDATE msgs SET read = 1 WHERE dir = 'in' AND read = 0")
            self._bump("msgs")
            self.db.commit()

    # --- the stations heard ---
    def set_peers(self, peers):
        """The link's list as it is now ([{"call", "top", "level", "age"}]): kept with when each was last heard"""
        now = time.time()
        for p in peers:
            self.db.execute("INSERT OR REPLACE INTO peers (call, top, level, t) VALUES (?, ?, ?, ?)",
                            (p["call"], p["top"], p["level"], now - p["age"]))
        self.db.execute("DELETE FROM peers WHERE t < ?", (now - 7 * 86400,))
        self._bump("peers")
        self.db.commit()

    def peers(self, max_age_s=86400.0):
        now = time.time()
        return [{"call": r["call"], "top": r["top"], "level": r["level"], "t": r["t"], "name": tlink.level_name(r["top"])}
                for r in self.db.execute("SELECT * FROM peers WHERE t >= ? ORDER BY t DESC", (now - max_age_s,))]
