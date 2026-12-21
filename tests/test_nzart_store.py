#!/usr/bin/env python3
# test_nzart_store.py - NZART's repeater maps and band plans on the Pi (pi/nzart_store.py) against a stand-in for
# nzart.org.nz on localhost: the maps and their titles read from the page as NZART lays it out, the band plan's pages
# drawn as pictures, nothing downloaded again while unchanged (ETag), last year's files gone, the files the page linked
# in June 2026 when the page can't be read, and no internet as an error to show.
#
#   python3 -m unittest discover -s tests

import hashlib
import http.server
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import nzart_store as nz  # noqa: E402

TITLES = [("North Island VHF Repeaters", "VHF-NI"), ("South Island VHF Repeaters", "VHF-SI"),
          ("North Island UHF Repeaters", "UHF-NI"), ("Wellington & Wairarapa UHF & VHF Repeaters", "WW")]


def png(color, size=(64, 45)):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def pdf(pages):
    b = io.BytesIO()
    ims = [Image.new("RGB", (200, 280), c) for c in pages]
    ims[0].save(b, "PDF", save_all=True, append_images=ims[1:])
    return b.getvalue()


class FakeNZART:
    def __init__(self, folder="2026/07", maps=TITLES):
        self.files, self.pages, self.hits = {}, {}, []
        self.set(folder, maps)
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path in fake.pages:
                    body = fake.pages[self.path].replace("HOST", fake.url).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                data = fake.files.get(self.path)
                if data is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                etag = '"%s"' % hashlib.sha1(data).hexdigest()
                if self.headers.get("If-None-Match") == etag:
                    fake.hits.append(("304", self.path))
                    self.send_response(304)
                    self.end_headers()
                    return
                fake.hits.append(("200", self.path))
                self.send_response(200)
                self.send_header("ETag", etag)
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def set(self, folder, maps):
        up = "/wp-content/uploads/" + folder + "/"
        self.files = {}
        blocks = []
        for i, (title, base) in enumerate(maps):
            self.files[up + base + "-scaled.png"] = png((i * 40, 90, 200), (128, 90))
            self.files[up + base + "-400x284.png"] = png((i * 40, 90, 200))
            blocks.append('<div class="et_pb_gallery_item"><a href="HOST%s%s-scaled.png" title="%s">'
                          '<img decoding="async" src="HOST%s%s-400x284.png" alt="" width="400" height="284"></a>'
                          '<h3 class="et_pb_gallery_title">%s</h3></div>' % (up, base, title.replace("&", "&amp;"),
                                                                            up, base, title.replace("&", "&amp;")))
        self.files[up + "repeater-maps-2026-July.pdf"] = pdf(["white"])
        self.pages["/info/repeater-maps"] = (
            '<html><body><a href="HOST/"><img src="HOST/logo.png" alt="NZART"></a><ul><li>These maps were updated in '
            'June 2026.</li></ul>' + "".join(blocks) + '<h2>Printable Copy</h2><p><a href="HOST' + up +
            'repeater-maps-2026-July.pdf">repeater-maps-2026-July</a></p></body></html>')
        self.files["/wp-content/uploads/2024/11/NZ-2m-70cm-Band-Plan-2022-final.pdf"] = pdf(["white", "yellow"])
        self.files[up + "Bandplan-2026-June.pdf"] = pdf(["white"])
        self.files["/wp-content/uploads/2024/11/33cm-Band-Plan-2021.pdf"] = pdf(["white"])
        self.pages["/info/band-plans/"] = (
            '<html><body><p><a href="HOST' + up + 'Bandplan-2026-June.pdf">Click here for a printable copy of the '
            'current band plan (updated June 2026).</a></p><h2>2 m/70 cm Band Plan</h2><p><a href="HOST/wp-content/'
            'uploads/2024/11/NZ-2m-70cm-Band-Plan-2022-final.pdf">Download a copy of the 2 m/70 cm Band Plan from this '
            'link.</a></p><p><a href="HOST/wp-content/uploads/2024/11/33cm-Band-Plan-2021.pdf">33 cm</a></p>'
            '</body></html>')

    def stop(self):
        self.server.shutdown()


class TestNzart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        nz.ROOT = os.path.join(self.tmp.name, "nzart")
        nz.FILES = os.path.join(nz.ROOT, "files")
        nz.INDEX = os.path.join(nz.ROOT, "index.json")
        self.site = FakeNZART()
        nz.MAPS_PAGE = self.site.url + "/info/repeater-maps"
        nz.PLANS_PAGE = self.site.url + "/info/band-plans/"
        self.lines = []

    def tearDown(self):
        self.site.stop()
        self.tmp.cleanup()

    def log(self, *a):
        self.lines.append(" ".join(str(x) for x in a))

    def test_fetch(self):
        ix = nz.fetch(log=self.log)
        self.assertTrue(ix["ok"], ix.get("error"))
        self.assertEqual([m["title"] for m in ix["maps"]], [t for t, _ in TITLES])
        self.assertEqual(ix["maps"][3]["file"], "WW-scaled.png")
        self.assertEqual(ix["maps"][3]["thumb_file"], "WW-400x284.png")
        self.assertEqual(ix["maps_updated"], "June 2026")
        self.assertEqual(ix["maps_pdf"]["file"], "repeater-maps-2026-July.pdf")
        p2 = next(p for p in ix["plans"] if p["kind"] == "2m70")
        pall = next(p for p in ix["plans"] if p["kind"] == "all")
        self.assertEqual(p2["file"], "NZ-2m-70cm-Band-Plan-2022-final.pdf")
        self.assertEqual(p2["updated"], "2022")
        self.assertEqual(pall["file"], "Bandplan-2026-June.pdf")
        self.assertEqual(pall["updated"], "June 2026")
        if shutil.which("pdftoppm"):
            self.assertEqual(p2["pages"], ["NZ-2m-70cm-Band-Plan-2022-final-p1.png",
                                           "NZ-2m-70cm-Band-Plan-2022-final-p2.png"])
            with Image.open(nz.file_path(p2["pages"][1])) as im:
                self.assertGreater(im.width, 300)
                self.assertEqual(im.convert("RGB").getpixel((im.width // 2, im.height // 2)), (255, 255, 0))
        for m in ix["maps"]:
            self.assertIsNotNone(nz.file_path(m["file"]))
        self.assertIsNone(nz.file_path("../index.json"))
        # a day hasn't passed: nothing asked
        n = len(self.site.hits)
        nz.fetch(log=self.log)
        self.assertEqual(len(self.site.hits), n)
        # asked again: every file answered 304, none downloaded again
        ix = nz.fetch(force=True, log=self.log)
        new = self.site.hits[n:]
        self.assertTrue(new and all(code == "304" for code, _ in new), new)
        self.assertTrue(ix["ok"])

    def test_next_year(self):
        nz.fetch(log=self.log)
        self.site.set("2027/07", TITLES[:3] + [("Beacon Map", "Beacon_Map")])
        ix = nz.fetch(force=True, log=self.log)
        self.assertEqual(ix["maps"][3]["title"], "Beacon Map")
        names = os.listdir(nz.FILES)
        self.assertNotIn("WW-scaled.png", names)
        self.assertIn("Beacon_Map-scaled.png", names)
        self.assertTrue(all(u.startswith(self.site.url) for u in ix["http"]))
        self.assertFalse(any("/2026/07/VHF" in u for u in ix["http"]))

    def test_page_unreadable(self):
        # the page moved: the maps NZART linked in June 2026, from where they were
        self.site.pages.pop("/info/repeater-maps")
        saved = nz.UP, nz.KNOWN_MAPS, nz.KNOWN_MAPS_PDF
        nz.UP = self.site.url + "/wp-content/uploads/"
        nz.KNOWN_MAPS = [(t, "2026/07/" + b) for t, b in TITLES]
        nz.KNOWN_MAPS_PDF = nz.UP + "2026/07/repeater-maps-2026-July.pdf"
        try:
            ix = nz.fetch(log=self.log)
        finally:
            nz.UP, nz.KNOWN_MAPS, nz.KNOWN_MAPS_PDF = saved
        self.assertTrue(ix["ok"], ix.get("error"))
        self.assertEqual(len(ix["maps"]), 4)
        self.assertEqual(ix["maps_updated"], "June 2026")
        self.assertEqual(ix["maps_pdf"]["file"], "repeater-maps-2026-July.pdf")

    def test_no_internet(self):
        nz.MAPS_PAGE = nz.PLANS_PAGE = "http://127.0.0.1:9/info/repeater-maps"
        ix = nz.fetch(log=self.log)
        self.assertFalse(ix["ok"])
        self.assertTrue(ix["error"].startswith("No internet"), ix["error"])
        with open(nz.INDEX) as f:
            self.assertEqual(json.load(f)["ok"], False)


if __name__ == "__main__":
    unittest.main()
