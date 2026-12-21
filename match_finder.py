# match_finder.py - find which bytes in the DROP's data are temperature,
# humidity and pressure.
#
# Feed it a log from kestrel_explorer.py plus the readings LiNK showed at the
# same time. It tries every position, number format and scale, and lists the
# ones that land on your readings.
#
# Do at least TWO sessions with different conditions (e.g. one normal, one
# after warming the DROP in your hand). Only matches that hit in EVERY
# session are printed as "CONFIRMED" - that removes the coincidences.
#
# On a PC:
#   python match_finder.py kestrel_log_1.txt 18.4 62 1008.2  kestrel_log_2.txt 27.9 55 1008.0
#   (groups of: logfile  temp_C  RH_%  station_pressure_hPa ; use - for unknown)
# On the Pico (Thonny): edit SESSIONS below and press Run.

import struct
import sys
from kutil import unhex

SESSIONS = [
    # (log file,          temp °C, RH %, station pressure hPa)  None = unknown
    ("kestrel_log_1.txt", 18.4, 62.0, 1008.2),
    ("kestrel_log_2.txt", 27.9, 55.0, 1008.0),
]

TOL = {"temp_c": 0.8, "rh": 3.0, "station_hpa": 1.5}

# (format, size) - struct formats plus 24-bit, handled by hand
FORMATS = (("<b", 1), ("<B", 1), ("<h", 2), (">h", 2), ("<H", 2), (">H", 2),
           ("<u24", 3), (">u24", 3), ("<i", 4), (">i", 4), ("<I", 4), (">I", 4),
           ("<f", 4), (">f", 4))
SCALES = (1, 0.1, 0.01, 0.001, 0.0001, 100)

# unit conversions to try: name, function raw*scale -> target unit
CONVERT = {
    "temp_c": (("C", lambda v: v), ("F", lambda v: (v - 32) * 5 / 9),
               ("K", lambda v: v - 273.15)),
    "rh": (("%", lambda v: v),),
    "station_hpa": (("hPa", lambda v: v), ("inHg", lambda v: v * 33.8639),
                    ("mmHg", lambda v: v * 1.33322), ("psi", lambda v: v * 68.9476)),
}


def decode_raw(data, offset, fmt):
    """Raw number at offset, or None if it doesn't fit."""
    if fmt.endswith("u24") or fmt.endswith("s24"):
        if offset + 3 > len(data):
            return None
        b = data[offset:offset + 3]
        if fmt[0] == "<":
            v = b[0] | (b[1] << 8) | (b[2] << 16)
        else:
            v = (b[0] << 16) | (b[1] << 8) | b[2]
        if fmt.endswith("s24") and v & 0x800000:
            v -= 0x1000000
        return v
    size = struct.calcsize(fmt)
    if offset + size > len(data):
        return None
    return struct.unpack(fmt, bytes(data[offset:offset + size]))[0]


def decode_field(data, spec):
    """Apply one MAPPING entry (see kestrel_drop.py) to a payload."""
    raw = decode_raw(data, spec["offset"], spec["fmt"])
    if raw is None:
        return None
    v = raw * spec["scale"]
    for name, fn in CONVERT.get(spec["field"], ()):
        if name == spec["unit"]:
            return fn(v)
    return v


def read_log(path):
    """Unique payloads per label from an explorer log."""
    out = {}
    with open(path) as f:
        for line in f:
            parts = line.rstrip("\n").split(" | ")
            if len(parts) < 2:
                continue
            head = parts[0].split(" ", 2)
            if len(head) < 3 or head[1] not in ("ADV", "MFG", "READ", "NOTIFY"):
                continue
            label = head[1] + " " + head[2].split(" rssi=")[0]
            try:
                data = unhex(parts[1])
            except ValueError:
                continue
            if data:
                out.setdefault(label, [])
                if data not in out[label]:
                    out[label].append(data)
    return out


def candidates(payloads, targets):
    """Set of (field, label, offset, fmt, scale, unit) that match targets."""
    hits = {}
    for label, datas in payloads.items():
        for data in datas:
            for fmt, size in FORMATS:
                for off in range(0, len(data) - size + 1):
                    raw = decode_raw(data, off, fmt)
                    if raw is None or raw != raw:      # NaN check
                        continue
                    for scale in SCALES:
                        v = raw * scale
                        for field, target in targets.items():
                            if target is None:
                                continue
                            for unit, fn in CONVERT[field]:
                                try:
                                    got = fn(v)
                                except Exception:
                                    continue
                                if abs(got - target) <= TOL[field]:
                                    key = (field, label, off, fmt, scale, unit)
                                    hits[key] = got
    return hits


def _mapping_line(k):
    kind, rest = k[1].split(" ", 1)
    if kind in ("READ", "NOTIFY"):
        svc = rest.split("svc=")[1].split(" ")[0]
        chr_ = rest.split("chr=")[1].split(" ")[0]
        src = '"src": "{}", "svc": "{}", "chr": "{}", '.format(kind, svc, chr_)
    else:
        src = '"src": "{}", '.format(kind)
    return '    "{}": {{{}"offset": {}, "fmt": "{}", "scale": {}, "unit": "{}"}},'.format(
        k[0], src, k[2], k[3], k[4], k[5])


def run(sessions):
    per_session = []
    for path, t, rh, p in sessions:
        payloads = read_log(path)
        targets = {"temp_c": t, "rh": rh, "station_hpa": p}
        hits = candidates(payloads, targets)
        print("\n== {}: {} payloads, {} candidate matches".format(
            path, sum(len(v) for v in payloads.values()), len(hits)))
        per_session.append((hits, targets))

    common = set(per_session[0][0])
    for h, _ in per_session[1:]:
        common &= set(h)

    def err(k):
        # total miss across sessions, in units of the tolerance
        return sum(abs(h[k] - tg[k[0]]) / TOL[k[0]] for h, tg in per_session)

    title = "CONFIRMED (match in every session)" if len(sessions) > 1 else \
        "CANDIDATES (only one session - do a second one to confirm)"
    print("\n" + title + ", best first")
    best = []
    for field in ("temp_c", "rh", "station_hpa"):
        rows = [k for k in common if k[0] == field]
        # smallest miss first; then prefer plain reads and 2-byte ints
        rows.sort(key=lambda k: (round(err(k), 2), not k[1].startswith("READ"),
                                 k[3] not in ("<h", "<H"), k[2]))
        print("\n {}: {} match(es)".format(field, len(rows)))
        for k in rows[:15]:
            vals = ", ".join("{:.2f}".format(h[k]) for h, _ in per_session)
            print("   {} offset={} fmt={} scale={} unit={}  -> {}".format(
                k[1], k[2], k[3], k[4], k[5], vals))
        if len(rows) > 15:
            print("   ... {} more; run another session to narrow it".format(len(rows) - 15))
        if rows:
            best.append(rows[0])

    if best:
        print("\nBest guess for MAPPING in kestrel_drop.py (check it makes sense):")
        print("MAPPING = {")
        for k in best:
            print(_mapping_line(k))
        print("}")
    return common


def _parse_argv(argv):
    if not argv or len(argv) % 4:
        return None
    def num(s):
        return None if s == "-" else float(s)
    return [(argv[i], num(argv[i + 1]), num(argv[i + 2]), num(argv[i + 3]))
            for i in range(0, len(argv), 4)]


if __name__ == "__main__":
    args = _parse_argv(getattr(sys, "argv", [])[1:])
    run(args or SESSIONS)
