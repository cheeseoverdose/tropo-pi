#!/usr/bin/env python3
# test_radio_link_packet.py - packet radio inside the cable's owner (pi/radio_link.py): its loop finds the radio, keeps
# packet mode on and copies the APRS messages between its other work, and lets packet go on during a long GPS copy.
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
import gps_store         # noqa: E402
import packet_store      # noqa: E402
import radio_link        # noqa: E402
import radio_packet      # noqa: E402
import test_radio_packet as fake  # noqa: E402


class Radio(fake.FakeRadio):
    """The radio on the cable: PING, VERSION, INFO_CHIP, a NAV track to copy, and PKT as the stand-in has it"""

    def __init__(self, clock, call, points=0):
        super().__init__(clock, call)
        self.points = points
        self.nav_reqs = 0

    def request(self, cmd, payload=b"", timeout=None):
        self.tick()                         # the radio's own time: its queue, its message's tries
        if cmd == radio_link.PING:
            return b"tramper"
        if cmd == radio_link.VERSION:
            return b"board=DM-32UV\ngit=abc123\n"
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
            return super().request(cmd, payload)
        raise radio_link.LinkError("unknown command")


class Serial:
    def write(self, data):
        pass

    def flush(self):
        pass


class TestRadioLinkPacket(unittest.TestCase):
    def test_loop(self):
        tmp = tempfile.TemporaryDirectory()
        clock = type("Clock", (), {"t": property(lambda s: time.monotonic())})()   # the loop runs in real time
        radio = Radio(clock, "ZL1ABC-7", points=3000)
        status = {}
        pstore = packet_store.Store(os.path.join(tmp.name, "p.db"))
        pstore.set_settings({"on": True})
        pstore.aprs_queue("ZL2XYZ-9", "On the ridge")
        rl = radio_link.RadioLink(None, gps_store.Store(os.path.join(tmp.name, "g.db")), status.update,
                                  lambda *a: None, clock=False, packet_store=pstore)
        rl.ser, rl.link = Serial(), radio
        rl.start()
        try:
            end = time.monotonic() + 8
            while time.monotonic() < end and not (status.get("gps", {}).get("state") == "up to date" and
                                                  pstore.aprs_thread("ZL2XYZ-9")[0]["state"] == "delivered"):
                time.sleep(0.1)
            self.assertEqual(status["gps"]["state"], "up to date")
            self.assertEqual(status["gps"]["summary"]["points"], 3000)
            self.assertEqual(pstore.aprs_thread("ZL2XYZ-9")[0]["state"], "delivered")
            self.assertTrue(radio.on)
            self.assertEqual(status["packet"]["call"], "ZL1ABC-7")
            # During the copy (50 NAV requests) packet mode was kept and the frames read between them
            ops = radio.ops
            self.assertIn(radio_packet.OP_READ, ops)
            self.assertGreater(radio.nav_reqs, 50)
        finally:
            pstore.set_settings({"on": False})
            time.sleep(0.5)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
