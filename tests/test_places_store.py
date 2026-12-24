#!/usr/bin/env python3
# test_places_store.py - the places put on the map by hand, as the Pi keeps them (pi/places_store.py): added, changed,
# moved and deleted; what is typed kept clean; and GPX files out and in again, with nothing added twice.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import unittest
import unittest.mock
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import places_store  # noqa: E402

HERE = (-372850000, 1762550000)     # off Mayor Island


class TestPlaces(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "places", "places.db")
        self.s = places_store.Store(self.path)
        self.addCleanup(self.s.close)

    def test_add(self):
        v0 = self.s.version()
        p = self.s.add(*HERE, "  The   Pinnacle \n", "20 m on top.\r\nKingfish in summer", "fish", now=1000.0)
        self.assertEqual(p, {"id": 1, "lat": HERE[0], "lon": HERE[1], "name": "The Pinnacle",
                             "note": "20 m on top.\nKingfish in summer", "kind": "fish", "made": 1000.0, "changed": 1000.0})
        self.assertNotEqual(self.s.version(), v0)
        self.assertEqual([self.s.add(*HERE, now=1001.0)["name"], self.s.add(*HERE, "", now=1002.0)["name"]], ["Spot 1", "Spot 2"])
        self.assertEqual([q["name"] for q in self.s.all()], ["Spot 2", "Spot 1", "The Pinnacle"])   # the newest first
        self.assertEqual(len(self.s.add(*HERE, "x" * 100)["name"]), places_store.NAME_MAX)
        self.assertEqual(len(self.s.add(*HERE, "long", "n" * 1000)["note"]), places_store.NOTE_MAX)
        self.assertEqual(self.s.add(*HERE, "bell\x07 and\ttab", now=5.0)["name"], "bell and tab")
        for bad in ((910000000, 0), (0, 1810000000), (float("nan"), 0), ("x", 0), (True, 0), (None, 0)):
            with self.assertRaises(ValueError):
                self.s.add(*bad)
        with self.assertRaises(ValueError):
            self.s.add(*HERE, "a", "", "castle")
        with self.assertRaises(ValueError):
            self.s.add(*HERE, 7)
        # kept on the card: another look at the file finds them
        again = places_store.Store(self.path)
        self.addCleanup(again.close)
        self.assertEqual(len(again.all()), 6)

    def test_change(self):
        p = self.s.add(*HERE, "Reef", "", "rock", now=10.0)
        v = self.s.version()
        self.assertEqual(self.s.change(p["id"], now=20.0), p)                       # nothing given: nothing changed
        self.assertEqual(self.s.version(), v)
        q = self.s.change(p["id"], name="North Reef", note="breaks in a swell", kind="hazard", now=30.0)
        self.assertEqual((q["name"], q["note"], q["kind"], q["made"], q["changed"]), ("North Reef", "breaks in a swell", "hazard", 10.0, 30.0))
        self.assertEqual((q["lat"], q["lon"]), HERE)
        self.assertNotEqual(self.s.version(), v)
        m = self.s.change(p["id"], lat=HERE[0] + 500, lon=HERE[1] - 700, now=40.0)   # moved; the rest as it was
        self.assertEqual((m["lat"], m["lon"], m["name"], m["note"]), (HERE[0] + 500, HERE[1] - 700, "North Reef", "breaks in a swell"))
        self.assertEqual(self.s.get(p["id"]), m)
        self.assertEqual(self.s.change(p["id"], name="   ")["name"], "North Reef")    # a name can't be taken away
        self.assertEqual(self.s.change(p["id"], note="")["note"], "")                 # a note can
        with self.assertRaises(ValueError):
            self.s.change(p["id"], lat=5)
        with self.assertRaises(ValueError):
            self.s.change(p["id"], kind="castle")
        self.assertIsNone(self.s.change(99, name="nobody"))

    def test_delete(self):
        a, b = self.s.add(*HERE, "A"), self.s.add(*HERE, "B")
        self.assertTrue(self.s.delete(a["id"]))
        self.assertFalse(self.s.delete(a["id"]))
        self.assertEqual([p["name"] for p in self.s.all()], ["B"])
        self.assertEqual(self.s.add(*HERE, "C")["id"], b["id"] + 1)       # a number isn't given out again

    def test_full(self):
        with unittest.mock.patch.object(places_store, "MOST", 3):
            for n in range(3):
                self.s.add(*HERE, "p%d" % n)
            with self.assertRaisesRegex(ValueError, "at the most"):
                self.s.add(*HERE, "one more")

    def test_gpx(self):
        self.s.add(*HERE, "Tuhua <Reef> & Co", "A & B\nsecond line", "dive", now=1766534400.0)
        self.s.add(-366300000, 1758700000, "Camp", "", "camp", now=1766538000.0)
        text = self.s.gpx()
        root = ET.fromstring(text)
        ns = "{http://www.topografix.com/GPX/1/1}"
        w = root.findall(ns + "wpt")
        self.assertEqual([(e.get("lat"), e.get("lon"), e.find(ns + "name").text, e.find(ns + "type").text) for e in w],
                         [("-37.2850000", "176.2550000", "Tuhua <Reef> & Co", "dive"), ("-36.6300000", "175.8700000", "Camp", "camp")])
        self.assertEqual((w[0].find(ns + "desc").text, w[0].find(ns + "sym").text, w[0].find(ns + "time").text),
                         ("A & B\nsecond line", "Diver Down Flag 1", "2025-12-24T00:00:00Z"))
        self.assertIsNone(w[1].find(ns + "desc"))

        # into an empty Pi: all of them, as they were; into the same one: none twice
        other = places_store.Store(os.path.join(self.tmp.name, "other.db"))
        self.addCleanup(other.close)
        self.assertEqual(other.add_gpx(text.encode(), now=50.0), {"added": 2, "same": 0})
        self.assertEqual([(p["lat"], p["lon"], p["name"], p["note"], p["kind"]) for p in other.all()][::-1],
                         [(p["lat"], p["lon"], p["name"], p["note"], p["kind"]) for p in self.s.all()][::-1])
        self.assertEqual(self.s.add_gpx(text.encode()), {"added": 0, "same": 2})
        self.assertEqual(len(self.s.all()), 2)

    def test_gpx_all_or_none(self):
        # A file with more new places than the Pi has room for adds none of them (not the first few, then a refusal)
        def wpts(n, at=0):
            return ("<gpx>" + "".join('<wpt lat="%.5f" lon="176.2"><name>W%d</name></wpt>' % (-37.2 - (at + i) * 1e-3, at + i)
                                      for i in range(n)) + "</gpx>").encode()
        with unittest.mock.patch.object(places_store, "MOST", 5):
            self.assertEqual(self.s.add_gpx(wpts(3)), {"added": 3, "same": 0})
            with self.assertRaises(ValueError) as e:
                self.s.add_gpx(wpts(6))                 # three of them are here, three are new: 6 in all
            self.assertIn("3 new points", str(e.exception))
            self.assertEqual(len(self.s.all()), 3)
            self.assertEqual(self.s.add_gpx(wpts(5)), {"added": 2, "same": 3})
            self.assertEqual(len(self.s.all()), 5)

    def test_gpx_twice(self):
        # One a file has twice is added once; one with no name is the one that is on its very spot, and no other
        data = (b'<gpx><wpt lat="-37.2" lon="176.2"><name>Twice</name></wpt><wpt lat="-37.20001" lon="176.2"><name>twice</name></wpt>'
                b'<wpt lat="-37.3" lon="176.3"/><wpt lat="-37.3" lon="176.3"/><wpt lat="-37.3001" lon="176.3"/></gpx>')
        self.assertEqual(self.s.add_gpx(data), {"added": 3, "same": 2})
        self.assertEqual(sorted(p["name"] for p in self.s.all()), ["Spot 1", "Spot 2", "Twice"])
        self.assertEqual(self.s.add_gpx(data), {"added": 0, "same": 5})

    def test_gpx_from_elsewhere(self):
        """A plotter's or a map app's file: GPX 1.0 or 1.1, its own symbols, a comment for a note; only the waypoints"""
        data = b"""<?xml version="1.0"?><gpx version="1.0" xmlns="http://www.topografix.com/GPX/1/0">
          <wpt lat="-36.43" lon="175.77"><name>Cuvier drop</name><cmt>60 m</cmt><sym>Fishing Hot Spot Facility</sym></wpt>
          <wpt lat="-36.60" lon="175.80"><name>Peachgrove</name><sym>Anchor</sym></wpt>
          <wpt lat="-36.61" lon="175.81"><sym>Skull and Crossbones</sym></wpt>
          <wpt lat="-36.62" lon="175.82"><name>Plain</name></wpt>
          <wpt lat="north" lon="175.82"><name>Nowhere</name></wpt>
          <wpt lat="-96.62" lon="175.82"><name>Off the world</name></wpt>
          <trk><name>a track</name><trkseg><trkpt lat="-36.5" lon="175.8"/></trkseg></trk></gpx>"""
        self.assertEqual(self.s.add_gpx(data, now=7.0), {"added": 4, "same": 0})
        got = {p["name"]: (p["kind"], p["note"]) for p in self.s.all()}
        self.assertEqual(got, {"Cuvier drop": ("fish", "60 m"), "Peachgrove": ("anchor", ""), "Spot 1": ("hazard", ""),
                               "Plain": ("spot", "")})
        # the same name a little way off is the same place; further off it is another
        near = b'<gpx><wpt lat="-36.43004" lon="175.77"><name>CUVIER DROP</name></wpt>' \
               b'<wpt lat="-36.44" lon="175.77"><name>Cuvier drop</name></wpt></gpx>'
        self.assertEqual(self.s.add_gpx(near), {"added": 1, "same": 1})
        for bad, why in ((b"not xml at all", "isn't a GPX"), (b"<kml><wpt lat='1' lon='2'/></kml>", "isn't a GPX"),
                         (b"<gpx><trk/></gpx>", "no waypoints"),
                         (b'<!DOCTYPE gpx [<!ENTITY a "aaaa">]><gpx><wpt lat="1" lon="2"><name>&a;</name></wpt></gpx>', "isn't a GPX"),
                         (b"<gpx>" + b" " * (places_store.FILE_MAX + 1) + b"</gpx>", "too big")):
            with self.assertRaisesRegex(ValueError, why):
                self.s.add_gpx(bad)
        self.assertEqual(len(self.s.all()), 5)


if __name__ == "__main__":
    unittest.main()
