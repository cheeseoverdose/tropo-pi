# aim.py - an aim for the radio's ballistic calculator: the bearing, the angle up or down and the range to a target,
# from the phone (the Sight page, sight.html) or a rangefinder, as the sentence the radio takes on the programming
# cable (Tramper Nav Basic with BALL_AIM in its features, its docs/spec/ballistics.md 7.3), and the spool the panel
# (tramper_pi.py) leaves it in for the cable's owner (radio_link.py) to send:
#
#   $PTNBA,<sequence>,<P|R>,<bearing>,<T|M>,<incline>,<range>*hh     $PTNBA,41823,P,87.6,T,-12.4,*hh
#
# from the phone (P) or a rangefinder (R); a bearing in degrees from true (T) or magnetic (M) north, an incline in
# degrees up (+) or down (-), the range along the line of sight in meters: any of them may be empty, not all. Sent
# three times with the same sequence number: the radio takes it once.
#
# The angle is a rangefinder's whenever one is connected: the phone's is sent only without one (the panel decides,
# rangefinder_connected).

import json
import os
import time

SPOOL = os.environ.get("AIM_SPOOL", "/run/kestrel-bridge/aim")
FEATURE = "BALL_AIM"            # in the radio's VERSION features when its firmware takes these
SENDS = 3
WAIT_S = 30                     # an aim waits this long for the radio on the cable, then it is dropped


def checksum(body):
    """NMEA's: the XOR of the characters between '$' and '*'"""
    c = 0
    for ch in body.encode("ascii"):
        c ^= ch
    return "%02X" % c


RANGE_MAX = 9999                # meters, as the radio takes it
SOURCES = ("P", "R")            # the phone, a rangefinder
_last = [None]                  # the last sequence number put: the radio takes an aim only when its number is new


def check(bearing, incline, range_m=None):
    """A bearing 0 to 360, an incline within 90 degrees and a range of 1 to 9999 m, any of them None, not all:
    ValueError otherwise"""
    if bearing is None and incline is None and range_m is None:
        raise ValueError("No bearing, no angle and no range")
    if bearing is not None and not 0 <= bearing <= 360:
        raise ValueError("A bearing is 0 to 360 degrees")
    if incline is not None and not -90 <= incline <= 90:
        raise ValueError("The angle is within 90 degrees of level")
    if range_m is not None and not 0.5 <= range_m < RANGE_MAX + 0.5:
        raise ValueError("A range is 1 to %d m" % RANGE_MAX)


def sentence(seq, source="P", bearing=None, ref="T", incline=None, range_m=None):
    """The radio's sentence for an aim, CR LF ended"""
    check(bearing, incline, range_m)
    if source not in SOURCES:
        raise ValueError("An aim is the phone's (P) or a rangefinder's (R)")
    if ref not in ("T", "M"):
        raise ValueError("A bearing is from T or M north")
    fields = ["PTNBA", str(int(seq) % 100000), source,
              "" if bearing is None else "%.1f" % (round(bearing % 360.0, 1) % 360.0),
              "" if bearing is None else ref,
              "" if incline is None else "%.1f" % incline,
              "" if range_m is None else "%.1f" % range_m]
    body = ",".join(fields)
    return "$%s*%s\r\n" % (body, checksum(body))


def put(source, bearing, ref, incline, range_m=None, spool=None):
    """Leave an aim for the cable's owner (the newest only): its sequence number, new for each"""
    spool = spool or SPOOL
    check(bearing, incline, range_m)
    if source not in SOURCES:
        raise ValueError("An aim is the phone's (P) or a rangefinder's (R)")
    seq = int(time.time() * 10) % 100000
    if seq == _last[0]:             # two in the same tenth of a second
        seq = (seq + 1) % 100000
    _last[0] = seq
    os.makedirs(spool, exist_ok=True)
    tmp = os.path.join(spool, "aim.json.part")
    with open(tmp, "w") as f:
        json.dump({"seq": seq, "source": source, "bearing": bearing, "ref": ref, "incline": incline,
                   "range": range_m, "t": time.time()}, f)
    os.replace(tmp, os.path.join(spool, "aim.json"))
    return seq


def rangefinder_connected(status):
    """A rangefinder is connected (the bridge's status as the panel reads it, its "rangefinder" part: the reader's,
    rangefinder.py): its angle is then the one the radio takes, the phone's is left out"""
    rf = (status or {}).get("rangefinder") or {}
    return bool(rf.get("connected"))


def peek(spool=None):
    """The aim waiting, or None"""
    path = os.path.join(spool or SPOOL, "aim.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def drop(spool=None):
    try:
        os.remove(os.path.join(spool or SPOOL, "aim.json"))
    except OSError:
        pass
