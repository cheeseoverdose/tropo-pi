#!/usr/bin/env python3
# test_mail_link.py - email over the radio between the field station and the home station (pi/mail_link.py in
# pi/radio_packet.py's driver, pi/mail_home.py at home): two Pis, each with its radio, on one channel where frames take
# their time on the air and a radio sending hears nothing. A check-in both ways with photos and files; a channel that
# loses frames; no answer; the wrong channel; the 2.5 minute limit; a lost bye; strangers ignored; and the home's
# mailbox side against a stand-in for Gmail.
#
#   python3 -m unittest discover -s tests

import io
import os
import random
import re
import struct
import sys
import tempfile
import unittest
from email.message import EmailMessage

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
sys.path.insert(0, HERE)
import ax25  # noqa: E402
import mail_format as mf  # noqa: E402
import mail_home  # noqa: E402
import mail_link  # noqa: E402
import mail_store  # noqa: E402
import packet_store  # noqa: E402
import radio_packet  # noqa: E402
import test_radio_packet as trp  # noqa: E402

AUTH = "mx.google.com; dkim=pass header.i=@example.com; spf=pass smtp.mailfrom=mum@example.com; dmarc=pass"


class AirRadio(trp.FakeRadio):
    """The radio with time on the air: its queue sent one frame at a time, each frame_air_s long; a radio that is
    sending hears nothing; lose(frame) says if a frame is lost on the way"""

    def __init__(self, clock, call, hz=144650000):
        super().__init__(clock, call)
        self.hz = hz
        self.lose = lambda f: False
        self.air_end = None
        self.air_s = 0.0
        self.log = []               # (start, frame) of each frame sent

    def sending(self):
        return self.air_end is not None

    def request(self, cmd, payload):
        r = super().request(cmd, payload)
        if cmd == radio_packet.PKT and payload[0] == radio_packet.OP_POLL:
            r = bytearray(r)
            struct.pack_into("<I", r, 2, self.hz)
            r = bytes(r)
        return r

    def tick(self):
        t = self.clock.t
        if t - self.refill >= 2.0:
            self.tokens = min(8, self.tokens + int((t - self.refill) // 2))
            self.refill = t
        if self.queue and self.air_end is None and self.queue[0][0] <= t:
            d = mf.frame_air_s(len(self.queue[0][1]))
            self.air_end = t + d
            self.air_s += d
            self.log.append((t, self.queue[0][1]))
        if self.air_end is not None and t >= self.air_end:
            self.air_end = None
            if not self.queue:
                return          # packet mode ended while it was sending: the frame went no further
            _, f = self.queue.pop(0)
            self.tx += 1
            for o in self.others:
                if not o.sending() and not self.lose(f):
                    o.hear(f)

    def frames(self):
        return [ax25.decode(f) for _, f in self.log]


class MailPi:
    def __init__(self, clock, radio, folder, who, **settings):
        self.radio = radio
        self.store = packet_store.Store(os.path.join(folder, who + ".db"))
        self.dir = os.path.join(folder, who + "-mail")
        self.mail = mail_store.Store(self.dir)          # the panel's side
        self.mail.set_settings(settings)
        self.status, self.logs = {}, []
        self.drv = radio_packet.Driver(radio.request, self.store, self.status.update, self.log, now=clock.now,
                                       link_error=trp.LinkError, no_answer=trp.NoAnswer, kiss_port=0, wall=clock.now,
                                       memo_dir=os.path.join(folder, who + "-memos"), mail_dir=self.dir)
        self.drv.reset("radio-" + who)

    def log(self, *a):
        self.logs.append(" ".join(str(x) for x in a))

    def loop(self, clock):
        self.drv.tick()
        if self.drv.due(clock.t):
            self.drv.step(clock.t)

    def box(self, *boxes):
        return [self.mail.msg(m["id"]) for m in reversed(self.mail.box(*boxes))]


def webp(w=240, h=180, q=30):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (60, 110, 70))
    d = ImageDraw.Draw(im)
    for k in range(0, w, 24):
        d.line([(k, 0), (w - k, h)], fill=(220, 200 - k % 120, 80), width=5)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=q)
    return buf.getvalue()


def from_mum(text, subject="From home", files=()):
    m = EmailMessage()
    m["From"] = "Mum <mum@example.com>"
    m["To"] = "radio@example.com"
    m["Subject"] = subject
    m["Date"] = "Wed, 17 Dec 2026 09:30:00 +1300"
    m["Message-ID"] = "<%s.%d@example.com>" % (re.sub(r"\W+", ".", subject).lower(), len(text))
    m["Authentication-Results"] = AUTH
    m.set_content(text)
    for name, ctype, data in files:
        main, sub = ctype.split("/")
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m


DSN = """From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>
To: radio@example.com
Subject: Delivery Status Notification (Failure)
Message-ID: <dsn1@mx.google.com>
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="b1"

--b1
Content-Type: text/plain; charset="UTF-8"

Your message wasn't delivered to nobody@example.com because the address couldn't be found.

--b1
Content-Type: message/delivery-status

Reporting-MTA: dns; googlemail.com

Final-Recipient: rfc822; nobody@example.com
Action: failed
Status: 5.1.1
Diagnostic-Code: smtp; 550 5.1.1 No such user

--b1
Content-Type: text/rfc822-headers

Message-ID: <abc@example.com>
Subject: Hi

--b1--
"""


class FakeSMTP:
    def __init__(self):
        self.sent, self.refuse = [], {}

    def __call__(self, st, pw):
        self.login = (st["address"], pw)
        return self

    def send_message(self, m):
        self.sent.append(m)
        return {a: (550, b"no such user") for a in self.refuse if a in m["To"]}

    def quit(self):
        pass


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = trp.Clock()
        self.rf = AirRadio(self.clock, "ZL1ABC-7")
        self.rh = AirRadio(self.clock, "ZL1ABC-10")
        self.rf.others, self.rh.others = [self.rh], [self.rf]
        self.field = MailPi(self.clock, self.rf, self.tmp.name, "field", role="field", home_call="ZL1ABC-10")
        self.home = MailPi(self.clock, self.rh, self.tmp.name, "home", role="home", address="radio@example.com",
                           name="Sam")
        self.home.mail.set_secret("abcd efgh ijkl mnop")
        self.home.mail.approve("mum@example.com")
        self.run_for(6)         # the radios found, their callsigns read

    def tearDown(self):
        for p in (self.field, self.home):
            p.store.close()
            p.mail.close()
        self.tmp.cleanup()

    def run_for(self, seconds, step=0.1):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            for p in (self.field, self.home):
                p.loop(self.clock)
            self.rf.tick()
            self.rh.tick()

    def until(self, cond, seconds=400):
        end = self.clock.t + seconds
        while self.clock.t < end and not cond():
            self.run_for(0.5)
        return cond()

    def write(self, to, subject, text, atts=(), approve=True):
        """An email written in the field, as the panel queues it"""
        blob = mf.pack({"from": "ZL1ABC-7", "to": to, "subject": subject, "date": 1765930000, "approve": approve,
                        "text": text, "atts": list(atts)})
        self.assertLessEqual(mf.air_s(len(blob)), mf.EMAIL_AIR_S)
        return self.field.mail.add("out", rcpt=to, subject=subject, body=text, blob=blob, bytes=len(blob),
                                   air_s=round(mf.air_s(len(blob)), 1), approve=1 if approve else 0,
                                   atts=[{"name": a["name"], "kind": a["kind"], "bytes": len(a["data"])}
                                         for a in atts], notes=[], state="out")

    def overlaps(self):
        """Frames of the two stations on the air at once: none, if each waits its turn"""
        a = [(t, t + mf.frame_air_s(len(f))) for t, f in self.rf.log]
        b = [(t, t + mf.frame_air_s(len(f))) for t, f in self.rh.log]
        return [(x, y) for x in a for y in b if x[0] < y[1] and y[0] < x[1]]

    def checkin(self, seconds=400):
        self.field.mail.put("checkin", None)
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.until(lambda: (self.field.mail.get("checkin") or {}).get("state") in (
            "done", "failed", "stopped") and self.field.drv.mail.s is None and self.home.drv.mail.s is None, seconds),
            self.field.mail.get("checkin"))
        self.run_for(1)
        return self.field.mail.get("checkin")


class TestCheckin(Bench):
    def test_both_ways(self):
        photo = webp()
        gpx = mf.pack_file(b"<gpx><trk><name>Day 2</name>" + b"<trkpt lat='-39.2' lon='175.6'/>" * 60 + b"</trk></gpx>")
        self.write(["mum@example.com"], "At the hut", "Hi Mum, made it to the hut, river was fine. Love you xx")
        self.write(["dad@example.org", "sis@example.net"], "Photo from the top", "The view from the summit.",
                   atts=[{"name": "summit.webp", "kind": "photo", "data": photo},
                         {"name": "day2.gpx", "kind": "file", "data": gpx}])
        mail_home.file_incoming(self.home.mail, from_mum("Glad you're safe. Rain coming Thursday.",
                                                         "Weather").as_bytes())
        big = io.BytesIO()
        from PIL import Image
        Image.new("RGB", (1200, 900), (90, 140, 200)).save(big, "JPEG")
        mail_home.file_incoming(self.home.mail, from_mum("The dog says hi.", "Dog",
                                                         [("dog.jpg", "image/jpeg", big.getvalue())]).as_bytes())
        stranger = from_mum("Buy now", "Offer")
        stranger.replace_header("From", "Shop <deals@shop.example>")
        mail_home.file_incoming(self.home.mail, stranger.as_bytes())
        self.assertEqual([m["box"] for m in self.home.box("wait", "held")], ["wait", "wait", "held"])

        # Nothing goes on the air until the field checks in; the home's radio listens in packet mode
        self.run_for(20)
        self.assertEqual((self.rf.tx, self.rh.tx), (0, 0))
        self.assertTrue(self.rh.on)
        self.assertFalse(self.rf.on)

        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual((ck["sent"], ck["to_send"], ck["got"], ck["to_get"]), (2, 2, 2, 2))
        # The field spoke first, from its own SSID to the home's, saying in plain text what it is
        self.assertLess(self.rf.log[0][0], self.rh.log[0][0])
        for f in self.rf.frames():
            self.assertEqual((f.src, f.dst, f.kind(), f.digis), (("ZL1ABC", 7), ("ZL1ABC", 10), "UI", []))
        for f in self.rh.frames():
            self.assertEqual((f.src, f.dst), (("ZL1ABC", 10), ("ZL1ABC", 7)))
        self.assertIn(b"Tropo Pi mail check-in, ZL1ABC-7 to ZL1ABC-10. Format: github.com/", self.rf.frames()[0].info)
        self.assertIn(b"Tropo Pi mail, the home station answering ZL1ABC-7", self.rh.frames()[0].info)
        # Within the 2.5 minutes, each way; no frame over the radio's 328 bytes
        self.assertLessEqual(self.rf.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rh.air_s, mf.CHECKIN_AIR_S)
        self.assertTrue(all(len(f) <= 328 for _, f in self.rf.log + self.rh.log))
        self.assertEqual(self.overlaps(), [])
        # The bye goes on the air (packet mode stays on till the radio has sent it), and the home ends with it
        self.assertEqual(mail_link.parse(self.rf.frames()[-1].info)["kind"], mail_link.BYE)
        self.assertTrue([x for x in self.home.logs if x.startswith("Mail check-in")][-1].endswith(
            "(home): done, %d s on the air" % round(self.rh.air_s)))

        # At home: the field's emails ready for the mailbox, attachments and all
        sent = self.home.box("send")
        self.assertEqual([(m["rcpt"], m["subject"], m["approve"]) for m in sent],
                         [(["mum@example.com"], "At the hut", 1),
                          (["dad@example.org", "sis@example.net"], "Photo from the top", 1)])
        self.assertEqual(sent[0]["body"], "Hi Mum, made it to the hut, river was fine. Love you xx")
        folder = self.home.mail.folder_of(sent[1]["id"])
        with open(os.path.join(folder, sent[1]["atts"][0]["file"]), "rb") as f:
            self.assertEqual(f.read(), photo)
        with open(os.path.join(folder, sent[1]["atts"][1]["file"]), "rb") as f:
            self.assertTrue(f.read().startswith(b"<gpx><trk><name>Day 2</name>"))
        self.assertEqual([m["box"] for m in self.home.box("wait", "gone", "held")], ["gone", "gone", "held"])
        # In the field: the home's emails, the photo shrunk to WebP; its own marked at home; one held at home
        got = self.field.box("in")
        self.assertEqual([(m["name"], m["frm"], m["subject"]) for m in got],
                         [("Mum", "mum@example.com", "Weather"), ("Mum", "mum@example.com", "Dog")])
        self.assertEqual(got[0]["body"], "Glad you're safe. Rain coming Thursday.")
        dog = got[1]["atts"][0]
        self.assertEqual((dog["name"], dog["kind"]), ("dog.webp", "photo"))
        with open(os.path.join(self.field.mail.folder_of(got[1]["id"]), dog["file"]), "rb") as f:
            self.assertEqual(f.read()[:4], b"RIFF")
        self.assertEqual([(m["box"], m["state"]) for m in self.field.box("out", "sent")],
                         [("sent", "at home"), ("sent", "at home")])
        self.assertEqual(self.field.mail.waiting()["held"], 1)
        # The monitor shows the mail frames, both ways
        texts = [r["text"] for r in self.field.store.db.execute("SELECT text FROM frames ORDER BY id")]
        self.assertTrue(any("ZL1ABC-7>ZL1ABC-10: <UI> mail hello 1/" in t for t in texts))
        self.assertTrue(any("ZL1ABC-10>ZL1ABC-7: <UI> mail piece email" in t for t in texts))

        # The mailbox sends them; whoever the field wrote to may write back; the next check-in tells the field
        smtp = FakeSMTP()
        smtp.refuse = {"sis@example.net"}
        self.assertEqual(mail_home.send_waiting(self.home.mail, self.home.mail.settings(), "pw", smtp), 2)
        self.assertEqual(smtp.sent[0]["From"], "Sam <radio@example.com>")
        self.assertEqual(smtp.sent[0]["To"], "mum@example.com")
        self.assertIn("Sent over amateur radio by ZL1ABC-7", smtp.sent[0].get_body().get_content())
        self.assertEqual([p.get_filename() for p in smtp.sent[1].iter_attachments()], ["summit.webp", "day2.gpx"])
        self.assertEqual({a["addr"] for a in self.home.mail.approved()},
                         {"mum@example.com", "dad@example.org"})
        ck = self.checkin()
        self.assertEqual(ck["state"], "done")
        self.assertEqual([(m["state"], m["error"]) for m in self.field.box("sent")],
                         [("mailed", None), ("mailed", "Not taken for: sis@example.net")])
        self.assertEqual(self.field.mail.waiting()["list"], [])
        # The bye said the field has them: the home doesn't report them again
        self.assertEqual(self.home.mail.db.execute("SELECT COUNT(*) FROM msgs WHERE box IN ('mailed', 'failed') AND "
                                                   "reported = 0").fetchone()[0], 0)

    def test_lossy_channel(self):
        for seed in range(3):
            with self.subTest(seed=seed):
                self.lossy(random.Random(seed).random, 0.2, seed)
        n = {"k": 0}

        def every_fourth(f):
            n["k"] += 1
            return n["k"] % 4 == 0

        self.lossy(lambda: 0.0 if every_fourth(None) else 1.0, 0.5, 9)

    def lossy(self, rand, p, k):
        self.rf.lose = self.rh.lose = lambda f: rand() < p
        text = "Long day %d. " % k * 60
        self.write(["mum@example.com"], "Day 3", text, atts=[{"name": "a.webp", "kind": "photo", "data": webp()}])
        mail_home.file_incoming(self.home.mail, from_mum("Reply %d " % k * 100, "Re: Day %d" % k).as_bytes())
        fs, hs = self.rf.air_s, self.rh.air_s
        ck = self.checkin()
        self.assertEqual(ck["state"], "done", ck)
        self.assertEqual(self.home.box("send")[-1]["body"], text)
        self.assertEqual(self.field.box("in")[-1]["body"], ("Reply %d " % k * 100).strip())
        self.assertLessEqual(self.rf.air_s - fs, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rh.air_s - hs, mf.CHECKIN_AIR_S)
        self.assertEqual(self.overlaps(), [])

    def test_no_answer(self):
        self.home.mail.set_settings({"answer": False})
        self.write(["mum@example.com"], "Hello?", "Anyone home?")
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertIn("No answer from the home station", ck["error"])
        self.assertEqual(self.rh.tx, 0)                 # the home never sent a thing
        self.assertFalse(self.rh.on)                    # nor kept packet mode on
        self.assertEqual(len([f for f in self.rf.frames() if b"Tropo Pi mail check-in" in f.info]), 4)
        self.assertEqual(self.field.box("out")[0]["state"], "out")      # it waits for the next check-in

    def test_wrong_channel(self):
        self.rf.hz = 145500000
        self.field.mail.add_cmd("checkin")
        self.assertTrue(self.until(lambda: (self.field.mail.get("checkin") or {}).get("state") == "failed", 30))
        self.assertIn("put it on your mail channel, 144.650 MHz", self.field.mail.get("checkin")["error"])
        self.assertEqual(self.rf.tx, 0)
        # The home answers only on the mail channel too
        self.rf.hz, self.rh.hz = 144650000, 145500000
        ck = self.checkin()
        self.assertEqual(ck["state"], "failed")
        self.assertEqual(self.rh.tx, 0)

    def test_limit(self):
        # More than fits: each side stays within its 2.5 minutes, and what didn't go waits
        for k in range(5):
            self.write(["mum@example.com"], "Big %d" % k, "x", atts=[{"name": "p.webp", "kind": "photo",
                                                                      "data": os.urandom(5500)}])
        for k in range(5):
            mail_home.file_incoming(self.home.mail, from_mum("y", "Home %d" % k, [
                ("p%d.jpg" % k, "image/jpeg", open(os.path.join(HERE, "..", "pi", "panel.html"), "rb").read()[:10]
                 )]).as_bytes())
            row = self.home.box("wait", "held")[-1]
            self.home.mail.set(row["id"], blob=mf.pack({"subject": "Home %d" % k, "text": "y", "atts": [
                {"name": "p.webp", "kind": "photo", "data": os.urandom(5500)}]}), bytes=5600)
        ck = self.checkin(600)
        self.assertEqual(ck["state"], "done", ck)
        self.assertLessEqual(self.rf.air_s, mf.CHECKIN_AIR_S)
        self.assertLessEqual(self.rh.air_s, mf.CHECKIN_AIR_S)
        self.assertGreater(self.rf.air_s, 90)       # two of the five fit, and went
        out = [m["box"] for m in self.field.box("out", "sent")]
        self.assertTrue(1 <= out.count("sent") < 5, out)
        self.assertEqual(len(self.home.box("send")), out.count("sent"))
        gone = [m["box"] for m in self.home.box("wait", "gone")]
        self.assertTrue(1 <= gone.count("gone") < 5, gone)
        self.assertEqual(len(self.field.box("in")), gone.count("gone"))
        self.assertEqual(len(self.field.mail.waiting()["list"]), 5 - gone.count("gone"))
        # The next check-in takes more of them, and none twice
        self.checkin(600)
        self.assertEqual(len(self.home.box("send")), len(set(m["subject"] for m in self.home.box("send"))))
        self.assertGreater(len(self.home.box("send")), out.count("sent"))

    def test_bye_lost(self):
        mail_home.file_incoming(self.home.mail, from_mum("One", "First").as_bytes())
        self.rf.lose = lambda f: mail_link.parse(ax25.decode(f).info)["kind"] == mail_link.BYE
        ck = self.checkin()
        self.assertEqual(ck["state"], "done")
        self.assertEqual(len(self.field.box("in")), 1)
        self.assertEqual(self.home.box("wait", "gone")[0]["box"], "wait")     # home didn't hear the bye
        self.rf.lose = lambda f: False
        before = self.rh.air_s
        ck = self.checkin()
        self.assertEqual(ck["state"], "done")
        self.assertEqual(len(self.field.box("in")), 1)                       # not twice
        self.assertEqual(self.home.box("wait", "gone")[0]["box"], "gone")
        self.assertLess(self.rh.air_s - before, 8)                           # and not sent again

    def test_strangers_ignored(self):
        # Another station's check-in, to our home's callsign: not answered
        hello = mail_link._parts(mail_link.HELLO, "x", {"out": [], "budget": 150})
        for k, b in hello + [(mail_link.OVER, b"\x01")]:
            f = ax25.encode(ax25.Frame(("ZL1ABC", 10), ("ZL2XYZ", 7), ax25.u_control(ax25.UI),
                                       mail_link._head(k, 77, 0) + b, ax25.PID_NONE))
            self.rh.hear(f)
        self.run_for(20)
        self.assertEqual(self.rh.tx, 0)
        self.assertIsNone(self.home.drv.mail.s)

    def test_garbage_from_the_air(self):
        # Frames that look like mail but aren't sane don't break either side
        svc = self.home.drv.mail
        for body in (b"", b"\x00", b"\x00\x01", b"\x00\x01\x00garbage", b"\x05\x02xx"):
            f = ax25.Frame(("ZL1ABC", 10), ("ZL1ABC", 7), ax25.u_control(ax25.UI),
                           mail_link._head(mail_link.HELLO, 5, 0) + body, ax25.PID_NONE)
            svc.receive(f)
        evil = mail_link._parts(mail_link.HELLO, "x", {"out": [[1, 10 ** 9, 5], ["a", 2, 3], [2, 100, -1]],
                                                       "want": "all", "got": 7, "budget": "lots"})
        for k, b in evil:
            svc.receive(ax25.Frame(("ZL1ABC", 10), ("ZL1ABC", 7), ax25.u_control(ax25.UI),
                                   mail_link._head(k, 6, 0) + b, ax25.PID_NONE))
        self.assertIsNotNone(svc.s)
        self.assertEqual(svc.s.inn, {})
        self.assertEqual(mail_link.parse_report(b"\x09\x00"), [])


class TestPieces(unittest.TestCase):
    def test_report(self):
        body = mail_link.report_body([(5, 0, []), (6, 1, [1, 4, 9]), (7, 2, [])])
        self.assertEqual(mail_link.parse_report(body), [(5, 0, []), (6, 1, [1, 4, 9]), (7, 2, [])])
        self.assertLessEqual(len(mail_link.report_body([(k, 1, list(range(60))) for k in range(10)])), 241)

    def test_parts(self):
        rnd = random.Random(1)
        obj = {"wait": [[k, "%08x" % rnd.getrandbits(32), "%016x" % rnd.getrandbits(64), 3000, 20, 1]
                        for k in range(12)]}
        frames = mail_link._parts(mail_link.LIST, "Tropo Pi mail", obj)
        self.assertGreater(len(frames), 1)
        p = mail_link.Parts()
        got = None
        for k, b in reversed(frames):
            got = p.add(b)
        self.assertEqual(got, obj)


class TestMailbox(unittest.TestCase):
    """mail_home.py against a stand-in for Gmail's IMAP"""

    class FakeIMAP:
        def __init__(self, msgs, uv=111):
            self.msgs, self.uv = msgs, uv     # {uid: raw}

        def __call__(self, st, pw):
            return self

        def select(self, box, readonly=False):
            assert readonly
            return "OK", [str(len(self.msgs)).encode()]

        def response(self, code):
            return code, [str(self.uv).encode()]

        def uid(self, cmd, *args):
            if cmd == "SEARCH":
                q = args[1]
                if q == "ALL":
                    return "OK", [b" ".join(str(u).encode() for u in sorted(self.msgs))]
                lo = int(q.split()[1].split(":")[0])
                uids = [u for u in sorted(self.msgs) if u >= lo] or [max(self.msgs)]
                return "OK", [b" ".join(str(u).encode() for u in uids)]
            u = int(args[0])
            if "SIZE" in args[1]:
                return "OK", [b"1 (UID %d RFC822.SIZE %d)" % (u, len(self.msgs[u]))]
            assert "PEEK" in args[1]
            return "OK", [(b"1 (UID %d BODY[] {%d}" % (u, len(self.msgs[u])), self.msgs[u]), b")"]

        def logout(self):
            pass

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = mail_store.Store(self.tmp.name)
        self.store.set_settings({"role": "home", "address": "radio@example.com"})
        self.store.approve("mum@example.com")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_new_mail_only(self):
        imap = self.FakeIMAP({1: from_mum("old one", "Old").as_bytes()})
        st = self.store.settings()
        self.assertEqual(mail_home.fetch_new(self.store, st, "pw", imap), 0)    # set up now: nothing older
        self.assertEqual(self.store.box("wait", "held"), [])
        imap.msgs[2] = from_mum("new one", "New").as_bytes()
        stranger = from_mum("hello", "Hi")
        stranger.replace_header("From", "Pat <pat@example.org>")
        imap.msgs[3] = stranger.as_bytes()
        self.assertEqual(mail_home.fetch_new(self.store, st, "pw", imap), 2)
        self.assertEqual(mail_home.fetch_new(self.store, st, "pw", imap), 0)    # not twice
        rows = [self.store.msg(m["id"]) for m in reversed(self.store.box("wait", "held"))]
        self.assertEqual([(m["box"], m["subject"], m["why"]) for m in rows],
                         [("wait", "New", None), ("held", "Hi", "not on your approved list")])
        # The owner approves Pat: Pat's held email goes to the field after all
        self.store.approve("pat@example.org")
        self.assertEqual(mail_home.let_through(self.store, "pat@example.org"), 1)
        self.assertEqual(self.store.msg(rows[1]["id"])["box"], "wait")

    def test_bounce(self):
        rid = self.store.add("mailed", frm="ZL1ABC-7", rcpt=["nobody@example.com"], subject="Hi", body="x",
                             atts=[], notes=[], num=4, ref="field:ZL1ABC-7:4:00000001", state="mailed",
                             msgid="<abc@example.com>", reported=1)
        dsn = DSN.replace("\n", "\r\n").encode()
        self.assertIsNone(mail_home.file_incoming(self.store, dsn))
        m = self.store.msg(rid)
        self.assertEqual((m["box"], m["error"]), ("failed", "It bounced: 550 5.1.1 No such user"))
        self.assertEqual(self.store.raw(rid)["reported"], 0)


if __name__ == "__main__":
    unittest.main()
