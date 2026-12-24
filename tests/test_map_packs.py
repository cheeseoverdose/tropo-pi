#!/usr/bin/env python3
# test_map_packs.py - the sea-floor map on the Pi (pi/map_packs.py and its pages in pi/tropo_pi.py): the T-Deck's map
# files read as Tropo Deck's builder writes them, their tiles given with the sea as it is and the land bare (no contour
# lines, bush or shading: LINZ's own colours, and all those the sea floor is drawn in), in the map's own colours and its
# others, which tiles there are, its names, and a map loaded from a computer: in pieces, some lost and sent again, cut
# short and carried on, a damaged file refused, the old map's files gone at the end. And only the panel's own page can
# load or remove one. The T-Deck's aerial photos are a second pack beside it: the same files with JPEG tiles, which go to
# the page as they are.
#
#   python3 -m unittest discover -s tests

import base64
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import map_packs    # noqa: E402
import numpy as np  # noqa: E402
import tropo_pi     # noqa: E402
from PIL import Image    # noqa: E402

COLOURS = [0x0000, 0xFFFF, 0xF800, 0x07E0, 0x001F, 0xCF3E]      # RGB565: black, white, red, green, blue, the sea


def pixels(k):
    return bytes((x * (k + 1) // 40 + y // 50) % len(COLOURS) for y in range(256) for x in range(256))


def tile(k):
    """A tile as the builder packs it (tropo-deck, tools/mappack/build_mappack.py, encode_tile)"""
    return bytes([len(COLOURS)]) + struct.pack("<%dH" % len(COLOURS), *COLOURS) + zlib.compress(pixels(k), 9)


def block(z, cx, cy, tiles, fmt=0, mark=b"made it!"):
    """And a file of them (write_block): tiles {(x, y): bytes}"""
    index, at = bytearray(map_packs.INDEX), map_packs.HDR + map_packs.INDEX
    order = sorted(tiles, key=lambda t: (t[1], t[0]))
    for x, y in order:
        struct.pack_into("<II", index, ((y % 64) * 64 + x % 64) * 8, at, len(tiles[x, y]))
        at += len(tiles[x, y])
    body = bytes(index) + b"".join(tiles[t] for t in order)
    return b"TDPK" + struct.pack("<HBBII", 1, z, fmt, cx, cy) + mark + struct.pack("<II", zlib.crc32(body), len(order)) + body


# Round the Mercury Islands: two zooms, three files
SEA = {
    "15/506_312.tdp": block(15, 506, 312, {(32384 + i, 19968 + i // 2): tile(i) for i in range(9)}),
    "16/1012_624.tdp": block(16, 1012, 624, {(64768, 39936): tile(1), (64831, 39999): tile(2), (64770, 39940): tile(3)}),
    "16/1012_625.tdp": block(16, 1012, 625, {(64790, 40000): tile(4)}),
}
INFO = "Coromandel 2026-12-23\nSea floor: metres below chart datum\r\nNot for navigation\n\nzoom 15-16\n"
NAMES = ("# names 1\n-36.700000\t175.850000\tx\t0\t11\t22\tA Reserve:|no fishing\n"
         "-36.720000\t175.900000\tp\t0\t12\t22\tNever Fail Rock\n-36.740000\t175.950000\tW\t1\t13\t13\tT\u016bhua Bay\n")


# The other colours a map can be shown in (tropo-deck, tools/mappack/sea.py, write_colours): the sea becomes black, white
# stays, red (one of the sea floor's own here) becomes a bright blue; the rest go by how dark they are
DARK = ("# colours 1\nDark\nsea\tcee4f2\t000000\nland\t3a280c\tffffff\nname\tffffff\t000000\nwater\t8ccbff\nclosed\tff6a6a\n"
        "c\tf800\t45bf\n")


def code(rgb):
    """A colour as a tile has it, RGB565"""
    return rgb[0] >> 3 << 11 | rgb[1] >> 2 << 5 | rgb[2] >> 3


LAND, BROWN = (239, 239, 231), (57, 40, 8)      # the bare land, and in the dark: as a screen has (238, 236, 226), and 3a280c


def photo(k):
    """A photo tile as the builder packs it: a baseline JPEG of 256 x 256, each its own colour"""
    im = Image.new("RGB", (256, 256), PHOTO[k % len(PHOTO)])
    for i in range(0, 256, 64):
        im.paste((230, 230, 60), (i, i, i + 24, i + 24))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue()


PHOTO = [(30, 100, 50), (150, 60, 40), (60, 70, 160), (120, 120, 120), (20, 140, 140), (160, 130, 40)]
# The same islands from the air, and the whole of the country round them in one tile at a zoom far out
AERIAL = {
    "8/3_2.tdp": block(8, 3, 2, {(253, 156): photo(5)}, fmt=1),
    "15/506_312.tdp": block(15, 506, 312, {(32384 + i, 19968 + i // 2): photo(i) for i in range(9)}, fmt=1),
}
AERIAL_INFO = "North Island 2026-12-23\nLINZ aerial imagery\nSourced from LINZ. CC BY 4.0\nzoom 8-15\nmap builder 4\n"


def listing(files):
    return [{"name": n, "size": len(b), "head": b[:32].hex()} for n, b in files.items()]


class TestPack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, "maps", "sea")
        self.p = map_packs.Pack(self.dir)

    def put(self, files, piece=5000, info=INFO, names="", other=""):
        j = self.p.start(listing(files))
        for name in j["send"]:
            at, done = 0, False
            while not done:
                r = self.p.put(j["id"], name, at, files[name][at:at + piece])
                at, done = r["at"], r["done"]
        return j, self.p.finish(j["id"], info, names, other)

    def write(self, name, data):
        os.makedirs(os.path.dirname(os.path.join(self.dir, name)), exist_ok=True)
        with open(os.path.join(self.dir, name), "wb") as f:
            f.write(data)

    def test_none(self):
        self.assertIsNone(self.p.info())
        self.assertEqual(self.p.have(), {})
        self.assertIsNone(self.p.version())
        self.assertIsNone(self.p.tile(16, 64768, 39936))

    def test_copied_there_by_hand(self):
        for n, b in SEA.items():
            self.write(n, b)
        self.write("info.txt", INFO.encode())
        self.write("16/readme.tdp", b"not one")            # and what isn't the map's is no matter
        self.write("16/1_2.tdp", b"TDPK nor is this")
        i = self.p.info()
        self.assertEqual([i["files"], i["tiles"], i["zmin"], i["zmax"]], [3, 13, 15, 16])
        self.assertEqual(i["lines"], ["Coromandel 2026-12-23", "Sea floor: metres below chart datum", "Not for navigation"])
        self.assertNotIn("unfinished", i)
        w, s, e, n = i["box"]       # the closest zoom's tiles: 64768 to 64831 across, 39936 to 40000 down
        self.assertAlmostEqual(w, 64768 / 65536 * 360 - 180, 9)
        self.assertAlmostEqual(e, 64832 / 65536 * 360 - 180, 9)
        self.assertTrue(-36.89 < s < n < -36.59 and 175.78 < w < e < 176.14, i["box"])

    def picture(self, z, x, y, dark=False):
        """A tile as the page has it: 256 x 256 colours (r, g, b)"""
        kind, data = self.p.tile(z, x, y, dark)
        im = Image.open(io.BytesIO(data))
        im.load()
        self.assertEqual((kind, im.format, im.size, im.mode), ("image/png", "PNG", (256, 256), "P"))
        return np.asarray(im.convert("RGB")).astype(int)

    def as_drawn(self, got, want, k):
        """Is a picture tile(k)'s pixels, in these colours for its own six?"""
        self.assertEqual(int((got != np.array(want)[np.frombuffer(pixels(k), np.uint8).reshape(256, 256)]).sum()), 0)

    def test_tiles(self):
        self.put(SEA)
        # black, red, blue and the sea as they are; white and green are land
        want = [(0, 0, 0), LAND, (255, 0, 0), LAND, (0, 0, 255), (206, 231, 247)]
        self.as_drawn(self.picture(16, 64831, 39999), want, 2)
        self.as_drawn(self.picture(15, 32392, 19972), want, 8)
        for z, x, y in ((16, 64769, 39936), (16, 64790, 40001), (16, 1, 1), (15, 32384, 19969), (14, 16192, 9984),
                        (16, 65536, 0), (99, 0, 0), (16, -1, 5)):
            self.assertIsNone(self.p.tile(z, x, y), (z, x, y))

    def test_other_colours(self):
        old = self.put(SEA, names=NAMES)[1]                 # a map from before it had any: its own, whatever is asked
        self.assertIsNone(old["dark"])
        plain = self.p.tile(16, 64831, 39999)
        self.assertEqual(self.p.tile(16, 64831, 39999, dark=True), plain)
        new = self.put(SEA, names=NAMES, other=DARK)[1]
        self.assertEqual(new["dark"], {"title": "Dark", "ink": "#ffffff", "halo": "#000000", "water": "#8ccbff",
                                       "closed": "#ff6a6a", "land": "#392808", "sea": "#000000"})
        self.assertNotEqual(new["v"], old["v"])             # so a browser asks again
        self.assertEqual(self.p.tile(16, 64831, 39999), plain)
        got = self.picture(16, 64831, 39999, dark=True)     # the same pixels, in other colours
        blue = got[np.frombuffer(pixels(2), np.uint8).reshape(256, 256) == 4][0]
        # the topo map's ink; its land; one of the sea floor's own, as the list has it; land; a line of the topo map's by how
        # dark it is; its sea
        self.as_drawn(got, [(255, 255, 255), BROWN, (66, 182, 255), BROWN, blue, (0, 0, 0)], 2)
        self.assertTrue(all(150 < v < 240 for v in blue), blue)
        self.assertIsNone(self.put(SEA, names=NAMES)[1]["dark"])               # and an older map's go again
        self.assertNotIn("colours.txt", os.listdir(self.dir))
        for bad in ("# colours 2\nDark\n", "# colours 1\nDark\nsea\tcee4f2\t000000\n", DARK.replace("f800\t45bf", "f800\txyz"),
                    DARK.replace("ff6a6a", "ff6a")):
            self.write("colours.txt", bad.encode())
            self.assertIsNone(self.p.info()["dark"], bad)
            self.assertEqual(self.p.tile(16, 64831, 39999, dark=True), plain)

    def test_bare(self):
        # What LINZ prints its maps in, measured on them, and what tropo-deck's tools/mappack/sea.py draws a sea floor in:
        # a square of each in turn, 24 pixels to a side, on the paper. (Its host/test_tiles.c has the same for the T-Deck.)
        goes = [(250, 250, 248), (241, 145, 0), (218, 132, 0), (246, 198, 124), (248, 222, 186),        # paper, contour lines,
                (201, 178, 111), (181, 143, 48),                                                        # those over bush,
                (233, 239, 213), (211, 220, 195), (201, 210, 180), (188, 203, 164), (184, 197, 148), (153, 166, 143),
                (236, 239, 235), (199, 203, 199), (179, 183, 177), (143, 146, 143),                     # bush; towns, shading,
                (178, 202, 98), (236, 243, 218), (225, 234, 195),       # trees; scrub and bush on the flat,
                (230, 232, 196)]        # and what dries, which is the bush's colour too
        stays = [(0, 0, 0), (0, 139, 202), (105, 185, 224), (177, 217, 238), (209, 231, 245), (206, 228, 242), (234, 99, 0),
                 (214, 241, 243), (191, 230, 241), (168, 216, 238), (144, 199, 233), (121, 182, 226), (101, 165, 217),
                 (74, 131, 192), (30, 82, 154), (12, 46, 116), (14, 34, 94), (70, 92, 140), (200, 16, 16), (138, 182, 161)]
        # (ink, water, highways; the depths, their contours and figures, closed areas; a stream's soft edge in the bush)
        inks, black, grey, flat = goes + stays, len(goes), goes.index((143, 146, 143)), len(goes) - 1
        px = np.zeros((256, 256), np.uint8)
        for k in range(len(inks)):
            px[k // 8 * 32 + 4:k // 8 * 32 + 28, k % 8 * 32 + 4:k % 8 * 32 + 28] = k
        px[200:256:4, 0:100:4] = flat           # the bush's colour as it is on a hillside: here and there
        px[210:250, 150:153] = [grey, black, grey]              # the strokes of a letter, grey along their edges
        px[215:218, 170:190] = [[grey], [black], [grey]]
        px[210:250, 200] = len(inks)            # and a road's edge as a tile with hardly any black has it
        codes = [code(c) for c in inks + [(132, 109, 57)]]
        for other in (None, map_packs.colours(DARK)):           # an old map; one that says which colours are its own
            got = map_packs.bare(codes, px, other)
            for k in range(len(inks)):
                sq = got[k // 8 * 32 + 8:k // 8 * 32 + 24, k % 8 * 32 + 8:k % 8 * 32 + 24]
                self.assertTrue((sq == (code(LAND) if k < black else codes[k])).all(), (inks[k], hex(sq[5, 5])))
            self.assertTrue((got[200:256, 0:100] == code(LAND)).all())
            a, b, c = got[230, 150:153]
            self.assertEqual((b, a), (0, c))
            self.assertTrue(16 < (a >> 5 & 63) < 48 and a != code(LAND), hex(a))
            self.assertTrue((got[230, [149, 153]] == code(LAND)).all())
            self.assertEqual(got[214:219, 180].tolist(), [code(LAND), a, 0, a, code(LAND)])
            a = got[230, 200]
            self.assertTrue(32 < (a >> 5 & 63) < 48 and (a >> 11) - (a & 31) < 3, hex(a))      # grey, and plain to see
        got = map_packs.bare(codes, px, map_packs.colours(DARK), dark=True)
        for k in range(len(inks)):              # in the dark: the land is one colour too, and what stays shows on it
            sq = got[k // 8 * 32 + 8:k // 8 * 32 + 24, k % 8 * 32 + 8:k % 8 * 32 + 24]
            sea = inks[k] in ((209, 231, 245), (206, 228, 242))         # (the topo map's own is this map's)
            self.assertTrue((sq == sq[0, 0]).all(), inks[k])
            self.assertTrue(sq[0, 0] == code(BROWN) if k < black else sq[0, 0] == 0 if sea else
                            (sq[0, 0] >> 5 & 63) > (code(BROWN) >> 5 & 63), (inks[k], hex(sq[0, 0])))
        self.assertTrue((got[200:256, 0:100] == code(BROWN)).all())
        self.assertEqual((got[230, 151], got[230, 150], got[230, 149]), (0xFFFF, got[230, 152], code(BROWN)))
        self.assertTrue(12 < (got[230, 150] >> 5 & 63) < 60)

    def test_shore(self):
        # Bush; the coast and the line's soft edge; a flat that dries, with sand on it (dots), something grey, and a jetty;
        # the contour where the depths begin, and shallow water with the white round a number on it. What dries has the bush's
        # colour, and the map says which are its own (colours.txt): its builder keeps the bush a step off. A map from before
        # that has only the inks to go by, and there it goes with the bush. (tropo-deck's host/test_tiles.c has the same)
        x, y = np.meshgrid(np.arange(256), np.arange(256))
        bush, coast, soft, flat, ink, grey, jetty, contour, water, halo = range(10)
        on = np.select([(x % 16 == 5) & (y % 16 == 9), (x % 16 == 12) & (y % 16 == 3), (y == 156) & (x > 100) & (x < 140)],
                       [ink, grey, jetty], flat)
        px = np.select([y < 100, y < 102, y < 103, y < 180, y == 180, (x // 8 == 25) & (y // 8 == 27)],
                       [bush, coast, soft, on, contour, halo], water).astype(np.uint8)
        own = {flat: (230, 232, 196), contour: (12, 46, 116), water: (214, 241, 243), halo: (255, 255, 247)}
        dark = {flat: (52, 74, 40), contour: (70, 180, 255), water: (22, 78, 138), halo: (0, 0, 0)}
        listed = map_packs.colours(DARK[:DARK.index("\nc\t") + 1] + "".join(
            "c\t%04x\t%04x\n" % (code(own[k]), code(dark[k])) for k in own))
        for other, night in ((None, False), (listed, False), (listed, True)):
            rgb = {coast: (0, 139, 202), soft: (201, 221, 192), ink: (0, 0, 0), grey: (143, 146, 143), jetty: (115, 116, 98)}
            rgb.update(own)
            rgb[bush] = (230, 236, 196) if other else own[flat]             # a step off it; the very same
            got = map_packs.bare([code(rgb[k]) for k in range(10)], px, other, night)
            line, pier = got[100, 0], got[156, 120]
            paper = code(BROWN if night else LAND)
            shore = paper if not other else code((dark if night else own)[flat])
            want = np.select([px == k for k in (bush, coast, ink, jetty, contour, water, halo)],
                             [paper, line, 0xFFFF if night else 0, pier] +
                             [code((dark if night else own)[k]) for k in (contour, water)] + [
                                 paper if not other else code((dark if night else own)[halo])], shore)
            off = np.argwhere(got != want)
            self.assertEqual(len(off), 0, (night, other is None, off[:3].tolist()))
            self.assertTrue(line >> 11 > code(BROWN) >> 11 if night else line == code((0, 139, 202)))
            self.assertNotIn(pier, (shore, paper))          # a dark line on it is no soft edge

    def test_kept_by_its_looks(self):
        # Browsers keep a tile for a year by the map's version: that's another one when the tiles are made to look another way
        self.put(SEA)
        v = self.p.info()["v"]
        with mock.patch.object(map_packs, "LOOK", b"as they are"):
            self.assertNotEqual(map_packs.Pack(self.dir).info()["v"], v)
        self.assertEqual(map_packs.Pack(self.dir).info()["v"], v)

    def test_names(self):
        old = self.put(SEA)[1]                              # a map from before they were beside the tiles: none
        self.assertEqual((old["names"], self.p.names()), (0, b""))
        self.assertNotIn("names.txt", os.listdir(self.dir))
        new = self.put(SEA, names=NAMES)[1]
        self.assertEqual((new["names"], self.p.names().decode()), (3, NAMES))
        self.assertNotEqual(new["v"], old["v"])             # so a browser asks again, though no tile has changed
        more = self.put(SEA, names=NAMES + "-36.75\t175.8\ta\t2\t14\t22\tRed Head\n")
        self.assertEqual((more[0]["send"], more[1]["names"]), ([], 4))
        self.assertNotEqual(more[1]["v"], new["v"])
        self.assertEqual(self.put(SEA)[1], old)             # and an older map's go with the rest of what it hasn't
        self.write("names.txt", NAMES.encode() + b"-36.7\t175.8\tcut off he")          # copied by hand, badly
        self.assertEqual((self.p.info()["names"], self.p.names().decode()), (3, NAMES))
        self.write("names.txt", b"# names 2\nof a kind to come\n")
        self.assertEqual((self.p.info()["names"], self.p.names(), self.p.info()["v"]), (0, b"", old["v"]))
        self.write("names.txt", b"# names 1\n" + b"-36.7\t175.8\ta\t2\t14\t22\tOne of very many\n" * 20000)
        self.assertLessEqual(len(self.p.names()), map_packs.NAMES_MAX)
        self.assertTrue(self.p.names().endswith(b"One of very many\n"))

    def test_photos_go_as_they_are(self):
        jpg = b"\xff\xd8 a photo \xff\xd9"
        self.write("16/1012_624.tdp", block(16, 1012, 624, {(64768, 39936): jpg}, fmt=1))
        self.assertEqual(self.p.tile(16, 64768, 39936), ("image/jpeg", jpg))

    def test_the_aerial_photos(self):
        p = map_packs.Pack(os.path.join(os.path.dirname(self.dir), "aerial"), "aerial")
        j = p.start(listing(AERIAL))
        for name in j["send"]:
            for at in range(0, len(AERIAL[name]), 7000):
                p.put(j["id"], name, at, AERIAL[name][at:at + 7000])
        i = p.finish(j["id"], AERIAL_INFO)
        self.assertEqual([i["files"], i["tiles"], i["zmin"], i["zmax"], i["names"]], [2, 10, 8, 15, 0])
        self.assertEqual(i["lines"], ["North Island 2026-12-23", "LINZ aerial imagery", "Sourced from LINZ. CC BY 4.0"])
        kind, data = p.tile(8, 253, 156)
        self.assertEqual((kind, data), ("image/jpeg", photo(5)))
        im = Image.open(io.BytesIO(data))
        self.assertEqual((im.size, im.format), ((256, 256), "JPEG"))
        self.assertIsNone(p.tile(8, 252, 156))
        self.assertIsNone(self.p.info())                    # and the sea floor's folder is its own
        with self.assertRaisesRegex(ValueError, "There are no aerial photos in that folder"):
            p.start([])
        with self.assertRaisesRegex(ValueError, "more files than the aerial photos have"):
            p.start(listing(AERIAL) * 2000)

    def test_damaged_tiles(self):
        for bad in (b"\x06\0", tile(1)[:200], bytes([6]) + bytes(12) + zlib.compress(b"short"), b"\0" * 40):
            self.write("16/1012_624.tdp", block(16, 1012, 624, {(64768, 39936): bad}))
            self.assertIsNone(self.p.tile(16, 64768, 39936))
        # A number past the end of the colours is the first of them; and a tile of more colours than a palette holds is shown
        few = bytes([2]) + struct.pack("<2H", 0xF800, 0x001F) + zlib.compress(bytes(x % 4 for x in range(65536)), 9)
        # (each of the greens is one shade beside the black and another off it)
        lots = [0] + [code((0, g, 0)) for g in range(84, 140, 4)] + [code((i % 8 * 8, i // 8 * 4, 248)) for i in range(241)]
        on = bytes(x // 256 if y < 100 else 0 if y < 200 and x % 5 == 0 else x // 7 % 15 if y < 200 else (x + y * 7) % 256
                   for y in range(256) for x in range(256))
        many = b"\0" + struct.pack("<256H", *lots) + zlib.compress(on, 9)
        self.write("16/1012_624.tdp", block(16, 1012, 624, {(64768, 39936): few, (64769, 39936): many}))
        got = self.picture(16, 64768, 39936)
        self.assertEqual([tuple(c) for c in got[7, :4]], [(255, 0, 0), (0, 0, 255), (255, 0, 0), (255, 0, 0)])
        im = Image.open(io.BytesIO(self.p.tile(16, 64769, 39936)[1]))
        want = map_packs.bare(lots, np.frombuffer(on, np.uint8).reshape(256, 256))
        self.assertGreater(len(np.unique(want)), 256)
        self.assertEqual((im.mode, bool((np.asarray(im) == map_packs._full(want)).all())), ("RGB", True))

    def test_which_tiles(self):
        self.put(SEA)
        have = self.p.have()
        self.assertEqual(sorted(have), ["15/506_312", "16/1012_624", "16/1012_625"])
        b = base64.b64decode(have["16/1012_624"])
        on = {(i % 64, i // 64) for i in range(4096) if b[i >> 3] >> (i & 7) & 1}
        self.assertEqual((len(b), on), (512, {(0, 0), (63, 63), (2, 4)}))

    def test_loaded_in_pieces(self):
        j, i = self.put(SEA)
        self.assertEqual((sorted(j["send"]), j["bytes"]), (sorted(SEA), sum(map(len, SEA.values()))))
        self.assertEqual((i["files"], i["tiles"]), (3, 13))
        for n, b in SEA.items():
            with open(os.path.join(self.dir, n), "rb") as f:
                self.assertEqual(f.read(), b, n)
        self.assertEqual(sorted(os.listdir(self.dir)), ["15", "16", "info.txt"])
        j, _ = self.put(SEA)                                # the same one again: nothing to send
        self.assertEqual((j["send"], j["bytes"]), ([], 0))

    def test_a_newer_one(self):
        _, was = self.put(SEA)
        new = {"16/1012_624.tdp": SEA["16/1012_624.tdp"], "16/1013_624.tdp": block(16, 1013, 624, {(64832, 39936): tile(5)})}
        j, now = self.put(new, info="Newer\n")
        self.assertEqual(j["send"], ["16/1013_624.tdp"])    # only what the Pi hasn't got
        self.assertNotEqual(was["v"], now["v"])
        self.assertEqual((now["files"], now["zmin"], now["lines"]), (2, 16, ["Newer"]))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "15")))      # and the old one's others are gone
        self.assertIsNone(self.p.tile(15, 32384, 19968))

    def test_a_lost_answer(self):
        name, b = "16/1012_624.tdp", SEA["16/1012_624.tdp"]
        j = self.p.start(listing({name: b}))
        self.assertEqual(self.p.put(j["id"], name, 0, b[:9000]), {"at": 9000, "done": False})
        self.assertEqual(self.p.put(j["id"], name, 0, b[:9000]), {"at": 9000, "done": False})      # sent again: left out
        self.assertEqual(self.p.put(j["id"], name, 20000, b[20000:]), {"at": 9000, "done": False})    # and a gap
        self.assertEqual(self.p.put(j["id"], name, 9000, b[9000:]), {"at": len(b), "done": True})
        self.assertEqual(self.p.put(j["id"], name, 9000, b[9000:]), {"at": len(b), "done": True})
        self.assertEqual(self.p.finish(j["id"], INFO)["tiles"], 3)

    def test_cut_short(self):
        j = self.p.start(listing(SEA))
        name = j["send"][0]
        self.p.put(j["id"], name, 0, SEA[name])
        self.p.put(j["id"], j["send"][1], 0, SEA[j["send"][1]][:500])
        self.assertEqual(self.p.info()["unfinished"], {"files": 3, "here": 1})
        with self.assertRaisesRegex(ValueError, "2 of the map's 3 files haven't come"):
            self.p.finish(j["id"], INFO)
        again = map_packs.Pack(self.dir)                    # the Pi restarted, the folder picked again
        self.assertEqual(again.info()["unfinished"], {"files": 3, "here": 1})
        k = again.start(listing(SEA))
        self.assertEqual(sorted(k["send"]), sorted(set(SEA) - {name}))
        with self.assertRaisesRegex(ValueError, "Another load"):
            again.put(j["id"], k["send"][0], 0, b"x")       # the first one's page, still going somewhere
        self.assertEqual(again._parts(), [])

    def test_damaged_on_the_way(self):
        name, b = "16/1012_624.tdp", SEA["16/1012_624.tdp"]
        self.put({name: b})
        bad = bytearray(b)
        bad[-5] ^= 1
        bad[16] ^= 1                                        # another build's mark, so it isn't the one that's here
        j = self.p.start(listing({name: bytes(bad)}))
        with self.assertRaisesRegex(ValueError, "came damaged"):
            self.p.put(j["id"], name, 0, bytes(bad))
        with open(os.path.join(self.dir, name), "rb") as f:
            self.assertEqual(f.read(), b)                   # what was there stays
        self.assertEqual(self.p._parts(), [])
        out = bytearray(b)                                  # an index that points past the end, its CRC right
        struct.pack_into("<I", out, 32 + 4, 1 << 20)
        struct.pack_into("<I", out, 24, zlib.crc32(bytes(out[32:])))
        j = self.p.start(listing({name: bytes(out)}))
        with self.assertRaisesRegex(ValueError, "came damaged"):
            self.p.put(j["id"], name, 0, bytes(out))

    def test_refused(self):
        b = SEA["16/1012_624.tdp"]
        for name in ("../16/1012_624.tdp", "16/../../1012_624.tdp", "/etc/16/1012_624.tdp", "16/1012_624.tdp.part", "16/a.tdp",
                     "info.txt", "", None, "16\\1012_624.tdp"):
            with self.assertRaises(ValueError, msg=name):
                self.p.start([{"name": name, "size": len(b), "head": b[:32].hex()}])
        for f in ({"name": "16/1012_625.tdp", "size": len(b), "head": b[:32].hex()},           # not what its name says
                  {"name": "16/1012_624.tdp", "size": 100, "head": b[:32].hex()},
                  {"name": "16/1012_624.tdp", "size": "9", "head": b[:32].hex()},
                  {"name": "16/1012_624.tdp", "size": len(b), "head": "00" * 32},
                  {"name": "16/1012_624.tdp", "size": len(b)}):
            with self.assertRaises(ValueError, msg=str(f)[:80]):
                self.p.start([f])
        for files in (None, [], {}, listing(SEA) * 2000):
            with self.assertRaises(ValueError):
                self.p.start(files)
        self.assertFalse(os.path.exists(self.dir))
        j = self.p.start(listing(SEA))
        for name, at, data in (("16/7_7.tdp", 0, b"x"), ("../x", 0, b"x"), ("16/1012_624.tdp", 0, b""),
                               ("16/1012_624.tdp", 0, b + b"more")):
            with self.assertRaises(ValueError, msg=name):
                self.p.put(j["id"], name, at, data)

    def test_no_room(self):
        with mock.patch.object(map_packs.shutil, "disk_usage", lambda p: mock.Mock(free=map_packs.KEEP_FREE + 1000)):
            with self.assertRaisesRegex(ValueError, "Not enough room on the Pi"):
                self.p.start(listing(SEA))

    def test_removed(self):
        self.put(SEA)
        self.p.remove()
        self.assertIsNone(self.p.info())
        self.assertFalse(os.path.exists(self.dir))
        self.p.remove()                                     # and with nothing there


class TestPages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, v in (("SEA", map_packs.Pack(os.path.join(tmp.name, "sea"))),
                        ("AERIAL", map_packs.Pack(os.path.join(tmp.name, "aerial"), "aerial")),
                        ("card_read_only", lambda: False)):
            p = mock.patch.object(tropo_pi, name, v)
            p.start()
            self.addCleanup(p.stop)
        self.c = tropo_pi.app.test_client()
        self.ours = {"X-Tropo": "1"}

    def load(self, pack="sea", files=SEA, info=INFO, names=NAMES, colours=DARK):
        at_pi = "/api/maps/%s/" % pack
        j = self.c.post(at_pi + "start", json={"files": listing(files)}, headers=self.ours).get_json()
        self.assertTrue(j["ok"], j)
        for n in j["send"]:
            for at in range(0, len(files[n]), 30000):
                r = self.c.put(at_pi + "file", query_string={"id": j["id"], "name": n, "at": at},
                               data=files[n][at:at + 30000], headers=self.ours)
                self.assertEqual((r.status_code, r.get_json()["at"]), (200, min(at + 30000, len(files[n]))))
        return self.c.post(at_pi + "finish", json={"id": j["id"], "info": info, "names": names, "colours": colours},
                           headers=self.ours).get_json()

    def test_load_and_show(self):
        self.assertEqual(self.c.get("/api/maps").get_json(),
                         {"ok": True, "read_only": False, "sea": None, "aerial": None})
        s = self.load()["sea"]
        self.assertEqual(self.c.get("/api/maps").get_json()["sea"], s)
        self.assertNotIn("have", s)
        r = self.c.get("/maps/sea/%s/have.json" % s["v"])
        self.assertEqual(sorted(json.loads(r.data)), ["15/506_312", "16/1012_624", "16/1012_625"])
        self.assertIn("immutable", r.headers["Cache-Control"])
        r = self.c.get("/maps/sea/%s/16/64768/39936" % s["v"])
        self.assertEqual((r.status_code, r.mimetype, r.data[:4]), (200, "image/png", b"\x89PNG"))
        self.assertIn("immutable", r.headers["Cache-Control"])
        r = self.c.get("/maps/sea/%s/names.txt" % s["v"])
        self.assertEqual((r.status_code, r.content_type, r.data.decode()), (200, "text/plain; charset=utf-8", NAMES))
        self.assertIn("immutable", r.headers["Cache-Control"])
        r = self.c.get("/maps/sea/00000000/16/64768/39936")         # a page from before a newer map: not kept
        self.assertEqual((r.status_code, r.headers["Cache-Control"]), (200, "no-store"))
        self.assertEqual(self.c.get("/maps/sea/%s/16/1/1" % s["v"]).status_code, 404)
        dark = self.c.get("/maps/sea/%s/16/64768/39936?c=dark" % s["v"])       # the same tile in the map's other colours
        self.assertEqual((dark.status_code, dark.data[:4], s["dark"]["title"]), (200, b"\x89PNG", "Dark"))
        self.assertNotEqual(dark.data, r.data if r.status_code == 200 else b"")
        self.assertNotEqual(dark.data, self.c.get("/maps/sea/%s/16/64768/39936" % s["v"]).data)
        self.assertEqual(self.c.delete("/api/maps/sea", headers=self.ours).get_json(), {"ok": True, "sea": None})
        self.assertIsNone(self.c.get("/api/maps").get_json()["sea"])

    def test_the_aerial_photos_beside_it(self):
        a = self.load("aerial", AERIAL, AERIAL_INFO, "", "")["aerial"]
        j = self.c.get("/api/maps").get_json()
        self.assertEqual((j["aerial"], j["sea"]), (a, None))
        self.assertEqual((a["tiles"], a["zmin"], a["zmax"], a["dark"]), (10, 8, 15, None))
        r = self.c.get("/maps/aerial/%s/have.json" % a["v"])
        self.assertEqual(sorted(json.loads(r.data)), ["15/506_312", "8/3_2"])
        self.assertIn("immutable", r.headers["Cache-Control"])
        r = self.c.get("/maps/aerial/%s/8/253/156" % a["v"])
        self.assertEqual((r.status_code, r.mimetype, r.data), (200, "image/jpeg", photo(5)))
        self.assertIn("immutable", r.headers["Cache-Control"])
        self.assertEqual(self.c.get("/maps/aerial/%s/8/253/156?c=dark" % a["v"]).data, photo(5))     # a photo has one set of colours
        self.assertEqual(self.c.get("/maps/aerial/%s/8/252/156" % a["v"]).status_code, 404)
        self.assertEqual(self.c.get("/maps/sea/%s/8/253/156" % a["v"]).status_code, 404)        # each has its own
        s = self.load()["sea"]                              # the sea floor as well: neither is the other's
        self.assertEqual(self.c.get("/api/maps").get_json()["aerial"], a)
        self.assertEqual(self.c.get("/maps/sea/%s/have.json" % a["v"]).headers["Cache-Control"], "no-store")
        self.assertEqual(self.c.get("/maps/aerial/%s/16/64768/39936" % s["v"]).status_code, 404)
        self.assertEqual(self.c.delete("/api/maps/aerial", headers=self.ours).get_json(), {"ok": True, "aerial": None})
        j = self.c.get("/api/maps").get_json()
        self.assertEqual((j["aerial"], j["sea"]), (None, s))
        r = self.c.post("/api/maps/aerial/start", json={"files": []}, headers=self.ours)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "There are no aerial photos in that folder"))
        self.assertEqual(self.c.post("/api/maps/aerial/start", json={"files": listing(AERIAL)}).status_code, 403)
        for url in ("/maps/topo/%s/have.json" % a["v"], "/maps/topo/%s/8/253/156" % a["v"]):
            self.assertEqual(self.c.get(url).status_code, 404, url)
        r = self.c.post("/api/maps/topo/start", json={"files": listing(AERIAL)}, headers=self.ours)
        self.assertEqual(r.status_code, 404)

    def test_only_from_the_panel(self):
        self.load()
        for r in (self.c.post("/api/maps/sea/start", json={"files": listing(SEA)}), self.c.delete("/api/maps/sea"),
                  self.c.put("/api/maps/sea/file?id=x&name=y&at=0", data=b"x"), self.c.post("/api/maps/sea/finish", json={})):
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.c.get("/api/maps").get_json()["sea"]["tiles"], 13)

    def test_errors_in_words(self):
        r = self.c.post("/api/maps/sea/start", json={"files": []}, headers=self.ours)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "There's no sea-floor map in that folder"))
        r = self.c.put("/api/maps/sea/file?id=x&name=16/1012_624.tdp&at=0", data=b"x", headers=self.ours)
        self.assertEqual(r.status_code, 400)
        self.assertIn("pick the folder again", r.get_json()["error"])
        with mock.patch.object(tropo_pi, "card_read_only", lambda: True):
            r = self.c.post("/api/maps/sea/start", json={"files": listing(SEA)}, headers=self.ours)
            self.assertIn("read-only", r.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
