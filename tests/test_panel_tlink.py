#!/usr/bin/env python3
# test_panel_tlink.py - the phone panel's 70 cm link API (pi/tropo_pi.py): the settings, messages and files queued for
# the radio's side with what each needs and its limits (a photo shrunk to the size picked, another file 10 KB at most,
# nothing that would be more than 2 min 30 s on the air), the stations heard with their speeds, what came shown and
# saved (a picture only when its bytes are one's), the list read again only when it changed, the Summary's news and
# the badge, and nothing changed but from the panel's page.
#
#   python3 -m unittest discover -s tests

import io
import json
import os
import re
import sys
import tempfile
import time
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ["TROPO_PI_DATA"] = TMP.name
os.environ["TROPO_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import link_store  # noqa: E402
import tlink       # noqa: E402
import tropo_pi  # noqa: E402

BASE = "http://localhost"


def jpeg(w=1280, h=960):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (70, 120, 170))
    d = ImageDraw.Draw(im)
    for k in range(0, w, 40):                           # something for the packer to work on
        d.line((k, 0, w - k, h), fill=(200, 180, 60 + k % 150), width=6)
    d.polygon([(0, h), (w * 0.4, h * 0.3), (w, h)], fill=(70, 120, 60))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


class TestPanelTlink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"      # as the panel's page sends it

    def setUp(self):
        db = tropo_pi.tlink_db()
        db.db.execute("DELETE FROM msgs")
        db.db.execute("DELETE FROM cmds")
        db.db.execute("DELETE FROM peers")
        db.db.commit()
        db.set_settings({"on": False, "keep": False, "to": ""})
        self.bridge(None)

    def bridge(self, link):
        """What the bridge's status file says of the link (None: no bridge here)"""
        path = tropo_pi.BRIDGE_STATUS         # where the app looks: another test's folder when that one loaded it first
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if link is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w") as f:
                json.dump({"link": link}, f)
        tropo_pi._bridge_cache = (0.0, None)

    def post(self, path, body=None):
        return self.c.post(path, json=body or {}, base_url=BASE)

    def get(self, path):
        return self.c.get(path, base_url=BASE)

    def delete(self, path):
        return self.c.delete(path, base_url=BASE)

    def upload(self, filename, data, mimetype="application/octet-stream", **form):
        form["file"] = (io.BytesIO(data), filename, mimetype)
        return self.c.post("/api/tlink/file", data=form, content_type="multipart/form-data", base_url=BASE)

    def on(self, to="ZL2BBB"):
        self.assertEqual(self.post("/api/tlink/settings", {"on": True, "to": to}).status_code, 200)

    def test_page_data_and_settings(self):
        j = self.get("/api/tlink").get_json()
        self.assertEqual(j["settings"], {"on": False, "keep": False, "to": ""})
        self.assertIsNone(j["status"])                  # no bridge running here
        self.assertEqual((j["msgs"], j["unread"], j["peers"]), ([], 0, []))
        lim = j["limits"]
        self.assertEqual((lim["text"], lim["file"], lim["air_s"]), (600, 10 * 1024, 150))
        # the biggest file is under the 2 min 30 s with room for blocks to go twice; the photo sizes about half a
        # minute, a minute, two minutes
        self.assertTrue(115 < lim["file_s"] < 130)
        self.assertEqual([lim["photo"][z]["bytes"] for z in ("small", "medium", "large")], [2400, 5000, 10040])
        self.assertTrue(25 < lim["photo"]["small"]["air_s"] < 35 and 55 < lim["photo"]["medium"]["air_s"] < 65 and
                        110 < lim["photo"]["large"]["air_s"] < 128)
        r = self.post("/api/tlink/settings", {"on": True, "keep": True, "to": " zl2bbb-0 "})
        self.assertEqual(r.get_json()["settings"], {"on": True, "keep": True, "to": "ZL2BBB"})
        for bad in ("TOOLONG1", "ZL1-99", "ZL 1", "ZL1AAA-x"):
            r = self.post("/api/tlink/settings", {"to": bad})
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(self.get("/api/tlink").get_json()["settings"]["to"], "ZL2BBB")
        self.assertEqual(self.get("/api/status").get_json()["tlink_on"], True)
        self.post("/api/tlink/settings", {"on": False})
        self.assertEqual(self.get("/api/status").get_json()["tlink_on"], False)

    def test_the_bridges_status_and_stations_heard(self):
        self.bridge({"radio": True, "supported": True, "on": True, "want": True, "on_channel": True, "hz": 432650000,
                     "call": "ZL1AAA-7", "top": "1 kbit/s (FM radio)", "note": None, "going": False, "coming": None})
        db = tropo_pi.tlink_db()
        db.set_peers([{"call": "ZL2BBB", "top": 6, "level": 0, "age": 30}, {"call": "ZL3CCC-5", "top": 0, "level": 0, "age": 400}])
        j = self.get("/api/tlink").get_json()
        self.assertEqual((j["status"]["call"], j["status"]["hz"]), ("ZL1AAA-7", 432650000))
        self.assertEqual([(p["call"], p["name"]) for p in j["peers"]], [("ZL2BBB", "15 kbit/s"), ("ZL3CCC-5", "1 kbit/s (FM radio)")])
        self.assertAlmostEqual(j["peers"][0]["t"], time.time() - 30, delta=5)

    def test_a_message_needs_a_station_and_the_link_on(self):
        r = self.post("/api/tlink/send", {"text": "hello"})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "Turn the link on first"))
        self.post("/api/tlink/settings", {"on": True})
        r = self.post("/api/tlink/send", {"text": "hello"})
        self.assertIn("which station", r.get_json()["error"])
        r = self.post("/api/tlink/send", {"text": "  ", "to": "ZL2BBB"})
        self.assertEqual(r.get_json()["error"], "Type a message first")
        r = self.post("/api/tlink/send", {"text": "x" * 601, "to": "ZL2BBB"})
        self.assertIn("600 at most", r.get_json()["error"])
        r = self.post("/api/tlink/send", {"text": "é" * 301, "to": "ZL2BBB"})       # bytes, not characters
        self.assertEqual(r.status_code, 400)
        r = self.post("/api/tlink/send", {"text": "hello\r\nthere", "to": "zl2bbb"})
        self.assertEqual(r.status_code, 200)
        m = tropo_pi.tlink_db().msg(r.get_json()["id"])
        self.assertEqual((m["dir"], m["peer"], m["kind"], m["state"], m["text"], m["bytes"]),
                         ("out", "ZL2BBB", "text", "queued", "hello\nthere", 11))
        # the station given is the page's from then on; no callsign given: the same one again
        self.assertEqual(self.get("/api/tlink").get_json()["settings"]["to"], "ZL2BBB")
        r = self.post("/api/tlink/send", {"text": "again"})
        self.assertEqual(tropo_pi.tlink_db().msg(r.get_json()["id"])["peer"], "ZL2BBB")
        # to everyone; and never to this station's own radio
        r = self.post("/api/tlink/send", {"text": "net at 8", "to": "qst"})
        self.assertEqual(tropo_pi.tlink_db().msg(r.get_json()["id"])["peer"], "QST")
        self.bridge({"radio": True, "call": "ZL1AAA-7"})
        r = self.post("/api/tlink/send", {"text": "me", "to": "ZL1AAA-7"})
        self.assertIn("own radio", r.get_json()["error"])
        self.assertEqual(self.post("/api/tlink/send", {"text": "not me", "to": "ZL1AAA-9"}).status_code, 200)

    def test_a_file_and_its_limit(self):
        self.on()
        blob = os.urandom(3000)
        r = self.upload("../notes one.bin", blob, to="ZL3CCC-5")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual((j["peer"], j["kind"], j["name"], j["bytes"], j["state"], j["img"], j["has_file"]),
                         ("ZL3CCC-5", "file", "notes one.bin", 3000, "queued", 0, True))
        self.assertTrue(30 < j["est_s"] < 60)
        db = tropo_pi.tlink_db()
        with open(db.path(db.msg(j["id"])["file"]), "rb") as f:
            self.assertEqual(f.read(), blob)
        # as the radio's side will send it: it fits the 2 min 30 s
        self.assertLess(tlink.least_air_s(len(tlink.pack_file(j["name"], blob))), tlink.AIR_MAX_S)
        r = self.upload("big.bin", os.urandom(link_store.FILE_MAX + 1))
        self.assertEqual(r.status_code, 400)
        self.assertIn("10 KB at most", r.get_json()["error"])
        self.assertEqual(self.upload("edge.bin", os.urandom(link_store.FILE_MAX)).status_code, 200)
        self.assertLess(tlink.least_air_s(len(tlink.pack_file("x" * 60, bytes(link_store.FILE_MAX)))), tlink.AIR_MAX_S - 15)
        self.assertEqual(self.upload("empty.bin", b"").get_json()["error"], "That file is empty")
        r = self.upload("all.bin", b"abc", to="QST")
        self.assertIn("one station", r.get_json()["error"])
        self.post("/api/tlink/settings", {"on": False})
        self.assertEqual(self.upload("off.bin", b"abc").get_json()["error"], "Turn the link on first")

    def test_a_photo_shrunk_to_the_size_picked(self):
        self.on()
        photo = jpeg()
        sizes = {}
        for z, most in (("small", 2400), ("medium", 5000), ("large", 10040)):
            r = self.upload("IMG 0042.JPG", photo, "image/jpeg", size=z)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            j = r.get_json()
            self.assertEqual((j["name"], j["img"]), ("IMG 0042.webp", 1))
            self.assertLessEqual(j["bytes"], most)
            sizes[z] = j["bytes"]
            got = self.get("/tlink/file/%d" % j["id"])
            self.assertEqual((got.status_code, got.mimetype), (200, "image/webp"))
            self.assertEqual(got.headers["X-Content-Type-Options"], "nosniff")
            got.close()
        self.assertTrue(sizes["small"] < sizes["medium"] < sizes["large"])
        self.assertEqual(self.upload("x.jpg", photo, "image/jpeg", size="huge").get_json()["error"], "Small, medium or large")
        r = self.upload("broken.jpg", b"not a photo at all", "image/jpeg")
        self.assertEqual(r.status_code, 400)
        self.assertIn("That photo", r.get_json()["error"])

    def test_again_delete_and_clear(self):
        self.on()
        db = tropo_pi.tlink_db()
        a = self.post("/api/tlink/send", {"text": "one"}).get_json()["id"]
        b = self.upload("f.bin", b"12345").get_json()["id"]
        stem = db.msg(b)["file"]
        self.assertIsNone(self.post("/api/tlink/msg/%d/again" % a).get_json()["id"])     # only one that failed
        db.set(a, state="failed", error="ZL2BBB didn't acknowledge it")
        db.set(b, state="failed", error="Stopped")
        a2 = self.post("/api/tlink/msg/%d/again" % a).get_json()["id"]
        b2 = self.post("/api/tlink/msg/%d/again" % b).get_json()["id"]
        self.assertEqual([(db.msg(i)["state"], db.msg(i)["text"], db.msg(i)["file"]) for i in (a2, b2)],
                         [("queued", "one", None), ("queued", None, stem)])
        self.assertEqual(self.delete("/api/tlink/msg/%d" % b).status_code, 200)         # the old one: the file is the new one's
        self.assertTrue(os.path.exists(db.path(stem)))
        self.assertEqual(self.delete("/api/tlink/msg/%d" % b2).status_code, 200)        # a waiting one: the radio's side is told
        self.assertFalse(os.path.exists(db.path(stem)))
        self.assertEqual(db.take_cmds(), [("stop", b2)])
        db.add("in", "ZL2BBB", "text", "received", text="hi")
        self.assertEqual(self.delete("/api/tlink/msgs").status_code, 200)
        self.assertEqual([m["id"] for m in db.list()], [a2])                            # what is going stays
        self.post("/api/tlink/settings", {"on": False})
        db.set(a2, state="failed")
        self.assertEqual(self.post("/api/tlink/msg/%d/again" % a2).get_json()["error"], "Turn the link on first")

    def test_what_came(self):
        db = tropo_pi.tlink_db()
        rev0 = self.get("/api/tlink").get_json()["revs"].get("msgs", 0)
        self.assertNotIn("msgs", self.get("/api/tlink?msgs=%d" % rev0).get_json())     # nothing new: not sent again
        db.add("in", "ZL2BBB", "text", "received", text="Tea is on at the hut\nBring milk", bytes=31)
        webp = b"RIFF\x24\x00\x00\x00WEBPVP8 " + bytes(40)
        pic = db.add("in", "ZL2BBB", "file", "received", name="hut.webp", bytes=len(webp), file=db.save_file("hut.webp", webp), img=1)
        page = b"<html><script>alert(1)</script></html>"
        doc = db.add("in", "ZL3CCC-5", "file", "received", name="plan.html", bytes=len(page), file=db.save_file("plan.html", page))
        svg = b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>"
        fake = db.add("in", "ZL3CCC-5", "file", "received", name="pic.jpg", bytes=len(svg), file=db.save_file("pic.jpg", svg), img=1)
        self.assertEqual(self.get("/api/status").get_json()["unread"]["tlink"], 4)
        news = [i for i in tropo_pi.summary_items(20) if i["kind"] == "tlink"]
        self.assertEqual(sorted(i["text"] for i in news), sorted([
            "70 cm link · Tea is on at the hut", "70 cm link · hut.webp", "70 cm link · plan.html", "70 cm link · pic.jpg"]))
        self.assertEqual({i["who"] for i in news}, {"ZL2BBB", "ZL3CCC-5"})
        self.assertIn("tlink", [i["kind"] for i in self.get("/api/summary").get_json()["items"]])
        j = self.get("/api/tlink?msgs=%d" % rev0).get_json()
        self.assertEqual([(m["peer"], m["kind"], m["img"], m["has_file"]) for m in j["msgs"]],
                         [("ZL2BBB", "text", 0, False), ("ZL2BBB", "file", 1, True), ("ZL3CCC-5", "file", 0, True),
                          ("ZL3CCC-5", "file", 1, True)])
        self.assertEqual(j["unread"], 4)
        self.assertEqual(self.get("/api/tlink?read=1").get_json()["unread"], 0)        # the page open: they are read
        self.assertEqual(self.get("/api/status").get_json()["unread"]["tlink"], 0)
        self.assertEqual([i for i in tropo_pi.summary_items(20) if i["kind"] == "tlink"], [])
        # a picture is shown only when its bytes are one's; anything else, whatever it is called, is only ever saved
        r = self.get("/tlink/file/%d" % pic)
        self.assertEqual(r.mimetype, "image/webp")
        self.assertNotIn("attachment", r.headers.get("Content-Disposition") or "")
        r.close()
        r = self.get("/tlink/file/%d?save=1" % pic)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r.close()
        for mid, name in ((doc, "plan.html"), (fake, "pic.jpg")):
            r = self.get("/tlink/file/%d" % mid)
            self.assertEqual(r.mimetype, "application/octet-stream")
            self.assertIn("attachment", r.headers["Content-Disposition"])
            self.assertIn(name, r.headers["Content-Disposition"])
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
            r.close()
        self.assertEqual(self.get("/tlink/file/99999").status_code, 404)
        os.remove(db.path(db.msg(doc)["file"]))
        self.assertEqual(self.get("/tlink/file/%d" % doc).status_code, 404)

    def test_only_from_the_panel(self):
        other = tropo_pi.app.test_client()            # a page from anywhere else: no X-Tropo
        for method, path in (("post", "/api/tlink/settings"), ("post", "/api/tlink/send"), ("post", "/api/tlink/file"),
                             ("post", "/api/tlink/msg/1/again"), ("delete", "/api/tlink/msg/1"), ("delete", "/api/tlink/msgs")):
            r = getattr(other, method)(path, json={"on": True, "text": "x", "to": "ZL2BBB"}, base_url=BASE)
            self.assertEqual(r.status_code, 403, path)
        self.assertEqual(self.get("/api/tlink").get_json()["settings"]["on"], False)
        self.assertEqual(tropo_pi.tlink_db().list(), [])

    def test_the_page(self):
        with open(os.path.join(HERE, "..", "pi", "panel.html"), encoding="utf-8") as f:
            html = f.read()
        sec = re.search(r'<section id="s-tlk"[^>]*>(.*?)</section>', html, re.S)
        self.assertIsNotNone(sec)
        self.assertIn('data-tab="s-more"', sec.group(0)[:120])
        self.assertIn('data-go="s-tlk"', html)
        for el in ("t-state", "t-onoff", "t-note", "t-keep", "t-peers", "t-list", "t-to", "t-text", "t-send", "t-photo",
                   "t-file", "t-size", "t-err", "t-lim", "t-clear", "t-coming"):
            self.assertIn('id="%s"' % el, sec.group(1), el)
        for path in ("/api/tlink?read=1", "/api/tlink/settings", "/api/tlink/send", "/api/tlink/file", "/api/tlink/msgs",
                     "/tlink/file/"):
            self.assertIn(path, html, path)
        # the radio's own callsign and the stations' are never written into the page: it shows what the Pi says
        self.assertNotRegex(sec.group(1).replace("ZL1ABC-7", ""), r"\bZL[0-9][A-Z]{2,3}\b")

    def test_mail_can_go_over_the_link(self):
        # More > Mail, Check-ins go by: the 70 cm link is the third way, kept as chosen, and said on the link's page
        # while the radio's data mode is on for mail alone
        r = self.c.post("/api/mail/settings", json={"link": "70cm"})
        self.assertEqual((r.status_code, r.get_json()["settings"]["link"]), (200, "70cm"))
        self.assertEqual(self.c.get("/api/mail/settings").get_json()["settings"]["link"], "70cm")
        self.bridge({"radio": True, "supported": True, "on": True, "want": True, "mail": True, "on_channel": True,
                     "hz": 432650000, "call": "ZL1AAA-10", "top": "1 kbit/s (FM radio)", "note": None})
        j = self.c.get("/api/tlink").get_json()
        self.assertEqual((j["status"]["mail"], j["settings"]["on"]), (True, False))
        self.assertEqual(self.c.post("/api/mail/settings", json={"link": "fm"}).get_json()["settings"]["link"], "fm")
        with open(os.path.join(os.path.dirname(tropo_pi.__file__), "panel.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn('<button data-v="70cm" data-name="link">70 cm link</button>', page)
        self.assertIn("for mail check-ins (More > Mail, 70 cm link)", page)

    def test_the_links_channel(self):
        # The page offers New Zealand's band plan's frequencies and tunes in 12.5 kHz steps; the bridge is asked to
        # tell the radio, which then says where it is
        self.bridge({"radio": True, "supported": True, "on": False, "want": False, "on_channel": True,
                     "hz": 432650000, "call": "ZL1AAA-7", "top": "1 kbit/s (FM radio)", "note": None})
        ch = self.get("/api/tlink").get_json()["channel"]
        self.assertEqual((ch["default"], ch["step"]), (432650000, 12500))
        self.assertEqual([x["hz"] for x in ch["spots"]], [432650000, 432575000, 432550000])
        db = tropo_pi.tlink_db()
        for body, hz in (({"step": 1}, 432662500), ({"step": -1}, 432637500), ({"hz": 432575000}, 432575000),
                         ({"mhz": "432.55"}, 432550000), ({"mhz": "432,4625"}, 432462500), ({"default": True}, 432650000)):
            r = self.post("/api/tlink/hz", body)
            self.assertEqual((r.status_code, r.get_json()["hz"]), (200, hz), body)
            self.assertEqual(db.take_cmds(), [("hz", hz)])
        for body, why in (({"mhz": "146.5"}, "The 70 cm band is 430 to 440 MHz"), ({"hz": 441000000}, "The 70 cm band"),
                          ({"mhz": "abc"}, "A frequency in MHz, like 432.650"), ({}, "A frequency in MHz")):
            r = self.post("/api/tlink/hz", body)
            self.assertEqual(r.status_code, 400, body)
            self.assertIn(why, r.get_json()["error"])
        self.assertEqual(db.take_cmds(), [])
        # not while a message is going, nor without the radio
        self.bridge({"radio": True, "supported": True, "on": True, "want": True, "on_channel": True, "going": True,
                     "hz": 432650000, "call": "ZL1AAA-7", "top": "1 kbit/s (FM radio)", "note": None})
        self.assertIn("Something is going over the link", self.post("/api/tlink/hz", {"step": 1}).get_json()["error"])
        self.bridge(None)
        self.assertIn("isn't answering", self.post("/api/tlink/hz", {"step": 1}).get_json()["error"])
        self.assertEqual(db.take_cmds(), [])


if __name__ == "__main__":
    unittest.main()
