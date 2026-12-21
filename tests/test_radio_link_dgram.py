#!/usr/bin/env python3
# test_radio_link_dgram.py - DMR data inside the cable's owner (pi/radio_link.py): its loop finds the radio, sees in
# its features that it has data mode, keeps data mode on and passes a message between two stations while it also runs
# packet radio and copies a long GPS track; a radio whose firmware has no data mode is never asked for it.
#
#   python3 -m unittest discover -s tests

import os
import struct
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dmr_store         # noqa: E402
import gps_store         # noqa: E402
import packet_store      # noqa: E402
import radio_dgram       # noqa: E402
import radio_link        # noqa: E402
import radio_packet      # noqa: E402
import test_radio_dgram as dfake   # noqa: E402
import test_radio_packet as pfake  # noqa: E402


class RealClock:
    @property
    def t(self):
        return time.monotonic()


class Radio:
    """The radio on the cable: PING, VERSION with its features, INFO_CHIP, a NAV track to copy, PKT and DGRAM as the
    stand-ins have them"""

    def __init__(self, clock, own_id, points=0, features="FM,DMR,HOSTLINK,DEBUGLINK,HOST_VOICE,HOST_DGRAM"):
        self.features = features
        self.pkt = pfake.FakeRadio(clock, "ZL1ABC-7")
        self.dgram = dfake.FakeRadio(clock, own_id, "ZL1ABC")
        self.points = points
        self.nav_reqs = 0
        self.seen = []

    def request(self, cmd, payload=b"", timeout=None):
        self.pkt.tick()
        self.dgram.tick()
        self.seen.append(cmd)
        if cmd == radio_link.PING:
            return b"tramper"
        if cmd == radio_link.VERSION:
            return ("board=DM-32UV\ngit=abc123\nfeatures=%s\n" % self.features).encode()
        if cmd == radio_link.INFO_CHIP:
            return bytes(6) + bytes(range(12))
        if cmd == radio_link.NAV:
            self.nav_reqs += 1
            time.sleep(0.01)
            op = payload[0]
            if op == radio_link.NAV_INFO:
                return struct.pack("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", 1, 0x01, 0, 0, self.points, 1000, 0, 0,
                                   self.points - 1 if self.points else radio_link.NAV_NONE, 0, 0, 0, -32768, 0,
                                   0xFFFF, 0xFFFF, 0, 0, 0, radio_link.NAV_NONE, 0x7F, 0, 0, 0, 0, -32768, -32768, 0, 0)
            if op == radio_link.NAV_TRACK:
                seq = struct.unpack_from("<I", payload, 1)[0]
                start = 0 if seq == radio_link.NAV_NONE else seq + 1
                n = min(60, self.points - start)
                last = start + n - 1
                body = b"".join(struct.pack("<iiIhB", -378000000 + i, 1752000000 + i, 800000000 + i, 100, 0)
                                for i in range(start, start + n))
                return struct.pack("<BBIH", (radio_link.MORE if last < self.points - 1 else 0) |
                                   (radio_link.FROM_OLDEST if seq == radio_link.NAV_NONE else 0), n, last, 0) + body
            if op in (radio_link.NAV_WPTS, radio_link.NAV_COURSES):
                return struct.pack("<HB", radio_link.SLOT_END, 0)
        if cmd == radio_packet.PKT:
            return self.pkt.request(cmd, payload)
        if cmd == radio_dgram.DGRAM and "HOST_DGRAM" in self.features:
            try:
                return self.dgram.request(cmd, payload)
            except dfake.LinkError as ex:
                raise radio_link.LinkError(str(ex))
        raise radio_link.LinkError("unknown command")


class Serial:
    def write(self, data):
        pass

    def flush(self):
        pass


class Station:
    def __init__(self, folder, name, radio, packet=True):
        self.radio, self.status = radio, {}
        self.dmr = dmr_store.Store(os.path.join(folder, name + "-dmr"))
        self.pkt = packet_store.Store(os.path.join(folder, name + "-p.db")) if packet else None
        self.link = radio_link.RadioLink(None, gps_store.Store(os.path.join(folder, name + "-g.db")),
                                         self.status.update, lambda *a: None, clock=False, packet_store=self.pkt,
                                         backups=False, dmr_store=self.dmr)
        self.link.ser, self.link.link = Serial(), radio


class TestRadioLinkDgram(unittest.TestCase):
    def test_loop(self):
        tmp = tempfile.TemporaryDirectory()
        clock = RealClock()
        ra, rb = Radio(clock, 5300001, points=3000), Radio(clock, 5300002)
        ra.dgram.others[5300002], rb.dgram.others[5300001] = rb.dgram, ra.dgram
        a, b = Station(tmp.name, "a", ra), Station(tmp.name, "b", rb, packet=False)
        a.pkt.set_settings({"on": True})
        a.dmr.set_settings({"on": True, "peer_id": 5300002})
        b.dmr.set_settings({"on": True, "peer_id": 5300001})
        mid = a.dmr.add("out", 5300002, "text", "queued", text="Through the loop")
        a.link.start()
        b.link.start()
        try:
            end = time.monotonic() + 12
            while time.monotonic() < end and not (a.status.get("gps", {}).get("state") == "up to date" and
                                                  a.dmr.msg(mid)["state"] == "received"):
                time.sleep(0.1)
            self.assertEqual(a.dmr.msg(mid)["state"], "received")
            self.assertEqual([m["text"] for m in b.dmr.list() if m["dir"] == "in"], ["Through the loop"])
            self.assertEqual(a.status["gps"]["state"], "up to date")
            self.assertTrue(ra.dgram.on and rb.dgram.on and ra.pkt.on)      # both kept on, each in its turn
            st = a.status["dmr"]
            self.assertEqual((st["radio"], st["supported"], st["on"], st["can_send"], st["own_id"], st["call"]),
                             (True, True, True, True, 5300001, "ZL1ABC"))
            self.assertEqual(a.status["packet"]["on"], True)
            self.assertGreater(ra.nav_reqs, 50)         # the long copy went on too
            self.assertIn(radio_dgram.OP_READ, ra.dgram.ops)
            self.assertIn(radio_packet.OP_READ, ra.pkt.ops)
        finally:
            a.pkt.set_settings({"on": False})
            a.dmr.set_settings({"on": False})
            b.dmr.set_settings({"on": False})
            time.sleep(0.6)
            tmp.cleanup()

    def test_a_radio_without_data_mode_is_never_asked(self):
        tmp = tempfile.TemporaryDirectory()
        radio = Radio(RealClock(), 5300001, features="FM,DMR,HOSTLINK,DEBUGLINK,HOST_VOICE")
        s = Station(tmp.name, "a", radio, packet=False)
        s.dmr.set_settings({"on": True, "peer_id": 5300002})
        s.link.start()
        try:
            end = time.monotonic() + 5
            while time.monotonic() < end and "dmr" not in s.status:
                time.sleep(0.1)
            time.sleep(1.0)
            self.assertEqual(s.status["dmr"]["supported"], False)
            self.assertEqual(s.status["dmr"]["radio"], True)
            self.assertNotIn(radio_dgram.DGRAM, radio.seen)
        finally:
            s.dmr.set_settings({"on": False})
            time.sleep(0.3)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
