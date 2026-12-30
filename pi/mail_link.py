# mail_link.py - mail over the radio between your field station and your home station: the check-in. The field
# station starts it; the home station only ever answers, inside a check-in its field station started (remote control:
# it never transmits on its own). Where the two can't hear each other, a third station of yours, the relay, passes
# the check-in on: it too sends only inside a check-in the field started, and only your own stations' mail frames.
# radio_packet.py runs the Service beside packet.py's engine and the voice memos: one queue of frames to the radio,
# the frames heard.
#
# The same check-in also goes over DMR data, when the mail settings say so ("link": "dmr") on both stations: then
# radio_dgram.py runs a second Service, and each frame below travels as one unconfirmed DMR datagram to the other
# station's radio instead of as a packet on the FM mail channel (pi/README.md, Mail over DMR). Only the Service whose
# way the settings name does anything. Nothing else differs but the frames' time on the air, and the relay, which is
# FM's alone.
#
# And over the 70 cm link ("link": "70cm"; pi/README.md, Mail over the 70 cm link): radio_tlink.py runs a third
# Service, and each frame travels as one message of the link (its kind MAIL) to the other station's radio, which
# acknowledges it; a burst not acknowledged goes again, as every message of the link does. The radios find each
# other by callsign there, so each station's SSID for mail has to be its radio's own. A frame takes longer than a
# packet (about 3.7 s for a full piece, and its acknowledgement), so this Service is given a longer time to wait
# for each of the other side's frames.
#
# Within the amateur licence: every frame is an AX.25 UI frame from our callsign (the radio sends no other), nothing is
# encrypted (the emails are packed with deflate and WebP, published formats: mail_format.py), the first frames of a
# check-in and of its answer say in plain text what they are and where the format is written up, and each station's
# frames in one check-in stay under its limit (2.5 minutes at most, the owner's choice; the radio's own time-out is 3).
# Through the relay each end has half of it, so the relay, which sends both sides' frames, stays within it too.
#
# The protocol, version 1. UI frames, PID F0, between the field station and the home station only, directly or through
# the relay: then the frames carry it as their one digipeater (AX.25's via path, "ZL1ABC-7>ZL1ABC-10,ZL1ABC-2"), and
# the relay sends each on unchanged but for the path's has-been-repeated bit (the field's and the home's callsigns as
# their source: the three are SSIDs of one callsign, and the radio sends no frame of another). It passes a sender's
# turn on once the turn is over (its last frame, or the time it was due), so its frames never meet the others'. The
# field and the home act only on the relay's copy of each other's frames; a copy heard directly, on its way to the
# relay, only tells them the other is in range. The information field, its numbers big endian:
#
#   "MAIL", version u8 (1), kind (an ASCII letter), check-in u16, turn u8, left u8 (how many more frames of this turn
#   follow it: the other side knows when the turn is over, though frames are lost), then by kind:
#   H  field: hello, in parts: part u8, parts u8, then that part of: a line of text, a zero byte, raw DEFLATE of JSON
#      {"out": [[number, bytes, crc32], ...] the emails it sends, "want": [numbers] emails waiting at home it wants
#      first, "rest": [numbers] emails whose rest it wants, "got": [[number, crc32], ...] the home's emails it got last
#      time, "budget": seconds}
#   L  home: the list, in parts as the hello, of JSON {"send": [[number, bytes, crc32, from, subject], ...] the emails
#      it sends now,
#      "have": [numbers] of the field's it already has, "wait": [[number, from, subject, bytes, seconds, flags (1 a
#      photo, 2 a file)], ...] others still at home, "held": how many stay at home (not approved and the like),
#      "results": [[number, "mailed" or "failed", why], ...] the field's earlier emails, "budget": seconds, and through
#      the relay "direct": true if the home heard the field's hello directly as well}
#   P  a piece of an email: number u16, piece u16 (from 0), then up to 232 bytes of it (mail_format.py)
#   O  over: the turn is the other side's. Flags u8: 1 nothing more to send, 2 out of time on the air for pieces,
#      4 out of time on the air altogether (the last frame of this check-in). Then a report on the other side's
#      emails: count u8, then each: number u16, state u8 (0 all here, its crc32 good; 1 these pieces missing; 2 nothing
#      yet), count u8, then the missing pieces' numbers, u16 each
#   B  field: bye, the check-in's end. Raw DEFLATE of JSON {"got": [numbers] of the home's emails it has}
#
# The field says H and O (turn 0); the home answers with L, pieces and O (in turn 0 too). Then turn by turn (the field
# counts them, the home answers with the same number): each side sends pieces asked for again and new ones (20 s of
# frames a turn at most), then O with its report on what it has of the other's. When nothing more is to come either
# way, the field says B. A turn whose O was lost ends when its last frame was due (its frames say how many were to
# come); the field says a turn not answered in 12 s again, three times at most. The home lets a check-in go 45 s after
# it last heard the field (90 s through the relay).
#
# The field's relay setting: off, always, or auto: the hello goes the way that worked last time (directly at first),
# and after two unanswered tries the other way, as a new check-in. Through the relay, if the field heard the home's
# frames directly too and the home says it heard the field's, the next check-in goes directly again.

import json
import os
import random
import struct
import time
import zlib

import ax25
import mail_format as mf
import mail_store

MAGIC = b"MAIL"
VERSION = 1
HELLO, LIST, PIECE, OVER, BYE = b"H", b"L", b"P", b"O", b"B"
NOTHING_MORE, NO_PIECES, LAST = 1, 2, 4     # an O's flags
FORMAT_AT = "github.com/cheeseoverdose/tropo-pi pi/README.md#mail"
TURN_S = 20.0               # a turn's pieces on the air, at most: the other side reports on them before more go
WAIT_S = 12.0               # after our turn, the other side's first frame comes within this, or ours goes again
QUIET_S = 5.0               # their turn's last frame was due this long ago, and no O: their turn is over
FRAME_S = 2.6               # a frame of theirs, at most: a full piece on the air, and the gap to the next
HANDED_S = 6.0              # our last frame handed to the radio: on the air by now (its queue holds two)
RETRIES = 3                 # a turn said again, at most
IDLE_S = 45.0               # home: a check-in whose field station went quiet this long is over
RESERVE_S = 5.0             # air kept back from pieces, for the reports, the overs and the bye
BYE_S = 1.0                 # field: air kept for the bye
RELAY_SPARE_S = 4.0         # through the relay each end has half the limit less this: the relay sends both
HOME_TURN_S = TURN_S + 12.0 # the home's turn at most, its list and over included (the field's wait, through the relay)
RELAY_IDLE_S = 90.0         # home and relay: a check-in through the relay with nothing of it heard this long is over
AUTO_TRIES = 2              # auto: the hello said this many times one way before the other way
MAX_TURNS = 60
PART = 240                  # bytes of a hello or a list in one frame
MAX_EMAILS = 12             # each way, in one check-in
EMAIL_MAX = 32 << 10        # an email of more bytes than this isn't believed
MISS_MAX = 50               # missing pieces listed in a report, per email
WAIT_LIST = 10              # emails still at home, listed for the field


def is_mail(info):
    return bytes(info[:4]) == MAGIC


HEAD_LEN = 10


def _head(kind, session, turn, left=0):
    return MAGIC + bytes([VERSION]) + kind + struct.pack(">HBB", session & 0xFFFF, turn & 0xFF, min(255, left))


def parse(info):
    b = bytes(info)
    if len(b) < HEAD_LEN or b[:4] != MAGIC or b[4] != VERSION:
        return None
    session, turn, left = struct.unpack_from(">HBB", b, 6)
    return {"kind": b[5:6], "session": session, "turn": turn, "left": left, "body": b[HEAD_LEN:]}


def crc(blob):
    return zlib.crc32(bytes(blob)) & 0xFFFFFFFF


def _pack_json(obj):
    return mf.deflate(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _unpack_json(data):
    j = json.loads(mf.inflate(data, limit=64 << 10).decode("utf-8"))
    if not isinstance(j, dict):
        raise ValueError("not an object")
    return j


def _parts(kind, text, obj):
    data = text.encode("ascii", "replace") + b"\0" + _pack_json(obj)
    chunks = [data[k:k + PART] for k in range(0, len(data), PART)][:255]
    return [(kind, bytes([k, len(chunks)]) + c) for k, c in enumerate(chunks)]


class Parts:
    """A hello or a list coming in parts: add() gives its JSON once all are here"""

    def __init__(self):
        self.got, self.count = {}, 0

    def add(self, body):
        if len(body) < 3 or not body[1] or body[0] >= body[1]:
            return None
        if body[1] != self.count:
            self.got, self.count = {}, body[1]
        self.got[body[0]] = bytes(body[2:])
        if len(self.got) < self.count:
            return None
        data = b"".join(self.got[k] for k in range(self.count))
        try:
            return _unpack_json(data.partition(b"\0")[2])
        except ValueError:          # mixed parts of two versions, or damaged: start again
            self.got, self.count = {}, 0
            return None


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _manifest(items):
    """[[number, bytes, crc32], ...] from the air: checked, at most MAX_EMAILS"""
    out = []
    for v in items if isinstance(items, list) else []:
        if isinstance(v, list) and len(v) >= 3 and all(_int(x) for x in v[:3]) and 0 <= v[0] <= 0xFFFF and \
                0 < v[1] <= EMAIL_MAX and 0 <= v[2] <= 0xFFFFFFFF and v[0] not in [e[0] for e in out]:
            out.append((v[0], v[1], v[2]))
    return out[:MAX_EMAILS]


def _nums(items, most=50):
    return [n for n in (items if isinstance(items, list) else []) if _int(n) and 0 <= n <= 0xFFFF][:most]


def _str(v, most):
    return str(v)[:most] if isinstance(v, (str, int, float)) else ""


def describe(f):
    """A mail frame as the monitor shows it"""
    m = parse(f.info)
    path = "".join(",%s%s" % (ax25.call_text(c, i), "*" if h else "") for c, i, h in f.digis)
    head = "%s>%s%s: <UI> " % (ax25.call_text(*f.src), ax25.call_text(*f.dst), path)
    if m is None:
        return head + "mail (not version %d)" % VERSION
    what = {HELLO: "hello", LIST: "list", PIECE: "piece", OVER: "over", BYE: "bye"}.get(
        m["kind"], m["kind"].decode("ascii", "replace"))
    extra = ""
    if m["kind"] == PIECE and len(m["body"]) >= 4:
        extra = " email %d #%d" % struct.unpack_from(">HH", m["body"], 0)
    elif m["kind"] in (HELLO, LIST) and len(m["body"]) >= 2:
        extra = " %d/%d" % (m["body"][0] + 1, m["body"][1])
    return head + "mail %s%s (check-in %d, turn %d)" % (what, extra, m["session"], m["turn"])


def report_body(entries):
    """[(number, state, missing)] -> a report, as an O frame ends with: kept to one frame"""
    out = bytearray([0])
    for num, state, miss in entries:
        miss = list(miss)[:MISS_MAX] if state == 1 else []
        part = struct.pack(">HBB", num & 0xFFFF, state, len(miss)) + b"".join(struct.pack(">H", i) for i in miss)
        if len(out) + len(part) > 240 or out[0] == 255:
            break
        out += part
        out[0] += 1
    return bytes(out)


def parse_report(body):
    out, at = [], 1
    for _ in range(body[0] if body else 0):
        if at + 4 > len(body):
            break
        num, state, n = struct.unpack_from(">HBB", body, at)
        at += 4
        miss = [struct.unpack_from(">H", body, at + 2 * k)[0] for k in range(n) if at + 2 * k + 2 <= len(body)]
        at += 2 * n
        out.append((num, state, miss))
    return out


class Outbound:
    """One of our emails in this check-in"""

    def __init__(self, row, blob, who="", subject=""):
        self.row, self.num, self.blob, self.who, self.subject = row, row & 0xFFFF, bytes(blob), who, subject
        self.crc = crc(self.blob)
        self.n = mf.pieces(len(self.blob))
        self.next = 0               # the next piece not sent yet
        self.again = set()          # pieces asked for again
        self.acked = False

    def piece(self, i):
        return self.blob[i * mf.PIECE:(i + 1) * mf.PIECE]

    def todo(self):
        return not self.acked and bool(self.again or self.next < self.n)


class Inbound:
    """One of the other side's emails in this check-in"""

    def __init__(self, num, nbytes, crc32, who="", subject=""):
        self.num, self.bytes, self.crc, self.who, self.subject = num, nbytes, crc32, who, subject
        self.n = mf.pieces(nbytes)
        self.got = {}
        self.done = False

    def add(self, i, data):
        if 0 <= i < self.n and not self.done:
            self.got[i] = bytes(data)

    def missing(self):
        return [i for i in range(self.n) if i not in self.got]

    def blob(self):
        return b"".join(self.got[i] for i in range(self.n))[:self.bytes]

    def state(self):
        if self.done:
            return 0, []
        if not self.got:
            return 2, []
        return 1, self.missing()


class Session:
    def __init__(self, role, me, peer, sid, budget, now):
        self.role, self.me, self.peer, self.sid, self.budget = role, me, peer, sid & 0xFFFF, float(budget)
        self.turn = 0               # the field's turn: each of its turns, and the home's answer to it
        self.out = {}               # number -> Outbound
        self.inn = {}               # number -> Inbound
        self.tx_s = self.turn_s = 0.0
        self.rx_s = 0.0             # their frames' time on the air, as heard
        self.started = self.last_heard = now
        self.plan = []              # our turn's frames, (kind, body), until they go to the driver together
        self.mine = []              # our frames in the driver's queue, not yet handed to the radio
        self.expect = None          # when their turn's last frame was due (the frames say how many are to come)
        self.handed_t = None        # when the last of them was
        self.on_air_t = None        # ... and when they were all on the air (the radio's queue empty, or HANDED_S on)
        self.heard = False          # a frame of theirs since our turn
        self.their_flags = 0
        self.retries = 0
        self.turns = 0
        self.last_turn = []         # field: our last turn's frames other than pieces, to say again
        self.parts = Parts()        # field: the home's list coming in; home: the field's hello
        self.listed = None          # field: the home's list; home: the field's hello
        self.list_frames = []       # home: its list, the same each time it is said
        self.answered = False       # home: its first answer went
        self.results = []           # home: the results it gave
        self.via = []               # the relay our frames go through, [(call, ssid, False)], or none
        self.seen = now             # the last frame of this check-in heard, either side's, directly or passed on
        self.ways = []              # field, auto: the other way to try if the home doesn't answer this one
        self.relay_end = None       # field: when the relay should be done passing our turn on (it was heard to)
        self.home_end = None        # field: when the home's turn, heard directly on its way to the relay, should end
        self.home_direct = False    # field: the home's frames heard directly too
        self.direct = False         # home: the field's frames heard directly too
        self.buf, self.buf_from = [], None      # relay: the turn being heard, whose: to pass on when it's over
        self.home = None            # relay: the home station (peer is the field)
        self.frames = 0             # relay: frames passed on
        self.ending = False         # relay: the bye passed on, the check-in over once it's on the air
        self.closing = None         # field: (state, error) once the bye is said: over when the radio has it
        self.state = {"field": "calling", "home": "hello", "relay": "relaying"}[role]


def _ref(side, call, num, c):
    return "%s:%s:%d:%08x" % (side, call, num, c)


class Service:
    """Mail beside the packet engine. send(bytes) puts a frame in the driver's queue. store: a mail_store.Store, or
    the folder of one (opened once the panel made it: no mail until then)"""

    def __init__(self, send, store, now=time.monotonic, wall=time.time, log=print, link="fm",
                 frame_air=mf.frame_air_s, frame_s=FRAME_S):
        self._send, self.now, self.wall, self.log = send, now, wall, log
        # How this one's frames travel, "fm", "dmr" or "70cm", a frame's time on the air that way (its bytes ->
        # seconds), and the most one of the other side's frames takes to come, the gap to the next included
        self.link, self.frame_air_s, self.frame_s = link, frame_air, frame_s
        self._store, self.folder = (None, store) if isinstance(store, str) else (store, None)
        self.base = None            # our callsign without its SSID, from the radio
        self.s = None               # the check-in under way
        self.on_channel = True      # the radio is on the mail channel (the driver says, each time it asks the radio)
        self._events = []
        self._dropped = []
        self._direct = (None, 0.0)  # home: the last check-in the field's frames were heard of directly, and when
        self.draining = 0.0         # a check-in's last frames are with the radio: packet mode stays on till this,
                                    # or till the radio's queue is empty (a bye isn't lost when packet mode ends)

    # --- setup ---
    @property
    def store(self):
        if self._store is None and self.folder and os.path.exists(os.path.join(self.folder, "mail.db")):
            self._store = mail_store.Store(self.folder)
        return self._store

    def set_call(self, call):
        try:
            self.base = ax25.parse_call(call)[0] if call else None
        except ax25.FrameError:
            self.base = None

    def settings(self):
        return self.store.settings() if self.store is not None else dict(mail_store.DEFAULTS)

    def active(self, st=None):
        """Mail goes this Service's way: the other one (FM's, or DMR's) leaves the commands and the frames alone. A
        relay passes packets on: its way is FM whatever the setting was left at"""
        st = st or self.settings()
        return ("fm" if st["role"] == "relay" else st.get("link", "fm")) == self.link

    def take_cmds(self):
        return self.store.take_cmds() if self.store is not None and self.active() else []

    def email_air_s(self, nbytes):
        """An email of nbytes on the air this way, in its pieces (mail_format.air_s is FM's)"""
        n = mf.pieces(nbytes)
        return sum(self.frame_air_s(mf.AX25_HEAD + mf.FRAME_HEAD + max(0, min(mf.PIECE, nbytes - i * mf.PIECE)))
                   for i in range(n))

    def calls(self, st=None):
        """(us, them) as (call, ssid) for our role; ValueError saying what's missing"""
        st = st or self.settings()
        if self.base is None:
            raise ValueError("The radio has no callsign: set it in its settings (a DM-32UV's Tools > APRS)")
        if st["role"] == "field":
            if not st["home_call"]:
                raise ValueError("Set your home station's callsign first (More > Mail)")
            us, them = (self.base, int(st["field_ssid"])), ax25.parse_call(st["home_call"])
        elif st["role"] == "home":
            us = (self.base, int(st["home_ssid"]))
            them = ax25.parse_call(st["field_call"]) if st["field_call"] else (self.base, 7)
        else:
            raise ValueError("Mail is off on this Pi (More > Mail)")
        if us == them:
            raise ValueError("The field station and the home station need different SSIDs (More > Mail)")
        if st["role"] == "field":
            self.relay_of(st, us, them)
        return us, them

    def relay_of(self, st, us, them):
        """field: the relay as (call, ssid), or None when it's off; ValueError saying what's wrong"""
        if st["relay"] == "off":
            return None
        if not st["relay_call"]:
            raise ValueError("Set your relay's callsign first, or turn the relay off (More > Mail)")
        r = ax25.parse_call(st["relay_call"])
        if r in (us, them):
            raise ValueError("The relay needs an SSID of its own (More > Mail)")
        if r[0] != us[0] or them[0] != us[0]:
            raise ValueError("Through a relay, the field, the home and the relay need one callsign, each with its own "
                             "SSID: the relay's radio passes on only frames of its own callsign")
        return r

    def relay_calls(self, st=None):
        """relay: (us, field, home) as (call, ssid); ValueError saying what's missing"""
        st = st or self.settings()
        if self.base is None:
            raise ValueError("The radio has no callsign: set it in its settings (a DM-32UV's Tools > APRS)")
        if not st["home_call"]:
            raise ValueError("Set your home station's callsign first (More > Mail)")
        us = (self.base, int(st["relay_ssid"]))
        field = ax25.parse_call(st["field_call"]) if st["field_call"] else (self.base, 7)
        home = ax25.parse_call(st["home_call"])
        if len({us, field, home}) < 3:
            raise ValueError("The field station, the home station and the relay need different SSIDs (More > Mail)")
        if field[0] != self.base or home[0] != self.base:
            raise ValueError("The relay passes on only frames of its own callsign: the field and the home station "
                             "need this radio's callsign, each with its own SSID (More > Mail)")
        return us, field, home

    def events(self):
        ev, self._events = self._events, []
        return ev

    def busy(self):
        return self.s is not None

    def wants_packet(self):
        """Packet mode has to be on: a check-in under way or its last frames with the radio, or a home station that
        answers, or a relay"""
        if self.s is not None or self.now() < self.draining:
            return True
        st = self.settings()
        if not self.active(st):
            return False
        return (st["role"] == "relay" and self.link == "fm") or (st["role"] == "home" and bool(st["answer"]))

    def channel(self, ok):
        """The driver, each time it asks the radio: is it on the mail channel"""
        self.on_channel = ok
        if not ok and self.s is not None:
            self._finish("failed", "The radio left the mail channel" if self.link == "fm" else
                         "The radio left the link's channel" if self.link == "70cm" else
                         "The radio's channel no longer takes data")

    def radio_idle(self):
        """The driver: the radio's queue is empty and it isn't sending (or packet mode is off: nothing more goes)"""
        self.draining = 0.0
        s = self.s
        if s is not None and not s.mine and s.handed_t is not None and s.on_air_t is None:
            s.on_air_t = self.now()

    def queued(self):
        return list(self.s.mine) if self.s is not None else []

    def dropped(self):
        """Our frames still in the driver's queue for a check-in that ended: for it to take out"""
        d, self._dropped = self._dropped, []
        return d

    # --- frames out ---
    def _queue(self, kind, body=b"", piece=False):
        """One frame for this turn, if it fits: pieces keep RESERVE_S back and stay within the turn's TURN_S"""
        s = self.s
        cost = self.frame_air_s(mf.AX25_HEAD + 7 * len(s.via) + HEAD_LEN + len(body))
        limit = s.budget - (RESERVE_S if piece else BYE_S if s.role == "field" and kind != BYE else 0.0)
        if s.tx_s + cost > limit + 1e-9 or (piece and s.turn_s + cost > TURN_S + 1e-9):
            return False
        s.tx_s += cost
        s.turn_s += cost
        s.plan.append((kind, body))
        return True

    def _say(self, frames):
        for k, b in frames:
            if not self._queue(k, b):
                return False
        return True

    def _flush(self):
        """This turn's frames to the driver, each saying how many follow it"""
        s = self.s
        n = len(s.plan)
        for k, (kind, body) in enumerate(s.plan):
            f = ax25.encode(ax25.Frame(s.peer, s.me, ax25.u_control(ax25.UI),
                                       _head(kind, s.sid, s.turn, n - 1 - k) + body, ax25.PID_NONE, digis=s.via))
            s.mine.append(f)
            self._send(f)
            self._events.append(("frame", {"dir": "tx", "text": describe(ax25.decode(f)), "raw": f.hex(),
                                           "t": self.wall()}))
        s.plan = []
        s.handed_t = s.on_air_t = s.expect = s.relay_end = s.home_end = None

    def _pieces(self):
        """Pieces asked for again first, then new ones, while the turn and the check-in have air for them"""
        s = self.s
        for o in s.out.values():
            if o.acked:
                continue
            for i in sorted(o.again):
                if not self._queue(PIECE, struct.pack(">HH", o.num, i) + o.piece(i), piece=True):
                    return
                o.again.discard(i)
            while o.next < o.n:
                if not self._queue(PIECE, struct.pack(">HH", o.num, o.next) + o.piece(o.next), piece=True):
                    return
                o.next += 1

    def _flags(self):
        """Our O's flags, after our pieces this turn"""
        s = self.s
        f = 0 if any(o.todo() for o in s.out.values()) else NOTHING_MORE
        if s.tx_s + self.frame_air_s(mf.AX25_HEAD + mf.FRAME_HEAD + mf.PIECE) > s.budget - RESERVE_S:
            f |= NO_PIECES
        # Another turn needs an over with its report: after this over, is there air for one
        if s.tx_s + 2 * self.frame_air_s(27 + len(report_body([(0, 1, range(4))] * len(s.inn)))) > \
                s.budget - (BYE_S if s.role == "field" else 0.0):
            f |= LAST
        return f

    def _over(self):
        """Our O: its flags, then our report on their emails"""
        return bytes([self._flags()]) + report_body([(i.num,) + i.state() for i in self.s.inn.values()])

    def sent(self, data):
        """The driver handed this frame to the radio"""
        s = self.s
        if s is None or data not in s.mine:
            return False
        s.mine.remove(data)
        if not s.mine:
            s.handed_t = self.now()
        return True

    def refused(self, data, why):
        s = self.s
        if s is None or data not in s.mine:
            return False
        s.mine.remove(data)
        self._finish("failed", "The radio didn't send it: " + why)
        return True

    def failed(self, why):
        """Nothing can go now (packet mode off, the radio gone)"""
        if self.s is not None:
            self._finish("failed", why)

    def cancel(self):
        if self.s is not None:
            self._finish("stopped", "Stopped")

    def air_left(self):
        """What the check-in under way has left of its time on the air, the frames queued so far counted"""
        return max(0.0, self.s.budget - self.s.tx_s) if self.s is not None else 0.0

    def air_extra(self, seconds):
        """The driver: our frames took this much longer on the air than their frame_air_s said (a burst of the 70 cm
        link sent again). It counts against the check-in's time on the air like the rest"""
        if self.s is not None and seconds > 0:
            self.s.tx_s += seconds

    # --- progress, for the panel ---
    def _counts(self):
        s = self.s
        items = [{"dir": "in", "who": i.who, "subject": i.subject, "done": i.done, "pieces": i.n if i.done else
                  len(i.got), "of": i.n} for i in s.inn.values()]
        items += [{"dir": "out", "who": o.who, "subject": o.subject, "done": o.acked, "pieces": o.n if o.acked else
                   min(o.next, o.n), "of": o.n} for o in s.out.values()]
        return {"sent": sum(1 for o in s.out.values() if o.acked), "to_send": len(s.out),
                "got": sum(1 for i in s.inn.values() if i.done), "to_get": len(s.inn),
                "pieces": sum(x["pieces"] for x in items), "of_pieces": sum(x["of"] for x in items), "items": items,
                "rx_s": round(s.rx_s, 1)}

    def _progress(self):
        s = self.s
        if s is None or self.store is None:
            return
        p = {"role": s.role, "state": s.state, "step": self._step(), "peer": ax25.call_text(*s.peer),
             "t0": self.wall() - (self.now() - s.started), "at": self.wall(), "tx_s": round(s.tx_s, 1),
             "budget": s.budget}
        p.update(self._counts())
        p.update(self._way())
        self.store.put("checkin", p, bump="checkin")

    def _way(self):
        """Which way the check-in goes, for the panel"""
        s = self.s
        w = {"via": ax25.call_text(*s.via[0][:2]) if s.via else None}
        if s.role == "relay":
            w.update(home=ax25.call_text(*s.home), frames=s.frames)
        return w

    def _step(self):
        s = self.s
        through = " through %s" % ax25.call_text(*s.via[0][:2]) if s.via else ""
        if s.role == "relay":
            return "Passing on the check-in of %s and %s" % (ax25.call_text(*s.peer), ax25.call_text(*s.home))
        if s.role == "home":
            return "Answering %s%s" % (ax25.call_text(*s.peer), through)
        if s.state == "calling":
            return "Calling %s%s" % (ax25.call_text(*s.peer), through) + (" (again)" if s.retries else "")
        c = self._counts()
        parts = []
        if c["to_get"]:
            parts.append("%d of %d in" % (c["got"], c["to_get"]))
        if c["to_send"]:
            parts.append("%d of %d out" % (c["sent"], c["to_send"]))
        return ", ".join(parts) if parts else "Nothing either way"

    def _finish(self, state, error=None):
        s = self.s
        if s is None:
            return
        if s.role == "home" and self.store is not None:
            self._home_gone()
        summary = {"role": s.role, "state": state, "error": error, "peer": ax25.call_text(*s.peer),
                   "t0": self.wall() - (self.now() - s.started), "t": self.wall(), "tx_s": round(s.tx_s, 1),
                   "budget": s.budget, "step": {"done": "Done", "stopped": "Stopped"}.get(state, error or state)}
        summary.update(self._counts())
        summary.update(self._way())
        if self.store is not None:
            self.store.put("checkin", summary, bump="checkin")
            if s.role in ("field", "relay"):
                self.store.put("last_checkin", summary)
            if s.role == "field" and s.listed is not None and self.settings()["relay"] == "auto":
                # Auto: the way to try first next time. Through the relay, directly again once each heard the other
                self.store.put("path", "relay" if s.via and not (s.home_direct and s.listed.get("direct") is True)
                               else "direct")
        self.log("Mail check-in %d (%s): %s%s, %.0f s on the air" % (
            s.sid, s.role, state, ": " + error if error else "", s.tx_s))
        self._dropped += s.mine
        if s.handed_t is not None and s.on_air_t is None:
            self.draining = self.now() + 2 * HANDED_S
        self.s = None

    # --- the field: a check-in ---
    def start(self):
        """The owner asked for a check-in (the driver found the radio on the mail channel, able to send)"""
        if self.s is not None:
            raise ValueError("A check-in is under way")
        if self.store is None:
            raise ValueError("Mail is off on this Pi (More > Mail)")
        st = self.settings()
        if st["role"] != "field":
            raise ValueError("Only the field station checks in")
        me, peer = self.calls(st)
        if self.link != "fm":
            ways = [None]           # the relay passes on packets: over DMR data a check-in goes directly
        else:
            relay = self.relay_of(st, me, peer)
            if st["relay"] == "always":
                ways = [relay]
            elif st["relay"] == "auto":
                ways = [relay, None] if self.store.get("path") == "relay" else [None, relay]
            else:
                ways = [None]
        return self._call(st, me, peer, ways)

    def _call(self, st, me, peer, ways, spent=0.0, started=None):
        """The hello, the first of ways: None directly, else through that relay (then half the time on the air: the
        relay sends both sides'). The rest of ways: auto's other way, if the home doesn't answer this one"""
        via = [(ways[0][0], ways[0][1], False)] if ways[0] else []
        budget = st["checkin_s"] if not via else (st["checkin_s"] - RELAY_SPARE_S) / 2
        s = self.s = Session("field", me, peer, random.randrange(1, 0x10000), budget, self.now())
        s.via, s.ways, s.tx_s = via, ways[1:], spent        # air already spent on the other way counts here too
        if started is not None:
            s.started = started
        room = s.budget - s.tx_s - RESERVE_S - 10.0     # the hello, the reports and the overs
        man = []
        for m in reversed(self.store.box("out", limit=50)):        # the oldest first
            if len(man) >= MAX_EMAILS:
                break
            blob = bytes(self.store.raw(m["id"])["blob"] or b"")
            cost = self.email_air_s(len(blob))
            if not blob or cost > room:
                continue
            room -= cost
            o = Outbound(m["id"], blob, ", ".join(m["rcpt"])[:60], (m["subject"] or "")[:60])
            s.out[o.num] = o
            man.append([o.num, len(blob), o.crc])
        hello = {"out": man, "want": _nums(self.store.get("want", []), 20), "rest": _nums(self.store.get("rest", []), 5),
                 "got": [g for g in self.store.get("last_got", []) if isinstance(g, list)][:MAX_EMAILS],
                 "budget": s.budget}
        text = "Tropo Pi mail check-in, %s to %s%s. Format: %s" % (
            ax25.call_text(*me), ax25.call_text(*peer), " through %s" % ax25.call_text(*via[0][:2]) if via else "",
            FORMAT_AT)
        s.last_turn = _parts(HELLO, text, hello) + [(OVER, bytes([0 if man else NOTHING_MORE, 0]))]
        if not self._say(s.last_turn):
            self._finish("failed", "The check-in doesn't fit its time on the air")
            raise ValueError("The check-in doesn't fit its time on the air")
        self._flush()
        self._progress()
        return s.sid

    def _field_turn(self):
        """The home's turn is over (its O, or it went quiet): ours"""
        s = self.s
        s.turns += 1
        if s.listed is None:
            return self._again("The home station's list didn't come through")
        if s.turns > MAX_TURNS:
            return self._field_end("failed", "Too many turns: the channel may be busy")
        last = bool(s.their_flags & LAST)
        theirs = last or s.their_flags & NO_PIECES or all(i.done for i in s.inn.values())
        mine = last or all(o.acked for o in s.out.values()) or (
            self._flags() & NO_PIECES and not any(o.todo() for o in s.out.values()))
        if theirs and mine:
            return self._field_end("done")
        s.turn = (s.turn + 1) & 0xFF
        s.turn_s, s.retries, s.heard = 0.0, 0, False
        self._pieces()
        s.last_turn = [(OVER, self._over())]
        if not self._say(s.last_turn):
            s.plan = []
            return self._field_end("done")
        self._flush()
        self._progress()

    def _again(self, why):
        """Our turn wasn't answered: said again, RETRIES times at most (auto: a hello AUTO_TRIES times, then the other
        way)"""
        s = self.s
        if s.listed is None and s.ways and s.retries + 1 >= AUTO_TRIES:
            return self._other_way(why)
        if s.retries >= RETRIES:
            return self._field_end("failed", why)
        s.retries += 1
        s.turn_s, s.heard = 0.0, False
        if not self._say(s.last_turn):
            s.plan = []
            return self._field_end("failed", "Out of time on the air for this check-in")
        self._flush()
        self._progress()

    def _other_way(self, why):
        """Auto: no answer this way. The hello the other way: a new check-in, as far as the home can tell"""
        old = self.s
        self._dropped += old.mine
        old.mine = []
        self.log("Mail check-in %d: %s. Trying %s" % (old.sid, why, "through %s" % ax25.call_text(*old.ways[0])
                                                       if old.ways[0] else "directly"))
        try:
            self._call(self.settings(), old.me, old.peer, old.ways, old.tx_s, old.started)
        except ValueError:
            pass            # _call has finished it, saying why

    def _field_end(self, state, error=None):
        s = self.s
        got = [i.num for i in s.inn.values() if i.done]
        if state == "done":
            s.turn = (s.turn + 1) & 0xFF
            if self._queue(BYE, _pack_json({"got": got})):
                self._flush()
        if s.listed is not None:
            self.store.put("last_got", [[i.num, i.crc] for i in s.inn.values() if i.done])
            self.store.put("want", [n for n in self.store.get("want", []) if n not in got])
            self.store.put("rest", [])
        if s.mine:
            s.closing = (state, error)      # the bye still on its way to the radio: over once it's there
            return
        self._finish(state, error)

    def _field_list(self, j):
        """The home's list, all its parts here"""
        s = self.s
        s.listed = j
        s.state = "exchanging"
        extra = {v[0]: v for v in j.get("send") if isinstance(v, list) and len(v) >= 5 and _int(v[0])} \
            if isinstance(j.get("send"), list) else {}
        for num, nbytes, c in _manifest(j.get("send")):
            e = extra.get(num, [0, 0, 0, "", ""])
            i = s.inn[num] = Inbound(num, nbytes, c, _str(e[3], 40), _str(e[4], 60))
            if self.store.db.execute("SELECT 1 FROM msgs WHERE box = 'in' AND ref = ?",
                                     (_ref("home", "", num, c),)).fetchone():
                i.done = True       # it came last time (our bye wasn't heard): not again
        for num in _nums(j.get("have")):
            o = s.out.get(num)
            if o is not None and not o.acked:
                o.acked = True
                self._at_home(o)
        wait = []
        for w in j.get("wait") if isinstance(j.get("wait"), list) else []:
            if isinstance(w, list) and len(w) >= 6 and _int(w[0]) and _int(w[5]):
                wait.append({"num": w[0], "from": _str(w[1], 40), "subject": _str(w[2], 60),
                             "bytes": w[3] if _int(w[3]) else 0, "air_s": w[4] if _int(w[4]) else 0,
                             "photo": bool(w[5] & 1), "file": bool(w[5] & 2)})
        held = j.get("held") if _int(j.get("held")) else 0
        if s.via:
            self.log("Mail check-in %d through %s: the home %s us directly, we %s it" % (
                s.sid, ax25.call_text(*s.via[0][:2]), "heard" if j.get("direct") is True else "didn't hear",
                "heard" if s.home_direct else "didn't hear"))
        self.store.put("waiting", {"list": wait, "held": held, "t": self.wall()}, bump="waiting")
        for r in j.get("results") if isinstance(j.get("results"), list) else []:
            if isinstance(r, list) and len(r) >= 3 and _int(r[0]) and r[1] in ("mailed", "failed"):
                row = self.store.db.execute("SELECT id FROM msgs WHERE box = 'sent' AND num = ? ORDER BY id DESC "
                                            "LIMIT 1", (r[0],)).fetchone()
                if row is not None:
                    self.store.set(row["id"], state=r[1], error=_str(r[2], 200) or None)
        self._progress()

    def _at_home(self, o):
        """One of ours is at home"""
        self.store.set(o.row, box="sent", state="at home", num=o.num)

    def _keep_in(self, i):
        """One of the home's emails here whole: kept, its attachments as files"""
        ref = _ref("home", "", i.num, i.crc)
        try:
            e = mf.unpack(i.blob())
        except mf.FormatError as ex:
            self.log("Mail: email %d from home didn't unpack: %s" % (i.num, ex))
            self.store.add("in", frm="", name="Your home station", subject="An email that couldn't be read",
                           body="It came over the radio but wasn't in a form this Pi reads (%s). It stays in the "
                                "mailbox at home." % ex, atts=[], notes=[], bytes=i.bytes, num=i.num, ref=ref,
                           state="in")
            return
        name, _, addr = e["from"].rpartition(" <")
        addr = addr.rstrip(">") if name else e["from"]
        mid = self.store.add("in", t=e["date"] or None, frm=addr, name=name or addr, subject=e["subject"],
                             body=e["text"], more=e["more"], notes=e["notes"], atts=[], bytes=i.bytes,
                             air_s=round(mf.air_s(i.bytes), 1), num=i.num, ref=ref, state="in")
        self.store.set(mid, atts=save_atts(self.store.folder_of(mid), e["atts"]))

    # --- the home: answering ---
    def _home_hello(self, j):
        """The field's hello, all its parts here: what goes each way"""
        s = self.s
        st = self.settings()
        s.listed = j
        s.state = "exchanging"
        if isinstance(j.get("budget"), (int, float)) and not isinstance(j.get("budget"), bool):
            s.budget = max(20.0, min(s.budget, float(j["budget"])))
        call = ax25.call_text(*s.peer)
        db = self.store.db
        # Ours the field got last time (its bye wasn't heard): gone
        got = {(g[0], g[1]) for g in j.get("got") if isinstance(g, list) and len(g) >= 2 and _int(g[0]) and
               _int(g[1])} if isinstance(j.get("got"), list) else set()
        for r in db.execute("SELECT id, blob FROM msgs WHERE box = 'wait'").fetchall():
            if (r["id"] & 0xFFFF, crc(r["blob"] or b"")) in got:
                self.store.set(r["id"], box="gone", state="gone")
        for num, nbytes, c in _manifest(j.get("out")):
            i = s.inn[num] = Inbound(num, nbytes, c, call)
            if db.execute("SELECT 1 FROM msgs WHERE ref = ?", (_ref("field", call, num, c),)).fetchone():
                i.done = True       # it came last time (our answer wasn't heard): not again
        self._home_rest(_nums(j.get("rest"), 5), int(st["text_max"]))
        want = _nums(j.get("want"), 20)
        room = s.budget - RESERVE_S - 12.0          # the list, the reports and the overs
        rows = db.execute("SELECT id, blob, bytes, name, frm, subject FROM msgs WHERE box = 'wait' ORDER BY id"
                          ).fetchall()
        for r in sorted(rows, key=lambda r: (0 if (r["id"] & 0xFFFF) in want else 1, r["id"])):
            cost = self.email_air_s(r["bytes"] or 0)
            if r["blob"] and cost <= room and len(s.out) < MAX_EMAILS:
                room -= cost
                o = Outbound(r["id"], r["blob"], (r["name"] or r["frm"] or "")[:30], (r["subject"] or "")[:40])
                s.out[o.num] = o
        waiting = []
        for r in db.execute("SELECT id, name, frm, subject, bytes, air_s, atts FROM msgs WHERE box = 'wait' "
                            "ORDER BY id DESC").fetchall():
            if (r["id"] & 0xFFFF) in s.out or len(waiting) >= WAIT_LIST:
                continue
            atts = json.loads(r["atts"] or "[]")
            waiting.append([r["id"] & 0xFFFF, (r["name"] or r["frm"] or "")[:30], (r["subject"] or "")[:40],
                            r["bytes"] or 0, int(round(r["air_s"] or 0)),
                            (1 if any(a["kind"] == "photo" for a in atts) else 0) |
                            (2 if any(a["kind"] == "file" for a in atts) else 0)])
        held = db.execute("SELECT COUNT(*) FROM msgs WHERE box = 'held' AND t_box > ?",
                          (self.wall() - 14 * 86400,)).fetchone()[0]
        s.results = [[r["num"], r["box"], (r["error"] or "")[:100]] for r in db.execute(
            "SELECT num, box, error FROM msgs WHERE box IN ('mailed', 'failed') AND reported = 0 AND ref LIKE ? "
            "ORDER BY id LIMIT 20", ("field:%s:%%" % call,))]
        text = "Tropo Pi mail, the home station answering %s. Format: %s" % (call, FORMAT_AT)
        s.list_frames = _parts(LIST, text, {
            "send": [[o.num, len(o.blob), o.crc, o.who, o.subject] for o in s.out.values()],
            "have": [i.num for i in s.inn.values() if i.done], "wait": waiting, "held": held,
            "results": s.results, "budget": s.budget, **({"direct": s.direct} if s.via else {})})

    def _home_rest(self, nums, limit):
        """The field asked for the rest of these: the rest's next part becomes an email of its own, waiting"""
        for r in self.store.db.execute("SELECT * FROM msgs WHERE box = 'gone' AND rest IS NOT NULL AND rest != '' "
                                       "ORDER BY id DESC LIMIT 200").fetchall():
            if (r["id"] & 0xFFFF) not in nums:
                continue
            now, rest = split_rest(r["rest"], limit)
            subject = r["subject"] or ""
            email = {"from": "%s <%s>" % (r["name"], r["frm"]) if r["name"] and r["name"] != r["frm"] else r["frm"],
                     "subject": subject if subject.startswith("(more) ") else "(more) " + subject,
                     "date": int(r["t"]), "more": len(rest), "text": now}
            blob = mf.pack(email)
            self.store.add("wait", t=r["t"], frm=r["frm"], name=r["name"], subject=email["subject"], body=now,
                           rest=rest or None, more=len(rest), blob=blob, bytes=len(blob),
                           air_s=round(mf.air_s(len(blob)), 1), atts=[], notes=[], state="wait")
            self.store.set(r["id"], rest=None, more=0)

    def _home_turn(self):
        """The field's turn is over: ours. The list in the first answer, else a report on the field's emails; then
        pieces; then over"""
        s = self.s
        s.turns += 1
        if s.turns > MAX_TURNS:
            return self._finish("failed", "Too many turns")
        first = s.turn == 0
        if first and s.answered:
            for o in s.out.values():        # our first answer wasn't heard: all of it again
                o.next = 0
                o.again.clear()
        s.answered = True
        s.turn_s, s.heard = 0.0, False
        if first and not self._say(s.list_frames):
            s.plan = []
            return self._finish("done", "Out of time on the air")
        self._pieces()
        if not self._queue(OVER, self._over()):
            s.plan = []
            return self._finish("done", "Out of time on the air")
        self._flush()
        self._progress()

    def _home_got(self, i):
        """One of the field's emails here whole: for the mailbox to send"""
        call = ax25.call_text(*self.s.peer)
        ref = _ref("field", call, i.num, i.crc)
        try:
            e = mf.unpack(i.blob())
        except mf.FormatError as ex:
            self.log("Mail: email %d from the field didn't unpack: %s" % (i.num, ex))
            self.store.add("failed", frm=call, subject="", body="", atts=[], notes=[], bytes=i.bytes, num=i.num,
                           ref=ref, state="failed", error="The home station couldn't read it (%s)" % ex)
            return
        mid = self.store.add("send", t=e["date"] or None, frm=call, rcpt=e["to"], subject=e["subject"],
                             body=e["text"], approve=1 if e["approve"] else 0, atts=[], notes=e["notes"],
                             bytes=i.bytes, num=i.num, ref=ref, state="send")
        self.store.set(mid, atts=save_atts(self.store.folder_of(mid), e["atts"]))

    def _home_bye(self, body):
        s = self.s
        try:
            got = _nums(_unpack_json(body).get("got"))
        except ValueError:
            got = []
        for num in got:
            if num in s.out:
                s.out[num].acked = True
        call = ax25.call_text(*s.peer)
        for num, box, _ in s.results:
            self.store.db.execute("UPDATE msgs SET reported = 1 WHERE num = ? AND box = ? AND ref LIKE ?",
                                  (num, box, "field:%s:%%" % call))
        self.store.db.commit()
        self._finish("done")

    def _home_gone(self):
        """Ours the field has: gone from the waiting"""
        for o in self.s.out.values():
            if o.acked:
                r = self.store.raw(o.row)
                if r is not None and r["box"] == "wait":
                    self.store.set(o.row, box="gone", state="gone")

    # --- heard ---
    def receive(self, f):
        """A mail frame heard (packet.py sends them all here: any callsign, through a relay or not)"""
        m = parse(f.info)
        if m is None or self.store is None:
            return
        st = self.settings()
        if not self.active(st):
            return          # mail goes the other way on this Pi: frames that came this way aren't answered
        if st["role"] == "relay":
            return self._relay(m, f, st) if self.link == "fm" else None
        try:
            me, them = self.calls(st)
        except (ValueError, ax25.FrameError):
            return
        s = self.s
        k = m["kind"]
        passed_on = all(d[2] for d in f.digis)
        if tuple(f.src) == me and tuple(f.dst) == them:
            if s is not None and m["session"] == s.sid and f.digis and passed_on:
                self._passed_on(m)      # one of ours, passed on by the relay: it works
            return
        if tuple(f.dst) != me or tuple(f.src) != them or len(f.digis) > 1:
            return          # only between our own two stations, through one relay at most
        if st["role"] == "home":
            if not st["answer"] or not self.on_channel:
                return
            if not passed_on:
                # The field's frame on its way to the relay, heard directly: not acted on (the relay's copy is),
                # but the field is in range, and the check-in goes on
                self._direct = (m["session"], self.now())
                if s is not None and m["session"] == s.sid:
                    s.seen, s.direct = self.now(), True
                return
            via = ax25.reply_path(f)
            if s is None or m["session"] != s.sid:
                if k != HELLO:
                    return
                if s is not None:
                    self._finish("stopped", "A new check-in started")
                s = self.s = Session("home", me, them, m["session"], st["checkin_s"], self.now())
                s.via = via
                s.direct = bool(via) and self._direct[0] == m["session"] and self.now() - self._direct[1] < IDLE_S
            elif _calls(via) != _calls(s.via):
                return      # not the way this check-in goes
            if m["turn"] < s.turn:
                return      # a frame of an earlier turn
            s.turn = m["turn"]
            self._heard(m, f)
            if k == HELLO:
                if s.listed is None:
                    j = s.parts.add(m["body"])
                    if j is not None:
                        self._home_hello(j)
            elif k == PIECE:
                self._take(m)
            elif k == OVER:
                self._report(m["body"])
                if s.listed is not None:
                    self._home_gone()
                    self._home_turn()
            elif k == BYE:
                self._home_bye(m["body"])
            return
        if st["role"] != "field" or s is None or m["session"] != s.sid or s.closing or \
                _calls(f.digis) != _calls(s.via):
            return
        if not passed_on:
            self._overheard(m)      # the home's turn on its way to the relay, heard directly
            return
        self._heard(m, f)
        if k == LIST:
            if s.listed is None:
                j = s.parts.add(m["body"])
                if j is not None:
                    self._field_list(j)
        elif k == PIECE:
            self._take(m)
        elif k == OVER and m["turn"] == s.turn:
            self._report(m["body"])
            self._field_turn()

    def _passed_on(self, m):
        """The relay passing one of our frames on: the field knows when the relay should be done with its turn"""
        s = self.s
        s.seen = self.now()
        if s.role == "field":
            first = s.relay_end is None
            s.relay_end = s.seen + m["left"] * self.frame_s + QUIET_S
            if first:
                self._progress()

    def _overheard(self, m):
        """Field, through the relay: one of the home's frames heard directly, before the relay passes it on"""
        s = self.s
        s.seen, s.home_direct = self.now(), True
        s.home_end = s.seen + m["left"] * self.frame_s + QUIET_S

    # --- the relay: passing a check-in on ---
    def _relay(self, m, f, st):
        """A frame of our field station's or our home station's for us to pass on: only inside a check-in the field
        started, a turn at a time, once it's over"""
        if not self.on_channel or len(f.digis) != 1 or f.digis[0][2]:
            return
        try:
            me, field, home = self.relay_calls(st)
        except (ValueError, ax25.FrameError):
            return
        if tuple(f.digis[0][:2]) != me:
            return
        src, dst = tuple(f.src), tuple(f.dst)
        side = "field" if (src, dst) == (field, home) else "home" if (src, dst) == (home, field) else None
        if side is None:
            return
        s, k, now = self.s, m["kind"], self.now()
        if s is None or m["session"] != s.sid:
            if side != "field" or k != HELLO:
                return          # only a check-in the field starts
            if s is not None:
                self._finish("stopped", "A new check-in started")
            s = self.s = Session("relay", me, field, m["session"], st["checkin_s"], now)
            s.home = home
        s.last_heard = s.seen = now
        if s.buf_from != side:
            s.buf = []          # the other side's turn, not over: this side heard it directly, and goes on
            s.buf_from = side
        raw = ax25.encode(ax25.Frame(f.dst, f.src, f.control, f.info, f.pid, digis=[(me[0], me[1], True)],
                                     command=f.command))
        if raw not in s.buf:
            s.buf.append(raw)
        s.expect = now + m["left"] * self.frame_s + QUIET_S
        if k == BYE:
            s.ending = True
        if m["left"] == 0:
            self._relay_send()
        else:
            self._progress()

    def _relay_send(self):
        """The turn heard is over: on to the other side, within the relay's own time on the air"""
        s = self.s
        for raw in s.buf:
            cost = self.frame_air_s(len(raw))
            if s.tx_s + cost > s.budget + 1e-9:
                s.buf, s.buf_from = [], None
                return self._finish("failed", "The relay's time on the air for this check-in ran out")
            s.tx_s += cost
            s.frames += 1
            s.mine.append(raw)
            self._send(raw)
            self._events.append(("frame", {"dir": "tx", "text": describe(ax25.decode(raw)), "raw": raw.hex(),
                                           "t": self.wall()}))
        s.buf, s.buf_from = [], None
        s.handed_t = s.on_air_t = None
        self._progress()

    def _heard(self, m, f):
        s = self.s
        s.rx_s += self.frame_air_s(mf.AX25_HEAD + HEAD_LEN + len(m["body"]) + 14 * len(f.digis))
        s.last_heard, s.heard = self.now(), True
        s.expect = s.last_heard + m["left"] * self.frame_s + QUIET_S

    def _take(self, m):
        """A piece of one of their emails, either side"""
        s = self.s
        if len(m["body"]) <= 4:
            return
        num, idx = struct.unpack_from(">HH", m["body"], 0)
        i = s.inn.get(num)
        if i is None or i.done:
            return
        i.add(idx, m["body"][4:])
        if not i.missing():
            if crc(i.blob()) == i.crc:
                i.done = True
                (self._keep_in if s.role == "field" else self._home_got)(i)
            else:
                i.got.clear()       # damaged somewhere: all of it again
        self._progress()

    def _report(self, body):
        """Their O: its flags, and their report on our emails"""
        s = self.s
        s.their_flags = body[0] if body else 0
        for num, state, miss in parse_report(body[1:]):
            o = s.out.get(num)
            if o is None or o.acked:
                continue
            if state == 0:
                o.acked = True
                o.again.clear()
                if s.role == "field":
                    self._at_home(o)
            elif state == 1:
                o.again |= {k for k in miss if 0 <= k < o.next}
            elif state == 2:
                o.again |= set(range(o.next))
        self._progress()

    # --- the clock ---
    def tick(self):
        s = self.s
        if s is None:
            return
        now = self.now()
        if s.role == "relay":
            if s.buf and now >= s.expect:
                self._relay_send()      # the turn's last frames didn't reach us: what did goes on
            elif not s.mine and not s.buf and (s.ending or now - s.seen >= RELAY_IDLE_S):
                self._finish("done", None if s.ending else "Nothing more heard of it")
            return
        if s.role == "home":
            if now - max(s.last_heard, s.seen) >= (RELAY_IDLE_S if s.via else IDLE_S):
                self._finish("done" if all(i.done for i in s.inn.values()) else "stopped",
                             "The field station went quiet")
            elif s.heard and not s.mine and s.listed is not None and now >= s.expect:
                self._home_gone()
                self._home_turn()       # the field's O was lost: its turn is over
            return
        if s.closing:
            if not s.mine:
                self._finish(*s.closing)    # the bye is with the radio
            return
        if s.mine:
            return                      # our turn still going to the radio
        if s.on_air_t is None:
            if s.handed_t is None or now - s.handed_t < HANDED_S:
                return
            s.on_air_t = now
        if s.heard:
            if now >= s.expect:
                self._field_turn()      # the home's O was lost: its turn is over
        elif not s.via:
            if now - s.on_air_t >= WAIT_S:
                self._again("No answer from the home station: is it on, %s, and in range?" % (
                    "on the mail channel" if self.link == "fm" else
                    "on the link's channel, with its mail set to the 70 cm link too" if self.link == "70cm" else
                    "on the same DMR channel, with its mail set to DMR data too"))
        # Through the relay: it passes our turn on, the home answers, it passes that on, each in its own time
        elif s.home_end is not None:
            if now >= s.home_end + WAIT_S:
                self._again("The relay didn't pass the home station's answer on")
        elif s.relay_end is not None:
            if now >= s.relay_end + WAIT_S + HOME_TURN_S:
                self._again("No answer from the home station through the relay: is it on, on the mail channel, and "
                            "in the relay's range?")
        elif now - s.on_air_t >= WAIT_S:
            self._again("No answer from the relay: is it on, on the mail channel, and in range?")


def _calls(digis):
    """A path's callsigns, without their has-been-repeated bits"""
    return [tuple(d[:2]) for d in digis]


def split_rest(text, limit):
    import mail_filter
    return mail_filter.split_text(text, limit)


def save_atts(folder, atts):
    """An email's attachments as files in folder: photos as the WebP they came as, other files unpacked. -> their list
    for the store"""
    os.makedirs(folder, exist_ok=True)
    out = []
    for k, a in enumerate(atts):
        name = mf.clean_name(a["name"])
        data = a["data"]
        if a["kind"] == "file":
            try:
                data = mf.unpack_file(data)
            except mf.FormatError:
                continue
        fn = "%d-%s" % (k, name)
        with open(os.path.join(folder, fn), "wb") as f:
            f.write(data)
        out.append({"name": name, "kind": a["kind"], "file": fn, "bytes": len(data), "sent_bytes": len(a["data"])})
    return out
