#!/usr/bin/env python3
# fake_lily.py - a LilyGO radio with Tropo on it, for the tests that have no simulator of its firmware (its own code, run
# by test_radio_lily_sim.py): the firmware's docs/cable.md in Python, as much as the Pi and the tablet ask of it. Board
# answers LINK and BOARD; FakeLily is the whole radio on a pseudo-terminal, with a GPS track and packet radio too
# (Tropo Tab's tests plug it in as a T-Beam Supreme). FakeP4 is a T-Display P4: settings of its own, and a port that has
# a speed, so that what comes at another one is rubbish to it. FakeDeck is a T-Deck, which is told which radio is inside it. FakeRelay is a
# relay on a T3-S3, which has no GPS.
#
#   with FakeLily() as r:  ...r.port...           (r.port: the device to open, at any baud rate; a FakeP4's at 115200)
#   tests/fake_lily.py [p4|deck|relay]            one by itself, for a program to be tried with

import binascii
import copy
import json
import os
import select
import struct
import sys
import termios
import threading
import time
import tty

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"), os.path.dirname(os.path.abspath(__file__))]
import radio_lily       # noqa: E402
import radio_link       # noqa: E402
import radio_packet     # noqa: E402
import test_radio_packet     # noqa: E402
from fake_radio import SOF, crc16, frame     # noqa: E402
from radio_link import LinkError, NoAnswer      # noqa: E402

SETTINGS = {
    "board": "LilyGO T-Beam Supreme", "version": "0.1", "call": "ZL0TST", "ssid": 7, "freq_mhz": "865.0000", "freq_min": 864.25,
    "freq_max": 927.75, "freq_range": "864.25 to 867.75 or 915.25 to 927.75 MHz", "freq_ranges": [[864.25, 867.75], [915.25, 927.75]],
    "freq_spots": [{"mhz": "865.000", "what": "licence-free (default)"}, {"mhz": "866.000", "what": "licence-free, a second"},
                   {"mhz": "926.500", "what": "33 cm ham band, wide"}],
    "dm32": False, "power_dbm": 22, "power_min": -9, "power_max": 22, "radio_on": True, "calling": 2,
    "callings": [{"id": 2, "name": "LoRa SF7 (the usual one)", "dm32": False}, {"id": 12, "name": "Fast: 100k, close range", "dm32": False}],
    "top": 6, "levels": [{"id": 1, "name": "LoRa 0.3k"}, {"id": 6, "name": "15k"},
                         {"id": 13, "name": "300k wide", "note": "300k is about 450 kHz wide: check the band is clear"}],
    "beacon_min": 0, "beacon_text": "T-Beam", "trim_ppm": 0, "screen_off": 2, "contrast": 1, "flip": False, "blink": True,
    "usb_charge": False, "beacon_wx": True, "replies": ["OK", "Yes", "No", "On my way", "At camp", "Where are you?", "Running late", "Need help"],
    "reply_len": 40, "track_m": 15}
STATE = {"battery_mv": 3910, "battery_pct": 67, "gps": "looking", "sats": 4, "gps_name": "u-blox M10 SPG 5.10", "southpan": True,
         "charging": False, "fan": False, "radio": "listening", "unread": 0, "heard": 0}

# What its GPS hears (BOARD GET 2): [system, number, height over the horizon, bearing, signal, in the fix]
STARS = [["G", 2, 62, 48, 44, 1], ["G", 5, 18, 210, 33, 1], ["G", 7, 71, 300, 47, 1], ["G", 9, 33, 95, 41, 1], ["G", 13, 45, 160, 43, 1], ["G", 14, 12, 250, 27, 0],
         ["G", 20, 8, 30, 0, 0], ["G", 30, 52, 340, 45, 1], ["R", 1, 40, 120, 38, 1], ["R", 2, 66, 20, 42, 1], ["R", 3, 22, 330, 31, 1], ["R", 17, 15, 190, 24, 0],
         ["R", 18, 55, 230, 40, 1], ["E", 3, 48, 75, 42, 1], ["E", 5, 70, 140, 45, 1], ["E", 9, 25, 280, 34, 1], ["E", 24, 35, 10, 39, 1], ["E", 25, -1, -1, 21, 0],
         ["E", 31, 58, 260, 44, 1], ["C", 6, 60, 350, 40, 1], ["C", 9, 44, 320, 37, 1], ["C", 16, 50, 15, 38, 1], ["C", 21, 30, 60, 35, 1], ["C", 34, 75, 200, 46, 1],
         ["C", 39, 20, 170, 29, 0], ["C", 59, 38, 355, 32, 0], ["J", 2, 64, 340, 41, 0], ["J", 3, 57, 330, 40, 0], ["S", 122, 29, 342, 37, 0]]
SKY = {"has": True, "fix": True, "word": "3D fix", "why": "", "mode": 3, "used": sum(s[5] for s in STARS), "heard": sum(s[4] > 0 for s in STARS),
       "off_m": 2.8, "off_own": True, "hdop": 0.7, "vdop": 1.0, "pdop": 1.2, "corrected": True, "still": True, "ran_s": 812, "first_s": 34, "held_s": 778,
       "name": "u-blox M10 SPG 5.10", "sky": STARS}
SKY_NONE = {"has": True, "fix": False, "word": "Looking", "why": "It takes 4 satellites or more. Give it more of the sky.", "mode": 1, "used": 0, "heard": 2,
            "corrected": False, "still": False, "ran_s": 95, "name": "u-blox M10 SPG 5.10", "sky": [["G", 7, 71, 300, 31, 0], ["G", 30, -1, -1, 24, 0]]}

# A T-Display P4's, as its firmware gives them
SETTINGS_P4 = {
    "board": "LilyGO T-Display P4", "app": "Tropo P4", "version": "0.1", "call": "ZL0TST", "ssid": 7, "freq_mhz": "432.650", "freq_min": 430.0,
    "freq_max": 440.0, "freq_range": "430 to 440 MHz", "freq_ranges": [[430, 440]], "dm32": True, "power_dbm": 22, "power_min": -9, "power_max": 22,
    "radio_on": True, "calling": 0, "callings": [{"id": 0, "name": "Shared (works with DM-32UVs)", "dm32": True},
                                                 {"id": 2, "name": "LoRa SF7 (farther, no DM-32UV)", "dm32": False}],
    "freq_spots": [{"mhz": "432.650", "what": "packet, data (default)"}, {"mhz": "432.575", "what": "APRS and simplex data"}],
    "top": 6, "levels": [{"id": 6, "name": "15k"}, {"id": 11, "name": "38k wide", "note": "38k is about 60 kHz wide: use a clear frequency"}],
    "beacon_min": 0, "beacon_text": "T-Display P4", "beacon_wx": False, "trim_ppm": 0.0, "track_m": 15, "own": [
        {"head": "Its screen", "rows": [
            {"id": "brightness", "name": "Brightness", "kind": "range", "min": 1, "max": 16, "value": 12},
            {"id": "night", "name": "Night colors", "note": "Red on black", "kind": "switch", "value": False},
            {"id": "sleep_s", "name": "Turn off after", "kind": "choice", "options": [[30, "30 seconds"], [120, "2 minutes"], [0, "Never"]], "value": 120}]},
        {"head": "Its battery", "rows": [
            {"id": "saver", "name": "Battery saver", "note": "Half the light, and the screen off after 30 seconds", "kind": "choice",
             "options": [[0, "Below 20%"], [1, "Always"], [2, "Never"]], "value": 0},
            {"id": "gps_stays", "name": "GPS on with the screen off", "note": "Even when nothing needs it", "kind": "switch", "value": False}]}]}
STATE_P4 = {"battery_mv": 3910, "battery_pct": 67, "charging": True, "gps": "fix", "sats": 14, "radio": "listening", "unread": 0, "heard": 0,
            "own": [["Antenna", "The one inside the case"], ["Its card", "28.0 GB free of 128 GB"]]}


# A T-Deck's, as its firmware gives them: with the 868/915 MHz radio; and what is another with the one for 433 MHz (its row "deck" is 0 then)
SETTINGS_DECK = {
    "board": "LilyGO T-Deck", "radio": "SX1262, 865 MHz", "app": "Tropo Deck", "version": "0.1", "call": "ZL0TST", "ssid": 7,
    "freq_mhz": "865.000", "freq_min": 864.25, "freq_max": 927.75, "freq_range": "864.25 to 867.75 or 915.25 to 927.75 MHz",
    "freq_ranges": [[864.25, 867.75], [915.25, 927.75]], "dm32": False, "power_dbm": 22, "power_min": -9, "power_max": 22, "radio_on": True,
    "calling": 2, "callings": [{"id": 2, "name": "LoRa SF7 (the usual one)", "dm32": False}, {"id": 12, "name": "Fast: 100k, close range", "dm32": False}],
    "freq_spots": [{"mhz": "865.000", "what": "licence-free (default)"}, {"mhz": "926.500", "what": "33 cm ham band, wide"}],
    "top": 6, "levels": [{"id": 6, "name": "15k"}, {"id": 11, "name": "38k wide", "note": "38k is about 60 kHz wide: use a clear frequency"}],
    "beacon_min": 0, "beacon_text": "T-Deck", "beacon_wx": False, "trim_ppm": 0.0, "track_m": 15, "own": [
        {"head": "Which T-Deck it is", "rows": [
            {"id": "deck", "name": "Radio inside", "note": "Its frequency starts again on that band", "kind": "choice",
             "options": [[0, "433 MHz (70 cm)"], [1, "868 or 915 MHz"], [2, "868/915, tried on 70 cm"]], "value": 1}]},
        {"head": "Its screen", "rows": [
            {"id": "brightness", "name": "Brightness", "kind": "range", "min": 1, "max": 16, "value": 12},
            {"id": "night", "name": "Night colors", "note": "Red on black", "kind": "switch", "value": False},
            {"id": "kb_light", "name": "Keyboard light", "kind": "switch", "value": False}]},
        {"head": "When a message comes", "rows": [
            {"id": "beep", "name": "Beep", "kind": "switch", "value": True},
            {"id": "volume", "name": "Volume of voice memos", "kind": "range", "min": 1, "max": 10, "value": 8},
            {"id": "keep", "name": "Keep what comes for here", "note": "Up to 40 messages and files, while nothing is on its cable", "kind": "switch", "value": True}]}]}
SETTINGS_DECK_433 = dict({k: SETTINGS_P4[k] for k in ("freq_mhz", "freq_min", "freq_max", "freq_range", "freq_ranges", "dm32", "calling", "callings", "freq_spots")},
                         radio="SX1262, 433 MHz")
STATE_DECK = {"battery_mv": 3910, "battery_pct": 67, "gps": "fix", "sats": 14, "radio": "listening", "unread": 0, "heard": 0,
              "own": [["Its map", "Topo50 and Topo250, North Island"]]}
# A relay's, on a T3-S3: it has no GPS, no messages and no track, some of what it is asked has other names, and some of its own are words
SETTINGS_RELAY = {
    "board": "LilyGO T3-S3", "app": "Tropo Relay", "version": "0.1",
    "names": {"call": "Its name: 3 to 6 letters and digits. It needs no callsign", "ssid": "A number after it", "blink": "Blink the light when it passes something on"},
    "call": "RELAY1", "ssid": 0, "freq_mhz": "865.0000", "freq_min": 864.25, "freq_max": 867.75, "freq_range": "864.25 to 867.75 MHz",
    "freq_ranges": [[864.25, 867.75]], "dm32": False, "power_dbm": 22, "power_min": -9, "power_max": 22, "radio_on": True, "calling": 2,
    "callings": SETTINGS["callings"], "freq_spots": SETTINGS["freq_spots"][:2], "top": 6, "levels": SETTINGS["levels"], "beacon_min": 10, "beacon_text": "Relay", "trim_ppm": 0,
    "screen_off": 2, "contrast": 1, "flip": False, "blink": True, "wifi_on": False, "wifi_nets": [], "own": [
        {"head": "Relay", "rows": [
            {"id": "passes", "name": "Pass on what it hears", "note": "Off: it is a plain radio", "kind": "switch", "value": True},
            {"id": "place", "name": "Where it stands", "note": "Latitude and longitude, for the others' maps", "kind": "place", "value": "", "max": 40}]},
        {"head": "Its own Wi-Fi", "rows": [
            {"id": "ap_on", "name": "On", "note": "Tropo-RELAY1, for Tropo Chat near it and its page, http://192.168.77.1", "kind": "switch", "value": True},
            {"id": "ap_pw", "name": "Its password", "note": "8 to 63 letters", "kind": "text", "value": "35091237", "max": 63}]},
        {"head": "Your Wi-Fi as well", "rows": [
            {"id": "wifi_on", "name": "On", "note": "What is on Tropo Chat there is on it here too", "kind": "switch", "value": False},
            {"id": "wifi_ssid", "name": "Its name", "kind": "text", "value": "", "max": 32},
            {"id": "wifi_pw", "name": "Its password", "kind": "secret", "value": "", "max": 63}]}]}
STATE_RELAY = {"battery_mv": 3910, "battery_pct": 67, "radio": "listening", "heard": 2, "own": [
    ["Passed on", "31 for everybody, 12 for one station"], ["The last", "ZL2XYZ-9 > all, 12 s ago"], ["Its own Wi-Fi", "Tropo-RELAY1, 0 on it"]],
    "ip": "", "clash": False, "hears": [{"call": "ZL2XYZ-9", "rssi": -92, "ago_s": 12}, {"call": "ZL1ABC-7", "rssi": -108, "ago_s": 95}]}
NOT_TOLD = ["Which T-Deck", "Not chosen yet"]       # (until somebody has said which it is, its state has this first, and its settings say that that goes first)


class Board:
    """The firmware's side of LINK and BOARD, as its docs/cable.md has it"""

    def __init__(self):
        self.begin = self.buf = None
        self.jobs, self.got, self.held, self.asked = {}, [], [], []
        self.say, self.dead, self.busy, self.seq, self.seen = None, False, 0, 0, 0
        self.settings, self.state, self.sky = copy.deepcopy(SETTINGS), dict(STATE), copy.deepcopy(SKY)
        self.puts, self.gets, self.host, self.time = [], [], None, None

    def came(self, src, ptype, data, age=0):
        self.seq += 1
        self.held.append((self.seq, src, ptype, data, age))

    def restart(self):
        self.begin = self.buf = None
        self.jobs = {}

    def link(self, q):
        if self.dead:
            raise NoAnswer("no answer")
        op, self.asked = q[0], self.asked + [q[0]]
        if op == radio_lily.OP_BEGIN:
            h, ptype, flags, air, length, crc = struct.unpack_from("<IBBIII", q, 1)
            if self.busy:
                self.busy -= 1
                return bytes([9]) + b"Several are going already"
            if self.say:
                return bytes([4]) + self.say.encode()
            self.begin, self.buf = (h, ptype, flags, air, length, crc, q[19:].decode()), b""
            return b"\0"
        if op == radio_lily.OP_DATA:
            at = struct.unpack_from("<I", q, 1)[0]
            if self.begin is None or at > len(self.buf) or len(q) - 5 > 1019:
                raise LinkError("BAD_ARG")
            self.buf = self.buf[:at] + q[5:]
            return b""
        if op == radio_lily.OP_GO:
            if self.begin is None or len(self.buf) != self.begin[4] or binascii.crc32(self.buf) != self.begin[5]:
                raise LinkError("BAD_ARG")
            self.got.append((self.begin[6], self.begin[1], self.begin[2] & 1, self.begin[3], self.buf))
            self.jobs[self.begin[0]] = [radio_lily.ST_QUEUED, 6, 0, len(self.buf), 0]
            self.begin = None
            return b"\0"
        if op == radio_lily.OP_JOBS:
            return bytes([len(self.jobs)]) + b"".join(struct.pack("<IBBIII", h, *j) for h, j in self.jobs.items())
        if op == radio_lily.OP_CANCEL:
            j = self.jobs.get(struct.unpack_from("<I", q, 1)[0])
            if j is None or j[0] > radio_lily.ST_SENDING:
                raise LinkError("REFUSED")
            j[0] = radio_lily.ST_FAILED
            return b""
        if op == radio_lily.OP_NEXT:
            taken = struct.unpack_from("<I", q, 1)[0]
            self.held = [h for h in self.held if h[0] > taken]
            if not self.held:
                return b"\0"
            seq, src, ptype, data, age = self.held[0]
            return struct.pack("<BIBBhII", len(self.held), seq, ptype, 6, -90, age, len(data)) + \
                src.encode().ljust(10, b"\0") + b"ZL0TST-7".ljust(10, b"\0")
        if op == radio_lily.OP_TAKE:
            seq, at = struct.unpack_from("<II", q, 1)
            if not self.held or self.held[0][0] != seq:
                raise LinkError("BAD_ARG")
            return self.held[0][3][at:at + 1023]
        if op == radio_lily.OP_COMING:
            return bytes([1]) + struct.pack("<BII", 4, 500, 2000) + b"ZL2XYZ-9".ljust(10, b"\0")
        if op == radio_lily.OP_PEERS:
            return bytes([1]) + struct.pack("<I", 220000) + b"ZL2XYZ-9".ljust(10, b"\0") + struct.pack("<BBhII", 6, 3, -101, 12, 40000)
        if op == radio_lily.OP_SEEN:
            self.seen += 1
            return b""
        raise LinkError("BAD_ARG")

    def request(self, cmd, q):
        assert cmd == radio_lily.BOARD
        if self.dead:
            raise NoAnswer("no answer")
        if q[0] == radio_lily.B_GET:
            at = struct.unpack_from("<I", q, 2)[0]
            if at == 0:                 # (made once, and the rest is of that one, as in the firmware: what changes in between is in the next)
                self.text = json.dumps([self.settings, self.state, self.sky][q[1]]).encode()
                self.gets.append(q[1])
            return struct.pack("<I", len(self.text)) + self.text[at:at + 100]
        if q[0] == radio_lily.B_PUT:
            assert len(q) <= 1024
            new = json.loads(q[1:])
            self.puts.append(new)
            own = radio_lily.own_rows(self.settings)
            refused = [{"field": k, "why": "0 to 15"} for k, v in new.items() if k == "ssid" and v > 15] + \
                [{"field": k, "why": "Not one of the choices there are"} for k, v in new.items() if k in own and not radio_lily.own_ok(own[k], v)]
            for k, v in new.items():
                if k not in [r["field"] for r in refused]:
                    (own[k] if k in own else self.settings)["value" if k in own else k] = v
            return json.dumps({"refused": refused}).encode()
        if q[0] == radio_lily.B_HOST:
            self.host = q[1]
            return b""
        if q[0] == radio_lily.B_SPEED:
            return self.speed(struct.unpack_from("<I", q, 1)[0])
        self.time = struct.unpack_from("<Q", q, 1)[0]
        if self.state.get("gps") == "fix":
            raise LinkError("REFUSED")
        return b""

    def speed(self, baud):
        raise LinkError("UNAVAILABLE")      # (a T-Beam's port has none)


STATUS = {"BAD_ARG": 2, "UNAVAILABLE": 4, "REFUSED": 7}


class FakeLily(Board):
    """A T-Beam Supreme (or another board) on a pseudo-terminal, somewhere on the Hakarimata Range"""

    def __init__(self, board="T-BEAM-SUPREME", radio="SX1262, 865 MHz", call="ZL0TST-7", points=40, uid=b"TBSUPR\xa1\xb2\xc3\xd4\xe5\x01"):
        super().__init__()
        self.version = ("proto=1\nview=6\ngit=fake\nboard=%s\nradio=%s\nfeatures=NAV,NAV_FORGET,PACKET,LINK_MSG,BOARD,MSG_ALL,SKY\n"
                        "req_max=1024\nreply_max=1024\n" % (board, radio)).encode()
        self.call, self.points, self.uid, self.hz, self.t0 = call, points, uid, 865000000, time.time()
        self.packet = test_radio_packet.FakeRadio(type("Clock", (), {"t": property(lambda s: time.time())})(), call)
        self.lines, self.beacons = [], 0
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        self.port, self.stopped = os.ttyname(self.slave), False
        self.listener = threading.Thread(target=self._listen, daemon=True)
        self.listener.start()

    # --- the port ---
    def _listen(self):
        buf = bytearray()
        while not self.stopped:
            try:
                if not select.select([self.master], [], [], 0.1)[0]:
                    continue
                buf += self.hears(os.read(self.master, 4096))
            except OSError:
                return
            while buf:
                i = buf.find(SOF)
                if i:                           # a weather meter's sentence, or the start of a frame still coming
                    n = len(buf) if i < 0 else i
                    if i < 0 and buf[-1:] == SOF[:1]:
                        n -= 1
                    self.lines.append(bytes(buf[:n]))
                    del buf[:n]
                    if i < 0:
                        break
                    continue
                if len(buf) < 6 or len(buf) < 8 + (buf[4] | buf[5] << 8):
                    break
                size = buf[4] | buf[5] << 8
                f = bytes(buf[:8 + size])
                del buf[:8 + size]
                if crc16(f[2:6 + size]) == f[6 + size] | f[7 + size] << 8 and not self.dead:
                    self.heard()
                    try:
                        os.write(self.master, self.says(self._answer(f[2], f[3], f[6:6 + size])))
                    except OSError:         # closed meanwhile
                        return
                    self.answered()

    def _answer(self, cmd, seq, q):
        try:
            return frame(cmd | 0x80, seq, b"\0" + self.ask(cmd, q))
        except LinkError as ex:
            return frame(cmd | 0x80, seq, bytes([STATUS.get(str(ex), 1)]))
        except test_radio_packet.LinkError:
            return frame(cmd | 0x80, seq, b"\x02")

    def hears(self, b):                 # what reaches it of what was sent, and of what it says
        return b

    says = hears

    def heard(self):
        pass

    answered = heard

    def close(self):
        """Its thread is through first: the number of a closed file is the next one's that is opened, and an answer that came
        after that went into another test's database"""
        self.stopped = True
        self.listener.join(5)
        os.close(self.slave)
        self.listener.join(5)               # (one whose answer nobody reads ends with that)
        os.close(self.master)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # --- the commands ---
    def ask(self, cmd, q):
        if cmd == radio_link.PING:
            return q
        if cmd == radio_link.VERSION:
            return self.version
        if cmd == radio_link.INFO_CHIP:
            return bytes(6) + self.uid + bytes(10) + b"\x02"
        if cmd == radio_link.NAV:
            return self._nav(q)
        if cmd == radio_link.APRS:
            if q[0] == 1:
                self.beacons += 1
            elif q[0] == radio_link.APRS_OP_SET and q[1] == 29:
                self.hz = struct.unpack_from("<I", q, 2)[0]
                self.settings["freq_mhz"] = "%.4f" % (self.hz / 1e6)
            return b""
        if cmd == 0x09:             # GET_VIEW
            return self._view(q[0])
        if cmd == radio_packet.PKT:
            self.packet.tick()
            return self.packet.request(cmd, q)
        if cmd == 0x2F:
            return self._poll() if q[0] == 0 else self.link(q)
        if cmd == radio_lily.BOARD:
            return self.request(cmd, q)
        raise LinkError("unknown command")

    def _nav(self, q):
        now, n = int(time.time()) - radio_link.EPOCH, self.points
        if q[0] == radio_link.NAV_INFO:
            return struct.pack("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", 1, 0x01 | 0x02 | 0x04, 0, 0, n, 65000, 0, 0, n - 1 if n else radio_link.NAV_NONE,
                               0, -376500000, 1751500000, 212, now, 0, 0, 8, 14, 3, 0, 0x7F, 0, 0, 0, 0, -32768, -32768, 0, 0)
        if q[0] == radio_link.NAV_TRACK:
            seq = struct.unpack_from("<I", q, 1)[0]
            start = 0 if seq == radio_link.NAV_NONE else seq + 1
            k = max(0, min(60, n - start))
            return struct.pack("<BBIH", radio_link.FROM_OLDEST if seq == radio_link.NAV_NONE else 0, k, start + k - 1, 0) + b"".join(
                struct.pack("<iiIhB", -376500000 + 900 * i, 1751500000 + 400 * i, now - 10 * (n - i), 200 + i, 0) for i in range(start, start + k))
        if q[0] in (radio_link.NAV_WPTS, radio_link.NAV_COURSES):
            return struct.pack("<HB", radio_link.SLOT_END, 0)
        raise LinkError("BAD_ARG")

    def _view(self, section):
        text = {0: "section=core\nview=6\nstate=rx\nrx_hz=%d\n" % self.hz,
                13: "section=aprs\naprs.built=1\naprs.way=link\naprs.call=%s\naprs.block=ok\naprs.freq_hz=%d\naprs.pos_valid=1\n" % (self.call, self.hz),
                14: "section=aprs_set\nset.aprs_ssid=7\nset.aprs_wx=1\nset.aprs_link_hz=%d\n" % self.hz}.get(section)
        if text is None:
            raise LinkError("BAD_ARG")
        return struct.pack("<IB", int((time.time() - self.t0) * 1000), {0: 13, 13: 14}.get(section, 0xFF)) + text.encode()

    def _poll(self):
        """LINK POLL as the DM-32UV has it, and what is this radio's own: waiting, going, coming"""
        o = bytearray(44)
        going = sum(j[0] <= radio_lily.ST_SENDING for j in self.jobs.values())
        o[0], o[1] = 1, 1 | 2 | 4 | (8 if going else 0)
        struct.pack_into("<I", o, 2, self.hz)
        o[40], o[41], o[43] = 6, 2, len(self.call)
        return bytes(o) + self.call.encode() + bytes([len(self.held), going, 0])


class FakeP4(FakeLily):
    """A T-Display P4: its port, a USB serial chip's, has a speed (the firmware's main/cable.c and main/p4/hw_p4_cable.c). chip:
    what the chip really does, whatever the firmware thinks"""

    def __init__(self, chip=921600, **kw):
        self.chip, self.baud, self.next_baud, self.last_good, self.fast_since, self.bauds = chip, 115200, None, 0.0, 0.0, []
        super().__init__(**dict({"board": "T-DISPLAY-P4", "radio": "SX1262, 433 MHz", "uid": b"TDISP4\xa1\xb2\xc3\xd4\xe5\x02"}, **kw))
        self.settings, self.state, self.hz = copy.deepcopy(SETTINGS_P4), copy.deepcopy(STATE_P4), 432650000
        self.version += b"baud_max=921600\n"

    def speed(self, baud):
        if not 115200 <= baud <= 921600:
            raise LinkError("REFUSED")
        self.next_baud = baud
        return b""

    def _same(self):                    # both ends are at the same speed, and the chip between them does it
        try:
            at = termios.tcgetattr(self.slave)[5]
        except termios.error:           # closed meanwhile
            return False
        return {getattr(termios, "B%d" % b): b for b in (115200, 230400, 460800, 921600)}.get(at) == self.baud <= self.chip

    def hears(self, b):
        now = time.monotonic()
        if self.baud != 115200 and now - (self.last_good or self.fast_since) > (15.0 if self.last_good else 2.5):
            self.baud = 115200
        if self._same():
            return b
        if self.baud != 115200 and self.last_good and now - self.last_good > 1.0:
            self.baud = 115200
        return os.urandom(len(b)).replace(SOF[:1], b"x")

    def says(self, b):
        return b if self._same() else os.urandom(len(b)).replace(SOF[:1], b"x")

    def heard(self):
        self.last_good = time.monotonic()

    def answered(self):
        if self.next_baud:
            self.baud, self.next_baud, self.last_good, self.fast_since = self.next_baud, None, 0.0, time.monotonic()
            self.bauds.append(self.baud)


class FakeDeck(FakeLily):
    """A T-Deck, with the radio for 868 and 915 MHz in it or (deck=0) with the one for 433; told=False: nobody has said which yet, and it takes itself for the latter"""

    def __init__(self, deck=1, told=True, **kw):
        super().__init__(**dict({"board": "T-DECK", "uid": b"T-DECK\xa1\xb2\xc3\xd4\xe5\x03"}, **kw))
        self.settings, self.state, self.told = copy.deepcopy(SETTINGS_DECK), copy.deepcopy(STATE_DECK), True
        self._is(deck if told else 0)
        if not told:
            self.told, self.state["own"], self.settings["own"][0]["first"] = False, [NOT_TOLD] + self.state["own"], True

    def _is(self, deck):
        self.settings.update(copy.deepcopy(SETTINGS_DECK_433 if deck != 1 else {k: SETTINGS_DECK[k] for k in SETTINGS_DECK_433}))
        if deck == 2:
            self.settings["radio"] = SETTINGS_DECK["radio"]
        radio_lily.own_rows(self.settings)["deck"]["value"] = deck
        self.hz = round(float(self.settings["freq_mhz"]) * 1e6)
        self.version = self.version.split(b"radio=")[0] + b"radio=" + self.settings["radio"].encode() + b"\n" + self.version.split(b"radio=")[1].split(b"\n", 1)[1]

    def request(self, cmd, q):
        put = json.loads(q[1:]) if q[0] == radio_lily.B_PUT else {}
        deck = put.get("deck")
        if deck in (0, 1, 2):               # that first: the rest is of that band then
            if deck != radio_lily.own_rows(self.settings)["deck"]["value"]:
                self._is(deck)
            if not self.told:
                self.told, self.state["own"] = True, self.state["own"][1:]
                del self.settings["own"][0]["first"]
        back = super().request(cmd, q)
        self.hz = round(float(self.settings["freq_mhz"]) * 1e6)
        return back


class FakeRelay(FakeLily):
    """A relay on a T3-S3: no GPS, and so no track; the password of a Wi-Fi is taken and not given back"""

    def __init__(self, **kw):
        super().__init__(**dict({"board": "T3-S3", "call": "RELAY1", "points": 0, "uid": b"T3S3RL\xa1\xb2\xc3\xd4\xe5\x04"}, **kw))
        self.settings, self.state, self.secrets = copy.deepcopy(SETTINGS_RELAY), copy.deepcopy(STATE_RELAY), {}
        self.version = self.version.replace(b"NAV,NAV_FORGET,", b"")

    def _nav(self, q):
        if q[0] != radio_link.NAV_INFO:
            raise LinkError("UNAVAILABLE")
        none = radio_link.NAV_NONE
        return struct.pack("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", 1, 0x04, 0, 0, 0, 0, none, 0xFFFF, none, 0xFFFF, 0, 0, -32768, 0, 0xFFFF, 0xFFFF, 0, 0, 0, none, 0x7F,
                           0, 0, 0, 0, -32768, -32768, 0, 0)

    def request(self, cmd, q):
        back = super().request(cmd, q)
        for k, r in radio_lily.own_rows(self.settings).items():
            if r["kind"] == "secret" and r["value"]:
                self.secrets[k], r["value"] = r["value"], ""
        return back


if __name__ == "__main__":
    with {"p4": FakeP4, "deck": FakeDeck, "relay": FakeRelay}.get("".join(sys.argv[1:]), FakeLily)() as r:
        print(r.port, flush=True)
        while True:
            time.sleep(60)
