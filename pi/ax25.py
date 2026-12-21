# ax25.py - AX.25 2.2 frames as packet radio uses them: callsigns, the address field, the control field's frame types
# (I, S and U frames of connected mode, UI frames of unproto and APRS) and a monitor line for each frame. The radio
# passes frames through as they are (the firmware's docs/spec/packet.md): no FCS here, the radio adds and checks it.

import re

PID_NONE = 0xF0             # no layer 3: text
MAX_DIGIS = 8
MODULO = 8

# Frame types: S frames by their low four bits, U frames by the control byte without the P/F bit
RR, RNR, REJ, SREJ = 0x01, 0x05, 0x09, 0x0D
SABM, SABME, DISC, DM, UA, FRMR, UI, XID, TEST = 0x2F, 0x6F, 0x43, 0x0F, 0x63, 0x87, 0x03, 0xAF, 0xE3
S_NAMES = {RR: "RR", RNR: "RNR", REJ: "REJ", SREJ: "SREJ"}
U_NAMES = {SABM: "SABM", SABME: "SABME", DISC: "DISC", DM: "DM", UA: "UA", FRMR: "FRMR", UI: "UI", XID: "XID",
           TEST: "TEST"}

CALL_RE = re.compile(r"^([A-Z0-9]{1,6})(?:-(\d{1,2}))?$")


class FrameError(ValueError):
    pass


def parse_call(text):
    """ "zl1abc-7" -> ("ZL1ABC", 7); raises FrameError for anything that isn't an AX.25 address"""
    m = CALL_RE.match(str(text).strip().upper())
    if not m or (m.group(2) is not None and int(m.group(2)) > 15):
        raise FrameError("not a callsign: %r" % text)
    return m.group(1), int(m.group(2) or 0)


def call_text(call, ssid):
    return call if ssid == 0 else "%s-%d" % (call, ssid)


def same_call(a, b):
    """The same station, SSID and all ("ZL1ABC" and "ZL1ABC-0" are)"""
    try:
        return parse_call(a) == parse_call(b)
    except FrameError:
        return False


class Frame:
    """One frame. dst, src: (call, ssid); digis: [(call, ssid, repeated)]; command: True for a command (the
    destination's C bit set), False for a response; control: the control byte; pid: for I and UI frames; info: bytes"""

    def __init__(self, dst, src, control, info=b"", pid=None, digis=(), command=True):
        self.dst, self.src = dst, src
        self.digis = [tuple(d) if len(d) == 3 else (d[0], d[1], False) for d in digis]
        self.control = control & 0xFF
        self.pid = pid if pid is not None else (PID_NONE if self.has_pid() else None)
        self.info = bytes(info)
        self.command = command

    # --- the control field ---
    def is_i(self):
        return self.control & 1 == 0

    def is_s(self):
        return self.control & 3 == 1

    def is_u(self):
        return self.control & 3 == 3

    def has_pid(self):
        return self.is_i() or (self.is_u() and self.u_type() == UI)

    def u_type(self):
        return self.control & ~0x10 & 0xFF

    def s_type(self):
        return self.control & 0x0F

    @property
    def pf(self):
        return bool(self.control & 0x10)

    @property
    def ns(self):
        return (self.control >> 1) & 7

    @property
    def nr(self):
        return (self.control >> 5) & 7

    def kind(self):
        """ "I", "RR", "SABM" ..."""
        if self.is_i():
            return "I"
        if self.is_s():
            return S_NAMES.get(self.s_type(), "S?")
        return U_NAMES.get(self.u_type(), "U?")

    @property
    def path(self):
        return [call_text(c, s) for c, s, _ in self.digis]

    def __repr__(self):
        return "<Frame %s>" % monitor(self)


# --- Building control bytes ---
def i_control(ns, nr, p=False):
    return (nr & 7) << 5 | (0x10 if p else 0) | (ns & 7) << 1


def s_control(kind, nr, pf=False):
    return (nr & 7) << 5 | (0x10 if pf else 0) | kind


def u_control(kind, pf=False):
    return kind | (0x10 if pf else 0)


# --- Bytes ---
def _addr(call, ssid, top, last):
    if not re.fullmatch(r"[A-Z0-9]{1,6}", call) or not 0 <= ssid <= 15:
        raise FrameError("not a callsign: %s-%s" % (call, ssid))
    b = bytes((ord(c) << 1) for c in call.ljust(6))
    return b + bytes([0x60 | (0x80 if top else 0) | (ssid << 1) | (1 if last else 0)])


def encode(f):
    """A frame to bytes (no FCS)"""
    if len(f.digis) > MAX_DIGIS:
        raise FrameError("more than 8 digipeaters")
    out = _addr(f.dst[0], f.dst[1], f.command, False)
    out += _addr(f.src[0], f.src[1], not f.command, not f.digis)
    for i, (c, s, h) in enumerate(f.digis):
        out += _addr(c, s, h, i == len(f.digis) - 1)
    out += bytes([f.control])
    if f.has_pid():
        out += bytes([f.pid if f.pid is not None else PID_NONE]) + f.info
    return out


def _get_addr(b):
    chars = []
    for i in range(6):
        if b[i] & 1:
            raise FrameError("extension bit in a callsign")
        ch = chr(b[i] >> 1)
        if ch == " ":
            if any((b[k] >> 1) != 0x20 for k in range(i, 6)):
                raise FrameError("characters after the padding")
            break
        if not ("A" <= ch <= "Z" or "0" <= ch <= "9"):
            raise FrameError("not a callsign character")
        chars.append(ch)
    if not chars:
        raise FrameError("empty callsign")
    return "".join(chars), (b[6] >> 1) & 0x0F, bool(b[6] & 0x80)


def decode(data):
    """Bytes (no FCS) to a Frame; raises FrameError for anything but 2 to 10 addresses and a control byte"""
    data = bytes(data)
    addrs, i = [], 0
    while True:
        if i + 7 > len(data) or len(addrs) >= 2 + MAX_DIGIS:
            raise FrameError("no end to the address field")
        addrs.append(_get_addr(data[i:i + 7]))
        i += 7
        if data[i - 1] & 1:
            break
    if len(addrs) < 2 or i >= len(data):
        raise FrameError("too short")
    (dc, ds, dbit), (sc, ss, sbit) = addrs[0], addrs[1]
    control = data[i]
    f = Frame((dc, ds), (sc, ss), control, digis=[(c, s, h) for c, s, h in addrs[2:]], command=dbit and not sbit)
    rest = data[i + 1:]
    if f.has_pid():
        if not rest:
            raise FrameError("no PID")
        f.pid, f.info = rest[0], rest[1:]
    else:
        f.pid, f.info = None, rest
    return f


def text_of(info):
    """An information field as text for a person: Latin-1, line breaks as they are, other control characters dropped"""
    s = bytes(info).decode("latin-1")
    return "".join(ch for ch in s if ch in "\r\n\t" or ord(ch) >= 32)


def monitor(f):
    """The monitor line a TNC shows: "ZL2BBS-1>ZL1ABC,WIDE1-1*: <I C S0 R1 P> text" """
    path = ""
    last = max([k for k, d in enumerate(f.digis) if d[2]], default=-1)
    for k, (c, s, h) in enumerate(f.digis):
        path += "," + call_text(c, s) + ("*" if k == last else "")
    cr = "C" if f.command else "R"
    if f.is_i():
        ctl = "I %s S%d R%d" % (cr, f.ns, f.nr)
    elif f.is_s():
        ctl = "%s %s R%d" % (f.kind(), cr, f.nr)
    else:
        ctl = "%s %s" % (f.kind(), cr)
    if f.pf:
        ctl += " P" if f.command else " F"
    text = text_of(f.info).replace("\r\n", "\n").replace("\r", "\n").rstrip("\n").replace("\n", " | ")
    return "%s>%s%s: <%s>%s" % (call_text(*f.src), call_text(*f.dst), path, ctl, " " + text if text else "")


def reply_path(f):
    """The digipeaters back to a frame's sender: its path reversed, as AX.25 asks, without the repeated marks"""
    return [(c, s, False) for c, s, _ in reversed(f.digis)]


def parse_path(text):
    """ "ZL2DIG,WIDE1-1" or "via ZL2DIG ZL3DIG" -> [(call, ssid, False)]"""
    words = [w for w in re.split(r"[\s,]+", str(text).strip()) if w and w.lower() != "via"]
    if len(words) > MAX_DIGIS:
        raise FrameError("at most 8 digipeaters")
    return [parse_call(w) + (False,) for w in words]
