# camera.py - the Pi's own camera, for the panel's Camera page (tropo_pi.py): a Raspberry Pi camera module on its
# ribbon cable (rpicam-still takes the photo, libcamera-still on an older system), or with none of those a USB webcam
# (ffmpeg takes a frame: any camera Linux knows as a webcam with no driver of its own, a keychain camera in its webcam
# mode among them). A photo taken from the page, or asked for over the air by another of your own stations, is kept
# here and sent like any other picture: as an SSTV picture, as a photo over DMR data or the 70 cm link, or in an email.
#
#   /var/lib/tropo-pi/camera/<id>.jpg      the photo as the camera gave it, 1600 px at most (<id>_t.jpg its thumbnail,
#                                          <id>.json when, for whom, with which camera and how far it is turned)
#   /var/lib/tropo-pi/camera/settings.json how far new photos are turned, and photos asked for over the air: on or
#                                          off, the SSTV mode an APRS message is answered in, the size of one sent as
#                                          data
#   /var/lib/tropo-pi/camera/asked.json    what was asked for over the air and what came of it, the newest 30, the
#                                          last message of each kind looked at, and the next photo's number
#
# A camera may sit on its side or upside down, so a photo is turned by quarters. The camera's programs turn one by a
# half at most (rpicam-still --rotation takes 0 or 180), so it is done here: the photo is kept as the camera gave it,
# with how far it is turned in its note, and handed out turned (photo()), each time from that original, so turning it
# round and round takes nothing from it. New photos start as the setting says, and the newest one, turned, takes the
# setting with it (turn()): the next comes out the same way, also one asked for over the air.
#
# Every photo has a number, counted up from 1 and never used twice, so a number asked for over the air means the
# photo it meant when its list was sent. Asking over the air is one short message from a station of your own callsign
# (parse() below): PHOTO for a photo taken now, LIST for a sheet of the kept photos' thumbnails with their numbers
# (the newest first; LIST 2 the next sheet), PHOTO 17 for that photo again in more detail; each with how it should
# come, if it matters. Nothing else is a request, so a conversation that mentions a photo never sets the camera off.
#
# A sheet holds as many thumbnails as the way it goes shows well (grid_sstv, grid_data): nine as an SSTV picture
# (sixteen in PD 120), each a photo's own 4 by 3; as data, what its bytes carry at about 900 a thumbnail, from two
# to twelve. Measured with real photographs: fewer bytes than that and a thumbnail is too small to tell what it is.
# When most of the photos stand upright, so do its places, 3 by 4 (eight as an SSTV picture, fifteen in PD 120).
#
# The live view (Live below) is what the camera sees now, to aim it by: small pictures one after another from the
# camera's own program (rpicam-vid, or ffmpeg for a webcam), framed as a photo is. The page asks for them one at a
# time, and that is what keeps the camera on: soon after the last it is off again. One program has the camera at a
# time, so the live view stops while a photo is taken, one asked for over the air too, and then goes on.

import contextlib
import io
import json
import os
import re
import secrets
import select
import shutil
import signal
import subprocess
import threading
import time

DEFAULT_DIR = os.environ.get("TROPO_CAMERA_DIR") or os.path.join(
    os.environ.get("TROPO_PI_DATA", "/var/lib/tropo-pi"), "camera")
SYS_VIDEO = "/sys/class/video4linux"
WEBCAM = ["-input_format", "mjpeg", "-video_size", "1280x720"]         # how a webcam is asked, if it can
KEEP = 100                      # photos kept: the oldest go
LOG_KEEP = 30
WIDTH, HEIGHT = 1600, 1200      # 4 by 3, as an SSTV picture is
FIND_S = 20.0                   # which camera there is: asked this often at most
ID_RE = re.compile(r"^[0-9a-f]{12}$")
MODES = ("robot36", "scottie1", "martin1", "pd120")
SIZES = ("small", "medium", "large")
TURNS = (0, 90, 180, 270)       # how far a photo is turned, to the right, from how the camera gave it
DEFAULTS = {"turn": 0, "ask": False, "ask_mode": "robot36", "ask_size": "medium"}
ASK = ("PHOTO", "PIC", "PICTURE")
LIST = ("LIST",)                # (not PHOTOS: one letter from PHOTO, which with a number is something else)
SHEET_MAX = 640                 # a sheet as data is this wide at most: its thumbnails are no sharper than that
THUMB_MIN = 80                  # and no narrower than this for each thumbnail (4 by 3): smaller says nothing
# A sheet too big for its bytes even so: its thumbnails blurred this much, in turn (the least that fits)
SOFTER = (0.4, 0.6, 0.8, 1.1, 1.5, 2.0, 2.8, 3.8)
# A sheet as data: the thumbnails across and down, by the bytes it may be (the first it reaches)
GRIDS = ((10800, (4, 3)), (8100, (3, 3)), (5400, (3, 2)), (3600, (2, 2)), (0, (2, 1)))
LIVE_W, LIVE_H, LIVE_FPS = 800, 600, 10         # the live view: sharp enough to aim by, about 50 KB a picture
LIVE_IDLE_S = 5.0               # it stops this long after the last picture was asked for
LIVE_STUCK_S = 10.0             # a camera that gives none for this long isn't going to
LIVE_END_S = 3.0                # its program gets this long to let go of the camera once it is told to
LIVE_TOLD_S = 3.0               # what went wrong is what everybody who asks this soon after is told
LIVE_WAITING = 3                # as many requests wait for a picture at once: the panel answers only six at a time
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
HOW = {"ROBOT36": "robot36", "ROBOT": "robot36", "SCOTTIE1": "scottie1", "SCOTTIE": "scottie1",
       "MARTIN1": "martin1", "MARTIN": "martin1", "PD120": "pd120", "PD": "pd120",
       "SSTV": "sstv", "DMR": "dmr", "LINK": "link"}
POSITION = re.compile(r"\s*@\d{1,2}\.\d+[NS] \d{1,3}\.\d+[EW]\s*$")     # what a radio adds to a message when asked


def parse(text):
    """What a message asks of the camera: None when it asks nothing, else (what, number, how):

        ("new", None, how)      PHOTO           a photo taken now
        ("get", 17, how)        PHOTO 17        the kept photo with that number, in more detail
        ("list", 1, how)        LIST, LIST 2    a sheet of the kept photos' thumbnails with their numbers

    how: "" for however suits the way the request came, an SSTV mode (robot36, scottie1, martin1, pd120), "sstv"
    (the page's mode), "dmr" or "link": PHOTO PD120, LIST DMR, PHOTO 17 LINK. The whole message is the request:
    anything longer, or with a word it doesn't know, is talk"""
    words = re.sub(r"[^A-Za-z0-9 ]+", " ", POSITION.sub("", str(text or ""))).upper().split()
    if not words or len(words) > 4 or words[0] not in ASK + LIST:
        return None
    what, rest, n = ("list" if words[0] in LIST else "new"), words[1:], None
    if rest and rest[0].isdigit():
        n, rest = int(rest[0]), rest[1:]
        if n < 1:
            return None
        what = "get" if what == "new" else what
    how = HOW.get("".join(rest)) if rest else ""            # PD 120 as PD120
    if how is None:
        return None
    return what, (n or 1) if what == "list" else n, how


def turned(im, turn):
    """A picture turned that far to the right (TURNS)"""
    return im.rotate(-turn, expand=True) if turn else im


def mostly_upright(photos):
    """Whether most of these photos (Store.list) stand upright: a sheet's places do too then"""
    return 2 * sum(p["upright"] for p in photos) > len(photos)


def grid_sstv(width, upright=False):
    """A sheet as an SSTV picture that wide: its thumbnails across and down. As many each way, so each keeps a
    photo's 4 by 3: three (nine thumbnails), four in a mode 600 px wide or more (PD 120: sixteen). For upright photos
    four by two, or five by three"""
    if upright:
        return (5, 3) if width >= 600 else (4, 2)
    return (4, 4) if width >= 600 else (3, 3)


def grid_data(room):
    """A sheet as data of at most room bytes: its thumbnails across and down, as many as those bytes carry at a
    size worth looking at (about 900 bytes each): twelve, nine, six, four or two"""
    return next(g for most, g in GRIDS if room >= most)


def sheet_size(width, grid, upright=False):
    """A sheet that wide whose thumbnails are 4 by 3 (upright: 3 by 4): its (width, height), the line at the bottom
    included"""
    cols, rows = grid
    cell = width // cols
    return width, rows * (cell * 4 // 3 if upright else cell * 3 // 4) + _band(width)


def _band(width):
    return max(14, width // 24)     # the line at the bottom of a sheet


def sheets(count, grid):
    """How many sheets that many photos fill"""
    return max(1, -(-count // (grid[0] * grid[1])))


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        try:
            return ImageFont.load_default(size)
        except TypeError:               # an older Pillow: its one small font
            return ImageFont.load_default()


def base(call):
    """A callsign without its SSID: ZL1ABC of ZL1ABC-7"""
    return str(call or "").upper().strip().split("-")[0]


def same_owner(a, b):
    """Two stations of one callsign: your own station asking, whatever its SSID"""
    return bool(base(a)) and base(a) == base(b)


def _run(cmd, timeout):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 1, "it didn't answer in %d s" % timeout
    except OSError as e:
        return 1, str(e)


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def modules(tool, run=_run):
    """The camera modules libcamera finds, [(its number, its sensor's name)]: a USB webcam it lists too is left out
    (rpicam-still can't take a photo with one)"""
    code, out = run((tool, "--list-cameras"), 15)
    found = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+) : (\S+) \[[^\]]*\] \((.*)\)", line)
        if m and "usb" not in m.group(3).lower():
            found.append((int(m.group(1)), m.group(2)))
    return found


def webcams(sys_video=SYS_VIDEO):
    """The USB webcams Linux knows, [(its device, its name)]: each one's picture node, not the one beside it that
    carries only numbers. A Pi 5's own video nodes (its camera connectors' and its image processor's) aren't on USB"""
    found = []
    try:
        names = sorted((n for n in os.listdir(sys_video) if re.fullmatch(r"video\d+", n)), key=lambda n: int(n[5:]))
    except OSError:
        return found
    for n in names:
        d = os.path.join(sys_video, n)
        if os.path.basename(os.path.realpath(os.path.join(d, "device", "subsystem"))) != "usb":
            continue
        if _read(os.path.join(d, "index")).strip() not in ("", "0"):
            continue
        found.append(("/dev/" + n, _read(os.path.join(d, "name")).strip() or "USB camera"))
    return found


def split(data):
    """The JPEGs in a stream of them, one right after another: ([each whole one], the start of the next)"""
    whole, at = [], 0
    while True:
        a = data.find(b"\xff\xd8\xff", at)
        if a < 0:
            return whole, data[max(at, len(data) - 2):]
        i = a + 2
        # Its headers, each as long as it says it is: one of them may hold the two bytes that end a picture
        while i + 4 <= len(data) and data[i] == 0xFF and data[i + 1] != 0xDA:
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
        z = data.find(b"\xff\xd9", i)
        if z < 0:
            return whole, data[a:]
        at = z + 2
        whole.append(data[a:at])


class Live:
    """What the camera sees now: a program of the camera's that gives one JPEG after another (Store.live_commands).
    Asking for one starts it and keeps it going, and LIVE_IDLE_S after the last was asked for it is stopped and the
    camera off. One program, however many watch. A photo has the camera to itself (aside): the program is stopped for
    it, and the next picture asked for starts it again"""

    def __init__(self, store, popen=subprocess.Popen):
        self.store, self.popen = store, popen
        self._cond = threading.Condition()
        self._jpeg, self._n = None, 0           # the newest picture, and its number: counted on from run to run
        self._asked = 0.0                       # when one was last asked for
        self._on = self._aside = False          # its thread is there; a photo is being taken
        self._why = ("", 0.0)                   # what went wrong last, and when
        self._waiting = 0

    def frame(self, after=None, wait=1.0):
        """The newest picture, as soon as there is another than the one numbered after: (its number, the JPEG). None
        within wait seconds: (None, "starting"), or (None, "photo") while a photo is taken. ValueError saying why when
        the camera gives none"""
        end = time.monotonic() + wait
        with self._cond:
            self._asked = time.monotonic()
            if self._waiting >= LIVE_WAITING:
                end = self._asked               # enough of them wait: told so at once, and to ask again
            self._waiting += 1
            try:
                while not (self._jpeg and self._n != after):
                    if self._why[0] and time.monotonic() - self._why[1] < LIVE_TOLD_S:
                        raise ValueError(self._why[0])
                    if not (self._on or self._aside):
                        self._on = True
                        threading.Thread(target=self._go, daemon=True).start()
                    left = end - time.monotonic()
                    if left <= 0:
                        return None, "photo" if self._aside else "starting"
                    self._cond.wait(left)
                self._asked = time.monotonic()
                return self._n, self._jpeg
            finally:
                self._waiting -= 1

    @contextlib.contextmanager
    def aside(self):
        """The live view stopped for as long as this lasts: its program lets go of the camera (Store.one)"""
        with self._cond:
            self._aside = True
        try:
            yield
        finally:
            with self._cond:
                self._aside = False
                self._cond.notify_all()

    def _wanted(self):
        """Whether somebody watches: waits for a picture, or asked for one lately; and no photo is being taken"""
        return not self._aside and bool(self._waiting or time.monotonic() - self._asked < LIVE_IDLE_S)

    def _go(self):
        try:
            with self.store.one:
                why = self._run()
        except Exception as e:                  # there is no camera (ValueError), or whatever else: told to who asks
            why = str(e) or repr(e)
        with self._cond:
            self._on, self._jpeg, self._why = False, None, (why, time.monotonic())
            self._cond.notify_all()

    def _run(self):
        """The camera's program for as long as somebody watches: what went wrong, "" when nothing did"""
        cam, got, said = self.store.there(), 0, ""
        for cmd in self.store.live_commands(cam):
            got, said = self._program(cmd) if self._wanted() else (0, None)
            if said is None:
                return ""
            if got:
                break                           # it does work this way: the camera went
        self.store.lost()
        return "The camera (%s) %s: %s" % (cam["name"], "stopped" if got else "gave no picture", said)

    def _program(self, cmd):
        """One program, for as long as somebody watches: (how many pictures it gave, None), or what it said last when
        it ended by itself, or gave none for LIVE_STUCK_S"""
        got, data, words, last = 0, b"", b"", time.monotonic()
        try:
            p = self.popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        except OSError as e:
            return 0, str(e)
        try:
            pipes = [p.stdout, p.stderr]
            while self._wanted():
                for f in select.select(pipes, [], [], 0.25)[0]:
                    more = os.read(f.fileno(), 1 << 18)
                    if f is p.stderr:
                        words = (words + more)[-2000:]
                    if not more:
                        pipes.remove(f)         # it has closed it: it is ending
                    elif f is p.stdout:
                        whole, data = split(data + more)
                        if whole:
                            got, last = got + len(whole), time.monotonic()
                            with self._cond:
                                self._jpeg, self._n = whole[-1], self._n + len(whole)
                                self._cond.notify_all()
                if not pipes:
                    said = words.decode("utf-8", "replace").strip().splitlines()
                    return got, said[-1][:200] if said else "it said nothing"
                if time.monotonic() - last > LIVE_STUCK_S:
                    return got, "nothing came from it for %d s" % LIVE_STUCK_S
            return got, None
        finally:
            self._end(p)

    @staticmethod
    def _end(p):
        """A program told to stop, and waited for: the camera is free only once it has gone. What it still writes is
        read, or it would wait for that itself"""
        if p.poll() is None:
            p.send_signal(signal.SIGINT)        # (rpicam-vid and ffmpeg both close the camera properly at this one)
        pipes, end = [p.stdout, p.stderr], time.monotonic() + LIVE_END_S
        while pipes and time.monotonic() < end:
            for f in select.select(pipes, [], [], 0.1)[0]:
                if not os.read(f.fileno(), 1 << 18):
                    pipes.remove(f)
        try:
            p.wait(max(0.1, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()
        p.stderr.close()


class Store:
    def __init__(self, folder=DEFAULT_DIR, run=_run, sys_video=SYS_VIDEO, which=shutil.which, popen=subprocess.Popen):
        self.folder, self.run, self.sys_video, self.which = folder, run, sys_video, which
        self.one = threading.RLock()            # the camera: one program has it at a time
        self.live = Live(self, popen)
        self._busy = threading.Lock()           # one photo taken at a time
        self._lock = threading.RLock()          # the photos' numbers and asked.json: one change at a time
        self._found = (0.0, None)

    # --- Which camera ---------------------------------------------------------------------------------------------

    def camera(self, again=False):
        """The camera a photo would be taken with: {"kind": "module" or "usb", "name", ...}, or {"kind": None, "why"}.
        A camera module first, a USB webcam when there is none. Asked at most every FIND_S, or again now; but not while
        a photo is taken or the live view runs: looking takes the camera for a moment, and it is there"""
        now, found = time.monotonic(), self._found
        if (again or found[1] is None or now - found[0] > FIND_S) and self.one.acquire(blocking=found[1] is None):
            try:
                found = self._found = (now, self._find())
            finally:
                self.one.release()
        return dict(found[1])

    def there(self):
        """The camera, looked for again when there was none. ValueError when there still isn't"""
        cam = self.camera()
        if cam["kind"] is None:
            cam = self.camera(again=True)               # plugged in since the last look, perhaps
        if cam["kind"] is None:
            raise ValueError(cam["why"])
        return cam

    def lost(self):
        """The camera didn't work: it has gone, perhaps, so it is looked for again next time"""
        self._found = (0.0, None)

    def _find(self):
        tool = self.which("rpicam-still") or self.which("libcamera-still")
        if tool:
            found = modules(tool, self.run)
            if found:
                return {"kind": "module", "name": found[0][1], "tool": tool, "number": found[0][0]}
        cams = webcams(self.sys_video)
        if cams:
            if not self.which("ffmpeg"):
                return {"kind": None, "why": "A USB camera is plugged in, but ffmpeg isn't on the Pi: update it "
                                             "(More > The Pi)"}
            return {"kind": "usb", "name": cams[0][1], "device": cams[0][0]}
        return {"kind": None, "why": "No camera found: a Pi camera module on its ribbon cable (restart the Pi after "
                                     "fitting it), or a USB webcam"}

    # --- Photos ---------------------------------------------------------------------------------------------------

    def path(self, cid, kind=""):
        """A photo's file ("_t": its thumbnail): ValueError when there is none"""
        p = os.path.join(self.folder, "%s%s.jpg" % (cid, kind))
        if not ID_RE.match(str(cid or "")) or not os.path.isfile(p):
            raise ValueError("That photo has gone")
        return p

    def photo(self, cid, kind="", turn=None):
        """A photo as it stands, turned as its note says, or that far ("_t": its thumbnail): the JPEG's bytes.
        ValueError when there is none"""
        from PIL import Image
        path, turn = self.path(cid, kind), turn if turn in TURNS else self._turn(self.meta(cid))
        with open(path, "rb") as f:
            data = f.read()
        if not turn:
            return data
        buf = io.BytesIO()
        with Image.open(io.BytesIO(data)) as im:
            turned(im, turn).save(buf, "JPEG", quality=92)
        return buf.getvalue()

    def turn(self, cid):
        """A kept photo turned a quarter further to the right: how far it is turned now. The newest photo shows how the
        camera sits, so while it stands as new ones do it takes the setting with it: they come out the same way"""
        self.path(cid)
        with self._lock:
            m, setting = self.meta(cid), self.settings()["turn"]
            was = self._turn(m)
            now = (was + 90) % 360
            newest = [p["id"] for p in self.list()[:1]] == [cid]
            self._write(cid + ".json", dict(m, turn=now))
            if newest and was == setting:
                self.set_settings({"turn": now})
        return now

    @staticmethod
    def _turn(m):
        return int(m["turn"]) if m.get("turn") in TURNS else 0

    def _size(self, cid, m):
        """How wide and how high a photo is, turned as its note says: (0, 0) when that can't be told"""
        w, h = m.get("w"), m.get("h")
        if not (w and h):                       # its note was lost: as the picture itself says
            from PIL import Image
            try:
                with Image.open(self.path(cid)) as im:
                    w, h = im.size
            except (OSError, ValueError):
                return 0, 0
        return (h, w) if self._turn(m) in (90, 270) else (w, h)

    def meta(self, cid):
        try:
            with open(os.path.join(self.folder, cid + ".json")) as f:
                m = json.load(f)
            return m if isinstance(m, dict) else {}
        except (OSError, ValueError):
            return {}

    def list(self):
        """The photos, the newest first: [{"id", "n" (its number), "t", "by", "who", "camera", "turn" (how far it is
        turned), "w", "h" (its pixels, turned so), "upright" (higher than it is wide), "bytes" (as it is kept)}]"""
        try:
            ids = [n[:-4] for n in os.listdir(self.folder) if n.endswith(".jpg") and ID_RE.match(n[:-4])]
        except OSError:
            return []
        out = []
        for cid in ids:
            m = self.meta(cid)
            try:
                kept = os.stat(os.path.join(self.folder, cid + ".jpg"))
                t = float(m.get("t") or kept.st_mtime)
            except (OSError, TypeError, ValueError):
                continue
            n, (w, h) = m.get("n"), self._size(cid, m)
            out.append({"id": cid, "n": n if isinstance(n, int) and n > 0 else None, "t": t,
                        "by": m.get("by") or "page", "who": m.get("who"), "camera": m.get("camera"),
                        "turn": self._turn(m), "w": w, "h": h, "upright": h > w, "bytes": kept.st_size})
        if any(p["n"] is None for p in out):
            with self._lock:                    # those whose note was lost: numbered now, the oldest first
                for p in sorted((p for p in out if p["n"] is None), key=lambda p: p["t"]):
                    m = self.meta(p["id"])
                    n = m.get("n")
                    if not (isinstance(n, int) and n > 0):      # (not numbered meanwhile by another look)
                        n = self._number(max(q["n"] or 0 for q in out))
                        self._write(p["id"] + ".json", dict(m, t=p["t"], n=n))
                    p["n"] = n
        out.sort(key=lambda p: (p["t"], p["n"]), reverse=True)
        return out

    def _number(self, top=0):
        """The next photo's number: counted up from 1 and never used twice. top: the highest a kept photo has, so
        that a count that was lost starts above them all"""
        with self._lock:
            a = self._load("asked.json", {})
            n = max(a["next"] if isinstance(a.get("next"), int) else 1, top + 1, 1)
            a["next"] = n + 1
            self._write("asked.json", a)
            return n

    def find(self, n):
        """The photo with that number: its id. ValueError when there is none (deleted since, or never was)"""
        for p in self.list():
            if p["n"] == n:
                return p["id"]
        raise ValueError("there is no photo %s" % n)

    def sheet(self, page, size, grid, title="", soft=0):
        """A sheet of the kept photos' thumbnails, each with its number, the newest first: (the picture, {"page",
        "pages", "numbers": those on it}). size: its (width, height); grid: the thumbnails across and down. The line
        at the bottom says which photos, which sheet of how many, and the title (your callsign), as much of that as
        fits. soft: the thumbnails blurred that much (fewer bytes as data: photos that are all fine detail, grass or
        gravel, otherwise don't fit), the numbers as sharp as ever. A photo that stands the other way than the sheet's
        places is all there too, smaller, at the right or the bottom of its place, its number beside it. ValueError
        when there are no photos, or no such sheet"""
        from PIL import Image, ImageDraw, ImageFilter, ImageOps
        photos = self.list()
        if not photos:
            raise ValueError("no photos kept on the Pi")
        (w, h), (cols, rows) = size, grid
        pages = sheets(len(photos), grid)
        if not 1 <= page <= pages:
            raise ValueError("no sheet %d, there %s %d" % (page, "is" if pages == 1 else "are", pages))
        shown = photos[(page - 1) * cols * rows: page * cols * rows]
        band = _band(w)
        cw, ch = w // cols, (h - band) // rows
        im = Image.new("RGB", (w, h), (16, 20, 24))
        d = ImageDraw.Draw(im)
        high = min(cw, ch)
        font = _font(max(12, high // 4))
        for k, p in enumerate(shown):
            x, y = (k % cols) * cw, (k // cols) * ch
            try:
                with Image.open(self.path(p["id"], "_t")) as t:
                    t = turned(t.convert("RGB"), p["turn"])
                # Of its place's shape it fills it (a sliver of two sides goes), else all of it
                fit = ImageOps.fit if (t.height > t.width) == (ch > cw) else ImageOps.contain
                t = fit(t, (cw - 2, ch - 2), Image.LANCZOS)
                im.paste(t.filter(ImageFilter.GaussianBlur(soft)) if soft else t,
                         (x + cw - 1 - t.width, y + ch - 1 - t.height))
            except (OSError, ValueError):
                pass                            # its thumbnail has gone: its number on an empty place
            d.text((x + 4, y + 1), str(p["n"]), font=font, fill=(255, 255, 255), stroke_width=max(2, high // 40),
                   stroke_fill=(0, 0, 0))
        first, last, of = shown[0]["n"], shown[-1]["n"], len(photos)
        lines = ("%s %d to %d of %d, sheet %d/%d" % (title, first, last, of, page, pages),
                 "%s %d-%d of %d, %d/%d" % (title, first, last, of, page, pages),
                 "%d-%d of %d, %d/%d" % (first, last, of, page, pages), "%d-%d, %d/%d" % (first, last, page, pages))
        for line, px in [(line.strip(), px) for line in lines for px in (band - 4, band - 5)]:
            font = _font(px)
            if d.textlength(line, font=font) <= w - 6:
                break                           # the most that fits the width (a small sheet's is short)
        d.text((4, h - band + 1), line, font=font, fill=(235, 235, 235))
        return im, {"page": page, "pages": pages, "numbers": [p["n"] for p in shown]}

    def delete(self, cid):
        self.path(cid)
        for end in (".jpg", "_t.jpg", ".json"):
            try:
                os.remove(os.path.join(self.folder, cid + end))
            except OSError:
                pass

    def take(self, by="page", who=None):
        """A photo taken now and kept: its id. ValueError saying why not. One at a time"""
        from PIL import Image
        if not self._busy.acquire(blocking=False):
            raise ValueError("The camera is taking a photo already")
        try:
            tmp = os.path.join(self.folder, "new.jpg")
            with self.live.aside(), self.one:           # the live view stopped for it, till the camera is free again
                cam = self._shoot(tmp)
            try:
                im = Image.open(tmp)
                im = im.convert("RGB")
            except Exception:
                raise ValueError("The camera (%s) gave something that isn't a photo" % cam["name"])
            im.thumbnail((WIDTH, WIDTH))
            cid = secrets.token_hex(6)
            t = im.copy()
            t.thumbnail((360, 360))
            t.save(os.path.join(self.folder, cid + "_t.jpg"), quality=80)
            with self._lock:
                top = max([p["n"] for p in self.list()] or [0])
                self._write(cid + ".json", {"n": self._number(top), "t": time.time(), "by": by, "who": who,
                                            "camera": cam["name"], "w": im.width, "h": im.height,
                                            "turn": self.settings()["turn"]})
            part = os.path.join(self.folder, cid + ".part")
            im.save(part, "JPEG", quality=90)
            os.replace(part, os.path.join(self.folder, cid + ".jpg"))      # in the list only once it is all there
            os.remove(tmp)
            for old in self.list()[KEEP:]:
                self.delete(old["id"])
            return cid
        finally:
            self._busy.release()

    def _shoot(self, path):
        """A photo as the camera gives it, in that file: the camera it was taken with. ValueError saying why not"""
        cam = self.there()
        os.makedirs(self.folder, exist_ok=True)
        try:
            os.remove(path)
        except OSError:
            pass
        if cam["kind"] == "module":
            cmd = [cam["tool"], "--nopreview", "--camera", str(cam["number"]), "--timeout", "1500", "--width",
                   str(WIDTH), "--height", str(HEIGHT), "--quality", "90", "--output", path]
            # A module that focuses (Camera Module 3) focuses for this photo; one that can't, or a system too old to
            # know the word, takes it without
            tries = (cmd + ["--autofocus-on-capture"], cmd)
        else:
            head = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "v4l2"]
            tail = ["-i", cam["device"], "-ss", "1", "-frames:v", "1", "-q:v", "2", path]        # a second to settle
            tries = (head + WEBCAM + tail, head + tail)
        out = ""
        for cmd in tries:
            code, out = self.run(tuple(cmd), 30)
            if code == 0 and os.path.isfile(path) and os.path.getsize(path) > 0:
                return cam
        self.lost()
        raise ValueError("The camera (%s) didn't take a photo: %s" % (
            cam["name"], (out.strip().splitlines() or ["it said nothing"])[-1][:200]))

    def live_commands(self, cam):
        """What the live view runs with that camera, the one to try first first: each gives JPEGs one after another,
        framed as a photo is"""
        if cam["kind"] == "module":
            tool = self.which("rpicam-vid") or self.which("libcamera-vid")
            if not tool:
                raise ValueError("The live view needs rpicam-vid, which isn't on the Pi: update it (More > The Pi)")
            cmd = [tool, "--nopreview", "--camera", str(cam["number"]), "--timeout", "0", "--codec", "mjpeg",
                   "--quality", "60", "--width", str(LIVE_W), "--height", str(LIVE_H), "--framerate", str(LIVE_FPS),
                   "--verbose", "0", "--flush", "--output", "-"]
            # For a picture this small it takes a mode of the sensor that on a Camera Module 3 sees only the middle.
            # Told the photo's size, it picks the mode it picks for a photo (one too old to pick one: without)
            return cmd + ["--mode", "%d:%d:12" % (WIDTH, HEIGHT)], cmd
        head = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer", "-f", "v4l2"]
        # From a photo's own picture, made smaller. One thread: more of them hold pictures back, one each
        tail = ["-i", cam["device"], "-an", "-vf", "fps=%d,scale=min(%d\\,iw):-2" % (LIVE_FPS, LIVE_W), "-c:v",
                "mjpeg", "-threads", "1", "-q:v", "6", "-flush_packets", "1", "-f", "mjpeg", "-"]
        return head + WEBCAM + tail, head + tail

    # --- Settings, and what was asked for over the air ------------------------------------------------------------

    def _load(self, name, default):
        try:
            with open(os.path.join(self.folder, name)) as f:
                v = json.load(f)
            return v if isinstance(v, type(default)) else default
        except (OSError, ValueError):
            return default

    def _write(self, name, value):
        os.makedirs(self.folder, exist_ok=True)
        tmp = os.path.join(self.folder, name + ".tmp")
        with open(tmp, "w") as f:
            json.dump(value, f, indent=1)
        os.replace(tmp, os.path.join(self.folder, name))

    def settings(self):
        s, kept = dict(DEFAULTS), self._load("settings.json", {})
        s.update({k: v for k, v in kept.items() if k in DEFAULTS})
        if "turn" not in kept and kept.get("flip"):
            s["turn"] = 180                     # "Upside down", from before a photo could be turned by quarters
        if s["turn"] not in TURNS:
            s["turn"] = 0
        if s["ask_mode"] not in MODES:
            s["ask_mode"] = DEFAULTS["ask_mode"]
        if s["ask_size"] not in SIZES:
            s["ask_size"] = DEFAULTS["ask_size"]
        s["ask"] = bool(s["ask"])
        return s

    def set_settings(self, new):
        s = self.settings()
        if "ask" in new:
            s["ask"] = bool(new["ask"])
        if "turn" in new:
            if new["turn"] not in TURNS:
                raise ValueError("Turned by 0, 90, 180 or 270 degrees")
            s["turn"] = int(new["turn"])
        if "ask_mode" in new:
            if new["ask_mode"] not in MODES:
                raise ValueError("Robot 36, Scottie 1, Martin 1 or PD 120")
            s["ask_mode"] = new["ask_mode"]
        if "ask_size" in new:
            if new["ask_size"] not in SIZES:
                raise ValueError("Small, medium or large")
            s["ask_size"] = new["ask_size"]
        self._write("settings.json", s)
        return s

    def asked(self):
        """What was asked for over the air, the newest first"""
        return list(self._load("asked.json", {}).get("log") or [])

    def log(self, **entry):
        with self._lock:
            a = self._load("asked.json", {})
            a["log"] = ([dict(entry, t=entry.get("t") or time.time())] + list(a.get("log") or []))[:LOG_KEEP]
            self._write("asked.json", a)

    def seen(self):
        """The last message of each kind looked at ({"aprs": id, "dmr": id, "tlink": id}), None before the first"""
        s = self._load("asked.json", {}).get("seen")
        return dict(s) if isinstance(s, dict) else None

    def set_seen(self, seen):
        """None: nothing looked at yet, so the next look starts from what is there then"""
        with self._lock:
            a = self._load("asked.json", {})
            if a.get("seen") != seen:
                a["seen"] = dict(seen) if seen is not None else None
                self._write("asked.json", a)
