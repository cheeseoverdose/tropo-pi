#!/usr/bin/env python3
# test_tramper_usb.py - tramper-usb (pi/tramper-usb.sh), which names the DM-32UV's cable and sound card on a Pi with
# other radios on USB: a cable and a card named outright, each kept when the other is set, none, and the kit's way
# again; the cable found by unplugging and plugging it in (by-path for an adapter without a serial number of its own,
# by-id for one with, a second radio's added to the first), the sound card the same way, a skip, nothing plugged in;
# and the bridge or the SSTV receiver started again each time. /dev, /proc/asound/cards, systemctl and udevadm are
# stand-ins here.
#
#   python3 -m unittest discover -s tests

import os
import subprocess
import tempfile
import threading
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi", "tramper-usb.sh")

CARDS = """ 0 [vc4hdmi0      ]: vc4-hdmi - vc4-hdmi-0
                      vc4-hdmi-0
 1 [CODEC          ]: USB-Audio - USB Audio CODEC
                      Burr-Brown from TI USB Audio CODEC at usb-xhci-hcd.1-1.1, full speed
"""
NEW_CARD = """ 2 [Device         ]: USB-Audio - USB Audio Device
                      GeneralPlus USB Audio Device at usb-xhci-hcd.1-1.2, full speed
"""


class TramperUsb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.conf = os.path.join(t, "tramper-pi")
        self.dev = os.path.join(t, "dev")
        os.makedirs(os.path.join(self.dev, "serial", "by-id"))
        os.makedirs(os.path.join(self.dev, "serial", "by-path"))
        open(os.path.join(self.dev, "ttyUSB0"), "w").close()            # the IC-7300's, plugged in all along
        self.cards = os.path.join(t, "cards")
        with open(self.cards, "w") as f:
            f.write(CARDS)
        self.bin = os.path.join(t, "bin")
        os.makedirs(self.bin)
        self.calls = os.path.join(t, "calls")
        self.serials = os.path.join(t, "serials")                       # devices whose adapter has a serial number
        open(self.serials, "w").close()
        self.stub("systemctl", 'echo "systemctl $*" >> "%s"' % self.calls)
        self.stub("udevadm", 'case "$1" in info) grep -qxF "$5" "%s" && echo ID_SERIAL_SHORT=A10K1234 ;; esac\n'
                             'exit 0' % self.serials)

    def tearDown(self):
        self.tmp.cleanup()

    def stub(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)

    def run_it(self, *args, answers="\n", plug=None):
        """tramper-usb with ARGS, the ANSWERS typed, and PLUG (a function) done a second and a half in"""
        env = dict(os.environ, TRAMPER_USB_CONF=self.conf, TRAMPER_DEV=self.dev, TRAMPER_ASOUND=self.cards,
                   TRAMPER_USB_WAIT="6", PATH=self.bin + os.pathsep + os.environ["PATH"])
        if plug:
            threading.Thread(target=lambda: (time.sleep(1.5), plug()), daemon=True).start()
        return subprocess.run(["sh", SCRIPT] + list(args), input=answers, capture_output=True, text=True, env=env,
                              timeout=30)

    def conf_text(self):
        with open(self.conf) as f:
            return f.read()

    def restarts(self):
        try:
            with open(self.calls) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def plug_cable(self, serial_number=False):
        dev = os.path.join(self.dev, "ttyUSB1")
        open(dev, "w").close()
        if serial_number:
            with open(self.serials, "a") as f:
                f.write(dev + "\n")
        os.symlink(dev, os.path.join(self.dev, "serial", "by-id", "usb-FTDI_FT232R_A10K1234-if00-port0"))
        os.symlink(dev, os.path.join(self.dev, "serial", "by-path", "platform-xhci-hcd.1-usb-0:1.3:1.0-port0"))

    def test_named_outright_each_kept_when_the_other_is_set(self):
        r = self.run_it("cable", "/dev/serial/by-id/usb-Prolific-if00-port0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('TRAMPER_CABLE="/dev/serial/by-id/usb-Prolific-if00-port0"', self.conf_text())
        self.assertNotIn("TRAMPER_SOUND", self.conf_text())        # left out: the kit's way for the card
        self.assertEqual(self.restarts(), ["systemctl try-restart kestrel-bridge.service"])
        self.run_it("sound", "Device")
        self.assertIn('TRAMPER_CABLE="/dev/serial/by-id/usb-Prolific-if00-port0"', self.conf_text())
        self.assertIn('TRAMPER_SOUND="Device"', self.conf_text())
        self.assertEqual(self.restarts()[-1], "systemctl try-restart sstv-rx.service")
        shown = self.run_it("show").stdout
        self.assertIn("Programming cable: /dev/serial/by-id/usb-Prolific-if00-port0", shown)
        self.assertIn("SSTV sound card: Device", shown)
        self.assertIn("sound card CODEC", shown)

    def test_none_then_the_kits_way(self):
        self.run_it("none")
        self.assertIn('TRAMPER_CABLE=""', self.conf_text())
        self.assertIn('TRAMPER_SOUND=""', self.conf_text())
        self.assertIn("Programming cable: none", self.run_it("show").stdout)
        self.run_it("any")
        self.assertFalse(os.path.exists(self.conf))
        self.assertIn("Nothing chosen: the kit's way", self.run_it("show").stdout)
        self.assertEqual(self.restarts()[-1], "systemctl try-restart kestrel-bridge.service sstv-rx.service")

    def test_cable_without_a_serial_number_is_known_by_its_socket(self):
        r = self.run_it("cable", plug=self.plug_cable)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('TRAMPER_CABLE="%s/serial/by-path/platform-xhci-hcd.1-usb-0:1.3:1.0-port0"' % self.dev,
                      self.conf_text())
        self.assertIn("Keep it in that USB socket", r.stdout)
        self.assertEqual(self.restarts(), ["systemctl try-restart kestrel-bridge.service"])

    def test_cable_with_a_serial_number_is_known_by_it_and_a_second_is_added(self):
        r = self.run_it("cable", plug=lambda: self.plug_cable(serial_number=True))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = "%s/serial/by-id/usb-FTDI_FT232R_A10K1234-if00-port0" % self.dev
        self.assertIn('TRAMPER_CABLE="%s"' % first, self.conf_text())

        def plug_second():
            dev = os.path.join(self.dev, "ttyACM0")
            open(dev, "w").close()
            os.symlink(dev, os.path.join(self.dev, "serial", "by-path", "platform-xhci-hcd.1-usb-0:1.4:1.0"))
        r = self.run_it("cable", "--add", plug=plug_second)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('TRAMPER_CABLE="%s %s/serial/by-path/platform-xhci-hcd.1-usb-0:1.4:1.0"' % (first, self.dev),
                      self.conf_text())

    def test_both_by_plugging_in(self):
        def plug_card():
            with open(self.cards, "a") as f:
                f.write(NEW_CARD)
        # The cable's turn: Enter, then plugged in; the card's: Enter, then plugged in
        threading.Thread(target=lambda: (time.sleep(1.5), self.plug_cable(), time.sleep(2.5), plug_card()),
                         daemon=True).start()
        r = self.run_it(answers="\n\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("TRAMPER_CABLE=\"%s/serial/by-path/" % self.dev, self.conf_text())
        self.assertIn('TRAMPER_SOUND="Device"', self.conf_text())

    def test_a_skip_and_nothing_plugged_in_change_nothing(self):
        r = self.run_it("sound", answers="s\n")
        self.assertIn("Sound card left as it was", r.stdout)
        self.assertFalse(os.path.exists(self.conf))
        r = self.run_it("cable")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No new serial port showed up", r.stdout)
        self.assertFalse(os.path.exists(self.conf))
        self.assertEqual(self.restarts(), [])


if __name__ == "__main__":
    unittest.main()
