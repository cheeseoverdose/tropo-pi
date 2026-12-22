#!/usr/bin/env python3
# test_mail_relay.py - email over the radio through a relay (pi/mail_link.py): three Pis, each with its radio, where
# the field and the home station can't hear each other and a third, on a hill between them, passes their check-in on.
# Both ways with a photo; a channel that loses frames; each station's time on the air, the relay's within the same
# 2.5 minutes; the relay quiet but inside a check-in its field station started; auto trying direct, then the relay,
# and going direct again once each station hears the other; and the settings.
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
import mail_format as mf  # noqa: E402
import mail_home  # noqa: E402
import mail_link  # noqa: E402
import mail_store  # noqa: E402
import test_mail_link as tml  # noqa: E402
import test_radio_packet as trp  # noqa: E402

FIELD, RELAY, HOME = ("ZL1ABC", 7), ("ZL1ABC", 2), ("ZL1ABC", 10)
APART = {"field": {"relay"}, "relay": {"field", "home"}, "home": {"relay"}}       # field and home out of range
TOGETHER = {"field": {"relay", "home"}, "relay": {"field", "home"}, "home": {"relay", "field"}}


class RelayBench(tml.Bench):
    hear = APART
    field_relay = "always"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = trp.Clock()
        self.rf = tml.AirRadio(self.clock, "ZL1ABC-7")
        self.rr = tml.AirRadio(self.clock, "ZL1ABC-2")
        self.rh = tml.AirRadio(self.clock, "ZL1ABC-10")
        self.radios = {"field": self.rf, "relay": self.rr, "home": self.rh}
        self.within(self.hear)
        self.field = tml.MailPi(self.clock, self.rf, self.tmp.name, "field", role="field", home_call="ZL1ABC-10",
                                relay=self.field_relay, relay_call="ZL1ABC-2")
        self.relay = tml.MailPi(self.clock, self.rr, self.tmp.name, "relay", role="relay", home_call="ZL1ABC-10")
        self.home = tml.MailPi(self.clock, self.rh, self.tmp.name, "home", role="home", address="radio@example.com",
                               name="Sam")
        self.home.mail.set_secret("abcd efgh ijkl mnop")
        self.home.mail.approve("mum@example.com")
        self.pis = (self.field, self.relay, self.home)
        self.run_for(6)

    def within(self, hear):
        for k, r in self.radios.items():
            r.others = [self.radios[o] for o in hear[k]]

    def tearDown(self):
        for p in self.pis:
            p.store.close()
            p.mail.close()
        self.tmp.cleanup()

    def run_for(self, seconds, step=0.1):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            for p in self.pis:
                p.loop(self.clock)
            for r in self.radios.values():
                r.tick()

    def checkin(self, seconds=600):
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.until(lambda: (self.field.mail.get("checkin") or {}).get("state") in (
            "done", "failed", "stopped") and all(p.drv.mail.s is None for p in (self.field, self.home)), seconds),
            self.field.mail.get("checkin"))
        self.run_for(3)
        return self.field.mail.get("checkin")

    def overlaps(self):
        """Frames of two stations on the air at once: none, if each waits its turn"""
        spans = {k: [(t, t + mf.frame_air_s(len(f))) for t, f in r.log] for k, r in self.radios.items()}
        out = []
        for a, b in (("field", "relay"), ("relay", "home"), ("field", "home")):
            out += [(a, x, b, y) for x in spans[a] for y in spans[b] if x[0] < y[1] and y[0] < x[1]]
        return out

    def mail_both_ways(self):
        self.write(["mum@example.com"], "From the ridge", "Hi Mum, on the tops, all good. Love you xx",
                   atts=[{"name": "ridge.webp", "kind": "photo", "data": tml.webp()}])
        mail_home.file_incoming(self.home.mail, tml.from_mum("Glad you're safe. Rain coming Thursday.",
                                                             "Weather").as_bytes())


class TestThroughTheRelay(RelayBench):
    def test_both_ways(self):
        self.mail_both_ways()
        # The relay stays quiet until a check-in: its radio listens on the mail channel
        self.run_for(20)
        self.assertEqual([r.tx for r in self.radios.values()], [0, 0, 0])
        self.assertTrue(self.rr.on)

        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["to_send"], ck["got"], ck["to_get"], ck["via"]), (1, 1, 1, 1, "ZL1ABC-2"))
        self.assertEqual(self.home.box("send")[0]["subject"], "From the ridge")
        self.assertEqual(self.field.box("in")[0]["body"], "Glad you're safe. Rain coming Thursday.")
        # The field and the home address each other through the relay; the relay sends their frames on unchanged,
        # marked as passed on, and nothing of its own
        for f in self.rf.frames():
            self.assertEqual((f.src, f.dst, f.digis), (FIELD, HOME, [RELAY + (False,)]))
        for f in self.rh.frames():
            self.assertEqual((f.src, f.dst, f.digis), (HOME, FIELD, [RELAY + (False,)]))
        relayed = self.rr.frames()
        self.assertTrue(all(f.digis == [RELAY + (True,)] and (f.src, f.dst) in ((FIELD, HOME), (HOME, FIELD))
                            for f in relayed))
        self.assertEqual({f.info for f in relayed if f.src == FIELD}, {f.info for f in self.rf.frames()})
        self.assertIn(b"Tropo Pi mail check-in, ZL1ABC-7 to ZL1ABC-10 through ZL1ABC-2", self.rf.frames()[0].info)
        # Each end within half the limit, so the relay, which sends both, stays within the 2.5 minutes
        half = (mf.CHECKIN_AIR_S - mail_link.RELAY_SPARE_S) / 2
        self.assertLessEqual(self.rf.air_s, half)
        self.assertLessEqual(self.rh.air_s, half)
        self.assertLessEqual(self.rr.air_s, mf.CHECKIN_AIR_S)
        self.assertEqual(self.overlaps(), [])
        # The relay's page: what it passed on
        last = self.relay.mail.get("last_checkin")
        self.assertEqual((last["role"], last["state"], last["frames"]), ("relay", "done", len(relayed)))
        texts = [r["text"] for r in self.field.store.db.execute("SELECT text FROM frames ORDER BY id")]
        self.assertTrue(any("ZL1ABC-10>ZL1ABC-7,ZL1ABC-2*: <UI> mail piece email" in t for t in texts))

    def test_lossy(self):
        for seed in range(2):
            with self.subTest(seed=seed):
                rand = random.Random(seed).random
                for r in self.radios.values():
                    r.lose = lambda f: rand() < 0.15
                text = "Day %d on the tops. " % seed * 40
                self.write(["mum@example.com"], "Day %d" % seed, text)
                mail_home.file_incoming(self.home.mail, tml.from_mum("Reply %d " % seed * 60, "Re %d" % seed).as_bytes())
                air = [r.air_s for r in self.radios.values()]
                ck = self.checkin(900)
                self.assertEqual(ck["state"], "done", ck)
                self.assertEqual(self.home.box("send")[-1]["body"], text)
                self.assertEqual(self.field.box("in")[-1]["body"], ("Reply %d " % seed * 60).strip())
                self.assertLessEqual(self.rr.air_s - air[1], mf.CHECKIN_AIR_S)
                self.assertEqual(self.overlaps(), [])

    def test_relay_off(self):
        # The relay Pi switched off: the field hears nothing back and tries again, the relay stays quiet
        self.relay.mail.set_settings({"role": "off"})
        self.write(["mum@example.com"], "Hello?", "Anyone?")
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertIn("No answer from the relay", ck["error"])
        self.assertEqual((self.rr.tx, self.rh.tx), (0, 0))

    def test_only_inside_a_checkin(self):
        svc = self.relay.drv.mail

        def frame(src, dst, kind, sid, via=RELAY + (False,), body=b""):
            return ax25.Frame(dst, src, ax25.u_control(ax25.UI), mail_link._head(kind, sid, 0) + body,
                              ax25.PID_NONE, digis=[via] if via else [])
        hello = mail_link._parts(mail_link.HELLO, "x", {"out": [], "budget": 70})[0][1]
        for f in (frame(HOME, FIELD, mail_link.OVER, 5, body=b"\x01\x00"),     # the home can't start one
                  frame(("ZL2XYZ", 7), HOME, mail_link.HELLO, 6, body=hello),  # nor a stranger
                  frame(FIELD, ("ZL1ABC", 11), mail_link.HELLO, 7, body=hello),  # nor to another station
                  frame(FIELD, HOME, mail_link.HELLO, 8, via=("ZL1ABC", 3, False), body=hello),  # another relay
                  frame(FIELD, HOME, mail_link.HELLO, 9, via=RELAY + (True,), body=hello),  # passed on already
                  frame(FIELD, HOME, mail_link.HELLO, 10, via=None, body=hello)):  # direct, not through us
            svc.receive(f)
        self.run_for(20)
        self.assertEqual(self.rr.tx, 0)
        self.assertIsNone(svc.s)
        # Our own field's hello through us: passed on, once it's over
        svc.receive(frame(FIELD, HOME, mail_link.HELLO, 11, body=hello))
        self.run_for(10)
        self.assertEqual(self.rr.tx, 1)
        self.assertEqual(self.rr.frames()[0].digis, [RELAY + (True,)])


class TestAuto(RelayBench):
    field_relay = "auto"

    def test_direct_then_the_relay(self):
        # Out of each other's range: two hellos directly, then the relay; the next check-in starts with the relay
        self.mail_both_ways()
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", "ZL1ABC-2"), ck)
        hellos = [f for f in self.rf.frames() if b"Tropo Pi mail check-in" in f.info]
        self.assertEqual([bool(f.digis) for f in hellos], [False, False, True])
        self.assertEqual(self.field.mail.get("path"), "relay")
        self.assertLessEqual(self.rf.air_s, mf.CHECKIN_AIR_S)
        sent = len(self.rf.log)
        self.write(["mum@example.com"], "Again", "Still fine.")
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", "ZL1ABC-2"))
        self.assertTrue(all(ax25.decode(f).digis for _, f in self.rf.log[sent:]))
        self.assertEqual(len(self.home.box("send")), 2)

    def test_direct_again_once_in_range(self):
        # Through the relay last time; now each hears the other: this check-in still goes through it, and the next
        # one directly, with the relay quiet
        self.field.mail.put("path", "relay")
        self.within(TOGETHER)
        self.mail_both_ways()
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", "ZL1ABC-2"), ck)
        self.assertEqual(len(self.home.box("send")), 1)         # heard directly and through the relay: once
        self.assertEqual(len(self.field.box("in")), 1)
        self.assertEqual(self.overlaps(), [])
        self.assertEqual(self.field.mail.get("path"), "direct")
        relay_tx = self.rr.tx
        self.write(["mum@example.com"], "Direct now", "In range.")
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", None))
        self.assertEqual(self.rr.tx, relay_tx)
        self.assertEqual(self.home.box("send")[-1]["subject"], "Direct now")

    def test_in_range_goes_direct(self):
        self.within(TOGETHER)
        self.mail_both_ways()
        ck = self.checkin()
        self.assertEqual((ck["state"], ck["via"]), ("done", None))
        self.assertEqual(self.rr.tx, 0)
        self.assertEqual(self.field.mail.get("path"), "direct")


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = mail_store.Store(self.tmp.name)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_off_by_default(self):
        st = self.store.settings()
        self.assertEqual((st["role"], st["relay"], st["relay_call"]), ("off", "off", ""))
        self.store.set_settings({"role": "relay", "relay_ssid": 3})
        self.assertEqual(self.store.settings()["role"], "relay")
        for bad in ({"role": "repeater"}, {"relay": "sometimes"}, {"relay_call": "not a call"}, {"relay_ssid": 16}):
            with self.assertRaises(ValueError):
                self.store.set_settings(bad)

    def test_one_callsign(self):
        svc = mail_link.Service(lambda f: None, self.store)
        svc.set_call("ZL1ABC-9")
        self.store.set_settings({"role": "field", "home_call": "ZL1ABC-10", "relay": "always", "relay_call": ""})
        with self.assertRaisesRegex(ValueError, "relay's callsign"):
            svc.calls()
        self.store.set_settings({"relay_call": "ZL2XYZ-2"})
        with self.assertRaisesRegex(ValueError, "one callsign"):
            svc.calls()
        self.store.set_settings({"relay_call": "ZL1ABC-10"})
        with self.assertRaisesRegex(ValueError, "SSID of its own"):
            svc.calls()
        self.store.set_settings({"relay_call": "ZL1ABC-2"})
        self.assertEqual(svc.calls(), (FIELD, HOME))
        self.store.set_settings({"role": "relay", "relay_ssid": 7})
        with self.assertRaisesRegex(ValueError, "different SSIDs"):
            svc.relay_calls()
        self.store.set_settings({"relay_ssid": 2, "home_call": "ZL2XYZ-10"})
        with self.assertRaisesRegex(ValueError, "its own callsign"):
            svc.relay_calls()


if __name__ == "__main__":
    unittest.main()
