#!/usr/bin/env python3
# test_mail_tlink.py - mail over the 70 cm link: the check-in of mail_link.py between a field station and a home
# station, its frames travelling as messages of the link (kind MAIL) through radio_tlink.py and a stand-in for the two
# radios' link data mode (test_radio_tlink.py's). Both ways, on a path that loses blocks, with a home station that
# isn't there, only when each station's callsign for mail is its radio's own, each within its time on the air, the
# owner's messages waiting for it, and left alone while mail is set to go another way.
#
#   python3 -m unittest discover -s tests

import os
import random
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
sys.path.insert(0, HERE)
import ax25  # noqa: E402
import link_store  # noqa: E402
import mail_format as mf  # noqa: E402
import mail_home  # noqa: E402
import mail_link  # noqa: E402
import mail_store  # noqa: E402
import radio_tlink  # noqa: E402
import test_mail_link as tml  # noqa: E402
import test_radio_tlink as trt  # noqa: E402
import tlink  # noqa: E402


class Station:
    """A Pi with its radio: its link store and driver, and its mail store as the panel has it"""

    def __init__(self, clock, air, folder, who, call, **mail):
        self.store = link_store.Store(os.path.join(folder, who))
        self.dir = os.path.join(folder, who + "-mail")
        self.mail = mail_store.Store(self.dir)
        self.mail.set_settings(dict({"link": "70cm"}, **mail))
        self.radio = trt.Radio(call, air)
        self.air_s = 0.0            # what its radio put on the air, by the bursts it took
        self.sends = []             # (when, kind, nblk, blen, dst)
        self.st, self.logs = {}, []
        self.clock = clock
        self.drv = radio_tlink.Driver(self.request, self.store, self.st.update, self.log, now=clock, wall=clock,
                                      link_error=trt.LinkError, mail_dir=self.dir)
        self.drv.reset("radio-" + who, ["LINK_DATA"])

    def request(self, cmd, payload=b""):
        r = self.radio.request(cmd, payload)
        if payload[0] == radio_tlink.OP_SEND and r and r[0] == radio_tlink.SEND_QUEUED:
            kind, _burst, _flags, nblk, blen = payload[1:6]
            self.air_s += tlink.burst_air_s(nblk, blen)
            self.sends.append((self.clock(), kind, nblk, blen, payload[6:].decode()))
        return r

    def log(self, *a):
        self.logs.append(" ".join(str(x) for x in a))

    def loop(self):
        self.drv.tick()
        for _ in range(4):
            if self.drv.due(self.clock()):
                self.drv.step(self.clock())

    def box(self, *boxes):
        return [self.mail.msg(m["id"]) for m in reversed(self.mail.box(*boxes))]

    def close(self):
        self.store.close()


class Bench(unittest.TestCase):
    FIELD, HOME = "ZL1ABC-7", "ZL1ABC-10"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = trt.Clock()
        self.air = trt.Air()
        self.air.clock = self.clock
        self.air.ack_after = 0.3
        self.field = Station(self.clock, self.air, self.tmp.name, "field", self.FIELD, role="field",
                             home_call="ZL1ABC-10")
        self.home = Station(self.clock, self.air, self.tmp.name, "home", self.HOME, role="home",
                            address="radio@example.com", name="Sam")
        self.home.mail.set_secret("abcd efgh ijkl mnop")
        self.home.mail.approve("mum@example.com")
        self.pis = [self.field, self.home]
        for p in self.pis:
            self.addCleanup(p.close)
        self.run_for(6)

    def run_for(self, seconds, until=None):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t = round(self.clock.t + 0.05, 2)
            for p in self.pis:
                p.loop()
            self.air.run()
            if until is not None and until():
                return True
        return until is None

    def write(self, to, subject, text, atts=()):
        blob = mf.pack({"from": "ZL1ABC-7", "to": to, "subject": subject, "date": 1765930000, "approve": True,
                        "text": text, "atts": list(atts)})
        return self.field.mail.add("out", rcpt=to, subject=subject, body=text, blob=blob, bytes=len(blob),
                                   air_s=round(mf.air_s(len(blob)), 1), approve=1,
                                   atts=[{"name": a["name"], "kind": a["kind"], "bytes": len(a["data"])}
                                         for a in atts], notes=[], state="out")

    def from_home(self, text, subject="From home"):
        mail_home.file_incoming(self.home.mail, tml.from_mum(text, subject).as_bytes())

    def checkin(self, seconds=900):
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(seconds, lambda: (self.field.mail.get("checkin") or {}).get("state") in (
            "done", "failed", "stopped") and self.field.drv.mail.s is None and self.home.drv.mail.s is None),
            self.field.mail.get("checkin"))
        self.run_for(1)
        return self.field.mail.get("checkin")


class TestCheckinOverTheLink(Bench):
    def test_both_ways(self):
        photo = tml.webp()
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx")
        self.write(["dad@example.org"], "Photo from the top", "The view from the summit.",
                   atts=[{"name": "summit.webp", "kind": "photo", "data": photo}])
        self.from_home("Glad you're safe. Rain coming Thursday.", "Weather")
        self.from_home("The dog says hi.", "Dog")
        # Nothing on the air until the field checks in. The home's radio is in data mode for mail, though the link
        # is off for its owner there; the field's isn't in data mode at all
        self.run_for(20)
        self.assertEqual((self.field.sends, self.home.sends), ([], []))
        self.assertTrue(self.home.radio.on)
        self.assertFalse(self.field.radio.on)
        self.assertEqual((self.home.st["link"]["mail"], self.home.store.settings()["on"]), (True, False))

        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["to_send"], ck["got"], ck["to_get"]), (2, 2, 2, 2))
        # Every burst was a DATA burst to the other station's radio, by its callsign: acknowledged, not broadcast
        self.assertLess(self.field.sends[0][0], self.home.sends[0][0])         # the field spoke first
        self.assertEqual({(k, d) for _, k, _, _, d in self.field.sends}, {(1, self.HOME)})
        self.assertEqual({(k, d) for _, k, _, _, d in self.home.sends}, {(1, self.FIELD)})
        # Each station inside its time on the air, and inside what its own count says
        for pi in self.pis:
            self.assertLessEqual(pi.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.field.air_s, ck["tx_s"] + 0.05)
        # What came, each end
        sent = self.home.box("send")
        self.assertEqual([(m["rcpt"], m["subject"]) for m in sent],
                         [(["mum@example.com"], "At the hut"), (["dad@example.org"], "Photo from the top")])
        with open(os.path.join(self.home.mail.folder_of(sent[1]["id"]), sent[1]["atts"][0]["file"]), "rb") as f:
            self.assertEqual(f.read(), photo)
        got = self.field.box("in")
        self.assertEqual(sorted(m["subject"] for m in got), ["Dog", "Weather"])
        self.assertEqual(self.field.box("out"), [])
        # Nothing of it is a message of the link's own page, either end
        self.assertEqual((self.field.store.list(), self.home.store.list()), ([], []))
        # Afterwards the field's radio is let go of again: data mode was on for the check-in alone
        self.run_for(40)
        self.assertFalse(self.field.radio.on)
        self.assertTrue(self.home.radio.on)

    def test_counted_its_own_way(self):
        svc = self.field.drv.mail
        self.assertEqual((svc.link, svc.frame_air_s, svc.frame_s), ("70cm", tlink.mail_air_s, tlink.MAIL_FRAME_S))
        # A full piece's frame is three blocks in one burst: its lead-in and header, then 3 x 1.048 s
        full = mf.AX25_HEAD + mail_link.HEAD_LEN + 4 + mf.PIECE
        self.assertAlmostEqual(tlink.mail_air_s(full), tlink.burst_air_s(3, 127))
        self.assertGreater(tlink.mail_air_s(full), mf.frame_air_s(full))       # slower than packet, a frame for a frame
        self.assertGreater(tlink.MAIL_FRAME_S, tlink.mail_air_s(full) + 2.0)    # ... and its acknowledgement and gap
        # What a station's radio sends for a check-in is what the service counted
        self.write(["mum@example.com"], "Long one", "All good here. " * 90)
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertAlmostEqual(self.field.air_s, ck["tx_s"], delta=0.11)

    def test_a_path_that_loses_blocks(self):
        rng = random.Random(7)
        self.air.lose = lambda src, burst, i: rng.random() < 0.2
        text = "Day %d: fine, light westerly, river low, hut warm. " * 20 % tuple(range(20))
        self.write(["mum@example.com"], "The week", text)
        self.from_home("All well here. " * 40, "News")
        ck = self.checkin(1500)
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["got"]), (1, 1))
        self.assertEqual(self.home.box("send")[0]["body"].strip(), text.strip())
        # The bursts sent again are on the air too, and counted: more than the frames alone would be
        self.assertLessEqual(self.field.air_s, ck["tx_s"] + 0.05)
        self.assertLessEqual(self.field.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.home.air_s, mf.CHECKIN_AIR_S)

    def test_the_most_a_check_in_takes(self):
        # More than fits: each station stops inside its time on the air, and the rest waits for the next check-in
        # (a frame takes longer here than by packet, so fewer fit: small photos, to see several go and some wait)
        for k in range(6):
            self.write(["mum@example.com"], "Photo %d" % k, "One more from the tops.",
                       atts=[{"name": "p%d.webp" % k, "kind": "photo", "data": os.urandom(1500)}])
        ck = self.checkin(3000)
        self.assertIn(ck["state"], ("done", "stopped"), ck)
        self.assertTrue(1 < ck["sent"] < 6, ck)
        self.assertLessEqual(self.field.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.home.air_s, mf.CHECKIN_AIR_S)
        self.assertGreater(self.field.air_s, 100)
        self.assertEqual(len(self.field.box("out")), 6 - ck["sent"])

    def test_the_time_on_the_air_is_kept_when_bursts_go_again(self):
        # Half the blocks lost: the link sends bursts again and again. The check-in still ends inside its time
        rng = random.Random(3)
        self.air.lose = lambda src, burst, i: rng.random() < 0.5
        for k in range(4):
            self.write(["mum@example.com"], "Photo %d" % k, "One more from the tops.",
                       atts=[{"name": "p%d.webp" % k, "kind": "photo", "data": os.urandom(4500)}])
        ck = self.checkin(3000)
        self.assertIn(ck["state"], ("done", "stopped", "failed"), ck)
        self.assertLessEqual(self.field.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.home.air_s, mf.CHECKIN_AIR_S)

    def test_a_short_time_on_the_air_is_kept_to_the_second(self):
        # 40 s for a check-in, and a path that loses most blocks: whatever goes again, neither station's radio is on
        # the air longer than the check-in's time, and the field says why it stopped
        self.field.mail.set_settings({"checkin_s": 40})
        self.home.mail.set_settings({"checkin_s": 40})
        rng = random.Random(11)
        self.air.lose = lambda src, burst, i: rng.random() < 0.7
        self.write(["mum@example.com"], "The week", "Fine all week. " * 200)
        ck = self.checkin(1500)
        self.assertIn(ck["state"], ("failed", "stopped", "done"), ck)
        self.assertLessEqual(self.field.air_s, 40.0 + 1e-6)
        self.assertLessEqual(self.home.air_s, 40.0 + 1e-6)
        self.assertLessEqual(self.field.air_s, ck["tx_s"] + 0.05)

    def test_the_home_station_isnt_there(self):
        self.home.radio.on_channel = False
        self.write(["mum@example.com"], "Hello", "Anyone home?")
        ck = self.checkin(600)
        self.assertEqual(ck["state"], "failed", ck)
        self.assertIn("didn't acknowledge on the 70 cm link", ck["error"])
        self.assertEqual(len(self.field.box("out")), 1)                         # still to go, next time
        self.assertLess(self.field.air_s, 30)                                   # the hello a few times, no more
        self.assertEqual(self.home.sends, [])
        self.run_for(40)
        self.assertFalse(self.field.radio.on)

    def test_what_a_check_in_needs(self):
        # Each station's callsign for mail has to be its radio's own: that is how the radios find each other
        self.field.mail.set_settings({"field_ssid": 9})
        ck = self.checkin(60)
        self.assertEqual(ck["state"], "failed", ck)
        self.assertIn("this station's SSID for mail makes it ZL1ABC-9, but its radio is ZL1ABC-7", ck["error"])
        self.assertEqual(self.field.sends, [])
        self.field.mail.set_settings({"field_ssid": 7})
        # The radio on the link's channel
        self.field.radio.on_channel = False
        ck = self.checkin(60)
        self.assertEqual(ck["state"], "failed", ck)
        self.assertIn("Put the radio on the link's channel: 432.650 MHz", ck["error"])
        self.field.radio.on_channel = True
        # A radio with no callsign
        self.field.radio.call = ""
        ck = self.checkin(60)
        self.assertEqual(ck["state"], "failed", ck)
        self.assertIn("no callsign", ck["error"])
        self.field.radio.call = self.FIELD
        self.assertEqual(self.field.sends, [])
        # And then it goes (the Pi has asked the radio who it is again by then)
        self.run_for(6)
        self.assertEqual(self.checkin()["state"], "done")

    def test_the_home_says_when_its_callsign_doesnt_match(self):
        self.home.mail.set_settings({"home_ssid": 11})
        self.run_for(6)
        self.assertIn("this station's SSID for mail makes it ZL1ABC-11, but its radio is ZL1ABC-10",
                      self.home.st["link"]["note"])
        self.home.mail.set_settings({"home_ssid": 10})
        self.run_for(6)
        self.assertIsNone(self.home.st["link"]["note"])

    def test_only_a_check_in_of_the_owners_stations(self):
        # A stranger's check-in, addressed to the home's radio by its callsign: heard, not answered
        other = Station(self.clock, self.air, self.tmp.name, "other", "ZL9XYZ-7", role="field", home_call="ZL1ABC-10")
        self.addCleanup(other.close)
        self.pis.append(other)
        self.run_for(6)
        other.mail.put("checkin", None)
        other.mail.add_cmd("checkin")
        self.run_for(120, lambda: (other.mail.get("checkin") or {}).get("state") in ("done", "failed", "stopped"))
        self.assertEqual((other.mail.get("checkin") or {}).get("state"), "failed", other.mail.get("checkin"))
        self.assertEqual(self.home.sends, [])
        self.assertIsNone(self.home.drv.mail.s)

    def test_messages_and_files_wait_for_the_check_in(self):
        for p in self.pis:
            p.store.set_settings({"on": True})
        self.run_for(3)
        self.write(["mum@example.com"], "The week", "Fine all week. " * 120)
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(60, lambda: self.field.drv.mail.busy()))
        mid = self.field.store.add("out", self.HOME, "text", "queued", text="After the mail", bytes=14)
        early = []

        def watch():
            if self.field.drv.mail.busy() and self.field.store.msg(mid)["state"] != "queued":
                early.append(self.clock.t)                      # it went while the check-in was under way
            return (self.field.mail.get("checkin") or {}).get("state") == "done"
        self.assertTrue(self.run_for(900, watch), self.field.mail.get("checkin"))
        self.assertEqual(early, [])                             # the check-in first
        self.assertTrue(self.run_for(60, lambda: self.field.store.msg(mid)["state"] == "delivered"))
        self.assertEqual([m["text"] for m in self.home.store.list() if m["dir"] == "in"], ["After the mail"])

    def test_the_link_turned_off_under_a_check_in(self):
        for p in self.pis:
            p.store.set_settings({"on": True})
        self.run_for(3)
        self.write(["mum@example.com"], "The week", "Fine all week. " * 120)
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(60, lambda: self.field.drv.mail.busy()))
        self.field.store.set_settings({"on": False})            # the owner's link off: the check-in goes on
        self.assertTrue(self.run_for(900, lambda: (self.field.mail.get("checkin") or {}).get("state") == "done"),
                        self.field.mail.get("checkin"))
        self.run_for(40)
        self.assertFalse(self.field.radio.on)                   # and then data mode with it

    def test_mail_another_way_leaves_the_link_alone(self):
        for p in self.pis:
            p.mail.set_settings({"link": "fm"})
        self.run_for(40)
        self.assertFalse(self.home.radio.on)                    # no data mode for mail
        self.field.mail.add_cmd("checkin")
        self.run_for(10)
        self.assertEqual(self.field.mail.take_cmds(), [("checkin", None)])     # packet radio's to take, not ours
        self.assertEqual((self.field.sends, self.home.sends), ([], []))
        # A mail frame that comes over the link anyway is left alone
        me, home = ("ZL1ABC", 7), ("ZL1ABC", 10)
        hello = ax25.encode(ax25.Frame(home, me, 0x03, mail_link.MAGIC + bytes([1]) + b"H" + bytes(4), pid=0xF0))
        self.field.store.set_settings({"on": True})
        self.home.store.set_settings({"on": True})
        self.run_for(3)
        self.field.drv.mail_out.append(hello)
        self.run_for(10)
        self.assertEqual(self.home.sends, [])
        self.assertIsNone(self.home.drv.mail.s)

    def test_over_the_link_a_check_in_goes_directly(self):
        self.field.mail.set_settings({"relay": "always", "relay_call": "ZL1ABC-2"})
        self.write(["mum@example.com"], "Hello", "Straight there.")
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", None))


if __name__ == "__main__":
    unittest.main()
