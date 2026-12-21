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
# DMR data through the cable (radio_dgram.py runs dmr_link.py; dmr_store.py keeps what the panel shows): the radio is
# the Pi's DMR data modem on the DMR channel it is on while the panel has DMR data on, each datagram acknowledged by
# the other station's radio.
#
# The codeplug is backed up whenever the radio comes onto the cable, and checked again every 10 minutes
# (codeplug_store.py keeps the backups): with the fast codeplug protocol of the Tramper Nav Basic build the Pi has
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
# A phone's aim for the radio's ballistic calculator (aim.py, the panel's Sight page): the bearing and the angle the
# panel leaves in aim.SPOOL go to the radio as a sentence, like the weather's, once the radio answers and its features
# say it takes them (BALL_AIM).
#
# The calculator's settings page (ball_profile.py): its changes go to the radio as sentences too (BALL_SET), and while
# the page is open the calculator as it is now is read twice a second (BALL, 0x2E: only reads; BALL_LIVE), else its
# saved profile now and then (CPKV GET). Its saved profiles too (BALL_BOOK): an operation as a sentence in turn with the
# settings, and the profiles read again (CPKV GET, a key each) whenever BALL's book counter moves.
#
# The Pi's own copy of the calculator (ball_copy.py) follows the radio: its state is read once a minute while the page
# isn't open, and each new state and saved profiles read go into the copy. While the radio is away, an aim and the
# settings page's changes still waiting go into the copy and wait for it; when it answers again, those go first (a
# saved profile by the name it had), before anything else for the calculator.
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
import aim  # noqa: E402
import ball_copy  # noqa: E402
import ball_profile  # noqa: E402
import gps_store  # noqa: E402
import usb_choice  # noqa: E402

SOF = b"\xA5\x5A"
PING, VERSION, INFO_CHIP, NAV, CPKV = 0x01, 0x02, 0x0B, 0x29, 0x23
CPKV_GET = 1                        # a codeplug settings key read (the calculator's profile, ball_profile.py)
BALL_READ_EVERY_S = 5.0             # the profile read this often while the settings page is open (a radio without BALL)
BALL_POLL_S = 0.5                   # ... the calculator as it is now, with BALL
BALL_STATUS_S = 5.0                 # ... its unchanged state said again this often (the page sees it is fresh)
BALL_IDLE_S = 60.0                  # ... read this often while the page isn't open, for the Pi's copy (ball_copy.py)
NAV_INFO, NAV_TRACK, NAV_WPTS, NAV_COURSES, NAV_FORGET = range(5)
NAV_NONE, SLOT_END = 0xFFFFFFFF, 0xFFFF
FORGET_FEATURE = "NAV_FORGET"       # the radio deletes a time span of its track when asked (NAV FORGET)
FORGET_EVERY_S = 1.0                # while it does, asked how it stands this often
FORGET_TRIES = 3                    # a span asked this often and not deleted (the radio's storage refuses), or
FORGET_BUSY = 30                    # ... answered "busy" this often in a row: then
FORGET_AGAIN_S = 300.0              # ... it is left this long before it is asked again
FLAGS = {0x01: "ready", 0x02: "fix", 0x04: "recording", 0x08: "lock", 0x10: "moving"}
FROM_OLDEST, MORE = 0x01, 0x02
EPOCH = 946684800                   # the radio counts seconds from 2000-01-01 UTC
STATUS = {1: "unknown command", 2: "bad argument", 3: "busy", 4: "unavailable", 7: "refused"}

SSTV_SPOOL = os.environ.get("SSTV_SPOOL", "/run/kestrel-bridge/sstv")    # the panel's pictures to send, as job.*
SSTV_HEARD_RUN = os.environ.get("SSTV_RADIO_RUN", "/run/kestrel-bridge/sstv-rx")   # the radio's, as it comes in
DATA = os.environ.get("TRAMPER_DATA", "/var/lib/tramper-pi")
SSTV_EVERY_S = 2.0                  # the radio's SSTV screen: open or not, what it does
VOICE_SPOOL = os.environ.get("VOICE_SPOOL", "/run/kestrel-bridge/voice")   # the panel's memos for FM, as job.*
VOICE_EVERY_S = 5.0                 # whether the radio's channel would take a memo on FM, for the panel
TRACK_EVERY_S = 0.12                # the radio's SSTV track, while its screen is open (it keeps 0.22 s)

GAP_S = 0.06                        # quiet between a sentence and a frame
REPLY_S = 1.0                       # a reply's longest wait (1 KB at 115200 baud is 90 ms)
PING_EVERY_S = 5.0                  # looking for the radio
INFO_EVERY_S = 10.0                 # with it: new points, the fix
LISTS_EVERY_S = 600.0               # waypoints and courses again at least this often
CLOCK_SLACK_S = 2.0
BACKUP_AFTER_S = 3.0                # the codeplug backed up this long after the radio answers (the GPS copy first)
BACKUP_EVERY_S = 600.0              # and checked again this often
BACKUP_RETRY_S = 120.0              # after a failed read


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
    "label"}], the label where it is on the Pi's USB ("USB 1-1.3": its bus and port path). Where tramper-usb chose the
    radio's cables (usb_choice.py: a Pi with other radios on USB too), only those, in the order chosen, while they're
    plugged in"""
    chosen = usb_choice.chosen("TRAMPER_CABLE")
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
                 dmr_store=None):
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
        self.data_turn = 0              # whose turn it is when packet radio and DMR data are both due
        self.dry_run, self.clock = dry_run, clock
        self.lock = threading.Lock()
        self.pending = None
        self.ser = None
        self.link = None
        self.radio = None               # the radio answering: {"id", "board", "firmware"}
        self.last_line = 0.0
        self.next_ping = self.next_info = self.next_lists = 0.0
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
        self.ball_reads = []            # when the profile is read back after the settings page's changes
        self.ball_next = None           # the profile's first read once a radio answers
        self.ball_last = 0.0            # its last read
        self.ball = None                # the calculator as the radio last gave it (BALL), and when it was said
        self.ball_said = 0.0
        self.forget = None              # the span the radio was asked to delete: {"id", "ticket"} until it has
        self.forget_asked = (None, 0)   # the span asked last, and how often
        self.forget_busy = 0            # "busy" answers in a row
        self.forget_from = 0.0          # no asking before this (monotonic): asked in vain, a while is left
        self.book_seen = None           # BALL's book counter when the saved profiles were last read
        self.book_slots = None          # ... and their records then (hex, None for none)
        self.copy_waits = (0.0, False)  # whether changes made without the radio wait for it (ball_copy.py), and when
        self.ball_version = (None, None)    # the radio's profile record's version, by its firmware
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

    def _flush_aim(self):
        """An aim from the Sight page, three times (the radio takes it once), once the radio answers and its firmware
        takes them; given up after aim.WAIT_S with no radio, at once with one that doesn't take them"""
        job = aim.peek()
        if job is None:
            return
        try:
            line = aim.sentence(job["seq"], job.get("source") or "P", job.get("bearing"), job.get("ref") or "T",
                                job.get("incline"), job.get("range"))
        except (KeyError, TypeError, ValueError) as e:
            aim.drop()
            self.status(aim={"seq": job.get("seq"), "sent": None, "error": "Not an aim: %s" % e})
            return
        if self.dry_run:
            aim.drop()
            self.log(line.strip())
            self.status(aim={"seq": job["seq"], "sent": time.time(), "error": None})
            return
        if self.ser is None or self.radio is None:
            if self._copy_take([{"kind": "aim", "source": job.get("source") or "P", "bearing": job.get("bearing"),
                                 "ref": job.get("ref") or "T", "incline": job.get("incline"),
                                 "range": job.get("range")}]):
                aim.drop()              # the Pi's copy has it, and it waits there for the radio
                self.status(aim={"seq": job["seq"], "sent": None, "kept": time.time(), "error": None})
            elif time.time() - job.get("t", 0) > aim.WAIT_S:
                aim.drop()
                self.status(aim={"seq": job["seq"], "sent": None,
                                 "error": "No radio answered on the cable" if self.ser is not None else
                                 "No programming cable"})
            return
        if self._copy_holds():
            return                      # what waited goes first: the aim after it
        aim.drop()
        if aim.FEATURE not in self.features:
            self.status(aim={"seq": job["seq"], "sent": None,
                             "error": "The radio's firmware doesn't take aims yet: update it (More > Firmware)"})
            return
        for k in range(aim.SENDS):
            if k:
                time.sleep(0.15)
            self.ser.write(line.encode())
            self.ser.flush()
        self.last_line = time.monotonic()
        self.log("Aim:", line.strip())
        self.status(aim={"seq": job["seq"], "sent": time.time(), "error": None})

    def _flush_ball(self):
        """The settings page's changes (ball_profile.py), each three times (the radio takes each once), once the radio
        answers and its firmware takes them; then the profile read back twice. Given up after ball_profile.WAIT_S with
        no radio, at once with one whose firmware doesn't take them"""
        ops = ball_profile.peek()
        if not ops:
            return
        if self.dry_run:
            for op in ball_profile.take():
                self.log(ball_profile.line_of(op).strip())
            return
        if self.ser is None or self.radio is None:
            if time.time() - ops[0].get("t", 0) > ball_profile.WAIT_S:
                ops = ball_profile.take()
                if self._copy_take([{"kind": "op", "op": o["op"], "slot": o["slot"], "name": o.get("name") or ""}
                                    if "op" in o else {"kind": "set", "index": o["index"], "value": o["value"]}
                                    for o in ops]):
                    self.status(ball_set={"sent": None, "kept": time.time(), "error": None})
                    return
                self.status(ball_set={"sent": None, "error": "No radio answered on the cable" if self.ser is not None
                                      else "No programming cable"})
            return
        if self._copy_holds():
            return                      # what waited for the radio goes first
        ops = ball_profile.take()
        if ball_profile.FEATURE not in self.features:
            self.status(ball_set={"sent": None,
                                  "error": "The radio's firmware doesn't take settings yet: update it (More > Firmware)"})
            return
        sent = 0
        no_book = False
        for op in ops:
            if "op" in op and ball_profile.BOOK_FEATURE not in self.features:
                no_book = True              # a saved profile's operation, a firmware without them
                continue
            try:
                line = ball_profile.line_of(op).encode()
            except (KeyError, TypeError, ValueError):
                continue
            for k in range(ball_profile.SENDS):
                if k:
                    time.sleep(0.04)
                self.ser.write(line)
                self.ser.flush()
            sent += 1
            time.sleep(0.04)
        self.last_line = time.monotonic()
        # what the radio made of them: at once as it is now (BALL), else saved
        live = ball_profile.LIVE in self.features
        self.ball_reads = [self.last_line + 0.15, self.last_line + 0.6] if live else \
            [self.last_line + 1.0, self.last_line + 3.5]
        self.log("Ballistics settings sent:", sent)
        self.status(ball_set={"seq": ops[-1].get("seq"), "count": sent, "sent": time.time(),
                              "error": "The radio's firmware doesn't keep saved profiles yet: update it "
                                       "(More > Firmware)" if no_book else None})

    def _ball_due(self, now):
        if self.radio is None or "BALL_AIM" not in self.features:
            return False
        if self.ball_reads and now >= self.ball_reads[0]:
            return True
        if self.ball_next is not None and now >= self.ball_next:
            return True
        every = BALL_POLL_S if ball_profile.LIVE in self.features else BALL_READ_EVERY_S
        if ball_profile.watched() is None:      # (the first read comes with ball_next, once a radio answers)
            every = BALL_IDLE_S if ball_profile.LIVE in self.features and self.ball_last else None
        return every is not None and now - self.ball_last >= every

    def _ball_read(self):
        """The calculator for the settings page: as it is now with BALL (the values, the solution and the effect as
        the radio shows them, the sensor's reading, the chart's rows when the page wants them), else its profile as
        saved (CPKV GET)"""
        now = time.monotonic()
        self.ball_reads = [t for t in self.ball_reads if t > now]
        self.ball_next = None
        self.ball_last = now
        if ball_profile.LIVE in self.features:
            self._ball_live()
            return
        try:
            d = self._request(CPKV, struct.pack("<BHH", CPKV_GET, ball_profile.KEY, 0))
        except LinkError as e:
            if str(e) != "unavailable":
                raise
            d = b"\0\0"                # no profile saved: the radio's defaults
        n = d[0] | d[1] << 8 if len(d) >= 2 else 0
        self.status(ballistics={"rec": bytes(d[2:2 + n]).hex(), "length": n, "read": time.time(),
                                "radio": self.radio["id"]})

    def _ball_live(self):
        """BALL: the state (its head alone when nothing changed), the chart's rows when the page wants them and they
        are new; the status written when something changed, and every BALL_STATUS_S"""
        wants = ball_profile.watched()
        wants = ball_profile.WANT_EFFECT if wants is None else wants
        have = (self.ball["serial"], self.ball["flags"]) if self.ball else None
        st = ball_profile.decode_state(self._request(ball_profile.CMD, ball_profile.state_request(wants, have)))
        new = self.ball is None or "values" in st
        if new:
            if not st["flags"] & ball_profile.LOADED:
                st.update(values=None, main="", effect="", sensor="")
            elif "values" not in st:        # the radio has nothing newer than we do, but we had nothing
                st = ball_profile.decode_state(self._request(ball_profile.CMD, ball_profile.state_request(wants)))
            old_rows = self.ball.get("rows") if self.ball else None
            self.ball = dict(st, rows=old_rows if old_rows and old_rows.get("serial") == st["serial"] else None)
        if (wants & ball_profile.WANT_DOPE) and (st["flags"] & ball_profile.DOPE) and \
                (not self.ball.get("rows") or self.ball["rows"]["serial"] != st["serial"]):
            self.ball["rows"] = ball_profile.decode_rows(self._request(ball_profile.CMD, bytes([ball_profile.OP_ROWS])))
            new = True
        now = time.monotonic()
        if new or now - self.ball_said >= BALL_STATUS_S:
            self.ball_said = now
            self.status(ballistics=dict(self.ball, live=True, read=time.time(), radio=self.radio["id"]))
        if new and self.ball.get("values"):
            version = self._ball_record_version()
            self._copy_follow(record=ball_copy.record_of(self.ball["values"], version) if version else None,
                              state=self.ball, rows=self.ball.get("rows"))
        if "book" in st and st["book"] != self.book_seen and ball_profile.BOOK_FEATURE in self.features:
            self._book_read(st["book"])

    def _book_read(self, book):
        """The saved profiles (ball_profile.py): each slot's record (CPKV GET; none saved: None), for the settings
        page, at the book counter they were read at"""
        slots = []
        for n in range(ball_profile.BOOK_SLOTS):
            try:
                d = self._request(CPKV, struct.pack("<BHH", CPKV_GET, ball_profile.BOOK_KEY + n, 0))
            except LinkError as e:
                if str(e) != "unavailable":
                    raise
                slots.append(None)
                continue
            length = d[0] | d[1] << 8 if len(d) >= 2 else 0
            slots.append(bytes(d[2:2 + length]).hex() if length else None)
        self.book_seen, self.book_slots = book, slots
        self.status(ball_book={"book": book, "slots": slots, "read": time.time(), "radio": self.radio["id"]})
        self.log("Ballistics saved profiles read:", sum(1 for s in slots if s))
        self._copy_follow(book=slots)

    # --- The Pi's own copy of the calculator (ball_copy.py) ---
    def _ball_record_version(self):
        """The profile record's version the radio's firmware writes (its build's description), or None"""
        git = (self.radio or {}).get("firmware")
        if self.ball_version[0] != git or self.ball_version[1] is None:
            try:
                desc, _ = ball_profile.description(ball_copy.release_dirs())
                self.ball_version = (git, desc["record"]["version"] if desc else None)
            except (KeyError, TypeError):
                self.ball_version = (git, None)
        return self.ball_version[1]

    def _copy_follow(self, record=None, book=None, state=None, rows=None):
        """The radio's calculator into the Pi's copy (not while changes made without it wait for it)"""
        try:
            ball_copy.take(self.radio["id"], record, book, state, rows,
                           {"sets": ball_profile.FEATURE in self.features,
                            "book": ball_profile.BOOK_FEATURE in self.features})
        except OSError as e:
            self.log("Ballistics copy:", e)

    def _copy_waits(self):
        """Changes made without the radio wait for it (read again once a second at most: it's asked often)"""
        t, waits = self.copy_waits
        if time.monotonic() - t >= 1.0:
            try:
                waits = bool(ball_copy.waiting()["changes"])
            except OSError:
                waits = False
            self.copy_waits = (time.monotonic(), waits)
        return waits

    def _copy_holds(self):
        """The calculator's own changes wait: what waited without the radio goes to it first"""
        return self.radio is not None and ball_profile.FEATURE in self.features and self._copy_waits()

    def _copy_take(self, changes):
        """Changes for a radio that isn't there, into the Pi's copy to wait for it: False when the copy can't have
        them (no calculator on the Pi yet, the radio never read)"""
        try:
            said = ball_copy.apply(changes, weather=ball_copy.weather_now())
        except (ball_copy.EngineError, ValueError, OSError) as e:
            self.log("Ballistics copy:", e)
            return False
        self.copy_waits = (0.0, True)
        self.log("Ballistics, on the Pi:", "; ".join(s for s in said if s))
        return True

    def _copy_due(self):
        """What waited for the radio is to be sent: it answers, takes settings, and its saved profiles are read
        (operations go by the names the radio has)"""
        if self.radio is None or ball_profile.FEATURE not in self.features or not self._copy_waits():
            return False
        return ball_profile.BOOK_FEATURE not in self.features or self.book_slots is not None

    def _copy_send(self):
        """What waited, to the radio, before anything else for its calculator: the settings in order, each three times
        (taken once), an operation on the slot the radio has under the profile's name, given a moment for its write
        (the radio queues two at most); then what it made of them read back"""
        changes = ball_copy.waiting()["changes"]
        book = ball_profile.BOOK_FEATURE in self.features
        out, left, ids = ball_copy.plan(changes if book else [c for c in changes if c["kind"] == "set"],
                                        ball_copy.names([s or "" for s in self.book_slots or []]))
        if not book:
            n = sum(1 for c in changes if c["kind"] != "set")
            if n:
                left.append("%d saved profile change%s left out: the radio's firmware doesn't keep saved profiles"
                            % (n, "" if n == 1 else "s"))
            ids = [c.get("id") for c in changes]
        taken = {o.get("seq") for o in ball_profile.peek()}     # numbers the page's own changes have: not these
        seq = int(time.time() * 10) % 100000
        for entry in out:
            while seq in taken:
                seq = (seq + 1) % 100000
            line = ball_profile.line_of(dict(entry, seq=seq)).encode()
            seq = (seq + 1) % 100000
            for k in range(ball_profile.SENDS):
                if k:
                    time.sleep(0.04)
                self.ser.write(line)
                self.ser.flush()
            time.sleep(0.4 if "op" in entry else 0.06)
        self.last_line = time.monotonic()
        ball_copy.sent(ids, len(out), left)
        self.copy_waits = (0.0, False)
        self.ball_reads = [self.last_line + 0.15, self.last_line + 0.6, self.last_line + 1.5]
        self.log("Ballistics: %d change%s made without the radio sent%s" % (
            len(out), "" if len(out) == 1 else "s", "; " + "; ".join(left) if left else ""))
        self.status(ball_set={"sent": time.time(), "count": len(out), "error": None, "waited": len(out),
                              "left": left})

    def _request(self, cmd, payload=b""):
        self._flush_weather()
        self._flush_aim()               # between the requests of a long GPS copy too: an aim is wanted at once
        self._flush_ball()              # ... and the settings page's changes
        wait = GAP_S - (time.monotonic() - self.last_line)
        if wait > 0:
            time.sleep(wait)
        return self.link.request(cmd, payload)

    def _gps(self, **kw):
        self.gps.update(kw, updated=time.time())
        self.status(gps=dict(self.gps))

    # --- the port ---
    def _open(self):
        import serial
        name = self.want or find_port()
        if name is None:
            chosen = usb_choice.chosen("TRAMPER_CABLE")
            self.status(cable=None, cable_error="No programming cable found" if chosen is None else
                        "The chosen programming cable isn't plugged in" if chosen else
                        "No programming cable chosen yet (sudo tramper-usb on the Pi)")
            self._gps(state="no cable")
            return False
        self.ser = serial.Serial(name, 115200, timeout=0.05, write_timeout=2)
        low_latency(name)
        self.link = Link(self.ser)
        self.log("Cable on", name)
        self.status(cable=name, cable_error=None)
        self._gps(state="looking", port=name)
        self.next_ping = 0.0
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
        if self.packet is not None:
            self.packet.reset(radio)
        if self.dgram is not None:
            self.dgram.reset(radio, self.features if radio is not None else None)

    def _data_step(self, now):
        """Packet radio's turn with the radio, or DMR data's: whichever is due, in turn when both are. True if one
        had it"""
        both = (self.packet, self.dgram)
        for k in (self.data_turn, 1 - self.data_turn):
            if both[k] is not None and both[k].due(now):
                self.data_turn = 1 - k
                both[k].step(now)
                return True
        return False

    def run(self):
        while True:
            try:
                if self.dry_run:
                    self._flush_weather()
                    self._flush_aim()
                    self._flush_ball()
                    time.sleep(0.2)
                    continue
                if self.ser is None and not self._open():
                    self._flush_aim()           # to give up on one in time
                    self._flush_ball()
                    time.sleep(3)
                    continue
                self._flush_weather()
                self._flush_aim()
                self._flush_ball()
                now = time.monotonic()
                if self.packet is not None:
                    self.packet.tick()
                if self.dgram is not None:
                    self.dgram.tick()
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
                elif self._copy_due():
                    self._copy_send()
                elif self._ball_due(now):
                    self._ball_read()
                elif self._data_step(now):
                    pass
                elif self.radio is not None and "HOST_VOICE" in self.features and now >= self.next_voice:
                    self._voice_poll()
                elif self.radio is not None and self.backup_due is not None and now >= self.backup_due:
                    self._backup()
                elif self.radio is not None and (now >= self.next_info or gps_store.nudged()):
                    self._sync()
                fast = self.hearing is not None or (self.packet is not None and self.packet.busy()) or \
                    (self.dgram is not None and self.dgram.busy())
                time.sleep(0.02 if fast else 0.1)
            except NoAnswer:
                self.misses += 1
                if self.radio is not None and self.misses >= 3:
                    self.log("The radio stopped answering")
                    self.radio = None
                    self._data_reset(None)
                    self._gps(state="no answer", radio=None)
                    self._sstv_gone("The radio's SSTV screen: the radio stopped answering")
                    self.next_ping = time.monotonic() + PING_EVERY_S
            except LinkError as e:
                self.log("Radio:", e)
                self.next_info = time.monotonic() + INFO_EVERY_S
            except Exception as e:      # the cable pulled out, a port gone: open it again
                self._close(e)
                time.sleep(2)

    def _find_radio(self):
        try:
            self._request(PING, b"tramper")
        except NoAnswer:
            self.next_ping = time.monotonic() + PING_EVERY_S
            self._gps(state="no answer")      # the cable is in, the radio off or in another cable's place
            return
        text = self._request(VERSION).decode("ascii", "replace")
        kv = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        try:
            uid = self._request(INFO_CHIP)[6:18].hex()
        except LinkError:
            uid = "radio"
        self.features = kv.get("features", "").split(",")
        self.radio = {"id": uid, "board": kv.get("board", "radio"), "firmware": kv.get("git", ""),
                      "aims": aim.FEATURE in self.features,     # its calculator takes the Sight page's aims
                      "sets": ball_profile.FEATURE in self.features,    # ... and the settings page's changes
                      "book": ball_profile.BOOK_FEATURE in self.features,   # ... and keeps saved profiles
                      "forgets": FORGET_FEATURE in self.features}   # it deletes a day of its track when asked
        self.forget, self.forget_asked, self.forget_busy, self.forget_from = None, (None, 0), 0, 0.0
        self.ball_next = time.monotonic() + 2.0 if "BALL_AIM" in self.features else None
        self.ball = None
        self.book_seen = self.book_slots = None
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
        self._data_step(time.monotonic())

    def _sync(self):
        info = decode_info(self._request(NAV, bytes([NAV_INFO])))
        self.misses = 0
        self.next_info = time.monotonic() + INFO_EVERY_S
        self._gps(info=info)
        if "ready" not in info["flags"]:
            self._gps(state="connected", error="The radio has no navigation storage")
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
                raise LinkError("The radio's firmware can't play memos: update Tramper Nav Basic (More > Firmware)")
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
