# test_aprs.py - APRS positions, objects, status and weather out of the frames heard (pi/aprs.py), checked against the
# worked examples in the APRS Protocol Reference 1.0.1 (the Mic-E one: 33 25.64 N, 112 07.74 W, 20 knots, 251 degrees)
# and against values worked out by hand from its formulas.
#
#   python3 -m pytest tests/test_aprs.py

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))

import aprs  # noqa: E402


def p(info, src="ZL1ABC-9", dst="APRS"):
    return aprs.parse(src, dst, info.encode("latin-1"))


class TestPositions(unittest.TestCase):
    def assertPos(self, r, lat, lon, places=5):
        self.assertIsNotNone(r)
        self.assertAlmostEqual(r["lat"], lat, places)
        self.assertAlmostEqual(r["lon"], lon, places)

    def test_plain(self):
        r = p("!4903.50N/07201.75W-Test 001234")
        self.assertPos(r, 49 + 3.5 / 60, -(72 + 1.75 / 60))
        self.assertEqual((r["sym"], r["comment"], r["amb"], r["kind"], r["call"]), ("/-", "Test 001234", 0, "station", "ZL1ABC-9"))
        self.assertPos(p("=3747.25S/17516.35E>"), -(37 + 47.25 / 60), 175 + 16.35 / 60)     # south and east

    def test_timestamp_course_speed_altitude(self):
        r = p("@092345z4903.50N/07201.75W>088/036/A=001234 on the way")
        self.assertEqual((r["sym"], r["course"], r["speed"], r["alt"], r["comment"]), ("/>", 88, 66.7, 376, "on the way"))
        self.assertIsNone(p("/0923454903.50N/07201.75W>"))          # no z, h or / after the time: not a position
        r = p("!4903.50N/07201.75W>000/000")
        self.assertNotIn("course", r)
        self.assertNotIn("speed", r)

    def test_phg_and_range(self):
        r = p("=4903.50N/07201.75W#PHG5132 digi")
        self.assertEqual(r["phg"], "25 W, 3 dB aerial 6 m above the land around, beamed 90°")
        self.assertEqual(r["comment"], "digi")
        self.assertEqual(p("!4903.50N/07201.75W#RNG0050")["range_km"], 80.5)

    def test_ambiguity(self):
        r = p("!4903.5 N/07201.75W-")                     # the last digit left out: the middle of what it could be
        self.assertPos(r, 49 + 3.55 / 60, -(72 + 1.75 / 60))
        self.assertEqual(r["amb"], 1)
        r = p("!49  .  N/072  .  W-")                     # the minutes left out: within a degree
        self.assertPos(r, 49.5, -72.5)
        self.assertEqual(r["amb"], 4)
        self.assertIsNone(p("!49 3.50N/07201.75W-"))      # a space with digits after it isn't ambiguity

    def test_dao(self):
        self.assertPos(p("!4903.50N/07201.75W>!W12!"), 49 + 3.501 / 60, -(72 + 1.752 / 60), 7)

    def test_compressed(self):
        r = p("!/5L!!<*e7>7P[")                           # the spec's: 49 30 N, 72 45 W, 88 degrees, 36.2 knots
        self.assertPos(r, 49.5, -72.75)
        self.assertEqual((r["sym"], r["course"]), ("/>", 88))
        self.assertAlmostEqual(r["speed"], 36.24 * 1.852, 0)
        self.assertEqual(p("=/5L!!<*e7>F{1")["alt"], 305)            # from GGA: 1.002 ** 3457 feet
        self.assertEqual(p("!/5L!!<*e7> sT")["comment"], "")          # no course or speed
        self.assertEqual(p("!a5L!!<*e7#  T")["sym"], "0#")            # an overlay digit (a: 0) on the digipeater

    def test_mic_e(self):
        r = p("`(_fn\"Oj/", dst="S32UVT")                # the spec's
        self.assertPos(r, 33 + 25.64 / 60, -(112 + 7.74 / 60))
        self.assertEqual((r["sym"], r["course"], r["speed"], r["mice"]), ("/j", 251, 37.0, "Returning"))
        self.assertEqual(aprs.symbol(r["sym"])[0], "Jeep")
        r = p("`(_fn\"Oj/>\"4T}hello=", dst="S32UVT")     # a Kenwood's: its type, the altitude (61 m), the text
        self.assertEqual((r["alt"], r["comment"]), (61, "hello"))
        r = p("`(_fn\"Oj/`\"4T}on the hill_%", dst="S32UVT")   # a Yaesu's
        self.assertEqual((r["alt"], r["comment"]), (61, "on the hill"))
        self.assertEqual(p("`(_fn\"Oj/", dst="PPPUVT")["mice"], "Off duty")
        self.assertEqual(p("`(_fn\"Oj/", dst="000UVT")["mice"], "Emergency")
        self.assertEqual(p("`(_fn\"Oj/", dst="A00UVT")["mice"], "Custom 3")
        r = p("`(_fn\"Oj/", dst="S32U6T")                # no longitude offset: 12 degrees
        self.assertAlmostEqual(r["lon"], -(12 + 7.74 / 60), 5)
        self.assertGreater(p("`(_fn\"Oj/", dst="S32Q60")["lon"], 0)     # the last a digit: east
        self.assertIsNone(p("`(_fn\"Oj/", dst="APRS"))   # not a Mic-E destination
        self.assertIsNone(p("`(_f", dst="S32UVT"))       # too short

    def test_nmea(self):
        r = p("$GPRMC,063909,A,3749.4302,S,17506.7340,E,12.5,271.0,231024,,*41")
        self.assertPos(r, -(37 + 49.4302 / 60), 175 + 6.734 / 60)
        self.assertEqual((r["course"], r["speed"]), (271, 23.2))
        self.assertEqual(p("$GNGGA,063909,3749.4302,S,17506.7340,E,1,08,0.9,545.4,M,46.9,M,,*47")["alt"], 545)
        self.assertIsNone(p("$GPRMC,063909,V,,,,,,,231024,,*41"))            # no fix

    def test_beacon_text_with_a_position(self):
        self.assertPos(p("TheNet X1J4 (BFLD)!4903.50N/07201.75Wn"), 49 + 3.5 / 60, -(72 + 1.75 / 60))


class TestOthers(unittest.TestCase):
    def test_object_and_item(self):
        r = p(";LEADER   *092345z4903.50N/07201.75W>088/036")
        self.assertEqual((r["call"], r["kind"], r["by"], r["killed"], r["course"]), ("LEADER", "object", "ZL1ABC-9", False, 88))
        self.assertTrue(p(";LEADER   _092345z4903.50N/07201.75W>")["killed"])
        r = p(";145.775  *111111z/5L!!<*e7r  T Rptr")       # compressed, as repeater objects often are
        self.assertEqual((r["call"], r["sym"]), ("145.775", "/r"))
        r = p(")AID #2!4903.50N/07201.75WA")
        self.assertEqual((r["call"], r["kind"], r["sym"]), ("AID #2", "item", "/A"))
        self.assertEqual(aprs.symbol(r["sym"])[0], "Aid station")

    def test_status(self):
        self.assertEqual(p(">092345zNet Control Center")["status"], "Net Control Center")
        self.assertEqual(p(">On the Hakarimata track")["status"], "On the Hakarimata track")
        self.assertNotIn("lat", p(">IO91SX/G"))
        self.assertIsNone(p(">"))

    def test_weather(self):
        r = p("!4903.50N/07201.75W_220/004g005t077r000p000P000h50b09900wRSW")
        self.assertEqual(r["wx"], {"wind_dir": 220, "wind_kmh": 6, "gust_kmh": 8, "temp_c": 25.0, "rain_1h_mm": 0.0,
                                   "rain_24h_mm": 0.0, "rain_today_mm": 0.0, "humidity": 50, "pressure_hpa": 990.0})
        self.assertEqual(r["comment"], "wRSW")
        self.assertNotIn("course", r)                     # a weather station's 220/004 is the wind
        r = p("_10090556c220s004g005t-05r010h00b10132")   # without a position
        self.assertEqual(r["wx"], {"wind_dir": 220, "wind_kmh": 6, "gust_kmh": 8, "temp_c": -20.6, "rain_1h_mm": 2.5,
                                   "humidity": 100, "pressure_hpa": 1013.2})
        self.assertNotIn("lat", r)
        r = p("!4903.50N/07201.75W_.../...g...t063")       # unknowns as dots
        self.assertEqual(r["wx"], {"temp_c": 17.2})

    def test_third_party(self):
        r = p("}ZL1XYZ-7>APDR16,TCPIP,ZL2IG*:=3747.25S/17516.35E[walking", src="ZL2IG-10")
        self.assertEqual((r["call"], r["igate"], r["sym"], r["comment"]), ("ZL1XYZ-7", "ZL2IG-10", "/[", "walking"))
        self.assertIsNone(p("}ZL1XYZ-7>APDR16:}ZL1Q>APRS:!4903.50N/07201.75W-"))    # one level only

    def test_comment_text(self):
        r = aprs.parse("ZL1ABC-9", "APRS", "!4903.50N/07201.75W-  Tāwhai  hut \x07 ".encode("utf-8"))
        self.assertEqual(r["comment"], "Tāwhai hut")                                                  # UTF-8
        self.assertEqual(p("!4903.50N/07201.75W-caf\xe9")["comment"], "café")                         # Latin-1
        self.assertEqual(p("!4903.50N/07201.75W-hi |!!!!|")["comment"], "hi")                        # telemetry
        self.assertEqual(len(p("!4903.50N/07201.75W-" + "x" * 400)["comment"]), aprs.TEXT_MAX)

    def test_not_for_the_map(self):
        for info in (":ZL1ABC   :hi there{1", "T#005,199,000,255,073,123,01101001", "?APRS?", "hello", "",
                     "!4903.50X/07201.75W-", "!9903.50N/07201.75W-", "!4903.50N/18201.75W-", "<IGATE,MSG_CNT=1",
                     "{Q1qwerty", "!4903.50N/07201.75", "=/5L!"):
            self.assertIsNone(p(info), info)


class TestSymbols(unittest.TestCase):
    def test_symbols(self):
        self.assertEqual(aprs.symbol("/>"), ("Car", "🚗", None))
        self.assertEqual(aprs.symbol("/["), ("Walker", "🚶", None))
        self.assertEqual(aprs.symbol("I&"), ("iGate", "◆", "I"))
        self.assertEqual(aprs.symbol("\\#"), ("Digipeater", "★", None))
        self.assertEqual(aprs.symbol("S#")[2], "S")
        self.assertEqual(aprs.symbol("\\!")[0], "Emergency")
        self.assertEqual(aprs.symbol("/G"), ("Grid square", None, None))
        self.assertEqual(aprs.symbol("\\Q")[1], None)      # one not in the table: its code on the map
        self.assertEqual(aprs.symbol(None), ("Station", None, None))
        for code, (what, icon) in list(aprs.PRIMARY.items()) + list(aprs.ALTERNATE.items()):
            self.assertTrue(what and (icon is None or 1 <= len(icon) <= 3), code)


if __name__ == "__main__":
    unittest.main()
