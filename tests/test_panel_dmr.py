#!/usr/bin/env python3
# test_panel_dmr.py - the phone panel's DMR data API (pi/tramper_pi.py): the settings, messages and files queued for
# the radio's side with what each needs and its limits (a photo shrunk to the size picked, another file packed, 16 KB
# at most), the tests asked for, what came shown and saved, the list read again only when it changed, the Summary's
# news and the badge, and nothing changed but from the panel's page.
#
#   python3 -m unittest discover -s tests

import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["TRAMPER_PI_DATA"] = TMP.name
os.environ["TRAMPER_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import dmr_link    # noqa: E402
import tramper_pi  # noqa: E402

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


class TestPanelDmr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def setUp(self):
        db = tramper_pi.dmr()
        db.db.execute("DELETE FROM msgs")
        db.db.execute("DELETE FROM cmds")
        db.db.commit()
        db.put("test", None)
        db.set_settings({"on": False, "keep": False, "peer_id": "", "peer_name": ""})

    def post(self, path, body=None):
        return self.c.post(path, json=body or {}, base_url=BASE)

    def get(self, path):
        return self.c.get(path, base_url=BASE)

    def delete(self, path):
        return self.c.delete(path, base_url=BASE)

    def upload(self, filename, data, mimetype="application/octet-stream", **form):
        form["file"] = (io.BytesIO(data), filename, mimetype)
        return self.c.post("/api/dmr/file", data=form, content_type="multipart/form-data", base_url=BASE)

    def ready(self):
        self.assertEqual(self.post("/api/dmr/settings", {"on": True, "peer_id": "5300456"}).status_code, 200)

    def test_page_data_and_settings(self):
        j = self.get("/api/dmr").get_json()
        self.assertEqual(j["settings"], {"on": False, "keep": False, "peer_id": 0, "peer_name": ""})
        self.assertIsNone(j["status"])                  # no bridge running here
        self.assertIsNone(j["test"])
        self.assertEqual((j["msgs"], j["unread"]), ([], 0))
        lim = j["limits"]
        self.assertEqual((lim["text"], lim["file"], lim["air_s"]), (500, 16 * 1024, 150))
        # The times are for rate 1/2, as the DM-32UV sends data: the biggest file about 2 minutes, the speed test's
        # 10 full pieces under 40 s
        self.assertTrue(110 < lim["file_s"] < 125)
        self.assertEqual((lim["test_bytes"], lim["test_s"]), (5680, 38))
        self.assertEqual(sorted(lim["photo"]), ["large", "medium", "small"])
        self.assertTrue(lim["photo"]["small"]["air_s"] < 35 < lim["photo"]["medium"]["air_s"] < 70 <
                        lim["photo"]["large"]["air_s"] < 125)
        self.assertLessEqual(lim["photo"]["large"]["bytes"], lim["file"])
        # ... and for the rate the radio on the cable says it sends at, when it says another
        with mock.patch.object(tramper_pi, "bridge_status", return_value={"service": "active", "dmr": {"block": 16}}):
            fast = self.get("/api/dmr").get_json()["limits"]
        self.assertTrue(70 < fast["file_s"] < 85 and fast["photo"]["small"]["air_s"] < 22 and fast["test_s"] == 25)
        r = self.post("/api/dmr/settings", {"peer_id": " 5300 456", "peer_name": "Home"})
        self.assertEqual(r.get_json()["settings"], {"on": False, "keep": False, "peer_id": 5300456,
                                                    "peer_name": "Home"})
        # Kept on after a restart, for the station at home: a setting of its own, on or off whatever DMR data is
        self.assertIs(self.post("/api/dmr/settings", {"keep": True}).get_json()["settings"]["keep"], True)
        self.assertEqual(self.get("/api/dmr").get_json()["settings"]["on"], False)
        self.assertIs(self.post("/api/dmr/settings", {"keep": False}).get_json()["settings"]["keep"], False)
        for bad in ("abc", "99999999", "-1"):
            r = self.post("/api/dmr/settings", {"peer_id": bad})
            self.assertEqual(r.status_code, 400)
            self.assertIn("DMR ID", r.get_json()["error"])
        self.assertEqual(self.get("/api/dmr").get_json()["settings"]["peer_id"], 5300456)
        st = self.get("/api/status").get_json()
        self.assertIs(st["dmr_on"], False)
        self.post("/api/dmr/settings", {"on": True})
        self.assertIs(self.get("/api/status").get_json()["dmr_on"], True)

    def test_a_message_needs_the_other_station_and_data_on(self):
        r = self.post("/api/dmr/send", {"text": "hello"})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "Set your other station's DMR ID first"))
        self.post("/api/dmr/settings", {"peer_id": 5300456})
        r = self.post("/api/dmr/send", {"text": "hello"})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "Turn DMR data on first"))
        self.post("/api/dmr/settings", {"on": True})
        self.assertEqual(self.post("/api/dmr/send", {"text": "   "}).get_json()["error"], "Type a message first")
        r = self.post("/api/dmr/send", {"text": "\u00e9" * 251})
        self.assertEqual(r.status_code, 400)
        self.assertIn("502 bytes", r.get_json()["error"])
        mid = self.post("/api/dmr/send", {"text": "  At the hut\r\nAll good  "}).get_json()["id"]
        m = tramper_pi.dmr().msg(mid)
        self.assertEqual((m["dir"], m["peer"], m["kind"], m["state"], m["text"]),
                         ("out", 5300456, "text", "queued", "At the hut\nAll good"))
        self.assertEqual(self.post("/api/dmr/send", {"text": "x" * 500}).status_code, 200)
        # The page's list, read again only when it changed
        j = self.get("/api/dmr").get_json()
        self.assertEqual([m["text"][:6] for m in j["msgs"]], ["At the", "xxxxxx"])
        self.assertNotIn("msgs", self.get("/api/dmr?msgs=%d" % j["revs"]["msgs"]).get_json())
        tramper_pi.dmr().set(mid, state="sending", done=0)
        self.assertEqual(self.get("/api/dmr?msgs=%d" % j["revs"]["msgs"]).get_json()["msgs"][0]["state"], "sending")

    def test_a_file_packed_and_its_limit(self):
        self.assertEqual(self.upload("a.txt", b"x").get_json()["error"], "Set your other station's DMR ID first")
        self.ready()
        text = ("Day %d: fine, light westerly, river low.\n" * 200 % tuple(range(200))).encode()
        r = self.upload("trip log.txt", text, "text/plain")
        j = r.get_json()
        self.assertEqual(r.status_code, 200, j)
        self.assertEqual((j["kind"], j["name"], j["ftype"], j["state"], j["orig"]),
                         ("file", "trip log.txt", "Z", "queued", len(text)))
        self.assertLess(j["bytes"], len(text) // 3)
        self.assertEqual(j["pieces"], dmr_link.pieces(j["bytes"]))
        self.assertTrue(0 < j["est_s"] < 20)
        self.assertFalse(j["has_file"])                 # ours, packed: nothing to look at
        m = tramper_pi.dmr().msg(j["id"])
        with open(tramper_pi.dmr().path(m["file"]), "rb") as f:
            self.assertEqual(dmr_link.unpack_file("Z", f.read()), text)
        # What doesn't pack goes as it is, up to 16 KB; more is refused, saying so
        noise = os.urandom(dmr_link.FILE_MAX)
        j = self.upload("noise.bin", noise).get_json()
        self.assertEqual((j["ftype"], j["bytes"], j["pieces"]), ("B", dmr_link.FILE_MAX, 35))
        self.assertTrue(110 < j["est_s"] < 125)
        r = self.upload("more.bin", noise + b"x")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "more.bin is 16 KB: a file can be 16 KB at most over DMR data "
                         "(photos are shrunk instead)")
        self.assertEqual(self.upload("empty.txt", b"").get_json()["error"], "That file is empty")
        self.assertEqual(self.c.post("/api/dmr/file", data={}, content_type="multipart/form-data",
                                     base_url=BASE).get_json()["error"], "No file came")
        j = self.upload("../../etc/passwd", b"root:x:0:0\n" * 5).get_json()
        self.assertNotIn("/", j["name"])
        self.assertEqual(len(tramper_pi.dmr().list()), 3)

    def test_a_photo_shrunk_to_the_size_picked(self):
        self.ready()
        data = jpeg()
        sizes = {}
        for size in ("small", "medium", "large"):
            r = self.upload("IMG_0042.JPG", data, "image/jpeg", size=size, name="Summit view.jpg", orig_bytes="3456789")
            j = r.get_json()
            self.assertEqual(r.status_code, 200, j)
            self.assertEqual((j["kind"], j["ftype"], j["name"], j["orig"]), ("file", "P", "Summit view.webp", 3456789))
            self.assertTrue(j["has_file"] and j["w"] >= 160 and j["h"] >= 120)
            sizes[size] = j
            self.assertLessEqual(j["bytes"], dict(tramper_pi.DMR_PHOTO)[size])
            got = self.get("/dmr/file/%d" % j["id"])
            self.assertEqual((got.status_code, got.mimetype), (200, "image/webp"))
            self.assertEqual(got.data[:4] + got.data[8:12], b"RIFFWEBP")
            got.close()
        self.assertTrue(sizes["small"]["bytes"] <= sizes["medium"]["bytes"] <= sizes["large"]["bytes"])
        self.assertGreater(sizes["large"]["w"], 480)    # more room than an email's photo has
        self.assertTrue(sizes["small"]["est_s"] <= 30 and sizes["large"]["est_s"] <= 120)
        # Medium when none is said; a size that isn't one; a photo the Pi can't read
        self.assertLessEqual(self.upload("a.png", data, "image/png").get_json()["bytes"], 8000)
        self.assertEqual(self.upload("a.jpg", data, "image/jpeg", size="huge").get_json()["error"],
                         "Small, medium or large")
        r = self.upload("broken.jpg", b"not a picture at all", "image/jpeg")
        self.assertEqual(r.status_code, 400)
        self.assertIn("That photo", r.get_json()["error"])

    def test_again_delete_and_clear(self):
        self.ready()
        db = tramper_pi.dmr()
        a = self.post("/api/dmr/send", {"text": "one"}).get_json()["id"]
        b = self.post("/api/dmr/send", {"text": "two"}).get_json()["id"]
        db.set(a, state="failed", error="The other radio (5300456) didn't acknowledge it: 4 tries")
        db.set(b, state="sending")
        r = self.post("/api/dmr/msg/%d/again" % b)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "It is still going"))
        new = self.post("/api/dmr/msg/%d/again" % a).get_json()["id"]
        self.assertIsNone(db.msg(a))
        self.assertEqual((db.msg(new)["state"], db.msg(new)["text"], db.msg(new)["error"]), ("queued", "one", None))
        self.assertEqual(self.post("/api/dmr/msg/9999/again").status_code, 400)
        r = self.delete("/api/dmr/msg/%d" % b)
        self.assertEqual(r.status_code, 400)
        self.assertIn("going now", r.get_json()["error"])
        got = db.add("in", 5300456, "text", "received", text="hello", call="ZL1ABC")
        self.assertEqual(self.delete("/api/dmr/msg/%d" % got).status_code, 200)
        self.assertIsNone(db.msg(got))
        db.add("in", 5300456, "text", "received", text="hello again", call="ZL1ABC")
        self.assertEqual(self.delete("/api/dmr/msgs").status_code, 200)
        self.assertEqual([m["id"] for m in db.list()], [b, new])    # going and waiting: they stay
        # Sending again needs DMR data on too
        db.set(new, state="failed")
        self.post("/api/dmr/settings", {"on": False})
        self.assertEqual(self.post("/api/dmr/msg/%d/again" % new).get_json()["error"], "Turn DMR data on first")

    def test_the_tests(self):
        self.assertEqual(self.post("/api/dmr/test", {"kind": "link"}).get_json()["error"],
                         "Set your other station's DMR ID first")
        self.ready()
        self.assertEqual(self.post("/api/dmr/test", {"kind": "flood"}).status_code, 400)
        self.assertEqual(self.post("/api/dmr/test", {"kind": "speed"}).status_code, 200)
        tramper_pi.dmr().put("test", {"kind": "speed", "state": "running", "acked": 3, "pieces": 14})
        r = self.post("/api/dmr/test", {"kind": "link"})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "A test is under way"))
        self.assertEqual(self.get("/api/dmr").get_json()["test"]["acked"], 3)
        self.assertEqual(self.post("/api/dmr/test/stop").status_code, 200)
        self.assertEqual(tramper_pi.dmr().take_cmds(), [("test", {"kind": "speed"}), ("test_stop", None)])

    def test_what_came(self):
        db = tramper_pi.dmr()
        text = db.add("in", 5300456, "text", "received", text="Kettle is on\nSee you at six", call="ZL1ABC")
        notes = db.add("in", 5300456, "file", "received", name="hut book.txt", call="ZL1ABC", ftype="Z", bytes=40,
                       orig=11, file=db.save_file("hut book.txt", b"hello there"))
        photo = db.add("in", 5300456, "file", "received", name="hut.webp", call="ZL1ABC", ftype="P", bytes=30,
                       file=db.save_file("hut.webp", b"RIFF\x12\0\0\0WEBPVP8 rest"))
        fake = db.add("in", 5300789, "file", "received", name="page.webp", call="ZL2XYZ", ftype="P", bytes=30,
                      file=db.save_file("page.webp", b"<html><script>alert(1)</script>"))
        coming = db.add("in", 5300456, "file", "receiving", name="file", call="ZL1ABC", bytes=3000, pieces=7, done=2)
        ours = db.add("out", 5300456, "file", "received", name="notes.txt", ftype="Z", bytes=40,
                      file=db.save_file("notes.txt", b"packed"))
        j = self.get("/api/dmr").get_json()
        self.assertEqual(j["unread"], 4)                # what came whole and hasn't been seen
        v = {m["id"]: m for m in j["msgs"]}
        self.assertEqual([v[i]["has_file"] for i in (text, notes, photo, coming, ours)],
                         [False, True, True, False, False])
        # The Summary's news and the badge, until the page has shown them
        news = self.get("/api/summary").get_json()["items"]
        self.assertEqual({(n["kind"], n["who"]) for n in news}, {("dmr", "ZL1ABC"), ("dmr", "ZL2XYZ")})
        self.assertIn("DMR data \u00b7 Kettle is on", [n["text"] for n in news])
        self.assertEqual(self.get("/api/status").get_json()["unread"]["dmr"], 4)
        self.assertEqual(self.get("/api/dmr?read=1").get_json()["unread"], 0)
        self.assertEqual(self.get("/api/status").get_json()["unread"]["dmr"], 0)
        self.assertEqual([n for n in self.get("/api/summary").get_json()["items"] if n["kind"] == "dmr"], [])
        # A file is saved under its name; a photo is shown, if it is one; anything else is only ever saved
        r = self.get("/dmr/file/%d" % notes)
        self.assertEqual((r.status_code, r.data, r.mimetype), (200, b"hello there", "application/octet-stream"))
        self.assertIn('attachment; filename="hut book.txt"', r.headers["Content-Disposition"])
        r.close()
        r = self.get("/dmr/file/%d" % photo)
        self.assertEqual((r.status_code, r.mimetype), (200, "image/webp"))
        self.assertNotIn("attachment", r.headers.get("Content-Disposition", ""))
        r.close()
        r = self.get("/dmr/file/%d" % fake)
        self.assertEqual(r.mimetype, "application/octet-stream")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r.close()
        for mid in (text, coming, ours, 99999):
            self.assertEqual(self.get("/dmr/file/%d" % mid).status_code, 404, mid)
        os.remove(db.path(db.msg(notes)["file"]))
        self.assertEqual(self.get("/dmr/file/%d" % notes).status_code, 404)

    def test_mail_can_go_by_dmr_data(self):
        st = self.get("/api/mail/settings").get_json()["settings"]
        self.assertEqual(st["link"], "fm")                  # packet radio, unless changed
        self.assertEqual(self.post("/api/mail/settings", {"link": "dmr"}).get_json()["settings"]["link"], "dmr")
        r = self.post("/api/mail/settings", {"link": "smoke"})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "Mail goes by FM packet or by DMR data"))
        self.assertEqual(self.get("/api/mail/settings").get_json()["settings"]["link"], "dmr")
        self.assertEqual(self.post("/api/mail/settings", {"link": "fm"}).get_json()["settings"]["link"], "fm")

    def test_only_from_the_panel(self):
        c = tramper_pi.app.test_client()                # a page from anywhere else: no X-Tramper
        refused = {"ok": False, "error": "Only from the Kerchunk panel"}
        tramper_pi.dmr().set_settings({"on": True, "peer_id": 5300456})
        for method, path in (("post", "/api/dmr/send"), ("post", "/api/dmr/settings"), ("post", "/api/dmr/file"),
                             ("post", "/api/dmr/test"), ("post", "/api/dmr/test/stop"),
                             ("post", "/api/dmr/msg/1/again"), ("delete", "/api/dmr/msg/1"),
                             ("delete", "/api/dmr/msgs")):
            r = getattr(c, method)(path, json={"text": "x", "on": False, "kind": "link"}, base_url=BASE)
            self.assertEqual((r.status_code, r.get_json()), (403, refused), path)
        self.assertEqual(tramper_pi.dmr().list(), [])
        self.assertEqual(tramper_pi.dmr().take_cmds(), [])
        self.assertTrue(tramper_pi.dmr().settings()["on"])
        self.assertEqual(c.get("/api/dmr", base_url=BASE).status_code, 200)     # reading stays open


if __name__ == "__main__":
    unittest.main()
