#!/usr/bin/env python3
# test_radio_power.py - the transmit power mail goes at, picked on the Mail page (pi/radio_power.py, with the drivers
# that hold mail's frames for it: pi/radio_packet.py, pi/radio_dgram.py, pi/radio_tlink.py), against a stand-in for
# the radio's power that answers as Tropo's debug link does (docs/spec/debuglink.md 3.7 GET_VIEW, 3.8 RADIO,
# 3.16 APRS). The radio's own setting left alone; a level put on the radio for a check-in and what was there put back;
# an owner who changed it meanwhile; a Pi that stopped in the middle; firmware that can't; a radio that won't; and
# whole check-ins by FM packet, through a relay, over DMR data and over the 70 cm link, every frame of them at the
# level picked.
#
#   python3 -m unittest discover -s tests

import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
sys.path.insert(0, HERE)
import mail_home  # noqa: E402
import mail_store  # noqa: E402
import radio_dgram  # noqa: E402
import radio_power  # noqa: E402
import test_mail_dgram as tmd  # noqa: E402
import test_mail_link as tml  # noqa: E402
import test_mail_relay as tmr  # noqa: E402
import test_mail_tlink as tmt  # noqa: E402
import test_radio_dgram as trd  # noqa: E402
import test_radio_packet as trp  # noqa: E402
import test_radio_tlink as trt  # noqa: E402

GET_VIEW, RADIO, APRS = 0x09, 0x0A, 0x11
NAMES = ("500mW", "1W", "2.5W", "5W", "8W")


class LinkError(Exception):
    pass


class NoAnswer(LinkError):
    pass


class PowerRadio:
    """The radio's power as its debug link shows and takes it: five levels; the level where it is (a channel's own,
    or a change for now that a channel change drops; in the VFO the VFO's own); its APRS power (0 the level where it
    is, n its level n - 1), saved at once; a power step queued to the radio's own task and in force a moment later,
    one radio request per 20 ms"""

    def __init__(self, now, own=1, aprs=0, old=False, error=LinkError):
        self.now, self.error = now, error
        self.count = 5
        self.own = self.level = own     # the channel's own level, and the one in force
        self.aprs = aprs
        self.vfo = False
        self.place = [0, 0, 144650000, 144650000]       # zone, position, receive and transmit Hz
        self.old = old                  # firmware from before its APRS power could be read or set
        self.queue = []                 # power steps the radio's task hasn't taken yet: (when, by how many)
        self.step_after = 0.03
        self.last_radio = None
        self.sets, self.steps = [], []  # every APRS power set, every step asked, as they came
        self.asks = 0                   # requests in all
        self.fail = []                  # what the next changes answer instead (a status' text, or NoAnswer)
        self.line = [(now(), aprs, own)]    # (since when, the APRS power, the level where it is)

    def _mark(self):
        self.line.append((self.now(), self.aprs, self.level))

    def tick(self):
        while self.queue and self.queue[0][0] <= self.now():
            _, by = self.queue.pop(0)
            self.level = (self.level + by) % self.count
            if self.vfo:
                self.own = self.level   # the VFO's own, kept
            self._mark()

    def tune(self, position, own, hz=None):
        """Another channel: its own level, and nothing of the last one's changes for now"""
        self.vfo = False
        self.place = [0, position, hz or self.place[2], hz or self.place[3]]
        self.own = self.level = own
        self._mark()

    def knob(self, aprs=None, by=0):
        """The owner at the radio: Tools > APRS > Power, or the power key"""
        if aprs is not None:
            self.aprs = aprs
        self.level = (self.level + by) % self.count
        self._mark()

    def keyed(self, t, how):
        """The level a transmission keyed at t went at: packet and the link's bursts ("aprs"), or DMR ("radio")"""
        _, aprs, level = [x for x in self.line if x[0] <= t][-1]
        return level if how == "radio" or aprs == 0 else min(aprs, self.count) - 1

    def request(self, cmd, payload=b""):
        self.tick()
        self.asks += 1
        if cmd == GET_VIEW:
            if payload[0] == 0:
                keys = {"section": "core", "view": 6, "vfo": int(self.vfo), "vfo_index": 0, "zone_index": self.place[0],
                        "zone_pos": self.place[1], "channel_number": 40 + self.place[1], "rx_hz": self.place[2],
                        "tx_hz": self.place[3],
                        "power": self.level, "power_name": (NAMES + ("?",) * 9)[self.level], "power_count": self.count,
                        "power_names": "/".join(NAMES), "temporary": int(self.level != self.own),
                        "temp": "0x%02x" % (self.level != self.own)}
            elif payload[0] == 14:
                keys = {"section": "aprs_set", "aprs.built": 1, "set.aprs_tx": 0, "set.aprs_ssid": 7}
                if not self.old:
                    keys["set.aprs_power"] = self.aprs
            else:
                keys = {"section": "other"}
            text = "".join("%s=%s\n" % kv for kv in keys.items())
            return struct.pack("<IB", int(self.now() * 1000) & 0xFFFFFFFF, payload[0] + 1) + text.encode()
        if cmd in (APRS, RADIO) and self.fail:
            why = self.fail.pop(0)
            raise NoAnswer("no answer") if why is NoAnswer else self.error(why)
        if cmd == APRS and payload[0] == 5:
            field, value = struct.unpack_from("<BI", payload, 1)
            if field != 24 or self.old or value > self.count:
                raise self.error("bad argument")
            self.aprs = value
            self.sets.append(value)
            self._mark()
            return b""
        if cmd == RADIO and payload[0] == 7:
            if self.last_radio is not None and self.now() - self.last_radio < 0.02:
                raise self.error("busy")
            self.last_radio = self.now()
            by = struct.unpack_from("<b", payload, 1)[0]
            self.steps.append(by)
            self.queue.append((self.now() + self.step_after, by))
            return b""
        raise self.error("unknown command")


class Mail:
    """Mail's settings and its store, as a driver's mail_link.Service has them"""

    def __init__(self, folder, **settings):
        self.store = mail_store.Store(folder)
        self.store.set_settings(settings)

    def settings(self):
        return self.store.settings()


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = 1000.0
        self.radio = PowerRadio(lambda: self.t)
        self.mail = Mail(self.tmp.name, role="field", home_call="ZL1ABC-10", power=3)
        self.addCleanup(self.mail.store.close)
        self.way = None                 # the way mail has the radio
        self.status, self.logs = {}, []
        self.ctl = self.control()
        self.ctl.reset("radio-1")

    def control(self):
        return radio_power.Control(self.radio.request, self.status.update, lambda *a: self.logs.append(
            " ".join(str(x) for x in a)), lambda: self.way, lambda: self.mail, now=lambda: self.t,
            wall=lambda: 1.8e9 + self.t, link_error=LinkError, no_answer=NoAnswer)

    def run_for(self, seconds, until=None, step=0.01):
        end = self.t + seconds
        while self.t < end:
            self.t = round(self.t + step, 3)
            self.radio.tick()
            if self.ctl.due(self.t):
                self.ctl.step(self.t)
            if until is not None and until():
                return True
        return until is None

    def held(self):
        return self.mail.store.get("power_hold")

    def page(self):
        return radio_power.page(self.mail.settings(), self.status.get("mail_power"))


class TestTheRadiosOwn(Bench):
    def test_nothing_is_changed(self):
        self.mail.store.set_settings({"power": None})
        self.way = "fm"
        self.assertFalse(self.ctl.waiting("fm"))
        self.run_for(120)
        self.assertEqual((self.radio.sets, self.radio.steps, self.radio.aprs, self.radio.level), ([], [], 0, 1))
        self.assertIsNone(self.held())
        # ... and the page is told what the radio sends at by itself: as its channel, 1 W
        self.assertEqual((self.page()["own"], self.page()["held"], self.page()["level"]), (1, False, None))
        self.radio.knob(aprs=4)         # Tools > APRS > Power on the radio: 5 W
        self.run_for(radio_power.VIEW_S + 1)
        self.assertEqual(self.page()["own"], 3)
        self.assertEqual(self.radio.sets, [])

    def test_mail_off_asks_the_radio_nothing(self):
        self.mail.store.set_settings({"role": "off", "power": None})
        self.run_for(120)
        self.assertEqual(self.radio.asks, 0)

    def test_dmr_data_goes_at_the_channels_power(self):
        self.mail.store.set_settings({"power": None, "link": "dmr"})
        self.radio.tune(3, 2, 438500000)
        self.run_for(40)
        self.assertEqual((self.page()["own"], self.page()["way"]), (2, "dmr"))
        self.assertEqual(self.page()["names"][-1], "8 W")
        self.assertEqual(self.radio.asks, 2)        # the radio where it is, twice in 40 s: not its APRS settings


class TestPacket(Bench):
    def test_on_for_a_check_in_and_back_after(self):
        self.run_for(20)
        self.assertEqual(self.radio.sets, [])       # no check-in: the radio keeps its own
        self.way = "fm"
        self.assertTrue(self.ctl.waiting("fm"))     # mail's frames wait...
        self.assertTrue(self.ctl.busy())
        self.assertFalse(self.ctl.waiting("dmr"))   # ... the other ways' don't
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("fm")))
        self.assertEqual((self.radio.sets, self.radio.aprs), ([4], 4))      # 5 W: the radio's level 3, its value 4
        self.assertEqual(self.radio.keyed(self.t, "aprs"), 3)
        self.assertEqual(self.held(), {"radio": "radio-1", "how": "aprs", "level": 3, "set": 4, "was": 0,
                                       "where": None})
        self.assertEqual((self.page()["held"], self.page()["own"]), (True, 1))
        self.run_for(60)                            # the check-in goes on: asked now and then, never set again
        self.assertEqual(self.radio.sets, [4])
        self.way = None                             # its last frame has gone
        self.run_for(radio_power.LINGER_S - 0.5)
        self.assertEqual(self.radio.aprs, 4)        # a gap isn't the end
        self.run_for(1)
        self.assertEqual((self.radio.sets, self.radio.aprs), ([4, 0], 0))
        self.assertIsNone(self.held())
        self.assertEqual((self.page()["held"], self.page()["own"]), (False, 1))
        self.run_for(120)
        self.assertEqual(self.radio.sets, [4, 0])

    def test_the_70_cm_link_goes_at_the_aprs_power_too(self):
        self.mail.store.set_settings({"link": "70cm", "power": 0})
        self.way = "70cm"
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("70cm")))
        self.assertEqual((self.radio.sets, self.radio.steps), ([1], []))
        self.assertEqual(self.radio.keyed(self.t, "aprs"), 0)

    def test_already_there(self):
        self.radio.knob(aprs=4)                     # the radio's own APRS power is the level picked
        self.way = "fm"
        self.run_for(1)
        self.assertFalse(self.ctl.waiting("fm"))
        self.way = None
        self.run_for(30)
        self.assertEqual((self.radio.sets, self.radio.aprs), ([], 4))
        self.assertIsNone(self.held())

    def test_a_gap_keeps_it(self):
        self.way = "fm"
        self.run_for(1)
        for _ in range(5):                          # packet mode gone for a poll or two and back
            self.way = None
            self.run_for(radio_power.LINGER_S - 1)
            self.way = "fm"
            self.run_for(3)
        self.assertEqual(self.radio.sets, [4])

    def test_the_level_changed_under_it(self):
        self.way = "fm"
        self.run_for(1)
        self.mail.store.set_settings({"power": 1})
        self.run_for(1)
        self.assertEqual((self.radio.sets, self.radio.aprs), ([4, 2], 2))
        self.assertEqual(self.held()["was"], 0)     # what the radio had before either
        self.mail.store.set_settings({"power": None})       # back to the radio's own, with mail still on the radio
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.sets, self.radio.aprs), ([4, 2, 0], 0))

    def test_the_owner_changed_it_on_the_radio(self):
        self.way = "fm"
        self.run_for(1)
        self.radio.knob(aprs=2)                     # 1 W picked on the radio itself, under a check-in
        self.run_for(radio_power.CHECK_S + 1)
        self.assertEqual((self.radio.sets, self.radio.aprs), ([4, 4], 4))   # mail's level again while mail has it
        self.assertEqual(self.held()["was"], 2)
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual(self.radio.aprs, 2)        # ... and the owner's own choice after
        # A change the Pi doesn't see before the check-in ends is the owner's to keep
        self.way = "fm"
        self.run_for(1)
        self.assertEqual(self.radio.aprs, 4)
        self.radio.knob(aprs=1)
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.aprs, self.radio.sets), (1, [4, 4, 2, 4]))
        self.assertIsNone(self.held())

    def test_more_levels_than_the_radio_has(self):
        self.radio.count = 3
        self.mail.store.set_settings({"power": 4})
        self.way = "fm"
        self.run_for(1)
        self.assertEqual((self.radio.sets, self.radio.keyed(self.t, "aprs")), ([3], 2))     # its top level


class TestDmr(Bench):
    def setUp(self):
        super().setUp()
        self.mail.store.set_settings({"link": "dmr", "power": 4})
        self.radio.tune(5, 1, 438500000)
        self.run_for(1)

    def test_stepped_for_a_check_in_and_back_after(self):
        self.way = "dmr"
        self.assertTrue(self.ctl.waiting("dmr"))
        self.run_for(0.02)
        self.assertEqual(self.radio.steps, [3])     # asked, and not yet in force on the radio: frames still wait
        self.assertEqual(self.radio.level, 1)
        self.assertTrue(self.ctl.waiting("dmr"))
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("dmr")))
        self.assertEqual((self.radio.level, self.radio.steps, self.radio.sets), (4, [3], []))
        self.assertEqual(self.held()["was"], 1)
        self.assertEqual((self.page()["held"], self.page()["own"]), (True, 1))
        self.run_for(60)
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.level, self.radio.steps), (1, [3, -3]))
        self.assertIsNone(self.held())

    def test_down_as_well_as_up(self):
        self.radio.tune(5, 4)
        self.mail.store.set_settings({"power": 0})
        self.way = "dmr"
        self.run_for(1)
        self.assertEqual((self.radio.level, self.radio.steps), (0, [-4]))

    def test_the_channel_changed_under_it(self):
        self.way = "dmr"
        self.run_for(1)
        self.radio.tune(6, 4)           # another channel, whose own level happens to be mail's: nothing of ours there
        self.way = None                 # (the check-in ended: the radio left the channel)
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.level, self.radio.steps), (4, [3]))
        self.assertIsNone(self.held())

    def test_a_home_station_keeps_it_through_a_channel_change(self):
        self.way = "dmr"
        self.run_for(1)
        self.radio.tune(7, 2)           # the radio dropped the change: on again, for this channel
        self.run_for(radio_power.CHECK_S + 1)
        self.assertEqual((self.radio.level, self.radio.steps), (4, [3, 2]))
        self.assertEqual(self.held()["was"], 2)
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual(self.radio.level, 2)

    def test_in_the_vfo(self):
        self.radio.vfo, self.radio.own, self.radio.level = True, 2, 2
        self.way = "dmr"
        self.run_for(1)
        self.assertEqual((self.radio.level, self.held()["where"]), (4, ["vfo", "0"]))
        self.radio.place[2] = self.radio.place[3] = 438525000      # retuned: the VFO's power is the VFO's still
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.level, self.radio.steps), (2, [2, -2]))

    def test_the_same_channel_whatever_its_frequencies_do(self):
        self.way = "dmr"
        self.run_for(1)
        self.radio.place[3] = 433500000             # talkaround, say: the channel is the same one, ours is still on it
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((self.radio.level, self.radio.steps), (1, [3, -3]))

    def test_a_request_too_soon_is_asked_again(self):
        self.radio.last_radio = self.t + 0.005      # another radio request just went (the satellites' tuning, say)
        self.way = "dmr"
        self.assertTrue(self.run_for(0.3, lambda: not self.ctl.waiting("dmr")))     # at once: it isn't a failure
        self.assertEqual((self.radio.level, self.radio.steps), (4, [3]))
        self.assertEqual(self.ctl.tries, 0)

    def test_a_radio_that_doesnt_change(self):
        self.radio.step_after = 1e9                 # the radio's task never takes the step
        self.way = "dmr"
        self.assertTrue(self.run_for(2, lambda: not self.ctl.waiting("dmr")))       # mail goes on, at the radio's own
        self.assertIn("didn't change its power", self.page()["note"])
        self.assertEqual(self.radio.steps, [3])     # asked once: not again and again
        self.assertEqual(self.page()["held"], False)

    def test_from_packet_to_dmr(self):
        self.mail.store.set_settings({"link": "fm"})
        self.way = "fm"
        self.run_for(1)
        self.assertEqual(self.radio.aprs, 5)
        self.mail.store.set_settings({"link": "dmr"})
        self.way = "dmr"                # the other way at once: packet's back first, then DMR's on
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("dmr")))
        self.assertEqual((self.radio.aprs, self.radio.level, self.radio.sets, self.radio.steps), (0, 4, [5, 0], [3]))


class TestWhenItCant(Bench):
    def test_firmware_from_before(self):
        self.radio.old = True
        self.way = "fm"
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("fm")))
        self.assertEqual(self.radio.sets, [])
        self.assertIn("update Tropo", self.page()["note"])
        self.assertIsNone(self.held())
        self.run_for(60)
        self.assertEqual(len([x for x in self.logs if "update Tropo" in x]), 1)     # said once
        self.mail.store.set_settings({"power": None})
        self.run_for(1)
        self.assertIsNone(self.page()["note"])      # the radio's own picked: nothing to say

    def test_a_radio_that_wont_take_it(self):
        self.radio.fail = ["refused"] * 9
        self.way = "fm"
        self.assertTrue(self.ctl.waiting("fm"))
        self.assertTrue(self.run_for(3, lambda: not self.ctl.waiting("fm")))
        self.assertEqual((self.radio.aprs, len(self.radio.fail)), (0, 6))   # three tries, then mail goes on
        self.assertIn("refused", self.page()["note"])
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual(self.radio.sets, [])       # nothing of ours went on: nothing to put back
        self.assertIsNone(self.held())
        self.radio.fail = []
        self.way = "fm"                             # the next check-in tries again
        self.run_for(1)
        self.assertEqual(self.radio.aprs, 4)
        self.assertIsNone(self.page()["note"])

    def test_one_failure_is_tried_again(self):
        self.radio.fail = ["refused"]
        self.way = "fm"
        self.run_for(0.2)
        self.assertTrue(self.ctl.waiting("fm"))     # not on the radio yet: mail's frames still wait
        self.assertTrue(self.run_for(2, lambda: not self.ctl.waiting("fm")))
        self.assertEqual(self.radio.aprs, 4)

    def test_frames_never_wait_long(self):
        self.way = "fm"
        self.assertTrue(self.ctl.waiting("fm"))
        self.t += radio_power.WAIT_MAX_S + 0.1      # the control never got its turn with the radio
        self.assertFalse(self.ctl.waiting("fm"))
        self.assertIn("in time", self.page()["note"])

    def test_the_radio_gone_is_radio_links_to_count(self):
        self.radio.fail = [NoAnswer]
        self.way = "fm"
        with self.assertRaises(NoAnswer):
            self.run_for(1)
        # The radio took it and its answer was lost, or it didn't: asked again, what was there before is still known
        self.run_for(1)
        self.assertEqual((self.radio.aprs, self.held()["was"]), (4, 0))

    def test_an_answer_lost_after_the_radio_took_it(self):
        request = self.radio.request

        def lossy(cmd, payload=b""):
            r = request(cmd, payload)
            if cmd == APRS and not self.radio.fail:
                self.radio.fail = ["x"]             # (once)
                raise NoAnswer("no answer")
            return r
        self.ctl.request = lossy
        self.way = "fm"
        with self.assertRaises(NoAnswer):
            self.run_for(1)
        self.ctl.request = request
        self.radio.fail = []
        self.run_for(1)
        self.assertEqual((self.radio.sets, self.held()["was"]), ([4], 0))
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual(self.radio.aprs, 0)

    def test_a_level_the_radio_doesnt_have(self):
        self.mail.store.set_settings({"link": "dmr"})
        self.radio.level = 9                        # nonsense from the radio: nothing is worked out from it
        self.way = "dmr"
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("dmr")))
        self.assertEqual(self.radio.steps, [])
        self.assertIn("doesn't have", self.page()["note"])

    def test_a_fault_of_its_own_stops_only_itself(self):
        self.way = "fm"
        self.ctl.use = lambda: {}["no such thing"]  # a fault in here, not on the cable
        self.assertFalse(self.ctl.waiting("fm"))    # mail's frames go: at the radio's own power
        self.assertTrue(self.ctl.broken)
        self.assertFalse(self.ctl.due(self.t))
        self.assertFalse(self.ctl.busy())
        self.assertFalse(self.ctl.waiting("fm"))
        self.assertEqual(len([x for x in self.logs if "a fault of its own" in x]), 1)       # said once
        self.assertEqual(self.radio.asks, 0)
        self.ctl.use = lambda: self.way
        self.ctl.reset("radio-1")                   # the radio found again: it goes on
        self.assertTrue(self.run_for(1, lambda: not self.ctl.waiting("fm")))
        self.assertEqual(self.radio.aprs, 4)

    def test_it_cant_be_put_back(self):
        self.way = "fm"
        self.run_for(1)
        self.radio.fail = ["refused"] * 3
        self.way = None
        self.run_for(radio_power.LINGER_S + 5)
        self.assertEqual((self.radio.aprs, self.radio.fail), (4, []))
        self.assertIsNone(self.held())              # said in the log, and let be
        self.assertTrue(any("couldn't be put back" in x for x in self.logs))


class TestAPiThatStopped(Bench):
    def test_in_the_middle_of_a_check_in(self):
        self.way = "fm"
        self.run_for(1)
        self.assertEqual(self.radio.aprs, 4)
        self.way = None
        self.ctl = self.control()                   # the Pi's power went, and it runs again
        self.ctl.reset("radio-1")
        self.run_for(radio_power.START_S - 1)
        self.assertEqual(self.radio.aprs, 4)        # not before the drivers have asked the radio how it is
        self.run_for(2)
        self.assertEqual((self.radio.aprs, self.radio.sets), (0, [4, 0]))
        self.assertIsNone(self.held())

    def test_a_home_station_that_runs_again(self):
        self.mail.store.set_settings({"role": "home", "power": 2})
        self.way = "fm"
        self.run_for(1)
        self.ctl = self.control()
        self.ctl.reset("radio-1")
        self.run_for(30)                            # it answers again: the level is there, and what was before known
        self.assertEqual((self.radio.sets, self.held()["was"]), ([3], 0))
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual(self.radio.aprs, 0)

    def test_the_cable_out_and_in(self):
        self.way = "fm"
        self.run_for(1)
        self.way = None
        self.ctl.reset(None)
        self.assertFalse(self.ctl.waiting("fm"))
        self.assertFalse(self.ctl.due(self.t))
        self.run_for(60)
        self.assertEqual(self.radio.aprs, 4)
        self.ctl.reset("radio-1")
        self.run_for(radio_power.START_S + 1)
        self.assertEqual(self.radio.aprs, 0)

    def test_another_radio_on_the_cable(self):
        self.way = "fm"
        self.run_for(1)
        self.way = None
        other = PowerRadio(lambda: self.t, aprs=4)  # its own APRS power happens to be the one we left on the first
        self.ctl.request = other.request
        self.ctl.reset("radio-2")
        self.run_for(60)
        self.assertEqual((other.sets, other.aprs), ([], 4))         # nothing of ours on this one: nothing put back
        self.assertEqual(self.held()["radio"], "radio-1")           # the first one's is kept for when it is back
        self.way = "fm"                 # a check-in with this one: its own power is mail's already
        self.run_for(2)
        self.way = None
        self.run_for(radio_power.LINGER_S + 1)
        self.assertEqual((other.sets, other.aprs, self.held()["radio"]), ([], 4, "radio-1"))
        self.ctl.request = self.radio.request
        self.ctl.reset("radio-1")
        self.run_for(radio_power.START_S + 1)
        self.assertEqual(self.radio.aprs, 0)

    def test_a_record_that_isnt_one(self):
        for junk in ("x", {"how": "aprs"}, {"how": "other", "level": 1, "set": 1, "was": 0}, [1, 2]):
            self.mail.store.put("power_hold", junk)
            self.ctl.reset("radio-1")
            self.run_for(radio_power.START_S + 1)
            self.assertEqual(self.radio.sets, [])


class TestThePage(unittest.TestCase):
    def test_names_by_the_way_mail_goes(self):
        st = dict(mail_store.DEFAULTS, role="field")
        self.assertEqual(radio_power.page(st, None)["names"], ["0.5 W", "1 W", "2.5 W", "5 W", "9 W"])   # 144.650
        self.assertEqual(radio_power.page(dict(st, mhz=432.6), None)["names"][-1], "8 W")
        self.assertEqual(radio_power.page(dict(st, link="70cm"), None)["names"][-1], "8 W")
        self.assertEqual(radio_power.page(dict(st, link="dmr"), None)["names"][-1], "8 or 9 W")
        seen = {"radio": True, "tx_hz": 145625000, "own": 2}
        self.assertEqual(radio_power.page(dict(st, link="dmr"), seen)["names"][-1], "9 W")
        self.assertEqual(radio_power.page(dict(st, link="dmr"), dict(seen, tx_hz=438500000))["names"][-1], "8 W")
        # A relay passes packets on: FM, whatever the setting was left at
        self.assertEqual(radio_power.page(dict(st, role="relay", link="dmr"), None)["way"], "fm")

    def test_what_it_says_of_the_radio(self):
        st = dict(mail_store.DEFAULTS, role="field", power=3)
        p = radio_power.page(st, {"radio": True, "own": 1, "held": {"how": "aprs", "level": 3}, "note": None})
        self.assertEqual((p["level"], p["own"], p["held"], p["note"]), (3, 1, True, None))
        p = radio_power.page(st, {"radio": False, "own": 1, "held": {"how": "aprs", "level": 3}})
        self.assertEqual((p["own"], p["held"]), (None, False))      # the radio isn't on the cable: nothing known
        self.assertEqual(radio_power.page(dict(st, power=9), None)["level"], None)


class TestTheSetting(unittest.TestCase):
    def test_the_levels_are_the_radios(self):
        import codeplug_edit
        self.assertEqual(radio_power.NAMES, codeplug_edit.POWER_NAMES)      # as the codeplug editor names them
        self.assertEqual(mail_store.POWER_LEVELS, len(radio_power.NAMES))

    def test_a_level_or_the_radios_own(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = mail_store.Store(tmp)
            self.addCleanup(db.close)
            self.assertIsNone(db.settings()["power"])
            for given, kept in ((3, 3), ("0", 0), (4, 4), ("", None), (None, None), ("radio", None)):
                self.assertEqual(db.set_settings({"power": given})["power"], kept)
            for bad in (5, -1, "lots", 2.5 + 1j, [1]):
                with self.assertRaises(ValueError):
                    db.set_settings({"power": bad})
            self.assertIsNone(db.settings()["power"])


# --- Whole check-ins: the drivers, mail's service and the power control put together as radio_link.py does ---

def rig(pi, now, error, no_answer, turns=1, **radio):
    """The Pi's power control beside a station's driver, and its radio's power. Each loop mail's power has the first
    turn with the radio, then the driver, as in radio_link.py's loop"""
    drv, pr = pi.drv, PowerRadio(now, error=error, **radio)
    pi.power_status, pi.power_logs = {}, []
    ctl = radio_power.Control(pr.request, pi.power_status.update,
                              lambda *a: pi.power_logs.append(" ".join(str(x) for x in a)),
                              lambda: drv.mail.link if drv.mail_has_radio() else None, lambda: drv.mail,
                              now=now, wall=now, link_error=error, no_answer=no_answer)
    drv.power_wait = ctl.waiting
    ctl.reset("the radio")

    def loop(*_):
        t = now()
        pr.tick()
        drv.tick()
        for _ in range(turns):
            if ctl.due(t):
                ctl.step(t)
            elif drv.due(t):
                drv.step(t)
    pi.loop, pi.power = loop, ctl
    return pr


class TestCheckinByPacket(tml.Bench):
    def setUp(self):
        super().setUp()
        self.pf = rig(self.field, self.clock.now, trp.LinkError, trp.NoAnswer)
        self.ph = rig(self.home, self.clock.now, trp.LinkError, trp.NoAnswer, own=2)
        self.field.mail.set_settings({"power": 3})
        self.home.mail.set_settings({"power": 0})

    def mail_both_ways(self):
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx",
                   atts=[{"name": "hut.webp", "kind": "photo", "data": tml.webp()}])
        mail_home.file_incoming(self.home.mail, tml.from_mum("Glad you're safe. Rain coming Thursday.",
                                                             "Weather").as_bytes())

    def test_every_frame_at_the_level_picked(self):
        self.mail_both_ways()
        self.run_for(20)
        # No check-in yet: the field's radio is as its owner left it. The home's, answering on the mail channel,
        # has mail's level
        self.assertEqual((self.pf.sets, self.ph.sets), ([], [1]))
        self.assertFalse(self.field.drv.mail_has_radio())
        self.assertTrue(self.home.drv.mail_has_radio())
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["got"]), (1, 1))
        self.assertGreater(min(len(self.rf.log), len(self.rh.log)), 3)
        self.assertEqual({self.pf.keyed(t, "aprs") for t, _ in self.rf.log}, {3})       # 5 W, the bye too
        self.assertEqual({self.ph.keyed(t, "aprs") for t, _ in self.rh.log}, {0})       # 0.5 W
        self.assertEqual(self.pf.sets[0], 4)
        self.assertLessEqual(self.pf.line[1][0], self.rf.log[0][0])     # on the radio before the first frame
        # Its last frame gone, the field's radio has its own again; the home's keeps mail's while it answers
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.pf.sets, self.pf.aprs), ([4, 0], 0))
        self.assertEqual((self.ph.sets, self.ph.aprs), ([1], 1))
        self.assertEqual(self.field.power_status["mail_power"]["held"], None)
        self.assertEqual(self.home.power_status["mail_power"]["held"], {"how": "aprs", "level": 0})
        self.assertEqual(self.field.mail.get("power_hold"), None)
        # A second check-in: on again, off again
        self.write(["mum@example.com"], "Day 2", "Over the saddle tomorrow.")
        first = len(self.rf.log)
        self.assertEqual(self.checkin()["state"], "done")
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual({self.pf.keyed(t, "aprs") for t, _ in self.rf.log[first:]}, {3})
        self.assertEqual((self.pf.sets, self.pf.aprs), ([4, 0, 4, 0], 0))

    def test_the_radios_own_setting_is_never_touched(self):
        self.field.mail.set_settings({"power": None})
        self.home.mail.set_settings({"power": None})
        self.pf.knob(aprs=2)
        self.mail_both_ways()
        self.run_for(10)
        self.assertEqual(self.checkin()["state"], "done")
        self.run_for(30)
        self.assertEqual((self.pf.sets, self.pf.steps, self.pf.aprs), ([], [], 2))
        self.assertEqual((self.ph.sets, self.ph.steps, self.ph.aprs), ([], [], 0))
        self.assertEqual({self.pf.keyed(t, "aprs") for t, _ in self.rf.log}, {1})       # the radio's own APRS power

    def test_frames_wait_for_a_radio_slow_to_take_it(self):
        self.mail_both_ways()
        self.pf.fail = ["refused"]              # the radio's first answer: no
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual({self.pf.keyed(t, "aprs") for t, _ in self.rf.log}, {3})
        self.assertGreaterEqual(self.rf.log[0][0] - self.pf.line[1][0], 0)

    def test_a_radio_that_cant_still_checks_in(self):
        self.pf.old = True
        self.mail_both_ways()
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)       # at the radio's own power
        self.assertEqual((self.pf.sets, {self.pf.keyed(t, "aprs") for t, _ in self.rf.log}), ([], {1}))
        self.assertIn("update Tropo", self.field.power_status["mail_power"]["note"])

    def test_a_check_in_that_doesnt_start_changes_nothing(self):
        self.rf.hz = 145000000                  # the field's radio isn't on the mail channel
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.run_for(20)
        self.assertEqual((self.pf.sets, self.rf.log), ([], []))

    def test_the_home_radio_off_its_channel(self):
        self.run_for(5)
        self.assertEqual(self.ph.aprs, 1)
        self.rh.hz = 146500000                  # its owner takes the radio to a repeater: its own power back
        self.run_for(radio_power.LINGER_S + 4)
        self.assertFalse(self.home.drv.mail_has_radio())
        self.assertEqual((self.ph.sets, self.ph.aprs), ([1, 0], 0))
        self.rh.hz = 144650000                  # back on the mail channel, answering
        self.run_for(5)
        self.assertEqual((self.ph.sets, self.ph.aprs), ([1, 0, 1], 1))
        self.home.mail.set_settings({"answer": False})      # it stops answering
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.ph.sets, self.ph.aprs), ([1, 0, 1, 0], 0))

    def test_stopped_in_the_middle(self):
        self.mail_both_ways()
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.until(lambda: len(self.rf.log) >= 2, 60))
        self.assertEqual(self.pf.aprs, 4)
        self.field.mail.add_cmd("cancel")
        self.run_for(radio_power.LINGER_S + 20)
        self.assertEqual((self.pf.sets, self.pf.aprs), ([4, 0], 0))


class TestCheckinThroughTheRelay(tmr.RelayBench):
    def setUp(self):
        super().setUp()
        self.pf = rig(self.field, self.clock.now, trp.LinkError, trp.NoAnswer)
        self.pr = rig(self.relay, self.clock.now, trp.LinkError, trp.NoAnswer)
        self.ph = rig(self.home, self.clock.now, trp.LinkError, trp.NoAnswer)
        self.field.mail.set_settings({"power": 1})
        self.relay.mail.set_settings({"power": 4})
        self.home.mail.set_settings({"power": 2})

    def test_each_station_at_its_own_level(self):
        self.mail_both_ways()
        self.run_for(10)
        self.assertEqual((self.pf.sets, self.pr.sets, self.ph.sets), ([], [5], [3]))    # the relay listens: it has it
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertGreater(len(self.rr.log), 10)
        self.assertEqual({self.pf.keyed(t, "aprs") for t, _ in self.rf.log}, {1})
        self.assertEqual({self.pr.keyed(t, "aprs") for t, _ in self.rr.log}, {4})       # full power, both ways
        self.assertEqual({self.ph.keyed(t, "aprs") for t, _ in self.rh.log}, {2})
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.pf.sets, self.pr.sets, self.ph.sets), ([2, 0], [5], [3]))
        self.relay.mail.set_settings({"role": "off"})       # no longer a relay: its radio's own back
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.pr.sets, self.pr.aprs), ([5, 0], 0))


class TestCheckinOverDmrData(tmd.Bench):
    def setUp(self):
        super().setUp()
        self.pf = rig(self.field, self.clock.now, trd.LinkError, trd.NoAnswer, own=1)
        self.ph = rig(self.home, self.clock.now, trd.LinkError, trd.NoAnswer, own=2)
        self.pf.step_after = self.ph.step_after = 0.25      # a radio whose own task is slow to take a power step
        self.field.mail.set_settings({"power": 4})
        self.home.mail.set_settings({"power": 0})

    def test_every_datagram_at_the_level_picked(self):
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx")
        self.from_home("Glad you're safe. Rain coming Thursday.", "Weather")
        self.run_for(10)
        self.assertEqual((self.pf.steps, self.ph.steps, self.ph.level), ([], [-2], 0))  # the home answers: it has it
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertGreater(min(len(self.rf.spans), len(self.rh.spans)), 3)
        self.assertEqual({self.pf.keyed(a, "radio") for a, _ in self.rf.spans}, {4})    # full power, from the first
        self.assertEqual({self.ph.keyed(a, "radio") for a, _ in self.rh.spans}, {0})
        self.assertEqual((self.pf.sets, self.ph.sets), ([], []))        # the radio's APRS power isn't DMR's
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.pf.steps, self.pf.level), ([3, -3], 1))  # ... and the channel's own after
        self.assertEqual((self.ph.steps, self.ph.level), ([-2], 0))

    def test_a_channel_that_cant_send_changes_nothing(self):
        self.rf.deny = radio_dgram.CH_NOT_SIMPLEX
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.run_for(20)
        self.assertEqual((self.pf.steps, self.pf.level), ([], 1))


class TestCheckinOverTheLink(tmt.Bench):
    def setUp(self):
        super().setUp()
        self.pf = rig(self.field, self.clock, trt.LinkError, None, turns=4)
        self.ph = rig(self.home, self.clock, trt.LinkError, None, turns=4)
        self.field.mail.set_settings({"power": 2})
        self.home.mail.set_settings({"power": 4})

    def test_every_burst_at_the_level_picked(self):
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx")
        self.from_home("Glad you're safe. Rain coming Thursday.", "Weather")
        self.run_for(10)
        self.assertEqual((self.pf.sets, self.ph.sets), ([], [5]))       # the home answers on the link: it has it
        self.pf.fail = ["refused"]              # the field's radio says no at first: its bursts wait
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertGreater(min(len(self.field.sends), len(self.home.sends)), 3)
        self.assertEqual({self.pf.keyed(s[0], "aprs") for s in self.field.sends}, {2})
        self.assertEqual({self.ph.keyed(s[0], "aprs") for s in self.home.sends}, {4})
        self.run_for(radio_power.LINGER_S + 4)
        self.assertEqual((self.pf.sets, self.pf.aprs, self.pf.steps), ([3, 0], 0, []))
        self.assertEqual((self.ph.sets, self.ph.aprs), ([5], 5))


class TestTheDriversWait(unittest.TestCase):
    """Each driver holds mail's frames back while the control says mail's power isn't on the radio yet, in whatever
    turn of its own it comes to them"""

    def test_packet(self):
        b = tml.Bench("setUp")
        b.setUp()
        self.addCleanup(b.tearDown)
        b.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut.")
        asked = []
        b.field.drv.power_wait = lambda way: asked.append(way) or True
        b.field.mail.add_cmd("checkin")
        for _ in range(60):
            b.field.drv.aprs_work = True        # its other work with the radio goes on meanwhile
            b.run_for(0.1)
        self.assertEqual((b.rf.log, b.rf.queue), ([], []))      # nothing handed to the radio
        self.assertEqual(set(asked), {"fm"})
        self.assertTrue(b.field.drv.mail.busy())
        b.field.drv.power_wait = lambda way: False
        self.assertTrue(b.until(lambda: b.field.mail.get("checkin")["state"] == "done", 120))
        self.assertGreater(len(b.rf.log), 2)

    def test_dmr_data(self):
        b = tmd.Bench("setUp")
        b.setUp()
        self.addCleanup(b.doCleanups)
        b.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut.")
        asked = []
        b.field.drv.power_wait = lambda way: asked.append(way) or True
        b.field.mail.add_cmd("checkin")
        b.run_for(5)
        self.assertEqual((b.rf.on_air, b.rf.queue, set(asked)), ([], [], {"dmr"}))
        b.field.drv.power_wait = lambda way: False
        self.assertTrue(b.run_for(120, lambda: b.field.mail.get("checkin")["state"] == "done"))
        self.assertGreater(len(b.rf.on_air), 2)

    def test_the_70_cm_link(self):
        b = tmt.Bench("setUp")
        b.setUp()
        self.addCleanup(b.doCleanups)
        b.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut.")
        asked = []
        b.field.drv.power_wait = lambda way: asked.append(way) or True
        b.field.mail.add_cmd("checkin")
        b.run_for(5)
        self.assertEqual((b.field.sends, set(asked)), ([], {"70cm"}))
        b.field.drv.power_wait = lambda way: False
        self.assertTrue(b.run_for(300, lambda: b.field.mail.get("checkin")["state"] == "done"))
        self.assertGreater(len(b.field.sends), 2)


class TestRadioLink(unittest.TestCase):
    """The control inside the cable's owner (pi/radio_link.py): told when the radio is found and gone, first in turn"""

    def test_put_together(self):
        import gps_store
        import packet_store
        import radio_link
        with tempfile.TemporaryDirectory() as tmp:
            status = {}
            pstore = packet_store.Store(os.path.join(tmp, "p.db"))
            rl = radio_link.RadioLink(None, gps_store.Store(os.path.join(tmp, "g.db")), status.update,
                                      lambda *a: None, clock=False, packet_store=pstore)
            self.assertIs(rl.packet.power_wait.__self__, rl.power)
            self.assertIsNone(rl._mail_use())
            self.assertIs(rl._mail_service(), rl.packet.mail)
            asked = []
            rl.power.due = lambda now: asked.append("due") or True
            rl.power.step = lambda now: asked.append("step")
            self.assertTrue(rl._data_step(0.0))
            self.assertEqual(asked, ["due", "step"])        # before any driver's turn
            rl.power.reset = lambda radio: asked.append(radio)
            rl._data_reset("abc")
            rl._data_reset(None)
            self.assertEqual(asked[2:], ["abc", None])
            # A fault of the control's own is its own: the drivers still get their turns, the cable stays open.
            # The radio not answering is the cable's, and radio_link's to count
            turns = []
            rl.packet.due = lambda now: turns.append("packet") or False
            for boom in (RuntimeError("a bug"), KeyError("x")):
                rl.power = radio_power.Control(None, status.update, lambda *a: turns.append(" ".join(map(str, a))),
                                               rl._mail_use, rl._mail_service)
                rl.power.radio = "abc"
                rl.power.due = mock.Mock(side_effect=boom)
                self.assertFalse(rl._data_step(0.0))
                self.assertTrue(rl.power.broken)
            self.assertEqual([x for x in turns if x == "packet"], ["packet", "packet"])
            self.assertEqual(len([x for x in turns if "a fault of its own" in x]), 2)
            rl.power.due = mock.Mock(side_effect=radio_link.NoAnswer("no answer"))
            with self.assertRaises(radio_link.NoAnswer):
                rl._data_step(0.0)
            pstore.close()

    def test_a_check_in_in_its_loop(self):
        """The real loop, in real time, with a radio that answers PKT and the power's commands: a check-in asked
        for on the panel, stopped after its first frames"""
        import gps_store
        import packet_store
        import radio_link
        import test_radio_link_packet as trlp

        class Radio(trlp.Radio):
            def __init__(self, clock, call):
                super().__init__(clock, call)
                self.power = PowerRadio(time.monotonic, error=radio_link.LinkError)
                self.keyed = []         # the level each frame went on the air at

            def tick(self):
                before = self.tx
                super().tick()
                self.keyed += [self.power.keyed(time.monotonic(), "aprs")] * (self.tx - before)

            def request(self, cmd, payload=b"", timeout=None):
                if cmd in (GET_VIEW, APRS, RADIO):
                    return self.power.request(cmd, payload)
                return super().request(cmd, payload, timeout)

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        clock = type("Clock", (), {"t": property(lambda s: time.monotonic())})()
        radio = Radio(clock, "ZL1ABC-7")
        status = {}
        mail = mail_store.Store(os.path.join(tmp.name, "mail"))     # mail set up on the panel: in the field, 5 W
        mail.set_settings({"role": "field", "home_call": "ZL1ABC-10", "power": 3})
        pstore = packet_store.Store(os.path.join(tmp.name, "p.db"))
        with mock.patch.dict(os.environ, {"TROPO_DATA": tmp.name}), mock.patch.object(radio_power, "LINGER_S", 1.0):
            rl = radio_link.RadioLink(None, gps_store.Store(os.path.join(tmp.name, "g.db")), status.update,
                                      lambda *a: None, clock=False, packet_store=pstore)
            rl.ser, rl.link = trlp.Serial(), radio
            rl.start()

            def wait(cond, seconds):
                end = time.monotonic() + seconds
                while time.monotonic() < end and not cond():
                    time.sleep(0.05)
                return cond()
            try:
                self.assertTrue(wait(lambda: (status.get("packet") or {}).get("call") == "ZL1ABC-7", 8))
                self.assertTrue(wait(lambda: (status.get("mail_power") or {}).get("own") == 1, 5),
                                status.get("mail_power"))
                self.assertEqual(radio.power.sets, [])                  # nothing of mail's on the radio yet
                mail.add_cmd("checkin")
                self.assertTrue(wait(lambda: len(radio.keyed) >= 1, 10), mail.get("checkin"))
                self.assertEqual((radio.power.sets, radio.keyed[0]), ([4], 3))  # 5 W, before the first frame
                self.assertEqual(status["mail_power"]["held"], {"how": "aprs", "level": 3})
                self.assertEqual(mail.get("power_hold")["was"], 0)
                mail.add_cmd("cancel")
                self.assertTrue(wait(lambda: radio.power.sets == [4, 0], 12), (radio.power.sets, mail.get("checkin")))
                self.assertEqual(set(radio.keyed), {3})
                self.assertTrue(wait(lambda: status["mail_power"]["held"] is None, 3))
                self.assertIsNone(mail.get("power_hold"))
            finally:
                rl.dry_run = True       # the loop leaves the radio and the stores alone from here
                time.sleep(0.4)
                pstore.close()
                mail.close()


if __name__ == "__main__":
    unittest.main()
