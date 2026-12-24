#!/usr/bin/env python3
# test_map_layers.py - the map's layers as they're used, in a headless Chrome (pi/map.js, pi/panel.html): the button
# says which layer is showing; the sea floor picked with none on the Pi opens the card that loads one; one loaded there
# as from a computer with the T-Deck's card in it shows at once, on the APRS page's map too, and again the next time;
# the topo map picked is the topo map again.
#
# Needs Python's playwright and a Chrome or Chromium; skipped without them:
#   python3 -m unittest tests.test_map_layers

import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [p for p in (HERE, os.path.join(HERE, "..", "pi")) if p not in sys.path]
import test_map_packs as packs      # noqa: E402  (first: it gives the panel a folder of ours when it's run alone)
import map_packs    # noqa: E402
import tropo_pi     # noqa: E402

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

LAYER, MENU = "#g-mapbox .tm-layer", "#g-mapbox .tm-menu"


@unittest.skipUnless(sync_playwright, "needs playwright")
class TestLayers(unittest.TestCase):
    def setUp(self):
        from werkzeug.serving import make_server
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.card = os.path.join(tmp.name, "card", "maps")
        for name, data in list(packs.SEA.items()) + [("info.txt", packs.INFO.encode()), ("names.txt", packs.NAMES.encode()),
                                                         ("colours.txt", packs.DARK.encode())]:
            path = os.path.join(self.card, "sea", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        os.makedirs(os.path.join(self.card, "topo", "15"))              # the card's other maps stay on it
        with open(os.path.join(self.card, "topo", "15", "506_312.tdp"), "wb") as f:
            f.write(packs.SEA["15/506_312.tdp"])
        self.pack = map_packs.Pack(os.path.join(tmp.name, "pi", "sea"))
        for obj, name, value in ((tropo_pi, "SEA", self.pack), (tropo_pi, "card_read_only", lambda: False)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        srv = make_server("127.0.0.1", 0, tropo_pi.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = "http://127.0.0.1:%d/#gps" % srv.server_port
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        for kw in ({}, {"channel": "chrome"}):
            try:
                b = pw.chromium.launch(args=["--no-sandbox"], **kw)
                break
            except Error:
                continue
        else:
            self.skipTest("needs a Chrome or Chromium")
        self.addCleanup(b.close)
        self.page = b.new_page(viewport={"width": 1000, "height": 800})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self):
        g = self.page
        g.goto(self.url)
        g.click('nav button[data-s="s-gps"]')
        g.wait_for_function("gmap && gmap.base")

    def pick(self, layer, box="#g-mapbox"):
        self.page.click(box + " .tm-layer")
        self.page.click('%s .tm-menu [data-layer="%s"]' % (box, layer))

    def test_layers(self):
        g = self.page
        self.open()
        self.assertEqual(g.inner_text(LAYER), "Topo map")
        g.click(LAYER)
        self.assertIn("Not on the Pi yet", g.inner_text(MENU))
        g.keyboard.press("Escape")
        self.assertTrue(g.is_hidden(MENU))
        self.assertFalse(g.evaluate("document.querySelector('#g-sea').open"))
        self.pick("sea")                                    # none there: its card, and the topo map still
        self.assertTrue(g.evaluate("document.querySelector('#g-sea').open"))
        self.assertEqual((g.inner_text(LAYER), g.evaluate("gmap.seaOn")), ("Topo map", False))

        g.set_input_files("#g-sea-files", self.card)
        g.wait_for_function("gmap.seaOn && document.querySelector('#g-sea-st').textContent === 'On the Pi'")
        self.assertEqual(g.inner_text(LAYER), "Sea floor")
        self.assertEqual((self.pack.info()["files"], self.pack.info()["tiles"]), (3, 13))
        g.wait_for_function("gmap.seaWanted().want.length > 0")            # and the map has gone to it
        self.assertEqual(g.evaluate("TropoMap.lib.SEA.names.map(n => n.lines.join(' '))"),
                         ["A Reserve: no fishing", "Never Fail Rock", "T\u016bhua Bay"])         # with its names
        self.assertIn("Not for navigation", g.inner_text("#g-mapbox .tm-credit"))
        self.assertNotIn("Not on the Pi", g.text_content(MENU))

        # the same map in its other colours: its own row in the menu, dark tiles, light names, the page's dark map under it
        self.assertEqual(self.pack.info()["dark"]["title"], "Dark")
        self.assertIn("Sea floor: dark", g.text_content(MENU))
        asked = []
        g.on("request", lambda r: asked.append(r.url) if "/maps/sea/" in r.url and r.url.rsplit("/", 1)[-1][0].isdigit() else None)
        self.pick("dark")
        g.wait_for_function("gmap.seaOn && TropoMap.lib.SEA.other && [...TropoMap.lib.SEA.tiles.values()].some(t => t.img)")
        self.assertEqual(g.inner_text(LAYER), "Sea floor: dark")
        self.assertTrue(asked and all(u.endswith("?c=dark") for u in asked), asked[:3])
        self.assertEqual(g.evaluate("[TropoMap.lib.SEA.other.ink, gmap.el.classList.contains('tm-light')]"), ["#ffffff", False])
        del asked[:]
        self.pick("sea")
        g.wait_for_function("gmap.seaOn && !TropoMap.lib.SEA.other && [...TropoMap.lib.SEA.tiles.values()].some(t => t.img)")
        self.assertFalse(any("c=dark" in u for u in asked), asked[:3])       # (its own may be the browser's already)
        self.assertEqual((g.inner_text(LAYER), g.evaluate("gmap.el.classList.contains('tm-light')")), ("Sea floor", True))
        self.pick("dark")

        self.open()                                         # the next time, as it was left
        g.wait_for_function("gmap.seaOn && TropoMap.lib.SEA.other")
        self.pick("sea")
        g.wait_for_function("gmap.seaOn && !TropoMap.lib.SEA.other")
        g.evaluate("go('s-aprs')")
        g.wait_for_function("amap && amap.seaOn")
        self.pick("topo", "#ap-mapbox")
        self.assertEqual(g.evaluate("[amap.seaOn, gmap.seaOn]"), [False, False])
        self.assertEqual(g.inner_text("#ap-mapbox .tm-layer"), "Topo map")
        self.assertIn("Sourced from LINZ", g.inner_text("#ap-mapbox .tm-credit"))
        self.assertEqual(self.errors, [])

    def test_an_older_map(self):
        # A map built before the builder gave it dark colours and names of its own: the menu still lists the dark sea
        # floor, saying this map has none; picking it changes nothing and opens the card, which says what to do
        g = self.page
        for name in ("colours.txt", "names.txt"):
            os.remove(os.path.join(self.card, "sea", name))
        self.open()
        self.pick("sea")
        g.set_input_files("#g-sea-files", self.card)
        g.wait_for_function("gmap.seaOn && document.querySelector('#g-sea-st').textContent === 'On the Pi'")
        self.assertIsNone(self.pack.info()["dark"])
        g.click(LAYER)
        row = g.locator(MENU + ' [data-layer="dark"]')
        self.assertEqual(row.inner_text().split("\n"), ["Sea floor: dark", "Not in this map: it needs a newer one"])
        self.assertEqual(row.get_attribute("aria-checked"), "false")
        g.evaluate("document.querySelector('#g-sea').open = false")
        row.click()
        self.assertTrue(g.is_hidden(MENU))
        self.assertEqual((g.inner_text(LAYER), g.evaluate("gmap.seaOn"), g.evaluate("!!TropoMap.lib.SEA.other")), ("Sea floor", True, False))
        self.assertTrue(g.evaluate("document.querySelector('#g-sea').open"))
        g.wait_for_selector("#g-sea-old", state="visible")
        said = g.inner_text("#g-sea-old")
        for words in ("no dark colours", "names are part of its pictures", "Load newer", "maps\\sea"):
            self.assertIn(words, said)
        self.assertIn("no dark colours", g.inner_text("#toast"))
        self.assertEqual(g.evaluate("localStorage.getItem('tmap.dark')"), "0")      # and it isn't kept as picked

        # the newer map loaded over it: the note goes, and dark is there to pick
        for name, data in (("colours.txt", packs.DARK.encode()), ("names.txt", packs.NAMES.encode())):
            with open(os.path.join(self.card, "sea", name), "wb") as f:
                f.write(data)
        g.set_input_files("#g-sea-files", self.card)
        g.wait_for_function("TropoMap.lib.SEA.info && TropoMap.lib.SEA.info.dark")
        g.wait_for_selector("#g-sea-old", state="hidden")
        self.pick("dark")
        g.wait_for_function("gmap.seaOn && TropoMap.lib.SEA.other")
        self.assertEqual(g.inner_text(LAYER), "Sea floor: dark")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
