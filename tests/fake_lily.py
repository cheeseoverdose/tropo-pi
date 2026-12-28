#!/usr/bin/env python3
# fake_lily.py - a LilyGO radio with Tropo on it, for the tests that have no simulator of its firmware (its own code, run
# by test_radio_lily_sim.py): the firmware's docs/cable.md in Python, as much as the Pi and the tablet ask of it. Board
# answers LINK and BOARD; FakeLily is the whole radio on a pseudo-terminal, with a GPS track and packet radio too
# (Tropo Tab's tests plug it in as a T-Beam Supreme).
#
#   with FakeLily() as r:  ...r.port...           (r.port: the device to open, at any baud rate)

import binascii
import json
import os
import struct
import sys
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


class Board:
    """The firmware's side of LINK and BOARD, as its docs/cable.md has it"""

    def __init__(self):
        self.begin = self.buf = None
        self.jobs, self.got, self.held, self.asked = {}, [], [], []
        self.say, self.dead, self.busy, self.seq, self.seen = None, False, 0, 0, 0
        self.settings, self.state = dict(SETTINGS), dict(STATE)
        self.puts, self.host, self.time = [], None, None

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
            text = json.dumps(self.state if q[1] else self.settings).encode()
            at = struct.unpack_from("<I", q, 2)[0]
            return struct.pack("<I", len(text)) + text[at:at + 100]
        if q[0] == radio_lily.B_PUT:
            assert len(q) <= 1024
            new = json.loads(q[1:])
            self.puts.append(new)
            refused = [{"field": k, "why": "0 to 15"} for k, v in new.items() if k == "ssid" and v > 15]
            self.settings.update({k: v for k, v in new.items() if k not in [r["field"] for r in refused]})
            return json.dumps({"refused": refused}).encode()
        if q[0] == radio_lily.B_HOST:
            self.host = q[1]
            return b""
        self.time = struct.unpack_from("<Q", q, 1)[0]
        if self.state["gps"] == "fix":
            raise LinkError("REFUSED")
        return b""


STATUS = {"BAD_ARG": 2, "REFUSED": 7}


class FakeLily(Board):
    """A T-Beam Supreme (or another board) on a pseudo-terminal, somewhere on the Hakarimata Range"""

    def __init__(self, board="T-BEAM-SUPREME", radio="SX1262, 865 MHz", call="ZL0TST-7", points=40, uid=b"TBSUPR\xa1\xb2\xc3\xd4\xe5\x01"):
        super().__init__()
        self.version = ("proto=1\nview=6\ngit=fake\nboard=%s\nradio=%s\nfeatures=NAV,NAV_FORGET,PACKET,LINK_MSG,BOARD\n"
                        "req_max=1024\nreply_max=1024\n" % (board, radio)).encode()
        self.call, self.points, self.uid, self.hz, self.t0 = call, points, uid, 865000000, time.time()
        self.packet = test_radio_packet.FakeRadio(type("Clock", (), {"t": property(lambda s: time.time())})(), call)
        self.lines, self.beacons = [], 0
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        self.port, self.stopped = os.ttyname(self.slave), False
        threading.Thread(target=self._listen, daemon=True).start()

    # --- the port ---
    def _listen(self):
        buf = bytearray()
        while not self.stopped:
            try:
                buf += os.read(self.master, 4096)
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
                    try:
                        os.write(self.master, self._answer(f[2], f[3], f[6:6 + size]))
                    except OSError:         # closed meanwhile
                        return

    def _answer(self, cmd, seq, q):
        try:
            return frame(cmd | 0x80, seq, b"\0" + self.ask(cmd, q))
        except LinkError as ex:
            return frame(cmd | 0x80, seq, bytes([STATUS.get(str(ex), 1)]))
        except test_radio_packet.LinkError:
            return frame(cmd | 0x80, seq, b"\x02")

    def close(self):
        self.stopped = True
        for fd in (self.slave, self.master):
            os.close(fd)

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


if __name__ == "__main__":
    with FakeLily() as r:
        print(r.port, flush=True)
        while True:
            time.sleep(60)
