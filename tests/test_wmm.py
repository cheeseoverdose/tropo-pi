#!/usr/bin/env python3
# test_wmm.py - the magnetic declination (pi/wmm.py) against NOAA's own test values for the World Magnetic Model 2025
# (WMM2025testvalues.pdf, NOAA NCEI): the field's three parts to 0.1 nT and the declination to 0.01 degree, at the
# ground and 100 km up, in 2025.0 and 2027.5; New Zealand's about 20 degrees east; the decimal year.
#
#   python3 -m unittest discover -s tests

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import wmm  # noqa: E402

# year, height (km), latitude, longitude, X, Y, Z (nT), declination (degrees)
NOAA = (
    (2025.0, 0, 80, 0, 6521.6, 145.9, 54791.5, 1.28),
    (2025.0, 0, 0, 120, 39677.8, -109.6, -10580.2, -0.16),
    (2025.0, 0, -80, 240, 6117.5, 15751.9, -52022.5, 68.78),
    (2025.0, 100, 80, 0, 6216.0, 92.4, 52598.8, 0.85),
    (2025.0, 100, 0, 120, 37688.6, -96.2, -10152.1, -0.15),
    (2025.0, 100, -80, 240, 5907.6, 14780.3, -49540.7, 68.21),
    (2027.5, 0, 80, 0, 6500.8, 294.5, 54869.4, 2.59),
    (2027.5, 0, 0, 120, 39701.6, -167.4, -10381.8, -0.24),
    (2027.5, 0, -80, 240, 6200.7, 15730.3, -51783.7, 68.49),
    (2027.5, 100, 80, 0, 6196.7, 233.8, 52670.5, 2.16),
    (2027.5, 100, 0, 120, 37711.5, -148.7, -9969.8, -0.23),
)


class TestWmm(unittest.TestCase):
    def test_noaa_values(self):
        for year, h, lat, lon, x, y, z, d in NOAA:
            with self.subTest(year=year, h=h, lat=lat, lon=lon):
                gx, gy, gz = wmm.field(lat, lon, h, year)
                self.assertAlmostEqual(gx, x, delta=0.06)
                self.assertAlmostEqual(gy, y, delta=0.06)
                self.assertAlmostEqual(gz, z, delta=0.06)
                self.assertAlmostEqual(wmm.declination(lat, lon, h * 1000, year), d, delta=0.006)

    def test_new_zealand(self):
        # East of true north all over the country, more in the south: Waikato about 21, Southland about 26
        north = wmm.declination(-37.8, 175.3, 0, 2026.0)
        south = wmm.declination(-46.4, 168.4, 0, 2026.0)
        self.assertTrue(19 < north < 23, north)
        self.assertTrue(22 < south < 28, south)

    def test_year(self):
        self.assertAlmostEqual(wmm.year_now(1767225600), 2026.0, places=6)          # 2026-01-01 00:00 UTC
        self.assertAlmostEqual(wmm.year_now(1767225600 + 182.5 * 86400), 2026.5, places=6)
        self.assertTrue(2025.0 <= wmm.year_now() < 2031.0)


if __name__ == "__main__":
    unittest.main()
