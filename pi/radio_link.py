# radio_link.py - the programming cable to the radio, owned by one thread: it sends the weather sentences, and while
# the radio answers on the cable it copies the radio's GPS data to the Pi, on its own, each time the cable goes in:
# the track (only the points the Pi doesn't have yet), the waypoints and the courses (gps_store.py keeps them). It also
# sets the Pi's clock from the radio's GPS, since the Pi has no clock of its own. A day of the track deleted on the
# panel is deleted from the radio's own track too (NAV FORGET, where its features say NAV_FORGET): asked of it, a span
# of time at a time, and asked about until the radio has done it; a radio that is away is asked when it answers again.
#
# Packet radio through the cable (radio_packet.py runs packet.py's engine; packet_store.py keeps what the panel shows):
# the radio is the Pi's 1200 baud modem on the FM channel it is on while the panel has packet on, and the radio's APRS
# messages list is copied, and ours sent, whenever the radio answers.
#
# The 70 cm link through the cable (radio_tlink.py runs tlink.py; link_store.py keeps what the panel shows): messages
# and files with the LilyGO radios and other stations on the link's channel, while the panel has the link on. The
# radio takes and acknowledges the bursts sent to it; the Pi puts the messages together and sends its own.
#
# DMR data through the cable (radio_dgram.py runs dmr_link.py; dmr_store.py keeps what the panel shows): the radio is
# the Pi's DMR data modem on the DMR channel it is on while the panel has DMR data on, each datagram acknowledged by
# the other station's radio.
#
# The codeplug is backed up whenever the radio comes onto the cable, and checked again every 10 minutes
# (codeplug_store.py keeps the backups): with the fast codeplug protocol of the Tropo build the Pi has
# (fw_store.py), only the 4 KB blocks whose CRC differs from the last backup are read, so a check with nothing changed
# is three requests. A read never changes anything on the radio.
#
# SSTV through the cable (radio_sstv.py), with Tools > SSTV open on the radio: a picture the phone panel leaves in
# SSTV_SPOOL is sent by the radio itself (it keys, no PTT to hold), and what the radio's SSTV screen hears and sends is
# forwarded to the Pi (as the tone's frequency the radio measures) and decoded in colour, kept with the pictures the
# panel shows.
#
# Voice memos on FM through the cable (radio_voice.py): a recording the panel leaves in VOICE_SPOOL is played by the
# radio itself on the channel it is on (it keys, no PTT to hold), its callsign in Morse after it.
#
# Satellites through the cable (radio_sat.py): the radio told to follow one of the satellites it holds, from the
# panel's Satellites page or by itself as one rises, and what it follows read for the page. The radio sets the
# frequencies and corrects them for Doppler itself.
#
# A LilyGO radio with Tropo on it can be on the USB cable instead of a DM-32UV (radio_lily.py): it answers the same
# requests for its GPS copy, its APRS and packet, runs the 70 cm link's kind of link by itself on its own band, and has
# its own settings and state read, and changed, from the page.
#
# Mail's transmit power through the cable (radio_power.py): with a level picked on the Mail page, it goes on the radio
# while mail has the radio (a check-in in the field; a home station or a relay while it answers), mail's frames wait
# until it is there, and the radio's own setting is put back after.
#
# The radio's debug link (docs/spec/debuglink.md in the firmware): frames A5 5A cmd seq len16 payload crc16. The radio
# takes a frame where a request may begin, so a frame never follows a weather sentence without a short gap, and
# nothing is sent while a reply is due (request and answer in turn: on this radio the cable's line is its PTT too,
# and both ends sending at once can latch it). The GPS copy only reads: NAV (0x29) changes nothing on the radio but
# for FORGET, which deletes the track's points of a time span the panel's user deleted.

import binascii
import glob
import json
import os
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gps_store  # noqa: E402
import usb_choice  # noqa: E402

SOF = b"\xA5\x5A"
PING, VERSION, INFO_CHIP, APRS, NAV = 0x01, 0x02, 0x0B, 0x11, 0x29
APRS_OP_SET = 5
NAV_INFO, NAV_TRACK, NAV_WPTS, NAV_COURSES, NAV_FORGET = range(5)
NAV_NONE, SLOT_END = 0xFFFFFFFF, 0xFFFF
NAV_FEATURE = "NAV"                 # a LilyGO radio with a GPS in it says so
FORGET_FEATURE = "NAV_FORGET"       # the radio deletes a time span of its track when asked (NAV FORGET)
FORGET_EVERY_S = 1.0                # while it does, asked how it stands this often
FORGET_TRIES = 3                    # a span asked this often and not deleted (the radio's storage refuses), or
FORGET_BUSY = 30                    # ... answered "busy" this often in a row: then
FORGET_AGAIN_S = 300.0              # ... it is left this long before it is asked again
FLAGS = {0x01: "ready", 0x02: "fix", 0x04: "recording", 0x08: "lock", 0x10: "moving"}
FROM_OLDEST, MORE = 0x01, 0x02
EPOCH = 946684800                   # the radio counts seconds from 2000-01-01 UTC
STATUS = {1: "unknown command", 2: "bad argument", 3: "busy", 4: "unavailable", 7: "refused"}

SSTV_SPOOL = os.environ.get("SSTV_SPOOL", "/run/tropo-bridge/sstv")    # the panel's pictures to send, as job.*
SSTV_HEARD_RUN = os.environ.get("SSTV_RADIO_RUN", "/run/tropo-bridge/tropo-sstv")   # the radio's, as it comes in
DATA = os.environ.get("TROPO_DATA", "/var/lib/tropo-pi")
SSTV_EVERY_S = 2.0                  # the radio's SSTV screen: open or not, what it does
VOICE_SPOOL = os.environ.get("VOICE_SPOOL", "/run/tropo-bridge/voice")   # the panel's memos for FM, as job.*
VOICE_EVERY_S = 5.0                 # whether the radio's channel would take a memo on FM, for the panel
TRACK_EVERY_S = 0.12                # the radio's SSTV track, while its screen is open (it keeps 0.22 s)

GAP_S = 0.06                        # quiet between a sentence and a frame
REPLY_S = 1.0                       # a reply's longest wait (1 KB at 115200 baud is 90 ms)
PING_EVERY_S = 5.0                  # looking for the radio
PING_AGAIN_S = 1.5                  # ... the first times after the port was opened or the radio went: one whose port was at another
PING_AGAIN = 2                      # speed (radio_lily.speed_up) goes back when it can't read what comes, and hears the next
INFO_EVERY_S = 10.0                 # with it: new points, the fix
FIX_EVERY_S = 1.0                   # the fix alone, while a map is following the radio (gps_store.watched)
LISTS_EVERY_S = 600.0               # waypoints and courses again at least this often
CLOCK_SLACK_S = 2.0
BACKUP_AFTER_S = 3.0                # the codeplug backed up this long after the radio answers (the GPS copy first)
BACKUP_EVERY_S = 600.0              # and checked again this often
BACKUP_RETRY_S = 120.0              # after a failed read
SAT_FIX_S = 60.0                    # the radio's GPS fix serves the satellites' Auto this long after it was read


class LinkError(Exception):
    def __init__(self, msg, data=b""):
        super().__init__(msg)
        self.data = data                    # what a refusal's reply carried after its status (VOICE BEGIN: why)


class NoAnswer(LinkError):
    pass


def crc16(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE"""
    return binascii.crc_hqx(bytes(data), crc)


def frame(cmd, seq, payload=b""):
    body = bytes([cmd, seq]) + struct.pack("<H", len(payload)) + payload
    return SOF + body + struct.pack("<H", crc16(body))


def find_port():
    """The first USB serial port (a programming cable), or None"""
    ports = find_ports()
    return ports[0]["device"] if ports else None


def find_ports():
    """Every USB serial port, a programming cable each, in a steady order (the first is find_port's): [{"device",
    "label"}], the label where it is on the Pi's USB ("USB 1-1.3": its bus and port path). Where tropo-usb chose the
    radio's cables (usb_choice.py: a Pi with other radios on USB too), only those, in the order chosen, while they're
    plugged in"""
    chosen = usb_choice.chosen("TROPO_CABLE")
    if chosen is not None:
        return [{"device": d, "label": port_label(d)} for d in chosen if os.path.exists(d)]
    try:
        from serial.tools import list_ports
        found = sorted((p for p in list_ports.comports() if p.vid is not None), key=lambda p: p.device)
        if found:
            return [{"device": p.device, "label": "USB " + (p.location or os.path.basename(p.device)).split(":")[0]}
                    for p in found]
    except Exception:
        pass
    for pattern in ("/dev/serial/by-id/*", "/dev/ttyUSB*", "/dev/ttyACM*"):
        found = sorted(glob.glob(pattern))
        if found:
            return [{"device": d, "label": os.path.basename(d)} for d in found]
    return []


def port_label(dev):
    """Where a chosen cable is on the Pi's USB ("USB 1-1.3"), as find_ports labels the others; else its name"""
    try:
        from serial.tools import list_ports
        real = os.path.realpath(dev)
        for p in list_ports.comports():
            if p.device == real and p.vid is not None:
                return "USB " + (p.location or os.path.basename(p.device)).split(":")[0]
    except Exception:
        pass
    return os.path.basename(dev)


def port_ids(dev):
    """The USB numbers of what a port is: (vid, pid), or (None, None)"""
    try:
        from serial.tools import list_ports
        names = {dev, os.path.realpath(dev)}
        for p in list_ports.comports():
            if p.device in names:
                return p.vid, p.pid
    except Exception:
        pass
    return None, None


def open_port(name):
    """The cable's port, at the speed a radio is looked for at. A T-Display P4's has its two control lines off, as they are its
    reset and its BOOT button (radio_lily.bare_lines). Linux itself puts both on as it opens a port, until pyserial has set
    them: the P4 starts again each time a Pi opens it"""
    import serial

    import radio_lily
    ser = serial.Serial(None, radio_lily.START_BAUD, timeout=0.05, write_timeout=2)
    ser.port = name
    if radio_lily.bare_lines(*port_ids(name)):
        ser.dtr = ser.rts = False
    ser.open()
    return ser


def low_latency(port):
    """An FTDI adapter holds what it receives up to 16 ms: 1 ms instead (each request waits for its answer)"""
    try:
        dev = os.path.basename(os.path.realpath(port))
        path = "/sys/bus/usb-serial/devices/%s/latency_timer" % dev
        if os.path.exists(path):
            with open(path, "w") as f:
                f.write("1")
    except OSError:
        pass


def nav_time(t):
    return None if t == 0 else t + EPOCH


def nav_alt(a):
    return None if a == -32768 else a


def decode_info(d):
    (version, flags, wpts, courses, points, capacity, o_seq, o_idx, n_seq, n_idx, lat, lon, alt, t, kmh, course,
     hdop10, sats, mode, age, zone, odo, moving_s, stopped_s, max_kmh, alt_max, alt_min, ascent, descent) = \
        struct.unpack_from("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", d, 0)
    return {"version": version, "flags": [n for b, n in FLAGS.items() if flags & b], "waypoints": wpts,
            "courses": courses, "points": points, "capacity": capacity,
            "oldest": None if o_seq == NAV_NONE else [o_seq, o_idx],
            "newest": None if n_seq == NAV_NONE else [n_seq, n_idx],
            "fix": None if age == NAV_NONE else {
                "lat": lat / 1e7, "lon": lon / 1e7, "alt": nav_alt(alt), "time": nav_time(t),
                "speed_kmh": None if kmh == 0xFFFF else kmh, "course": None if course == 0xFFFF else course,
                "sats": sats or None, "hdop": hdop10 / 10 if hdop10 else None, "age_ms": age},
            "zone_min": None if zone == 0x7F else zone * 15,
            "trip": {"odo_m": odo, "moving_s": moving_s, "stopped_s": stopped_s, "max_kmh": max_kmh,
                     "alt_max": nav_alt(alt_max), "alt_min": nav_alt(alt_min), "ascent_m": ascent,
                     "descent_m": descent}}


def decode_point(d, at):
    lat, lon, t, alt, flags = struct.unpack_from("<iiIhB", d, at)
    return {"lat": lat / 1e7, "lon": lon / 1e7, "time": nav_time(t), "alt": nav_alt(alt), "seg": bool(flags & 1)}


def decode_wpt(d, at):
    number, symbol, lat, lon, alt, t, n = struct.unpack_from("<HBiihIB", d, at)
    return {"number": number, "name": d[at + 18:at + 18 + n].decode("latin-1"), "lat": lat / 1e7,
            "lon": lon / 1e7, "alt": nav_alt(alt), "time": nav_time(t), "symbol": symbol}, at + 18 + n


def decode_course(d, at):
    number, n = struct.unpack_from("<HB", d, at)
    count = d[at + 3 + n]
    return {"number": number, "name": d[at + 3:at + 3 + n].decode("latin-1"),
            "points": list(struct.unpack_from(f"<{count}H", d, at + 4 + n))}, at + 4 + n + 2 * count


class Link:
    """Debug link requests on an open serial port, one at a time"""

    def __init__(self, ser):
        self.ser, self.seq, self.buf = ser, 0, bytearray()

    def request(self, cmd, payload=b"", timeout=REPLY_S):
        self.seq = (self.seq + 1) & 0xFF
        self.buf.clear()
        self.ser.reset_input_buffer()
        self.ser.write(frame(cmd, self.seq, payload))
        self.ser.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.buf += self.ser.read(max(1, self.ser.in_waiting))
            while True:
                i = self.buf.find(SOF)
                if i < 0:
                    del self.buf[:-1]
                    break
                del self.buf[:i]
                if len(self.buf) < 6:
                    break
                n = self.buf[4] | self.buf[5] << 8
                if n > 1024:
                    del self.buf[:1]
                    continue
                if len(self.buf) < 8 + n:
                    break
                body = bytes(self.buf[2:6 + n])
                if crc16(body) != (self.buf[6 + n] | self.buf[7 + n] << 8):
                    del self.buf[:1]        # not a frame after all: look past this start
                    continue
                del self.buf[:8 + n]
                if body[1] != self.seq:
                    continue                # a late answer to an earlier request
                data = body[4:]
                if body[0] == 0xFF:
                    raise LinkError("the radio couldn't read the request")
                if body[0] != (cmd | 0x80):
                    continue
                if not data or data[0] != 0:
                    raise LinkError(STATUS.get(data[0] if data else None, "error"), bytes(data[1:]))
                return data[1:]
        raise NoAnswer("no answer")


def set_clock(t, log):
    """The Pi's clock to Unix time t (root on Linux only)"""
    if not sys.platform.startswith("linux") or os.geteuid() != 0:
        return False
    try:
        subprocess.run(["date", "-u", "-s", "@%d" % round(t)], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
        log("Clock set from the radio's GPS:", time.strftime("%Y-%m-%d %H:%M:%S %Z"))
        return True
    except Exception as e:
        log("Clock:", e)
        return False


class PortTransport:
    """The bridge's open port as the fast codeplug protocol's transport (tools/cps_client.py SerialTransport's
    methods): the port stays open after"""

    def __init__(self, ser):
        self.s = ser

    def write(self, b):
        self.s.write(b)
        self.s.flush()

    def read(self, n, timeout):
        end = time.monotonic() + timeout
        out = b""
        while len(out) < n and time.monotonic() < end:
            out += self.s.read(n - len(out))
        return out

    def close(self):
        pass


class RadioLink(threading.Thread):
    """The cable's one owner: weather sentences out, the GPS copy in"""

    def __init__(self, want_port, store, status, log, dry_run=False, clock=True, packet_store=None, backups=True,
                 dmr_store=None, link_store=None):
        super().__init__(daemon=True, name="radio")
        self.want, self.store, self.status, self.log = want_port, store, status, log
        self.packet = None              # radio_packet.Driver: packet radio and the APRS messages
        if packet_store is not None:
            import radio_packet
            self.packet = radio_packet.Driver(self._request, packet_store, status, log, link_error=LinkError,
                                              no_answer=NoAnswer)
        self.dgram = None               # radio_dgram.Driver: DMR data (the radio's data mode)
        if dmr_store is not None:
            import radio_dgram
            # Mail goes over DMR data too when its settings say so: the same mail store as packet radio's side
            self.dgram = radio_dgram.Driver(self._request, dmr_store, status, log, link_error=LinkError,
                                            no_answer=NoAnswer,
                                            mail_dir=self.packet.mail.folder if self.packet is not None else None)
        self.tlink = None               # radio_tlink.Driver: messages and files over the 70 cm link
        if link_store is not None:
            import radio_tlink
            self.tlink = radio_tlink.Driver(self._request, link_store, status, log, link_error=LinkError,
                                            no_answer=NoAnswer)
        import radio_sat
        # The radio tuned to a satellite and kept on it (the Satellites page's, and its Auto): the page's asks come
        # with packet radio's commands
        self.sat = radio_sat.Control(self._request, status, log, link_error=LinkError, no_answer=NoAnswer,
                                     fix=self._sat_fix, busy=self._sat_busy)
        import radio_lily
        # A LilyGO radio's own settings and state (its page's asks come the same way). Tropo Tab says what a tablet knows
        # of itself: it runs on a battery, and its clock is right
        self.lily = radio_lily.Control(self._request, status, log, link_error=LinkError, no_answer=NoAnswer,
                                       battery=os.environ.get("TROPO_ON_BATTERY") == "1",
                                       clock_ok=lambda: os.environ.get("TROPO_CLOCK_RIGHT") == "1",
                                       looked=lambda: gps_store.watched(gps_store.SKY))
        if self.packet is not None:
            self.packet.other_cmd = lambda kind, arg: (self.sat if kind.startswith("sat_") else self.lily).command(kind, arg)
        import radio_power
        # The power mail goes at, when the Mail page picks one: put on the radio while mail has it, the radio's own
        # put back after. The drivers hold mail's frames until it is there
        self.mail_ways = [d for d in (self.packet, self.dgram, self.tlink) if d is not None]    # each carries mail
        self.power = radio_power.Control(self._request, status, log, self._mail_use, self._mail_service,
                                         link_error=LinkError, no_answer=NoAnswer)
        for d in self.mail_ways:
            d.power_wait = self.power.waiting
        self.gps_now = None             # the radio's GPS fix as last read: (lat, lon, alt, its time, when read)
        self.data_turn = 0              # whose turn it is when more than one of them is due
        self.dry_run, self.clock = dry_run, clock
        self.lock = threading.Lock()
        self.pending = None
        self.ser = None
        self.link = None
        self.radio = None               # the radio answering: {"id", "board", "firmware"}
        self.last_line = 0.0
        self.next_ping = self.next_info = self.next_lists = self.next_fix = 0.0
        self.pinged = 0                 # in vain since the port was opened, or the radio went
        self.slow = set()               # the radios that aren't heard at a faster port than the first (their ids)
        self.lists_seen = None
        self.misses = 0
        self.gps = {"state": "no cable"}
        self.sstv = None                # the radio's SSTV: None (not asked yet), False (its firmware has none), or dict
        self.next_sstv = self.next_track = 0.0
        self.hearing = None             # radio_sstv.Hearing while the radio's SSTV screen is open
        self.features = []              # the radio's VERSION features
        self.backup_due = None          # when the codeplug is backed up next (None: not with this radio)
        self.cps_fast = None            # the build's tools/cps_fast.py, once loaded
        self.backups = backups          # back up the codeplug (codeplug_store.py)
        self.next_voice = 0.0
        self.forget = None              # the span the radio was asked to delete: {"id", "ticket"} until it has
        self.forget_asked = (None, 0)   # the span asked last, and how often
        self.forget_busy = 0            # "busy" answers in a row
        self.forget_from = 0.0          # no asking before this (monotonic): asked in vain, a while is left
        for d in (SSTV_SPOOL, VOICE_SPOOL):
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass

    # --- weather (the DROP side calls this) ---
    def weather(self, line):
        """Queue a sentence: sent at the next chance (only the newest waits)"""
        with self.lock:
            self.pending = line
        return self.ser is not None or self.dry_run

    def _flush_weather(self):
        with self.lock:
            line, self.pending = self.pending, None
        if line is None:
            return
        if self.dry_run:
            self.log(line.strip())
            return
        if self.ser is None:
            return
        self.ser.write(line.encode())
        self.ser.flush()
        self.last_line = time.monotonic()
        self.status(sentence=line.strip(), sent=time.time())

    def _request(self, cmd, payload=b""):
        self._flush_weather()
        wait = GAP_S - (time.monotonic() - self.last_line)
        if wait > 0:
            time.sleep(wait)
        out = self.link.request(cmd, payload)
        if cmd == APRS and payload[:1] == bytes([APRS_OP_SET]):
            self.lily.stale()       # a setting of the radio's, changed from another page: its own page reads it again
        return out

    def _gps(self, **kw):
        self.gps.update(kw, updated=time.time())
        self.status(gps=dict(self.gps))

    # --- the port ---
    def _open(self):
        name = self.want or find_port()
        if name is None:
            chosen = usb_choice.chosen("TROPO_CABLE")
            self.status(cable=None, cable_error="No programming cable found" if chosen is None else
                        "The chosen programming cable isn't plugged in" if chosen else
                        "No programming cable chosen yet (sudo tropo-usb on the Pi)")
            self._gps(state="no cable")
            return False
        self.ser = open_port(name)
        low_latency(name)
        self.link = Link(self.ser)
        self.log("Cable on", name)
        self.status(cable=name, cable_error=None)
        self._gps(state="looking", port=name)
        self.next_ping, self.pinged = 0.0, 0
        return True

    def _close(self, why):
        if self.ser is not None:
            self.log("Cable:", why)
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = self.link = self.radio = None
        self.status(cable=None, cable_error=str(why))
        self._gps(state="no cable", radio=None)
        self._sstv_gone()
        self._data_reset(None)

    def _data_reset(self, radio):
        """Packet radio and DMR data told the radio was found (its id) or lost (None)"""
        import radio_lily
        if self.packet is not None:
            self.packet.reset(radio, self.features if radio is not None else None)
        if self.dgram is not None:
            self.dgram.reset(radio, self.features if radio is not None else None)
        if self.tlink is not None:
            self.tlink.reset(radio, self.features if radio is not None else None)
        if radio is None:
            self.gps_now = None
        self.sat.reset(radio, self.features if radio is not None else None)
        self.lily.reset(radio, self.features if radio is not None else None, self.radio)
        # Mail's power is one of a DM-32UV's levels: any other radio sends at its own
        self.power.reset(None if radio_lily.FEATURE_LINK in self.features else radio)

    def _mail_use(self):
        """The way mail has the radio now ("fm", "dmr" or "70cm"), for radio_power; None when it doesn't"""
        for d in self.mail_ways:
            if d.mail_has_radio():
                return d.mail.link
        return None

    def _mail_service(self):
        """Mail's settings and its store, for radio_power: any of the drivers' (they share one mail store)"""
        return self.mail_ways[0].mail if self.mail_ways else None

    def _data_step(self, now):
        """Packet radio's turn with the radio, DMR data's, the 70 cm link's or the satellites': whichever is due,
        in turn when more than one is. True if one had it. Mail's power goes first: its frames wait for it"""
        try:
            if self.power.due(now):
                self.power.step(now)
                return True
        except LinkError:
            raise
        except Exception as e:      # mail's power is an extra: a fault of its own stops it, not the cable's work
            self.power.fail(e)
        each = (self.packet, self.dgram, self.tlink, self.sat, self.lily)
        for i in range(len(each)):
            k = (self.data_turn + i) % len(each)
            if each[k] is not None and each[k].due(now):
                self.data_turn = (k + 1) % len(each)
                each[k].step(now)
                return True
        return False

    # --- for the satellites (radio_sat.py) ---
    def _sat_fix(self):
        """Where and when the radio's GPS says it is now: {"lat", "lon", "alt", "t" (Unix s)}, or None without a
        fix read in the last minute. The time is the GPS's own, carried on from when it was read: right whatever
        the Pi's clock says"""
        g = self.gps_now
        if g is None or time.monotonic() - g[4] > SAT_FIX_S:
            return None
        return {"lat": g[0], "lon": g[1], "alt": g[2] or 0, "t": g[3] + (time.monotonic() - g[4])}

    def _sat_busy(self):
        """What of ours is going through the radio now (the radio leaving its channel would break it), or None"""
        p = self.packet
        if p is not None and (p.mail.busy() or p.mail_pending is not None):
            return "A mail check-in"
        if p is not None and p.memos.wants_packet():
            return "A voice memo"
        if p is not None and p.engine.term_state()["state"] != "disconnected":
            return "A packet connection"
        if self.tlink is not None and self.tlink.busy():
            return "A message on the 70 cm link"
        if self.dgram is not None and self.dgram.busy():
            return "DMR data"
        return None

    def run(self):
        while True:
            try:
                if self.dry_run:
                    self._flush_weather()
                    time.sleep(0.2)
                    continue
                if self.ser is None and not self._open():
                    time.sleep(3)
                    continue
                self._flush_weather()
                now = time.monotonic()
                if self.packet is not None:
                    self.packet.tick()
                if self.dgram is not None:
                    self.dgram.tick()
                if self.tlink is not None:
                    self.tlink.tick()
                job = self._sstv_job()
                vjob = self._voice_job() if job is None else None
                if job is not None:
                    self._sstv_send(job)
                elif vjob is not None:
                    self._voice_send(vjob)
                elif self.radio is None and now >= self.next_ping:
                    self._find_radio()
                elif self.radio is not None and self.sstv is not False and now >= self.next_sstv:
                    self._sstv_poll()
                elif self.hearing is not None and now >= self.next_track:
                    self._sstv_track()
                elif self._data_step(now):
                    pass
                elif self.radio is not None and "HOST_VOICE" in self.features and now >= self.next_voice:
                    self._voice_poll()
                elif self.radio is not None and self.backup_due is not None and now >= self.backup_due:
                    self._backup()
                elif self.radio is not None and (now >= self.next_info or gps_store.nudged()):
                    self._sync()
                elif self._fix_due(now):
                    self._where()
                fast = self.hearing is not None or (self.packet is not None and self.packet.busy()) or \
                    (self.dgram is not None and self.dgram.busy()) or \
                    (self.tlink is not None and self.tlink.busy()) or self.sat.busy() or self.power.busy() or \
                    self.lily.busy()
                time.sleep(0.02 if fast else 0.1)
            except NoAnswer:
                self.misses += 1
                if self.radio is not None and self.misses >= 3:
                    self.log("The radio stopped answering")
                    self.radio = None
                    self._data_reset(None)
                    self._gps(state="no answer", radio=None)
                    self._sstv_gone("The radio's SSTV screen: the radio stopped answering")
                    self.next_ping, self.pinged = time.monotonic() + PING_AGAIN_S, 0
            except LinkError as e:
                self.log("Radio:", e)
                self.next_info = time.monotonic() + INFO_EVERY_S
            except Exception as e:      # the cable pulled out, a port gone: open it again
                self._close(e)
                time.sleep(2)

    def _find_radio(self):
        import radio_lily
        if getattr(self.ser, "baudrate", radio_lily.START_BAUD) != radio_lily.START_BAUD:   # one that is looked for starts there
            self.ser.baudrate = radio_lily.START_BAUD
        try:
            self._request(PING, b"tropo")
        except NoAnswer:
            self.pinged += 1
            self.next_ping = time.monotonic() + (PING_AGAIN_S if self.pinged <= PING_AGAIN else PING_EVERY_S)
            self._gps(state="no answer")      # the cable is in, the radio off or in another cable's place
            return
        text = self._request(VERSION).decode("ascii", "replace")
        kv = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        try:
            uid = self._request(INFO_CHIP)[6:18].hex()
        except LinkError:
            uid = "radio"
        most = int(kv["baud_max"]) if kv.get("baud_max", "").isdigit() else 0
        if most and uid not in self.slow and not radio_lily.speed_up(self._request, self.ser, most, PING, self.log, LinkError, NoAnswer):
            self.slow.add(uid)
            self.next_ping, self.pinged = time.monotonic() + PING_AGAIN_S, 0
            return
        self.features = kv.get("features", "").split(",")
        self.radio = {"id": uid, "board": kv.get("board", "radio"), "firmware": kv.get("git", ""),
                      "forgets": FORGET_FEATURE in self.features,   # it deletes a day of its track when asked
                      "everyone": "MSG_ALL" in self.features,       # it sends an APRS message to everyone, and tells which came so
                      "sky": radio_lily.FEATURE_SKY in self.features,       # it tells which satellites its GPS hears
                      "radio": kv.get("radio"),                     # the radio inside, where it says ("SX1262, 865 MHz")
                      "lily": radio_lily.FEATURE_LINK in self.features}     # one of LilyGO's, that runs the link itself
        self.radio["gps"] = not self.radio["lily"] or NAV_FEATURE in self.features      # (a relay has none, and keeps no track)
        if self.radio["lily"] and not most:
            try:
                self.ser.baudrate = radio_lily.FAST_BAUD
            except Exception:       # a port that won't: it only makes a program that reckons by it wait for nothing
                pass
        self.forget, self.forget_asked, self.forget_busy, self.forget_from = None, (None, 0), 0, 0.0
        self.backup_due = time.monotonic() + BACKUP_AFTER_S if self.backups and "CPS_FAST" in self.features else None
        self.misses = 0
        self.sstv = None
        self.next_info = self.next_lists = self.next_sstv = self.next_voice = 0.0
        if "HOST_VOICE" not in self.features:
            self.status(voice={"supported": False, "updated": time.time()})
        self.lists_seen = None
        self.log("Radio answering:", self.radio["board"], self.radio["firmware"])
        self._gps(state="connected", radio=self.radio, error=None, forget_failed=None)
        self._data_reset(self.radio["id"])

    def _between(self):
        """A long copy lets packet radio and DMR data go on between its requests (their keep-alives, what the radio
        heard)"""
        if self.packet is not None:
            self.packet.tick()
        if self.dgram is not None:
            self.dgram.tick()
        if self.tlink is not None:
            self.tlink.tick()
        self._data_step(time.monotonic())

    def _fix_due(self, now):
        """Whether to ask the radio where it is by itself: a second after the last time, and only while a map follows it"""
        return self.radio is not None and now >= self.next_fix and gps_store.watched()

    def _where(self):
        """Where the radio is, and what its navigation holds: every ten seconds with the rest of the copy, and by itself
        each second while a map follows it. info_at: when it was read, on the clock that is never set"""
        self.next_fix = time.monotonic() + FIX_EVERY_S
        info = decode_info(self._request(NAV, bytes([NAV_INFO])))
        self.misses = 0
        self._gps(info=info, info_at=time.monotonic())
        fix = info["fix"]
        if fix and "fix" in info["flags"] and fix["time"] and fix["age_ms"] < 10000:
            self.gps_now = (fix["lat"], fix["lon"], fix["alt"], fix["time"] + fix["age_ms"] / 1000.0, time.monotonic())
        else:
            self.gps_now = None
        return info

    def _sync(self):
        info = self._where()
        self.next_info = time.monotonic() + INFO_EVERY_S
        if "ready" not in info["flags"]:
            self._gps(state="connected", error="The radio has no navigation storage" if self.radio["gps"] else None)
            return
        fix = info["fix"]
        if self.clock and fix and "fix" in info["flags"] and fix["time"] and fix["age_ms"] < 3000:
            radio_now = fix["time"] + fix["age_ms"] / 1000.0
            if radio_now > 1704067200 and abs(radio_now - time.time()) > CLOCK_SLACK_S and \
                    set_clock(radio_now, self.log):
                self.status(clock_set=time.time(), clock_source="radio GPS")
        self._copy_track(info)
        counts = (info["waypoints"], info["courses"])
        if counts != self.lists_seen or time.monotonic() >= self.next_lists:
            wpts = self._list(NAV_WPTS, decode_wpt)
            courses = self._list(NAV_COURSES, decode_course)
            self.store.set_waypoints(wpts)
            self.store.set_courses(courses, wpts)
            self.lists_seen = counts
            self.next_lists = time.monotonic() + LISTS_EVERY_S
        self._forgets()
        self._gps(state="up to date", copied=time.time(), progress=None, summary=self._counts())

    def _counts(self):
        s = self.store.summary()
        return {"points": s["points"], "days": len(s["days"]), "waypoints": s["waypoints"],
                "courses": s["courses"]}

    def _copy_track(self, info):
        key = "place:" + self.radio["id"]
        place = self.store.get(key)
        if info["newest"] is None:
            if place is not None:
                self.store.put(key, None)     # the radio's track was cleared: the next one from its start
            return
        if place == info["newest"]:
            return
        todo = info["points"] if place is None else None
        done = new = 0
        said = False            # "copying" is said of a copy of more than one request: not of a walk's next point
        while True:
            seq, idx = place if place is not None else (NAV_NONE, 0xFFFF)
            d = self._request(NAV, struct.pack("<BIHB", NAV_TRACK, seq, idx, 0))
            flags, count, last_seq, last_idx = struct.unpack_from("<BBIH", d, 0)
            if flags & FROM_OLDEST and place is not None and count:
                self.log("The radio's track doesn't hold the last point copied (cleared, trimmed or written over): "
                         "copying from its oldest")
            pts = [decode_point(d, 8 + 15 * i) for i in range(count)]
            new += self.store.add_points(pts, self.radio["id"])
            self._between()
            done += count
            place = None if last_seq == NAV_NONE else [last_seq, last_idx]
            self.store.put(key, place)
            if not flags & MORE:
                break
            self._gps(progress={"done": done, "todo": todo}, **({} if said else {"state": "copying"}))
            said = True
        if new:
            self.log("Copied %d new track points" % new)

    def _forgets(self):
        """The days deleted on the panel, deleted from this radio's track too (gps_store's forgets): one step. The
        oldest span waiting is asked of the radio (NAV FORGET), which does it in its housekeeping, a few seconds for a
        full track log; then it is asked how its deletes stand until that one is done (its count of them reached the
        ticket: what it had done plus what waited, that one too), and the store keeps the span for it no longer. A
        radio that started again meanwhile has none waiting, and is asked again; one that was asked FORGET_TRIES
        times and deleted nothing, or says it can't, is left a while (the panel says so). One whose firmware can't
        yet keeps its spans waiting (the panel says that too)"""
        rid = self.radio["id"]
        waits = self.store.forgets(rid)
        if not waits or FORGET_FEATURE not in self.features:
            self.forget = None
            return
        if time.monotonic() < self.forget_from:
            return
        fid, t0, t1, days = waits[0]
        try:
            if self.forget is None or self.forget["id"] != fid:
                asked = self.forget_asked[1] if self.forget_asked[0] == fid else 0
                if asked >= FORGET_TRIES:
                    self._forget_vain(fid, "asked %d times" % asked)
                    return
                a = max(1, t0 - EPOCH)
                waiting, done = struct.unpack_from("<BH", self._request(
                    NAV, struct.pack("<BII", NAV_FORGET, a, max(a + 1, t1 - EPOCH))), 0)
                self.forget = {"id": fid, "ticket": (done + waiting) & 0xFFFF}
                self.forget_asked, self.forget_busy = (fid, asked + 1), 0
            else:
                waiting, done = struct.unpack_from("<BH", self._request(NAV, struct.pack("<BII", NAV_FORGET, 0, 0)), 0)
                if (done - self.forget["ticket"]) & 0xFFFF < 0x8000:
                    self.store.forgot(rid, fid)
                    self.forget, self.forget_asked = None, (None, 0)
                    if self.gps.get("forget_failed"):
                        self._gps(forget_failed=None)
                    self.log("The radio deleted %d day%s of its track, from %s" % (
                        days, "" if days == 1 else "s", time.strftime("%Y-%m-%d", time.localtime(t0))))
                elif waiting == 0:
                    self.forget = None          # it started again meanwhile, or couldn't: asked again at the next step
        except NoAnswer:
            raise
        except LinkError as e:
            # busy: as many wait on the radio as may, so it is asked again at the next step, but not for ever. Any
            # other answer (unavailable: its storage takes no writes) ends the asking at once
            self.forget_busy = self.forget_busy + 1 if str(e) == "busy" else FORGET_BUSY
            if self.forget_busy >= FORGET_BUSY:
                self._forget_vain(fid, str(e))
                return
        self.next_info = time.monotonic() + FORGET_EVERY_S     # the next step soon: asked about, or the next span

    def _forget_vain(self, fid, why):
        """The radio was asked and didn't delete (its storage refuses, or it says it can't): it is left a while before
        it is asked again, and the panel is told"""
        self.forget, self.forget_asked, self.forget_busy = None, (fid, 0), 0
        self.forget_from = time.monotonic() + FORGET_AGAIN_S
        self.log("The radio didn't delete a day of its track (%s): asked again in %d minutes" % (
            why, FORGET_AGAIN_S // 60))
        self._gps(forget_failed=time.time())

    def _list(self, op, decode):
        items, slot = [], 0
        while slot != SLOT_END:
            d = self._request(NAV, struct.pack("<BH", op, slot))
            slot, count = struct.unpack_from("<HB", d, 0)
            at = 3
            for _ in range(count):
                item, at = decode(d, at)
                items.append(item)
            self._between()
        return items


    # --- the codeplug's backups (codeplug_store.py) ---
    def _tools(self):
        """The build's tools/cps_fast.py (fw_store.py keeps the builds), or None while the Pi has none. Loaded once: a newer
        build's are taken when the bridge starts again (after an update, the editor, a restart)"""
        if self.cps_fast is None:
            import fw_store
            path = fw_store.tools_dir()
            if path is None:
                return None
            for sub in ("stub", "tools"):
                if os.path.join(path, sub) not in sys.path:
                    sys.path.insert(0, os.path.join(path, sub))
            import cps_fast
            self.cps_fast = cps_fast
        return self.cps_fast

    def _backup(self):
        import codeplug_store
        self.backup_due = time.monotonic() + BACKUP_RETRY_S
        try:
            cps_fast = self._tools()
        except Exception as e:
            self.log("Codeplug backup: the build's tools:", e)
            self.backup_due = time.monotonic() + BACKUP_EVERY_S
            return
        if cps_fast is None:
            self.backup_due = time.monotonic() + BACKUP_EVERY_S     # no build on the Pi yet
            return
        self._flush_weather()
        wait = GAP_S - (time.monotonic() - self.last_line)
        if wait > 0:
            time.sleep(wait)
        uid, t0 = self.radio["id"], time.monotonic()
        link = cps_fast.FastLink(PortTransport(self.ser), timeout=2.0)
        try:
            img = link.read_image(codeplug_store.REGIONS, cache=codeplug_store.newest_image(uid))
        except cps_fast.FastError as e:
            self.log("Codeplug backup:", e)
            self.status(codeplug={"error": str(e), "checked": time.time()})
            return
        meta, new = codeplug_store.add(uid, img, "automatic", firmware=self.radio["firmware"],
                                       board=self.radio["board"])
        self.backup_due = time.monotonic() + BACKUP_EVERY_S
        if new:
            self.log("Codeplug backed up: %s (%d block(s) read, %.1f s)" % (meta["id"], link.moved,
                                                                             time.monotonic() - t0))
        self.status(codeplug={"backup": meta["id"], "new": new, "moved": link.moved, "checked": time.time(),
                              "radio": uid, "error": None})

    # --- SSTV through the cable (radio_sstv.py) ---
    def _sstv_status(self):
        import radio_sstv
        return radio_sstv.decode_status(self._request(radio_sstv.SSTV, bytes([radio_sstv.OP_STATUS])))

    def _sstv_poll(self):
        """The radio's SSTV screen: open or not; while it is, what it hears and sends comes to the Pi"""
        import radio_sstv
        self.next_sstv = time.monotonic() + SSTV_EVERY_S
        try:
            st = self._sstv_status()
        except NoAnswer:
            raise
        except LinkError as e:
            if str(e) in ("unknown command", "unavailable"):
                self.sstv = False               # firmware without SSTV: not asked again until the radio is found again
                self.status(sstv={"supported": False})
                return
            raise
        self.sstv = st
        if st["open"] and self.hearing is None:
            self.hearing = radio_sstv.Hearing(DATA, SSTV_HEARD_RUN, self.log)
            self.next_track = 0.0
            self.log("The radio's SSTV screen is open: its pictures come to the Pi")
        elif not st["open"] and self.hearing is not None:
            self._sstv_gone("The radio's SSTV screen closed")
        self.status(sstv=dict(st, supported=True, forwarding=self.hearing is not None, updated=time.time()))

    def _sstv_track(self):
        import radio_sstv
        self.next_track = time.monotonic() + TRACK_EVERY_S
        try:
            d = self._request(radio_sstv.SSTV, bytes([radio_sstv.OP_TRACK]))
        except LinkError as e:
            if str(e) == "unavailable":         # the screen closed
                self._sstv_gone("The radio's SSTV screen closed")
                self.next_sstv = 0.0
                return
            raise
        count, lost = struct.unpack_from("<BH", d, 0)
        if lost:
            self.log("SSTV track: %d blocks lost (the Pi behind)" % lost)
        self.hearing.blocks(d[3:], count)

    def _sstv_gone(self, why=None):
        if self.hearing is not None:
            self.hearing.stop()
            self.hearing = None
            if why:
                self.log(why)
        if self.sstv:
            self.sstv = None
            self.status(sstv={"supported": True, "open": False, "forwarding": False, "updated": time.time()})

    def _sstv_job(self):
        """A picture the panel left to send: job.json (taken here) beside job.png"""
        path = os.path.join(SSTV_SPOOL, "job.json")
        try:
            with open(path) as f:
                job = json.load(f)
            os.remove(path)
            return job
        except (OSError, ValueError):
            return None

    def _cancelled(self):
        path = os.path.join(SSTV_SPOOL, "cancel")
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
            return True
        return False

    def _sstv_send(self, job):
        """A picture through the radio: BEGIN, the stream ahead of what goes out, GO; the radio keys and sends it"""
        import radio_sstv
        from PIL import Image
        jid = job.get("id")

        def report(**kw):
            self.status(sstv_tx=dict(id=jid, updated=time.time(), **kw))

        report(state="starting")
        try:
            if self.radio is None:
                raise LinkError("The radio isn't answering on the programming cable")
            im = Image.open(os.path.join(SSTV_SPOOL, "job.png")).convert("RGB")
            mode = radio_sstv.RADIO_MODE[job["mode"]]
            call = radio_sstv.callsign(job.get("callsign")) if job.get("fsk_id", True) else ""
            if self.hearing is not None:
                self._sstv_gone()               # the radio's memory for the track goes to the picture
            deadline = time.monotonic() + 5.0
            while True:
                try:
                    d = self._request(radio_sstv.SSTV, bytes([radio_sstv.OP_BEGIN, mode, len(call)]) + call.encode())
                    break
                except LinkError as e:
                    if str(e) == "unavailable":
                        raise LinkError("Open Tools > SSTV on the radio first")
                    if str(e) != "busy" or time.monotonic() > deadline:
                        raise LinkError("The radio is busy sending" if str(e) == "busy" else str(e))
                    time.sleep(0.15)            # the radio giving the track's memory back
            layout = radio_sstv.decode_begin(d)
            data = radio_sstv.stream(im, layout)
            total, ring = layout["stream"], layout["ring"]
            report(state="loading", lines=0, total=layout["lines"])
            wr = rd = 0
            go = stopping = False
            next_status = time.monotonic() + 0.5
            last = None
            while True:
                if not stopping and self._cancelled():
                    self._request(radio_sstv.SSTV, bytes([radio_sstv.OP_CANCEL]))
                    stopping = True
                n = min(radio_sstv.DATA_MAX, total - wr, ring - (wr - rd))
                try:
                    if n > 0 and not stopping:
                        d = self._request(radio_sstv.SSTV, struct.pack("<BI", radio_sstv.OP_DATA, wr) + data[wr:wr + n])
                    else:
                        time.sleep(0.02)        # the ring full, or all of it there: how far it is read
                        d = self._request(radio_sstv.SSTV, struct.pack("<BI", radio_sstv.OP_DATA, wr))
                except LinkError as e:
                    if str(e) != "unavailable":
                        raise
                    break                       # the picture has gone: sent, stopped or refused
                wr, rd = struct.unpack_from("<II", d, 0)
                if not go and wr >= min(total, ring):
                    self._request(radio_sstv.SSTV, bytes([radio_sstv.OP_GO]))
                    go = True
                if time.monotonic() >= next_status:
                    next_status = time.monotonic() + 0.5
                    last = self._sstv_status()
                    if last["computer"]:
                        report(state={"sending": "sending", "waiting": "waiting"}.get(last["tx"], last["tx"]),
                               lines=last["tx_lines"], total=last["tx_total"], misses=last["tx_misses"])
            last = self._sstv_status()
            state = last["tx"]
            if state == "refused":
                report(state="error", error="The radio can't send on this channel: pick an FM channel it may "
                                            "transmit on", lines=0, total=last["tx_total"])
            else:
                report(state="sent" if state == "sent" else "stopped", lines=last["tx_lines"],
                       total=last["tx_total"], misses=last["tx_misses"])
                self.log("SSTV %s: %s, %d of %d lines%s" % (state, last["tx_mode"], last["tx_lines"], last["tx_total"],
                         ", %d scans gray (the cable behind)" % last["tx_misses"] if last["tx_misses"] else ""))
        except NoAnswer:
            report(state="error", error="The radio stopped answering on the cable")
            raise
        except Exception as e:
            report(state="error", error=str(e))
            self.log("SSTV send:", e)
        finally:
            self.next_sstv = 0.0

    # --- Voice memos on FM through the cable (radio_voice.py) ---
    def _voice_status(self):
        import radio_voice
        return radio_voice.decode_status(self._request(radio_voice.VOICE, bytes([radio_voice.OP_STATUS])))

    def _voice_poll(self):
        """Whether the channel the radio is on would take a memo, for the panel to say before one is sent"""
        import radio_voice
        self.next_voice = time.monotonic() + VOICE_EVERY_S
        try:
            st = self._voice_status()
        except NoAnswer:
            raise
        except LinkError:
            self.features = [f for f in self.features if f != "HOST_VOICE"]
            self.status(voice={"supported": False, "updated": time.time()})
            return
        ok = radio_voice.channel_ok(st)
        self.status(voice={"supported": True, "channel_ok": ok, "busy": st["channel_why"] == radio_voice.WHY_BUSY,
                           "note": None if ok else radio_voice.why_text(st["channel_why"], st["channel_deny"]),
                           "channel_mhz": st["channel_hz"] / 1e6, "call": st["call"], "on_air": st["on_air"],
                           "updated": time.time()})

    def _voice_job(self):
        """A memo the panel left to send on FM: job.json (taken here) beside job.wav. A stop already asked drops it"""
        path = os.path.join(VOICE_SPOOL, "job.json")
        try:
            with open(path) as f:
                job = json.load(f)
            os.remove(path)
        except (OSError, ValueError):
            return None
        if self._voice_cancelled():
            self._voice_report(job.get("id"), "stopped", error="Stopped before it went to the radio")
            return None
        return job

    def _voice_cancelled(self):
        path = os.path.join(VOICE_SPOOL, "cancel")
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
            return True
        return False

    def _voice_report(self, mid, state, error=None, **kw):
        self.status(voice_tx=dict(id=mid, state=state, error=error, updated=time.time(), **kw))
        if self.packet is not None and mid is not None:
            fields = {k: v for k, v in kw.items() if k in ("done", "total")}
            self.packet.store.memo_set(mid, state=state, error=error, **fields)

    def _voice_send(self, job):
        """A memo on FM: BEGIN, the stream ahead of what goes out, GO; the radio keys, plays it, then sends its
        callsign in Morse. PTT on the radio or the panel's stop ends it"""
        import radio_voice
        mid = job.get("id")
        secs = 0
        try:
            self._voice_report(mid, "preparing")
            if self.radio is None:
                raise LinkError("The radio isn't answering on the programming cable")
            if "HOST_VOICE" not in self.features:
                raise LinkError("The radio's firmware can't play memos: update Tropo (More > Firmware)")
            st = self._voice_status()
            if not radio_voice.channel_ok(st):
                raise LinkError(radio_voice.why_text(st["channel_why"], st["channel_deny"]))
            data = radio_voice.encode(radio_voice.prepare(os.path.join(VOICE_SPOOL, "job.wav"), st["narrow"]))
            secs = round(len(data) * 2 / radio_voice.RATE)
            deadline = time.monotonic() + 5.0
            while True:
                try:
                    d = self._request(radio_voice.VOICE, struct.pack("<BI", radio_voice.OP_BEGIN, len(data)))
                    break
                except NoAnswer:
                    raise
                except LinkError as e:
                    if str(e) == "refused" and len(e.data) >= 2:
                        raise LinkError(radio_voice.why_text(e.data[0], e.data[1]))
                    if str(e) == "bad argument":
                        raise LinkError("Too long: the radio sends at most %d s" % radio_voice.AIR_MAX_S)
                    if str(e) != "busy" or time.monotonic() > deadline:
                        raise LinkError("The radio is busy sending another" if str(e) == "busy" else str(e))
                    time.sleep(0.2)
            ring, _, rec_ms, air_ms = struct.unpack_from("<HHII", d, 0)
            serial = self._voice_status()["serial"]
            self._voice_report(mid, "loading", done=0, total=secs)
            self.log("Memo on FM: %.1f s, about %.0f s on the air" % (rec_ms / 1000, air_ms / 1000))
            total, wr, rd = len(data), 0, 0
            go = stopping = False
            last = None
            next_status = next_between = time.monotonic() + 0.5
            give_up = time.monotonic() + air_ms / 1000 + 45      # loading, a busy channel's 30 s, the air time
            while True:
                if not stopping and (self._voice_cancelled() or time.monotonic() > give_up):
                    self._request(radio_voice.VOICE, bytes([radio_voice.OP_CANCEL]))
                    stopping = True
                n = min(radio_voice.DATA_MAX, total - wr, ring - (wr - rd))
                try:
                    if n > 0 and not stopping:
                        d = self._request(radio_voice.VOICE, struct.pack("<BI", radio_voice.OP_DATA, wr) +
                                          data[wr:wr + n])
                    else:
                        time.sleep(0.03)        # the ring full, or all of it there: how far it is played
                        d = self._request(radio_voice.VOICE, struct.pack("<BI", radio_voice.OP_DATA, wr))
                except NoAnswer:
                    raise
                except LinkError as e:
                    if str(e) != "unavailable":
                        raise
                    break                       # the memo has gone: sent, stopped or refused
                wr, rd = struct.unpack_from("<II", d, 0)
                if not go and wr >= min(total, ring):
                    self._request(radio_voice.VOICE, bytes([radio_voice.OP_GO]))
                    go = True
                now = time.monotonic()
                if now >= next_between:
                    next_between = now + 1.0
                    self._between()             # packet mode kept on meanwhile
                if now >= next_status:
                    next_status = now + 0.5
                    last = self._voice_status()
                    if last["serial"] == serial and last["begun"]:
                        state = "sending" if last["on_air"] else "waiting" if go else "loading"
                        self._voice_report(mid, state, done=round(last["played_ms"] / 1000), total=secs)
            last = self._voice_status()
            if last["serial"] != serial:
                raise LinkError("The radio lost the memo")
            if last["state"] == "sent":
                self._voice_report(mid, "sent", done=secs, total=secs)
                self.log("Memo on FM: sent, %s in Morse after it" % last["call"])
            elif last["state"] == "refused":
                raise LinkError(radio_voice.why_text(last["why"], last["deny"]))
            else:
                why = radio_voice.why_text(last["why"], last["deny"]) if last["why"] else "Stopped"
                self._voice_report(mid, "stopped", error=why, done=round(last["played_ms"] / 1000), total=secs)
                self.log("Memo on FM stopped:", why)
        except NoAnswer:
            self._voice_report(mid, "error", error="The radio stopped answering on the cable")
            raise
        except Exception as e:
            self._voice_report(mid, "error", error=str(e))
            self.log("Memo on FM:", e)
        finally:
            self.next_voice = 0.0
            try:
                os.remove(os.path.join(VOICE_SPOOL, "job.wav"))
            except OSError:
                pass
