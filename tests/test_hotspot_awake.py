#!/usr/bin/env python3
# test_hotspot_awake.py - a quiet phone kept on the hotspot (pi/hotspot_awake.py): which radios are a hotspot and which
# phones have gone quiet, as iw tells it; which IP address a phone has, from the hotspot's own list and from what the Pi
# has seen; the question (ARP) byte for byte; a look asking the quiet phones and no others, with as few commands as it
# takes; and the panel looking for as long as it runs, on every Pi, through a look that goes wrong. iw, ip and the air
# are stand-ins here.
#
#   python3 -m unittest discover -s tests

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import hotspot_awake as ha  # noqa: E402
import tropo_pi  # noqa: E402

# A Pi 5 with a USB Wi-Fi adapter, as iw 6 prints it
DEV = """phy#1
\tInterface wlan1
\t\tifindex 5
\t\twdev 0x100000001
\t\taddr 1c:61:b4:aa:bb:cc
\t\tssid Home WiFi
\t\ttype managed
\t\tchannel 149 (5745 MHz), width: 80 MHz, center1: 5775 MHz
phy#0
\tUnnamed/non-netdev interface
\t\twdev 0x2
\t\taddr 2e:cf:67:0a:0b:0c
\t\ttype P2P-device
\tInterface wlan0
\t\tifindex 3
\t\twdev 0x1
\t\taddr 2c:cf:67:0a:0b:0c
\t\tssid TropoPi
\t\ttype AP
\t\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz
"""
PI, PHONE, PAD, DECK = "2c:cf:67:0a:0b:0c", "3a:11:22:33:44:55", "5e:66:77:88:99:aa", "48:ca:43:00:00:01"


def dump(**idle):
    """iw's list of who is on the hotspot, and for how many seconds each has said nothing"""
    who = {"phone": PHONE, "pad": PAD, "deck": DECK}
    return "".join("Station %s (on wlan0)\n\tinactive time:\t%d ms\n\trx bytes:\t81290\n\trx packets:\t653\n"
                   "\tsignal:  \t-48 dBm\n\tauthorized:\tyes\n\tconnected time:\t900 seconds\n" % (who[k], s * 1000)
                   for k, s in idle.items())


class Air:
    """iw and ip as hotspot_awake.py asks them, the Pi's own radio, the hotspot's list of addresses, and what went
    out on the air (sent)"""

    def __init__(self, test, stations="", neigh="", leases="", dev=DEV):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.net = os.path.join(self.tmp.name, "net")
        os.makedirs(os.path.join(self.net, "wlan0"))
        self.own(PI)
        self.leases = os.path.join(self.tmp.name, "dnsmasq-%s.leases")
        if leases:
            with open(self.leases % "wlan0", "w") as f:
                f.write(leases)
        self.dev, self.stations, self.neigh = dev, stations, neigh
        self.calls, self.sent = [], []

    def own(self, mac):
        with open(os.path.join(self.net, "wlan0", "address"), "w") as f:
            f.write(mac + "\n")

    def run(self, *cmd, timeout=10):
        self.calls.append(cmd)
        out = {("iw", "dev"): self.dev, ("iw", "dev", "wlan0", "station", "dump"): self.stations,
               ("ip", "-4", "neigh", "show", "dev", "wlan0"): self.neigh}[cmd]
        return (1, "[Errno 2] No such file or directory: '%s'" % cmd[0]) if out is None else (0, out)

    def look(self):
        return ha.look("10.42.0.1", self.run, self.net, self.leases, lambda *sent: self.sent.append(sent))

    def asked(self):
        """Who was asked for what: [(Wi-Fi address, IP address)]"""
        return [(f[:6].hex(":"), ".".join(str(b) for b in f[38:42])) for _, frames in self.sent for f in frames]


LEASES = "1798262495 %s 10.42.0.57 iPhone 01:%s\n1798262901 %s 10.42.0.99 * *\n" % (PHONE, PHONE, PAD)
NEIGH = ("10.42.0.57 lladdr %s STALE\n10.42.0.200 lladdr %s REACHABLE\n10.42.0.31 FAILED\n"
         "10.42.0.32 INCOMPLETE" % (PHONE, DECK))


class TestAsking(unittest.TestCase):
    def test_which_radio_is_the_hotspot(self):
        air = Air(self)
        self.assertEqual(ha.hotspots(air.run), ["wlan0"])
        air.dev = DEV.replace("type AP", "type managed")
        self.assertEqual(ha.hotspots(air.run), [])
        air.dev = DEV.replace("type AP", "type managed").replace("type P2P-device", "type AP")
        self.assertEqual(ha.hotspots(air.run), [])              # one with no name, and wlan1 isn't it
        air.dev = None                                          # no iw
        self.assertEqual(ha.hotspots(air.run), [])

    def test_who_is_quiet(self):
        air = Air(self, dump(phone=0, pad=59, deck=60))
        self.assertEqual(ha.quiet("wlan0", air.run), [DECK])
        air.stations = dump(phone=299, pad=3, deck=100)
        self.assertEqual(ha.quiet("wlan0", air.run), [PHONE, DECK])
        self.assertEqual(ha.quiet("wlan0", air.run, 200), [PHONE])
        for nobody in ("", None, "Station " + PHONE + " (on wlan0)\n\trx bytes:\t5\n"):
            air.stations = nobody
            self.assertEqual(ha.quiet("wlan0", air.run), [])
        self.assertLess(ha.ASK_AFTER_S + 10 * ha.LOOK_S, 300)   # asked many times over before its five minutes are up

    def test_whose_address(self):
        air = Air(self, leases=LEASES, neigh=NEIGH)
        self.assertEqual(ha.addresses("wlan0", air.run, air.leases),
                         {PHONE: {"10.42.0.57"}, PAD: {"10.42.0.99"}, DECK: {"10.42.0.200"}})
        air = Air(self, neigh=NEIGH.replace(DECK, PHONE.upper()))        # no list; and one phone with two addresses
        self.assertEqual(ha.addresses("wlan0", air.run, air.leases), {PHONE: {"10.42.0.57", "10.42.0.200"}})
        air = Air(self, leases="duid 00:01\n\n" + LEASES, neigh=None)    # no ip; lines of another kind in the list
        self.assertEqual(set(ha.addresses("wlan0", air.run, air.leases)), {PHONE, PAD})

    def test_the_question(self):
        self.assertEqual(ha.question(PHONE, "10.42.0.57", PI, "10.42.0.1").hex(" "),
                         "3a 11 22 33 44 55 2c cf 67 0a 0b 0c 08 06 "        # to the phone alone, from the Pi: ARP
                         "00 01 08 00 06 04 00 01 "                          # a question about an IP address
                         "2c cf 67 0a 0b 0c 0a 2a 00 01 "                    # from the Pi, 10.42.0.1
                         "00 00 00 00 00 00 0a 2a 00 39")                    # who has 10.42.0.57?

    def test_a_look(self):
        air = Air(self, dump(phone=61, pad=2, deck=240), NEIGH, LEASES)
        self.assertEqual(air.look(), 2)
        self.assertEqual(air.asked(), [(PHONE, "10.42.0.57"), (DECK, "10.42.0.200")])    # and not the one that is busy
        self.assertEqual([dev for dev, _ in air.sent], ["wlan0"])
        air.stations = dump(phone=71, pad=12)
        self.assertEqual(air.look(), 1)                         # again, until it says something
        self.assertEqual(air.asked()[2:], [(PHONE, "10.42.0.57")])

    def test_as_few_commands_as_it_takes(self):
        air = Air(self, dump(phone=5, pad=30), NEIGH, LEASES)
        self.assertEqual((air.look(), len(air.calls)), (0, 2))  # nobody quiet: whose address isn't even looked up
        air.dev, air.calls = "phy#0\n\tInterface wlan0\n\t\ttype managed\n", []
        self.assertEqual((air.look(), len(air.calls)), (0, 1))  # no hotspot up
        self.assertEqual(air.sent, [])

    def test_what_cannot_be_asked(self):
        air = Air(self, dump(phone=100))                        # nobody knows its IP address
        self.assertEqual((air.look(), air.sent), (0, []))
        air = Air(self, dump(phone=100), NEIGH, LEASES)
        air.own("")                                             # nor the radio's own address
        self.assertEqual((air.look(), air.sent), (0, []))


class TestPanel(unittest.TestCase):
    def test_for_as_long_as_the_panel_runs(self):
        with open(tropo_pi.__file__, encoding="utf-8") as f:
            self.assertIn("\n    threading.Thread(target=awake_loop, daemon=True).start()\n", f.read())  # on every Pi
        looks = []

        class Stop(BaseException):
            pass

        def look(own_ip, run, sys_net):
            looks.append((own_ip, run, sys_net))
            if len(looks) in (2, 3, 5):
                raise OSError(100, "Network is down")
            if len(looks) == 6:
                raise Stop()
        said, waits = io.StringIO(), []
        with mock.patch.object(ha, "look", look), mock.patch.object(tropo_pi.time, "sleep", waits.append), \
                redirect_stdout(said):
            self.assertRaises(Stop, tropo_pi.awake_loop)
        self.assertEqual(looks, [("10.42.0.1", tropo_pi.run, tropo_pi.WIFI.sys_net)] * 6)
        self.assertEqual(waits, [ha.LOOK_S] * 5)
        self.assertEqual(said.getvalue().count("Network is down"), 2)       # once for the second and third, once anew


if __name__ == "__main__":
    unittest.main()
