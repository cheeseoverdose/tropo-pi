# wmm.py - the magnetic declination: how far east of true north a compass points, anywhere and in any year
# 2025 to 2030, from the World Magnetic Model 2025 (NOAA NCEI and the British Geological Survey; its coefficients, below,
# are in the public domain). The Sight page's phone compass reads from magnetic north, the radio's calculator wants true.
#
#   declination(lat, lon, alt_m=0, year=None)   degrees, east positive (New Zealand: about 20 east)
#   field(lat, lon, alt_km, year)               X north, Y east, Z down, nT (checked against NOAA's test values)
#
# The model's own equations (the WMM2025 technical report): the main field's spherical harmonics to degree 12 with
# their secular change, at the geocentric point of a place on the WGS 84 ellipsoid, turned back to the geodetic frame.

import math
import time

A_KM = 6378.137                 # WGS 84: the semi-major axis
FLAT = 1 / 298.257223563
E2 = FLAT * (2 - FLAT)
RE_KM = 6371.2                  # the geomagnetic reference radius
EPOCH = 2025.0                  # WMM-2025, 11/13/2024: valid 2025.0 to 2030.0
N_MAX = 12
# (n, m, g, h, g a year, h a year), nT (WMM.COF)
COEFFS = (
    (1, 0, -29351.8, 0.0, 12.0, 0.0), (1, 1, -1410.8, 4545.4, 9.7, -21.5), (2, 0, -2556.6, 0.0, -11.6, 0.0),
    (2, 1, 2951.1, -3133.6, -5.2, -27.7), (2, 2, 1649.3, -815.1, -8.0, -12.1), (3, 0, 1361.0, 0.0, -1.3, 0.0),
    (3, 1, -2404.1, -56.6, -4.2, 4.0), (3, 2, 1243.8, 237.5, 0.4, -0.3), (3, 3, 453.6, -549.5, -15.6, -4.1),
    (4, 0, 895.0, 0.0, -1.6, 0.0), (4, 1, 799.5, 278.6, -2.4, -1.1), (4, 2, 55.7, -133.9, -6.0, 4.1),
    (4, 3, -281.1, 212.0, 5.6, 1.6), (4, 4, 12.1, -375.6, -7.0, -4.4), (5, 0, -233.2, 0.0, 0.6, 0.0),
    (5, 1, 368.9, 45.4, 1.4, -0.5), (5, 2, 187.2, 220.2, 0.0, 2.2), (5, 3, -138.7, -122.9, 0.6, 0.4),
    (5, 4, -142.0, 43.0, 2.2, 1.7), (5, 5, 20.9, 106.1, 0.9, 1.9), (6, 0, 64.4, 0.0, -0.2, 0.0),
    (6, 1, 63.8, -18.4, -0.4, 0.3), (6, 2, 76.9, 16.8, 0.9, -1.6), (6, 3, -115.7, 48.8, 1.2, -0.4),
    (6, 4, -40.9, -59.8, -0.9, 0.9), (6, 5, 14.9, 10.9, 0.3, 0.7), (6, 6, -60.7, 72.7, 0.9, 0.9),
    (7, 0, 79.5, 0.0, -0.0, 0.0), (7, 1, -77.0, -48.9, -0.1, 0.6), (7, 2, -8.8, -14.4, -0.1, 0.5),
    (7, 3, 59.3, -1.0, 0.5, -0.8), (7, 4, 15.8, 23.4, -0.1, 0.0), (7, 5, 2.5, -7.4, -0.8, -1.0),
    (7, 6, -11.1, -25.1, -0.8, 0.6), (7, 7, 14.2, -2.3, 0.8, -0.2), (8, 0, 23.2, 0.0, -0.1, 0.0),
    (8, 1, 10.8, 7.1, 0.2, -0.2), (8, 2, -17.5, -12.6, 0.0, 0.5), (8, 3, 2.0, 11.4, 0.5, -0.4),
    (8, 4, -21.7, -9.7, -0.1, 0.4), (8, 5, 16.9, 12.7, 0.3, -0.5), (8, 6, 15.0, 0.7, 0.2, -0.6),
    (8, 7, -16.8, -5.2, -0.0, 0.3), (8, 8, 0.9, 3.9, 0.2, 0.2), (9, 0, 4.6, 0.0, -0.0, 0.0),
    (9, 1, 7.8, -24.8, -0.1, -0.3), (9, 2, 3.0, 12.2, 0.1, 0.3), (9, 3, -0.2, 8.3, 0.3, -0.3),
    (9, 4, -2.5, -3.3, -0.3, 0.3), (9, 5, -13.1, -5.2, 0.0, 0.2), (9, 6, 2.4, 7.2, 0.3, -0.1),
    (9, 7, 8.6, -0.6, -0.1, -0.2), (9, 8, -8.7, 0.8, 0.1, 0.4), (9, 9, -12.9, 10.0, -0.1, 0.1),
    (10, 0, -1.3, 0.0, 0.1, 0.0), (10, 1, -6.4, 3.3, 0.0, 0.0), (10, 2, 0.2, 0.0, 0.1, -0.0),
    (10, 3, 2.0, 2.4, 0.1, -0.2), (10, 4, -1.0, 5.3, -0.0, 0.1), (10, 5, -0.6, -9.1, -0.3, -0.1),
    (10, 6, -0.9, 0.4, 0.0, 0.1), (10, 7, 1.5, -4.2, -0.1, 0.0), (10, 8, 0.9, -3.8, -0.1, -0.1),
    (10, 9, -2.7, 0.9, -0.0, 0.2), (10, 10, -3.9, -9.1, -0.0, -0.0), (11, 0, 2.9, 0.0, 0.0, 0.0),
    (11, 1, -1.5, 0.0, -0.0, -0.0), (11, 2, -2.5, 2.9, 0.0, 0.1), (11, 3, 2.4, -0.6, 0.0, -0.0),
    (11, 4, -0.6, 0.2, 0.0, 0.1), (11, 5, -0.1, 0.5, -0.1, -0.0), (11, 6, -0.6, -0.3, 0.0, -0.0),
    (11, 7, -0.1, -1.2, -0.0, 0.1), (11, 8, 1.1, -1.7, -0.1, -0.0), (11, 9, -1.0, -2.9, -0.1, 0.0),
    (11, 10, -0.2, -1.8, -0.1, 0.0), (11, 11, 2.6, -2.3, -0.1, 0.0), (12, 0, -2.0, 0.0, 0.0, 0.0),
    (12, 1, -0.2, -1.3, 0.0, -0.0), (12, 2, 0.3, 0.7, -0.0, 0.0), (12, 3, 1.2, 1.0, -0.0, -0.1),
    (12, 4, -1.3, -1.4, -0.0, 0.1), (12, 5, 0.6, -0.0, -0.0, -0.0), (12, 6, 0.6, 0.6, 0.1, -0.0),
    (12, 7, 0.5, -0.1, -0.0, -0.0), (12, 8, -0.1, 0.8, 0.0, 0.0), (12, 9, -0.4, 0.1, 0.0, -0.0),
    (12, 10, -0.2, -1.0, -0.1, -0.0), (12, 11, -1.3, 0.1, -0.0, 0.0), (12, 12, -0.7, 0.2, -0.1, -0.1),
)


def year_now(t=None):
    """The decimal year of a time (seconds since 1970; now by default)"""
    tm = time.gmtime(time.time() if t is None else t)
    days = 366 if (tm.tm_year % 4 == 0 and tm.tm_year % 100 != 0) or tm.tm_year % 400 == 0 else 365
    return tm.tm_year + (tm.tm_yday - 1 + (tm.tm_hour * 3600 + tm.tm_min * 60 + tm.tm_sec) / 86400.0) / days


def _legendre(mu, cp):
    """Schmidt semi-normalized P[n][m](sin of the geocentric latitude) and their derivatives by the latitude"""
    p = [[0.0] * (N_MAX + 1) for _ in range(N_MAX + 1)]
    dp = [[0.0] * (N_MAX + 1) for _ in range(N_MAX + 1)]
    p[0][0] = 1.0
    p[1][1], dp[1][1] = cp, -mu
    for n in range(2, N_MAX + 1):
        k = math.sqrt((2 * n - 1) / (2 * n))
        p[n][n] = k * cp * p[n - 1][n - 1]
        dp[n][n] = k * (cp * dp[n - 1][n - 1] - mu * p[n - 1][n - 1])
    for m in range(0, N_MAX):
        for n in range(m + 1, N_MAX + 1):
            s = math.sqrt(n * n - m * m)
            back = math.sqrt((n - 1) ** 2 - m * m) if n >= 2 else 0.0
            p2, dp2 = (p[n - 2][m], dp[n - 2][m]) if n - 2 >= m else (0.0, 0.0)
            p[n][m] = ((2 * n - 1) * mu * p[n - 1][m] - back * p2) / s
            dp[n][m] = ((2 * n - 1) * (mu * dp[n - 1][m] + cp * p[n - 1][m]) - back * dp2) / s
    return p, dp


def field(lat, lon, alt_km=0.0, year=None):
    """The main field's X (north), Y (east) and Z (down), nT, at a geodetic latitude and longitude (degrees) and a
    height over the WGS 84 ellipsoid (km), in a decimal year (now by default)"""
    if year is None:
        year = year_now()
    dt = year - EPOCH
    phi, lam = math.radians(lat), math.radians(lon)
    sp, cp = math.sin(phi), math.cos(phi)
    rc = A_KM / math.sqrt(1 - E2 * sp * sp)
    px, pz = (rc + alt_km) * cp, (rc * (1 - E2) + alt_km) * sp
    r = math.hypot(px, pz)
    phic = math.asin(pz / r)            # the geocentric latitude
    mu, cpc = math.sin(phic), math.cos(phic)
    p, dp = _legendre(mu, cpc)
    xs = ys = zs = 0.0
    for n, m, g, h, gd, hd in COEFFS:
        g, h = g + dt * gd, h + dt * hd
        ar = (RE_KM / r) ** (n + 2)
        cm, sm = math.cos(m * lam), math.sin(m * lam)
        xs -= ar * (g * cm + h * sm) * dp[n][m]
        ys += ar * m * (g * sm - h * cm) * p[n][m]
        zs -= ar * (n + 1) * (g * cm + h * sm) * p[n][m]
    ys /= cpc                           # never at a pole: cpc is cos of a latitude short of 90 degrees there
    d = phic - phi
    return xs * math.cos(d) - zs * math.sin(d), ys, xs * math.sin(d) + zs * math.cos(d)


def declination(lat, lon, alt_m=0.0, year=None):
    """Degrees east of true north a compass points (west negative)"""
    x, y, _ = field(lat, lon, alt_m / 1000.0, year)
    return math.degrees(math.atan2(y, x))
