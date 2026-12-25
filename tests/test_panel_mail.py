#!/usr/bin/env python3
# test_panel_mail.py - the phone panel's email by radio (pi/tropo_pi.py's /api/mail): writing an email with a photo
# and a file, the air-time sums, the outbox, asking for a check-in, reading and replying, the rest of a long email, at
# home the app password kept to itself, the approved list and a held email let through.
#
#   python3 -m unittest discover -s tests

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from email.message import EmailMessage

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
os.environ.setdefault("TROPO_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import mail_format as mf  # noqa: E402
import mail_home  # noqa: E402
import tropo_pi  # noqa: E402


def jpeg(w=1280, h=960):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (80, 120, 70))
    d = ImageDraw.Draw(im)
    for k in range(0, w, 30):
        d.line([(k, 0), (w - k, h)], fill=(210, 190 - k % 140, 90), width=6)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


class TestPanelMail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"      # as the panel's page sends it
        cls.db = tropo_pi.mail()

    def setUp(self):
        with tropo_pi.mail_lock:
            for m in self.db.box("draft", "out", "sent", "in", "wait", "held", "gone", limit=1000):
                self.db.delete(m["id"])
            self.db.take_cmds()
            self.db.put("checkin", None)
            self.db.put("rest", [])
            self.db.put("want", [])
            self.db.set_secret("")

    def post(self, path, body=None, **kw):
        if "data" in kw:
            return self.c.post(path, base_url="http://localhost", content_type="multipart/form-data", **kw)
        return self.c.post(path, json=body or {}, base_url="http://localhost")

    def get(self, path):
        return self.c.get(path, base_url="http://localhost")

    def field(self):
        r = self.post("/api/mail/settings", {"role": "field", "home_call": "zl1abc-10", "mhz": "144.650"})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["settings"]

    def test_write_and_queue(self):
        st = self.field()
        self.assertEqual((st["home_call"], st["role"], st["has_password"]), ("ZL1ABC-10", "field", False))
        s = self.get("/api/status").get_json()["mail"]
        self.assertEqual((s["role"], s["ready"], s["outbox"]), ("field", True, 0))
        v = self.post("/api/mail/draft", {"to": "mum@example.com", "subject": "At the hut",
                                          "text": "Made it, river was fine. Love you xx"}).get_json()
        self.assertLess(v["air_s"], 5)
        self.assertEqual(v["max_s"], mf.EMAIL_AIR_S)
        # A photo: shrunk to the biggest size that fits, the others offered with their cost
        r = self.post("/api/mail/draft/photo", data={"photo": (io.BytesIO(jpeg()), "photo.jpg"),
                                                      "name": "IMG_2041.HEIC", "orig_bytes": "3100000"})
        v = r.get_json()
        self.assertEqual(r.status_code, 200, v)
        a = v["draft"]["atts"][0]
        self.assertEqual((a["kind"], a["name"], a["orig_name"], a["orig"]), ("photo", "IMG_2041.webp", "IMG_2041.HEIC",
                                                                             3100000))
        self.assertEqual(a["size"], "large")
        self.assertLess(a["sizes"]["small"], a["sizes"]["medium"])
        self.assertLessEqual(v["air_s"], v["max_s"])
        img = self.get("/mail/files/%d/%s" % (v["draft"]["id"], a["file"]))
        self.assertEqual((img.status_code, img.mimetype, img.data[:4]), (200, "image/webp", b"RIFF"))
        small = self.post("/api/mail/draft/att/0/size", {"size": "small"}).get_json()
        self.assertLess(small["air_s"], v["air_s"])
        self.assertLessEqual(small["draft"]["atts"][0]["bytes"], 2600)
        # A file: packed; one too big is refused, saying why
        notes = b"Hut book: 12 Dec, 2 trampers, fine.\n" * 40
        v = self.post("/api/mail/draft/file", data={"file": (io.BytesIO(notes), "hut-notes.txt")}).get_json()
        f = v["draft"]["atts"][1]
        self.assertEqual((f["kind"], f["name"], f["orig"]), ("file", "hut-notes.txt", len(notes)))
        self.assertLess(f["bytes"], len(notes))
        r = self.post("/api/mail/draft/file", data={"file": (io.BytesIO(os.urandom(9000)), "track.pdf")})
        self.assertEqual(r.status_code, 400)
        self.assertIn("track.pdf is 9 KB packed: a file can be 5 KB at most", r.get_json()["error"])
        # Into the outbox: checked, packed as it goes
        r = self.post("/api/mail/draft", {"to": "mum@example.com, not an address"})
        r = self.post("/api/mail/draft/send")
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't an email address", r.get_json()["error"])
        self.post("/api/mail/draft", {"to": "Mum@Example.com; dad@example.org"})
        r = self.post("/api/mail/draft/send")
        self.assertEqual(r.status_code, 200, r.get_json())
        j = self.get("/api/mail").get_json()
        self.assertFalse(j["draft"])
        m = j["outbox"][0]
        self.assertEqual((m["box"], m["rcpt"], m["subject"]), ("out", ["mum@example.com", "dad@example.org"], "At the hut"))
        e = mf.unpack(self.db.raw(m["id"])["blob"])
        self.assertEqual((e["to"], e["approve"], e["text"]), (["mum@example.com", "dad@example.org"], True,
                                                               "Made it, river was fine. Love you xx"))
        self.assertEqual([x["name"] for x in e["atts"]], ["IMG_2041.webp", "hut-notes.txt"])
        self.assertEqual(mf.unpack_file(e["atts"][1]["data"]), notes)
        self.assertEqual(self.get("/api/status").get_json()["mail"]["outbox"], 1)
        self.assertEqual(j["book"][:2], ["mum@example.com", "dad@example.org"])

    def test_too_much(self):
        self.field()
        self.post("/api/mail/draft", {"to": "a@example.com", "subject": "x"})
        for k in range(4):
            r = self.post("/api/mail/draft/photo", data={"photo": (io.BytesIO(jpeg(900 + k, 700)), "p.jpg")})
            if r.status_code != 200:
                break
        self.assertEqual(r.status_code, 400)
        self.assertIn("this email", r.get_json()["error"])
        v = self.get("/api/mail/draft").get_json()
        self.assertLessEqual(v["air_s"], v["max_s"])

    def test_checkin(self):
        self.field()
        self.assertEqual(self.post("/api/mail/checkin").status_code, 200)
        self.assertEqual(self.db.get("checkin")["state"], "asked")
        r = self.post("/api/mail/checkin")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "A check-in is under way"))
        self.post("/api/mail/cancel")
        self.assertEqual(self.db.get("checkin")["state"], "stopped")
        self.assertEqual([k for k, _ in self.db.take_cmds()], ["checkin", "cancel"])
        self.db.put("checkin", None)
        # Asked, and nothing took it (the bridge isn't running): over after half a minute, saying so
        self.assertEqual(self.post("/api/mail/checkin").status_code, 200)
        c = self.db.get("checkin")
        self.db.put("checkin", dict(c, at=c["at"] - 40, t0=c["t0"] - 40))
        s = self.get("/api/status").get_json()["mail"]
        self.assertEqual(s["checkin"]["state"], "failed")
        self.assertIn("bridge running", s["last"]["error"])
        self.assertEqual(self.post("/api/mail/checkin").status_code, 200)       # and a new one may start
        self.post("/api/mail/settings", {"role": "off"})
        self.assertEqual(self.post("/api/mail/checkin").status_code, 400)

    def test_read_reply_rest(self):
        self.field()
        mid = self.db.add("in", frm="mum@example.com", name="Mum", subject="Out by Sunday?", body="Take the bridge "
                          "track.", more=1240, num=17, atts=[], notes=[], bytes=900, air_s=9.5, state="in")
        s = self.get("/api/status").get_json()
        self.assertEqual((s["mail"]["unread"], s["unread"]["email"]), (1, 1))
        self.assertEqual(self.get("/api/summary").get_json()["items"][0]["text"], "Email · Out by Sunday?")
        m = self.get("/api/mail/%d" % mid).get_json()["msg"]
        self.assertEqual((m["name"], m["body"], m["more"]), ("Mum", "Take the bridge track.", 1240))
        self.assertEqual(self.get("/api/status").get_json()["mail"]["unread"], 0)
        self.post("/api/mail/%d/rest" % mid)
        self.assertEqual(self.get("/api/mail").get_json()["rest"], [17])
        v = self.post("/api/mail/%d/reply" % mid).get_json()
        self.assertEqual((v["draft"]["rcpt"], v["draft"]["subject"]), (["mum@example.com"], "Re: Out by Sunday?"))
        self.post("/api/mail/want", {"num": 23, "on": True})
        self.assertEqual(self.get("/api/mail").get_json()["want"], [23])
        self.post("/api/mail/want", {"num": 23, "on": False})
        self.assertEqual(self.get("/api/mail").get_json()["want"], [])

    def test_home(self):
        r = self.post("/api/mail/settings", {"role": "home", "address": "ZL1ABC.Radio@gmail.com", "name": "Sam",
                                             "password": "abcd efgh ijkl mnop"})
        st = r.get_json()["settings"]
        self.assertEqual((st["address"], st["has_password"]), ("zl1abc.radio@gmail.com", True))
        self.assertNotIn("password", st)
        self.assertNotIn("abcdefghijklmnop", r.get_data(as_text=True))
        self.assertNotIn("abcdefghijklmnop", self.get("/api/mail/settings").get_data(as_text=True))
        self.assertNotIn("abcdefghijklmnop", self.get("/api/status").get_data(as_text=True))
        path = os.path.join(tropo_pi.MAIL_DIR, "secret.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(self.db.secret(), "abcdefghijklmnop")
        s = self.get("/api/status").get_json()["mail"]
        self.assertEqual((s["role"], s["ready"], s["answer"]), ("home", True, True))
        # Someone not approved writes: held; approved from the panel, it goes to the field
        m = EmailMessage()
        m["From"] = "Pat <pat@example.org>"
        m["Subject"] = "Hello from Pat"
        m["Message-ID"] = "<pat.1@example.org>"
        m["Authentication-Results"] = "mx.google.com; dmarc=pass header.from=example.org"
        m.set_content("Have a good trip")
        rid = mail_home.file_incoming(self.db, m.as_bytes())
        h = self.get("/api/mail").get_json()["home"]
        self.assertEqual([(x["id"], x["why"]) for x in h["held"]], [(rid, "not on your approved list")])
        r = self.post("/api/mail/approved", {"id": rid}).get_json()
        self.assertEqual((r["addr"], r["let"]), ("pat@example.org", 1))
        h = self.get("/api/mail").get_json()["home"]
        self.assertEqual(([x["subject"] for x in h["wait"]], h["held"]), (["Hello from Pat"], []))
        self.assertIn("pat@example.org", [a["addr"] for a in r["approved"]])
        r = self.c.delete("/api/mail/approved?addr=pat@example.org", base_url="http://localhost").get_json()
        self.assertNotIn("pat@example.org", [a["addr"] for a in r["approved"]])
        r = self.post("/api/mail/settings", {"password": "short"})
        self.assertEqual(r.status_code, 400)
        self.post("/api/mail/settings", {"role": "off"})

    def test_power(self):
        """The power mail goes at: the radio's own setting until a level is picked, on the Mail page for every role
        and in More > Mail, with what the bridge says of the radio (pi/radio_power.py)"""
        def bridge(**mail_power):
            with open(tropo_pi.BRIDGE_STATUS, "w") as f:
                json.dump({"mail_power": mail_power} if mail_power else {}, f)
            tropo_pi._bridge_cache = (0.0, None)
        self.addCleanup(bridge)
        bridge()
        st = self.field()
        self.assertIsNone(st["power"])
        p = self.get("/api/mail").get_json()["power"]
        self.assertEqual(p, {"way": "fm", "names": ["0.5 W", "1 W", "2.5 W", "5 W", "9 W"], "level": None, "own": None,
                             "held": False, "note": None})        # the mail channel is on 2 m: full power is 9 W
        r = self.post("/api/mail/settings", {"power": 3}).get_json()
        self.assertEqual((r["settings"]["power"], r["power"]["level"]), (3, 3))
        for path, key in (("/api/mail", None), ("/api/mail/settings", None), ("/api/status", "mail")):
            j = self.get(path).get_json()
            self.assertEqual((j[key] if key else j)["power"]["level"], 3, path)
        for bad in (5, -1, "full"):
            r = self.post("/api/mail/settings", {"power": bad})
            self.assertEqual((r.status_code, r.get_json()["error"]), (400, "That isn't one of the radio's power levels"))
        # The radio as the bridge reads it: what it sends at by itself, mail's level on it now, a radio that can't
        bridge(radio=True, count=5, own=1, tx_hz=144650000, held={"how": "aprs", "level": 3}, note=None)
        p = self.get("/api/status").get_json()["mail"]["power"]
        self.assertEqual((p["own"], p["held"], p["note"]), (1, True, None))
        bridge(radio=True, count=5, own=1, tx_hz=144650000, held=None, note="This radio's firmware can't")
        self.assertEqual(self.get("/api/mail").get_json()["power"]["note"], "This radio's firmware can't")
        bridge(radio=False, own=1, held={"how": "aprs", "level": 3})    # the cable out: nothing is known of the radio
        p = self.get("/api/mail").get_json()["power"]
        self.assertEqual((p["own"], p["held"]), (None, False))
        # At home and as a relay the same setting, on the page for each
        for role, extra in (("home", {}), ("relay", {"home_call": "ZL1ABC-10"})):
            r = self.post("/api/mail/settings", dict({"role": role}, **extra)).get_json()
            self.assertEqual((r["settings"]["role"], r["power"]["level"]), (role, 3))
            self.assertEqual(self.get("/api/mail").get_json()["power"]["level"], 3)
        # Over DMR data the channel is the radio's: full power is 8 W or 9 W by its band, when the bridge knows it
        self.post("/api/mail/settings", {"role": "field", "link": "dmr"})
        self.assertEqual(self.get("/api/mail").get_json()["power"]["names"][-1], "8 or 9 W")
        bridge(radio=True, own=2, tx_hz=438500000)
        self.assertEqual(self.get("/api/mail").get_json()["power"]["names"][-1], "8 W")
        r = self.post("/api/mail/settings", {"power": None, "link": "fm"}).get_json()
        self.assertEqual((r["settings"]["power"], r["power"]["level"]), (None, None))
        self.post("/api/mail/settings", {"role": "off"})

    def test_the_page_has_the_picker_for_every_role(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(tropo_pi.__file__)), "panel.html"), encoding="utf-8") as f:
            page = f.read()
        html = page.split("<script>", 1)[0]
        for block, pick in (("ml-field", "ml-power"), ("ml-relay", "mr-power"), ("ml-home", "mh-power")):
            at = html.index('<div id="%s"' % block)
            nxt = min(html.index('<div id="%s"' % b, at + 1) if b != block and html.find('<div id="%s"' % b, at + 1) > 0
                      else len(html) for b in ("ml-field", "ml-relay", "ml-home", "ml-pick"))
            self.assertIn('<select class="pw" id="%s">' % pick, html[at:nxt], block)
        # More > Mail: one card, shown for every role but off
        at = html.index('<section id="s-mailset"')
        card = html.index('id="ms-powercard"', at)
        self.assertLess(card, html.index('<div id="ms-field"', at))     # outside the roles' own cards: for each of them
        self.assertIn('<select id="ms-power">', html[card:html.index('<div id="ms-field"', at)])
        self.assertIn('hid($("ms-powercard"), role === "off")', page)


if __name__ == "__main__":
    unittest.main()
