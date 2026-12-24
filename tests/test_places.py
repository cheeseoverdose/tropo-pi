#!/usr/bin/env python3
# test_places.py - the points of interest in the panel (pi/tropo_pi.py's pages over pi/places_store.py, and pi/map.js
# and pi/panel.html in a headless Chrome). What the pages give and refuse, and that only the panel's own page can change
# anything. Then as they're used: a finger held on the map adds one where it was held; a tap on its pin opens it, to be
# renamed, moved under the map's cross, deleted; the pin button's cross adds one exactly; a drag and a tap add none;
# the list on the GPS page; a GPX file in; the APRS page's map has them too; and on a computer the other mouse button.
#
# The browser part needs Python's playwright and a Chrome or Chromium; skipped without them:
#   python3 -m unittest tests.test_places

import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import places_store  # noqa: E402
import tropo_pi     # noqa: E402

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

MAYOR = (-37.2850, 176.2550)        # off Mayor Island
E7 = 10000000
GPX = ('<?xml version="1.0"?><gpx version="1.1" creator="A plotter" xmlns="http://www.topografix.com/GPX/1/1">'
       '<wpt lat="-37.2901" lon="176.2502"><name>Two Fathom Reef</name><desc>Breaks at low water</desc><sym>Shipwreck</sym></wpt>'
       '<wpt lat="-37.2755" lon="176.2603"><name>South East Bay</name><sym>Anchor</sym></wpt></gpx>')


class TestPlacesPages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(tropo_pi, "PLACES_DB", os.path.join(self.tmp.name, "places", "places.db"))
        p.start()
        self.addCleanup(p.stop)
        self.c = tropo_pi.app.test_client()
        self.h = {"X-Tropo": "1"}           # as the panel's page sends it

    def add(self, **kw):
        body = dict(lat=round(MAYOR[0] * E7), lon=round(MAYOR[1] * E7))
        body.update(kw)
        r = self.c.post("/api/places", json=body, headers=self.h)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_read(self):
        j = self.c.get("/api/places").get_json()
        self.assertEqual((j["places"], j["most"], j["name_max"], j["note_max"]), ([], 2000, 40, 500))
        self.assertEqual([k for k, _ in j["kinds"]], list(places_store.KEYS))
        self.assertEqual(self.c.get("/api/places?v=" + j["v"]).get_json(), {"v": j["v"]})       # nothing new: only that
        a = self.add(name="The Pinnacle", kind="fish", note="20 m on top")
        self.assertEqual((a["ok"], a["place"]["name"], a["place"]["kind"], len(a["places"])), (True, "The Pinnacle", "fish", 1))
        self.assertNotEqual(a["v"], j["v"])
        again = self.c.get("/api/places?v=" + j["v"]).get_json()            # asked with the old mark: all of it
        self.assertEqual((again["v"], [p["name"] for p in again["places"]]), (a["v"], ["The Pinnacle"]))

    def test_only_the_panel(self):
        # No other page open on the phone can add, change or delete one: that takes the header only the panel's can send
        pid = self.add(name="Mine")["place"]["id"]
        for method, path, kw in (("post", "/api/places", {"json": {"lat": 1, "lon": 2}}),
                                 ("post", "/api/places/%d" % pid, {"json": {"name": "Theirs"}}),
                                 ("delete", "/api/places/%d" % pid, {}),
                                 ("post", "/api/places/gpx", {"data": {"file": (__import__("io").BytesIO(GPX.encode()), "a.gpx")}})):
            r = getattr(self.c, method)(path, **kw)
            self.assertEqual(r.status_code, 403, path)
        self.assertEqual([p["name"] for p in self.c.get("/api/places").get_json()["places"]], ["Mine"])

    def test_change_move_delete(self):
        pid = self.add()["place"]["id"]
        self.assertEqual(self.c.get("/api/places").get_json()["places"][0]["name"], "Spot 1")
        r = self.c.post("/api/places/%d" % pid, json={"name": "Crayfish hole", "kind": "dive"}, headers=self.h).get_json()
        self.assertEqual((r["place"]["name"], r["place"]["kind"], r["place"]["lat"]), ("Crayfish hole", "dive", round(MAYOR[0] * E7)))
        r = self.c.post("/api/places/%d" % pid, json={"lat": -372900000, "lon": 1762600000}, headers=self.h).get_json()
        self.assertEqual((r["place"]["name"], r["place"]["lat"], r["place"]["lon"]), ("Crayfish hole", -372900000, 1762600000))
        r = self.c.delete("/api/places/%d" % pid, headers=self.h).get_json()
        self.assertEqual((r["ok"], r["places"]), (True, []))

    def test_refused(self):
        pid = self.add()["place"]["id"]
        for method, path, body in (("post", "/api/places", {"lat": "south", "lon": 1}), ("post", "/api/places", {"lat": 910000000, "lon": 0}),
                                   ("post", "/api/places", {"lat": 1}), ("post", "/api/places", [1, 2]),
                                   ("post", "/api/places", {"lat": 1, "lon": 2, "kind": "volcano"}),
                                   ("post", "/api/places/%d" % pid, {"kind": "volcano"}), ("post", "/api/places/%d" % pid, {"lat": 5}),
                                   ("post", "/api/places/%d" % pid, "x"), ("post", "/api/places/999", {"name": "Gone"}),
                                   ("delete", "/api/places/999", None)):
            r = getattr(self.c, method)(path, json=body, headers=self.h)
            self.assertEqual(r.status_code, 400, (path, body, r.get_data(as_text=True)))
            self.assertTrue(r.get_json()["error"], (path, body))
        self.assertEqual(len(self.c.get("/api/places").get_json()["places"]), 1)

    def test_gpx(self):
        import io
        self.add(name="The Pinnacle", kind="fish", note="20 m on top & more")
        r = self.c.get("/places.gpx")
        self.assertEqual(r.status_code, 200)
        self.assertIn("gpx", r.headers["Content-Type"])
        self.assertIn("tropo-places.gpx", r.headers["Content-Disposition"])
        out = r.get_data()
        self.assertIn(b"<name>The Pinnacle</name>", out)
        self.assertIn(b"20 m on top &amp; more", out)
        up = lambda data, name="a.gpx": self.c.post("/api/places/gpx", data={"file": (io.BytesIO(data), name)}, headers=self.h)
        j = up(GPX.encode()).get_json()
        self.assertEqual((j["ok"], j["added"], j["same"], len(j["places"])), (True, 2, 0, 3))
        kinds = {p["name"]: (p["kind"], p["note"]) for p in j["places"]}
        self.assertEqual((kinds["Two Fathom Reef"], kinds["South East Bay"]), (("rock", "Breaks at low water"), ("anchor", "")))
        j = up(out).get_json()                      # the Pi's own file back again: nothing twice
        self.assertEqual((j["added"], j["same"], len(j["places"])), (0, 1, 3))
        for bad in (b"not a map", b'<kml/>', b"<gpx></gpx>", b'<!DOCTYPE gpx [<!ENTITY a "b">]><gpx><wpt lat="1" lon="2"/></gpx>'):
            r = up(bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertTrue(r.get_json()["error"])
        self.assertEqual(self.c.post("/api/places/gpx", headers=self.h).status_code, 400)       # no file at all
        self.assertEqual(len(self.c.get("/api/places").get_json()["places"]), 3)


@unittest.skipUnless(sync_playwright, "needs playwright")
class TestPlacesOnTheMap(unittest.TestCase):
    PHONE = dict(viewport={"width": 390, "height": 760}, device_scale_factor=2, has_touch=True, is_mobile=True)
    PC = dict(viewport={"width": 1400, "height": 900})

    def setUp(self):
        from werkzeug.serving import make_server
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        for obj, name, value in ((tropo_pi, "PLACES_DB", os.path.join(d, "places", "places.db")),
                                 (tropo_pi, "BRIDGE_STATUS", os.path.join(d, "bridge.json")),
                                 (tropo_pi, "run", lambda *cmd, timeout=10: (0, "active"))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        tropo_pi._bridge_cache = (0.0, None)
        srv = make_server("127.0.0.1", 0, tropo_pi.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = "http://127.0.0.1:%d/" % srv.server_port
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        for kw in ({}, {"channel": "chrome"}):
            try:
                self.b = pw.chromium.launch(args=["--no-sandbox"], **kw)
                break
            except Error:
                continue
        else:
            self.skipTest("needs a Chrome or Chromium")
        self.addCleanup(self.b.close)
        self.errors = []

    def open(self, kind, page="gps", zoom=4.0):
        ctx = self.b.new_context(**kind)
        self.addCleanup(ctx.close)
        g = self.page = ctx.new_page()
        g.on("pageerror", lambda e: self.errors.append(str(e)))
        g.goto(self.url + "#" + page)
        self.map = "gmap" if page == "gps" else "amap"
        g.wait_for_function("%s && %s.base" % (self.map, self.map))
        g.evaluate("([m, lat, lon, r]) => { const p = TropoMap.lib.grid(lat, lon); window[m] = null; eval(m).center(p[0], p[1], r); }",
                   [self.map, MAYOR[0], MAYOR[1], zoom])
        g.wait_for_function("PL.kinds.length > 0")
        self.touch = ctx.new_cdp_session(g) if kind.get("has_touch") else None
        return g

    # --- the map's canvas, in the page's own pixels ---
    def box(self):
        return self.page.locator("#%s canvas" % ("g-mapbox" if self.map == "gmap" else "ap-mapbox")).bounding_box()

    def at(self, dx, dy):
        """A point of the page: (dx, dy) from the map's middle"""
        b = self.box()
        return b["x"] + b["width"] / 2 + dx, b["y"] + b["height"] / 2 + dy

    def where(self, dx, dy):
        """And the latitude and longitude there, as the map has it"""
        return self.page.evaluate("([m, dx, dy]) => { const M = eval(m), w = M.whereAt(M.w / 2 + dx, M.h / 2 + dy); return [w.lat, w.lon]; }",
                                  [self.map, dx, dy])

    def pin(self, name):
        """Where a place's pin is on the page"""
        p = self.page.evaluate("([m, n]) => { const M = eval(m), p = M.over.places.find(x => x.name === n); return p ? [M.sx(p.x), M.sy(p.y)] : null; }",
                               [self.map, name])
        self.assertIsNotNone(p, name + " is not on the map")
        b = self.box()
        return b["x"] + p[0], b["y"] + p[1]

    def finger(self, kind, x=0, y=0):
        pts = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
        self.touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": pts})

    def hold(self, x, y, ms=800):
        self.finger("touchStart", x, y)
        self.page.wait_for_timeout(ms)
        self.finger("touchEnd")

    def tap(self, x, y):
        self.finger("touchStart", x, y)
        self.page.wait_for_timeout(60)
        self.finger("touchEnd")

    def drag(self, x, y, dx, dy, ms=0):
        self.finger("touchStart", x, y)
        for i in range(1, 9):
            self.finger("touchMove", x + dx * i / 8, y + dy * i / 8)
            self.page.wait_for_timeout(20)
        self.page.wait_for_timeout(ms)
        self.finger("touchEnd")

    def as_windows(self, x0, y0, x1, y1):
        """The other mouse button down at one point and let go at another, told in the order Windows tells it: down, the
        moves, up, and only then the menu"""
        self.page.evaluate("""([x0, y0, x1, y1]) => {
          const cv = gmap.cv, at = (x, y) => ({ clientX: x, clientY: y, bubbles: true, cancelable: true, pointerId: 1,
            pointerType: "mouse", button: 2, buttons: 2 });
          cv.dispatchEvent(new PointerEvent("pointerdown", at(x0, y0)));
          for (let i = 1; i <= 4; i++) cv.dispatchEvent(new PointerEvent("pointermove", Object.assign(at(x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * i / 4), { button: -1 })));
          cv.dispatchEvent(new PointerEvent("pointerup", Object.assign(at(x1, y1), { buttons: 0 })));
          cv.dispatchEvent(new PointerEvent("contextmenu", Object.assign(at(x1, y1), { buttons: 0 })));
        }""", [x0, y0, x1, y1])

    def stored(self):
        s = places_store.Store(tropo_pi.PLACES_DB)
        try:
            return sorted(s.all(), key=lambda p: p["id"])
        finally:
            s.close()

    def sheet(self, shown=True):
        self.page.wait_for_selector("#place", state="visible" if shown else "hidden", timeout=5000)

    def near(self, place, lat, lon, m, what=""):
        d = places_store.distance_m(place["lat"] / E7, place["lon"] / E7, lat, lon)
        self.assertLess(d, m, "%s: %.1f m from where it should be" % (what or place["name"], d))

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_on_a_phone(self):
        g = self.open(self.PHONE)
        self.assertEqual(g.inner_text("#g-pl-n"), "None")
        self.assertTrue(g.is_visible('#g-mapbox [data-a="aim"]'))

        # A finger held still on the water: the sheet for a new one, a pin where it will be; named, and it is there
        want = self.where(-60, -90)
        self.hold(*self.at(-60, -90))
        self.sheet()
        self.assertEqual((g.inner_text("#pl-t"), g.inner_text("#pl-save"), g.is_hidden("#pl-del")), ("New point of interest", "Add", True))
        self.assertEqual(g.evaluate("gmap.over.places.map(p => p.id)"), ["new"])
        g.fill("#pl-name", "The Pinnacle")
        g.click('#pl-kinds [data-k="fish"]')
        g.fill("#pl-note", "20 m on top\nKingfish in summer")
        self.assertEqual(g.evaluate("gmap.over.places[0].kind"), "fish")         # its pin is a fishing spot's already
        g.click("#pl-save")
        self.sheet(False)
        (p,) = self.stored()
        self.assertEqual((p["name"], p["kind"], p["note"]), ("The Pinnacle", "fish", "20 m on top\nKingfish in summer"))
        self.near(p, want[0], want[1], 1.0)             # a metre: where the finger was (4 m a pixel here, so a quarter of one)
        self.assertEqual(g.evaluate("gmap.over.places.map(p => [p.id, p.name, p.kind])"), [[p["id"], "The Pinnacle", "fish"]])
        self.assertEqual(g.inner_text("#g-pl-n"), "1 point")
        self.assertIn("on the map", g.inner_text("#toast"))

        # A drag, a pinch's worth of moving with the finger held after, and a tap on the water: none of them adds one
        self.drag(*self.at(40, 120), 70, 30, ms=800)
        self.tap(*self.at(100, 150))
        g.wait_for_timeout(700)
        self.assertTrue(g.is_hidden("#place"))
        self.assertEqual(len(self.stored()), 1)

        # A tap on its pin opens it: renamed and made a dive site
        self.tap(*self.pin("The Pinnacle"))
        self.sheet()
        self.assertEqual((g.inner_text("#pl-t"), g.input_value("#pl-name"), g.input_value("#pl-note"), g.inner_text("#pl-save")),
                         ("Point of interest", "The Pinnacle", "20 m on top\nKingfish in summer", "Save"))
        self.assertEqual(g.get_attribute('#pl-kinds [aria-checked="true"]', "data-k"), "fish")
        self.assertIn("%.5f, %.5f" % (p["lat"] / E7, p["lon"] / E7), g.inner_text("#pl-where"))
        self.assertEqual(g.evaluate("gmap.over.place"), p["id"])                 # and it is the one ringed
        g.fill("#pl-name", "Pinnacle North")
        g.click('#pl-kinds [data-k="dive"]')
        g.click("#pl-save")
        self.sheet(False)
        (q,) = self.stored()
        self.assertEqual((q["name"], q["kind"], q["note"], q["lat"], q["lon"]), ("Pinnacle North", "dive", p["note"], p["lat"], p["lon"]))
        self.assertIsNone(g.evaluate("gmap.over.place"))

        # Moved: the sheet makes way for the cross, which starts on it; the map dragged under the cross, Move here
        self.tap(*self.pin("Pinnacle North"))
        self.sheet()
        g.click("#pl-move")
        self.sheet(False)
        g.wait_for_selector("#g-mapbox .tm-aim", state="visible")
        self.assertEqual(g.inner_text('#g-mapbox [data-a="aim-ok"]'), "Move here")
        mid = self.where(0, 0)
        self.near(q, mid[0], mid[1], 0.5, "the cross")
        self.tap(*self.pin("Pinnacle North"))           # under the cross a tap opens nothing, and a hold adds nothing
        self.hold(*self.at(80, -80))
        self.assertTrue(g.is_hidden("#place"))
        self.drag(*self.at(-30, 60), 90, -50)
        mid = self.where(0, 0)
        g.click('#g-mapbox [data-a="aim-ok"]')
        g.wait_for_selector("#g-mapbox .tm-aim", state="hidden")
        g.wait_for_function("document.querySelector('#toast').textContent === 'Moved'")
        (m,) = self.stored()
        self.near(m, mid[0], mid[1], 0.05, "moved")
        self.assertGreater(places_store.distance_m(m["lat"] / E7, m["lon"] / E7, q["lat"] / E7, q["lon"] / E7), 100)
        self.assertEqual((m["name"], m["kind"]), ("Pinnacle North", "dive"))

        # Move, then Cancel: back in its sheet, and it stays where it is
        self.tap(*self.pin("Pinnacle North"))
        self.sheet()
        g.fill("#pl-name", "Typed, then moved")
        g.click("#pl-move")
        g.wait_for_selector("#g-mapbox .tm-aim", state="visible")
        self.drag(*self.at(0, 60), 50, 50)
        g.click('#g-mapbox [data-a="aim-no"]')
        self.sheet()
        self.assertEqual(g.input_value("#pl-name"), "Typed, then moved")         # what was typed is still there
        g.click("#pl-x")
        self.sheet(False)
        self.assertEqual(self.stored(), [m])

        # The pin button: the cross, the map dragged under it, Add here; with no name it is Spot 1
        g.click('#g-mapbox [data-a="aim"]')
        g.wait_for_selector("#g-mapbox .tm-aim", state="visible")
        self.assertEqual(g.inner_text('#g-mapbox [data-a="aim-ok"]'), "Add here")
        self.drag(*self.at(0, 0), -120, 80)
        mid = self.where(0, 0)
        g.click('#g-mapbox [data-a="aim-ok"]')
        self.sheet()
        self.assertEqual(g.get_attribute("#pl-name", "placeholder"), "A name, or leave it: Spot 2")
        g.click("#pl-save")
        self.sheet(False)
        s = self.stored()[-1]
        self.assertEqual((s["name"], s["kind"]), ("Spot 1", "spot"))
        self.near(s, mid[0], mid[1], 0.05)
        g.click('#g-mapbox [data-a="aim"]')             # and Cancel adds none
        g.click('#g-mapbox [data-a="aim-no"]')
        g.wait_for_timeout(200)
        self.assertTrue(g.is_hidden("#place"))
        self.assertEqual(len(self.stored()), 2)

        # A new one's sheet: a touch beside it closes it while nothing is typed, and not once something is
        self.hold(*self.at(-100, 100))
        self.sheet()
        g.fill("#pl-name", "Half typed")
        self.tap(195, 30)
        g.wait_for_timeout(200)
        self.assertTrue(g.is_visible("#place"))
        g.fill("#pl-name", "")
        self.tap(195, 30)
        self.sheet(False)
        self.assertEqual(len(self.stored()), 2)
        self.assertEqual(g.evaluate("gmap.over.places.length"), 2)               # the pin of the one not made has gone

        # Deleted: asked first; Cancel keeps it
        self.tap(*self.pin("Spot 1"))
        self.sheet()
        g.click("#pl-del")
        g.wait_for_selector("#ask", state="visible")
        self.assertIn("Spot 1", g.inner_text("#ask-t"))
        g.click("#ask-no")
        self.assertEqual(len(self.stored()), 2)
        g.click("#pl-del")
        g.click("#ask-ok")
        self.sheet(False)
        self.assertEqual([p["name"] for p in self.stored()], ["Pinnacle North"])
        self.assertEqual(g.evaluate("gmap.over.places.map(p => p.name)"), ["Pinnacle North"])
        self.assertEqual(g.inner_text("#g-pl-n"), "1 point")

    def test_full_screen(self):
        # With the map over the whole screen the sheet, its question and what the page says are all over it
        g = self.open(self.PHONE)
        g.click('#g-mapbox [data-a="full"]')
        g.wait_for_function("gmap.h > 600")
        self.hold(*self.at(-40, 60))
        self.sheet()
        top = g.evaluate("(() => { const b = document.querySelector('#pl-save').getBoundingClientRect(); "
                         "return document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2).id; })()")
        self.assertEqual(top, "pl-save")
        g.fill("#pl-name", "From full screen")
        g.click("#pl-save")
        self.sheet(False)
        g.wait_for_function("document.querySelector('#toast').classList.contains('on')")
        seen = g.evaluate("(() => { const b = document.querySelector('#toast').getBoundingClientRect(); "
                          "return document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2).id; })()")
        self.assertEqual(seen, "toast")
        self.tap(*self.pin("From full screen"))
        self.sheet()
        g.click("#pl-del")
        g.wait_for_selector("#ask", state="visible")
        g.click("#ask-ok")
        self.sheet(False)
        self.assertEqual(self.stored(), [])

    def test_list_gpx_and_the_other_map(self):
        with open(tropo_pi.BRIDGE_STATUS, "w") as f:    # a radio on the cable, with a position
            json.dump({"gps": {"state": "up to date", "radio": {"id": "uid1", "board": "dm32"},
                               "info": {"flags": ["ready", "fix"], "fix": {"lat": MAYOR[0] + 0.01, "lon": MAYOR[1], "alt": 3, "time": 1798070000},
                                        "trip": None}}}, f)
        tropo_pi._bridge_cache = (0.0, None)
        c = tropo_pi.app.test_client()
        for name, kind, dlat in (("Zulu Rock", "rock", 0.002), ("alpha bay", "anchor", -0.002), ("Spot 10", "spot", 0.004), ("Spot 9", "spot", 0.006)):
            r = c.post("/api/places", json=dict(lat=round((MAYOR[0] + dlat) * E7), lon=round(MAYOR[1] * E7), name=name, kind=kind,
                                                note="A note" if kind == "rock" else ""), headers={"X-Tropo": "1"})
            self.assertEqual(r.status_code, 200)
        g = self.open(self.PHONE)
        self.assertEqual(g.inner_text("#g-pl-n"), "4 points")
        g.click("#g-pl > summary")
        rows = g.locator("#g-pl-list > div")
        self.assertEqual([r.inner_text().split("\n")[0] for r in rows.all()], ["alpha bay", "Spot 9", "Spot 10", "Zulu Rock"])
        self.assertIn("Rock or reef", rows.nth(3).inner_text())
        self.assertIn("A note", rows.nth(3).inner_text())
        self.assertEqual(g.locator("#g-pl-list canvas.tm-pin").count(), 4)

        # A line of the list: that one in the map's middle, ringed. Its Edit: its sheet
        rows.nth(3).locator(".pl-go").click()
        g.wait_for_function("gmap.over.place !== null")
        mid = self.where(0, 0)
        zulu = next(p for p in self.stored() if p["name"] == "Zulu Rock")
        self.near(zulu, mid[0], mid[1], 0.05, "the map's middle")
        rows.nth(0).locator(".pl-ed").click()
        self.sheet()
        self.assertEqual(g.input_value("#pl-name"), "alpha bay")
        self.assertIn("from the radio", g.inner_text("#pl-where"))                # how far from the radio, and which way
        self.assertRegex(g.inner_text("#pl-where"), r"1\.3\d km at 180°")
        g.click("#pl-x")

        # Where the radio is
        g.click("#g-pl-here")
        self.sheet()
        g.fill("#pl-name", "Here")
        g.click("#pl-save")
        self.sheet(False)
        here = next(p for p in self.stored() if p["name"] == "Here")
        self.near(here, MAYOR[0] + 0.01, MAYOR[1], 0.05)

        # A GPX file from a plotter: its two, and the same file again adds nothing
        path = os.path.join(self.tmp.name, "plotter.gpx")
        with open(path, "w") as f:
            f.write(GPX)
        g.set_input_files("#g-pl-file", path)
        g.wait_for_function("document.querySelector('#g-pl-n').textContent === '7 points'")
        self.assertEqual(g.inner_text("#toast"), "2 points added")
        g.set_input_files("#g-pl-file", path)
        g.wait_for_function("document.querySelector('#toast').textContent.startsWith('Nothing new')")
        junk = os.path.join(self.tmp.name, "holiday.jpg")
        with open(junk, "wb") as f:
            f.write(b"\xff\xd8\xff\xe0 not a map")
        g.set_input_files("#g-pl-file", junk)
        g.wait_for_function("document.querySelector('#toast').textContent === \"That isn't a GPX file\"")
        self.assertEqual(len(self.stored()), 7)
        self.assertEqual(g.get_attribute("#g-pl-gpx", "href"), "/places.gpx")
        self.assertEqual(g.evaluate("gmap.over.places.length"), 7)

        # One added from another phone shows here by itself
        c.post("/api/places", json=dict(lat=round(MAYOR[0] * E7), lon=round(MAYOR[1] * E7), name="From the other phone"), headers={"X-Tropo": "1"})
        g.evaluate("PL.t = 0")
        g.wait_for_function("gmap.over.places.some(p => p.name === 'From the other phone')", timeout=15000)
        self.assertEqual(g.inner_text("#g-pl-n"), "8 points")

        # The APRS page's map has them, and a tap on one opens it there
        g.evaluate("go('s-aprs')")
        g.wait_for_function("amap && amap.base && amap.over.places.length === 8")
        self.map = "amap"
        g.evaluate("([lat, lon]) => { const p = TropoMap.lib.grid(lat, lon); amap.center(p[0], p[1], 4); }", list(MAYOR))
        self.assertTrue(g.is_visible('#ap-mapbox [data-a="aim"]'))
        self.tap(*self.pin("From the other phone"))
        self.sheet()
        self.assertEqual(g.input_value("#pl-name"), "From the other phone")
        g.fill("#pl-name", "Renamed on the APRS page")
        g.click("#pl-save")
        self.sheet(False)
        self.assertIn("Renamed on the APRS page", [p["name"] for p in self.stored()])

    def test_on_a_computer(self):
        g = self.open(self.PC, zoom=0.5)            # half a metre a pixel: a mouse is on whole pixels
        # The other mouse button on the water: a new one there
        want = self.where(150, -100)
        g.mouse.click(*self.at(150, -100), button="right")
        self.sheet()
        self.assertEqual(g.evaluate("document.activeElement.id"), "pl-name")     # a keyboard: straight into its name
        g.keyboard.type("Right-clicked")
        g.click("#pl-save")
        self.sheet(False)
        (p,) = self.stored()
        self.assertEqual(p["name"], "Right-clicked")
        self.near(p, want[0], want[1], 1.0)

        # The mouse's own button held still is no hold (it starts a drag), and a click on the water adds none
        x, y = self.at(-200, 100)
        g.mouse.move(x, y)
        g.mouse.down()
        g.wait_for_timeout(800)
        g.mouse.up()
        g.mouse.click(*self.at(-250, -150))
        g.wait_for_timeout(300)
        self.assertTrue(g.is_hidden("#place"))
        self.assertEqual(len(self.stored()), 1)

        # Windows tells of the other button as it is let go (here it is told as it goes down): after a drag with it
        # that adds none, and let go where it went down it adds one
        self.as_windows(x, y, x + 60, y + 40)
        g.wait_for_timeout(200)
        self.assertTrue(g.is_hidden("#place"))
        self.as_windows(x, y, x, y)
        self.sheet()
        self.assertEqual(g.inner_text("#pl-t"), "New point of interest")
        g.keyboard.press("Escape")
        self.sheet(False)
        self.assertEqual(len(self.stored()), 1)

        # A click on its pin opens it; so does the other button on it (not a new one on top of it). Esc closes it
        g.mouse.move(*self.pin("Right-clicked"))
        self.assertEqual(g.evaluate("gmap.cv.style.cursor"), "pointer")
        g.mouse.click(*self.pin("Right-clicked"))
        self.sheet()
        self.assertEqual((g.inner_text("#pl-t"), g.input_value("#pl-name")), ("Point of interest", "Right-clicked"))
        g.keyboard.press("Escape")
        self.sheet(False)
        g.mouse.click(*self.pin("Right-clicked"), button="right")
        self.sheet()
        self.assertEqual((g.inner_text("#pl-t"), g.input_value("#pl-name")), ("Point of interest", "Right-clicked"))
        g.click("#pl-x")
        self.assertEqual(len(self.stored()), 1)

        # The pin button is there and drawn (its picture kept its size beside the +, the − and the rest)
        b = g.locator('#g-mapbox [data-a="aim"] svg').bounding_box()
        self.assertGreater(min(b["width"], b["height"]), 15)


if __name__ == "__main__":
    unittest.main()
