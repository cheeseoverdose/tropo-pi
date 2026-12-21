# ball_copy.py - the Pi's own copy of the radio's ballistic calculator, so the phone's Ballistics pages work while the
# radio is away. The copy is the calculator's records as the radio stores them (its profile and its 8 saved profiles),
# worked out by the radio's own calculator built for the Pi: the firmware release's ball-engine (docs/spec/ballistics.md
# 7.6, in its pi-tools archive), the build on the radio first.
#
# While the radio answers on the cable, the copy follows it (take). While it's away, the settings page's changes, the
# saved profiles' operations, the Sight's and the rangefinder's aims and the chronograph's velocity go into the copy at
# once (apply) and wait in order for the radio. When it answers again, the cable's owner sends them before anything
# else (plan, sent): the phone's changes win over the radio's to the same values; a saved profile is found by the name
# it had, and one renamed or deleted on the radio meanwhile is left alone, with a note.
#
#   /var/lib/tramper-pi/ballistics/copy.json      the records, the state worked out from them, a counter
#   /var/lib/tramper-pi/ballistics/waiting.json   the changes made while the radio was away, and the last send's notes

import fcntl
import json
import os
import platform
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aim  # noqa: E402
import ball_profile  # noqa: E402

DIR = os.path.join(os.environ.get("TRAMPER_PI_DATA") or os.environ.get("TRAMPER_DATA") or "/var/lib/tramper-pi",
                   "ballistics")
ENGINE_ENV = "BALL_ENGINE"          # the engine to run instead of a release's (the tests: a firmware checkout's)
STATUS = os.environ.get("KESTREL_STATUS", "/run/kestrel-bridge/status.json")
RUN_S = 30.0                        # an engine's run at most
WX_FRESH_S = 90                     # the DROP's reading this recent goes in the solution (the bridge reads it every 15 s)
FRESH_S = 60                        # the copy's solution worked out again this often while the page asks, for the weather
NOTES_S = 3600                      # what the last send to the radio left out, shown this long
SLOTS = ball_profile.BOOK_SLOTS


class EngineError(Exception):
    pass


# --- The engine ------------------------------------------------------------------------------------------------------

def arch():
    """The engine's build for this machine: armhf (any Pi's 32-bit system), aarch64 (64-bit), or None"""
    m = platform.machine().lower()
    if m in ("aarch64", "arm64"):
        return "aarch64"
    if m.startswith("arm"):
        return "armhf"
    return None


def release_dirs():
    """The firmware builds the Pi keeps, the one on the radio first (fw_store.py)"""
    try:
        import fw_store
        rels = fw_store.releases()
        mine = fw_store.by_git(fw_store.radio_git())
    except Exception:           # no builds yet, or the firmware folder unreadable
        return []
    return ([mine["path"]] if mine else []) + [r["path"] for r in rels if not mine or r["path"] != mine["path"]]


def engine(dirs=None):
    """The engine to run: $BALL_ENGINE, else the first build's (the radio's first) for this machine; None without one"""
    path = os.environ.get(ENGINE_ENV)
    if path:
        return path if os.access(path, os.X_OK) else None
    a = arch()
    if a is None:
        return None
    for d in release_dirs() if dirs is None else dirs:
        path = os.path.join(d, "tools", "tools", "ball-engine-" + a)
        if os.path.isfile(path):
            if not os.access(path, os.X_OK):
                try:
                    os.chmod(path, 0o755)
                except OSError:
                    continue
            return path
    return None


def weather_now(status=None):
    """The Kestrel DROP's reading as the radio would take it from the bridge's sentence (tenths, cut, not rounded, as
    its parser does), when fresh: (temp_c10, rh10, press_hpa10), each None when the DROP hasn't it; else None"""
    if status is None:
        try:
            with open(STATUS) as f:
                status = json.load(f)
        except (OSError, ValueError):
            return None
    r = (status or {}).get("reading") or {}
    if not r or time.time() - (r.get("time") or 0) > WX_FRESH_S:
        return None

    def tenths(v, per):
        if v is None:
            return None
        n = int(round(v * per))         # as the bridge sends it: hundredths of a degree and a percent, 0.1 hPa
        return int(n / (per // 10)) if per > 10 else n
    out = (tenths(r.get("temp_c"), 100), tenths(r.get("rh"), 100), tenths(r.get("press_hpa"), 10))
    return out if any(v is not None for v in out) else None


def run(engine_path, record, book, sentences=(), weather=None):
    """One run of the engine: the records (hex, "" none) and the sentences in, its answer out (record, book, said,
    state, rows). EngineError when it can't"""
    lines = []
    if record:
        lines.append("record " + record)
    for n, rec in enumerate(book or []):
        if rec:
            lines.append("book %d %s" % (n + 1, rec))
    if weather:
        lines.append("weather " + " ".join("-" if v is None else str(int(v)) for v in weather))
    lines += [s.strip() for s in sentences]
    try:
        p = subprocess.run([engine_path], input=("\n".join(lines) + "\n").encode("latin-1"), capture_output=True,
                           timeout=RUN_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EngineError("The calculator didn't run on the Pi: %s" % e)
    if p.returncode != 0:
        raise EngineError("The calculator didn't run on the Pi: %s" %
                          (p.stderr.decode("latin-1", "replace").strip() or "exit %d" % p.returncode))
    try:
        out = json.loads(p.stdout)
    except ValueError:
        raise EngineError("The calculator on the Pi said something unreadable")
    out["book"] = [b or "" for b in out.get("book") or [""] * SLOTS]
    return out


# --- The files -------------------------------------------------------------------------------------------------------

class _Locked:
    def __init__(self):
        os.makedirs(DIR, exist_ok=True)
        self.f = open(os.path.join(DIR, ".copy.lock"), "w")

    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _read(name, default):
    try:
        with open(os.path.join(DIR, name)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else default
    except (OSError, ValueError):
        return default


def _write(name, d):
    os.makedirs(DIR, exist_ok=True)
    path = os.path.join(DIR, name)
    with open(path + ".part", "w") as f:
        json.dump(d, f)
    os.replace(path + ".part", path)


def load():
    """The copy: {record, book, radio, taken, has, rev, state, rows, worked, by, wx}; record None before the radio was
    first read"""
    c = _read("copy.json", {})
    c.setdefault("record", None)
    book = c.get("book")
    c["book"] = [b or "" for b in book][:SLOTS] + [""] * (SLOTS - len(book)) if isinstance(book, list) else [""] * SLOTS
    c.setdefault("rev", 0)
    return c


def waiting():
    """{changes: [what waits for the radio, oldest first], next, notes}"""
    w = _read("waiting.json", {})
    if not isinstance(w.get("changes"), list):
        w["changes"] = []
    w.setdefault("next", 1)
    return w


def notes():
    """What the last send to the radio left out ({t, sent, left: [texts]}), while it's recent; else None"""
    n = waiting().get("notes")
    return n if n and time.time() - n.get("t", 0) < NOTES_S else None


def names(book):
    """The saved profiles' names, slot by slot (None for none)"""
    out = []
    for rec in book:
        got = ball_profile.decode_book(bytes.fromhex(rec)) if rec else None
        out.append(got["name"] if got else None)
    return out


def record_of(values, version):
    """The profile's record as the radio stores it, from its values as BALL gives them"""
    return (bytes([version, len(values)]) + struct.pack("<%dh" % len(values), *values)).hex()


# --- From the radio --------------------------------------------------------------------------------------------------

def take(radio, record=None, book=None, state=None, rows=None, has=None):
    """The radio's records into the copy (record hex; book: 8 hex or None), and its state as it works it out (rows its
    chart's, as decode_rows gives them), while it answers on the cable; has: what its firmware takes from the Pi
    ({sets, book}: settings, saved profiles), so the copy takes no more than it will. Not while changes made without it
    wait: it gets them first. True when the copy changed"""
    with _Locked():
        if waiting()["changes"]:
            return False
        c = load()
        changed = False
        if has is not None and has != c.get("has"):
            c["has"], changed = dict(has), True
        if record is not None and record != c["record"]:
            c["record"], changed = record, True
        if book is not None:
            book = [b or "" for b in book]
            if book != c["book"]:
                c["book"], changed = book, True
        if state is not None and state.get("values") is not None:
            c["state"] = {k: state.get(k) for k in ("serial", "flags", "unit", "count", "values", "main", "effect",
                                                    "sensor")}
            if rows is not None:
                c["rows"] = rows.get("rows") if isinstance(rows, dict) else rows
            c.update(worked=time.time(), by="radio")
        if changed:
            c["rev"] += 1
        if changed or state is not None:
            c.update(radio=radio, taken=time.time())
            _write("copy.json", c)
        return changed


# --- Without the radio -----------------------------------------------------------------------------------------------

def _sentence(seq, ch):
    if ch["kind"] == "set":
        return ball_profile.sentence(seq, ch["index"], ch["value"])
    if ch["kind"] == "op":
        return ball_profile.op_sentence(seq, ch["op"], ch["slot"], ch.get("name") or "")
    return aim.sentence(seq, ch.get("source") or "P", ch.get("bearing"), ch.get("ref") or "T", ch.get("incline"),
                        ch.get("range"))


def _values(record):
    rec = bytes.fromhex(record or "")
    return list(struct.unpack_from("<%dh" % rec[1], rec, 2)) if len(rec) >= 2 and len(rec) >= 2 + 2 * rec[1] else None


def apply(changes, engine_path=None, weather=None):
    """Changes made while the radio is away, into the copy and worked out, and kept in order for the radio:
    {kind: set, index, value}, {kind: op, op: S L R D, slot (0: a new one), name}, {kind: aim, source, bearing, ref,
    incline, range}. Settings go in one run, an operation or an aim in a run of its own (what waits for an aim is the
    values it changed, as settings: the radio gets what the copy made of it). Returns what the calculator said, a text
    for each change ("" when it took none). EngineError without the engine, ValueError before the radio was read"""
    engine_path = engine_path or engine()
    if engine_path is None:
        raise EngineError("The Pi hasn't the calculator yet: it comes with the newest firmware build (More > Firmware)")
    said = []
    with _Locked():
        c = load()
        if c["record"] is None:
            raise ValueError("The Pi hasn't read the radio's calculator yet: put the radio on the cable once")
        w = waiting()
        runs, run_ = [], []
        for ch in changes:
            if ch["kind"] == "set":
                run_.append(ch)
                continue
            if run_:
                runs.append(run_)
                run_ = []
            runs.append([ch])
        if run_:
            runs.append(run_)
        for group in runs:
            before = c["record"]
            before_names = names(c["book"])
            out = run(engine_path, c["record"], c["book"], [_sentence(n + 1, ch) for n, ch in enumerate(group)],
                      weather)
            said += out["said"]
            for ch, s in zip(group, out["said"]):
                if not s:
                    continue            # dropped: not one the radio would take
                if ch["kind"] == "set":
                    w["changes"].append({"kind": "set", "index": ch["index"], "value": ch["value"]})
                elif ch["kind"] == "op":
                    slot = ch["slot"]
                    entry = {"kind": "op", "op": ch["op"], "slot": slot, "name": ch.get("name") or "",
                             "target": before_names[slot - 1] if 1 <= slot <= SLOTS else None}
                    w["changes"].append(entry)
                else:
                    old, new = _values(before), _values(out["record"])
                    for i, v in enumerate(new or []):
                        if old is None or i >= len(old) or old[i] != v:
                            w["changes"].append({"kind": "set", "index": i, "value": v})
            c["record"] = out["record"] or c["record"]
            c["book"] = out["book"]
            c["state"], c["rows"] = out["state"], out["rows"]
            c.update(worked=time.time(), by="engine", wx=list(weather) if weather else None)
        for e in w["changes"]:
            if "id" not in e:
                e["id"], e["t"] = w["next"], time.time()
                w["next"] += 1
        c["rev"] += 1
        _write("copy.json", c)
        _write("waiting.json", w)
    return said


def fresh(engine_path=None, weather=None):
    """The copy's solution, worked out again when the weather changed or a minute went by since (or it was the
    radio's): the copy; unchanged without the engine"""
    c = load()
    wx = list(weather) if weather else None
    if c["record"] is None or (c.get("by") == "engine" and c.get("wx") == wx and
                               time.time() - c.get("worked", 0) < FRESH_S):
        return c
    engine_path = engine_path or engine()
    if engine_path is None:
        return c
    with _Locked():
        c = load()
        if c["record"] is None:
            return c
        out = run(engine_path, c["record"], c["book"], (), weather)
        c["state"], c["rows"] = out["state"], out["rows"]
        c.update(worked=time.time(), by="engine", wx=wx)
        _write("copy.json", c)
    return c


# --- To the radio when it answers again ------------------------------------------------------------------------------

def plan(changes, radio_names):
    """What waits, as the radio should get it now, its saved profiles' names (slot by slot, None for none) as they are:
    ([entries for ball_profile.line_of, without their sequence numbers], [notes], [the ids of every change done with
    by it]). An operation goes to the slot the radio has under the name the profile had in the copy; one the radio has
    no longer, or a new profile with all 8 in use, is left out with a note"""
    names_ = list(radio_names)[:SLOTS] + [None] * (SLOTS - len(radio_names))
    out, left, ids = [], [], []
    for ch in changes:
        ids.append(ch.get("id"))
        if ch["kind"] == "set":
            out.append({"index": ch["index"], "value": ch["value"]})
            continue
        op, name, target = ch["op"], ch.get("name") or "", ch.get("target")
        if op == "S" and ch["slot"] == 0:
            if None not in names_:
                left.append("%s wasn't saved: the radio has %d profiles already" % (name, SLOTS))
                continue
            names_[names_.index(None)] = name
            out.append({"op": "S", "slot": 0, "name": name})
            continue
        slot = names_.index(target) + 1 if target is not None and target in names_ else None
        if slot is None:
            left.append({"S": "Changes to %s weren't saved", "L": "%s wasn't loaded", "R": "%s wasn't renamed",
                         "D": "%s wasn't deleted"}[op] % (target or "a profile") +
                        ": the radio has no profile by that name now")
            continue
        if op == "S" and name:
            names_[slot - 1] = name
        elif op == "R":
            names_[slot - 1] = name
        elif op == "D":
            names_[slot - 1] = None
        out.append({"op": op, "slot": slot, "name": name if op in ("S", "R") else ""})
    return out, left, ids


def sent(ids, count, left):
    """The changes the radio was sent (count of them) or left out (left: the notes), by id, no longer wait; noted
    for the page"""
    with _Locked():
        w = waiting()
        done = set(ids)
        w["changes"] = [ch for ch in w["changes"] if ch.get("id") not in done]
        w["notes"] = {"t": time.time(), "sent": count, "left": list(left)}
        _write("waiting.json", w)
