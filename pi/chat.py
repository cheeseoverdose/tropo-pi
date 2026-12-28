# chat.py - Tropo Chat: one board of short messages that every Tropo device on the same Wi-Fi has a copy of (a Pi, a tablet,
# a T-Display P4, a T-Deck, a T-Beam), each with the name of who wrote it. No radio is needed for it, no internet and no
# computer in the middle: a message goes to all of them at once, and one that was off, or somewhere else, gets what it
# missed from any of the others once it is back.
#
# How: small UDP packets to everybody on the network (port 48767; the LilyGO radios' firmware has the same in main/chat.c).
# Every 20 s each says that it is there, with a digest of the messages it has. One whose own digest is another sends that
# one its list, and gets what it hasn't got, and what the other lacks is asked for: so all of them come to have the same,
# whatever was lost on the way. A Pi on two networks at once (its hotspot, and the house's Wi-Fi) is on both, and so
# passes on from one to the other. Little endian, all of it:
#
#   every packet      "TCh1", what it is (1 byte), what sends it (KINDS, 1), a number it made up when it started (6)
#   1 HELLO           how many messages it has (1), 1 when its clock is right (1), the time (4; 0: it doesn't know), the
#                     digest (8), its name (a byte: how long, and that in UTF-8)
#   2 HAVE            how many (1), and of each its number (8) and its flags (1)
#   3 WANT            how many (1), and of each its number (8)
#   4 POST            the message's number (8), flags (1), what it was written on (1), when (4), who (as a name), on which
#                     device (the same), and the text (2 bytes: how long, and that in UTF-8); then its photo: how many
#                     bytes (4; 0, or nothing more: none), how wide and how high (2 each), its CRC-32 (4)
#
# The board is the KEEP newest, by when they were written and then by number, on every device alike: only so do the
# digests agree. A message that was taken down stays in it without its text, so that it goes everywhere it has been.
#
# A photo is a JPEG (a plain one, not progressive) of PHOTO_MAX bytes at most, and is fetched by who has its message: over
# TCP, the same port, from who sent it that, or else from any of the others. Asked: "TCh1", 5 and the message's number (8);
# back come how many bytes there are (4; 0: it isn't here), and those.

import fcntl
import io
import json
import os
import random
import secrets
import select
import socket
import struct
import threading
import time
import unicodedata
import zlib

PORT = 48767
KEEP = 100
NAME_MAX, TEXT_MAX = 24, 480            # bytes of UTF-8
PHOTO_MAX, PHOTO_SIDE = 256 * 1024, 1280        # a photo's bytes, and the dots on its longer side
HELLO_S = 20.0
HERE_S = 65.0                           # heard so lately: it is on this network now
SYNC_S = 2.0                            # one device is sent the list this often at most
PACE_S = 0.012                          # between the packets of a longer answer: a small radio has little room for them
AGAIN = (0.0, 0.35, 1.1)                # a new message goes out this often: a packet to everybody isn't acknowledged
DAY = 86400
MAGIC = b"TCh1"
HELLO, HAVE, WANT, POST, PHOTO = 1, 2, 3, 4, 5
OTHER, PI, TABLET, P4, TDECK, TBEAM = range(6)
KINDS = ("Tropo device", "Pi", "tablet", "T-Display P4", "T-Deck", "T-Beam")
GONE, GUESS = 1, 2                      # a message's flags: it was taken down; when it was written is a guess


def clean(text, most, lines=False):
    """Text as it may be shown anywhere: no control characters, nothing at its ends, at most so many bytes, whole characters"""
    out = []
    for c in str(text).replace("\r\n", "\n").replace("\r", "\n"):
        if c == "\n" and lines:
            out.append(c)
        elif c in "\n\t":
            out.append(" ")
        elif unicodedata.category(c) not in ("Cc", "Cs", "Co", "Cn"):
            out.append(c)
    data = "".join(out).strip().encode()
    while len(data) > most:             # never half a character, nor an accent or a skin tone without what it is on
        cut = data[:most].decode("utf-8", "ignore")
        while cut and (unicodedata.combining(cut[-1]) or cut[-1] in "\u200d\ufe0f"):
            cut = cut[:-1]
        data = cut.strip().encode()
    return data.decode()


def shrink(photo):
    """A photo (bytes, or a file) as it goes on the board: (the JPEG, how wide, how high). Upright, small enough, and without
    what a camera writes into its own, such as where it was taken. ValueError when it isn't one"""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(photo) if isinstance(photo, bytes) else photo)
        im.draft("RGB", (PHOTO_SIDE, PHOTO_SIDE))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        raise ValueError("That isn't a photo the Pi can read. On the iPhone: Settings > Camera > Formats > Most Compatible")
    for side, quality in ((PHOTO_SIDE, 84), (PHOTO_SIDE, 74), (PHOTO_SIDE, 62), (1024, 62), (800, 60), (640, 50)):
        im.thumbnail((side, side))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=quality)
        if b.tell() <= PHOTO_MAX:
            break
    return b.getvalue(), im.width, im.height


def fnv(data):
    h = 0xcbf29ce484222325
    for b in data:
        h = (h ^ b) * 0x100000001b3 & 0xffffffffffffffff
    return h


def broadcasts():
    """Where a packet for everybody goes: each network's own address for that, from what the system says of them"""
    out = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            q = struct.pack("256s", name.encode()[:15])
            try:
                flags = struct.unpack("H", fcntl.ioctl(s.fileno(), 0x8913, q)[16:18])[0]                # SIOCGIFFLAGS
                if flags & 0x1 and flags & 0x2 and not flags & 0x8:         # up, has one, isn't the loopback
                    out.add(socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8919, q)[20:24]))                # SIOCGIFBRDADDR
            except OSError:
                pass                    # it has no address now
    return sorted(out - {"0.0.0.0"})


class Board:
    """The messages, the KEEP newest: {number: {"id", "t", "flags", "kind", "who", "on", "text", "mine", "photo"}}, the last
    either None or [bytes, wide, high, CRC-32]. The photos are files beside it, by the messages' numbers"""

    def __init__(self, path):
        self.path, self.posts, self.name, self.seen = path, {}, "", [0, 0]
        try:
            with open(path) as f:
                j = json.load(f)
            self.posts = {int(p["id"], 16): dict({"photo": None}, **dict(p, id=int(p["id"], 16))) for p in j["posts"]}
            self.name, self.seen = str(j.get("name", "")), [int(j["seen"][0]), int(j["seen"][1], 16)]
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass                        # none yet, or one that was cut off: the others have them all

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        j = {"name": self.name, "seen": [self.seen[0], "%016x" % self.seen[1]],
             "posts": [dict(p, id="%016x" % p["id"]) for p in self.all()]}
        with open(self.path + ".part", "w") as f:
            json.dump(j, f)
        os.replace(self.path + ".part", self.path)
        try:                            # the photos of messages that have gone go too
            for n in os.listdir(self.photos):
                p = self.posts.get(int(n[:16], 16))
                if not p or p["flags"] & GONE:
                    os.remove(os.path.join(self.photos, n))
        except (OSError, ValueError):
            pass

    @property
    def photos(self):
        return os.path.join(os.path.dirname(self.path), "photos")

    def photo(self, pid, small=False):
        """Where a message's photo is, or would be"""
        return os.path.join(self.photos, "%016x%s.jpg" % (pid, "_t" if small else ""))

    def put(self, pid, data):
        os.makedirs(self.photos, exist_ok=True)
        path = self.photo(pid)
        part = "%s.%s" % (path, secrets.token_hex(4))
        with open(part, "wb") as f:
            f.write(data)
        os.replace(part, path)

    def all(self):
        """Oldest first, those taken down too"""
        return sorted(self.posts.values(), key=lambda p: (p["t"], p["id"]))

    def digest(self):
        d = 0
        for i, p in self.posts.items():
            d ^= fnv(struct.pack("<QB", i, p["flags"] & GONE))
        return d

    def add(self, p):
        """One that came, or was written here. True when the board is another for it"""
        was = self.posts.get(p["id"])
        if was is not None:
            if was["flags"] & GONE or not p["flags"] & GONE:
                return False
            was.update(flags=was["flags"] | GONE, text="", photo=None)
            return True
        if len(self.posts) >= KEEP:
            last = self.all()[len(self.posts) - KEEP]
            if (p["t"], p["id"]) < (last["t"], last["id"]):
                return False
            for old in self.all()[:len(self.posts) - KEEP + 1]:
                del self.posts[old["id"]]
        self.posts[p["id"]] = p
        return True


class Chat:
    """Tropo Chat on this device. kind: KINDS; device: what this one is called (asked each time); ways: broadcasts, or the
    addresses a packet for everybody goes to; sure: whether this device's clock is right"""

    def __init__(self, folder, kind=PI, device=lambda: "", ways=broadcasts, port=PORT, at="", sure=lambda: True, log=None):
        self.board = Board(os.path.join(folder, "chat.json"))
        self.kind, self.device, self.ways, self.port, self.at, self.sure = kind, device, ways, port, at, sure
        self.log = log or (lambda *a: None)
        self.lock = threading.RLock()
        self.me = secrets.token_bytes(6)
        self.rev = 1                            # another whenever something of it is
        self.why = None                         # what keeps it off the network, in words
        self.here = {}                          # who was heard: {address: {"kind", "name", "t", "me", "sent"}}
        self.off = None                         # how far a clock that is right is ahead of this one, once one was heard
        self._sock = None
        self._out = []                          # what goes out, and when: [time, packet, address or None for everybody]
        self._hello = 0.0
        self._save = None                       # the board is written down then
        self._end = False
        self._wake = os.pipe()
        self._from = {}                         # which address a message came from: it has its photo, or had it first
        self._photo = threading.Event()         # one may be missing
        self._giving = threading.Semaphore(4)   # so many are given out at once

    # --- The time -------------------------------------------------------------------------------------------------------

    def now(self):
        """(the time, whether it is right): this device's own clock, else that of one that says its own is"""
        if self.sure():
            return time.time(), True
        if self.off is not None:
            return time.time() + self.off, True
        return time.time(), False

    # --- What is done here ----------------------------------------------------------------------------------------------

    def post(self, text, who=None, photo=None):
        """A message put on the board, for everybody, by who (as last time when it isn't said), with a photo (bytes, or a file)
        or without. ValueError when there is nothing in it"""
        text = clean(text, TEXT_MAX, lines=True)
        if not text and photo is None:
            raise ValueError("There is nothing in that message")
        pid = secrets.randbits(64)
        if photo is not None:
            data, w, h = shrink(photo)
            photo = [len(data), w, h, zlib.crc32(data)]
        with self.lock:
            if photo is not None:               # (in the same breath as its message: when the board is written down, a photo
                self.board.put(pid, data)       # that is no message's goes)
            if who is not None:
                self.name_is(who)
            now, sure = self.now()
            newest = max([p["t"] for p in self.board.posts.values() if p["t"] < now + DAY] or [0])
            t = max(int(now), newest + 1)       # under all that is there, whatever this device's clock says
            p = {"id": pid, "t": t, "flags": 0 if sure else GUESS, "kind": self.kind, "who": self.board.name,
                 "on": clean(self.device(), NAME_MAX), "text": text, "mine": True, "photo": photo}
            self.board.add(p)
            self._changed()
            for s in AGAIN:
                self._later(s, self._post(p), None)
        self._poke()
        return "%016x" % p["id"]

    def down(self, pid):
        """One that was written here taken down again, everywhere"""
        with self.lock:
            p = self.board.posts.get(int(pid, 16)) if len(str(pid)) == 16 else None
            if p is None or p["flags"] & GONE:
                raise ValueError("That message isn't there any more")
            if not p.get("mine"):
                raise ValueError("Only the device it was written on can take a message down")
            p.update(flags=p["flags"] | GONE, text="", photo=None)
            self._changed()
            for s in AGAIN:
                self._later(s, self._post(p), None)
        self._poke()

    def name_is(self, name):
        name = clean(name, NAME_MAX)
        with self.lock:
            if name != self.board.name:
                self.board.name = name
                self._changed(hello=False)
        return name

    def read(self):
        """All there is now has been seen here"""
        with self.lock:
            p = self._shown()
            top = [p[-1]["t"], p[-1]["id"]] if p else [0, 0]
            if top > self.board.seen:
                self.board.seen = top
                self._changed(hello=False)

    def look(self):
        """Somebody opens the board: the others are asked now what this one has missed, not at the next turn"""
        with self.lock:
            self._hello = 0.0
        self._poke()

    def _shown(self):
        return [p for p in self.board.all() if not p["flags"] & GONE]

    def unread(self):
        with self.lock:
            return sum(1 for p in self._shown() if [p["t"], p["id"]] > self.board.seen and not p.get("mine"))

    def newest(self):
        """The newest that hasn't been seen here and that somebody else wrote, or None"""
        with self.lock:
            for p in reversed(self._shown()):
                if [p["t"], p["id"]] <= self.board.seen:
                    return None
                if not p.get("mine"):
                    return self._say(p)
        return None

    def _say(self, p):
        return {"id": "%016x" % p["id"], "t": None if p["flags"] & GUESS else p["t"], "who": p["who"], "on": p["on"],
                "what": KINDS[p["kind"]] if p["kind"] < len(KINDS) else KINDS[0], "text": p["text"], "mine": bool(p.get("mine")),
                "photo": {"w": p["photo"][1], "h": p["photo"][2], "here": os.path.exists(self.board.photo(p["id"]))} if p["photo"] else None}

    def state(self, rev=None):
        """All of it for a page, oldest message first; with rev the one it has already: only who is there"""
        with self.lock:
            now = time.monotonic()
            here = sorted(({"what": KINDS[h["kind"]] if h["kind"] < len(KINDS) else KINDS[0], "name": h["name"], "same": h["same"]}
                           for h in self.here.values() if now - h["t"] < HERE_S), key=lambda h: (h["what"], h["name"]))
            out = {"rev": self.rev, "name": self.board.name, "here": here, "why": self.why, "unread": self.unread(),
                   "this": {"what": KINDS[self.kind], "name": self.device()}, "most": TEXT_MAX}
            if rev != self.rev:
                out["posts"] = [self._say(p) for p in self._shown()]
            return out

    # --- The network ----------------------------------------------------------------------------------------------------

    def _changed(self, hello=True):
        self.rev += 1
        self._save = self._save or time.monotonic() + 0.5
        if hello:                               # soon, not all of them at once
            self._hello = min(self._hello, time.monotonic() + 1.5 + 2 * random.random())

    def _poke(self):
        try:
            os.write(self._wake[1], b"x")
        except OSError:
            pass

    def _later(self, s, packet, to):
        self._out.append([time.monotonic() + s, packet, to])

    def _head(self, what):
        return MAGIC + bytes([what, self.kind]) + self.me

    def _hi(self):
        now, sure = self.now()
        name = clean(self.device(), NAME_MAX).encode()
        return self._head(HELLO) + struct.pack("<BBIQB", len(self.board.posts), sure, int(now) if sure else 0, self.board.digest(), len(name)) + name

    def _post(self, p):
        who, on, text = p["who"].encode(), p["on"].encode(), p["text"].encode()
        return self._head(POST) + struct.pack("<QBBIB", p["id"], p["flags"], p["kind"], p["t"], len(who)) + who + bytes([len(on)]) + on + \
            struct.pack("<H", len(text)) + text + struct.pack("<IHHI", *(p.get("photo") or (0, 0, 0, 0)))

    def _have(self):
        a = self.board.all()
        return self._head(HAVE) + bytes([len(a)]) + b"".join(struct.pack("<QB", p["id"], p["flags"] & GONE) for p in a)

    @staticmethod
    def _parse(d):
        """A POST's message: struct.error, IndexError or ValueError when it isn't one"""
        pid, flags, kind, t, n = struct.unpack_from("<QBBIB", d, 12)
        at = 27
        who, at = d[at:at + n], at + n
        n, at = d[at], at + 1
        on, at = d[at:at + n], at + n
        n, = struct.unpack_from("<H", d, at)
        text, at = d[at + 2:at + 2 + n], at + 2 + n
        if len(text) != n:
            raise ValueError("cut off")
        photo = struct.unpack_from("<IHHI", d, at) if len(d) >= at + 12 else (0, 0, 0, 0)
        return {"id": pid, "t": t, "flags": flags & (GONE | GUESS), "kind": kind, "who": clean(who.decode("utf-8", "replace"), NAME_MAX),
                "on": clean(on.decode("utf-8", "replace"), NAME_MAX),
                "text": "" if flags & GONE else clean(text.decode("utf-8", "replace"), TEXT_MAX, lines=True), "mine": False,
                "photo": list(photo) if 0 < photo[0] <= PHOTO_MAX and photo[1] and photo[2] and not flags & GONE else None}

    def heard(self, d, frm):
        """A packet that came, from that address"""
        if len(d) < 12 or d[:4] != MAGIC or d[6:12] == self.me:
            return
        what, now = d[4], time.monotonic()
        with self.lock:
            h = self.here.get(frm)
            if h is None:
                if len(self.here) > 200:
                    self.here = {a: x for a, x in self.here.items() if now - x["t"] < HERE_S}
                h = self.here[frm] = {"kind": d[5], "name": "", "t": -HERE_S, "sent": -9.0, "same": False}
                self._photo.set()               # (it may have a photo that nobody else had)
            if now - h["t"] >= HERE_S:          # it has just come: it is to know soon that this one is here, and what the time is
                self._hello = min(self._hello, now + 0.3 + 1.2 * random.random())
            h["t"], h["kind"] = now, d[5]
            if what == HELLO:
                n, sure, t, digest, ln = struct.unpack_from("<BBIQB", d, 12)
                h["name"] = clean(d[27:27 + ln].decode("utf-8", "replace"), NAME_MAX)
                h["same"] = digest == self.board.digest()
                if sure and t > 1.7e9 and not self.sure():
                    self.off = t - time.time()
                if not h["same"] and now - h["sent"] > SYNC_S:
                    h["sent"] = now
                    self._later(0.3 * random.random(), self._have(), frm)
            elif what == HAVE:
                n = d[12]
                theirs = dict(struct.unpack_from("<QB", d, 13 + 9 * k) for k in range(n))
                give = [p for p in self.board.all() if p["id"] not in theirs or p["flags"] & GONE and not theirs[p["id"]] & GONE]
                want = [i for i, f in theirs.items() if i not in self.board.posts or f & GONE and not self.board.posts[i]["flags"] & GONE]
                if want:
                    self._later(0, self._head(WANT) + bytes([len(want)]) + b"".join(struct.pack("<Q", i) for i in want), frm)
                for k, p in enumerate(give):
                    self._later(PACE_S * (k + 1), self._post(p), frm)
            elif what == WANT:
                n = d[12]
                for k in range(n):
                    p = self.board.posts.get(struct.unpack_from("<Q", d, 13 + 8 * k)[0])
                    if p is not None:
                        self._later(PACE_S * k, self._post(p), frm)
            elif what == POST:
                p = self._parse(d)
                t, sure = self.now()
                # (one from a clock that is days ahead would stand under all that is written after it)
                if (p["text"] or p["photo"] or p["flags"] & GONE) and not (sure and p["t"] > t + DAY) and self.board.add(p):
                    if p["photo"]:
                        self._from[p["id"]] = frm[0]
                        self._photo.set()
                    self._changed()

    def _send(self, packet, to):
        for a in [to] if to else [(w, self.port) for w in self.ways()]:
            try:
                self._sock.sendto(packet, a)
            except OSError:
                pass                            # that network has just gone: what is lost now is made up for later

    # --- Photos ---------------------------------------------------------------------------------------------------------

    def photo(self, pid, small=False):
        """A message's photo, or a small one of it for the list: ValueError when it isn't here"""
        try:
            n = int(str(pid), 16) if len(str(pid)) == 16 else -1
            if not (self.board.posts.get(n) or {}).get("photo"):
                raise ValueError("no such message")
            path = self.board.photo(n, small)
            if small and not os.path.exists(path):
                from PIL import Image
                im = Image.open(self.board.photo(n))
                im.draft("RGB", (640, 640))
                im = im.convert("RGB")
                im.thumbnail((640, 640))
                part = "%s.%s" % (path, secrets.token_hex(4))       # (two pages may ask for it at once)
                im.save(part, "JPEG", quality=80)
                os.replace(part, path)
            with open(path, "rb") as f:
                return f.read()
        except (OSError, ValueError):
            raise ValueError("That photo isn't here")

    @staticmethod
    def _exactly(c, n):
        out = b""
        while len(out) < n:
            more = c.recv(min(65536, n - len(out)))
            if not more:
                raise OSError("it ended")
            out += more
        return out

    def _give(self, c):
        """One that asks for a photo"""
        with c, self._giving:
            try:
                c.settimeout(10)
                q = self._exactly(c, 13)
                if q[:5] != MAGIC + bytes([PHOTO]):
                    return
                try:
                    with open(self.board.photo(struct.unpack("<Q", q[5:])[0]), "rb") as f:
                        data = f.read()
                except OSError:
                    data = b""
                c.sendall(struct.pack("<I", len(data)) + data)
            except OSError:
                pass

    def _gives(self):
        while not self._end:
            try:
                with socket.create_server((self.at, self.port)) as s:
                    s.settimeout(0.5)
                    while not self._end:
                        try:
                            c, _ = s.accept()
                        except socket.timeout:
                            continue
                        threading.Thread(target=self._give, args=(c,), daemon=True).start()
            except OSError as e:
                if not self._end:
                    self.log("Tropo Chat: its photos can't be given out:", e)
                    time.sleep(1)

    def _ask(self, address, p):
        """A message's photo from there: True when it came, whole"""
        try:
            with socket.create_connection((address, self.port), timeout=4) as c:
                c.settimeout(10)
                c.sendall(MAGIC + bytes([PHOTO]) + struct.pack("<Q", p["id"]))
                n, = struct.unpack("<I", self._exactly(c, 4))
                if n != p["photo"][0]:
                    return False                # it hasn't got it (yet)
                data = self._exactly(c, n)
        except OSError:
            return False
        if zlib.crc32(data) != p["photo"][3] or data[:2] != b"\xff\xd8":
            return False
        try:
            self.board.put(p["id"], data)
        except OSError as e:                    # no room
            self.log("Tropo Chat: a photo isn't kept:", e)
            return False
        with self.lock:
            self.rev += 1
        return True

    def _fetches(self):
        """The photos that aren't here yet, each from who sent its message, or from any of the others"""
        rests = {}                              # {number: [when it is asked for again, how long after that]}
        while not self._end:
            self._photo.wait(1.0)
            if self._photo.is_set():
                self._photo.clear()
                rests = {}
            now = time.monotonic()
            with self.lock:
                need = [p for p in reversed(self.board.all()) if p["photo"] and not os.path.exists(self.board.photo(p["id"]))]
                there = [a[0] for a, h in self.here.items() if now - h["t"] < HERE_S]
            for p in need:
                rest = rests.setdefault(p["id"], [0.0, 1.5])
                if now < rest[0]:
                    continue
                first = self._from.get(p["id"])
                if not any(self._ask(a, p) for a in ([first] if first else []) + [a for a in there if a != first]):
                    rests[p["id"]] = [time.monotonic() + rest[1], min(60.0, rest[1] * 2)]

    def run(self):
        """For as long as the program runs"""
        for f in (self._gives, self._fetches):
            threading.Thread(target=f, daemon=True).start()
        while not self._end:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                s.bind((self.at, self.port))
            except OSError as e:
                self.why = "Tropo Chat can't use the network: %s" % e.strerror
                time.sleep(5)
                continue
            self._sock, self.why = s, None
            try:
                while not self._end:
                    self.step()
            except OSError as e:
                self.log("Tropo Chat:", e)
                time.sleep(1)
            finally:
                self._sock = None
                s.close()

    def step(self, most=1.0):
        """What is due goes out, and what comes within that long is taken"""
        now = time.monotonic()
        with self.lock:
            if self._save and now >= self._save:
                self._save = None
                try:
                    self.board.save()
                except OSError as e:
                    self.log("Tropo Chat: not kept:", e)
            if now >= self._hello:
                self._hello = now + HELLO_S * (0.9 + 0.2 * random.random())
                self._later(0, self._hi(), None)
            due = [o for o in self._out if o[0] <= now]
            self._out = [o for o in self._out if o[0] > now]
            next_ = min([self._hello] + [o[0] for o in self._out] + ([self._save] if self._save else []))
        for _, packet, to in due:
            self._send(packet, to)
        left = max(0.0, min(most, next_ - time.monotonic()))
        for r in select.select([self._sock, self._wake[0]], [], [], left)[0]:
            if r is not self._sock:
                os.read(self._wake[0], 64)
                continue
            d, frm = self._sock.recvfrom(2048)
            try:
                self.heard(d, frm)
            except (struct.error, IndexError, ValueError):
                pass                            # not one of ours, or cut off

    def close(self):
        self._end = True
        self._poke()
        with self.lock:
            if self._save:
                self._save = None
                self.board.save()
