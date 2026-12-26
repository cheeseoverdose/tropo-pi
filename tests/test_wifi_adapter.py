#!/usr/bin/env python3
# test_wifi_adapter.py - a USB Wi-Fi adapter beside the shack Pi's own Wi-Fi (pi/wifi_adapter.py): which radios there
# are and which is the Pi's own; a radio's real address behind the made-up one NetworkManager scans with; a Pi that
# never has an adapter left exactly as it was; the adapter plugged in at home (the hotspot tied to the Pi's own Wi-Fi,
# started, and set to start at every boot, the home network freed from the radio it was joined on and moved to the
# adapter), taken out (all back as install.sh made it, the hotspot stopped), knocked for a moment (nothing), there
# from boot (nothing to do), pulled while the Pi was off (put back); an adapter that can't join the home network
# (everything back, and left until it is plugged in again); a hotspot that doesn't start (tried again later, and by
# the radio's name when its address doesn't take); NetworkManager not answering; an adapter joined to the Pi's own
# hotspot (taken off it, and never taken for a home network) and one on another Tropo Pi's of the same name (left on
# it); what the adapter is joined to and how fast, read from iw (the band, the Wi-Fi generation, the channel's width,
# the rate), in each way iw words it; and what the Pi page is told. NetworkManager and iw are stand-ins here.
#
#   python3 -m unittest discover -s tests

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import tropo_pi  # noqa: E402
import wifi_adapter as wa  # noqa: E402

OWN_MAC = "2C:CF:67:0A:0B:0C"
HOT, HOME = "tropo-hotspot", "Home: WiFi"       # (a colon in a name: nmcli's lines are split at the right one)
NAME = "TropoPi"                                # what the hotspot is called on the air


class Sys:
    """A /sys/class/net of ours: radio() puts a Wi-Fi radio in it, gone() takes one out"""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = os.path.join(self.tmp.name, "net")
        os.makedirs(self.net)

    def radio(self, name, index, bus, mark="phy80211", mac=None):
        d = os.path.join(self.net, name)
        os.makedirs(os.path.join(d, mark))
        os.makedirs(os.path.join(d, "device"))
        os.makedirs(os.path.join(self.tmp.name, "bus", bus), exist_ok=True)
        os.symlink(os.path.join(self.tmp.name, "bus", bus), os.path.join(d, "device", "subsystem"))
        with open(os.path.join(d, "ifindex"), "w") as f:
            f.write("%d\n" % index)
        if mac:
            with open(os.path.join(d, "address"), "w") as f:
                f.write(mac.lower() + "\n")

    def other(self, name):
        os.makedirs(os.path.join(self.net, name))      # Ethernet, lo: no Wi-Fi in it

    def gone(self, name):
        for root, dirs, files in os.walk(os.path.join(self.net, name), topdown=False):
            for f in files:
                os.remove(os.path.join(root, f))
            for d in dirs:
                path = os.path.join(root, d)
                os.remove(path) if os.path.islink(path) else os.rmdir(path)
        os.rmdir(os.path.join(self.net, name))


class Nm:
    """NetworkManager behind nmcli, and ip, as wifi_adapter.py asks them: the profiles, what is up on which radio,
    and every command that changed something (changes)"""

    def __init__(self, home=True, hotspot_up=False):
        self.profiles = {"uuid-hot": {wa.ID: HOT, "type": "802-11-wireless", wa.AUTO: "no" if home else "yes",
                                      wa.PRIO: "-10", wa.IFNAME: "", wa.ADDRESS: "", wa.MODE: "ap", wa.SSID: NAME},
                         "uuid-eth": {wa.ID: "Wired connection 1", "type": "802-3-ethernet", wa.AUTO: "yes",
                                      wa.PRIO: "-999", wa.IFNAME: "eth0"}}
        self.up = {"eth0": "Wired connection 1"}
        if home:        # joined with nmcli, raspi-config or the desktop's menu: kept to the radio it was joined on
            self.profiles["uuid-home"] = {wa.ID: HOME, "type": "802-11-wireless", wa.AUTO: "yes", wa.PRIO: "0",
                                          wa.IFNAME: "wlan0", wa.ADDRESS: "", wa.MODE: "infrastructure",
                                          wa.SSID: HOME}
            self.up["wlan0"] = HOME
        if hotspot_up:
            self.up["wlan0"] = HOT
        self.links = {"wlan0": {"address": "7a:01:02:03:04:05", "permaddr": OWN_MAC.lower()},   # scanning: made up
                      "wlan1": {"address": "1c:61:b4:aa:bb:cc"}}
        self.air = {HOME: "9c:53:22:aa:bb:cc", "Other": "9c:53:22:dd:ee:ff", NAME: OWN_MAC.lower()}   # whose AP it is
        self.changes, self.asked = [], 0
        self.refuse = set()             # (network, radio) that won't come up; "modify" for a profile that won't change
        self.answering = True

    def find(self, which):
        for uuid, p in self.profiles.items():
            if which in (uuid, p[wa.ID]):
                return p
        return None

    def hot(self, *names):
        p = self.find(HOT)
        return tuple(p[n] for n in names)

    def __call__(self, *cmd, timeout=10):
        self.asked += 1
        if cmd[0] == "ip":
            name = cmd[-1]
            if name not in self.links:
                return 1, 'Device "%s" does not exist.' % name
            return 0, json.dumps([dict(self.links[name], ifname=name)])
        if cmd[0] == "iw":
            assert cmd[1] == "dev" and cmd[3:] == ("link",), cmd
            at = self.air.get(self.up.get(cmd[2]))
            return 0, "Connected to %s (on %s)\n\tSSID: %s" % (at, cmd[2], self.up[cmd[2]]) if at else "Not connected."
        assert cmd[0] == "nmcli", cmd
        if not self.answering:
            return 8, "Error: NetworkManager is not running."
        if cmd[1:5] == ("-g", "GENERAL.CON-UUID", "device", "show"):
            return 0, next((u for u, p in self.profiles.items() if p[wa.ID] == self.up.get(cmd[5])), "") + "\n"
        if cmd[1:6] == ("-t", "-e", "no", "-f", "NAME,DEVICE"):
            return 0, "\n".join("%s:%s" % (n, d) for d, n in self.up.items())
        if cmd[1:5] == ("-t", "-e", "no", "-f") and cmd[-2:] == ("connection", "show"):
            first = wa.ID if cmd[5].startswith("NAME") else None
            return 0, "\n".join("%s:%s" % (p[first] if first else u, p["type"]) for u, p in self.profiles.items())
        if cmd[1:5] == ("-t", "-e", "no", "-f"):
            p = self.find(cmd[-1])
            if p is None:
                return 10, "Error: %s - no such connection profile." % cmd[-1]
            return 0, "\n".join("%s:%s" % (f, p.get(f, "")) for f in cmd[5].split(","))
        self.changes.append(cmd[1:])
        if cmd[1:3] == ("connection", "modify"):
            p = self.find(cmd[3])
            if p is None or "modify" in self.refuse or ("modify", p[wa.ID]) in self.refuse:
                return 1, "Error: Failed to modify connection: no"
            p.update(zip(cmd[4::2], cmd[5::2]))
            return 0, ""
        if cmd[1] == "-w" and cmd[3:5] == ("connection", "up"):
            p, radio = self.find(cmd[5]), cmd[7]
            perm = (self.links.get(radio, {}).get("permaddr") or self.links.get(radio, {}).get("address") or "").upper()
            if p is None or radio not in self.links or (p[wa.ID], radio) in self.refuse:
                return 4, "Error: Connection activation failed."
            if (p.get(wa.ADDRESS) and p[wa.ADDRESS].upper() != perm) or p.get(wa.IFNAME) not in ("", None, radio):
                return 4, "Error: device '%s' not compatible with connection '%s'." % (radio, p[wa.ID])
            self.up = {d: n for d, n in self.up.items() if n != p[wa.ID]}      # one place at a time
            self.up[radio] = p[wa.ID]
            return 0, "Connection successfully activated"
        if cmd[1:3] == ("connection", "down"):
            p = self.find(cmd[3])
            was = [d for d, n in self.up.items() if p and n == p[wa.ID] and ("down", n) not in self.refuse]
            for d in was:
                del self.up[d]
            return (0, "Connection '%s' successfully deactivated" % cmd[3]) if was else (10, "Error: not active")
        raise AssertionError("not expected: %r" % (cmd,))


class TestRadios(unittest.TestCase):
    def setUp(self):
        self.sys = Sys()
        self.addCleanup(self.sys.tmp.cleanup)

    def test_which_is_which(self):
        self.assertEqual(wa.radios(self.sys.net), ([], []))
        self.sys.other("eth0")
        self.sys.other("lo")
        self.sys.radio("wlan0", 3, "sdio")
        self.assertEqual(wa.radios(self.sys.net), (["wlan0"], []))
        self.sys.radio("wlan1", 5, "usb")
        self.assertEqual(wa.radios(self.sys.net), (["wlan0"], ["wlan1"]))
        self.sys.gone("wlan1")
        self.assertEqual(wa.radios(self.sys.net), (["wlan0"], []))

    def test_by_what_they_are_on_not_by_name(self):
        self.sys.radio("wlan0", 6, "usb")                   # the names swapped at this boot
        self.sys.radio("wlan1", 3, "sdio")
        self.assertEqual(wa.radios(self.sys.net), (["wlan1"], ["wlan0"]))

    def test_the_first_made_first(self):
        self.sys.radio("uap0", 9, "sdio")                   # a second interface on the Pi's own radio, made later
        self.sys.radio("wlan0", 3, "sdio")
        self.sys.radio("wlan2", 8, "usb", mark="wireless")  # an older driver's mark
        self.sys.radio("wlan1", 5, "usb")
        self.assertEqual(wa.radios(self.sys.net), (["wlan0", "uap0"], ["wlan1", "wlan2"]))

    def test_no_such_folder(self):
        self.assertEqual(wa.radios(os.path.join(self.sys.net, "none")), ([], []))


class TestAddress(unittest.TestCase):
    def ip(self, out, code=0):
        return lambda *cmd, timeout=10: (code, out)

    def test_the_real_one(self):
        both = '[{"ifname":"wlan0","address":"7a:01:02:03:04:05","permaddr":"2c:cf:67:0a:0b:0c"}]'
        self.assertEqual(wa.address("wlan0", self.ip(both)), OWN_MAC)                # behind a made-up one
        self.assertEqual(wa.address("wlan0", self.ip('[{"address":"2c:cf:67:0a:0b:0c"}]')), OWN_MAC)

    def test_not_told(self):
        for out, code in (('[{"address":"7a:01:02:03:04:05"}]', 0),         # a made-up one alone
                          ('[{"address":"2c:cf:67:0a:0b"}]', 0), ("[]", 0), ("{}", 0), ("[7]", 0),
                          ("Device does not exist", 1), ("not json", 0), ("", 0)):
            with self.subTest(out=out):
                self.assertIsNone(wa.address("wlan0", self.ip(out, code)))


# iw dev wlan1 link, joined to a Wi-Fi 6 router on 5 GHz: as iw 6 prints it (an older one: "freq: 5180")
LINK = """Connected to 9c:53:22:aa:bb:cc (on wlan1)
\tSSID: Home: WiFi
\tfreq: 5180.0
\tRX: 81290912 bytes (65301 packets)
\tTX: 3892312 bytes (30111 packets)
\tsignal: -48 dBm
\trx bitrate: 1201.0 MBit/s 80MHz HE-MCS 11 HE-NSS 2 HE-GI 0 HE-DCM 0
\ttx bitrate: 1080.9 MBit/s 80MHz HE-MCS 10 HE-NSS 2 HE-GI 0 HE-DCM 0
\tbss flags: short-slot-time
\tdtim period: 3
\tbeacon int: 100"""
TX = "1080.9 MBit/s 80MHz HE-MCS 10 HE-NSS 2 HE-GI 0 HE-DCM 0"


class TestLink(unittest.TestCase):
    """What a radio is joined to and how fast, as iw tells it"""

    def link(self, out, code=0):
        asked = []

        def run(*cmd, **kw):
            asked.append(cmd)
            return code, out
        got = wa.link("wlan1", run)
        self.assertEqual(asked, [("iw", "dev", "wlan1", "link")])
        return got

    def test_wifi_6_on_5_ghz(self):
        self.assertEqual(self.link(LINK), {"ssid": "Home: WiFi", "mhz": 5180, "band": "5 GHz", "signal": -48,
                                           "rate": 1080.9, "wide": 80, "wifi": 6})      # the rate it sends at

    def test_each_way_iw_words_a_rate(self):
        for how, want in (("866.7 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 2", (866.7, 80, 5)),
                          ("144.4 MBit/s MCS 15 short GI", (144.4, 20, 4)),
                          ("300.0 MBit/s MCS 15 40MHz short GI", (300.0, 40, 4)),
                          ("286.7 MBit/s HE-MCS 11 HE-NSS 2 HE-GI 0 HE-DCM 0", (286.7, 20, 6)),     # 20 MHz: unsaid
                          ("2401.9 MBit/s 160MHz HE-MCS 11 HE-NSS 2 HE-GI 0 HE-DCM 0", (2401.9, 160, 6)),
                          ("1733.3 MBit/s VHT-MCS 9 80P80MHz short GI VHT-NSS 2", (1733.3, 160, 5)),
                          ("2882.4 MBit/s 160MHz EHT-MCS 13 EHT-NSS 2 EHT-GI 0", (2882.4, 160, 7)),
                          ("54.0 MBit/s", (54.0, 20, None)), ("11 MBit/s", (11.0, 20, None))):
            with self.subTest(how=how):
                got = self.link(LINK.replace(TX, how))
                self.assertEqual((got["rate"], got["wide"], got["wifi"]), want)

    def test_the_band(self):
        for mhz, band in (("2412", "2.4 GHz"), ("2437.0", "2.4 GHz"), ("2484", "2.4 GHz"), ("5180", "5 GHz"),
                          ("5825.0", "5 GHz"), ("5955", "6 GHz"), ("7115", "6 GHz")):
            with self.subTest(mhz=mhz):
                got = self.link(LINK.replace("freq: 5180.0", "freq: " + mhz))
                self.assertEqual((got["mhz"], got["band"]), (int(float(mhz)), band))
        self.assertNotIn("band", self.link(LINK.replace("freq: 5180.0", "freq: 920")))      # none of ours

    def test_what_iw_leaves_out(self):
        got = self.link(LINK.replace("tx bitrate: " + TX, "tx bitrate: (unknown)"))
        self.assertEqual((got["rate"], got["wide"], got["wifi"]), (1201.0, 80, 6))      # what it receives at, then
        just = self.link("Connected to 9c:53:22:aa:bb:cc (on wlan1)\n\tSSID: Home\n\tfreq: 5180\n")
        self.assertEqual(just, {"ssid": "Home", "mhz": 5180, "band": "5 GHz"})          # joined this moment: no rates
        self.assertEqual(self.link("Connected to 9c:53:22:aa:bb:cc (on wlan1)\n\tSSID: \n"), {})

    def test_not_joined_and_not_told(self):
        self.assertEqual(self.link("Not connected."), {})
        self.assertEqual(self.link(""), {})
        self.assertIsNone(self.link("command failed: No such device (-19)", 237))
        self.assertIsNone(self.link("[Errno 2] No such file or directory: 'iw'", 1))    # a Pi with no iw


class TestWatch(unittest.TestCase):
    def setUp(self):
        self.sys = Sys()
        self.addCleanup(self.sys.tmp.cleanup)
        self.sys.other("eth0")
        self.sys.radio("wlan0", 3, "sdio", mac=OWN_MAC)
        self.said, self.now = [], [0.0]

    def watch(self, nm):
        return wa.Watch(nm, sys_net=self.sys.net, say=lambda *a: self.said.append(" ".join(str(x) for x in a)),
                        clock=lambda: self.now[0])

    def plug(self, nm, name="wlan1"):
        self.sys.radio(name, 5, "usb")
        nm.links.setdefault(name, {"address": "1c:61:b4:aa:bb:cc"})

    def pull(self, nm, name="wlan1"):
        self.sys.gone(name)
        nm.up.pop(name, None)                               # what was on it goes with it

    def test_never_an_adapter(self):
        """Nothing is changed, and for the first half minute NetworkManager isn't even asked"""
        nm = Nm()
        w = self.watch(nm)
        for _ in range(wa.GONE_AFTER - 1):
            self.assertIsNone(w.look())
        self.assertEqual(nm.asked, 0)
        self.assertEqual(w.look(), "alone")
        for _ in range(20):
            self.assertIsNone(w.look())
        self.assertEqual(nm.changes, [])
        self.assertEqual(nm.profiles["uuid-home"][wa.IFNAME], "wlan0")      # still kept to its radio: not ours to free
        self.assertEqual(self.said, [])

    def test_plugged_in_at_home(self):
        nm = Nm()
        w = self.watch(nm)
        self.assertIsNone(w.look())
        self.plug(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.changes, [
            ("connection", "modify", "uuid-home", wa.IFNAME, "", wa.ADDRESS, ""),
            ("connection", "modify", HOT, wa.ADDRESS, OWN_MAC, wa.IFNAME, "", wa.AUTO, "yes", wa.PRIO, "100"),
            ("-w", "45", "connection", "up", HOT, "ifname", "wlan0"),
            ("-w", "45", "connection", "up", HOME, "ifname", "wlan1")])
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})
        self.assertEqual(w.done, "both")
        self.assertIn("wlan1", self.said[-1])
        for _ in range(10):                                 # once: not at every look
            self.assertIsNone(w.look())
        self.assertEqual(len(nm.changes), 4)

    def test_taken_out(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        del nm.changes[:]
        self.pull(nm)
        for _ in range(wa.GONE_AFTER - 1):
            self.assertIsNone(w.look())
        self.assertEqual(nm.changes, [])                    # not yet
        self.assertEqual(w.look(), "alone")
        self.assertEqual(nm.changes, [
            ("connection", "modify", HOT, wa.ADDRESS, "", wa.IFNAME, "", wa.AUTO, "no", wa.PRIO, "-10"),
            ("connection", "down", HOT)])
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO, wa.IFNAME, wa.ADDRESS), ("no", "-10", "", ""))  # as install.sh's
        self.assertNotIn("wlan0", nm.up)                    # free: NetworkManager joins the home network on it
        self.assertEqual(nm.profiles["uuid-home"][wa.IFNAME], "")
        self.assertEqual(w.done, "alone")
        self.plug(nm)                                       # and in again
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.up["wlan0"], HOT)

    def test_knocked_for_a_moment(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        del nm.changes[:]
        self.pull(nm)
        for _ in range(wa.GONE_AFTER - 1):
            w.look()
        self.plug(nm)
        nm.up["wlan1"] = HOME                               # NetworkManager joins it again by itself
        for _ in range(10):
            self.assertIsNone(w.look())
        self.assertEqual(nm.changes, [])
        self.assertEqual(w.done, "both")

    def test_on_ethernet_with_no_home_network(self):
        """The hotspot is up on the Pi's own Wi-Fi already: tied to it, nothing started or stopped, either way"""
        nm = Nm(home=False, hotspot_up=True)
        w = self.watch(nm)
        self.plug(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.changes, [
            ("connection", "modify", HOT, wa.ADDRESS, OWN_MAC, wa.IFNAME, "", wa.AUTO, "yes", wa.PRIO, "100")])
        self.pull(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual(nm.changes[1:], [
            ("connection", "modify", HOT, wa.ADDRESS, "", wa.IFNAME, "", wa.AUTO, "yes", wa.PRIO, "-10")])
        self.assertEqual(nm.up["wlan0"], HOT)

    def test_there_from_boot(self):
        """NetworkManager started both by itself, as the profiles say: nothing left to do"""
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        del nm.changes[:]
        again = self.watch(nm)                              # the panel after a restart of the Pi
        self.assertEqual(again.look(), "both")
        self.assertEqual(nm.changes, [])

    def test_pulled_while_the_pi_was_off(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        self.pull(nm)
        del nm.changes[:]
        again = self.watch(nm)                              # boot: the hotspot came up by itself, no adapter
        for _ in range(wa.GONE_AFTER - 1):
            self.assertIsNone(again.look())
        self.assertEqual(again.look(), "alone")
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO, wa.ADDRESS), ("no", "-10", ""))
        self.assertNotIn("wlan0", nm.up)

    def test_after_an_update(self):
        """install.sh made the hotspot's profile anew, not started: the panel, started again, gives it its place"""
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        nm.find(HOT).update({wa.AUTO: "no", wa.PRIO: "-10", wa.ADDRESS: "", wa.IFNAME: ""})
        del nm.up["wlan0"]
        del nm.changes[:]
        self.assertEqual(self.watch(nm).look(), "both")
        self.assertEqual(nm.changes, [
            ("connection", "modify", HOT, wa.ADDRESS, OWN_MAC, wa.IFNAME, "", wa.AUTO, "yes", wa.PRIO, "100"),
            ("-w", "45", "connection", "up", HOT, "ifname", "wlan0")])
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})

    def test_an_adapter_that_cannot_join(self):
        nm = Nm()
        nm.refuse.add((HOME, "wlan1"))
        w = self.watch(nm)
        self.plug(nm)
        self.assertEqual(w.look(), "left")
        self.assertEqual(nm.up["wlan0"], HOME)              # back where it was
        self.assertNotIn(HOT, nm.up.values())
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO, wa.IFNAME, wa.ADDRESS), ("no", "-10", "", ""))
        self.assertIn(HOME, w.why)
        self.assertIn("plug it in again", self.said[-1])
        n = len(nm.changes)
        self.now[0] += 3600
        for _ in range(10):                                 # and left alone: no hourly drop-outs
            self.assertIsNone(w.look())
        self.assertEqual(len(nm.changes), n)
        self.pull(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual((w.done, w.why, len(nm.changes)), ("alone", None, n))
        nm.refuse.clear()
        self.plug(nm)                                       # plugged in again: tried once more
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})

    def test_a_hotspot_that_does_not_start(self):
        nm = Nm()
        nm.refuse.add((HOT, "wlan0"))
        w = self.watch(nm)
        self.plug(nm)
        self.assertIs(w.look(), False)
        self.assertEqual(nm.up["wlan0"], HOME)              # still on the home network
        n = len(nm.changes)
        self.assertIsNone(w.look())                         # not at every look
        self.assertEqual(len(nm.changes), n)
        self.now[0] += wa.RETRY_S[0]
        self.assertIs(w.look(), False)                      # then again, and less often
        self.now[0] += wa.RETRY_S[0]
        self.assertIsNone(w.look())
        self.now[0] += wa.RETRY_S[1]
        nm.refuse.clear()
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})

    def test_given_up_half_way_then_taken_out(self):
        """The profile was changed and the hotspot didn't start: taking the adapter out still puts it back"""
        nm = Nm()
        nm.refuse.add((HOT, "wlan0"))
        w = self.watch(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual(w.done, "alone")
        self.plug(nm)
        self.assertIs(w.look(), False)
        self.assertEqual(nm.hot(wa.PRIO), ("100",))
        self.pull(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO, wa.IFNAME, wa.ADDRESS), ("no", "-10", "", ""))
        self.assertEqual(w.done, "alone")

    def test_tied_by_name_when_the_address_is_not_told(self):
        nm = Nm()
        nm.links["wlan0"] = {"address": "7a:01:02:03:04:05"}            # made up, and ip says no other
        w = self.watch(nm)
        self.plug(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO, wa.IFNAME, wa.ADDRESS), ("yes", "100", "wlan0", ""))
        del nm.changes[:]
        self.assertEqual(self.watch(nm).look(), "both")     # and found right at the next start
        self.assertEqual(nm.changes, [])

    def test_tied_by_name_when_the_address_does_not_take(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        real = nm.__call__

        def other_address(*cmd, timeout=10):                # ip and NetworkManager disagree about the radio's own
            if cmd[0] == "ip":
                return 0, '[{"address":"2c:cf:67:99:99:99"}]'
            return real(*cmd, timeout=timeout)
        w.run = other_address
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.hot(wa.IFNAME, wa.ADDRESS), ("wlan0", ""))
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})

    def test_networkmanager_not_answering(self):
        nm = Nm()
        nm.answering = False
        w = self.watch(nm)
        self.plug(nm)
        self.assertIs(w.look(), False)
        nm.answering = True
        self.assertIsNone(w.look())
        self.now[0] += wa.RETRY_S[0]
        self.assertEqual(w.look(), "both")

    def test_a_network_that_will_not_be_freed(self):
        nm = Nm()
        nm.refuse.add(("modify", HOME))
        w = self.watch(nm)
        self.plug(nm)
        self.assertIs(w.look(), False)                      # the adapter couldn't use it: nothing else is touched
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO), ("no", "-10"))
        self.assertEqual(nm.up["wlan0"], HOME)

    def test_no_wifi_of_its_own(self):
        """A Pi 2, whose USB adapter is all the Wi-Fi it has: the kit's way, nothing here"""
        self.sys.gone("wlan0")
        nm = Nm(home=False)
        w = self.watch(nm)
        self.plug(nm, "wlan0")
        for _ in range(10):
            self.assertIsNone(w.look())
        self.assertEqual((nm.asked, nm.changes), (0, []))

    def test_the_hotspot_on_the_adapter(self):
        """Started by hand with the adapter in, it went to the free radio: moved to the Pi's own"""
        nm = Nm()
        self.plug(nm)
        nm.up["wlan1"] = HOT
        w = self.watch(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": HOME})

    def test_the_adapter_on_a_network_of_its_own(self):
        nm = Nm()
        nm.profiles["uuid-other"] = {wa.ID: "Other", "type": "802-11-wireless", wa.AUTO: "yes", wa.PRIO: "0",
                                     wa.IFNAME: "wlan1", wa.ADDRESS: "", wa.MODE: "infrastructure"}
        self.plug(nm)
        nm.up["wlan1"] = "Other"
        w = self.watch(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT, "wlan1": "Other"})    # left on it
        self.assertEqual(nm.profiles["uuid-other"][wa.IFNAME], "")

    def test_a_network_joined_with_the_adapter(self):
        """Kept to the adapter by the way it was joined: freed as the adapter goes, so the Pi's own Wi-Fi can have it"""
        nm = Nm(home=False, hotspot_up=True)
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        nm.profiles["uuid-home"] = {wa.ID: HOME, "type": "802-11-wireless", wa.AUTO: "yes", wa.PRIO: "0",
                                    wa.IFNAME: "wlan1", wa.ADDRESS: "", wa.MODE: "infrastructure"}
        nm.up["wlan1"] = HOME
        self.pull(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual(nm.profiles["uuid-home"][wa.IFNAME], "")
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO), ("no", "-10"))       # there is a home network now
        self.assertNotIn("wlan0", nm.up)

    def picked(self, nm, name=NAME):
        """TropoPi picked under the adapter's name in the desktop's Wi-Fi menu, and its password typed"""
        nm.profiles["uuid-own"] = {wa.ID: name, "type": "802-11-wireless", wa.AUTO: "yes", wa.PRIO: "0",
                                   wa.IFNAME: "wlan1", wa.ADDRESS: "", wa.MODE: "infrastructure", wa.SSID: NAME}
        nm.up["wlan1"] = name

    def test_joined_to_the_pis_own_hotspot(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        del nm.changes[:]
        self.assertIsNone(w.look())
        self.assertEqual((nm.changes, w.own), ([], False))                  # on the home network: left on it
        self.picked(nm)
        self.assertIsNone(w.look())
        self.assertEqual(nm.changes, [("connection", "modify", "uuid-own", wa.AUTO, "no"),
                                      ("connection", "down", "uuid-own")])
        self.assertEqual(nm.up, {"eth0": "Wired connection 1", "wlan0": HOT})       # the hotspot itself stays
        self.assertIs(w.own, True)
        self.assertIn("joined to the Pi's own hotspot", self.said[-1])
        said = len(self.said)
        for _ in range(5):
            self.assertIsNone(w.look())                                     # on nothing since: nothing more to do
        self.assertEqual((len(nm.changes), len(self.said), w.own), (2, said, True))
        nm.up["wlan1"] = HOME                                               # NetworkManager joins the home network
        w.look()
        self.assertIs(w.own, False)

    def test_it_would_not_leave_the_pis_own_hotspot(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        self.picked(nm)
        nm.refuse.add(("down", NAME))
        w.look()
        self.assertIs(w.own, False)
        self.assertIn("wouldn't leave it", self.said[-1])
        nm.refuse.clear()                                                   # tried again at the next look
        w.look()
        self.assertIs(w.own, True)
        self.assertNotIn("wlan1", nm.up)
        self.pull(nm)                                                       # taken out: nothing to say of it any more
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertIs(w.own, False)

    def test_another_tropo_pis_hotspot(self):
        """The kit's, of the same name: the access point isn't this Pi, so the adapter may stay on it"""
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        del nm.changes[:]
        nm.air[NAME] = "b8:27:eb:01:02:03"
        self.picked(nm)
        w.look()
        self.assertEqual((nm.changes, nm.up["wlan1"], w.own), ([], NAME, False))

    def test_whose_access_point_cannot_be_told(self):
        nm = Nm()
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        self.picked(nm)
        del nm.changes[:]
        os.remove(os.path.join(self.sys.net, "wlan0", "address"))
        w.look()
        self.assertEqual((nm.changes, nm.up["wlan1"]), ([], NAME))          # left alone

    def test_its_own_name_is_no_home_network(self):
        """An Ethernet Pi whose adapter was once joined to the hotspot by mistake: the adapter out, the hotspot stays"""
        nm = Nm(home=False, hotspot_up=True)
        self.assertEqual(wa.home_network(nm), "")
        w = self.watch(nm)
        self.plug(nm)
        w.look()
        self.picked(nm)
        w.look()
        self.assertEqual(wa.home_network(nm), "")
        self.pull(nm)
        for _ in range(wa.GONE_AFTER):
            w.look()
        self.assertEqual(w.done, "alone")
        self.assertEqual(nm.hot(wa.AUTO, wa.PRIO), ("yes", "-10"))          # and starts by itself at every boot
        self.assertEqual(nm.up["wlan0"], HOT)
        nm.profiles["uuid-home"] = {wa.ID: "Orbi", "type": "802-11-wireless", wa.AUTO: "yes", wa.PRIO: "0",
                                    wa.IFNAME: "", wa.ADDRESS: "", wa.MODE: "infrastructure", wa.SSID: HOME}
        self.assertEqual(wa.home_network(nm), "Orbi")                       # by the name of its profile
        nm.answering = False
        self.assertIsNone(wa.home_network(nm))

    def test_other_hotspots_and_ethernet_left_alone(self):
        nm = Nm()
        nm.profiles["uuid-ap"] = {wa.ID: "My hotspot", "type": "802-11-wireless", wa.AUTO: "no", wa.PRIO: "0",
                                  wa.IFNAME: "wlan0", wa.ADDRESS: "", wa.MODE: "ap"}
        w = self.watch(nm)
        self.plug(nm)
        self.assertEqual(w.look(), "both")
        self.assertEqual(nm.profiles["uuid-ap"][wa.IFNAME], "wlan0")
        self.assertEqual(nm.profiles["uuid-eth"][wa.IFNAME], "eth0")

    def test_a_look_that_goes_wrong_is_not_the_last(self):
        calls = []

        class Stop(BaseException):
            pass

        def look():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("a look gone wrong")
            raise Stop()
        w = self.watch(Nm())
        w.look = look
        with mock.patch.object(wa.time, "sleep", lambda s: None):
            self.assertRaises(Stop, w._loop)
        self.assertEqual(len(calls), 2)
        self.assertIn("a look gone wrong", self.said[0])


class TestPanel(unittest.TestCase):
    def status(self, done, why=None):
        with mock.patch.object(tropo_pi.WIFI, "done", done), mock.patch.object(tropo_pi.WIFI, "why", why), \
                mock.patch.object(tropo_pi, "pi_slow", lambda: {}):
            return tropo_pi.pi_status()

    def test_the_pi_page(self):
        for done in (None, "alone"):
            st = self.status(done)
            self.assertIs(st["wifi_adapter"], False)
            self.assertNotIn("wifi_adapter_error", st)
        self.assertIs(self.status("both")["wifi_adapter"], True)
        st = self.status("left", "The USB Wi-Fi adapter couldn't join \"Home\"")
        self.assertIs(st["wifi_adapter"], False)
        self.assertIn("couldn't join \"Home\", so the Pi's own Wi-Fi stays on it", st["wifi_adapter_error"])

    def test_what_the_adapter_is_on(self):
        """The Pi page's line: asked of iw for the adapter (not the Pi's own Wi-Fi), and only with one in"""
        sysnet, asked = Sys(), []
        self.addCleanup(sysnet.tmp.cleanup)
        sysnet.radio("wlan0", 3, "sdio")
        sysnet.radio("wlan1", 5, "usb")

        def run(*cmd, **kw):
            asked.append(cmd)
            return (0, LINK) if cmd[0] == "iw" else (0, "")
        with mock.patch.object(tropo_pi.WIFI, "sys_net", sysnet.net), mock.patch.object(tropo_pi, "run", run):
            for done in (None, "alone", "left"):
                with mock.patch.object(tropo_pi.WIFI, "done", done):
                    self.assertIsNone(tropo_pi.adapter_link())
            self.assertEqual(asked, [])
            with mock.patch.object(tropo_pi.WIFI, "done", "both"):
                self.assertEqual(tropo_pi.adapter_link()["band"], "5 GHz")
                self.assertEqual(asked, [("iw", "dev", "wlan1", "link")])
                tropo_pi._slow["v"] = None
                self.addCleanup(tropo_pi._slow.update, v=None)
                st = tropo_pi.pi_status()                               # and it reaches the page
                self.assertIs(st["wifi_adapter"], True)
                self.assertEqual(st["wifi_adapter_link"], {"ssid": "Home: WiFi", "mhz": 5180, "band": "5 GHz",
                                                           "signal": -48, "rate": 1080.9, "wide": 80, "wifi": 6})
                sysnet.gone("wlan1")                                    # pulled this moment
                self.assertIsNone(tropo_pi.adapter_link())

    def test_an_adapter_on_no_network(self):
        """Whether it has a network to look for, or needs one joined: the Pi page says how, then"""
        sysnet = Sys()
        self.addCleanup(sysnet.tmp.cleanup)
        sysnet.radio("wlan0", 3, "sdio")
        sysnet.radio("wlan1", 5, "usb")
        for nm, want in ((Nm(), {"home": True}), (Nm(home=False), {"home": False})):
            nm.up.pop("wlan0", None)
            with mock.patch.object(tropo_pi.WIFI, "sys_net", sysnet.net), mock.patch.object(tropo_pi, "run", nm), \
                    mock.patch.object(tropo_pi.WIFI, "done", "both"):
                self.assertEqual(tropo_pi.adapter_link(), want)
                nm.answering = False
                self.assertEqual(tropo_pi.adapter_link(), {})               # not told

    def test_taken_off_the_pis_own_hotspot(self):
        self.assertNotIn("wifi_adapter_own", self.status("both"))
        with mock.patch.object(tropo_pi.WIFI, "own", True):
            self.assertIs(self.status("both")["wifi_adapter_own"], True)
            self.assertNotIn("wifi_adapter_own", self.status("alone"))

    def test_only_on_the_shack_pi(self):
        with mock.patch.object(tropo_pi.pi_update, "options", lambda: ["--name", "shack", "--desktop"]):
            self.assertTrue(tropo_pi.shack_pi())
        with mock.patch.object(tropo_pi.pi_update, "options", lambda: ["--name", "tropo"]):
            self.assertFalse(tropo_pi.shack_pi())                # the kit: its hotspot is all its Wi-Fi does
        with open(tropo_pi.__file__, encoding="utf-8") as f:
            self.assertIn("    if shack_pi():\n        WIFI.start()\n", f.read())

    def test_it_runs_the_panels_commands(self):
        self.assertIs(tropo_pi.WIFI.run, tropo_pi.run)
        self.assertEqual(tropo_pi.HOTSPOT, wa.HOTSPOT)


if __name__ == "__main__":
    unittest.main()
