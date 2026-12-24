#!/usr/bin/env python3
# map_packs.py - the T-Deck's maps on the Pi: the very files the T-Deck reads from its card, the sea floor (the card's
# maps/sea folder) and the aerial photos (maps/aerial), as the T-Deck's map builder makes them. They're kept in
# /var/lib/tropo-pi/maps/sea and maps/aerial and given to the panel's maps as pictures (tropo_pi.py serves them, map.js
# draws them): the photos as they are, the sea floor in a bare map (bare() below: the land in its tiles is the topo map's,
# and goes out without its contour lines, bush and shading). An update of the Pi leaves them alone.
#
# A pack is a folder: <z>/<cx>_<cy>.tdp, a file for each block of 64 x 64 Web Mercator tiles (cx = x // 64), info.txt:
# what it is and whose it is, and for the sea floor names.txt: its names, which aren't in the tiles but written over
# them by the map itself, sharp at any zoom (one from before that has none, and its names in its tiles); and
# colours.txt: the other colours the same tiles can be shown in, "Dark" (colours() below; one from before that has
# none). A file (cheeseoverdose/tropo-deck, main/tiles.c), little endian:
#
#   0    "TDPK", u16 version (1), u8 zoom, u8 the tiles' format, u32 cx, u32 cy
#   16   8 bytes: the builder's mark of what the block was made from
#   24   u32 the CRC-32 of everything after these 32 bytes, u32 how many tiles
#   32   4096 x (u32 offset, u32 length), by y then x; length 0: no tile there
#   then the tiles. Format 0: a palette (u8 count, RGB565 colours) and the zlib-packed 256 x 256 palette indices.
#   Format 1 (the T-Deck's aerial photos): a JPEG
#
# It comes from a computer's browser, with the T-Deck's card in the computer, a piece at a time, so a dropped Wi-Fi
# costs one piece: start() says which of its files the Pi hasn't got, put() takes them and keeps a file only when its
# CRC is right, finish() drops the files the new map hasn't and writes info.txt, names.txt and colours.txt. A load that was cut short
# carries on when the same folder is picked again. Copying the folder there by hand does as well.

import base64
import json
import math
import os
import re
import secrets
import shutil
import struct
import threading
import time
import zlib

import numpy as np

BLOCK = 64
HDR = 32
INDEX = BLOCK * BLOCK * 8
SIDE = 256
PIECE_MAX = 8 << 20         # the most put() takes at once (the page sends 2 MB)
FILES_MAX = 3000
KEEP_FREE = 300 << 20       # room left on the Pi's card for everything else
NAMES_MAX = 256 << 10       # of names.txt, as on the T-Deck: five hundred names are 35 KB
COLOURS_MAX = 64 << 10
NAME = re.compile(r"^(\d{1,2})/(\d{1,7})_(\d{1,7})\.tdp$")
LOADING = "loading.json"
LAND = (238, 236, 226)      # the bare map's, and what dries at low water: both as Tropo Deck's tools/mappack/sea.py has them
DRIES = 0xE758
LOOK = b"bare 1"            # in the version browsers keep the sea floor's tiles by: another when they come to look another way
# What each kind of pack is called where a load is refused: (none of it in the folder picked, far too many files)
WORDS = {"sea": ("There's no sea-floor map in that folder", "That's more files than a sea-floor map has"),
         "aerial": ("There are no aerial photos in that folder", "That's more files than the aerial photos have")}


def head(b):
    """A block file's first 32 bytes: {z, cx, cy, fmt, crc, tiles}. ValueError when they aren't one's"""
    if len(b) < HDR or b[:4] != b"TDPK":
        raise ValueError("That isn't one of the T-Deck's map files")
    ver, z, fmt, cx, cy = struct.unpack_from("<HBBII", b, 4)
    crc, tiles = struct.unpack_from("<II", b, 24)
    if ver != 1 or fmt not in (0, 1) or z > 22 or tiles > BLOCK * BLOCK:
        raise ValueError("That map file is of a kind this doesn't know: update the Pi")
    return {"z": z, "cx": cx, "cy": cy, "fmt": fmt, "crc": crc, "tiles": tiles}


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def colours(text):
    """colours.txt (write_colours() in Tropo Deck's tools/mappack/sea.py): the other colours a map can be shown in, or None.
    {name; sea: (the topo map's sea colour, what it becomes); land: (what the topo map's paper becomes, and its ink); ink,
    halo, water, closed: the names' colours, as "#rrggbb"; map: {a colour of the tiles' (RGB565): what it becomes (r, g, b)}}"""
    rows = text.split("\n")
    if len(rows) < 3 or rows[0] != "# colours 1" or not rows[1].strip():
        return None

    def rgb(t):
        if not re.match(r"^[0-9a-fA-F]{6}$", t):
            raise ValueError
        return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
    out = {"title": "".join(c for c in rows[1] if c.isprintable()).strip()[:24], "map": {}}
    try:
        for row in rows[2:]:
            f = row.strip().split("\t")
            if f[0] == "c" and len(f) == 3:
                c = int(f[2], 16)
                r, g, b = c >> 11, (c >> 5) & 63, c & 31
                out["map"][int(f[1], 16)] = (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)
            elif f[0] in ("sea", "land", "name") and len(f) == 3:
                out[f[0]] = (rgb(f[1]), rgb(f[2]))
            elif f[0] in ("water", "closed") and len(f) == 2:
                out[f[0]] = "#" + f[1].lower() if rgb(f[1]) else None
    except (ValueError, IndexError):
        return None
    if not all(k in out for k in ("sea", "land", "name", "water", "closed")) or not out["map"]:
        return None
    out["ink"], out["halo"] = ("#%02x%02x%02x" % c for c in out.pop("name"))
    return out


def _full(codes):
    """RGB565 colours in full, as a screen shows them: an array of (r, g, b)"""
    c = np.asarray(codes, dtype=np.int32)
    r, g, b = c >> 11, c >> 5 & 63, c & 31
    return np.stack([r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2], axis=-1)


def _packed(rgb):
    """And back: what a screen of the T-Deck's makes of a colour. A tile is made in these from start to end, so its land
    and the pack's own plain land come out one colour, and the very one that the T-Deck shows"""
    rgb = np.asarray(rgb, dtype=np.int32)
    return rgb[..., 0] >> 3 << 11 | rgb[..., 1] >> 2 << 5 | rgb[..., 2] >> 3


def _beside(m):
    """The pixels beside one that is in the mask: left, right, over or under it"""
    out = np.zeros_like(m)
    out[1:] |= m[:-1]
    out[:-1] |= m[1:]
    out[:, 1:] |= m[:, :-1]
    out[:, :-1] |= m[:, 1:]
    return out


def bare(codes, px, other=None, dark=False):
    """A tile of the sea floor's without the topo: its list of colours (RGB565) and px, the 256 x 256 numbers in that, to
    256 x 256 colours. other (colours()) says which of them are the sea floor's own: they stay, or with dark become what it
    says. The rest is LINZ's, printed in a few inks (github.com/linz/topographic-qgis), and that tells what is what: orange
    is the contour lines and the roads' filling, green what grows, grey the shading and the towns. They go, and the land is
    one colour. Black stays (names, the roads' edges, tracks, buildings), so do blue (the coast, rivers, lakes) and the
    highways' red. The soft edge of a black line is as grey as the shading is: it stays where there is black beside it.
    Where a tile has little black its colours may have none: a road's edge is a dark brown then, darker than a contour line
    is in the deepest shade (on LINZ's own maps none is under 165), and it stays as a grey line.
    A map from before colours.txt has no list of its own colours. They are blue, navy and red, which stay, but for what
    dries at low water: that has the colour of the bush, and goes with it. (The T-Deck's main/tiles.c does the same)"""
    codes = np.asarray(codes, dtype=np.int32)
    rgb = _full(codes)
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    bright = rgb.max(axis=1)
    own = np.isin(codes, list(other["map"])) if other else np.zeros(len(codes), dtype=bool)
    goes = ~own & ~((b >= r + 12) & (b >= g - 30)) & ~((r - b >= 110) & (2 * (g - b) < r - b))
    paper, ink = np.array(other["land"] if dark else (LAND, (0, 0, 0)))

    def land(top):          # as dark as a colour this bright is under `top`; at 40 it is ink
        k = np.where(bright >= top, 32, np.maximum(0, (bright - 40) * 32 // (top - 40)))[:, None]
        return _packed(ink + np.trunc((paper - ink) * k / 32))

    stays = _packed([recolour(tuple(int(w) for w in v), int(c), other) for v, c in zip(rgb, codes)]) if dark else codes
    black = goes & (bright <= 80)
    out = np.where(goes, land(np.where(r - b >= 50, 165, 140)), stays)[px]
    by_ink = goes[px] & (black[px] | _beside(black[px]))
    out[by_ink] = land(200)[px[by_ink]]
    dries = own & (codes == DRIES)
    if dries.any():         # no land meets it, the coast is between: what does is the soft edge of a line
        out[goes[px] & (out == _packed(paper)) & _beside(dries[px])] = stays[dries][0]
    return out


def for_page(other):
    """What the panel's map wants of the other colours (colours()): the title and the names' colours, and the land and the
    sea it has round the tiles, as they have them"""
    out = {k: other[k] for k in ("title", "ink", "halo", "water", "closed")}
    for k, c in (("land", other["land"][0]), ("sea", other["sea"][1])):
        out[k] = "#%02x%02x%02x" % tuple(int(v) for v in _full(_packed(c)))
    return out


def png(data, other=None, dark=False):
    """A palette tile, the sea floor's, as a PNG: the same pixels, but for the topo on the land (bare()); in the map's own
    colours or, dark, in its others. other: colours(). ValueError for a damaged one"""
    n = (data[0] or 256) if data else 0
    if not n or len(data) < 1 + 2 * n:
        raise ValueError("A damaged tile")
    try:
        px = zlib.decompressobj().decompress(data[1 + 2 * n:], SIDE * SIDE)
    except zlib.error:
        raise ValueError("A damaged tile")
    if len(px) != SIDE * SIDE:
        raise ValueError("A damaged tile")
    px = np.frombuffer(px, np.uint8).reshape(SIDE, SIDE)
    codes = list(struct.unpack_from("<%dH" % n, data, 1))
    codes += codes[:1] * (256 - n)              # (a number past the end of the list: the first, as on the T-Deck)
    out = bare(codes, px, other, dark and other is not None)
    used = np.zeros(1 << 16, dtype=bool)
    used[out] = True
    pal = _full(np.flatnonzero(used)).astype(np.uint8)
    kind, side = 3, SIDE
    if len(pal) <= 256:
        px = (np.cumsum(used) - 1)[out].astype(np.uint8)
    else:                                       # (not one of the builder's: they have few enough of LINZ's colours)
        kind, side, px = 2, 3 * SIDE, _full(out).astype(np.uint8).reshape(SIDE, 3 * SIDE)
    rows = np.zeros((SIDE, 1 + side), dtype=np.uint8)
    rows[:, 1:] = px                            # each row unfiltered
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", SIDE, SIDE, 8, kind, 0, 0, 0)) +
            (_chunk(b"PLTE", pal.tobytes()) if kind == 3 else b"") +
            _chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + _chunk(b"IEND", b""))


def recolour(rgb, c, other):
    """A tile's colour in the other colours: one of the sea floor's own as the list has it; the topo map's sea as its sea;
    and the rest of the topo map by how dark it is, from its paper to its ink (the T-Deck's main/tiles.c does the same)"""
    to = other["map"].get(c)
    if to is not None:
        return to
    sea, becomes = other["sea"]
    if max(abs(a - b) for a, b in zip(rgb, sea)) <= 14:
        return becomes
    dark = 255 - ((77 * rgb[0] + 150 * rgb[1] + 29 * rgb[2]) >> 8)
    paper, ink = other["land"]
    return tuple(a + (b - a) * dark // 255 for a, b in zip(paper, ink))


def _lon(x, z):
    return x / (1 << z) * 360.0 - 180.0


def _lat(y, z):
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / (1 << z)))))


def _mb(n):
    return "%d MB" % math.ceil(n / 1e6)


class Pack:
    """One map pack's folder: the sea floor's, or the aerial photos' (kind: "sea" or "aerial")"""

    def __init__(self, folder, kind="sea"):
        self.folder = folder
        self.none, self.many = WORDS[kind]
        self.look = LOOK if kind == "sea" else b""
        self.lock = threading.RLock()       # one hand at a time on the files (tiles are read without it)
        self._known = (None, None)          # the files as they were, and what they came to
        self._looked = None                 # when they were last looked at

    def _files(self):
        """Every block here: {name: (path, size, when it was written)}"""
        out = {}
        try:
            zooms = [d for d in os.scandir(self.folder) if d.is_dir() and d.name.isdigit()]
        except OSError:
            return out
        for d in zooms:
            for f in os.scandir(d.path):
                name = d.name + "/" + f.name
                if NAME.match(name) and f.is_file():
                    st = f.stat()
                    out[name] = (f.path, st.st_size, st.st_mtime_ns)
        return out

    def _read(self, now=True):
        """What the files come to: {files, bytes, tiles, zmin, zmax, box, v, have}; None with none. Worked out again
        only when they change; now=False: as they were up to 2 s ago will do (a map asks for its tiles by the dozen)"""
        if not now and self._looked is not None and time.monotonic() - self._looked < 2:
            return self._known[1]
        self._looked = time.monotonic()
        files = self._files()
        mark = tuple(sorted((n, s, t) for n, (_, s, t) in files.items()))
        for extra in ("names.txt", "colours.txt"):
            try:
                st = os.stat(self._path(extra))
                mark += ((extra, st.st_size, st.st_mtime_ns),)
            except OSError:
                pass
        with self.lock:
            if self._known[0] == mark:
                return self._known[1]
        have, spans, tiles, crc = {}, {}, 0, 0
        for name, (path, _, _) in sorted(files.items()):
            try:
                with open(path, "rb") as f:
                    b = f.read(HDR + INDEX)
                h = head(b)
            except (OSError, ValueError):
                continue
            z, cx, cy = (int(v) for v in NAME.match(name).groups())
            if len(b) != HDR + INDEX or (h["z"], h["cx"], h["cy"]) != (z, cx, cy):
                continue
            here = np.frombuffer(b, "<u4", offset=HDR)[1::2] != 0
            if not here.any():
                continue
            at = np.flatnonzero(here)
            xs, ys = cx * BLOCK + at % BLOCK, cy * BLOCK + at // BLOCK
            s = spans.get(z, (1 << 30, 1 << 30, -1, -1))
            spans[z] = (min(s[0], int(xs.min())), min(s[1], int(ys.min())), max(s[2], int(xs.max())),
                        max(s[3], int(ys.max())))
            have["%d/%d_%d" % (z, cx, cy)] = base64.b64encode(np.packbits(here, bitorder="little").tobytes()).decode()
            tiles += len(at)
            crc = zlib.crc32(b[:HDR] + name.encode(), crc)
        out = None
        if have:
            z = max(spans)
            x0, y0, x1, y1 = spans[z]
            names = self.names()
            other = self.colours()
            out = {"dark": for_page(other) if other else None,
                   "files": len(have), "bytes": sum(s for _, s, _ in files.values()), "tiles": tiles,
                   "names": names.count(b"\n") - 1 if names else 0,
                   "zmin": min(spans), "zmax": z, "have": have,
                   "v": "%08x" % zlib.crc32(self.look + names + self._colours_raw(), crc),
                   "box": [_lon(x0, z), _lat(y1 + 1, z), _lon(x1 + 1, z), _lat(y0, z)]}
        with self.lock:
            self._known = (mark, out)
        return out

    def lines(self):
        """info.txt's lines for people: what it is, how far it goes, whose depths, the areas closed to fishing"""
        try:
            with open(os.path.join(self.folder, "info.txt"), encoding="utf-8", errors="replace") as f:
                text = f.read(4000)
        except OSError:
            return []
        rows = ["".join(c for c in line if c.isprintable()).strip() for line in text.split("\n")]
        return [t for t in rows if t and not t.startswith(("zoom ", "map builder "))][:12]

    def names(self):
        """names.txt as it is, for the page's map (map.js reads it): b"" where there is none, or one of another kind"""
        try:
            with open(self._path("names.txt"), "rb") as f:
                b = f.read(NAMES_MAX)
        except OSError:
            return b""
        return b[:b.rfind(b"\n") + 1] if b.startswith(b"# names 1\n") else b""

    def _colours_raw(self):
        try:
            with open(self._path("colours.txt"), "rb") as f:
                return f.read(COLOURS_MAX)
        except OSError:
            return b""

    def colours(self):
        """colours.txt, read (colours()); None where there is none, or one of another kind. Kept until the file changes"""
        raw = self._colours_raw()
        if getattr(self, "_other", (None, None))[0] != raw:
            self._other = (raw, colours(raw.decode("utf-8", "replace")) if raw else None)
        return self._other[1]

    def _loading(self):
        try:
            with open(os.path.join(self.folder, LOADING)) as f:
                j = json.load(f)
            return j if isinstance(j, dict) and isinstance(j.get("files"), dict) else None
        except (OSError, ValueError):
            return None

    def info(self):
        """For the panel: what is here, less the list of tiles (have()); None with nothing here. unfinished: a load
        that was started and hasn't ended, {files, here}"""
        got, plan = self._read(), self._loading()
        if not got and not plan:
            return None
        out = {k: v for k, v in (got or {}).items() if k != "have"}
        out["lines"] = self.lines() if got else []
        if plan:
            out["unfinished"] = {"files": len(plan["files"]), "here": len(plan["files"]) - len(self._wanting(plan))}
        return out

    def have(self):
        """Which tiles there are: {"z/cx_cy": 512 bytes, a bit for each of the block's tiles by y then x (the lowest
        first), in base64}"""
        got = self._read()
        return got["have"] if got else {}

    def version(self):
        got = self._read(now=False)
        return got["v"] if got else None

    def tile(self, z, x, y, dark=False):
        """A tile as a picture: (its type, its bytes), or None where there isn't one. dark: in the map's other colours, if it
        has any"""
        if not (0 <= z <= 22 and 0 <= x < 1 << z and 0 <= y < 1 << z):
            return None
        try:
            with open(os.path.join(self.folder, str(z), "%d_%d.tdp" % (x // BLOCK, y // BLOCK)), "rb") as f:
                fmt = head(f.read(HDR))["fmt"]
                f.seek(HDR + ((y % BLOCK) * BLOCK + x % BLOCK) * 8)
                at, n = struct.unpack("<II", f.read(8))
                if not n or n > 4 << 20:
                    return None
                f.seek(at)
                data = f.read(n)
            if len(data) != n:
                return None
            return ("image/jpeg", data) if fmt == 1 else ("image/png", png(data, self.colours(), dark))
        except (OSError, ValueError, struct.error):
            return None

    # --- Loading one ---
    def _path(self, name):
        return os.path.join(self.folder, *name.split("/"))

    def _same(self, name, size, first):
        """The Pi has this file already: as long, and the same first 32 bytes (the CRC of the rest is among them)"""
        try:
            path = self._path(name)
            if os.path.getsize(path) != size:
                return False
            with open(path, "rb") as f:
                return f.read(HDR).hex() == first
        except OSError:
            return False

    def _wanting(self, plan):
        return [n for n, (size, first) in plan["files"].items() if not self._same(n, size, first)]

    def start(self, files):
        """A map about to come: files, [{name ("16/1010_622.tdp"), size, head (its first 32 bytes in hex)}, ...].
        -> {id (put()'s and finish()'s), send: [the names the Pi hasn't got], bytes: how much that is}"""
        if not isinstance(files, list) or not files:
            raise ValueError(self.none)
        if len(files) > FILES_MAX:
            raise ValueError(self.many)
        plan = {}
        for f in files:
            name, size, first = str(f.get("name")), f.get("size"), str(f.get("head")).lower()
            m = NAME.match(name)
            if not m or not isinstance(size, int) or isinstance(size, bool) or not re.match(r"^[0-9a-f]{64}$", first):
                raise ValueError("That isn't one of the T-Deck's map files: %s" % name[:60])
            h = head(bytes.fromhex(first))
            if [h["z"], h["cx"], h["cy"]] != [int(v) for v in m.groups()] or size < HDR + INDEX:
                raise ValueError("%s isn't the map file its name says" % name)
            plan[name] = [size, first]
        with self.lock:
            j = {"id": secrets.token_hex(8), "files": plan}
            send = self._wanting(j)
            need = sum(plan[n][0] for n in send)
            os.makedirs(self.folder, exist_ok=True)
            room = shutil.disk_usage(self.folder).free - KEEP_FREE
            if need > room:
                raise ValueError("Not enough room on the Pi: the map needs %s, and there's %s to spare"
                                 % (_mb(need), _mb(max(0, room))))
            for path in self._parts():
                os.remove(path)
            self._write(LOADING, json.dumps(j))
        return {"id": j["id"], "send": send, "bytes": need}

    def _parts(self):
        out = []
        for d, _, names in os.walk(self.folder):
            out += [os.path.join(d, n) for n in names if n.endswith(".part")]
        return out

    def _write(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path + ".part", "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + ".part", path)

    def _plan(self, load):
        plan = self._loading()
        if not plan or plan.get("id") != load:
            raise ValueError("Another load has started since, or this one is over: pick the folder again")
        return plan

    def put(self, load, name, at, data):
        """The next piece of a file, from byte at. -> {at: how much of it is here now, done}. A piece from anywhere
        but the end of what's here is left out, and the answer says where to go on from: so one whose answer was lost
        does no harm when it's sent again"""
        with self.lock:
            plan = self._plan(load)
            if name not in plan["files"]:
                raise ValueError("That file isn't in the map being loaded")
            size, first = plan["files"][name]
            path = self._path(name)
            part = path + ".part"
            if self._same(name, size, first):
                return {"at": size, "done": True}
            here = os.path.getsize(part) if os.path.exists(part) else 0
            if at != here:
                return {"at": here, "done": False}
            if not data or len(data) > PIECE_MAX or here + len(data) > size:
                raise ValueError("That piece doesn't fit its file")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(part, "ab") as f:
                f.write(data)
                here += len(data)
                if here == size:
                    f.flush()
                    os.fsync(f.fileno())
            if here < size:
                return {"at": here, "done": False}
            if not self._whole(part, first):
                os.remove(part)
                raise ValueError("%s came damaged: try again. If it does it again, build the map again" % name)
            os.replace(part, path)
            return {"at": size, "done": True}

    @staticmethod
    def _whole(path, first):
        """The file is what its header says: its CRC, and every tile inside it"""
        with open(path, "rb") as f:
            b = f.read(HDR)
            if b.hex() != first:
                return False
            index = f.read(INDEX)
            crc = zlib.crc32(index)
            while True:
                more = f.read(1 << 20)
                if not more:
                    break
                crc = zlib.crc32(more, crc)
            end = f.tell()
        if crc != head(b)["crc"] or len(index) != INDEX:
            return False
        t = np.frombuffer(index, "<u4").astype(np.int64)
        at, n = t[::2], t[1::2]
        return bool(((n == 0) | ((at >= HDR + INDEX) & (at + n <= end))).all())

    def finish(self, load, info="", names="", other=""):
        """Every file has come: the old map's others go, and info.txt, names.txt and colours.txt are the new one's. -> info()"""
        with self.lock:
            plan = self._plan(load)
            missing = self._wanting(plan)
            if missing:
                raise ValueError("%d of the map's %d files haven't come yet" % (len(missing), len(plan["files"])))
            for name, (path, _, _) in self._files().items():
                if name not in plan["files"]:
                    os.remove(path)
            for path in self._parts():
                os.remove(path)
            for d in os.listdir(self.folder):
                if d.isdigit() and not os.listdir(os.path.join(self.folder, d)):
                    os.rmdir(os.path.join(self.folder, d))
            self._write("info.txt", str(info or "")[:4000])
            for name, text, most in (("names.txt", names, NAMES_MAX), ("colours.txt", other, COLOURS_MAX)):
                if text:
                    self._write(name, str(text)[:most])
                elif os.path.exists(self._path(name)):
                    os.remove(self._path(name))
            os.remove(os.path.join(self.folder, LOADING))
        return self.info()

    def remove(self):
        with self.lock:
            shutil.rmtree(self.folder, ignore_errors=True)
            if os.path.exists(self.folder):
                raise ValueError("The Pi couldn't remove it: is its card read-only?")
