#!/usr/bin/env python3
# test_radio_link_sat.py - the satellites inside the cable's owner (pi/radio_link.py with pi/radio_sat.py): the
# page's ask on its way from the panel's command queue to the radio; the radio's GPS fix as the satellites' Auto is
# given it (where and when by the GPS's own time, for a minute after it was read, and not at all without a fix);
# what of ours going through the radio holds a start up; the control's turn among packet radio's, and the radio lost
# and found again.
#
#   python3 -m unittest tests.test_radio_link_sat

import json
import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import gps_store         # noqa: E402
import packet_store      # noqa: E402
import radio_link        # noqa: E402
import radio_sat as rs   # noqa: E402
import sat_store as ss   # noqa: E402
from test_radio_link_gps import Radio as NavRadio, Serial   # noqa: E402

GPS_T = 1797900000                      # the GPS's time at the fix (Unix)


class Radio(NavRadio):
    """The navigation radio of test_radio_link_gps.py with a GPS fix (or none), satellites, and no packet radio"""

    def __init__(self, fix=True):
        super().__init__(features="FM,DMR,NAV_FORGET,SATELLITE_TLE,SATELLITE_HOST_TRACK,DEBUGLINK")
        self.fix = fix
        self.inv = [(25544, 1797850000), (27607, 1797850001)]
        self.tracking, self.asked = None, []

    def request(self, cmd, payload=b"", timeout=None):
        if cmd == radio_link.NAV and payload[0] == radio_link.NAV_INFO:
            self.reqs.append((cmd, bytes(payload)))
            n = len(self.pts)
            return struct.pack("<BBHBIIIHIHiihIHHHBBIbIIIHhhII", 1, 0x03 if self.fix else 0x01, 0, 0, n, 1000, 1, 0,
                               1, n - 1, -378000000, 1752000000, 312, GPS_T - radio_link.EPOCH, 0, 0xFFFF, 11, 9, 3,
                               500 if self.fix else 45000, 0x7F, 0, 0, 0, 0, -32768, -32768, 0, 0)
        if cmd == rs.GET_VIEW:
            self.reqs.append((cmd, bytes(payload)))
            on = self.tracking is not None
            text = "section=core\nstate=idle\nsatellite.tracking=%d\nsatellite.index=%d\nsatellite.status=%d\n" \
                   "rx_hz=436795000\ntx_hz=145850000\n" % (on, self.tracking or 0, 3 if on else 0)
            return struct.pack("<IB", 1, 0xFF) + text.encode()
        if cmd == rs.SATELLITE:
            self.reqs.append((cmd, bytes(payload)))
            op = payload[0]
            if op == rs.OP_INFO:
                return struct.pack("<BHH", 6, 10, len(self.inv))
            if op == rs.OP_LIST:
                at = struct.unpack_from("<H", payload, 1)[0]
                return bytes([len(self.inv[at:])]) + b"".join(struct.pack("<II", *x) for x in self.inv[at:])
            if op == rs.OP_PROFILE_VALUES:
                return bytes([2]) + struct.pack("<IIIH", 25544, 437800000, 145990000, 670) + \
                    struct.pack("<IIIH", 27607, 436795000, 145850000, 670)
            if op == rs.OP_TRACK:
                enable, norad = payload[1], struct.unpack_from("<I", payload, 2)[0]
                self.asked.append((enable, norad))
                self.tracking = [i for i, _ in self.inv].index(norad) if enable else None
                return b""
            raise radio_link.LinkError("bad argument")
        return super().request(cmd, payload, timeout)


class TestSatellitesInTheLink(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in ((gps_store, "NUDGE", os.path.join(self.tmp.name, "nudge")),
                                    (ss, "ROOT", os.path.join(self.tmp.name, "sat")),
                                    (radio_link, "SSTV_SPOOL", os.path.join(self.tmp.name, "sstv")),
                                    (radio_link, "VOICE_SPOOL", os.path.join(self.tmp.name, "voice"))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.store = gps_store.Store(os.path.join(self.tmp.name, "g.db"))
        self.addCleanup(self.store.close)
        self.pkt = packet_store.Store(os.path.join(self.tmp.name, "p.db"))     # the bridge's side of the queue
        self.addCleanup(self.pkt.close)
        self.panel = packet_store.Store(os.path.join(self.tmp.name, "p.db"))   # the panel's (another process)
        self.addCleanup(self.panel.close)
        self.status, self.logged = {}, []

    def link(self, radio):
        rl = radio_link.RadioLink(None, self.store, self.status.update,
                                  lambda *a: self.logged.append(" ".join(map(str, a))), clock=False, backups=False,
                                  packet_store=self.pkt)
        if rl.packet.kiss is not None:
            self.addCleanup(rl.packet.kiss.stop)
        rl.ser, rl.link = Serial(), radio
        rl._find_radio()
        return rl

    def turn(self, rl, seconds=1.0):
        """The owner's loop for a while, as far as the data drivers go: the panel's commands, then whoever is due"""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rl.packet.next_cmds = 0.0
            rl.packet.tick()
            rl._data_step(time.monotonic())
            time.sleep(0.01)

    def test_the_pages_ask_reaches_the_radio(self):
        radio = Radio()
        rl = self.link(radio)
        self.turn(rl, 0.3)
        r = self.status["sat_radio"]
        self.assertEqual((r["radio"], r["built"], r["can_track"]), (True, True, True))
        self.assertEqual([i for i, _ in r["inventory"]], [25544, 27607])
        self.assertEqual(ss._read("radio.json", {})["uid"], "000102030405060708090a0b")     # kept for the page
        self.assertFalse(rl.packet.supported)           # this radio has no packet radio: the asks come all the same
        self.panel.add_cmd("sat_track", {"norad": 27607, "name": "SO-50", "t": time.time()})
        self.turn(rl, 1.5)
        self.assertEqual(radio.asked, [(1, 27607)])
        self.assertEqual((self.status["sat_track"]["state"], self.status["sat_track"]["norad"]), ("tracking", 27607))
        self.assertEqual((self.status["sat_radio"]["tracking"], self.status["sat_radio"]["norad"]), (True, 27607))
        self.panel.add_cmd("sat_stop", {"t": time.time()})
        self.turn(rl, 1.5)
        self.assertEqual(radio.asked, [(1, 27607), (0, 0)])
        self.assertEqual(self.status["sat_track"]["state"], "stopped")
        self.assertEqual(self.panel.take_cmds(), [])    # taken, not left for later

    def test_the_fix_for_auto(self):
        radio = Radio()
        rl = self.link(radio)
        self.assertIsNone(rl._sat_fix())                # not read yet
        rl._sync()
        f = rl._sat_fix()
        self.assertEqual((f["lat"], f["lon"], f["alt"]), (-37.8, 175.2, 312))
        self.assertAlmostEqual(f["t"], GPS_T + 0.5, delta=0.5)      # the GPS's own time, whatever the Pi's clock says
        with mock.patch.object(radio_link.time, "monotonic", lambda at=time.monotonic(): at + 30):
            self.assertAlmostEqual(rl._sat_fix()["t"], GPS_T + 30.5, delta=0.5)    # carried on since it was read
        with mock.patch.object(radio_link.time, "monotonic", lambda at=time.monotonic(): at + radio_link.SAT_FIX_S + 5):
            self.assertIsNone(rl._sat_fix())            # the radio hasn't been asked for a minute: not gone by
        radio.fix = False                               # under the trees: the last position, no fix now
        rl._sync()
        self.assertIsNone(rl._sat_fix())
        radio.fix = True
        rl._sync()
        self.assertIsNotNone(rl._sat_fix())
        rl._data_reset(None)                            # the radio switched off
        self.assertIsNone(rl._sat_fix())
        self.assertFalse(self.status["sat_radio"]["radio"])

    def test_what_holds_a_start_up(self):
        rl = self.link(Radio())
        self.assertIsNone(rl._sat_busy())
        rl.packet.mail_pending = 1.0
        self.assertEqual(rl._sat_busy(), "A mail check-in")
        rl.packet.mail_pending = None
        with mock.patch.object(rl.packet.engine, "term_state", lambda: {"state": "connected"}):
            self.assertEqual(rl._sat_busy(), "A packet connection")
        with mock.patch.object(rl.packet.memos, "wants_packet", lambda: True):
            self.assertEqual(rl._sat_busy(), "A voice memo")
        self.assertIsNone(rl._sat_busy())
        # And it is what the control is given: a start asked for meanwhile is refused in those words
        rl.packet.mail_pending = 1.0
        self.turn(rl, 0.3)
        self.panel.add_cmd("sat_track", {"norad": 27607, "name": "SO-50", "t": time.time()})
        self.turn(rl, 0.5)
        self.assertEqual(self.status["sat_track"]["state"], "refused")
        self.assertIn("A mail check-in is going through the radio", self.status["sat_track"]["error"])

    def test_auto_by_the_radios_own_fix(self):
        """Tune by itself on, a satellite up where the radio's GPS says it is: the radio is asked, by the Pi's own
        sums (the sky stood in for here: tests/test_radio_sat.py has the real passes)"""
        ss.save_settings({"auto": True, "min_el": 10})
        with open(os.path.join(HERE, "sat_ref.json"), encoding="utf-8") as f:
            l1, l2 = json.load(f)["sats"]["so50"]
        ss._write("keps.json", {"records": {"27607": {"l1": l1, "l2": l2, "epoch": GPS_T - 3600, "name": "SO-50"}}})
        seen = []

        def look(rec, obs, t):
            seen.append((rec["norad"], round(obs["lat"], 1), round(obs["lon"], 1), t))
            return {"az": 10.0, "el": 25.0, "range": 1200.0, "rate": -3.0}
        radio = Radio()
        rl = self.link(radio)
        with mock.patch.object(rs.sat_calc, "look", look), \
                mock.patch.object(rs.sat_calc, "pass_now", lambda rec, obs, t: {"top": 40.0, "tca": t, "los": t + 300}):
            self.turn(rl, 0.5)
            self.assertEqual(radio.asked, [])           # no fix read yet: nothing
            self.assertEqual(self.status["sat_radio"]["auto"]["state"], "nofix")
            rl._sync()
            rl.sat.next_auto = 0.0
            self.turn(rl, 1.5)
        self.assertEqual(radio.asked, [(1, 27607)])
        self.assertEqual(seen[-1][:3], (27607, -37.8, 175.2))       # for where the radio is
        self.assertAlmostEqual(seen[-1][3], GPS_T + 0.5, delta=3)   # and when its GPS says it is
        self.assertEqual(self.status["sat_track"]["by"], "auto")


if __name__ == "__main__":
    unittest.main()
