# radio_aprs.py - the radio's own APRS beacon, sent from the Pi's APRS page: Tropo's debug link (APRS 0x11:
# Send now and SET, docs/spec/debuglink.md 3.16; its state in the GET_VIEW sections aprs and aprs_set). The beacon goes
# the way the radio's Tools > APRS > Send position now sends it: on the radio's APRS frequency, whatever channel it is
# on (it tunes there, waits for a clear channel, sends, then goes back to the channel exactly as it was), at its APRS
# power, with its symbol, comment and path. The page picks the SSID and the weather in it first; the radio keeps them.
#
# Before asking, the Pi reads the radio's APRS frequency: New Zealand's 144.575 MHz (or 432.575 on 70 cm), or nothing
# goes. radio_packet.py's driver runs it on radio_link's thread, one exchange at a time.

import struct
import time

GET_VIEW, APRS = 0x09, 0x11
SEC_APRS, SEC_APRS_SET = 13, 14
OP_SEND_NOW, OP_SET = 1, 5
F_REGION, F_SSID, F_WX = 1, 3, 27
REGION_NZ = 3
APRS_HZ = (144575000, 432575000)        # New Zealand's APRS channels: 2 m (its region's in the radio) and 70 cm
HZ_NEAR = 2500
WX = {"comment": 0, "off": 1, "station": 2}     # the radio's Send weather: in the beacon, off, a weather station
WX_NAME = {v: k for k, v in WX.items()}
VIEW_EVERY_S = 15.0                     # the radio's APRS state read this often for the page
FOLLOW_S = 1.0                          # and this often while a beacon asked for is on its way
WATCH_S = 45.0                          # how long that is followed: a busy channel is tried again within it
BLOCK = {"no_call": "The radio has no callsign: set it in Tools > APRS",
         "no_freq": "The radio has no APRS frequency: set it in Tools > APRS",
         "not_amateur": "The radio's APRS frequency isn't in an amateur band",
         "no_position": "The radio has no position yet: wait for a GPS fix",
         "no_afsk": "This radio can't send APRS tones",
         "radio_off": "The radio is turned off: turn it on in its settings"}
FAIL = {"busy": "the channel stayed busy", "aborted": "it was stopped (PTT, or the channel changed)",
        "no_key": "the transmitter didn't key", "no_afsk": "the tones wouldn't start",
        "timeout": "the tones didn't finish"}


def parse_view(data):
    """A GET_VIEW answer: the radio's clock (ms u32), the next section u8, then key=value lines. (ms, {key: value})"""
    if len(data) < 5:
        return 0, {}
    ms = struct.unpack_from("<I", data, 0)[0]
    out = {}
    for line in bytes(data[5:]).decode("utf-8", "replace").splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k] = v
    return ms, out


def freq_ok(hz):
    return any(abs(hz - h) <= HZ_NEAR for h in APRS_HZ)


def over_link(v):
    """The radio's APRS goes over its own link, on the link's channel (a LilyGO radio's): 144.575 isn't its business"""
    return v.get("aprs.way") == "link"


def blocked(v):
    """What keeps the radio from sending its position, in words (None: nothing does). A LilyGO radio has no Tools menu"""
    why = v.get("aprs.block")
    return "The radio has no callsign: set it in its settings" if why == "no_call" and over_link(v) else BLOCK.get(why)


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class Control:
    """request(cmd, payload) is radio_link's request (raising link_error, and no_answer when the radio is gone);
    status(**kw) the bridge's status file: aprs_radio (the radio's APRS as the page shows it) and aprs_beacon (how the
    one asked for went)"""

    def __init__(self, request, status, log, now=time.monotonic, wall=time.time, link_error=Exception, no_answer=None):
        self.request, self.status, self.log, self.now, self.wall = request, status, log, now, wall
        self.link_error, self.no_answer = link_error, no_answer
        self.view, self.view_ms, self.view_t = None, 0, 0.0
        self.next_view = 0.0
        self.ask = None                 # what the page asked: ("aprs_beacon", {ssid, wx}) or ("aprs_region", {})
        self.watch = None               # a beacon on its way: the radio's counters when it was asked for
        self.result = None

    def reset(self, radio):
        """The radio found (its id) or gone (None)"""
        self.view, self.watch, self.ask = None, None, None
        self.next_view = 0.0
        if radio is None:
            self.status(aprs_radio=None)

    def command(self, kind, arg):
        self.ask = (kind, dict(arg or {}))      # the newest wins

    def due(self, now):
        return self.ask is not None or now >= self.next_view or (self.watch is not None and now >= self.watch["next"])

    def step(self, now):
        if self.ask is not None:
            kind, arg = self.ask
            self.ask = None
            try:
                if kind == "aprs_beacon":
                    self._beacon(arg, now)
                elif kind == "aprs_region":
                    self._set(F_REGION, REGION_NZ)
                    self._read(now)
                    self._result("done", note="The radio's APRS frequency is New Zealand's 144.575 MHz now")
            except ValueError as e:
                self._result("refused", error=str(e))
            except self.link_error as e:
                if self.no_answer is not None and isinstance(e, self.no_answer):
                    raise
                self._result("refused", error=self._why(e))
            return
        try:
            self._read(now)
        except self.link_error as e:
            if self.no_answer is not None and isinstance(e, self.no_answer):
                raise
            self.log("APRS view:", e)
            return
        if self.watch is not None:
            self._follow(now)

    # --- the radio's APRS state ---
    def _view(self, section):
        return parse_view(self.request(GET_VIEW, bytes([section])))

    def _read(self, now):
        self.next_view = now + (FOLLOW_S if self.watch is not None else VIEW_EVERY_S)     # first: a failure waits too
        ms, v = self._view(SEC_APRS)
        if v.get("aprs.built") == "1":
            v.update(self._view(SEC_APRS_SET)[1])
        self.view, self.view_ms, self.view_t = v, ms, self.wall()
        self.status(aprs_radio=self.summary())

    def summary(self):
        """The radio's APRS as the page shows it"""
        v = self.view or {}
        if v.get("aprs.built") != "1":
            return {"built": False, "updated": self.view_t}
        hz = _int(v.get("aprs.freq_hz"))
        last_ms = _int(v.get("aprs.last_ms"))
        wx = v.get("set.aprs_wx")
        return {"built": True, "call": v.get("aprs.call") or None, "freq_hz": hz, "freq_ok": over_link(v) or freq_ok(hz),
                "link": over_link(v),
                "block": v.get("aprs.block", "ok"), "block_text": blocked(v),
                "position": v.get("aprs.pos_valid") == "1", "ssid": _int(v.get("set.aprs_ssid")),
                "wx": WX_NAME.get(_int(wx, -1)) if wx is not None else None, "wx_settable": wx is not None,
                "auto": v.get("set.aprs_tx") == "1", "symbol": v.get("set.aprs_symbol"), "path": v.get("set.aprs_path"),
                "last_t": self.view_t - (self.view_ms - last_ms) / 1000.0 if last_ms and self.view_ms >= last_ms else None,
                "last_why": v.get("aprs.last_why"), "last_info": v.get("aprs.last_info") or None,
                "sending": self.watch is not None, "updated": self.view_t}

    # --- a beacon ---
    def _set(self, field, value):
        self.request(APRS, struct.pack("<BBI", OP_SET, field, value & 0xFFFFFFFF))

    def _beacon(self, arg, now):
        self._read(now)                         # the radio as it is now, not 15 s ago
        v = self.view
        if v.get("aprs.built") != "1":
            raise ValueError("The radio's firmware has no APRS")
        hz = _int(v.get("aprs.freq_hz"))
        if not over_link(v) and not freq_ok(hz):
            raise ValueError("The radio's APRS frequency is %.3f MHz, not New Zealand's 144.575: nothing went"
                             % (hz / 1e6))
        if blocked(v):
            raise ValueError(blocked(v))
        ssid = arg.get("ssid")
        if ssid is not None and str(ssid) != v.get("set.aprs_ssid"):
            self._set(F_SSID, int(ssid))
        wx = arg.get("wx")
        if wx is not None:
            if "set.aprs_wx" not in v:
                raise ValueError("The radio's firmware can't take the weather choice from here: update Tropo "
                                 "(More > Firmware)")
            if str(WX[wx]) != v["set.aprs_wx"]:
                self._set(F_WX, WX[wx])
        counts = {k: _int(v.get("aprs." + k)) for k in ("rf_sent", "rf_failed", "rf_busy", "dmr_sent")}
        self.request(APRS, bytes([OP_SEND_NOW]))
        self.watch = dict(counts, until=now + WATCH_S, next=now + FOLLOW_S)
        self.log("APRS: a beacon asked for (SSID %s, weather %s)" % (ssid, wx))
        self._result("sending")
        self._read(now)

    def _follow(self, now):
        """The beacon asked for: sent, failed, or waiting for a clear channel, by the radio's counters"""
        w, v = self.watch, self.view or {}
        w["next"] = now + FOLLOW_S
        if _int(v.get("aprs.rf_sent")) > w["rf_sent"] or _int(v.get("aprs.dmr_sent")) > w["dmr_sent"]:
            self.watch = None
            self._result("sent", info=v.get("aprs.last_info") or None)
        elif _int(v.get("aprs.rf_failed")) > w["rf_failed"]:
            self.watch = None
            fail = v.get("aprs.rf_fail")
            self._result("failed", error="It didn't go: " + FAIL.get(fail, fail or "the radio didn't say why") +
                         ". The radio tries again in 15 s")
        elif now >= w["until"]:
            self.watch = None
            self._result("unknown", error="The radio hasn't said it went")
        elif _int(v.get("aprs.rf_busy")) > w["rf_busy"]:
            self._result("waiting", note="The channel is busy: the radio waits for it to clear")
        if self.watch is None:
            self.next_view = now + VIEW_EVERY_S
            self.status(aprs_radio=self.summary())

    def _result(self, state, error=None, note=None, info=None):
        self.result = {"state": state, "error": error, "note": note, "info": info, "t": self.wall()}
        self.status(aprs_beacon=self.result)

    @staticmethod
    def _why(e):
        return {"refused": "The radio wouldn't send it now (no callsign, no position, or its APRS can't send)",
                "bad argument": "The radio's firmware doesn't take that setting: update Tropo",
                "unavailable": "The radio's firmware doesn't have it: update Tropo",
                "unknown command": "The radio's firmware has no APRS over the cable: update Tropo"
                }.get(str(e), "The radio said: %s" % e)
