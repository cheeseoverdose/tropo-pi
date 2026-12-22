#!/usr/bin/env python3
# test_mail_dgram.py - mail over DMR data: the check-in of mail_link.py between a field station and a home station,
# its frames travelling as unconfirmed datagrams through radio_dgram.py and a stand-in for the two radios' data mode
# (test_radio_dgram.py's). Both ways, on a path that loses frames, with a home station that isn't there, on a channel
# that can't send, only between the owner's own two stations, each within its 2.5 minutes on the air, and left alone
# while mail is set to go by FM packet.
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
import dmr_link  # noqa: E402
import dmr_store  # noqa: E402
import mail_format as mf  # noqa: E402
import mail_home  # noqa: E402
import mail_link  # noqa: E402
import mail_store  # noqa: E402
import radio_dgram  # noqa: E402
import test_mail_link as tml  # noqa: E402
import test_radio_dgram as trd  # noqa: E402

F_ID, H_ID, X_ID = 5300007, 5300010, 5300099


class Station:
    """A Pi with its radio: its DMR data store and driver, and its mail store as the panel has it"""

    def __init__(self, clock, radio, folder, who, peer_id, **mail):
        self.radio = radio
        self.store = dmr_store.Store(os.path.join(folder, who))
        self.store.set_settings({"peer_id": peer_id})
        self.dir = os.path.join(folder, who + "-mail")
        self.mail = mail_store.Store(self.dir)
        self.mail.set_settings(dict({"link": "dmr"}, **mail))
        self.st, self.logs = {}, []
        self.drv = radio_dgram.Driver(radio.request, self.store, self.st.update, self.log, now=clock.now,
                                      wall=clock.wall, link_error=trd.LinkError, no_answer=trd.NoAnswer,
                                      mail_dir=self.dir)
        self.drv.reset("radio-" + who, ["DMR", "DEBUGLINK", "HOST_DGRAM"])

    def log(self, *a):
        self.logs.append(" ".join(str(x) for x in a))

    def loop(self, clock):
        self.drv.tick()
        if self.drv.due(clock.t):
            self.drv.step(clock.t)

    def box(self, *boxes):
        return [self.mail.msg(m["id"]) for m in reversed(self.mail.box(*boxes))]


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = trd.Clock()
        self.rf = trd.FakeRadio(self.clock, F_ID, "ZL1ABC")
        self.rh = trd.FakeRadio(self.clock, H_ID, "ZL1ABC")
        self.rf.others[H_ID], self.rh.others[F_ID] = self.rh, self.rf
        self.field = Station(self.clock, self.rf, self.tmp.name, "field", H_ID, role="field", home_call="ZL1ABC-10")
        self.home = Station(self.clock, self.rh, self.tmp.name, "home", F_ID, role="home",
                            address="radio@example.com", name="Sam")
        self.home.mail.set_secret("abcd efgh ijkl mnop")
        self.home.mail.approve("mum@example.com")
        self.pis = [self.field, self.home]
        self.run_for(6)

    def run_for(self, seconds, until=None):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t = round(self.clock.t + 0.05, 2)
            for r in (self.rf, self.rh):
                r.tick()
            for p in self.pis:
                p.loop(self.clock)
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

    def checkin(self, seconds=600):
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(seconds, lambda: (self.field.mail.get("checkin") or {}).get("state") in (
            "done", "failed", "stopped") and self.field.drv.mail.s is None and self.home.drv.mail.s is None),
            self.field.mail.get("checkin"))
        self.run_for(1)
        return self.field.mail.get("checkin")

    def frames(self, radio):
        """The mail frames a radio put on the air, as packet radio would carry them"""
        out = []
        for _, payload, _ in radio.on_air:
            line, _, body = payload.partition(b"\n")
            self.assertEqual(line, b"ZL1ABC TP1 E")         # our callsign first, in plain text, then what it is
            out.append(ax25.decode(body))
        return out

    def overlaps(self):
        return [(x, y) for x in self.rf.spans for y in self.rh.spans if x[0] < y[1] and y[0] < x[1]]


class TestCheckinOverDmr(Bench):
    def test_both_ways(self):
        photo = tml.webp()
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx")
        self.write(["dad@example.org"], "Photo from the top", "The view from the summit.",
                   atts=[{"name": "summit.webp", "kind": "photo", "data": photo}])
        self.from_home("Glad you're safe. Rain coming Thursday.", "Weather")
        self.from_home("The dog says hi.", "Dog")
        # Nothing on the air until the field checks in. The home's radio is in data mode for mail, though DMR data
        # is off for its owner there; the field's isn't in data mode at all
        self.run_for(20)
        self.assertEqual((self.rf.on_air, self.rh.on_air), ([], []))
        self.assertTrue(self.rh.on)
        self.assertFalse(self.rf.on)
        self.assertEqual((self.home.st["dmr"]["mail"], self.home.store.settings()["on"]), (True, False))

        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["to_send"], ck["got"], ck["to_get"]), (2, 2, 2, 2))
        ff, hf = self.frames(self.rf), self.frames(self.rh)
        self.assertLess(self.rf.spans[0][0], self.rh.spans[0][0])      # the field spoke first
        for f in ff:
            self.assertEqual((f.src, f.dst, f.kind(), f.digis), (("ZL1ABC", 7), ("ZL1ABC", 10), "UI", []))
        for f in hf:
            self.assertEqual((f.src, f.dst), (("ZL1ABC", 10), ("ZL1ABC", 7)))
        self.assertIn(b"Tropo Pi mail check-in, ZL1ABC-7 to ZL1ABC-10. Format: github.com/", ff[0].info)
        self.assertEqual(mail_link.parse(ff[-1].info)["kind"], mail_link.BYE)
        # Every frame went to the other station's radio alone, unconfirmed: on the air once, nothing answered for it
        self.assertEqual({d for d, _, _ in self.rf.on_air}, {H_ID})
        self.assertEqual({d for d, _, _ in self.rh.on_air}, {F_ID})
        self.assertEqual({t for _, _, t in self.rf.on_air + self.rh.on_air}, {1})
        self.assertEqual(self.overlaps(), [])                           # each waited its turn
        # Each station inside its 2.5 minutes, and inside what its own count says (the count is the most a frame
        # can take: alone in its transmission, with the whole UDP header)
        for pi, radio in ((self.field, self.rf), (self.home, self.rh)):
            self.assertLessEqual(radio.air_ms / 1000.0, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rf.air_ms / 1000.0, ck["tx_s"] + 0.05)
        # What came, each end
        sent = self.home.box("send")
        self.assertEqual([(m["rcpt"], m["subject"]) for m in sent],
                         [(["mum@example.com"], "At the hut"), (["dad@example.org"], "Photo from the top")])
        with open(os.path.join(self.home.mail.folder_of(sent[1]["id"]), sent[1]["atts"][0]["file"]), "rb") as f:
            self.assertEqual(f.read(), photo)
        got = self.field.box("in")
        self.assertEqual(sorted(m["subject"] for m in got), ["Dog", "Weather"])
        self.assertEqual(self.field.box("out"), [])
        # Afterwards the field's radio is let go of again: data mode was on for the check-in alone
        self.run_for(40)
        self.assertFalse(self.rf.on)
        self.assertTrue(self.rh.on)

    def test_faster_than_packet_and_counted_its_own_way(self):
        # The same email costs less air than by packet: a piece's frame is 1.7 s here, 2.1 s there
        svc = self.field.drv.mail
        self.assertEqual((svc.link, svc.frame_air_s), ("dmr", dmr_link.mail_air_s))
        self.assertLess(svc.email_air_s(6000), 0.87 * mf.air_s(6000))
        self.assertAlmostEqual(dmr_link.mail_air_s(262), 29 * 0.06)
        # A frame here is never longer on the air than its count: the stand-in sends them as the radio would
        self.write(["mum@example.com"], "Long one", "All good here. " * 90)
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        for (a, b), (_, payload, _) in zip(self.rf.spans, self.rf.on_air):
            self.assertLessEqual(b - a, dmr_link.mail_air_s(len(payload.partition(b"\n")[2])) + 1e-6)

    def test_a_path_that_loses_frames(self):
        rng = random.Random(7)
        self.rf.rng = self.rh.rng = rng
        self.rf.p_loss = self.rh.p_loss = 0.25
        text = "Day %d: fine, light westerly, river low, hut warm. " * 20 % tuple(range(20))
        self.write(["mum@example.com"], "The week", text)
        self.from_home("All well here. " * 40, "News")
        ck = self.checkin(900)
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["got"]), (1, 1))
        self.assertEqual(self.home.box("send")[0]["body"].strip(), text.strip())
        self.assertLessEqual(self.rf.air_ms / 1000.0, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rh.air_ms / 1000.0, mf.CHECKIN_AIR_S)
        self.assertEqual(self.overlaps(), [])

    def test_the_most_a_check_in_takes(self):
        # More than fits: each station stops inside its 2.5 minutes, and the rest waits for the next check-in
        for k in range(6):
            self.write(["mum@example.com"], "Photo %d" % k, "One more from the tops.",
                       atts=[{"name": "p%d.webp" % k, "kind": "photo", "data": os.urandom(4500)}])
        ck = self.checkin(1500)
        self.assertIn(ck["state"], ("done", "stopped"), ck)
        self.assertTrue(0 < ck["sent"] < 6, ck)
        self.assertLessEqual(self.rf.air_ms / 1000.0, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rh.air_ms / 1000.0, mf.CHECKIN_AIR_S)
        self.assertGreater(self.rf.air_ms / 1000.0, 100)
        self.assertEqual(len(self.field.box("out")), 6 - ck["sent"])

    def test_the_home_station_isnt_there(self):
        self.rh.deaf = True
        self.write(["mum@example.com"], "Hello", "Anyone?")
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertIn("No answer from the home station", ck["error"])
        self.assertLess(self.rf.air_ms / 1000.0, 12)            # the hello, four times: no more
        self.assertEqual(self.rh.on_air, [])
        self.assertEqual(len(self.field.box("out")), 1)         # it waits for the next check-in

    def test_what_a_check_in_needs(self):
        self.write(["mum@example.com"], "Hello", "Hi")
        self.rf.deny = radio_dgram.CH_NOT_DMR
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertIn("isn't on a DMR channel", ck["error"])
        self.assertIn("mail over DMR data needs a DMR simplex channel", ck["error"])
        self.rf.deny = 0
        self.field.store.set_settings({"peer_id": ""})
        ck = self.checkin()
        self.assertIn("Set your home station's DMR ID first", ck["error"])
        self.field.store.set_settings({"peer_id": H_ID})
        self.assertEqual(self.rf.on_air, [])
        self.assertEqual(self.checkin()["state"], "done")

    def test_only_between_the_owners_two_stations(self):
        # A hello from another radio, or under another callsign, is not answered: the home stays silent
        self.write(["mum@example.com"], "Hello", "Hi")
        self.home.store.set_settings({"peer_id": X_ID})         # the home's other station is another radio
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertEqual(self.rh.on_air, [])
        self.home.store.set_settings({"peer_id": F_ID})
        self.rf.call = "ZL2XYZ"                                 # the field's radio under another callsign
        self.field.mail.set_settings({"home_call": "ZL2XYZ-10"})
        self.run_for(6)
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertEqual(self.rh.on_air, [])
        # The home that doesn't answer (the owner's switch) hears and stays silent too
        self.rf.call = "ZL1ABC"
        self.field.mail.set_settings({"home_call": "ZL1ABC-10"})
        self.home.mail.set_settings({"answer": False})
        self.run_for(6)
        self.assertEqual(self.checkin()["state"], "failed")
        self.assertEqual(self.rh.on_air, [])
        self.assertFalse(self.rh.on)                            # ... and has no need of data mode

    def test_messages_and_files_wait_for_the_check_in(self):
        self.field.store.set_settings({"on": True})
        self.home.store.set_settings({"on": True})
        self.run_for(3)
        self.write(["mum@example.com"], "Hello", "Hi " * 300)
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(30, lambda: self.field.drv.mail.busy()))
        mid = self.field.store.add("out", H_ID, "text", "queued", text="after the mail", bytes=14)
        self.assertTrue(self.run_for(600, lambda: self.field.drv.mail.s is None and self.home.drv.mail.s is None))
        self.assertEqual(self.field.mail.get("checkin")["state"], "done")
        kinds = [p.split(b"\n")[0].split()[2] for _, p, _ in self.rf.on_air]
        self.assertNotIn(b"M", kinds)                           # nothing but mail frames while it ran
        self.assertTrue(self.run_for(60, lambda: self.field.store.msg(mid)["state"] == "received"))
        # ... and a check-in isn't started while a file is going
        big = self.field.store.add("out", H_ID, "file", "queued", name="x.bin", ftype="B", bytes=3000, pieces=7,
                                   file=self.field.store.save_file("x.bin", os.urandom(3000)))
        self.assertTrue(self.run_for(30, lambda: self.field.store.msg(big)["state"] == "sending"))
        self.write(["mum@example.com"], "Again", "Hi")
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertIn("check in when it is done", ck["error"])
        self.assertTrue(self.run_for(120, lambda: self.field.store.msg(big)["state"] == "received"))


    def test_dmr_data_turned_off_under_a_check_in(self):
        # The owner's switch is for messages and files: turned off mid check-in, the check-in goes on to its end
        self.field.store.set_settings({"on": True})
        self.run_for(3)
        self.write(["mum@example.com"], "Long", "One more from the tops.",
                   atts=[{"name": "p.webp", "kind": "photo", "data": os.urandom(4000)}])
        waiting = self.field.store.add("out", H_ID, "text", "queued", text="behind the mail", bytes=15)
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.run_for(30, lambda: (self.field.mail.get("checkin") or {}).get("state") == "exchanging"))
        self.field.store.set_settings({"on": False})
        self.assertTrue(self.run_for(600, lambda: self.field.drv.mail.s is None and self.home.drv.mail.s is None))
        self.assertEqual(self.field.mail.get("checkin")["state"], "done")
        self.assertEqual(len(self.home.box("send")), 1)
        m = self.field.store.msg(waiting)                       # what waited for DMR data failed, saying why
        self.assertEqual((m["state"], m["error"]), ("failed", "DMR data was turned off"))
        self.run_for(40)
        self.assertFalse(self.rf.on)


class TestWhichWay(Bench):
    def test_mail_by_packet_leaves_dmr_alone(self):
        # Set to go by FM packet (as it is unless changed): the DMR side takes no command, answers no frame and
        # keeps no data mode on. The command stays for packet radio's side to take
        for p in self.pis:
            p.mail.set_settings({"link": "fm"})
        self.run_for(40)
        self.assertFalse(self.rh.on)
        self.write(["mum@example.com"], "Hello", "Hi")
        self.field.mail.add_cmd("checkin")
        self.run_for(20)
        self.assertEqual((self.rf.on_air, self.rh.on_air), ([], []))
        self.assertEqual(self.field.mail.take_cmds(), [("checkin", None)])
        # ... and packet radio's side, the other way round: with mail set to DMR it takes none
        fm = mail_link.Service([].append, self.field.dir, now=self.clock.now, wall=self.clock.wall)
        self.assertEqual((fm.link, fm.frame_air_s), ("fm", mf.frame_air_s))
        self.field.mail.add_cmd("checkin")
        self.assertEqual(fm.take_cmds(), [("checkin", None)])
        self.field.mail.set_settings({"link": "dmr"})
        self.field.mail.add_cmd("checkin")
        self.assertEqual(fm.take_cmds(), [])
        self.assertFalse(fm.wants_packet())
        self.assertEqual(self.field.mail.take_cmds(), [("checkin", None)])
        with self.assertRaises(ValueError):
            self.field.mail.set_settings({"link": "carrier pigeon"})
        # A relay passes packets on, on FM: the setting left at DMR data from the Pi's days as a field station
        # doesn't stop it
        self.field.mail.set_settings({"role": "relay", "home_call": "ZL1ABC-10", "field_call": "ZL1ABC-7"})
        self.assertEqual(self.field.mail.settings()["link"], "dmr")
        self.assertTrue(fm.active() and fm.wants_packet())
        self.assertFalse(self.field.drv.mail.active() or self.field.drv.mail.wants_packet())

    def test_over_dmr_a_check_in_goes_directly(self):
        # The relay passes on packets on FM: with it set, a check-in over DMR data still goes straight home
        self.field.mail.set_settings({"relay": "always", "relay_call": "ZL1ABC-2"})
        self.write(["mum@example.com"], "Hello", "Hi")
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual({tuple(f.digis) for f in self.frames(self.rf)}, {()})


if __name__ == "__main__":
    unittest.main()
