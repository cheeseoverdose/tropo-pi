# A LilyGO radio on the USB cable, end to end: two T-Beam Supremes as the firmware's own code runs them on a computer
# (Tropo Deck's host/cable_sim.c: its cable, link, APRS, navigation and settings, with a serial port each and a pretend
# air between them), and the Pi's own radio service (radio_link.RadioLink) on each: found, the GPS copied, settings
# read and changed, APRS beacons and messages, texts, files and mail over the link, packet radio, and the plug pulled.
# Run with TROPO_DECK_SIM=<Tropo Deck>/host/build/cable-sim (make -C host build/cable-sim there); left out without it
import binascii
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
os.environ["TROPO_ON_BATTERY"] = "1"
import gps_store      # noqa: E402
import link_store     # noqa: E402
import packet_store   # noqa: E402
import radio_link     # noqa: E402
import tlink          # noqa: E402

SIM = os.environ.get("TROPO_DECK_SIM")
SPEED = 12              # the radios' clock, and the air, run this many times as fast


class Station:
    """A T-Beam and the Pi (or the tablet) on its cable"""

    def __init__(self, folder, name, port, to, call, chip, extra=()):
        self.dir = os.path.join(folder, name)
        os.makedirs(self.dir)
        self.tty = os.path.join(self.dir, "tty")
        self.args = [SIM, "--port", self.tty, "--air", str(port), "--to", str(to), "--call", call, "--speed", str(SPEED),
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


@unittest.skipUnless(SIM and os.path.exists(SIM), "needs TROPO_DECK_SIM: Tropo Deck's cable-sim")
class Two(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        p = random.randrange(20000, 50000)
        cls.a = Station(cls.tmp, "a", p, p + 1, "ZL0TST-7", 0xA1B2C3D4E501)
        cls.b = Station(cls.tmp, "b", p + 1, p, "ZL2XYZ-9", 0xA1B2C3D4E502, ["--loss", "0.02"])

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
        self.assertEqual((r["board"], r["radio"], r["lily"]), ("T-BEAM-SUPREME", "SX1262, 865 MHz", True))
        self.assertTrue(r["id"].endswith("a1b2c3d4e501"))
        b = self.ok(wait(lambda: a.st["board"]["settings"] and a.st["board"]["state"] and a.st["board"]))
        self.assertEqual((b["settings"]["board"], b["settings"]["call"], b["settings"]["freq_mhz"]),
                         ("LilyGO T-Beam Supreme", "ZL0TST", "865.0000"))
        self.assertEqual(b["settings"]["freq_ranges"], [[864.25, 867.75], [915.25, 927.75]])
        self.assertEqual((b["state"]["gps_name"], b["state"]["southpan"]), ("u-blox M10 SPG 5.10", True))
        self.assertIn("the battery isn't charged from the cable", a.said())        # this end runs on a battery
        st = self.ok(wait(lambda: a.st["link"] if a.st["link"]["on"] else None))
        self.assertEqual((st["whole"], st["hz"], st["call"], st["note"]), (True, 865000000, "ZL0TST-7", None))
        # what only a DM-32UV has says so by itself
        self.ok(wait(lambda: a.st["sstv"] == {"supported": False}))
        self.assertFalse(a.st["voice"]["supported"])

    def test_2_gps(self):
        a = self.a
        self.ok(wait(lambda: a.st["gps"]["state"] == "up to date" and a.gps.summary()["points"] > 20, 40), a.st.get("gps"))
        fix = a.st["gps"]["info"]["fix"]
        self.assertLess(abs(fix["lat"] + 37.662), 0.01)
        self.assertEqual(fix["sats"], 14)
        self.assertLess(abs(fix["time"] - time.time()), 3600)

    def test_3_settings(self):
        a = self.a
        self.ok(wait(lambda: a.st["board"]["settings"]))
        a.pkt.add_cmd("board_set", {"power_dbm": 14, "beacon_text": "On the tops", "freq_mhz": "869.5", "ssid": 7,
                                    "usb_charge": False})
        r = self.ok(wait(lambda: a.st["board"]["result"]))
        self.assertEqual([x["field"] for x in r["refused"]], ["freq_mhz"])
        self.assertIn("864.25 to 867.75", r["refused"][0]["why"])
        s = a.st["board"]["settings"]
        self.assertEqual((s["power_dbm"], s["beacon_text"], s["freq_mhz"]), (14, "On the tops", "865.0000"))
        # both moved to another channel and back, as the link's page does it
        for hz in (866000000, 865000000):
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


@unittest.skipUnless(SIM and os.path.exists(SIM), "needs TROPO_DECK_SIM: Tropo Deck's cable-sim")
class Mail(unittest.TestCase):
    """A mail check-in between a tablet in the field and the home station, each with a T-Beam: mail_link.py's frames over
    the radios' own link"""

    def test_a_check_in(self):
        import mail_format
        import mail_home
        import mail_store
        import test_mail_link
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = random.randrange(20000, 50000)
        field = Station(tmp, "field", p, p + 1, "ZL0TST-7", 0xA1B2C3D4E503)
        self.addCleanup(field.unplug)
        home = Station(tmp, "home", p + 1, p, "ZL0TST-10", 0xA1B2C3D4E504, ["--loss", "0.02"])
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


if __name__ == "__main__":
    unittest.main()
