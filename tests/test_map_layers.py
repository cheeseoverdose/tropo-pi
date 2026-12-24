#!/usr/bin/env python3
# test_map_layers.py - the map's layers as they're used, in a headless Chrome (pi/map.js, pi/panel.html): the button
# says which layer is showing; the sea floor picked with none on the Pi opens the card that loads one; one loaded there
# as from a computer with the T-Deck's card in it shows at once, on the APRS page's map too, and again the next time;
# the topo map picked is the topo map again. With the sea floor picked, in either of its colours, there isn't a contour
# line or a spot height on the map, on its tiles or anywhere round them, at any zoom. The aerial photos the same, from
# their own card: the photos themselves on the map where their tiles are, close in and far out, one layer at a time with
# the sea floor, and gone when removed.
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
# The GPS page's map, once it's all drawn: how many of its pixels are orange or brown (and at least so bright), as contour
# lines are on any map here; and how many are the bare land
COUNT = """([least, land]) => {
  const n = { lines: 0, land: 0 }, d = gmap.ctx.getImageData(0, 0, gmap.cv.width, gmap.cv.height).data;
  for (let i = 0; i < d.length; i += 4) {
    const [r, g, b] = [d[i], d[i + 1], d[i + 2]], hue = (g - b) / (r - b);
    if (r >= least && r - b > 45 && hue > 0.42 && hue < 0.8) n.lines++;
    if (r === land[0] && g === land[1] && b === land[2]) n.land++;
  }
  return n;
}"""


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
        # The photos, with a zoom the builder hasn't finished (its folder not yet named): that one isn't the map's
        for name, data in list(packs.AERIAL.items()) + [("info.txt", packs.AERIAL_INFO.encode()),
                                                         ("16.part/1012_624.tdp", packs.AERIAL["15/506_312.tdp"])]:
            path = os.path.join(self.card, "aerial", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        self.pack = map_packs.Pack(os.path.join(tmp.name, "pi", "sea"))
        self.photos = map_packs.Pack(os.path.join(tmp.name, "pi", "aerial"), "aerial")
        for obj, name, value in ((tropo_pi, "SEA", self.pack), (tropo_pi, "AERIAL", self.photos),
                                 (tropo_pi, "card_read_only", lambda: False)):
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

    def count(self, lat, lon, r, least=0, land=packs.LAND):
        """COUNT there, at r meters a pixel, once it's all drawn"""
        self.look(lat, lon, r)
        self.page.wait_for_function("!gmap.dirty && !gmap.queue.length && !gmap.frame", timeout=60000)
        self.page.wait_for_timeout(300)
        return self.page.evaluate(COUNT, [least, list(land)])

    def test_no_topo_with_the_sea_floor(self):
        g, hills = self.page, (-36.80, 175.62, 8)           # behind Whitianga
        self.open()
        g.wait_for_function("gmap.topo", timeout=60000)
        g.evaluate("""() => {           // the spot heights, as their figures are written
          const write = gmap.ctx.fillText.bind(gmap.ctx);
          window.heights = [];
          gmap.ctx.fillText = (t, ...at) => {
            if (/^\\d+$/.test(t) && gmap.ctx.font.startsWith("10px")) heights.push(t);
            write(t, ...at);
          };
        }""")
        self.assertGreater(self.count(*hills)["lines"], 500)
        self.assertGreater(g.evaluate("heights.length"), 1)
        g.set_input_files("#g-sea-files", self.card)
        g.wait_for_function("gmap.seaOn && document.querySelector('#g-sea-st').textContent === 'On the Pi'")
        # Those hills, the edge of the map that was loaded, and its middle; from where the first contour lines come in to a
        # few houses. (Less than 20: the soft edge of a highway or a hut can have the colour here and there)
        for layer, least, land in (("sea", 0, packs.LAND), ("dark", 90, packs.BROWN)):
            self.pick(layer)
            g.evaluate("() => { heights = []; }")
            for lat, lon in (hills[:2], (-36.77, 175.80), (-36.70, 175.95)):
                for r in (60, 24, 8, 4, 2, 0.6):
                    self.assertLess(self.count(lat, lon, r, least, land)["lines"], 20, (layer, lat, lon, r))
            self.assertGreater(self.count(*hills, least, land)["land"], 50000)
            self.assertEqual(g.evaluate("heights"), [])
        self.pick("topo")                                   # and the topo map is the topo map
        self.assertGreater(self.count(*hills)["lines"], 500)
        self.assertGreater(g.evaluate("heights.length"), 1)
        self.assertEqual(self.errors, [])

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
        self.assertNotIn("Not on the Pi", g.text_content(MENU + ' [data-layer="sea"]'))
        self.assertIsNone(self.photos.info())               # (the card's photos stayed on the card)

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
        self.assertEqual(g.evaluate("[gmap.c.land, gmap.c.water]"), ["#392808", "#000000"])         # (its own land and sea)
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

    def look(self, lat, lon, r):
        """The GPS map there, at r meters a pixel, drawn"""
        self.page.evaluate("([lat, lon, r]) => { const g = TropoMap.lib.grid(lat, lon); gmap.center(g[0], g[1], r); }",
                           [lat, lon, r])

    def colour(self, z, x, y, r):
        """What the GPS map shows on a tile's square, with the tile in the middle of it at r meters a pixel: the colour
        most of five places on it have (a name may be over one)"""
        self.look(*self.page.evaluate("([z, x, y]) => [TropoMap.lib.tileLat(y + 0.5, z), TropoMap.lib.tileLon(x + 0.5, z)]",
                                      [z, x, y]), r)
        self.page.wait_for_function("([z, x, y]) => TropoMap.lib.AERIAL.tile(z, x, y)", arg=[z, x, y])
        self.page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        got = self.page.evaluate("""([z, x, y]) => [[0.3, 0.7], [0.7, 0.3], [0.15, 0.45], [0.55, 0.9], [0.85, 0.6]].map(([u, v]) => {
            const L = TropoMap.lib, g = L.grid(L.tileLat(y + v, z), L.tileLon(x + u, z)), d = gmap.dpr;
            return [...gmap.ctx.getImageData(Math.round(gmap.sx(g[0]) * d), Math.round(gmap.sy(g[1]) * d), 1, 1).data].slice(0, 3);
        })""", [z, x, y])
        return sorted(got, key=lambda c: sum(sum(abs(a - b) for a, b in zip(c, o)) for o in got))[0]

    def checked(self):
        """The layers the GPS map's menu has marked as showing: one, always"""
        return self.page.evaluate("[...document.querySelectorAll('#g-mapbox .tm-menu [aria-checked=true]')].map(b => b.dataset.layer)")

    def assertColour(self, got, want, what):
        self.assertLess(max(abs(a - b) for a, b in zip(got, want)), 26, "%s: %s, not %s" % (what, got, want))

    def test_the_photos(self):
        g = self.page
        self.open()
        g.click(LAYER)
        self.assertIn("tap to load them", g.inner_text(MENU + ' [data-layer="aerial"]'))
        g.keyboard.press("Escape")
        self.pick("aerial")                                 # none there: their card, and the topo map still
        self.assertEqual(g.evaluate("['#g-aerial', '#g-sea'].map(q => document.querySelector(q).open)"), [True, False])
        self.assertEqual((g.inner_text(LAYER), g.evaluate("gmap.layerId")), ("Topo map", "topo"))
        self.look(-36.6, 175.8, 3)
        before = g.evaluate("[...gmap.ctx.getImageData(300, 300, 1, 1).data].slice(0, 3)")

        g.set_input_files("#g-aerial-files", self.card)     # the card's maps folder picked: only the photos go
        g.wait_for_function("gmap.layerId === 'aerial' && document.querySelector('#g-aerial-st').textContent === 'On the Pi'")
        self.assertEqual(g.inner_text(LAYER), "Aerial photos")
        i = self.photos.info()
        self.assertEqual((i["files"], i["tiles"], i["zmin"], i["zmax"]), (2, 10, 8, 15))
        self.assertIsNone(self.pack.info())
        self.assertIn("Sourced from LINZ. CC BY 4.0", g.inner_text("#g-mapbox .tm-credit"))
        self.assertEqual(g.evaluate("[gmap.seaOn, gmap.el.classList.contains('tm-light')]"), [False, False])
        self.assertIn("On the map", g.inner_text("#g-aerial-what"))
        g.click("#g-mapbox .tm-credit")
        about = g.inner_text("#g-mapbox .tm-about")
        for words in ("Aerial photos", "North Island 2026-12-23", "LINZ Basemaps", "flown in different years"):
            self.assertIn(words, about)
        g.click("#g-mapbox .tm-x")

        # The photos themselves are on the map where their tiles are: close in, a tile of zoom 15 in its own colour...
        self.assertColour(self.colour(15, 32384, 19968, 3), packs.PHOTO[0], "a photo close in")
        self.assertEqual(g.evaluate("gmap.wanted().z"), 15)
        self.assertColour(self.colour(15, 32385, 19968, 3), packs.PHOTO[1], "and the one beside it")
        # ...and far out the one tile of zoom 8, laid in its pieces, over the Pi's own map
        far = self.colour(8, 253, 156, 900)
        self.assertEqual(g.evaluate("[gmap.wanted().z, TropoMap.lib.Pack.pieces(8)]"), [8, 4])
        self.assertColour(far, packs.PHOTO[5], "a photo far out")
        self.assertNotEqual(far, before)

        self.open()                                         # the next time, as it was left; the APRS map too
        g.wait_for_function("gmap.layerId === 'aerial'")
        g.evaluate("go('s-aprs')")
        g.wait_for_function("amap && amap.layerId === 'aerial'")
        self.assertEqual(g.inner_text("#ap-mapbox .tm-layer"), "Aerial photos")
        g.evaluate("go('s-gps')")

        g.set_input_files("#g-sea-files", self.card)        # the sea floor too: one layer at a time
        g.wait_for_function("gmap.seaOn && document.querySelector('#g-sea-st').textContent === 'On the Pi'")
        self.assertEqual(g.evaluate("[gmap.layerId, gmap.el.classList.contains('tm-light')]"), ["sea", True])
        self.assertEqual(self.photos.info()["tiles"], 10)
        self.pick("aerial")
        self.assertEqual(g.evaluate("[gmap.layerId, gmap.seaOn, amap.layerId, gmap.el.classList.contains('tm-light')]"),
                         ["aerial", False, "aerial", False])
        self.assertIn("Sourced from LINZ. CC BY 4.0", g.inner_text("#g-mapbox .tm-credit"))
        g.click(LAYER)
        self.assertNotIn("Not on the Pi", g.text_content(MENU))
        self.assertEqual(g.evaluate("[...document.querySelectorAll('#g-mapbox .tm-menu [data-layer]')].map(b => b.dataset.layer)"),
                         ["topo", "sea", "dark", "aerial"])
        self.assertEqual(self.checked(), ["aerial"])
        g.keyboard.press("Escape")

        # The sea floor in its dark colours, then the photos, and the next time the photos still: its dark tiles are its
        # own, a photo has the one set of colours, and the page's dark map is round both
        self.pick("dark")
        g.wait_for_function("gmap.seaOn && TropoMap.lib.SEA.other")
        self.assertEqual((g.inner_text(LAYER), self.checked()), ("Sea floor: dark", ["dark"]))
        asked = []
        g.on("request", lambda r: asked.append(r.url) if "/maps/aerial/" in r.url and r.url.rsplit("/", 1)[-1][0].isdigit() else None)
        self.pick("aerial")
        self.assertEqual(g.evaluate("[gmap.layerId, gmap.seaOn, gmap.el.classList.contains('tm-light')]"), ["aerial", False, False])
        self.assertEqual((g.inner_text(LAYER), self.checked()), ("Aerial photos", ["aerial"]))
        self.assertColour(self.colour(15, 32386, 19969, 3), packs.PHOTO[2], "a photo, after the dark sea floor")
        self.assertFalse(any("c=dark" in u for u in asked), asked[:3])
        self.open()
        g.wait_for_function("gmap.layerId === 'aerial'")
        self.assertEqual(g.evaluate("['tmap.sea', 'tmap.dark', 'tmap.aerial'].map(k => localStorage.getItem(k))"), ["0", "1", "1"])
        self.pick("sea")                                    # and the sea floor picked is the light one again
        g.wait_for_function("gmap.seaOn && !TropoMap.lib.SEA.other")
        self.assertEqual(g.evaluate("[gmap.layerId, gmap.el.classList.contains('tm-light')]"), ["sea", True])
        self.pick("aerial")

        g.evaluate("document.querySelector('#g-aerial').open = true")   # removed: the topo map again, the sea floor kept
        g.click("#g-aerial-del")
        g.click("#ask-ok")
        g.wait_for_function("gmap.layerId === 'topo' && document.querySelector('#g-aerial-st').textContent === 'Not on the Pi'")
        self.assertEqual((self.photos.info(), self.pack.info()["tiles"]), (None, 13))
        g.click(LAYER)
        self.assertIn("tap to load them", g.inner_text(MENU + ' [data-layer="aerial"]'))
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
