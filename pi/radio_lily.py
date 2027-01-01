# radio_lily.py - a LilyGO radio with Tropo on it on the USB cable, in the DM-32UV's place, for radio_link.py (the
# cable's one owner): the T-Beam Supreme, the T-Deck, the T-Display P4 and the relay on a T3-S3 (the firmware's docs/cable.md). It speaks the
# DM-32UV's debug link, so the GPS copy, APRS and packet are as with one. Two things are its own:
#
#   the link   such a radio runs the whole of it by itself, at whatever level each station takes, all the time it is on
#              (LINK_MSG in its VERSION features). A message or a file is handed to it whole, and what comes is fetched
#              from it whole; it keeps up to 40 messages (1 MB) that came while nothing was on the cable. Engine here
#              stands in for tlink.Engine in radio_tlink.Driver
#   itself     its settings and its state (BOARD): Control reads them for the page, and changes the ones asked for
#
# What it is called, which radio is in it and which bands that one covers all come from the radio. So do the settings that
# only it has ("own": groups of rows that say themselves what they are), and which of them there are: own_ok() goes by that.
#
# LilyGO sells the T-Deck with a radio for 433 MHz or with one for 868 and 915 MHz, and its firmware is told which it is: that is
# one of its settings, so what is inside it can become another while it is here (Control._read).
#
# A T-Beam's or a T-Deck's USB is its processor's own. The T-Display P4 has a USB serial chip before it, a CH343P: its port has a speed,
# which starts at 115200 and is put up once the radio has answered (speed_up), and its two control lines go straight to the
# processor's reset (RTS) and to its BOOT button (DTR), so both have to stay off (bare_lines).

import collections
import json
import os
import struct
import time

import tlink

FEATURE_LINK, FEATURE_BOARD, FEATURE_SKY = "LINK_MSG", "BOARD", "SKY"
OP_BEGIN, OP_DATA, OP_GO, OP_JOBS, OP_CANCEL, OP_NEXT, OP_TAKE, OP_COMING, OP_PEERS, OP_SEEN = range(16, 26)
PIECE = 1000                # bytes of a message in one request (the radio takes 1024)
TURN = 24                   # pieces moved in one turn: the cable has other work too
JOBS_S = 0.3                # ours are going: how they stand, this often
COMING_S = 0.5              # one is coming in: how much of it is there
PEERS_S = 5.0               # the stations heard
RETRY_S = 0.5               # the radio's queue full: offered again after this
RESTARTS = 3                # a message broken off while it was handed over (the radio started again): from its start, this often
CODE_OK, CODE_BUSY = 0, 9   # the radio's answer to a message offered (its firmware's companion.h); others come with a sentence
ST_QUEUED, ST_SENDING, ST_SENT, ST_DELIVERED, ST_FAILED, ST_NO_AIR = range(6)

BOARD = 0x70
B_GET, B_PUT, B_HOST, B_TIME, B_SPEED = range(5)
STATE_S = 5.0               # its battery, its GPS: read this often
SETTINGS_S = 60.0           # its settings, in case they are changed on the radio itself
SKY_S = 1.0                 # what its GPS hears, satellite by satellite: this often while somebody looks at it, and else not at all
START_BAUD = 115200         # where a port that has a speed starts, and what it goes back to by itself
BAUDS = (921600, 460800, 230400)
FAST_BAUD = 3000000         # a T-Beam's USB has no baud rate: any will do, and the programs that reckon by it don't wait
BARE = (0x1A86, 0x55D3)     # the CH343P of a T-Display P4


def bare_lines(vid, pid):
    """Whether a port's DTR and RTS have to stay off: on a T-Display P4 they are its BOOT button and its reset, with nothing
    between. (A programming cable with the same chip in it does without them)"""
    return (vid, pid) == BARE


def speed_up(request, ser, most, ping, log, link_error, no_answer):
    """The port of a radio that has a speed (its VERSION says how fast it goes: baud_max), put up to the fastest of BAUDS that
    it does. It is asked at the old speed and changes when its answer has gone. False: it isn't heard at the new one (a chip or
    a cable that can't). Both ends are then at the old one again: the radio goes back by itself, 2.5 s after it changed"""
    fast = next((b for b in BAUDS if b <= most), None)
    if fast is None:
        return True
    try:
        request(BOARD, struct.pack("<BI", B_SPEED, fast))
    except no_answer:
        raise
    except link_error as ex:        # it won't: it goes on as it is
        log("The radio's port stays at %d baud: %s" % (START_BAUD, ex))
        return True
    ser.baudrate = fast
    for _ in range(2):              # (what was on its way as the speed changed can spoil the first)
        try:
            request(ping, b"fast")
            return True
        except no_answer:
            pass
    ser.baudrate = START_BAUD
    log("The radio isn't heard at %d baud: it stays at %d" % (fast, START_BAUD))
    return False


def own_rows(settings):
    """The settings that only this radio has, by their name: {"id": the row, as the radio gave it}"""
    return {r["id"]: r for g in (settings or {}).get("own") or [] for r in g.get("rows") or [] if isinstance(r, dict) and "id" in r}


def own_ok(row, v):
    """Whether v can be a value of that row: a switch's, a slider's, one of its choices, words no longer than it takes (a place is some
    too, and a secret is a password, which the radio takes and doesn't give back)"""
    kind = row.get("kind")
    if kind == "switch":
        return isinstance(v, bool)
    if kind in ("text", "place", "secret"):
        return isinstance(v, str) and v.isprintable() and len(v.encode("utf-8", "replace")) <= row.get("max", 0)
    if not isinstance(v, int) or isinstance(v, bool):
        return False
    return row.get("min", 0) <= v <= row.get("max", 0) if kind == "range" else kind == "choice" and any(o[0] == v for o in row.get("options") or [])


def call10(b):
    return bytes(b).split(b"\0")[0].decode("ascii", "replace")


class Engine:
    """tlink.Engine's place for a radio that runs the link itself: the same messages in and out, the same events. due()
    and step() are radio_tlink.Driver's turn with the radio; req(payload) is its LINK request"""

    def __init__(self, now=time.monotonic, link_error=Exception, no_answer=None):
        self.now, self.link_error, self.no_answer = now, link_error, no_answer
        self.mycall, self.blocks = "", tlink.BURST_BLOCKS
        self.out = collections.OrderedDict()    # handle -> one of ours
        self.next_handle = int.from_bytes(os.urandom(3), "big") + 1     # the radio's number for it too
        self.taken = 0              # what came, up to this number, is safe here
        self.held = 0               # messages waiting on the radio
        self.coming = False
        self.rx = None              # the one being fetched
        self.peers, self.fits, self.fits_new = [], {}, None
        self.next_jobs = self.next_coming = self.next_peers = 0.0
        self.seen = False           # the page has been looked at: the radio's own list is told
        self._events = []

    # --- radio_tlink.Driver's side, as tlink.Engine has it ---
    def set_call(self, call):
        self.mycall = call or ""

    def send(self, dst, ptype, data, reliable=True, air_max=None):
        dst = tlink.norm_call(dst)
        if not data or len(data) > tlink.MAX_MSG:
            raise ValueError("A message is 1 byte to %d KB" % (tlink.MAX_MSG // 1024))
        handle = self.next_handle
        self.next_handle += 1
        self.out[handle] = {"dst": dst, "ptype": ptype, "data": bytes(data), "reliable": reliable and dst != tlink.CALL_ALL,
                            "air_max": tlink.AIR_MAX_S if air_max is None else min(air_max, tlink.AIR_MAX_S),
                            "at": None, "handed": False, "state": None, "done": 0, "air": 0.0, "stop": None, "told": False,
                            "wait": 0.0, "again": 0}
        return handle

    def cancel(self, handle, why="Stopped"):
        m = self.out.get(handle)
        if m is None:
            return
        if not m["handed"]:
            self._end(handle, tlink.FAILED, why)
        else:
            m["stop"] = why

    def stop_all(self, why):
        for handle in list(self.out):
            self._end(handle, tlink.FAILED, why)
        self.held, self.rx, self.coming = 0, None, False

    def busy(self):
        return bool(self.out)

    def tick(self):
        pass

    def events(self):
        ev, self._events = self._events, []
        return ev

    def peer_list(self, max_age_s=3600.0):
        return [p for p in self.peers if p["age"] <= max_age_s]

    def _progress(self, handle, state, error=None):
        m = self.out[handle]
        self._events.append(("progress", handle, state, m["done"], len(m["data"]), error, round(m["air"], 1)))

    def _end(self, handle, state, error=None):
        self._progress(handle, state, error)
        del self.out[handle]

    # --- the radio's turn ---
    def polled(self, held, coming):
        """What the radio's POLL says waits for us, and whether something is coming in"""
        self.held, self.coming = held, bool(coming)

    def _todo(self, now):
        for h, m in self.out.items():
            if m["stop"] and not m["told"]:
                return "stop", h
            if not m["handed"] and now >= m["wait"]:
                return "hand", h
        if self.held or self.rx is not None:
            return "fetch", None
        if self.seen:
            return "seen", None
        if self.out and now >= self.next_jobs:
            return "jobs", None
        if self.coming and now >= self.next_coming:
            return "coming", None
        if now >= self.next_peers:
            return "peers", None
        return None, None

    def due(self, now):
        return self._todo(now)[0] is not None

    def step(self, now, req):
        what, h = self._todo(now)
        if what == "stop":
            self.out[h]["told"] = True
            try:
                req(struct.pack("<BI", OP_CANCEL, h))
            except self.link_error as ex:
                if self.no_answer is not None and isinstance(ex, self.no_answer):
                    raise           # (refused: it had just ended)
            self.next_jobs = now
        elif what == "hand":
            self._hand(h, now, req)
        elif what == "fetch":
            self._fetch(req)
        elif what == "seen":
            self.seen = False
            req(bytes([OP_SEEN]))
        elif what == "jobs":
            self._jobs(now, req)
        elif what == "coming":
            self._coming(now, req)
        elif what == "peers":
            self._peers(now, req)

    def _hand(self, h, now, req):
        """One of ours handed over: what it is, its bytes in pieces, then go. The radio says no at either end of it, with
        its reason, where it can't go"""
        m = self.out[h]
        try:
            if m["at"] is None:
                r = req(struct.pack("<BIBBIII", OP_BEGIN, h, m["ptype"], 1 if m["reliable"] else 0, int(m["air_max"] * 1000),
                                    len(m["data"]), tlink.binascii.crc32(m["data"]) & 0xFFFFFFFF) + m["dst"].encode("ascii"))
                if not self._took(h, r, now):
                    return
                m["at"] = 0
            for _ in range(TURN):
                if m["at"] >= len(m["data"]):
                    break
                piece = m["data"][m["at"]:m["at"] + PIECE]
                req(struct.pack("<BI", OP_DATA, m["at"]) + piece)
                m["at"] += len(piece)
            if m["at"] < len(m["data"]):
                return
            if self._took(h, req(bytes([OP_GO])), now):
                m["handed"] = True
                self.next_jobs = now + JOBS_S / 3
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise
            m["at"], m["again"] = None, m["again"] + 1      # it lost its place (the radio started again): once more
            m["wait"] = now + RETRY_S
            if m["again"] >= RESTARTS:
                self._end(h, tlink.FAILED, "The radio didn't take it (%s)" % ex)

    def _took(self, h, r, now):
        code = r[0] if r else CODE_BUSY
        if code == CODE_OK:
            return True
        if code == CODE_BUSY:
            self.out[h]["wait"], self.out[h]["at"] = now + RETRY_S, None
        else:
            self._end(h, tlink.FAILED, bytes(r[1:]).decode("utf-8", "replace") or "The radio didn't take it")
        return False

    def _jobs(self, now, req):
        self.next_jobs = now + JOBS_S
        d = req(bytes([OP_JOBS]))
        there = {}
        for i in range(d[0]):
            h, state, level, done, total, air = struct.unpack_from("<IBBIII", d, 1 + 18 * i)
            there[h] = (state, level, done, total, air / 1000.0)
        for h, m in list(self.out.items()):
            if not m["handed"]:
                continue
            if h not in there:
                self._end(h, tlink.FAILED, "The radio started again before it had gone")
                continue
            state, _level, done, _total, air = there[h]
            was = (m["state"], m["done"], round(m["air"], 1))
            m.update(state=state, done=done, air=air)
            if state in (ST_QUEUED, ST_SENDING):
                if (state, done, round(air, 1)) != was:
                    self._progress(h, tlink.SENDING)
            elif state == ST_DELIVERED:
                m["done"] = len(m["data"])
                self._end(h, tlink.DELIVERED)
            elif state == ST_SENT:
                self._end(h, tlink.SENT)
            elif state == ST_NO_AIR:
                self._end(h, tlink.FAILED, "Stopped: the rest wouldn't fit in %s on the air" % tlink.AIR_MAX_TEXT
                          if m["air_max"] >= tlink.AIR_MAX_S else tlink.OUT_OF_AIR)
            else:
                self._end(h, tlink.FAILED, m["stop"] or "%s didn't acknowledge it" % m["dst"])

    def _fetch(self, req):
        """What came, the oldest first, some of it a turn. The radio forgets one once we say we have it: at the turn after
        the one that handed it on"""
        if self.rx is None:
            d = req(struct.pack("<BI", OP_NEXT, self.taken))
            self.held = d[0]
            if not d[0]:
                return
            seq, ptype, level, rssi, age, total = struct.unpack_from("<IBBhII", d, 1)
            self.rx = {"seq": seq, "ptype": ptype, "level": level, "rssi": rssi, "age": age, "total": total,
                       "src": call10(d[17:27]), "dst": call10(d[27:37]), "buf": bytearray()}
        r = self.rx
        for _ in range(TURN):
            if len(r["buf"]) >= r["total"]:
                break
            try:
                r["buf"] += req(struct.pack("<BII", OP_TAKE, r["seq"], len(r["buf"])))
            except self.link_error:
                self.rx = None          # pushed out by newer ones meanwhile: whichever is next then
                raise
        if len(r["buf"]) >= r["total"]:
            self.taken, self.rx, self.next_peers = r["seq"], None, 0.0      # (who sent it is on the radio's list by now)
            self._events.append(("deliver", r["src"], r["dst"], r["ptype"], bytes(r["buf"]), r["seq"], r["age"]))

    def _coming(self, now, req):
        self.next_coming = now + COMING_S
        d = req(bytes([OP_COMING]))
        for i in range(d[0]):
            ptype, done, total = struct.unpack_from("<BII", d, 1 + 19 * i)
            self._events.append(("receiving", call10(d[1 + 19 * i + 9:1 + 19 * i + 19]), i, done, total, ptype))

    def _peers(self, now, req):
        self.next_peers = now + PEERS_S
        d = req(bytes([OP_PEERS]))
        self.fits_new = struct.unpack_from("<I", d, 1)[0]
        peers, fits = [], {}
        for i in range(d[0]):
            at = 5 + 22 * i
            call = call10(d[at:at + 10])
            top, level, rssi, age, most = struct.unpack_from("<BBhII", d, at + 10)
            peers.append({"call": call, "top": top, "level": level, "age": age, "rssi": rssi, "name": tlink.level_name(top)})
            fits[call] = most
        self.peers, self.fits = sorted(peers, key=lambda p: p["age"]), fits


class Control:
    """The radio's own settings and state, for the page: request(cmd, payload) is radio_link's request; status(**kw) the
    bridge's status file: board (None with no such radio on the cable). battery: this computer runs on one, so the radio
    isn't to charge itself from it; clock_ok(): this computer's clock is right, for a radio whose GPS has no fix"""

    def __init__(self, request, status, log, now=time.monotonic, wall=time.time, link_error=Exception, no_answer=None,
                 battery=False, clock_ok=lambda: False, looked=lambda: False):
        self.request, self.status, self.log, self.now, self.wall = request, status, log, now, wall
        self.link_error, self.no_answer, self.battery, self.clock_ok, self.looked = link_error, no_answer, battery, clock_ok, looked
        self.radio = None
        self.settings = self.state = None
        self.asks = collections.deque()
        self.result = None
        self.hello = False
        self.next_state = self.next_settings = self.next_sky = 0.0
        self.sky = self.told_sky = False

    def reset(self, radio, features=None, about=None):
        """radio_link found the radio (its id, its features, what its VERSION says of it) or lost it (None)"""
        self.radio = radio if radio is not None and FEATURE_BOARD in (features or []) else None
        self.about = about or {}
        self.settings = self.state = self.result = None
        self.asks.clear()
        self.hello = self.radio is not None
        self.next_state = self.next_settings = self.next_sky = 0.0
        self.sky = self.radio is not None and FEATURE_SKY in (features or [])
        if self.told_sky:
            self.told_sky = False
            self.status(sky=None)
        self._report()

    def command(self, kind, arg):
        """The page's: board_set, the settings to change"""
        if kind == "board_set":
            if self.radio is None:
                self.result = {"t": self.wall(), "error": "The radio isn't on the cable", "refused": []}
                self._report()
            else:
                self.asks.append(dict(arg or {}))

    def stale(self):
        """One of its settings was changed from here another way (the link's channel, the beacon's suffix): read again"""
        self.next_settings = 0.0

    def busy(self):
        return self.radio is not None and bool(self.asks)

    def due(self, now):
        return self.radio is not None and (self.hello or bool(self.asks) or now >= self.next_state or now >= self.next_settings or self._sky_due(now))

    def _sky_due(self, now):
        return self.sky and now >= self.next_sky and self.looked()

    def step(self, now):
        try:
            if self.hello:
                self.hello = False
                self.request(BOARD, bytes([B_HOST, 1 if self.battery else 0]))
                if self.clock_ok():
                    self._time()
            elif self.asks:
                self._put(self.asks.popleft(), now)
            elif self.settings is None or now >= self.next_settings:
                self.next_settings = now + SETTINGS_S
                self._read()
                self._report()
            elif now < self.next_state:
                self.next_sky = now + SKY_S
                self.told_sky = True
                self.status(sky=dict(self._get(2), at=self.now()))
            else:
                self.next_state = now + STATE_S
                was = (self.state or {}).get("gps")
                self.state = self._get(1)
                if self.state.get("gps") != "fix" and was in (None, "fix") and self.clock_ok():
                    self._time()
                self._report()
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise
            self.log("The radio's settings:", ex)
            self.next_settings = max(self.next_settings, now + 10.0)
            self.next_state, self.next_sky = max(self.next_state, now + 10.0), max(self.next_sky, now + 5.0)
        except ValueError as ex:        # not JSON after all
            self.log("The radio's settings can't be read:", ex)
            self.next_settings = self.next_state = self.next_sky = now + 60.0

    def _time(self):
        """The time from here, for a radio that has none from its GPS (it says no when it has)"""
        try:
            self.request(BOARD, struct.pack("<BQ", B_TIME, round(self.wall() * 1000)))
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise

    def _read(self):
        """Its settings, and with them which radio is inside, where they say: a T-Deck is told that (about is radio_link's own, so
        everything that speaks of the radio has it)"""
        self.settings = self._get(0)
        if self.settings.get("radio"):
            self.about["radio"] = self.settings["radio"]

    def _get(self, which):
        out = b""
        while True:
            d = self.request(BOARD, struct.pack("<BBI", B_GET, which, len(out)))
            total = struct.unpack_from("<I", d, 0)[0]
            out += d[4:]
            if len(out) >= total or len(d) <= 4:
                return json.loads(out.decode("utf-8", "replace"))

    def _put(self, new, now):
        """The settings asked for, as many in one request as fit"""
        refused, error, part = [], None, {}
        try:
            for k, v in new.items():
                if part and len(json.dumps(dict(part, **{k: v}))) > PIECE:
                    refused += json.loads(self.request(BOARD, bytes([B_PUT]) + json.dumps(part).encode())).get("refused", [])
                    part = {}
                part[k] = v
            if part:
                refused += json.loads(self.request(BOARD, bytes([B_PUT]) + json.dumps(part).encode())).get("refused", [])
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise
            error = "The radio didn't take it: %s" % ex
        self._read()
        self.next_settings = now + SETTINGS_S
        self.result = {"t": self.wall(), "error": error, "refused": refused}
        self._report()

    def _report(self):
        if self.radio is None:
            self.status(board=None if self.result is None else {"on": False, "result": self.result, "updated": self.wall()})
            return
        self.status(board={"on": True, "name": self.about.get("board"), "radio": self.about.get("radio"),
                           "settings": self.settings, "state": self.state, "result": self.result, "updated": self.wall()})
