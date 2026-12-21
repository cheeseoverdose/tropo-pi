# usb_choice.py - which USB devices are the DM-32UV's, on a Pi that has others too. The kit takes the first USB serial
# port as the radio's programming cable and the first USB sound card as the SSTV card. A Pi that also runs the shack's
# other radios (the shack Pi, install.sh --desktop: an IC-7300 and an IC-9700 on USB, each with a serial port and a
# sound card of its own, a NanoVNA, an FT-817's CAT lead) names the radio's in /etc/default/tramper-pi instead, so the
# bridge and the SSTV receiver never open anything else (the receiver holding an Icom's sound card would leave WSJT-X
# deaf, and the bridge on an Icom's port would keep wfview off it). tramper-usb writes the file:
#
#   TRAMPER_CABLE="/dev/serial/by-id/usb-Prolific_Technology_Inc._USB-Serial-if00-port0"   the cable(s), space between
#   TRAMPER_SOUND="Device"                                         the sound card(s): ALSA's name for it, the one in [ ]
#
# A name left out of the file means the kit's way for that one; an empty one means none at all. The file is read each
# time a cable or a card is looked for, so a new choice holds at once.

import os
import shlex

CONF = os.environ.get("TRAMPER_USB_CONF", "/etc/default/tramper-pi")


def chosen(key, path=None):
    """What the file chose for KEY (TRAMPER_CABLE or TRAMPER_SOUND): None where it chose nothing (no file, or KEY not
    in it: the kit's way), else the list, empty for none at all"""
    try:
        with open(path or CONF) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        line = line.strip()
        if line.startswith(key + "="):
            try:                        # the quotes off, then one name a word ("a b" is two cables)
                found = [n for w in shlex.split(line[len(key) + 1:], comments=True) for n in w.split()]
            except ValueError:          # quotes that don't close: nothing usable, so nothing at all
                found = []
    return found
