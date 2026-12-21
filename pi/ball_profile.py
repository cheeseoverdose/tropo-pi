# ball_profile.py - the radio's ballistic calculator's profile for the Pi's settings page (More > Ballistics >
# Settings): what each value is (the profile described, docs/spec/ballistics.md 4.1 in Tramper Nav Basic: the JSON its
# release carries in the pi-tools archive, from the radio's own tables; ballistics_profile.json beside this file is a
# copy for a Pi with no build yet), the record the radio keeps (codeplug settings key 0x000A, read with the debug
# link's CPKV GET) decoded, a change checked as the radio's row or picker would take it, and the sentence that carries
# it to the radio (7.4):
#
#   $PTNBS,<sequence>,<index>,<value>*hh                        $PTNBS,41823,7,200*4E   the zero range, 200 m
#
# The panel (tramper_pi.py) queues changes in the spool; the cable's owner (radio_link.py) sends each three times (the
# radio takes it once), with BALL_SET in the radio's features, then reads the profile back. With BALL_LIVE it reads
# the calculator as it is now with the debug link's BALL (Tramper Nav Basic's docs/spec/debuglink.md 3.36): the values,
# the solution and Coriolis's effect as the radio shows them, the weather sensor's reading and the dope chart's rows,
# twice a second while the settings page is open; decode_state and decode_rows read its replies.
#
# The saved profiles (docs/spec/ballistics.md 4.2, BALL_BOOK in the radio's features): 8 named copies of the firearm,
# the scope and the dope chart's ranges, a codeplug settings record each (key 0x0B00 + slot - 1, read with CPKV GET:
# decode_book). The panel queues an operation in the same spool, under the same sequence numbers as the settings, so
# the radio does them in the order they were asked; the cable's owner sends it as
#
#   $PTNBP,<sequence>,<S|L|R|D>,<slot>,<name>*hh                $PTNBP,41824,S,0,Tikka 308*47   saved as new
#
# and reads the profiles again whenever BALL's book moves (a write of the codeplug's settings landed).

import fcntl
import json
import os
import struct
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FALLBACK = os.path.join(HERE, "ballistics_profile.json")
SPOOL = os.environ.get("BALL_SPOOL", "/run/kestrel-bridge/ballistics")
KEY = 0x000A                    # the codeplug settings key of the profile
FEATURE = "BALL_SET"            # in the radio's VERSION features when its firmware takes settings
LIVE = "BALL_LIVE"              # ... and when it gives the calculator as it is now (the debug link's BALL)
CMD, OP_STATE, OP_ROWS = 0x2E, 1, 2
WANT_DOPE, WANT_EFFECT = 0x01, 0x02
LOADED, SOLVED, EFFECT, DOPE, CAPPED = 0x01, 0x02, 0x04, 0x08, 0x10
SENDS = 3
WAIT_S = 30                     # changes wait this long for the radio on the cable, then they are dropped
BOOK_FEATURE = "BALL_BOOK"      # in the radio's VERSION features when its firmware keeps saved profiles
BOOK_KEY = 0x0B00               # slot n's record: BOOK_KEY + n - 1
BOOK_SLOTS = 8
NAME_MAX = 16
NAME_REFUSED = "$*,!\\^~"        # what a sentence can't carry in a name
OPS = {"save": "S", "load": "L", "rename": "R", "delete": "D"}
WATCH_S = 20                    # the settings page is open while it asked this recently: the profile read often


def checksum(body):
    c = 0
    for ch in body.encode("ascii"):
        c ^= ch
    return "%02X" % c


def sentence(seq, index, value):
    """The radio's sentence for one change, CR LF ended"""
    if not 0 <= int(index) <= 255:
        raise ValueError("No such setting")
    if not -32768 <= int(value) <= 32767:
        raise ValueError("Out of range")
    body = "PTNBS,%d,%d,%d" % (int(seq) % 100000, int(index), int(value))
    return "$%s*%s\r\n" % (body, checksum(body))


def op_sentence(seq, op, slot, name=""):
    """The radio's sentence for an operation on a saved profile, CR LF ended: op S, L, R or D, slot 1-8 (0: S into the
    first free one), the name (checked: check_name)"""
    if op not in "SLRD" or len(op) != 1:
        raise ValueError("No such operation")
    if not 0 <= int(slot) <= BOOK_SLOTS or (int(slot) == 0 and op != "S"):
        raise ValueError("No such profile")
    body = "PTNBP,%d,%s,%d,%s" % (int(seq) % 100000, op, int(slot), name)
    return "$%s*%s\r\n" % (body, checksum(body))


def check_name(name):
    """A profile's name as the radio takes it: spaces at either end gone, 1-16 printable characters, none a sentence
    can't carry. ValueError with what's wrong"""
    if not isinstance(name, str):
        raise ValueError("A name is text")
    name = name.strip()
    if not name:
        raise ValueError("Give the profile a name")
    if len(name) > NAME_MAX:
        raise ValueError("A name of %d characters at most" % NAME_MAX)
    bad = sorted({c for c in name if not " " <= c <= "~" or c in NAME_REFUSED})
    if bad:
        raise ValueError("A name can't have %s in it" % " ".join(bad))
    return name


def decode_book(rec):
    """A saved profile's record: {name, values: {index: value}}, or None when it isn't one (version 1, the name's
    length and the name, the count, then each value's index and the value, int16 little endian)"""
    if rec is None or len(rec) < 3 or rec[0] != 1 or not 1 <= rec[1] <= NAME_MAX or 2 + rec[1] >= len(rec):
        return None
    n = rec[1]
    at = 2 + n
    count = rec[at]
    at += 1
    values = {}
    for _ in range(count):
        if at + 3 > len(rec):
            break
        index, value = struct.unpack_from("<Bh", rec, at)
        values[index] = value
        at += 3
    return {"name": rec[2:2 + n].decode("latin-1"), "values": values}


# --- What each value is ---------------------------------------------------------------------------------------------

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("values") else None
    except (OSError, ValueError):
        return None


def description(release_dirs=()):
    """(the profile described, where from): the first of the builds' (the radio's own build first) that has it, else
    the copy beside this file"""
    for path in release_dirs:
        d = _read(os.path.join(path, "tools", "tools", "ballistics-profile.json"))
        if d is not None:
            return d, os.path.basename(path.rstrip("/"))
    return _read(FALLBACK), "copy"


def decode(rec):
    """The record's bytes as {version, values}: version, count, then int16 values, little endian. None when it isn't
    one"""
    if rec is None or len(rec) < 2:
        return None
    version, count = rec[0], rec[1]
    have = (len(rec) - 2) // 2
    values = [struct.unpack_from("<h", rec, 2 + 2 * i)[0] for i in range(min(count, have))]
    return {"version": version, "values": values}


def values_of(desc, rec):
    """Every described value as the radio has it: the record's, a default for one it doesn't hold (a shorter or no
    record: the radio's defaults)"""
    got = decode(rec) or {"values": []}
    out = []
    for v in desc["values"]:
        i = v["index"]
        out.append(got["values"][i] if i < len(got["values"]) else v["def"])
    return out


def by_key(desc, key):
    for v in desc["values"]:
        if v["key"] == key:
            return v
    raise ValueError("No such setting: %s" % key)


def check(desc, values, key, value):
    """A change as the radio's row or picker takes it: (index, value as stored). ValueError when it wouldn't be:
    a number outside its range, a choice it hasn't, a calibre the firearm can't have, a load of another calibre"""
    v = by_key(desc, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ValueError("%s: not a number" % v["label"])
    if value != int(value):
        raise ValueError("%s: a whole number as stored" % v["label"])
    value = int(value)
    if v["kind"] in ("num", "enum"):
        if not v["lo"] <= value <= v["hi"]:
            raise ValueError("%s: out of range" % v["label"])
        return v["index"], value
    current = dict(zip((x["key"] for x in desc["values"]), values))
    if v["picker"] == "gun":
        if value not in [g["value"] for g in desc["guns"]]:
            raise ValueError("No such firearm")
    elif v["picker"] == "cal":
        cals = {c["value"]: c for c in desc["calibres"]}
        if value not in cals or current.get("gun") not in cals[value]["guns"]:
            raise ValueError("That calibre isn't one for this firearm")
    elif v["picker"] == "load":
        if value != -1:
            loads = {lo["value"]: lo for lo in desc["loads"]}
            if value not in loads or loads[value]["cal"] != current.get("cal"):
                raise ValueError("That load isn't one of this calibre's")
    else:
        raise ValueError("%s can't be set from here" % v["label"])
    return v["index"], value


# --- The spool: changes from the panel to the cable's owner ----------------------------------------------------------

class _Locked:
    def __init__(self, spool):
        os.makedirs(spool, exist_ok=True)
        self.f = open(os.path.join(spool, ".lock"), "w")

    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _ops_path(spool):
    return os.path.join(spool, "ops.json")


def _load(spool):
    try:
        with open(_ops_path(spool)) as f:
            ops = json.load(f)
        return ops if isinstance(ops, list) else []
    except (OSError, ValueError):
        return []


_last = [None]


def _queue(entries, spool):
    """Entries for the radio queued in order, each under a new sequence number (the settings' and the profiles' one
    count, so the radio does them as asked): their numbers"""
    seqs = []
    with _Locked(spool):
        ops = _load(spool)
        for e in entries:
            seq = int(time.time() * 10) % 100000
            if _last[0] is not None and seq <= _last[0] and _last[0] - seq < 1000:
                seq = (_last[0] + 1) % 100000   # one new number each, however soon
            _last[0] = seq
            ops.append(dict(e, seq=seq, t=time.time()))
            seqs.append(seq)
        tmp = _ops_path(spool) + ".part"
        with open(tmp, "w") as f:
            json.dump(ops, f)
        os.replace(tmp, _ops_path(spool))
    return seqs


def put(changes, spool=None):
    """Queue changes [(index, value)] for the radio: their sequence numbers"""
    return _queue([{"index": int(index), "value": int(value)} for index, value in changes], spool or SPOOL)


def op_entry(op, slot, name=""):
    """An operation on a saved profile (op: save, load, rename, delete; slot 1-8, 0 a new one) as the radio takes it:
    {op: S L R D, slot, name}. ValueError when it wouldn't: a new profile or a rename without a good name"""
    if op not in OPS:
        raise ValueError("No such operation")
    if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= BOOK_SLOTS or \
            (slot == 0 and op != "save"):
        raise ValueError("No such profile")
    if op == "rename" or (op == "save" and slot == 0):
        name = check_name(name)
    elif op == "save" and name:
        name = check_name(name)
    else:
        name = ""
    return {"op": OPS[op], "slot": slot, "name": name}


def put_op(op, slot, name="", spool=None):
    """Queue an operation on a saved profile for the radio (op_entry): its sequence number"""
    return _queue([op_entry(op, slot, name)], spool or SPOOL)[0]


def line_of(entry):
    """A spooled entry's sentence: a setting's PTNBS, an operation's PTNBP"""
    if "op" in entry:
        return op_sentence(entry["seq"], entry["op"], entry["slot"], entry.get("name", ""))
    return sentence(entry["seq"], entry["index"], entry["value"])


def peek(spool=None):
    """The changes waiting, oldest first"""
    return _load(spool or SPOOL)


def take(spool=None):
    """The changes waiting, taken"""
    spool = spool or SPOOL
    with _Locked(spool):
        ops = _load(spool)
        try:
            os.remove(_ops_path(spool))
        except OSError:
            pass
    return ops


def watch(wants=WANT_EFFECT, spool=None):
    """The settings page is open, wanting the chart and the effect (WANT_*): the cable's owner reads the calculator
    often for a while. Written again only when it says something new or a second has gone"""
    spool = spool or SPOOL
    path = os.path.join(spool, "watch")
    try:
        with open(path) as f:
            if int(f.read().strip() or -1) == wants and time.time() - os.path.getmtime(path) < 1.0:
                return
    except (OSError, ValueError):
        pass
    os.makedirs(spool, exist_ok=True)
    with open(path + ".part", "w") as f:
        f.write(str(int(wants)))
    os.replace(path + ".part", path)


def watched(spool=None):
    """What the open page wants (WANT_*, 0 for neither), or None when it isn't open"""
    path = os.path.join(spool or SPOOL, "watch")
    try:
        if time.time() - os.path.getmtime(path) >= WATCH_S:
            return None
        with open(path) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return None


# --- The calculator as it is now: the debug link's BALL replies ------------------------------------------------------

def state_request(wants, have=None):
    """STATE's payload: what the computer wants, and the serial and flags it has (the radio sends the head alone then)"""
    serial, flags = have if have else (0, 0xFF)
    return struct.pack("<BBIB", OP_STATE, wants, serial & 0xFFFFFFFF, flags & 0xFF)


def _text(d, at):
    n = d[at]
    return d[at + 1:at + 1 + n].decode("latin-1"), at + 1 + n


def decode_state(d):
    """STATE's reply (after the status): {version, serial, flags, unit, count}, the saved profiles' counter book from
    version 2, and, unless it is the head alone, values (a list), main, effect, sensor (the radio's texts)"""
    if len(d) < 8:
        raise ValueError("A short state")
    version, serial, flags, unit, count = struct.unpack_from("<BIBBB", d, 0)
    out = {"version": version, "serial": serial, "flags": flags, "unit": unit, "count": count}
    head = 8
    if version >= 2:
        if len(d) < 9:
            raise ValueError("A short state")
        out["book"] = d[8]
        head = 9
    if len(d) > head:
        if len(d) < head + 2 * count + 3:
            raise ValueError("A short state")
        out["values"] = list(struct.unpack_from("<%dh" % count, d, head))
        at = head + 2 * count
        out["main"], at = _text(d, at)
        out["effect"], at = _text(d, at)
        out["sensor"], at = _text(d, at)
    return out


def decode_rows(d):
    """ROWS' reply (after the status): {serial, flags, unit, rows: [{m, ok, up, wind, fps, ftlb, tof_ms}]}"""
    serial, flags, unit, n = struct.unpack_from("<IBBB", d, 0)
    rows = []
    for i in range(n):
        m, up, wind, fps, ftlb, tof = struct.unpack_from("<HiiHHH", d, 7 + 16 * i)
        rows.append({"m": m & 0x7FFF, "ok": bool(m & 0x8000), "up": up, "wind": wind, "fps": fps, "ftlb": ftlb,
                     "tof_ms": tof})
    return {"serial": serial, "flags": flags, "unit": unit, "rows": rows}
