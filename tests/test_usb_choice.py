#!/usr/bin/env python3
# test_usb_choice.py - the DM-32UV's own cable and sound card on a Pi with other radios on USB (pi/usb_choice.py, which
# tramper-usb writes for): the file read (nothing there, a name left out, empty, several, comments, bad quotes); the
# bridge's cables (pi/radio_link.py) only the chosen ones that are plugged in, labelled by where they are, and what it
# says with none; the SSTV receiver's card (pi/sstv_rx.py) and the panel's (pi/tramper_pi.py) only the chosen one, an
# Icom's sound card left alone even when it comes first, and a picture never sent anywhere else when the chosen card
# isn't there. Without the file both work as on the kit.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tramper_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TRAMPER_PI_DATA", _TMP.name)
    os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import radio_link   # noqa: E402
import sstv_rx      # noqa: E402
import tramper_pi   # noqa: E402
import usb_choice   # noqa: E402

CARDS = """ 0 [vc4hdmi0      ]: vc4-hdmi - vc4-hdmi-0
                      vc4-hdmi-0
 1 [CODEC          ]: USB-Audio - USB Audio CODEC
                      Burr-Brown from TI USB Audio CODEC at usb-xhci-hcd.1-1.1, full speed
 2 [Device         ]: USB-Audio - USB Audio Device
                      GeneralPlus USB Audio Device at usb-xhci-hcd.1-1.2, full speed
"""

APLAY = """**** List of PLAYBACK Hardware Devices ****
card 0: vc4hdmi0 [vc4-hdmi-0], device 0: MAI PCM i2s-hifi-0 [MAI PCM i2s-hifi-0]
card 1: CODEC [USB Audio CODEC], device 0: USB Audio [USB Audio]
card 2: Device [USB Audio Device], device 0: USB Audio [USB Audio]
"""


class Chosen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = os.path.join(self.tmp.name, "tramper-pi")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        with open(self.conf, "w") as f:
            f.write(text)

    def test_no_file_is_the_kits_way(self):
        self.assertIsNone(usb_choice.chosen("TRAMPER_CABLE", self.conf))

    def test_a_name_left_out_is_the_kits_way(self):
        self.write('# only the card\nTRAMPER_SOUND="Device"\n')
        self.assertIsNone(usb_choice.chosen("TRAMPER_CABLE", self.conf))
        self.assertEqual(usb_choice.chosen("TRAMPER_SOUND", self.conf), ["Device"])

    def test_empty_is_none_at_all(self):
        self.write('TRAMPER_CABLE=""\nTRAMPER_SOUND=\n')
        self.assertEqual(usb_choice.chosen("TRAMPER_CABLE", self.conf), [])
        self.assertEqual(usb_choice.chosen("TRAMPER_SOUND", self.conf), [])

    def test_several_cables_a_comment_and_the_last_line_wins(self):
        self.write('TRAMPER_CABLE="/dev/old"\n'
                   'TRAMPER_CABLE="/dev/serial/by-id/a /dev/serial/by-path/b"   # two radios\n')
        self.assertEqual(usb_choice.chosen("TRAMPER_CABLE", self.conf),
                         ["/dev/serial/by-id/a", "/dev/serial/by-path/b"])

    def test_quotes_that_dont_close_are_nothing(self):
        self.write('TRAMPER_CABLE="/dev/serial/by-id/a\n')
        self.assertEqual(usb_choice.chosen("TRAMPER_CABLE", self.conf), [])


class Port:
    def __init__(self, device, location, vid=0x1A86):
        self.device, self.location, self.vid = device, location, vid


class Cables(unittest.TestCase):
    """The bridge and the firmware page look for cables through radio_link.find_ports"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = os.path.join(self.tmp.name, "tramper-pi")
        self.dev = os.path.join(self.tmp.name, "dev")
        os.makedirs(os.path.join(self.dev, "serial", "by-id"))
        self.icom = os.path.join(self.dev, "ttyUSB0")              # the IC-7300's CI-V port, first by name
        self.radio = os.path.join(self.dev, "ttyUSB1")             # the DM-32UV's programming cable
        for d in (self.icom, self.radio):
            open(d, "w").close()
        self.link = os.path.join(self.dev, "serial", "by-id", "usb-Prolific_USB-Serial-if00-port0")
        os.symlink(self.radio, self.link)
        self.ports = [Port(self.icom, "1-1.1:1.0", 0x10C4), Port(self.radio, "1-1.3:1.0", 0x067B)]
        patches = [mock.patch.object(usb_choice, "CONF", self.conf),
                   mock.patch("serial.tools.list_ports.comports", lambda: self.ports)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        with open(self.conf, "w") as f:
            f.write(text)

    def test_without_the_file_every_usb_serial_port_as_on_the_kit(self):
        self.assertEqual([p["device"] for p in radio_link.find_ports()], [self.icom, self.radio])
        self.assertEqual(radio_link.find_port(), self.icom)

    def test_the_chosen_cable_only_with_its_place_on_the_usb(self):
        self.write('TRAMPER_CABLE="%s"\n' % self.link)
        self.assertEqual(radio_link.find_ports(), [{"device": self.link, "label": "USB 1-1.3"}])
        self.assertEqual(radio_link.find_port(), self.link)

    def test_a_chosen_cable_unplugged_is_left_out(self):
        self.write('TRAMPER_CABLE="%s %s"\n' % (os.path.join(self.dev, "serial", "by-id", "gone"), self.link))
        self.assertEqual([p["device"] for p in radio_link.find_ports()], [self.link])

    def test_none_chosen_opens_nothing(self):
        self.write('TRAMPER_CABLE=""\n')
        self.assertEqual(radio_link.find_ports(), [])
        self.assertIsNone(radio_link.find_port())

    def open_says(self):
        """What the bridge tells the panel when it finds no cable"""
        said = {}
        link = radio_link.RadioLink.__new__(radio_link.RadioLink)
        link.want = None
        link.status = lambda **kw: said.update(kw)
        link._gps = lambda **kw: None
        self.assertFalse(link._open())
        return said["cable_error"]

    def test_what_the_bridge_says_without_a_cable(self):
        self.ports = []
        os.remove(self.link)
        self.assertEqual(self.open_says(), "No programming cable found")
        self.write('TRAMPER_CABLE=""\n')
        self.assertEqual(self.open_says(), "No programming cable chosen yet (sudo tramper-usb on the Pi)")
        self.write('TRAMPER_CABLE="%s"\n' % self.link)
        self.assertEqual(self.open_says(), "The chosen programming cable isn't plugged in")


class SoundCards(unittest.TestCase):
    """The SSTV receiver (arecord, always on) and the panel's sending (aplay) pick their sound card"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = os.path.join(self.tmp.name, "tramper-pi")
        self.cards = os.path.join(self.tmp.name, "cards")
        with open(self.cards, "w") as f:
            f.write(CARDS)
        patches = [mock.patch.object(usb_choice, "CONF", self.conf),
                   mock.patch.object(sstv_rx, "ASOUND_CARDS", self.cards),
                   mock.patch.object(tramper_pi, "run", lambda *cmd, **kw: (0, APLAY))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        with open(self.conf, "w") as f:
            f.write(text)

    def test_without_the_file_the_first_usb_card_as_on_the_kit(self):
        self.assertEqual(sstv_rx.sound_card(), "1")
        self.assertEqual(tramper_pi.sound_card(), ("plughw:1,0", "USB Audio CODEC"))

    def test_the_chosen_card_even_with_an_icoms_first(self):
        self.write('TRAMPER_SOUND="Device"\n')
        self.assertEqual(sstv_rx.sound_card(), "2")
        self.assertEqual(tramper_pi.sound_card(), ("plughw:2,0", "USB Audio Device"))

    def test_none_chosen_or_the_chosen_one_missing(self):
        for text in ('TRAMPER_SOUND=""\n', 'TRAMPER_SOUND="Set"\n'):
            self.write(text)
            self.assertIsNone(sstv_rx.sound_card(), text)
            self.assertEqual(tramper_pi.sound_card(), ("null", None), text)

    def test_a_picture_with_the_chosen_card_missing_goes_nowhere(self):
        sent = []
        sender = tramper_pi.Sender()
        settings = dict(tramper_pi.load_settings(), level=40, vox=True, countdown=0)
        with mock.patch.object(tramper_pi, "load_settings", lambda: settings), \
                mock.patch.object(tramper_pi.subprocess, "Popen", lambda *a, **kw: sent.append(a)):
            for text, words in (('TRAMPER_SOUND=""\n', "No sound card chosen for this yet"),
                                ('TRAMPER_SOUND="Set"\n', "The sound card chosen for this isn't plugged in")):
                self.write(text)
                sender._run("tone", None, None)
                self.assertEqual(sender.st["state"], "error")
                self.assertIn(words, sender.st["error"])
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
