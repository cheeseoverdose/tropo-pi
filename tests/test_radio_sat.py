#!/usr/bin/env python3
# test_radio_sat.py - the radio tuned to a satellite from the Pi (pi/radio_sat.py: the bridge's side of the Satellites
# page's Tune the radio to it, and of Tune by itself).
#
# First with a radio stood in for in Python (the debug link's SATELLITE and GET_VIEW answers, as the firmware gives
# them): what the radio holds read and kept for the page; a start and a stop asked for and followed to their end; a
# pass picked or stopped on the radio itself; every refusal in its own words (not in the radio, no frequencies, a
# firmware without it, the radio gone, something of ours going through the radio, a radio that doesn't do it); an ask
# that waited too long; a link error; and Auto over real passes (the reference passes of tests/sat_ref.json): the
# radio sent to a satellite as it rises and back as it sets, a low pass left alone, the higher of two, a pass its
# owner stopped left alone until it has set, one picked by hand, the radio busy, no GPS fix, elements too old, a
# bridge restarted in the middle of a pass.
#
# Then over the cable's real framing (radio_link.Link on a serial port) against the firmware's own SATELLITE command
# and inventory store (fake_radio.py over cpsSimSat), loaded by RadioFoundry's real installer: the inventory and the
# profiles as the installer left them, tracking started and stopped by catalog number, a satellite the radio doesn't
# hold. And the whole way, as on the Pi: the bridge itself as its own program (tropo_bridge.py) on that cable, the
# panel's route (tropo_pi.py's /api/sat/track) asked as the page asks it, the ask crossing in the panel's command
# queue and the answer coming back in the bridge's status file. That half needs a Tropo checkout with cpsSimSat built
# (make -C tests/host cpsSimSat):
#   RFOUNDRY_CHECKOUT=../tropo python3 -m unittest discover -s tests

import json
import os
import struct
import sys
import tempfile
import time
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
os.environ.setdefault("TROPO_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import radio_link      # noqa: E402
import radio_sat as rs  # noqa: E402
import sat_store as ss  # noqa: E402

with open(os.path.join(HERE, "sat_ref.json"), encoding="utf-8") as f:
    REF = json.load(f)
NORAD = {"iss": 25544, "so50": 27607, "ao7": 7530, "sso": 43017}
FEATURES = ["FM", "DMR", "SATELLITE_TLE", "SATELLITE_HOST_TRACK", "DEBUGLINK"]
PROFILE = {25544: (437800000, 145990000, 670), 27607: (436795000, 145850000, 670),
           7530: (145950000, 432150000, 0), 43017: (145960000, 435250000, 670)}


class LinkError(Exception):
    pass


class NoAnswer(LinkError):
    pass


class Radio:
    """The radio's side of the debug link, as far as radio_sat.py asks: SATELLITE (INFO, LIST, the profiles' values,
    TRACK) and GET_VIEW's core section"""

    def __init__(self, ids=(25544, 27607), track=True):
        self.inv = sorted((i, 1797850000 + n) for n, i in enumerate(ids))
        self.profiles = {i: PROFILE[i] for i in ids}
        self.has_track = track          # the firmware has the TRACK operation
        self.obeys = True               # ... and its screens do what it asks (not while it scans)
        self.tracking = None            # the record followed (its place in the list)
        self.status = 3
        self.doppler = (7300, -2400)
        self.asked = []                 # every TRACK that came: (enable, catalog number)
        self.seen = []                  # every request: (cmd, op)
        self.fail = None                # the next request raises this

    def request(self, cmd, payload=b""):
        self.seen.append((cmd, payload[0] if payload else None))
        if self.fail is not None:
            e, self.fail = self.fail, None
            raise e
        if cmd == rs.GET_VIEW:
            text = "section=core\nstate=idle\nmode=fm\n"
            if self.tracking is None:
                text += ("satellite.tracking=0\nsatellite.index=0\nsatellite.status=0\nrx_hz=438500000\n"
                         "tx_hz=438500000\n")
            else:
                rx, tx, _ = self.profiles[self.inv[self.tracking][0]]
                text += "satellite.tracking=1\nsatellite.index=%d\nsatellite.status=%d\nrx_hz=%d\ntx_hz=%d\n" % (
                    self.tracking, self.status, rx + self.doppler[0], tx + self.doppler[1])
            return struct.pack("<IB", 1234, 0xFF) + text.encode()
        assert cmd == rs.SATELLITE, cmd
        op = payload[0]
        if op == rs.OP_INFO:
            return struct.pack("<BHH", 6, 10, len(self.inv))
        if op == rs.OP_LIST:
            start = struct.unpack_from("<H", payload, 1)[0]
            page = self.inv[start:start + 3]                    # in pages, as a radio with a small reply would
            return bytes([len(page)]) + b"".join(struct.pack("<II", *x) for x in page)
        if op == rs.OP_PROFILE_VALUES:
            return bytes([len(self.profiles)]) + b"".join(
                struct.pack("<IIIH", i, *self.profiles[i]) for i in sorted(self.profiles))
        if op == rs.OP_TRACK:
            if not self.has_track or len(payload) != 6:
                raise LinkError("bad argument")
            enable, norad = payload[1], struct.unpack_from("<I", payload, 2)[0]
            self.asked.append((enable, norad))
            if not enable:
                if self.obeys:
                    self.tracking = None
                return b""
            ids = [i for i, _ in self.inv]
            if norad not in ids:
                raise LinkError("unavailable")
            if norad not in self.profiles:
                raise LinkError("refused")
            if self.obeys:
                self.tracking = ids.index(norad)
            return b""
        raise LinkError("bad argument")


class Store:
    """sat_store, as far as radio_sat.py reads it"""

    def __init__(self, names=("iss", "so50", "ao7", "sso")):
        self.cfg = {"auto": False, "min_el": 10}
        self.records = {str(NORAD[k]): {"l1": REF["sats"][k][0], "l2": REF["sats"][k][1], "name": k.upper(),
                                        "epoch": int(ss.tle_epoch(REF["sats"][k][0]))} for k in names}
        self.seen = []

    def settings(self):
        return dict(self.cfg)

    def keps(self):
        return {"records": self.records}

    def radio_seen(self, result, now=None):
        self.seen.append(result)


class Case(unittest.TestCase):
    def setUp(self):
        self.radio, self.store = Radio(), Store()
        self.mono, self.t = 1000.0, REF["t0"]           # the bridge's clock, and the GPS's (Unix)
        self.place = REF["places"]["nz"]
        self.have_fix, self.doing = True, None
        self.st, self.results, self.logged = {}, [], []
        self.ctl = self.control()
        self.ctl.reset("radio-1", FEATURES)

    def control(self):
        def status(**kw):
            self.st.update(kw)
            if "sat_track" in kw:
                self.results.append(dict(kw["sat_track"]))
        return rs.Control(self.radio.request, status, lambda *a: self.logged.append(" ".join(str(x) for x in a)),
                          now=lambda: self.mono, wall=lambda: self.t, link_error=LinkError, no_answer=NoAnswer,
                          fix=self.fix, busy=lambda: self.doing, store=self.store)

    def fix(self):
        if not self.have_fix:
            return None
        return {"lat": self.place[0], "lon": self.place[1], "alt": self.place[2], "t": self.t}

    def run_for(self, seconds, step=0.1):
        """The bridge's loop for a while: the control's turn whenever it is due"""
        end = self.mono + seconds
        while self.mono < end:
            if self.ctl.due(self.mono):
                self.ctl.step(self.mono)
            self.mono += step
            self.t += step

    def go_to(self, t):
        """The clocks moved on to a GPS time, with the bridge's loop left out (nothing is asked meanwhile)"""
        self.mono += t - self.t
        self.t = t

    def ask(self, kind, **arg):
        self.ctl.command(kind, dict(arg, t=self.t))

    def last(self):
        return self.results[-1] if self.results else None

    def passes(self, key, low=0.0, n=1):
        """Reference passes over New Zealand that top out above `low` degrees: [(rise, top, set, height)]"""
        return [r for r in REF["passes"][key + "/nz"] if r[3] > low][:n]


class TestTheRadio(Case):
    def test_what_the_radio_holds(self):
        self.run_for(1)
        r = self.st["sat_radio"]
        self.assertEqual((r["radio"], r["built"], r["can_track"], r["tracking"]), (True, True, True, False))
        self.assertEqual([i for i, _ in r["inventory"]], [25544, 27607])
        self.assertEqual(r["capacity"], 10)
        kept = self.store.seen[-1]                      # for the page's list, as a read from there leaves it
        self.assertEqual(kept["uid"], "radio-1")
        self.assertEqual([i for i, _ in kept["inventory"]], [25544, 27607])
        self.assertEqual(kept["profiles"][1], {"catalog_id": 27607, "rx_hz": 436795000, "tx_hz": 145850000,
                                               "tx_tone_tenths": 670})
        self.assertEqual(len(self.store.seen), 1)
        self.run_for(60)                                # nothing changes: it isn't kept again, and little is asked
        self.assertEqual(len(self.store.seen), 1)
        views = [s for s in self.radio.seen if s[0] == rs.GET_VIEW]
        self.assertLessEqual(len(views), 8)             # every 10 s with nothing followed
        self.assertEqual(self.radio.asked, [])

    def test_a_radio_that_holds_none(self):
        self.radio = Radio(ids=())
        self.ctl = self.control()
        self.ctl.reset("radio-1", FEATURES)
        self.run_for(120)
        self.assertEqual(self.st["sat_radio"]["inventory"], [])
        self.assertEqual(sum(1 for s in self.radio.seen if s[0] == rs.GET_VIEW), 1)     # it follows none: asked once
        self.assertLessEqual(len(self.radio.seen), 3)
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1)
        self.assertIn("isn't in the radio yet", self.last()["error"])

    def test_a_long_list_comes_in_pages(self):
        self.radio = Radio(ids=(25544, 27607, 7530, 43017))
        self.ctl = self.control()
        self.ctl.reset("radio-1", FEATURES)
        self.run_for(1)
        self.assertEqual([i for i, _ in self.st["sat_radio"]["inventory"]], [7530, 25544, 27607, 43017])

    def test_tune_the_radio_to_it_and_stop(self):
        self.run_for(1)
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(0.3)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.assertEqual(self.last()["state"], "starting")
        self.assertTrue(self.ctl.busy())                # radio_link loops faster meanwhile
        self.run_for(1)
        self.assertEqual((self.last()["state"], self.last()["norad"], self.last()["name"], self.last()["by"]),
                         ("tracking", 27607, "SO-50", "page"))
        self.assertFalse(self.ctl.busy())
        r = self.st["sat_radio"]
        self.assertEqual((r["tracking"], r["norad"], r["status"]), (True, 27607, "visible"))
        self.assertEqual((r["rx_hz"], r["tx_hz"]), (436795000 + 7300, 145850000 - 2400))    # as Doppler has them
        self.assertEqual((r["nominal_rx_hz"], r["nominal_tx_hz"], r["tone"]), (436795000, 145850000, 670))
        self.assertFalse(r["owned"])
        # Doppler moves them: the page has the new ones within a few seconds
        self.radio.doppler = (3100, -1000)
        n = len(self.radio.seen)
        self.run_for(5)
        self.assertEqual(self.st["sat_radio"]["rx_hz"], 436795000 + 3100)
        self.assertGreaterEqual(sum(1 for s in self.radio.seen[n:] if s[0] == rs.GET_VIEW), 2)
        self.radio.status = 2
        self.run_for(3)
        self.assertEqual(self.st["sat_radio"]["status"], "below")
        self.ask("sat_stop")
        self.run_for(1.5)
        self.assertEqual(self.radio.asked[-1], (0, 0))
        self.assertEqual([x["state"] for x in self.results[-2:]], ["stopping", "stopped"])
        self.assertFalse(self.st["sat_radio"]["tracking"])
        self.assertNotIn("norad", self.st["sat_radio"])

    def test_another_one_while_it_follows_one(self):
        self.run_for(1)
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1.5)
        self.ask("sat_track", norad=25544, name="ISS")
        self.run_for(1.5)
        self.assertEqual(self.radio.asked, [(1, 27607), (1, 25544)])
        self.assertEqual((self.last()["state"], self.last()["norad"]), ("tracking", 25544))
        self.assertEqual(self.st["sat_radio"]["norad"], 25544)

    def test_not_in_the_radio(self):
        self.run_for(1)
        self.ask("sat_track", norad=43017, name="AO-91")
        self.run_for(1)
        self.assertEqual(self.last()["state"], "refused")
        self.assertIn("AO-91 isn't in the radio yet", self.last()["error"])
        self.assertIn("Load into the radio", self.last()["error"])
        self.assertEqual(self.radio.asked, [])          # the radio wasn't asked
        # Loaded since (a job had the cable, and the bridge is back): the list is read again before it is asked
        self.radio.inv.append((43017, 1797850009))
        self.radio.profiles[43017] = PROFILE[43017]
        self.ask("sat_track", norad=43017, name="AO-91")
        self.run_for(1.5)
        self.assertEqual((self.last()["state"], self.last()["norad"]), ("tracking", 43017))
        self.assertEqual(self.st["sat_radio"]["norad"], 43017)

    def test_no_frequencies_for_it(self):
        del self.radio.profiles[27607]
        self.run_for(1)
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1)
        self.assertEqual(self.last()["state"], "refused")
        self.assertIn("no frequencies for SO-50", self.last()["error"])
        self.assertEqual(self.radio.asked, [])

    def test_a_firmware_without_it(self):
        for features, words in ((["FM", "SATELLITE_TLE"], "can't be tuned from the Pi yet"),
                                (["FM", "DMR"], "no satellite tracking")):
            self.results.clear()
            self.ctl.reset("radio-1", features)
            self.run_for(1)
            for kind in ("sat_track", "sat_stop"):
                self.ask(kind, norad=27607, name="SO-50")
                self.run_for(1)
                self.assertEqual(self.last()["state"], "refused", (features, kind))
                self.assertIn(words, self.last()["error"])
                self.assertIn("More > Firmware", self.last()["error"])
            self.assertEqual(self.radio.asked, [])
        self.assertEqual((self.st["sat_radio"]["built"], self.st["sat_radio"]["can_track"]), (False, False))
        # One that says it has it and doesn't know the operation (a build in between): said the same way
        self.radio.has_track = False
        self.ctl.reset("radio-1", FEATURES)
        self.run_for(1)
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1)
        self.assertIn("can't be tuned from the Pi yet", self.last()["error"])

    def test_the_radio_gone(self):
        self.run_for(1)
        self.ctl.reset(None)
        self.assertFalse(self.st["sat_radio"]["radio"])
        self.ask("sat_track", norad=27607, name="SO-50")
        self.assertEqual(self.last()["state"], "refused")
        self.assertIn("isn't answering on the programming cable", self.last()["error"])
        self.assertFalse(self.ctl.due(self.mono))
        n = len(self.radio.seen)
        self.run_for(30)
        self.assertEqual(len(self.radio.seen), n)       # nothing is sent to a radio that isn't there

    def test_something_of_ours_is_going_through_the_radio(self):
        self.run_for(1)
        self.doing = "A mail check-in"
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1)
        self.assertEqual(self.last()["state"], "refused")
        self.assertEqual(self.last()["error"], "A mail check-in is going through the radio: wait for it, or stop it "
                                               "first")
        self.assertEqual(self.radio.asked, [])
        self.doing = None
        self.ask("sat_stop")                            # a stop is never held up
        self.run_for(1)
        self.assertEqual(self.radio.asked, [(0, 0)])

    def test_a_radio_that_doesnt_do_it(self):
        self.run_for(1)
        self.radio.obeys = False                        # it scans: its screens can't start tracking
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(rs.WATCH_S - 1)
        self.assertEqual(self.last()["state"], "starting")
        self.run_for(2)
        self.assertEqual(self.last()["state"], "failed")
        self.assertIn("didn't start following it", self.last()["error"])
        self.assertFalse(self.ctl.busy())
        self.assertEqual(self.radio.asked, [(1, 27607)])    # asked once: nothing goes on asking
        self.radio.obeys = True
        self.ask("sat_track", norad=27607, name="SO-50")
        self.run_for(1.5)
        self.radio.obeys = False
        self.ask("sat_stop")
        self.run_for(rs.WATCH_S + 1)
        self.assertEqual(self.last()["state"], "failed")
        self.assertIn("still following it", self.last()["error"])

    def test_picked_and_stopped_on_the_radio_itself(self):
        self.run_for(1)
        self.radio.tracking = 0                         # Tools > Satellite, a pass picked there
        self.run_for(rs.VIEW_IDLE_S + 1)
        self.assertEqual((self.last()["state"], self.last()["norad"], self.last()["by"]), ("tracking", 25544, "radio"))
        self.assertEqual((self.st["sat_radio"]["tracking"], self.st["sat_radio"]["norad"]), (True, 25544))
        self.radio.tracking = None                      # Back on the radio
        self.run_for(rs.VIEW_TRACK_S + 1)
        self.assertEqual((self.last()["state"], self.last()["by"]), ("stopped", "radio"))
        self.assertFalse(self.st["sat_radio"]["tracking"])
        self.assertEqual(self.radio.asked, [])

    def test_one_it_follows_that_the_list_doesnt_have(self):
        self.run_for(1)
        self.radio.inv.append((43017, 1797850009))      # loaded since the list was read
        self.radio.profiles[43017] = PROFILE[43017]
        self.radio.tracking = 2
        self.run_for(rs.VIEW_IDLE_S + 3)
        self.assertEqual(self.st["sat_radio"]["norad"], 43017)      # the list was read again, and it is named
        self.assertEqual(self.st["sat_radio"]["nominal_rx_hz"], 145960000)

    def test_an_ask_that_waited(self):
        self.run_for(1)
        self.ctl.command("sat_track", {"norad": 27607, "name": "SO-50", "t": self.t - 45})
        self.run_for(2)
        self.assertEqual(self.radio.asked, [])          # a job had the cable meanwhile: not now, unasked
        self.assertIsNone(self.last())
        self.assertTrue(any("wasn't carried out" in x for x in self.logged))
        self.ctl.command("sat_track", {"norad": 27607, "name": "SO-50"})    # one with no time on it is taken
        self.run_for(1)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.ctl.command("aprs_beacon", {})             # not one of ours
        self.assertIsNone(self.ctl.ask)

    def test_the_link_stumbles(self):
        self.run_for(1)
        self.radio.fail = LinkError("busy")
        self.run_for(rs.VIEW_IDLE_S + 1)                # said on the terminal, and tried again
        self.assertTrue(any("Satellites: busy" in x for x in self.logged))
        self.radio.tracking = 1
        self.run_for(rs.VIEW_IDLE_S + 3)
        self.assertEqual(self.st["sat_radio"]["norad"], 27607)
        self.radio.fail = NoAnswer("no answer")         # the radio stopped answering: radio_link's to count
        with self.assertRaises(NoAnswer):
            self.run_for(rs.VIEW_TRACK_S + 1)
        self.radio.fail = LinkError("refused")
        self.ask("sat_stop")
        self.run_for(1)
        self.assertEqual(self.last()["state"], "refused")
        self.assertEqual(self.last()["error"], "The radio said: refused")

    def test_an_answer_too_short(self):
        self.radio.request = lambda cmd, payload=b"": b"\x06" if cmd == rs.SATELLITE else Radio.request(
            self.radio, cmd, payload)
        self.ctl = self.control()
        self.ctl.reset("radio-1", FEATURES)
        self.run_for(3)                                 # the loop goes on, with nothing known of what it holds
        self.assertEqual(self.st["sat_radio"]["inventory"], [])
        self.assertTrue(any("too short" in x for x in self.logged))


class TestAuto(Case):
    def setUp(self):
        super().setUp()
        self.store.cfg["auto"] = True

    def auto(self):
        return self.st["sat_radio"]["auto"]

    def test_off(self):
        self.store.cfg["auto"] = False
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(top)
        self.run_for(30)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto(), {"on": False, "state": "off"})

    def test_a_pass_from_rise_to_set(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise - 120)
        self.run_for(100)
        self.assertEqual(self.radio.asked, [])          # nothing before it is up
        self.assertEqual((self.auto()["state"], self.auto()["n"]), ("watching", 2))
        self.run_for(40)                                # it rises
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.assertLess(abs(self.t - rise), 25)
        self.run_for(10)
        self.assertEqual((self.last()["state"], self.last()["norad"], self.last()["by"], self.last()["name"]),
                         ("tracking", 27607, "auto", "SO50"))
        a = self.auto()
        self.assertEqual((a["state"], a["norad"]), ("following", 27607))
        self.assertLess(abs(a["los"] - sets), 40)       # about when it sets, for the page
        self.assertTrue(self.st["sat_radio"]["owned"])
        self.go_to(sets - 30)
        self.run_for(20)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # still up: left on it
        self.run_for(80)                                # it sets
        self.assertEqual(self.radio.asked, [(1, 27607), (0, 0)])
        self.assertEqual((self.last()["state"], self.last()["by"]), ("stopped", "auto"))
        self.assertFalse(self.st["sat_radio"]["tracking"])
        self.assertEqual(self.auto()["state"], "watching")
        self.run_for(120)
        self.assertEqual(len(self.radio.asked), 2)      # and nothing more until the next one

    def test_a_low_pass_is_left_alone(self):
        low = [r for r in REF["passes"]["so50/nz"] if 4.0 < r[3] < 9.0][0]
        self.go_to(low[1] - 60)                         # around its top, well above the horizon
        self.run_for(60)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto()["state"], "watching")
        self.store.cfg["min_el"] = 0                    # the page's lowest pass set to any: now it counts
        self.run_for(20)
        self.assertEqual(self.radio.asked, [(1, 27607)])

    def test_the_higher_of_two(self):
        # Two up at once, which these four never are over New Zealand in the reference's two days: the sky is stood
        # in for here (both above the horizon, each on a pass with its own top)
        tops = {25544: 22.0, 27607: 61.0}
        was = (rs.sat_calc.look, rs.sat_calc.pass_now)
        self.addCleanup(lambda: setattr(rs.sat_calc, "look", was[0]) or setattr(rs.sat_calc, "pass_now", was[1]))
        rs.sat_calc.look = lambda rec, obs, t: {"az": 0.0, "el": 8.0, "range": 1500.0, "rate": 0.0}
        rs.sat_calc.pass_now = lambda rec, obs, t: {"top": tops[rec["norad"]], "tca": t, "los": t + 400}
        self.run_for(10)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # the one that tops out higher
        self.run_for(10)
        self.assertEqual((self.auto()["state"], self.auto()["norad"]), ("following", 27607))
        self.run_for(60)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # and it stays with it while the other is up too

    def test_a_pass_its_owner_stopped(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise + 20)
        self.run_for(15)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.radio.tracking = None                      # Back on the radio
        self.run_for(60)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # not started again
        self.assertEqual((self.auto()["state"], self.auto()["norad"]), ("stopped", 27607))
        self.go_to(sets + 60)
        self.run_for(20)
        self.assertEqual(self.auto()["state"], "watching")
        nxt = [r for r in REF["passes"]["so50/nz"] if r[0] > sets and r[3] > 12][0]
        self.go_to(nxt[1])
        self.run_for(15)
        self.assertEqual(self.radio.asked, [(1, 27607), (1, 27607)])    # its next pass is a new one

    def test_a_pass_picked_on_the_radio_a_moment_ago_stands(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise - 30)
        self.run_for(12)
        self.go_to(rise + 3)
        self.ctl._read(self.mono)                       # the radio's view, just read: nothing followed
        self.radio.tracking = 0                         # then the ISS is picked on the radio, before Auto looks
        self.run_for(1)                                 # Auto's turn comes before the view's next
        self.assertEqual(self.radio.asked, [])          # it looked at the radio first: the radio isn't moved
        self.run_for(8)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.st["sat_radio"]["norad"], 25544)
        self.assertEqual((self.auto()["state"], self.auto()["norad"]), ("manual", 25544))

    def test_changed_on_the_radio_as_its_pass_ended(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise + 20)
        self.run_for(15)
        self.assertEqual(self.auto()["state"], "following")
        self.go_to(sets + 40)                           # it has set
        self.ctl._read(self.mono)                       # the radio's view, just read: SO-50 still followed
        self.radio.tracking = 0                         # then its owner moves the radio to the ISS
        self.run_for(1)                                 # Auto's turn comes before the view's next
        self.assertEqual(self.radio.asked, [(1, 27607)])    # no stop: it is the ISS the radio follows now
        self.run_for(30)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.assertEqual(self.st["sat_radio"]["norad"], 25544)
        self.assertEqual(self.auto()["state"], "manual")

    def test_stop_on_the_page_during_its_pass(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise + 20)
        self.run_for(15)
        self.ask("sat_stop")
        self.run_for(60)
        self.assertEqual(self.radio.asked, [(1, 27607), (0, 0)])
        self.assertEqual(self.auto()["state"], "stopped")
        self.ask("sat_track", norad=27607, name="SO-50")    # and asked for again by hand: it is followed
        self.run_for(10)
        self.assertEqual(self.radio.asked[-1], (1, 27607))
        self.assertEqual(self.auto()["state"], "following")     # in view: Auto ends it when it sets
        self.go_to(sets + 5)
        self.run_for(30)
        self.assertEqual(self.radio.asked[-1], (0, 0))

    def test_one_picked_by_hand_that_isnt_up(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise - 300)
        self.run_for(6)
        self.ask("sat_track", norad=27607, name="SO-50")    # tuned ahead of its pass
        self.run_for(30)
        self.assertEqual((self.auto()["state"], self.auto()["norad"]), ("manual", 27607))
        self.assertFalse(self.st["sat_radio"]["owned"])
        self.go_to(rise - 20)
        self.run_for(60)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # left as it was: no stop, no second start
        self.assertEqual(self.auto()["state"], "following")
        self.go_to(sets + 5)
        self.run_for(30)
        self.assertEqual(self.radio.asked, [(1, 27607), (0, 0)])

    def test_the_radio_is_busy_with_something_of_ours(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.doing = "A mail check-in"
        self.go_to(rise + 10)
        self.run_for(30)
        self.assertEqual(self.radio.asked, [])
        a = self.auto()
        self.assertEqual((a["state"], a["norad"], a["busy"]), ("waiting", 27607, "A mail check-in"))
        self.doing = None
        self.run_for(10)
        self.assertEqual(self.radio.asked, [(1, 27607)])

    def test_no_fix(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.have_fix = False
        self.go_to(top)
        self.run_for(30)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto(), {"on": True, "state": "nofix"})
        self.have_fix = True
        self.run_for(10)
        self.assertEqual(self.radio.asked, [(1, 27607)])

    def test_the_radio_wont_for_auto(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.radio.obeys = False
        self.go_to(rise + 10)
        self.run_for(rs.WATCH_S + 20)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.assertEqual((self.last()["state"], self.last()["by"]), ("failed", "auto"))
        self.run_for(20)
        self.assertEqual(len(self.radio.asked), 1)      # not every 5 s: a minute between tries
        self.radio.obeys = True
        self.run_for(rs.AUTO_RETRY_S)
        self.assertEqual(self.radio.asked, [(1, 27607), (1, 27607)])
        self.run_for(5)
        self.assertEqual(self.auto()["state"], "following")

    def test_elements_too_old_or_missing(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.store.records["27607"]["epoch"] -= 40 * 86400      # older than the radio itself would take
        self.go_to(top)
        self.run_for(20)
        self.assertEqual(self.radio.asked, [])
        del self.store.records["27607"]
        self.run_for(20)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto()["state"], "watching")

    def test_one_in_the_radio_without_frequencies(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        del self.radio.profiles[27607]
        self.go_to(top)
        self.run_for(20)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto()["n"], 1)           # the ISS alone could be followed

    def test_a_firmware_that_cant(self):
        self.ctl.reset("radio-1", ["FM", "SATELLITE_TLE"])
        self.go_to(self.passes("so50", 30)[0][1])
        self.run_for(20)
        self.assertEqual(self.radio.asked, [])
        self.assertEqual(self.auto(), {"on": True, "state": "firmware"})

    def test_the_bridge_restarted_in_the_middle_of_a_pass(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise + 20)
        self.run_for(15)
        self.assertEqual(self.radio.asked, [(1, 27607)])
        self.ctl = self.control()                       # a job had the cable; the bridge is back, the radio as it was
        self.ctl.reset("radio-1", FEATURES)
        self.run_for(20)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # nothing asked again
        self.assertEqual((self.auto()["state"], self.auto()["norad"]), ("following", 27607))
        self.go_to(sets + 5)
        self.run_for(30)
        self.assertEqual(self.radio.asked, [(1, 27607), (0, 0)])    # and ended when it set

    def test_turned_off_while_it_follows_one(self):
        rise, top, sets, high = self.passes("so50", 30)[0]
        self.go_to(rise + 20)
        self.run_for(15)
        self.store.cfg["auto"] = False
        self.go_to(sets + 5)
        self.run_for(60)
        self.assertEqual(self.radio.asked, [(1, 27607)])    # the radio stays on it: its owner's to end now
        self.assertEqual(self.auto(), {"on": False, "state": "off"})
        self.assertFalse(self.st["sat_radio"]["owned"])


CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
CPSSIM_SAT = os.path.join(CHECKOUT, "tests", "host", "cpsSimSat")


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM_SAT, os.X_OK),
                     "needs RFOUNDRY_CHECKOUT with tests/host/cpsSimSat built")
class TestOverTheCable(unittest.TestCase):
    """The control over the cable's own framing, against the firmware's SATELLITE command and store"""

    def setUp(self):
        import serial
        import test_sat_radio as tsr
        from fake_radio import FakeRadio
        self.tsr = tsr
        self.tmp = tempfile.TemporaryDirectory()
        self.root_was, ss.ROOT = ss.ROOT, os.path.join(self.tmp.name, "sat")
        self.now = time.time()
        ss.fetch(force=True, get=tsr.web(self.now), log=lambda *a: None, now=self.now)
        self.radio = FakeRadio(CPSSIM_SAT, features=tsr.WITH_SAT + ",SATELLITE_HOST_TRACK")
        ss.save_settings({"chosen": [{"id": "SO-50"}, {"id": "ISS"}, {"id": "AO-91"}]})
        b = ss.bundle(self.now)
        path = os.path.join(self.tmp.name, "bundle.json")
        with open(path, "w") as f:
            json.dump({"records": b["records"], "profiles": b["profiles"]}, f)
        self.loaded = tsr.tools("--port", self.radio.port, "sat", "--bundle", path)["result"]   # the real installer
        self.ser = serial.Serial(self.radio.port, 115200, timeout=0.05, write_timeout=2)
        self.link = radio_link.Link(self.ser)
        self.st, self.results = {}, []

        def status(**kw):
            self.st.update(kw)
            if "sat_track" in kw:
                self.results.append(dict(kw["sat_track"]))
        self.ctl = rs.Control(self.link.request, status, lambda *a: None, link_error=radio_link.LinkError,
                              no_answer=radio_link.NoAnswer)
        self.ctl.reset("303132333435363738393a3b", (tsr.WITH_SAT + ",SATELLITE_HOST_TRACK").split(","))

    def tearDown(self):
        self.ser.close()
        self.radio.close()
        ss.ROOT = self.root_was
        self.tmp.cleanup()

    def run_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            now = time.monotonic()
            if self.ctl.due(now):
                self.ctl.step(now)
            time.sleep(0.02)

    def until(self, state, seconds=8.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not (self.results and self.results[-1]["state"] == state):
            self.run_for(0.1)
        self.assertTrue(self.results, "nothing was said")
        self.assertEqual(self.results[-1]["state"], state, self.results[-1])
        return self.results[-1]

    def test_tune_and_stop(self):
        self.assertEqual(self.loaded["loaded"], 3)
        self.run_for(0.5)
        r = self.st["sat_radio"]
        self.assertEqual((r["built"], r["can_track"], r["capacity"], r["tracking"]), (True, True, 10, False))
        self.assertEqual(r["inventory"], self.loaded["inventory"])      # as the installer read it back
        kept = ss._read("radio.json", {})
        self.assertEqual(kept["inventory"], self.loaded["inventory"])
        self.assertEqual(kept["profiles"], self.loaded["profiles"])
        self.ctl.command("sat_track", {"norad": 27607, "name": "SO-50", "t": time.time()})
        self.assertEqual(self.until("tracking")["norad"], 27607)
        r = self.st["sat_radio"]
        self.assertEqual((r["tracking"], r["norad"]), (True, 27607))
        self.assertEqual((r["rx_hz"], r["tx_hz"], r["tone"]), (436795000, 145850000, 670))
        self.assertEqual(r["status"], "unavailable")    # a simulator has no position: as a radio without a fix
        self.ctl.command("sat_track", {"norad": 25544, "name": "ISS", "t": time.time()})    # another, straight over
        self.run_for(1.5)
        self.assertEqual((self.results[-1]["state"], self.st["sat_radio"]["norad"]), ("tracking", 25544))
        self.assertEqual(self.st["sat_radio"]["rx_hz"], 437800000)
        self.ctl.command("sat_stop", {"t": time.time()})
        self.until("stopped")
        self.assertFalse(self.st["sat_radio"]["tracking"])

    def test_one_the_radio_doesnt_hold(self):
        self.run_for(0.5)
        self.ctl.command("sat_track", {"norad": 43678, "name": "PO-101", "t": time.time()})
        self.assertIn("PO-101 isn't in the radio yet", self.until("refused")["error"])
        # Past the Pi's own look at the list (taken off the radio a moment ago): the radio's own answer, in words
        self.ctl.inv.append((43678, 0))
        self.ctl.profiles[43678] = {"rx_hz": 1, "tx_hz": 1, "tone": 0}
        self.ctl._inventory = lambda: None
        self.ctl.command("sat_track", {"norad": 43678, "name": "PO-101", "t": time.time()})
        self.run_for(0.5)
        self.assertEqual(self.results[-1]["error"], "PO-101 isn't in the radio: tap Load into the radio")
        self.assertFalse(self.st["sat_radio"]["tracking"])


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM_SAT, os.X_OK),
                     "needs RFOUNDRY_CHECKOUT with tests/host/cpsSimSat built")
class TestTheWholeWay(unittest.TestCase):
    """The page's ask to the radio and back, through the programs as they run on the Pi"""

    def setUp(self):
        import subprocess
        import radio_panel
        import test_sat_radio as tsr
        import tropo_pi
        from fake_radio import FakeRadio
        self.tp, self.rp = tropo_pi, radio_panel
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.root_was, ss.ROOT = ss.ROOT, os.path.join(d, "sat")
        self.now = time.time()
        ss.fetch(force=True, get=tsr.web(self.now), log=lambda *a: None, now=self.now)
        features = tsr.WITH_SAT + ",SATELLITE_HOST_TRACK"
        self.radio = FakeRadio(CPSSIM_SAT, features=features)
        ss.save_settings({"chosen": [{"id": "SO-50"}, {"id": "ISS"}]})
        b = ss.bundle(self.now)
        path = os.path.join(d, "bundle.json")
        with open(path, "w") as f:
            json.dump({"records": b["records"], "profiles": b["profiles"]}, f)
        self.assertEqual(tsr.tools("--port", self.radio.port, "sat", "--bundle", path)["result"]["loaded"], 2)
        # The bridge, as its service runs it (no Kestrel, no clock setting), on this cable and this Pi's folders
        os.makedirs(os.path.join(d, "run"))
        self.status_file = os.path.join(d, "run", "status.json")
        env = dict(os.environ, KESTREL_STATUS=self.status_file, TROPO_PI_DATA=d, TROPO_DATA=d,
                   SSTV_SPOOL=os.path.join(d, "run", "sstv"), VOICE_SPOOL=os.path.join(d, "run", "voice"),
                   SSTV_RADIO_RUN=os.path.join(d, "run", "heard"), PYTHONUNBUFFERED="1")
        self.log = open(os.path.join(d, "bridge.log"), "w")
        self.bridge = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "..", "pi", "tropo_bridge.py"), "--port", self.radio.port, "--no-drop",
             "--no-clock", "--no-dmr", "--no-link", "--gps-db", os.path.join(d, "gps.db"),
             "--packet-db", os.path.join(d, "packet.db")], env=env, stdout=self.log, stderr=subprocess.STDOUT)
        # The panel, on the same folders
        self.saved = (tropo_pi.PACKET_DB, tropo_pi._pkt["db"], tropo_pi.BRIDGE_STATUS, radio_panel.BRIDGE_STATUS)
        tropo_pi.PACKET_DB, tropo_pi._pkt["db"] = os.path.join(d, "packet.db"), None
        tropo_pi.BRIDGE_STATUS = radio_panel.BRIDGE_STATUS = self.status_file
        radio_panel.cable.owner = None
        self.c = tropo_pi.app.test_client()

    def tearDown(self):
        self.bridge.terminate()
        try:
            self.bridge.wait(timeout=10)
        except Exception:
            self.bridge.kill()
        self.log.close()
        if self.tp._pkt["db"] is not None:
            self.tp._pkt["db"].close()
        self.tp.PACKET_DB, self.tp._pkt["db"], self.tp.BRIDGE_STATUS, self.rp.BRIDGE_STATUS = self.saved
        self.tp._bridge_cache = (0.0, None)
        self.radio.close()
        ss.ROOT = self.root_was
        self.tmp.cleanup()

    def page(self):
        """What the page's every-second poll is given of the satellites: (sat_radio, sat_track)"""
        self.tp._bridge_cache = (0.0, None)
        with self.c.get("/api/status", base_url="http://localhost") as r:
            b = r.get_json()["bridge"]
        return b.get("sat_radio") or {}, b.get("sat_track") or {}

    def until(self, test, what, seconds=15.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            radio, ask = self.page()
            if test(radio, ask):
                return radio, ask
            self.assertIsNone(self.bridge.poll(), "the bridge stopped: " + self.bridge_log())
            time.sleep(0.2)
        self.fail("%s didn't come: %r %r\n%s" % (what, radio, ask, self.bridge_log()))

    def bridge_log(self):
        self.log.flush()
        with open(self.log.name) as f:
            return f.read()[-1500:]

    def post(self, body):
        return self.c.post("/api/sat/track", json=body, base_url="http://localhost", headers={"X-Tropo": "1"})

    def test_the_page_tunes_the_radio_and_stops_it(self):
        radio, _ = self.until(lambda r, a: r.get("radio") and r.get("inventory"), "the radio's satellites")
        self.assertEqual((radio["built"], radio["can_track"], radio["tracking"]), (True, True, False))
        self.assertEqual(sorted(i for i, _ in radio["inventory"]), [25544, 27607])
        with self.c.get("/api/sat", base_url="http://localhost") as r:
            held = r.get_json()["radio"]                # the page's own list of what the radio holds: the bridge's read
        self.assertEqual(sorted(p["catalog_id"] for p in held["profiles"]), [25544, 27607])
        r = self.post({"id": "SO-50"})
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True}))
        radio, ask = self.until(lambda r, a: r.get("tracking") and a.get("state") == "tracking", "tracking")
        self.assertEqual((radio["norad"], ask["norad"], ask["name"], ask["by"]), (27607, 27607, "SO-50", "page"))
        self.assertEqual((radio["rx_hz"], radio["tx_hz"], radio["tone"]), (436795000, 145850000, 670))
        r = self.post({"id": "AO-91"})                  # one the radio doesn't hold: said, and the radio left as it is
        self.assertEqual(r.status_code, 200)
        radio, ask = self.until(lambda r, a: a.get("state") == "refused", "the refusal")
        self.assertIn("AO-91 isn't in the radio yet", ask["error"])
        self.assertEqual((radio["tracking"], radio["norad"]), (True, 27607))
        self.assertEqual(self.post({"stop": True}).status_code, 200)
        radio, ask = self.until(lambda r, a: not r.get("tracking") and a.get("state") == "stopped", "the stop")
        self.assertEqual(ask["by"], "page")
        self.assertIn("the radio asked to follow SO-50", self.bridge_log())


if __name__ == "__main__":
    unittest.main()
