#!/usr/bin/env python3
# test_panel_wifi.py - the Pi's Wi-Fi renamed from the panel (pi/tropo_pi.py): the name read from NetworkManager, a
# new one set at once and the hotspot started again under it after the answer has gone (only if it was up), what is
# refused (nothing, too long, control characters, no hotspot, NetworkManager saying no, a page from elsewhere), a
# restart that failed said on the Pi page, and a read-only card told apart. And its band, 2.4 GHz or 5 GHz: offered
# where the Pi's own Wi-Fi may be an access point on 5 GHz, the profile changed and the hotspot started again there,
# 5 GHz that doesn't start given up, kept once something has joined it (not a phone still on 2.4 GHz, nor the Pi's own
# USB adapter) and put back on 2.4 GHz when nothing has in five minutes, through a restart of the panel; and 5 GHz set
# by hand left alone. NetworkManager and iw are stand-ins here.
#
#   python3 -m unittest discover -s tests

import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import tropo_pi  # noqa: E402

BASE = "http://localhost"


class Nmcli:
    """NetworkManager's nmcli as the panel runs it: what it was asked, and what it answers"""

    def __init__(self, active=True, modify_ok=True, up_ok=True):
        self.calls, self.active, self.modify_ok, self.up_ok = [], active, modify_ok, up_ok

    def __call__(self, *cmd, timeout=10):
        self.calls.append(cmd)
        if cmd[:3] == ("nmcli", "connection", "modify"):
            return (0, "") if self.modify_ok else (10, "Error: invalid SSID")
        if cmd[:3] == ("nmcli", "-g", "NAME"):
            return 0, "Wired connection 1\n" + ("tropo-hotspot\n" if self.active else "")
        if cmd[:3] == ("nmcli", "connection", "up"):
            return (0, "Connection successfully activated") if self.up_ok else (4, "Error: no device for it")
        return 0, ""


class TestWifi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.nm = Nmcli()
        self.timers = []
        for name, value in (("run", self.nm), ("hotspot_name", lambda: "TropoPi")):
            p = mock.patch.object(tropo_pi, name, value)
            p.start()
            self.addCleanup(p.stop)

        class Timer:
            def __init__(t, delay, fn, args=()):
                t.delay, t.fn = delay, fn

            def start(t):
                self.timers.append(t)
        p = mock.patch.object(tropo_pi.threading, "Timer", Timer)
        p.start()
        self.addCleanup(p.stop)
        tropo_pi._wifi.update(error=None, t=0.0)

    def post(self, name, status=200, client=None):
        r = (client or self.c).post("/api/wifi", json={"name": name}, base_url=BASE)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def test_rename(self):
        self.assertEqual(self.post("  Bush Radio  ")["name"], "Bush Radio")
        self.assertIn(("nmcli", "connection", "modify", "tropo-hotspot", "802-11-wireless.ssid", "Bush Radio"),
                      self.nm.calls)
        self.assertNotIn(("nmcli", "connection", "up", "tropo-hotspot"), self.nm.calls)   # not before the answer
        self.assertEqual(len(self.timers), 1)
        self.assertGreaterEqual(self.timers[0].delay, 1.0)
        self.timers[0].fn()                                         # then: up again under the new name
        self.assertEqual(self.nm.calls[-1], ("nmcli", "connection", "up", "tropo-hotspot"))
        self.post("Tropo Pi \u00e9t\u00e9 \u2615")                # letters with accents, an emoji: fine

    def test_not_up(self):
        self.nm.active = False                                      # no Wi-Fi for it now: renamed, not started
        self.post("Bush Radio")
        self.timers[0].fn()
        self.assertNotIn(("nmcli", "connection", "up", "tropo-hotspot"), self.nm.calls)

    def test_up_failed(self):
        self.nm.up_ok = False
        self.post("Bush Radio")
        self.timers[0].fn()
        with mock.patch.object(tropo_pi, "pi_slow", lambda: {}):
            st = tropo_pi.pi_status()
        self.assertIn("no device for it", st["wifi_error"])

    def test_refused(self):
        for name, why in (("", "A name"), ("   ", "A name"), ("x" * 33, "32 bytes"), ("\u00e9" * 17, "32 bytes"),
                          ("Bush\nRadio", "Letters"), ("Bush\x7fRadio", "Letters")):
            with self.subTest(name=name):
                self.assertIn(why, self.post(name, 400)["error"])
        self.post("x" * 32)                                         # 32 bytes: fine
        self.nm.modify_ok = False
        self.assertIn("invalid SSID", self.post("Bush Radio", 400)["error"])
        with mock.patch.object(tropo_pi, "hotspot_name", lambda: None):
            self.assertIn("no hotspot", self.post("Bush Radio", 400)["error"])
        other = tropo_pi.app.test_client()                        # a page from anywhere else
        self.post("Bush Radio", 403, client=other)
        self.assertEqual(len(self.timers), 1)                       # only the one that went


# iw phy phy0 info on a Pi 5 with its country set, the lines that matter (iw 6; an older one: "5180 MHz [36]")
PI5 = """Wiphy phy0
\tBand 1:
\t\tFrequencies:
\t\t\t* 2412.0 MHz [1] (20.0 dBm)
\t\t\t* 2437.0 MHz [6] (20.0 dBm)
\tBand 2:
\t\tVHT Capabilities (0x00001020):
\t\tFrequencies:
\t\t\t* 5170.0 MHz [34] (disabled)
\t\t\t* 5180.0 MHz [36] (20.0 dBm)
\t\t\t* 5200.0 MHz [40] (20.0 dBm)
\t\t\t* 5260.0 MHz [52] (20.0 dBm) (no IR, radar detection)
\t\t\t* 5745.0 MHz [149] (20.0 dBm)
"""


PHONE = "3a:11:22:33:44:55"


class Hotspot:
    """NetworkManager and iw as the panel asks them about the hotspot's band: its profile, whether it is up and on
    which radio, how many have joined it; and everything that changed it (changes)"""

    CHANNEL = {"bg": "\tchannel 6 (2437 MHz), width: 20 MHz, center1: 2437 MHz\n",
               "a": "\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz\n"}

    def __init__(self, band="bg", up="wlan0"):
        self.band, self.channel, self.width, self.up = band, "36" if band == "a" else "6", "0", up
        self.air = band                                     # where it is on the air: the profile's, once started again
        self.exists = self.widths = self.modify_ok = self.five_ok = self.iw_ok = self.told = True
        self.stations, self.phy, self.changes, self.calls = [], PI5, [], []

    def __call__(self, *cmd, timeout=10):
        self.calls.append(cmd)
        if cmd[0] == "iw":
            if not self.iw_ok:
                return 1, "[Errno 2] No such file or directory: 'iw'"
            if cmd[1] == "phy":
                return 0, self.phy
            if cmd[3:] == ("info",):
                return 0, "Interface %s\n\tifindex 3\n\tssid TropoPi\n\ttype AP\n%s\ttxpower 31.00 dBm\n" % (
                    cmd[2], self.CHANNEL[self.air] if self.told else "")
            assert cmd[3:] == ("station", "dump"), cmd
            return 0, "".join("Station %s (on %s)\n\tinactive time:\t20 ms\n" % (who, cmd[2])
                              for who in self.stations)
        if cmd[-3:] == ("connection", "show", "tropo-hotspot"):         # its band
            return (0, self.band + "\n") if self.exists else (10, "Error: tropo-hotspot - no such connection profile.")
        if cmd[-3:] == ("connection", "show", "--active"):              # what is up, and on which radio
            return 0, "Wired connection 1:eth0\n" + ("tropo-hotspot:%s\n" % self.up if self.up else "")
        if cmd[:3] == ("nmcli", "connection", "modify"):
            new = dict(zip(cmd[4::2], cmd[5::2]))
            if "802-11-wireless.channel-width" in new and not self.widths:
                return 2, "Error: invalid <setting>.<property> '802-11-wireless.channel-width'."
            if not self.modify_ok:
                return 10, "Error: Failed to modify connection 'tropo-hotspot': not authorized"
            self.band, self.channel = new["802-11-wireless.band"], new["802-11-wireless.channel"]
            self.width = new.get("802-11-wireless.channel-width", self.width)
            self.changes.append("on %s, channel %s, width %s" % (self.band, self.channel, self.width))
            return 0, ""
        if cmd[0] == "nmcli" and cmd[-3:-1] == ("connection", "up"):
            self.changes.append("up on " + self.band)
            self.air = self.band
            if self.band == "a" and not self.five_ok:
                self.up = None
                return 4, "Error: Connection activation failed: 802.11 AP mode failed to start"
            self.up = self.up or "wlan0"
            return 0, "Connection successfully activated"
        return 0, ""


class TestBand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"

    def setUp(self):
        self.nm, self.timers = Hotspot(), []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.net = os.path.join(self.tmp.name, "net")
        self.radio("wlan0", "sdio")                                 # the Pi's own

        class Timer:
            def __init__(t, delay, fn, args=()):
                t.delay, t.fn, t.args = delay, fn, args

            def start(t):
                self.timers.append(t)
        for where, name, value in ((tropo_pi, "run", self.nm), (tropo_pi.threading, "Timer", Timer),
                                   (tropo_pi.WIFI, "sys_net", self.net),
                                   (tropo_pi, "BAND_TRIAL", os.path.join(self.tmp.name, "hotspot5.json"))):
            p = mock.patch.object(where, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.fresh()
        self.addCleanup(self.fresh)

    def fresh(self):
        tropo_pi._band.update(trial=None, until=None, note=None, t=0.0, can5={})
        tropo_pi._wifi.update(error=None, t=0.0)
        tropo_pi._slow["v"] = None

    def radio(self, name, bus, phy="phy0"):
        d = os.path.join(self.net, name)
        os.makedirs(os.path.join(d, "phy80211"))
        os.makedirs(os.path.join(d, "device"))
        os.makedirs(os.path.join(self.tmp.name, "bus", bus), exist_ok=True)
        os.symlink(os.path.join(self.tmp.name, "bus", bus), os.path.join(d, "device", "subsystem"))
        for leaf, text in (("ifindex", "3\n"), ("phy80211/name", phy + "\n")):
            with open(os.path.join(d, leaf), "w") as f:
                f.write(text)

    def post(self, band, status=200, client=None):
        r = (client or self.c).post("/api/wifi/band", json={"band": band}, base_url=BASE)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def page(self):
        with mock.patch.object(tropo_pi, "pi_slow", lambda: {}):
            return tropo_pi.pi_status()

    def to_5(self):
        """Asked for from the page, and started again there"""
        self.post("5")
        self.timers.pop().fn("5")
        self.nm.changes.clear()

    def test_read(self):
        for band, want in (("bg", "2.4"), ("a", "5"), ("", "2.4")):
            self.nm.band = band
            self.assertEqual(tropo_pi.hotspot_band(), want)
        self.nm.exists = False
        self.assertIsNone(tropo_pi.hotspot_band())

    def test_to_5_ghz(self):
        self.assertEqual(self.post("5")["band"], "5")
        self.assertEqual(self.nm.changes, ["on a, channel 36, width 80"])          # at once, and not started yet
        (t,) = self.timers
        self.assertEqual((t.delay >= 1.0, t.args), (True, ("5",)))
        t.fn(*t.args)                                                               # after the answer has gone
        self.assertEqual(self.nm.changes[1:], ["up on a"])
        self.assertIn(("nmcli", "-w", "45", "connection", "up", "tropo-hotspot"), self.nm.calls)
        self.assertEqual((tropo_pi._band["trial"], tropo_pi._band["note"]), (True, None))
        self.assertNotIn("wifi_band_note", self.page())

    def test_the_same_again(self):
        self.assertEqual(self.post("2.4")["band"], "2.4")
        self.assertEqual((self.nm.changes, self.timers), ([], []))

    def test_not_up(self):
        self.nm.up = None                           # the shack Pi with no adapter in: changed, and not started
        self.post("5")
        self.timers[0].fn("5")
        self.assertEqual(self.nm.changes, ["on a, channel 36, width 80"])

    def test_a_networkmanager_that_knows_no_widths(self):
        self.nm.widths = False                      # Bookworm's: 5 GHz all the same, 20 MHz wide
        self.post("5")
        self.assertEqual(self.nm.changes, ["on a, channel 36, width 0"])
        self.timers[0].fn("5")
        self.assertEqual(self.nm.up, "wlan0")

    def test_5_ghz_that_does_not_start(self):
        self.nm.five_ok = False
        self.post("5")
        self.timers[0].fn("5")
        self.assertEqual(self.nm.changes, ["on a, channel 36, width 80", "up on a", "on bg, channel 6, width 0",
                                           "up on bg"])
        self.assertEqual((self.nm.up, tropo_pi._band["trial"]), ("wlan0", False))
        self.assertFalse(os.path.exists(tropo_pi.BAND_TRIAL))
        st = self.page()
        self.assertEqual(st["wifi_band_note"], "The Wi-Fi didn't start on 5 GHz (Error: Connection activation "
                         "failed: 802.11 AP mode failed to start), so it is back on 2.4 GHz.")
        self.assertNotIn("wifi_error", st)
        self.assertIsNone(tropo_pi.band_look())     # and nothing more to watch
        with mock.patch.object(tropo_pi.time, "time", lambda: tropo_pi._band["t"] + tropo_pi.BAND_NOTE_S + 1):
            self.assertNotIn("wifi_band_note", self.page())         # said for a quarter of an hour

    def test_refused(self):
        for band in ("", "6", "a", "5 GHz", None):
            with self.subTest(band=band):
                self.assertEqual(self.post(band, 400)["error"], "2.4 or 5")
        self.nm.modify_ok = False
        self.assertIn("not authorized", self.post("5", 400)["error"])
        self.nm.modify_ok = True
        tropo_pi._band["can5"].clear()              # a Pi whose own Wi-Fi has no 5 GHz for it
        self.nm.phy = PI5.replace("[36] (20.0 dBm)", "[36] (disabled)")
        self.assertIn("no 5 GHz", self.post("5", 400)["error"])
        self.assertEqual(self.post("2.4")["band"], "2.4")                   # (what it is on already: fine)
        self.nm.exists = False
        self.assertIn("no hotspot", self.post("5", 400)["error"])
        self.assertEqual(self.post("5", 403, client=tropo_pi.app.test_client())["error"],
                         "Only from the Tropo Pi panel")
        self.assertEqual((self.nm.changes, self.timers), ([], []))

    def test_kept_once_something_joins(self):
        self.to_5()
        self.assertTrue(os.path.exists(tropo_pi.BAND_TRIAL))
        self.assertIsNone(tropo_pi.band_look(1000.0))
        with mock.patch.object(tropo_pi.time, "time", lambda: 1060.0):
            self.assertEqual(self.page()["wifi_band_left"], 240)    # five minutes from when it was first looked at
        self.nm.stations = [PHONE]
        self.assertEqual(tropo_pi.band_look(1100.0), "joined")
        self.assertFalse(os.path.exists(tropo_pi.BAND_TRIAL))
        self.assertNotIn("wifi_band_left", self.page())
        self.nm.stations, self.nm.calls = [], []    # it left again, for good
        for t in (1400.0, 99999.0):
            self.assertIsNone(tropo_pi.band_look(t))
        self.assertEqual((self.nm.calls, self.nm.changes, self.nm.band), ([], [], "a"))

    def test_back_when_nothing_joins(self):
        self.to_5()
        for t in (1000.0, 1150.0, 1299.9):
            self.assertIsNone(tropo_pi.band_look(t))
        self.assertEqual(self.nm.changes, [])
        self.assertEqual(tropo_pi.band_look(1300.0), "back")
        self.assertEqual(self.nm.changes, ["on bg, channel 6, width 0", "up on bg"])
        with mock.patch.object(tropo_pi.time, "time", lambda: 1310.0):
            st = self.page()
        self.assertEqual(st["wifi_band_note"], "Nothing joined the Wi-Fi on 5 GHz in 5 minutes, so it is back on "
                         "2.4 GHz.")
        self.assertNotIn("wifi_band_left", st)
        self.nm.calls.clear()
        self.assertIsNone(tropo_pi.band_look(1400.0))
        self.assertEqual(self.nm.calls, [])
        self.assertFalse(os.path.exists(tropo_pi.BAND_TRIAL))

    def test_a_phone_still_on_2_4_ghz_does_not_count(self):
        """The profile is changed a moment before the hotspot starts again: who is on it then is on 2.4 GHz"""
        self.nm.stations = [PHONE]
        self.post("5")
        self.assertIsNone(tropo_pi.band_look(1000.0))
        self.assertIsNone(tropo_pi._band["until"])                          # nor does its time run yet
        self.nm.stations = []
        self.timers.pop().fn("5")
        self.assertIsNone(tropo_pi.band_look(1005.0))
        self.assertEqual(tropo_pi._band["until"], 1305.0)
        self.nm.stations = [PHONE]
        self.assertEqual(tropo_pi.band_look(1010.0), "joined")

    def test_a_radio_that_does_not_say_its_channel(self):
        self.to_5()
        self.nm.told = False                                                # taken to be where its profile says
        self.assertIsNone(tropo_pi.band_look(1000.0))
        self.assertEqual(tropo_pi.band_look(1300.0), "back")

    def test_the_pis_own_adapter_does_not_count(self):
        """Joined to the hotspot by mistake (wifi_adapter.off_own takes it off): that shows nothing can join"""
        self.radio("wlan1", "usb", "phy1")
        with open(os.path.join(self.net, "wlan1", "address"), "w") as f:
            f.write("1c:61:b4:aa:bb:cc\n")
        self.to_5()
        self.nm.stations = ["1c:61:b4:aa:bb:cc"]
        self.assertIsNone(tropo_pi.band_look(1000.0))
        self.nm.stations.append(PHONE)
        self.assertEqual(tropo_pi.band_look(1005.0), "joined")

    def test_the_clock_waits_for_the_hotspot(self):
        self.nm.up = None
        self.post("5")
        self.timers.pop().fn("5")
        for t in (1000.0, 5000.0):                  # not up: however long
            self.assertIsNone(tropo_pi.band_look(t))
        self.assertIsNone(tropo_pi._band["until"])
        self.nm.up, self.nm.air = "wlan0", "a"      # started (an adapter plugged in, or by hand)
        self.assertIsNone(tropo_pi.band_look(6000.0))
        self.assertIsNone(tropo_pi.band_look(6299.0))
        self.assertEqual(tropo_pi.band_look(6300.0), "back")

    def test_where_iw_cannot_say(self):
        self.to_5()
        self.nm.iw_ok = False
        for t in (1000.0, 1300.0, 9000.0):
            self.assertIsNone(tropo_pi.band_look(t))
        self.assertEqual((self.nm.changes, self.nm.band), ([], "a"))        # who is on it isn't known: left alone
        self.assertNotIn("wifi_band_left", self.page())

    def test_networkmanager_saying_no_when_it_goes_back(self):
        self.to_5()
        tropo_pi.band_look(1000.0)
        self.nm.modify_ok = False
        self.assertIsNone(tropo_pi.band_look(1300.0))
        self.nm.modify_ok = True
        self.assertEqual(tropo_pi.band_look(1305.0), "back")                # at the next look

    def test_after_the_panel_starts_again(self):
        self.to_5()
        tropo_pi.band_look(1000.0)
        self.fresh()                                                        # a restart, in the middle of the trial
        self.nm.exists = False                      # NetworkManager not answering yet: asked again
        self.assertIsNone(tropo_pi.band_look(1200.0))
        self.assertIsNone(tropo_pi._band["until"])
        self.nm.exists = True
        self.assertIsNone(tropo_pi.band_look(1205.0))
        self.assertEqual(tropo_pi._band["until"], 1505.0)                   # its five minutes, from now
        self.assertEqual(tropo_pi.band_look(1505.0), "back")

    def test_put_there_by_hand(self):
        """5 GHz set with nmcli, not on the Pi page: nobody's trial, so never taken back"""
        self.nm.band = self.nm.air = "a"
        for t in (1000.0, 1300.0, 9000.0):
            self.assertIsNone(tropo_pi.band_look(t))
        self.assertEqual((self.nm.calls, self.nm.band), ([], "a"))
        self.assertEqual(self.post("5")["band"], "5")                       # and the page says it is there already
        self.assertEqual((self.nm.changes, self.timers), ([], []))
        self.assertIsNone(tropo_pi.band_look(9999.0))
        self.assertNotIn("wifi_band_left", self.page())

    def test_put_back_by_hand(self):
        self.to_5()
        tropo_pi.band_look(1000.0)
        self.nm.band = self.nm.air = "bg"                                   # with nmcli, during the trial: it is over
        self.assertIsNone(tropo_pi.band_look(1005.0))
        self.assertFalse(os.path.exists(tropo_pi.BAND_TRIAL))
        self.nm.calls.clear()
        self.assertIsNone(tropo_pi.band_look(1400.0))
        self.assertEqual((self.nm.calls, self.nm.changes), ([], []))
        self.assertNotIn("wifi_band_left", self.page())

    def test_back_to_2_4_ghz(self):
        self.to_5()
        self.nm.stations = [PHONE]
        tropo_pi.band_look(1000.0)
        self.assertEqual(self.post("2.4")["band"], "2.4")
        self.assertEqual(self.nm.changes, ["on bg, channel 6, width 0"])
        self.timers.pop().fn("2.4")
        self.assertEqual(self.nm.changes[1:], ["up on bg"])
        self.nm.calls.clear()
        self.assertIsNone(tropo_pi.band_look(2000.0))
        self.assertEqual(self.nm.calls, [])
        self.nm.stations = []
        self.to_5()                                                         # 5 GHz is on trial again next time
        self.assertIsNone(tropo_pi.band_look(3000.0))
        self.assertEqual(tropo_pi.band_look(3300.0), "back")

    def test_whether_this_pi_can(self):
        def can(phy=PI5):
            tropo_pi._band["can5"].clear()
            self.nm.phy = phy
            return tropo_pi.wifi_can_5()
        self.assertTrue(can())
        self.assertTrue(can(PI5.replace("5180.0 MHz", "5180 MHz")))         # an older iw
        self.assertFalse(can(PI5.split("\tBand 2:")[0]))                    # a Pi 3 B: 2.4 GHz alone
        self.assertFalse(can(PI5.replace("[36] (20.0 dBm)", "[36] (disabled)")))
        self.assertFalse(can(PI5.replace("[36] (20.0 dBm)", "[36] (20.0 dBm) (no IR)")))    # no country set yet
        with mock.patch.object(tropo_pi.time, "monotonic", lambda: 1000.0):
            self.assertFalse(can(PI5.replace("[36] (20.0 dBm)", "[36] (20.0 dBm) (no IR)")))
            self.nm.phy, self.nm.calls = PI5, []                            # the country set, a little later
            self.assertFalse(tropo_pi.wifi_can_5())
            self.assertEqual(self.nm.calls, [])                             # a no isn't asked again at once
        with mock.patch.object(tropo_pi.time, "monotonic", lambda: 1301.0):
            self.assertTrue(tropo_pi.wifi_can_5())                          # but is five minutes on
            self.nm.calls.clear()
            self.assertTrue(tropo_pi.wifi_can_5())
            self.assertEqual(self.nm.calls, [])                             # and a yes is kept
        self.assertEqual(self.nm.calls, [])
        self.nm.iw_ok = False
        self.assertTrue(can())                      # iw can't say: the try will
        os.remove(os.path.join(self.net, "wlan0", "phy80211", "name"))
        self.assertTrue(can())
        self.radio("wlan1", "usb", "phy1")          # asked of the Pi's own Wi-Fi, not an adapter's
        self.nm.iw_ok = True
        with open(os.path.join(self.net, "wlan0", "phy80211", "name"), "w") as f:
            f.write("phy0\n")
        can()
        self.assertEqual(self.nm.calls[-1], ("iw", "phy", "phy0", "info"))
        for name in ("wlan0", "wlan1"):
            for root, dirs, files in os.walk(os.path.join(self.net, name), topdown=False):
                for leaf in files + dirs:
                    path = os.path.join(root, leaf)
                    os.rmdir(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)
            os.rmdir(os.path.join(self.net, name))
        self.assertFalse(can())                     # no Wi-Fi at all

    def test_on_the_pi_page(self):
        with mock.patch.object(tropo_pi, "hotspot_name", lambda: "TropoPi"):
            st = tropo_pi.pi_status()
            self.assertEqual((st["wifi_band"], st["wifi_5"]), ("2.4", True))
            self.to_5()
            st = tropo_pi.pi_status()
            self.assertEqual((st["wifi_band"], st["wifi_5"]), ("5", True))


class TestName(unittest.TestCase):
    def test_read(self):
        def nmcli(out, code=0):
            return lambda *a, **k: types.SimpleNamespace(returncode=code, stdout=out, stderr="")
        with mock.patch.object(tropo_pi.subprocess, "run", nmcli("Bush Radio: 1\n")):
            self.assertEqual(tropo_pi.hotspot_name(), "Bush Radio: 1")       # as it is, colon and all
        with mock.patch.object(tropo_pi.subprocess, "run", nmcli("", 10)):
            self.assertIsNone(tropo_pi.hotspot_name())                       # no such connection

        def missing(*a, **k):
            raise FileNotFoundError("nmcli")
        with mock.patch.object(tropo_pi.subprocess, "run", missing):
            self.assertIsNone(tropo_pi.hotspot_name())                       # no NetworkManager

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("nmcli", 10)
        with mock.patch.object(tropo_pi.subprocess, "run", slow):
            self.assertIsNone(tropo_pi.hotspot_name())

    def test_on_the_pi_page(self):
        with mock.patch.object(tropo_pi, "hotspot_name", lambda: "Bush Radio"):
            tropo_pi._slow["v"] = None
            self.assertEqual(tropo_pi.pi_status()["wifi_name"], "Bush Radio")
        tropo_pi._slow["v"] = None

    def test_read_only(self):
        """A card made read-only (the root an overlay): the page says a new name lasts until a restart"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "mounts")
            with open(path, "w") as f:
                f.write("/dev/mmcblk0p2 /media/root-ro ext4 ro,noatime 0 0\n"
                        "overlayroot / overlay rw,relatime,lowerdir=/media/root-ro,upperdir=/media/root-rw/overlay 0 0\n"
                        "/dev/mmcblk0p1 /boot/firmware vfat ro,relatime 0 0\n")
            self.assertTrue(tropo_pi.card_read_only(path))
            with open(path, "w") as f:
                f.write("/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n/dev/mmcblk0p1 /boot/firmware vfat rw,relatime 0 0\n"
                        "overlay /var/lib/docker/overlay2/x/merged overlay rw 0 0\n")
            self.assertFalse(tropo_pi.card_read_only(path))
            self.assertFalse(tropo_pi.card_read_only(os.path.join(d, "none")))


if __name__ == "__main__":
    unittest.main()
