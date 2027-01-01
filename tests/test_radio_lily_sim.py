# A LilyGO radio on the USB cable, end to end: two T-Beam Supremes as the firmware's own code runs them on a computer
# (Tropo Deck's host/cable_sim.c: its cable, link, APRS, navigation and settings, with a serial port each and a pretend
# air between them), and the Pi's own radio service (radio_link.RadioLink) on each: found, the GPS copied, settings
# read and changed, APRS beacons and messages, texts, files and mail over the link, packet radio, and the plug pulled.
# Run with TROPO_DECK_SIM=<Tropo Deck>/host/build/cable-sim (make -C host build/cable-sim there); left out without it.
# The same with two T-Decks, whose screens run behind it, and with a T-Deck and a T-Beam Supreme: TROPO_DECK_SIM_TDECK=.../cable-sim-tdeck.
# And with two T-Display P4s, whose port has a speed as well: TROPO_DECK_SIM_P4=.../cable-sim-p4
# And with two T-Beam Supremes that don't hear each other, and the relay on a T3-S3 that hears both; and with that on the cable: TROPO_DECK_SIM_RELAY=.../cable-sim-relay
import binascii
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
os.environ["TROPO_ON_BATTERY"] = "1"
import gps_store      # noqa: E402
import link_store     # noqa: E402
import packet_store   # noqa: E402
import radio_lily     # noqa: E402
import radio_link     # noqa: E402
import tlink          # noqa: E402

SIM = os.environ.get("TROPO_DECK_SIM")
SIM_TDECK = os.environ.get("TROPO_DECK_SIM_TDECK")
SIM_P4 = os.environ.get("TROPO_DECK_SIM_P4")
SIM_RELAY = os.environ.get("TROPO_DECK_SIM_RELAY")
SPEED = 12              # the radios' clock, and the air, run this many times as fast


class Station:
    """A T-Beam (or a P4) and the Pi (or the tablet) on its cable"""

    def __init__(self, folder, name, port, to, call, chip, extra=(), sim=SIM, speed=SPEED):
        self.dir = os.path.join(folder, name)
        os.makedirs(self.dir)
        self.tty = os.path.join(self.dir, "tty")
        self.args = [sim, "--port", self.tty, "--air", str(port), "--to", str(to), "--call", call, "--speed", str(speed),
                     "--dir", os.path.join(self.dir, "files"), "--chip", str(chip)] + list(extra)
        self.log, self.st = [], {}
        self.plug()
        self.gps = gps_store.Store(os.path.join(self.dir, "gps.db"))
        self.pkt = packet_store.Store(os.path.join(self.dir, "packet.db"))
        self.lnk = link_store.Store(os.path.join(self.dir, "link"))
        self.radio = radio_link.RadioLink(self.tty, self.gps, self.status, lambda *a: self.log.append(" ".join(map(str, a))),
                                          clock=False, packet_store=self.pkt, backups=False, link_store=self.lnk)
        self.radio.start()

    def plug(self):
        with open(os.path.join(self.dir, "sim.log"), "a") as out:
            self.sim = subprocess.Popen(self.args, stdout=out, stderr=subprocess.STDOUT)

    def unplug(self):
        self.sim.terminate()
        self.sim.wait()

    def status(self, **kw):
        self.st.update(kw)

    def said(self):
        with open(os.path.join(self.dir, "sim.log")) as f:
            return f.read()

    def msgs(self, **want):
        return [m for m in self.lnk.list() if all(m[k] == v for k, v in want.items())]


def wait(what, secs=20.0):
    t = time.monotonic()
    while time.monotonic() - t < secs:
        try:
            v = what()
        except (KeyError, TypeError, IndexError, AttributeError):
            v = None
        if v:
            return v
        time.sleep(0.05)
    return None


def needs(sim, what):
    """A class of tests left out without its own program. (Not by a mark on the class: the one made from it would have that too)"""
    if not sim or not os.path.exists(sim):
        raise unittest.SkipTest("needs " + what)


class Two(unittest.TestCase):
    SIM, SPEED, SIM_B = SIM, SPEED, None        # (SIM_B: what the other one is, where it is another)
    EXTRA, EXTRA_B = (), ()
    NEEDS = "TROPO_DECK_SIM: Tropo Deck's cable-sim"
    BOARD, RADIO, HZ, OTHER_HZ, OFF_BAND, BAND = "T-BEAM-SUPREME", "SX1262, 865 MHz", 865000000, 866000000, "869.5", "864.25 to 867.75"
    POINTS = 20             # of the walk's track, within 40 s

    @classmethod
    def setUpClass(cls):
        needs(cls.SIM, cls.NEEDS)
        if cls.SIM_B is not None:
            needs(cls.SIM_B or None, cls.NEEDS)
        cls.tmp = tempfile.mkdtemp()
        p = random.randrange(20000, 50000)
        cls.a = Station(cls.tmp, "a", p, p + 1, "ZL0TST-7", 0xA1B2C3D4E501, cls.EXTRA, cls.SIM, cls.SPEED)
        cls.b = Station(cls.tmp, "b", p + 1, p, "ZL2XYZ-9", 0xA1B2C3D4E502, ["--loss", "0.02", *cls.EXTRA_B], cls.SIM_B or cls.SIM, cls.SPEED)

    @classmethod
    def tearDownClass(cls):
        for s in (cls.a, cls.b):
            s.unplug()
        if os.environ.get("KEEP"):
            print(cls.tmp)
        else:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def ok(self, v, *more):
        self.assertTrue(v, "\n".join(map(str, more + tuple(self.a.log[-15:]) + ("---",) + tuple(self.b.log[-15:]))))
        return v

    def test_1_found(self):
        a = self.a
        r = self.ok(wait(lambda: a.st["gps"]["radio"]))
        self.assertEqual((r["board"], r["radio"], r["lily"]), (self.BOARD, self.RADIO, True))
        self.assertTrue(r["id"].endswith("a1b2c3d4e501"))
        b = self.ok(wait(lambda: a.st["board"]["settings"] and a.st["board"]["state"] and a.st["board"]))
        self.assertEqual((b["settings"]["call"], float(b["settings"]["freq_mhz"]) * 1e6), ("ZL0TST", self.HZ))
        self.its_own(b)
        st = self.ok(wait(lambda: a.st["link"] if a.st["link"]["on"] else None))
        self.assertEqual((st["whole"], st["hz"], st["call"], st["note"]), (True, self.HZ, "ZL0TST-7", None))
        # what only a DM-32UV has says so by itself
        self.ok(wait(lambda: a.st["sstv"] == {"supported": False}))
        self.assertFalse(a.st["voice"]["supported"])

    def its_own(self, b):
        self.assertEqual(b["settings"]["board"], "LilyGO T-Beam Supreme")
        self.assertEqual(b["settings"]["freq_ranges"], [[864.25, 867.75], [915.25, 927.75]])
        self.assertEqual((b["state"]["gps_name"], b["state"]["southpan"]), ("u-blox M10 SPG 5.10", True))
        self.assertIn("the battery isn't charged from the cable", self.a.said())        # this end runs on a battery

    def test_2_gps(self):
        a = self.a
        self.ok(wait(lambda: a.st["gps"]["state"] == "up to date" and a.gps.summary()["points"] > self.POINTS, 40), a.st.get("gps"))
        fix = a.st["gps"]["info"]["fix"]
        self.assertLess(abs(fix["lat"] + 37.662), 0.01)
        self.assertEqual(fix["sats"], 14)
        self.assertLess(abs(fix["time"] - time.time()), 3600)

    def test_2a_satellites(self):
        """Its satellites, asked for while the GPS status page is open and not before"""
        a = self.a
        self.ok(wait(lambda: a.st["gps"]["radio"]))
        if not a.st["gps"]["radio"]["sky"]:
            self.skipTest("a firmware from before it told them")
        self.ok(wait(lambda: a.st["board"]["state"]["gps"] == "fix", 40))
        with mock.patch.object(gps_store, "WATCH", os.path.join(self.tmp, "watch")):
            self.assertIsNone(wait(lambda: a.st.get("sky"), 2))
            k = self.ok(wait(lambda: gps_store.watch(gps_store.SKY) or a.st["sky"]["fix"] and a.st["sky"]))
        self.assertEqual((k["has"], k["word"], k["why"]), (True, "3D fix", ""))
        self.assertGreater(k["used"], 5)
        self.assertEqual(sum(s[5] for s in k["sky"]), k["used"])
        self.assertTrue(all(s[0] in "GRECJS" and -1 <= s[2] <= 90 and -1 <= s[3] < 360 for s in k["sky"]), k["sky"])
        self.assertLess(k["off_m"], 20)

    def test_3_settings(self):
        a = self.a
        self.ok(wait(lambda: a.st["board"]["settings"]))
        a.pkt.add_cmd("board_set", {"power_dbm": 14, "beacon_text": "On the tops", "freq_mhz": self.OFF_BAND, "ssid": 7,
                                    "usb_charge": False})
        r = self.ok(wait(lambda: a.st["board"]["result"]))
        self.assertEqual([x["field"] for x in r["refused"]], ["freq_mhz"])
        self.assertIn(self.BAND, r["refused"][0]["why"])
        s = a.st["board"]["settings"]
        self.assertEqual((s["power_dbm"], s["beacon_text"], float(s["freq_mhz"]) * 1e6), (14, "On the tops", self.HZ))
        # both moved to another channel and back, as the link's page does it
        for hz in (self.OTHER_HZ, self.HZ):
            for x in (a, self.b):
                x.lnk.add_cmd("hz", hz)
            self.ok(wait(lambda: a.st["link"]["hz"] == hz and self.b.st["link"]["hz"] == hz), hz)

    def test_4_aprs(self):
        a, b = self.a, self.b
        self.ok(wait(lambda: a.st["aprs_radio"]["position"] and b.st["packet"]["on"], 30), a.st.get("aprs_radio"), b.st.get("packet"))
        self.assertTrue(a.st["aprs_radio"]["freq_ok"] and a.st["aprs_radio"]["link"])
        heard = None
        for _ in range(4):          # (a beacon goes once and nobody acknowledges it: the pretend air loses one in twenty-five)
            a.st.pop("aprs_beacon", None)
            a.pkt.add_cmd("aprs_beacon", {"ssid": 7, "wx": "off"})
            self.ok(wait(lambda: a.st["aprs_beacon"]["state"] == "sent"), a.st.get("aprs_beacon"))
            heard = wait(lambda: [x for x in b.pkt.aprs_stations() if x["call"] == "ZL0TST-7"], 5)
            if heard:
                break
        s = self.ok(heard)[0]
        self.assertLess(abs(s["lat"] + 37.662), 0.01)
        self.assertIn("On the tops", s["comment"])
        # a message each way, the acknowledgement back
        a.pkt.aprs_queue("ZL2XYZ-9", "Kettle on?")
        self.ok(wait(lambda: [m for m in b.pkt.aprs_thread("ZL0TST-7") if m["text"] == "Kettle on?"]))
        self.ok(wait(lambda: a.pkt.aprs_thread("ZL2XYZ-9")[0]["state"] == "delivered", 40), a.pkt.aprs_thread("ZL2XYZ-9"))
        b.pkt.aprs_queue("ZL0TST-7", "Ten minutes")
        self.ok(wait(lambda: [m for m in a.pkt.aprs_thread("ZL2XYZ-9") if m["text"] == "Ten minutes"]))
        self.assertEqual(a.pkt.aprs_unread(), 1)
        a.pkt.aprs_read("ZL2XYZ-9")
        self.ok(wait(lambda: not a.pkt.aprs_radio_jobs(a.st["gps"]["radio"]["id"])))
        self.assertEqual(len(a.pkt.aprs_thread("ZL2XYZ-9")), 2)      # each once
        # one to everyone: three times on the air, and nobody acknowledges it; at the other end once, from the one who sent it
        self.assertTrue(a.st["gps"]["radio"]["everyone"])
        a.pkt.aprs_queue("ALL", "Hut is full")
        self.ok(wait(lambda: b.pkt.aprs_thread("ALL"), 30), a.pkt.aprs_thread("ALL"))
        self.ok(wait(lambda: a.pkt.aprs_thread("ALL")[0]["state"] == "sent", 40), a.pkt.aprs_thread("ALL"))
        self.assertEqual([(m["dir"], m["station"], m["text"], m["read"]) for m in b.pkt.aprs_thread("ALL")], [("in", "ZL0TST-7", "Hut is full", 0)])
        b.pkt.aprs_read("ALL")
        self.ok(wait(lambda: not b.pkt.aprs_radio_jobs(b.st["gps"]["radio"]["id"])))
        b.pkt.aprs_queue("ALL", "Room at the next one")
        self.ok(wait(lambda: [m for m in a.pkt.aprs_thread("ALL") if m["dir"] == "in"], 30), b.pkt.aprs_thread("ALL"))
        self.assertEqual(sorted((m["dir"], m["station"]) for m in a.pkt.aprs_thread("ALL")), [("in", "ZL2XYZ-9"), ("out", "ALL")])       # (the radios' clocks run faster than ours)

    def test_5_link(self):
        a, b = self.a, self.b
        self.assertFalse(a.lnk.settings()["on"])        # nobody turned it on: with this radio it always is
        a.lnk.add("out", "ZL2XYZ-9", "text", "queued", text="Tea’s on – come down", bytes=24)
        m = self.ok(wait(lambda: b.msgs(dir="in", kind="text")))[0]
        self.assertEqual((m["text"], m["peer"], m["state"]), ("Tea’s on – come down", "ZL0TST-7", "received"))
        self.ok(wait(lambda: a.msgs(dir="out", state="delivered")))
        self.ok(wait(lambda: b.lnk.peers()))
        self.assertEqual(b.lnk.peers()[0]["name"], "15 kbit/s")
        # files of sizes a DM-32UV's level could never carry, whole at the other end through lost blocks: the first takes
        # the two radios up through the levels, and then a big one fits
        for name, size in (("photo.webp", 24000), ("walk.gpx", 90000)):
            blob = bytes(random.randrange(256) for _ in range(size))
            self.ok(wait(lambda: a.st["link"]["fits"].get("ZL2XYZ-9", 0) > size), size, a.st["link"].get("fits"))
            mid = a.lnk.add("out", "ZL2XYZ-9", "file", "queued", name=name, file=a.lnk.save_file(name, blob), bytes=size)
            self.ok(wait(lambda: a.lnk.msg(mid)["state"] == "sending" and a.lnk.msg(mid)["done"] > 0, 30), a.lnk.msg(mid))
            self.ok(wait(lambda: a.lnk.msg(mid)["state"] not in ("queued", "sending"), 90))
            self.assertEqual(a.lnk.msg(mid)["state"], "delivered", a.lnk.msg(mid))
            f = self.ok(wait(lambda: b.msgs(dir="in", name=name)))[0]
            with open(b.lnk.path(f["file"]), "rb") as fh:
                self.assertEqual(binascii.crc32(fh.read()), binascii.crc32(blob))
            self.assertEqual(f["bytes"], size)
            self.assertLess(a.lnk.msg(mid)["air_ms"], 150000)
        self.assertGreater(a.lnk.msg(mid)["air_ms"], 40000)
        # to nobody that is there: given up, and said; one stopped on the way; one to everybody
        gone = a.lnk.add("out", "ZL1ABC-3", "text", "queued", text="Anyone?", bytes=7)
        self.ok(wait(lambda: a.lnk.msg(gone)["state"] == "failed", 40), a.lnk.msg(gone))
        self.assertIn("ZL1ABC-3 didn't acknowledge", a.lnk.msg(gone)["error"])
        stop = a.lnk.add("out", "ZL2XYZ-9", "file", "queued", name="b.bin", file=a.lnk.save_file("b.bin", blob), bytes=len(blob))
        self.ok(wait(lambda: a.lnk.msg(stop)["state"] == "sending" and a.lnk.msg(stop)["air_ms"] > 0, 30))
        a.lnk.add_cmd("stop", stop)
        self.ok(wait(lambda: a.lnk.msg(stop)["state"] == "failed", 30))
        self.assertEqual(a.lnk.msg(stop)["error"], "Stopped")
        for _ in range(4):          # (nobody acknowledges one to everybody: the pretend air loses one in twenty-five)
            every = a.lnk.add("out", "QST", "text", "queued", text="Good night all", bytes=14)
            self.ok(wait(lambda: a.lnk.msg(every)["state"] == "sent"), a.lnk.msg(every))
            if wait(lambda: b.msgs(text="To everyone: Good night all"), 5):
                break
        self.ok(b.msgs(text="To everyone: Good night all"))

    def test_6_packet(self):
        a, b = self.a, self.b
        for s in (a, b):
            s.pkt.set_settings({"on": True, "mailbox": True})
        self.ok(wait(lambda: a.radio.packet.user_want and b.radio.packet.user_want))
        call = self.ok(wait(lambda: b.st["packet"]["mailbox_call"]))
        a.pkt.add_cmd("connect", {"call": call})
        self.ok(wait(lambda: a.st["packet"]["term"]["state"] == "connected", 60), a.st.get("packet"), a.pkt.term_after()[-6:])
        self.ok(wait(lambda: any("mailbox" in t["text"].lower() for t in a.pkt.term_after()), 60))
        a.pkt.add_cmd("disconnect")
        self.ok(wait(lambda: a.st["packet"]["term"]["state"] == "disconnected", 60))
        for s in (a, b):
            s.pkt.set_settings({"on": False})

    def test_7_away(self):
        """The Pi off the cable a while: what came meanwhile waits on the radio, and comes with its own time"""
        a, b = self.a, self.b
        b.radio.link.request = self.gone      # (its service gets nothing through any more: the radio is by itself)
        self.ok(wait(lambda: b.st["gps"]["state"] == "no answer"))
        mid = a.lnk.add("out", "ZL2XYZ-9", "text", "queued", text="While you were out", bytes=18)
        self.ok(wait(lambda: a.lnk.msg(mid)["state"] == "delivered", 30), a.lnk.msg(mid))
        time.sleep(3)
        self.assertFalse(b.msgs(text="While you were out"))
        del b.radio.link.request
        m = self.ok(wait(lambda: b.msgs(text="While you were out"), 30))[0]
        self.assertGreater(m["t_done"] - m["t"], 3)

    @staticmethod
    def gone(cmd, payload=b"", timeout=0):
        raise radio_link.NoAnswer("no answer")

    def test_8_unplugged(self):
        a = self.a
        a.unplug()
        self.ok(wait(lambda: a.st["gps"]["state"] == "no cable" and a.st["board"] is None and not a.st["link"]["radio"], 20), a.st.get("gps"))
        self.assertFalse(a.st["link"]["whole"])
        a.plug()
        self.ok(wait(lambda: a.st["gps"].get("radio") and a.st["link"]["on"] and a.st["board"]["settings"], 30), a.st.get("gps"))


class TwoDecks(Two):
    """Two T-Decks with the 868/915 MHz radio: on the channel that a T-Beam Supreme has"""

    SIM, EXTRA, EXTRA_B = SIM_TDECK, ("--deck", "1"), ("--deck", "1")
    NEEDS = "TROPO_DECK_SIM_TDECK: Tropo Deck's cable-sim-tdeck"
    BOARD = "T-DECK"

    def its_own(self, b):
        self.assertEqual((b["settings"]["board"], b["settings"]["app"]), ("LilyGO T-Deck", "Tropo Deck"))
        self.assertEqual(b["settings"]["freq_ranges"], [[864.25, 867.75], [915.25, 927.75]])
        self.assertEqual(b["state"]["own"], [["Its map", "No maps on the card: it needs a maps folder"]])

    def test_3a_its_own_settings(self):
        self.change({"night": True, "brightness": 5, "kb_light": True, "volume": 11, "beep": False}, ["volume"])
        own = radio_lily.own_rows(self.a.st["board"]["settings"])
        self.assertEqual([own[k]["value"] for k in ("deck", "night", "brightness", "kb_light", "beep")], [1, True, 5, True, False])

    def change(self, new, refused=()):
        a, t = self.a, time.time()
        a.pkt.add_cmd("board_set", new)
        r = self.ok(wait(lambda: a.st["board"]["result"] if (a.st["board"]["result"] or {}).get("t", 0) >= t else None))
        self.assertEqual(([x["field"] for x in r["refused"]], r["error"]), (list(refused), None))
        return a.st["board"]["settings"]

    def test_3b_which_t_deck(self):
        """It is told from here that it is one for 433 MHz, and then that it isn't: what is inside it, its channel and its levels go with that"""
        a = self.a
        s = self.change({"deck": 0})
        self.assertEqual((s["freq_mhz"], s["freq_ranges"], s["calling"], s["dm32"]), ("432.650", [[430, 440]], 0, True))
        self.ok(wait(lambda: a.st["link"]["hz"] == 432650000 and a.st["gps"]["radio"]["radio"] == "SX1262, 433 MHz" and a.st["board"]["radio"] == "SX1262, 433 MHz"))
        s = self.change({"deck": 1})
        self.assertEqual((s["freq_mhz"], len(s["freq_ranges"]), s["dm32"], s["callings"][0]["name"]), ("865.000", 2, False, "LoRa SF7 (the usual one)"))
        self.ok(wait(lambda: a.st["link"]["hz"] == self.HZ and a.st["gps"]["radio"]["radio"] == self.RADIO))


class DeckAndBeam(TwoDecks):
    """A T-Deck with the 868/915 MHz radio and a T-Beam Supreme: as they come they hear each other"""

    SIM_B, EXTRA_B = SIM or "", ()


class BeamAndDeck(Two):
    """... and the other way about"""

    SIM_B, EXTRA_B, NEEDS = SIM_TDECK or "", ("--deck", "1"), "TROPO_DECK_SIM and TROPO_DECK_SIM_TDECK"


class DeckOnUhf(TwoDecks):
    """Two T-Decks with the 433 MHz radio"""

    EXTRA, EXTRA_B = ("--deck", "0"), ("--deck", "0")
    RADIO, HZ, OTHER_HZ, OFF_BAND, BAND = "SX1262, 433 MHz", 432650000, 433500000, "450.5", "430 to 440 MHz"

    def its_own(self, b):
        self.assertEqual((b["settings"]["board"], b["settings"]["freq_ranges"], b["settings"]["dm32"]), ("LilyGO T-Deck", [[430, 440]], True))

    test_3a_its_own_settings = test_3b_which_t_deck = None


class DeckNotTold(unittest.TestCase):
    """A T-Deck straight from the box, with nobody at it: it is found, says that it hasn't been told which it is, and is told from here"""

    def test_it(self):
        needs(SIM_TDECK, TwoDecks.NEEDS)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = random.randrange(20000, 50000)
        a = Station(tmp, "a", p, p + 1, "", 0xA1B2C3D4E505, (), SIM_TDECK, SPEED)
        self.addCleanup(a.unplug)
        b = wait(lambda: a.st["board"]["settings"] and a.st["board"]["state"] and a.st["board"])
        self.assertEqual((b["radio"], b["settings"]["call"], b["state"]["own"][0]), ("SX1262, 433 MHz", "", ["Which T-Deck", "Not chosen yet"]))
        # nothing goes without a callsign, and it says where that is set: a LilyGO radio has no Tools > APRS
        why = "The radio has no callsign: set it in its settings"
        self.assertTrue(wait(lambda: a.st["link"]["note"] == why and a.st["aprs_radio"]["block_text"] == why), (a.st.get("link"), a.st.get("aprs_radio")))
        a.pkt.aprs_queue("ZL2XYZ-9", "Kettle on?")
        self.assertTrue(wait(lambda: a.pkt.aprs_thread("ZL2XYZ-9")[0]["state"] == "failed"), a.pkt.aprs_thread("ZL2XYZ-9"))
        self.assertEqual(a.pkt.aprs_thread("ZL2XYZ-9")[0]["error"], "The radio couldn't send it. It needs your callsign, and its radio turned on")
        a.pkt.add_cmd("board_set", {"deck": 1, "call": "ZL0TST", "ssid": 7})
        self.assertTrue(wait(lambda: a.st["link"]["hz"] == 865000000 and a.st["link"]["call"] == "ZL0TST-7" and a.st["board"]["state"]["own"][0][0] == "Its map"), a.st.get("board"))


class TwoP4(Two):
    """Two T-Display P4s. (Their clock is only twice as fast: a port that has a speed goes back to the first one after 15 s
    in which nobody asks for anything)"""

    SIM, SPEED = SIM_P4, 2
    NEEDS = "TROPO_DECK_SIM_P4: Tropo Deck's cable-sim-p4"
    BOARD, RADIO, HZ, OTHER_HZ, OFF_BAND, BAND = "T-DISPLAY-P4", "SX1262, 433 MHz", 432650000, 433500000, "450.5", "430 to 440 MHz"
    POINTS = 3

    def its_own(self, b):
        self.assertEqual((b["settings"]["board"], b["settings"]["app"], b["settings"]["freq_ranges"]), ("LilyGO T-Display P4", "Tropo P4", [[430, 440]]))
        self.assertEqual(b["state"]["own"][0], ["Antenna", "The one inside the case"])
        self.assertIn("the port is at 921600", self.a.said())
        self.assertEqual(self.a.radio.ser.baudrate, 921600)

    def test_3a_its_own_settings(self):
        a = self.a
        t = time.time()
        a.pkt.add_cmd("board_set", {"night": True, "brightness": 5, "sleep_s": 31, "volume": 3, "saver": 1})
        r = self.ok(wait(lambda: a.st["board"]["result"] if (a.st["board"]["result"] or {}).get("t", 0) >= t else None))
        self.assertEqual([x["field"] for x in r["refused"]], ["sleep_s"])
        own = radio_lily.own_rows(a.st["board"]["settings"])
        self.assertEqual([own[k]["value"] for k in ("night", "brightness", "sleep_s", "volume", "saver")], [True, 5, 120, 3, 1])

    def test_9_the_program_starts_again(self):
        """Tropo Pi started again (or the tablet's work process) with the radio still at the faster speed"""
        b = self.b
        self.ok(wait(lambda: b.radio.ser.baudrate == 921600 and b.st["gps"]["radio"], 30))
        was = b.radio.link.request
        b.radio.link.request = self.gone
        self.ok(wait(lambda: b.st["gps"]["state"] == "no answer"))
        b.radio.ser.baudrate = 115200
        b.radio.link.request = was
        n = b.said().count("the port is at 921600")
        t = time.monotonic()
        self.ok(wait(lambda: b.st["gps"]["radio"] and b.said().count("the port is at 921600") > n, 20), b.said()[-300:])
        self.assertLess(time.monotonic() - t, 12)


class Relay:
    """The relay, by itself: the two at ports a and b hear it, and not each other"""

    NEEDS = "TROPO_DECK_SIM and TROPO_DECK_SIM_RELAY: Tropo Deck's cable-sim and cable-sim-relay"

    def __init__(self, folder, port, a, b, speed):
        self.log = open(os.path.join(folder, "relay.log"), "w")
        self.sim = subprocess.Popen([SIM_RELAY, "--port", os.path.join(folder, "relay-tty"), "--air", str(port), "--to", str(a), "--to", str(b), "--speed", str(speed),
                                     "--dir", os.path.join(folder, "relay-files"), "--chip", "0xA1B2C3D4E5FF"], stdout=self.log, stderr=subprocess.STDOUT)

    def off(self):
        self.sim.terminate()
        self.sim.wait()
        self.log.close()


class ThroughARelay(Two):
    """All of it between two T-Beam Supremes that don't hear each other, by way of a relay (the firmware's docs/t3-s3-relay.md)"""

    SPEED, NEEDS, POINTS = 6, Relay.NEEDS, 8

    @classmethod
    def setUpClass(cls):
        needs(cls.SIM, cls.NEEDS)
        needs(SIM_RELAY, cls.NEEDS)
        cls.tmp = tempfile.mkdtemp()
        p = random.randrange(20000, 50000)
        cls.relay = Relay(cls.tmp, p + 2, p, p + 1, cls.SPEED)
        cls.a = Station(cls.tmp, "a", p, p + 2, "ZL0TST-7", 0xA1B2C3D4E501, (), cls.SIM, cls.SPEED)
        cls.b = Station(cls.tmp, "b", p + 1, p + 2, "ZL2XYZ-9", 0xA1B2C3D4E502, ["--loss", "0.02"], cls.SIM, cls.SPEED)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.relay.off()

    def test_9_without_it(self):
        """It is switched off: nothing gets there any more"""
        a, b = self.a, self.b
        self.ok(wait(lambda: a.st["link"]["on"], 30))
        self.relay.sim.send_signal(signal.SIGSTOP)
        try:
            mid = a.lnk.add("out", "ZL2XYZ-9", "text", "queued", text="Still there?", bytes=12)
            self.ok(wait(lambda: a.lnk.msg(mid)["state"] == "failed", 60), a.lnk.msg(mid))
            self.assertFalse(b.msgs(text="Still there?"))
        finally:
            self.relay.sim.send_signal(signal.SIGCONT)


class RelayOnTheCable(unittest.TestCase):
    """The relay itself as the radio of a tablet or a Pi, and a T-Beam Supreme that it hears: its settings, and what is sent by way of it"""

    @classmethod
    def setUpClass(cls):
        needs(SIM, Relay.NEEDS)
        needs(SIM_RELAY, Relay.NEEDS)
        cls.tmp = tempfile.mkdtemp()
        p = random.randrange(20000, 50000)
        cls.a = Station(cls.tmp, "a", p, p + 1, "RELAY1", 0xA1B2C3D4E5FF, (), SIM_RELAY)
        cls.b = Station(cls.tmp, "b", p + 1, p, "ZL2XYZ-9", 0xA1B2C3D4E502)

    tearDownClass, ok = classmethod(Two.tearDownClass.__func__), Two.ok

    def test_1_found(self):
        a = self.a
        b = self.ok(wait(lambda: a.st["board"]["settings"] and a.st["board"]["state"] and a.st["board"]))
        r = a.st["gps"]["radio"]
        self.assertEqual((r["board"], r["radio"], r["lily"], r["gps"], r["forgets"]), ("T3-S3", "SX1262, 865 MHz", True, False, False))
        self.assertEqual((b["settings"]["call"], b["settings"]["freq_ranges"], b["settings"]["app"]), ("RELAY1", [[864.25, 867.75]], "Tropo Relay"))
        self.assertIn("name", b["settings"]["names"]["call"])
        own = radio_lily.own_rows(b["settings"])
        self.assertEqual({k: r["kind"] for k, r in own.items()}, {"passes": "switch", "place": "place", "ap_on": "switch", "ap_pw": "text", "wifi_on": "switch",
                                                                  "wifi_ssid": "text", "wifi_pw": "secret"})
        for r in own.values():          # (what it says itself is something that the page would take)
            self.assertTrue(radio_lily.own_ok(r, r["value"]), r)
        self.assertFalse({"gps", "unread"} & set(b["state"]))
        self.ok(wait(lambda: a.st["gps"]["info"]))
        self.assertEqual((a.st["gps"]["state"], a.st["gps"]["error"], a.st["gps"]["info"]["fix"]), ("connected", None, None))
        self.ok(wait(lambda: a.st["link"]["on"] and a.st["link"]["whole"]))

    def put(self, new, refused=()):
        a, t = self.a, time.time()
        a.pkt.add_cmd("board_set", new)
        r = self.ok(wait(lambda: a.st["board"]["result"] if (a.st["board"]["result"] or {}).get("t", 0) >= t else None))
        self.assertEqual([x["field"] for x in r["refused"]], list(refused), r)
        return radio_lily.own_rows(a.st["board"]["settings"])

    def test_2_settings(self):
        self.ok(wait(lambda: self.a.st["board"]["settings"]))
        own = self.put({"place": "37.78701 S 175.27930 E", "passes": False, "ap_pw": "kettle on top"})
        self.assertEqual((own["place"]["value"], own["passes"]["value"], own["ap_pw"]["value"]), ("-37.78701, 175.27930", False, "kettle on top"))
        own = self.put({"place": "behind the hut", "passes": True, "ap_pw": "short", "freq_mhz": "926.5"}, ("freq_mhz", "place", "ap_pw"))
        self.assertEqual((own["place"]["value"], own["passes"]["value"], own["ap_pw"]["value"]), ("-37.78701, 175.27930", True, "kettle on top"))
        self.assertEqual(float(self.a.st["board"]["settings"]["freq_mhz"]), 865.0)
        own = self.put({"wifi_ssid": "Whānau", "wifi_pw": "not so secret"})
        self.assertEqual((own["wifi_ssid"]["value"], own["wifi_pw"]["value"]), ("", ""))         # (joined, and neither is given back)

    def test_3_by_way_of_it(self):
        a, b = self.a, self.b
        self.ok(wait(lambda: a.st["link"]["on"] and b.st["link"]["on"]))
        for _ in range(4):              # (a beacon goes once and nobody acknowledges it)
            a.st.pop("aprs_beacon", None)
            a.pkt.add_cmd("aprs_beacon", {"ssid": 0, "wx": "off"})
            self.ok(wait(lambda: a.st["aprs_beacon"]["state"] == "sent"), a.st.get("aprs_beacon"))
            s = wait(lambda: [x for x in b.pkt.aprs_stations() if x["call"] == "RELAY1" and x.get("lat")], 5)
            if s:
                break
        self.assertLess(abs(self.ok(s)[0]["lat"] + 37.78701) + abs(s[0]["lon"] - 175.2793), 0.001)
        for x, y, to, me in ((a, b, "ZL2XYZ-9", "RELAY1"), (b, a, "RELAY1", "ZL2XYZ-9")):
            blob = bytes(random.randrange(256) for _ in range(5000))
            x.lnk.add("out", to, "text", "queued", text="From " + me, bytes=5 + len(me))
            mid = x.lnk.add("out", to, "file", "queued", name="a.bin", file=x.lnk.save_file("a.bin", blob), bytes=len(blob))
            self.ok(wait(lambda: x.lnk.msg(mid)["state"] == "delivered", 60), x.lnk.msg(mid))
            f = self.ok(wait(lambda: y.msgs(dir="in", kind="text", text="From " + me) and y.msgs(dir="in", name="a.bin")))[0]
            with open(y.lnk.path(f["file"]), "rb") as fh:
                self.assertEqual(fh.read(), blob)
        h = self.ok(wait(lambda: a.st["board"]["state"]["hears"]))
        self.assertEqual(h[0]["call"], "ZL2XYZ-9")


class Mail(unittest.TestCase):
    """A mail check-in between a tablet in the field and the home station, each with a T-Beam: mail_link.py's frames over
    the radios' own link"""

    SIM, SPEED, EXTRA, NEEDS, RELAY = SIM, SPEED, (), Two.NEEDS, False

    @classmethod
    def setUpClass(cls):
        needs(cls.SIM, cls.NEEDS)
        if cls.RELAY:
            needs(SIM_RELAY, cls.NEEDS)

    def test_a_check_in(self):
        import mail_format
        import mail_home
        import mail_store
        import test_mail_link
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = random.randrange(20000, 50000)
        if self.RELAY:
            self.addCleanup(Relay(tmp, p + 2, p, p + 1, self.SPEED).off)
        field = Station(tmp, "field", p, p + 2 if self.RELAY else p + 1, "ZL0TST-7", 0xA1B2C3D4E503, self.EXTRA, self.SIM, self.SPEED)
        self.addCleanup(field.unplug)
        home = Station(tmp, "home", p + 1, p + 2 if self.RELAY else p, "ZL0TST-10", 0xA1B2C3D4E504, ["--loss", "0.02", *self.EXTRA], self.SIM, self.SPEED)
        self.addCleanup(home.unplug)
        fm, hm = (mail_store.Store(os.path.join(s.dir, "mail")) for s in (field, home))
        fm.set_settings({"link": "70cm", "role": "field", "home_call": "ZL0TST-10"})
        hm.set_settings({"link": "70cm", "role": "home", "address": "radio@example.com", "name": "Sam"})
        hm.set_secret("abcd efgh ijkl mnop")
        hm.approve("mum@example.com")
        self.assertTrue(wait(lambda: field.st["link"]["on"] and home.st["link"]["on"]), field.log[-5:])
        photo = test_mail_link.webp()
        blob = mail_format.pack({"from": "ZL0TST-7", "to": ["mum@example.com"], "subject": "At the hut", "date": 1765930000,
                                 "approve": True, "text": "Made it, river was fine.",
                                 "atts": [{"name": "hut.webp", "kind": "photo", "data": photo}]})
        fm.add("out", rcpt=["mum@example.com"], subject="At the hut", body="Made it, river was fine.", blob=blob, bytes=len(blob),
               air_s=round(mail_format.air_s(len(blob)), 1), approve=1, atts=[{"name": "hut.webp", "kind": "photo", "bytes": len(photo)}],
               notes=[], state="out")
        mail_home.file_incoming(hm, test_mail_link.from_mum("Glad you're safe. Rain on Thursday.", "Weather").as_bytes())
        fm.add_cmd("checkin")
        self.assertTrue(wait(lambda: fm.get("checkin")["state"] in ("done", "failed", "stopped"), 120), field.log[-15:])
        ck = fm.get("checkin")
        self.assertEqual((ck["state"], ck["sent"], ck["got"]), ("done", 1, 1), (ck, field.log[-15:], home.log[-15:]))
        m, = hm.box("send")         # at home: ready to go on through Gmail, the photo as it was
        self.assertEqual((m["rcpt"], m["subject"]), (["mum@example.com"], "At the hut"))
        m = hm.msg(m["id"])
        with open(os.path.join(hm.folder_of(m["id"]), m["atts"][0]["file"]), "rb") as f:
            self.assertEqual(f.read(), photo)
        self.assertEqual([m["subject"] for m in fm.box("in")], ["Weather"])
        self.assertEqual((field.lnk.list(), home.lnk.list()), ([], []))     # none of it is a message on the link's page


class MailDeck(Mail):
    """... each with a T-Deck"""

    SIM, EXTRA, NEEDS = SIM_TDECK, ("--deck", "1"), TwoDecks.NEEDS


class MailThroughARelay(Mail):
    """... each with a T-Beam, and neither hears the other: by way of a relay"""

    SPEED, NEEDS, RELAY = 6, Relay.NEEDS, True


class MailP4(Mail):
    """... each with a T-Display P4"""

    SIM, SPEED, NEEDS = SIM_P4, 2, TwoP4.NEEDS


if __name__ == "__main__":
    unittest.main()
