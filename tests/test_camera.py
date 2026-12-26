#!/usr/bin/env python3
# test_camera.py - the Pi's own camera (pi/camera.py) and its page (pi/tropo_pi.py): which camera there is (a camera
# module first, a USB webcam when there is none, neither); a photo taken with each (focused for the photo where the
# module can), kept, listed, served, deleted, the oldest dropped; a photo turned by quarters for a camera on its side
# or upside down, always from the photo as it was taken, and new photos with it; what a message asks of the camera
# and what is only talk; the page's settings; a photo sent on by SSTV, over DMR data and the 70 cm link and in an
# email, each through the panel's own checks, an upright one whole; each photo's number, never used twice, and the
# sheets of numbered thumbnails: as many to a sheet as each way shows well, upright ones too, and as data made to the
# way's bytes, photos of nothing but fine detail too; the live view: one picture after another from a program that is
# there only while somebody watches, and that lets go of the camera for a photo; and what is asked for over the air
# (a photo now, the list, a kept photo by its number): answered only for another station of your own callsign (your
# other station's DMR ID over DMR data), the way asked or the way the request came, a line back when it can't be
# done, and nothing at all for what came before asking was switched on, what is old, what is talk, or anyone else.
# The camera and the radio are stand-ins here.
#
#   python3 -m unittest discover -s tests

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tropo_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TROPO_PI_DATA", _TMP.name)
    os.environ.setdefault("TROPO_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import camera  # noqa: E402
import dmr_link  # noqa: E402
import tropo_pi  # noqa: E402

BASE = "http://localhost"
PI5 = """Available cameras
-----------------
0 : imx708_noir [4608x2592 10-bit RGGB] (/base/axi/pcie@1000120000/rp1/i2c@88000/imx708@1a)
    Modes: 'SRGGB10_CSI2P' : 1536x864 [120.13 fps - (768, 432)/3072x1728 crop]
                             2304x1296 [56.03 fps - (0, 0)/4608x2592 crop]
"""
WITH_USB = """Available cameras
-----------------
0 : imx219 [3280x2464 10-bit RGGB] (/base/soc/i2c0mux/i2c@1/imx219@10)
1 : uvc [640x480] (/base/scb/pcie@7d500000/pci@0,0/usb@0,0-1.3:1.0-0c45:6366)
"""


def jpeg(w=640, h=480, top=(200, 30, 30), bottom=(30, 30, 200)):
    from PIL import Image
    im = Image.new("RGB", (w, h), bottom)
    im.paste(top, (0, 0, w, h // 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


RED, GREEN, BLUE, WHITE = (220, 30, 30), (30, 200, 30), (30, 30, 220), (240, 240, 240)


def corners(w=1600, h=1200):
    """A photo with a colour in each quarter: red and green above, blue and white below"""
    from PIL import Image
    im = Image.new("RGB", (w, h), WHITE)
    im.paste(RED, (0, 0, w // 2, h // 2))
    im.paste(GREEN, (w // 2, 0, w, h // 2))
    im.paste(BLUE, (0, h // 2, w // 2, h))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def seen(im, box=None):
    """The colours in the quarters of a picture, or of a part of it: upper left, upper right, lower left, lower right"""
    x0, y0, x1, y1 = box or (0, 0) + im.size
    out = []
    for x, y in ((1, 1), (3, 1), (1, 3), (3, 3)):
        px = im.convert("RGB").getpixel((x0 + (x1 - x0) * x // 4, y0 + (y1 - y0) * y // 4))
        out.append(min((RED, GREEN, BLUE, WHITE), key=lambda c: sum(abs(a - b) for a, b in zip(px, c))))
    return tuple(out)


AS_TAKEN = (RED, GREEN, BLUE, WHITE)
TURNED = {0: AS_TAKEN, 90: (BLUE, RED, WHITE, GREEN), 180: (WHITE, BLUE, GREEN, RED), 270: (GREEN, WHITE, RED, BLUE)}


def busy(seed, w=1600, h=1200):
    """A photo that is nothing but fine detail, as one of grass or gravel is: its bytes don't shrink away, on a
    sheet's small thumbnail either (grains a twentieth of that one's width)"""
    import numpy as np
    from PIL import Image
    grain = np.random.default_rng(seed).integers(0, 256, (h // 20, w // 20, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(grain).resize((w, h), Image.NEAREST).save(buf, "JPEG", quality=85)
    return buf.getvalue()


class Cam:
    """The camera's programs as camera.py runs them: rpicam-still (listing, taking) and ffmpeg (a webcam's frame)"""

    def __init__(self, listing=PI5, picture=None):
        self.listing, self.picture = listing, picture or jpeg(1600, 1200)
        self.calls = []
        self.fail = lambda cmd: False       # which commands don't work

    def __call__(self, cmd, timeout):
        self.calls.append(tuple(cmd))
        if "--list-cameras" in cmd:
            return 0, self.listing
        if self.fail(cmd):
            return 1, "ERROR: *** the camera said no ***"
        out = cmd[cmd.index("--output") + 1] if "--output" in cmd else cmd[-1]
        with open(out, "wb") as f:
            f.write(self.picture)
        return 0, ""


# What rpicam-vid is to the live view: JPEGs one after another on stdout till it is told to stop, then those it had yet
# to write, and its last words on stderr. How it goes is in its folder (how): well; it won't start; it can't do what is
# asked first (an older one, or a webcam); it goes after five pictures; it gives none; it won't stop
PROGRAM = """
import os, signal, sys, time
folder = sys.argv[1]
def note(word):
    with open(os.path.join(folder, "log"), "a") as f:
        f.write(word + chr(10))
with open(os.path.join(folder, "how")) as f:
    how = f.read()
pictures = [open(os.path.join(folder, "%d.jpg" % k), "rb").read() for k in range(3)]
stop = []
signal.signal(signal.SIGINT, signal.SIG_IGN if how == "deaf" else lambda *a: stop.append(1))
note("on")
if how == "broken" or how == "older" and ("--mode" in sys.argv or "-video_size" in sys.argv):
    sys.exit("something on the way" + chr(10) + "ERROR: *** it won't start ***")
def give(k):
    if how != "mute":
        sys.stdout.buffer.write(pictures[k % 3])
        sys.stdout.buffer.flush()
k = 0
while not stop and not (how == "goes" and k == 5):
    give(k)
    k += 1
    time.sleep(0.02)
for k in range(3):
    give(k)
note("off")
if how == "goes":
    sys.exit("ERROR: *** it has gone ***")
"""


def webcam(folder, n, name="GENERAL - UVC", bus="usb", index="0"):
    d = os.path.join(folder, "video4linux", "video%d" % n)
    os.makedirs(os.path.join(d, "device"))
    os.makedirs(os.path.join(folder, "bus", bus), exist_ok=True)
    os.symlink(os.path.join(folder, "bus", bus), os.path.join(d, "device", "subsystem"))
    for f, text in (("name", name), ("index", index)):
        with open(os.path.join(d, f), "w") as fh:
            fh.write(text + "\n")


class TestAsking(unittest.TestCase):
    def test_what_a_message_asks(self):
        for text, want in (("PHOTO", ("new", None, "")), ("photo", ("new", None, "")), (" Photo! ", ("new", None, "")),
                           ("PIC", ("new", None, "")), ("picture", ("new", None, "")),
                           ("PHOTO PD120", ("new", None, "pd120")), ("photo pd 120", ("new", None, "pd120")),
                           ("Photo PD-120", ("new", None, "pd120")), ("PHOTO ROBOT36", ("new", None, "robot36")),
                           ("photo robot 36", ("new", None, "robot36")), ("PHOTO ROBOT", ("new", None, "robot36")),
                           ("PHOTO SCOTTIE1", ("new", None, "scottie1")), ("photo scottie", ("new", None, "scottie1")),
                           ("PHOTO MARTIN 1", ("new", None, "martin1")), ("PHOTO SSTV", ("new", None, "sstv")),
                           ("photo dmr", ("new", None, "dmr")), ("PHOTO LINK", ("new", None, "link")),
                           ("PHOTO @37.7870S 175.2793E", ("new", None, "")),       # a radio's position added to it
                           ("photo pd120 @37.7870S 175.2793E", ("new", None, "pd120")),
                           ("PHOTO 17", ("get", 17, "")), ("photo #17", ("get", 17, "")), ("Pic 3", ("get", 3, "")),
                           ("PHOTO 17 PD120", ("get", 17, "pd120")), ("photo 17 pd 120", ("get", 17, "pd120")),
                           ("PHOTO 17 LINK", ("get", 17, "link")), ("PHOTO 36", ("get", 36, "")),
                           ("LIST", ("list", 1, "")), ("list", ("list", 1, "")), ("List!", ("list", 1, "")),
                           ("LIST 2", ("list", 2, "")), ("LIST DMR", ("list", 1, "dmr")),
                           ("list 3 pd 120", ("list", 3, "pd120")), ("LIST SSTV", ("list", 1, "sstv"))):
            with self.subTest(text=text):
                self.assertEqual(camera.parse(text), want)

    def test_what_is_only_talk(self):
        for text in ("", None, "Photo of the hut came out well", "Nice photo", "PHOTO PLEASE NOW THANKS",
                     "PHOTO FAX", "send a photo", "PHOTO 1 2 3", "73", "PHOTO 0", "LIST FAX", "LIST 2 PD 120 NOW",
                     "LISTEN", "LIST OF THINGS", "PHOTO 17 PLEASE", "PHOTOS", "PHOTOS 2"):
            with self.subTest(text=text):
                self.assertIsNone(camera.parse(text))

    def test_your_own_stations(self):
        self.assertTrue(camera.same_owner("ZL1ABC-7", "ZL1ABC"))
        self.assertTrue(camera.same_owner("zl1abc-9", "ZL1ABC-7"))
        self.assertTrue(camera.same_owner("ZL1ABC", "ZL1ABC"))
        self.assertFalse(camera.same_owner("ZL2XYZ-9", "ZL1ABC"))
        self.assertFalse(camera.same_owner("ZL1ABCD", "ZL1ABC"))
        self.assertFalse(camera.same_owner("", ""))
        self.assertFalse(camera.same_owner(None, "ZL1ABC"))


class TestCamera(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sys = os.path.join(self.tmp.name, "video4linux")
        os.makedirs(self.sys)
        self.have = {"rpicam-still", "ffmpeg"}

    def store(self, cam):
        return camera.Store(os.path.join(self.tmp.name, "camera"), run=cam, sys_video=self.sys,
                            which=lambda n: "/usr/bin/" + n if n in self.have else None)

    def test_which_camera(self):
        self.assertEqual(camera.modules("rpicam-still", Cam(PI5)), [(0, "imx708_noir")])
        self.assertEqual(camera.modules("rpicam-still", Cam(WITH_USB)), [(0, "imx219")])     # not the webcam it lists
        self.assertEqual(camera.modules("rpicam-still", Cam("No cameras available!")), [])
        st = self.store(Cam(PI5))
        c = st.camera()
        self.assertEqual((c["kind"], c["name"], c["number"]), ("module", "imx708_noir", 0))
        st = self.store(Cam("No cameras available!"))
        self.assertIsNone(st.camera()["kind"])
        self.assertIn("No camera found", st.camera()["why"])
        webcam(self.tmp.name, 0, "pispbe-output0", bus="platform")       # a Pi 5's own video nodes: not a webcam
        webcam(self.tmp.name, 3, "GENERAL - UVC: meta", index="1")       # a webcam's second node
        self.assertIsNone(st.camera(again=True)["kind"])
        self.assertIsNone(st.camera()["kind"])
        webcam(self.tmp.name, 2)
        self.assertIsNone(st.camera()["kind"])                           # asked every 20 s, not at every look
        c = st.camera(again=True)
        self.assertEqual((c["kind"], c["name"], c["device"]), ("usb", "GENERAL - UVC", "/dev/video2"))
        self.have.discard("ffmpeg")
        self.assertIn("ffmpeg", st.camera(again=True)["why"])
        self.have = {"libcamera-still"}                                   # an older system's name for it
        st = self.store(Cam(PI5))
        self.assertEqual(st.camera()["tool"], "/usr/bin/libcamera-still")

    def test_a_module_before_a_webcam(self):
        webcam(self.tmp.name, 0)
        self.assertEqual(self.store(Cam(PI5)).camera()["kind"], "module")

    def test_a_photo_with_the_module(self):
        cam = Cam(PI5)
        st = self.store(cam)
        cid = st.take()
        take = cam.calls[-1]
        self.assertEqual(take[:3], ("/usr/bin/rpicam-still", "--nopreview", "--camera"))
        for word in ("--autofocus-on-capture", "--width", "1600", "--height", "1200"):
            self.assertIn(word, take)
        from PIL import Image
        with Image.open(st.path(cid)) as im:
            self.assertEqual(im.size, (1600, 1200))
        with Image.open(st.path(cid, "_t")) as im:
            self.assertEqual(max(im.size), 360)
        p = st.list()[0]
        self.assertEqual((p["id"], p["n"], p["by"], p["who"], p["camera"]), (cid, 1, "page", None, "imx708_noir"))
        self.assertLess(abs(p["t"] - time.time()), 5)
        self.assertFalse(os.path.exists(os.path.join(st.folder, "new.jpg")))
        st.take(by="asked", who="ZL1ABC-7")
        self.assertEqual([(p["by"], p["who"]) for p in st.list()], [("asked", "ZL1ABC-7"), ("page", None)])

    def test_a_module_that_cannot_focus(self):
        cam = Cam(PI5)
        cam.fail = lambda cmd: "--autofocus-on-capture" in cmd
        st = self.store(cam)
        st.take()
        self.assertIn("--autofocus-on-capture", cam.calls[-2])
        self.assertNotIn("--autofocus-on-capture", cam.calls[-1])       # taken without

    def test_a_photo_with_a_webcam(self):
        webcam(self.tmp.name, 1)
        cam = Cam("No cameras available!", jpeg(640, 480))
        cam.fail = lambda cmd: "1280x720" in cmd                        # it has no such size: its own, then
        st = self.store(cam)
        cid = st.take()
        self.assertEqual(cam.calls[-1][:7], ("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "v4l2"))
        self.assertIn("/dev/video1", cam.calls[-1])
        self.assertNotIn("-video_size", cam.calls[-1])
        self.assertIn("-video_size", cam.calls[-2])
        from PIL import Image
        with Image.open(st.path(cid)) as im:
            self.assertEqual(im.size, (640, 480))
            self.assertGreater(im.getpixel((320, 100))[0], 150)         # red at the top

    def stands(self, st, cid, kind="", turn=None):
        """A photo as it is handed out: its size, and the colours in its quarters"""
        from PIL import Image
        with Image.open(io.BytesIO(st.photo(cid, kind, turn))) as im:
            return im.size, seen(im)

    def test_turned_by_quarters(self):
        """To the right a tap, always from the photo as it was taken, its thumbnail with it"""
        for usb in (False, True):
            with self.subTest(usb=usb):
                if usb:
                    webcam(self.tmp.name, 1)
                cam = Cam("No cameras available!" if usb else PI5, corners())
                st = self.store(cam)
                cid = st.take()
                taken = st.photo(cid)
                with open(st.path(cid), "rb") as f:
                    self.assertEqual(f.read(), taken)
                self.assertEqual(self.stands(st, cid), ((1600, 1200), AS_TAKEN))
                for turn, size, small in ((90, (1200, 1600), (270, 360)), (180, (1600, 1200), (360, 270)),
                                          (270, (1200, 1600), (270, 360))):
                    self.assertEqual(st.turn(cid), turn)
                    self.assertEqual(self.stands(st, cid), (size, TURNED[turn]))
                    self.assertEqual(self.stands(st, cid, "_t"), (small, TURNED[turn]))
                    p = st.list()[0]
                    self.assertEqual((p["turn"], (p["w"], p["h"]), p["upright"]), (turn, size, turn != 180))
                    self.assertEqual(p["bytes"], len(taken))
                self.assertEqual(st.turn(cid), 0)
                self.assertEqual(st.photo(cid), taken)                  # all the way round: the very photo
                self.assertEqual(self.stands(st, cid, turn=270), ((1200, 1600), TURNED[270]))      # or as asked for
                self.assertEqual(self.stands(st, cid, turn=45), ((1600, 1200), AS_TAKEN))
                st.delete(cid)
                with self.assertRaisesRegex(ValueError, "gone"):
                    st.turn(cid)
                with self.assertRaisesRegex(ValueError, "gone"):
                    st.photo(cid)
        self.assertFalse(any("--rotation" in c for c in cam.calls))

    def test_new_photos_turned(self):
        st = self.store(Cam(PI5, corners()))
        first = st.take()
        st.set_settings({"turn": 270})
        cid = st.take(by="asked", who="ZL1ABC-7")                       # one asked for over the air too
        self.assertEqual(self.stands(st, cid), ((1200, 1600), TURNED[270]))
        self.assertEqual(self.stands(st, first)[1], AS_TAKEN)           # those there were stay as they are
        self.assertEqual([(p["turn"], p["upright"]) for p in st.list()], [(270, True), (0, False)])

    def test_the_newest_photo_takes_new_ones_with_it(self):
        """It shows how the camera sits: turned until it stands right, the next one does too"""
        st = self.store(Cam(PI5, corners()))
        old, new = st.take(), st.take()
        st.turn(new)
        self.assertEqual(st.settings()["turn"], 90)
        st.turn(old)                                                    # an older one: that photo alone
        st.turn(old)
        self.assertEqual((st.settings()["turn"], st.list()[1]["turn"]), (90, 180))
        for _ in range(3):
            st.turn(new)
        self.assertEqual((st.settings()["turn"], st.list()[0]["turn"]), (0, 0))        # all the way round
        st.set_settings({"turn": 180})                                  # the camera moved since the newest was taken
        st.turn(new)
        self.assertEqual((st.settings()["turn"], st.list()[0]["turn"]), (180, 90))     # that photo alone
        self.assertEqual(st.list()[0]["id"], new)
        self.assertEqual(self.stands(st, st.take())[1], TURNED[180])

    def test_no_photo(self):
        st = self.store(Cam("No cameras available!"))
        with self.assertRaisesRegex(ValueError, "No camera found"):
            st.take()
        cam = Cam(PI5)
        cam.fail = lambda cmd: True
        st = self.store(cam)
        with self.assertRaisesRegex(ValueError, r"imx708_noir\) didn't take a photo: ERROR: \*\*\* the camera said no"):
            st.take()
        self.assertEqual(st.list(), [])
        cam = Cam(PI5, b"not a picture at all")
        with self.assertRaisesRegex(ValueError, "isn't a photo"):
            self.store(cam).take()
        st = self.store(Cam(PI5))
        st._busy.acquire()                                              # one being taken
        with self.assertRaisesRegex(ValueError, "already"):
            st.take()
        st._busy.release()
        st.take()

    def test_kept_and_deleted(self):
        st = self.store(Cam(PI5, jpeg(320, 240)))
        with mock.patch.object(camera, "KEEP", 3):
            ids = []
            for k in range(5):
                with mock.patch.object(camera.time, "time", lambda k=k: 1_800_000_000.0 + k):
                    ids.append(st.take())
        self.assertEqual([p["id"] for p in st.list()], ids[:1:-1])      # the newest three, the newest first
        with self.assertRaisesRegex(ValueError, "gone"):
            st.path(ids[0])
        for bad in ("", "../../etc/passwd", "new", "0" * 11, None):
            with self.assertRaises(ValueError):
                st.path(bad)
        st.delete(ids[4])
        self.assertEqual([p["id"] for p in st.list()], [ids[3], ids[2]])
        self.assertEqual(sorted(os.listdir(st.folder)), sorted(
            ["asked.json"] + [i + end for i in (ids[2], ids[3]) for end in (".jpg", "_t.jpg", ".json")]))

    def test_numbers(self):
        """Counted up from 1 and never used twice: a number means the photo it meant when the list was sent"""
        st = self.store(Cam(PI5, jpeg(320, 240)))
        ids = [st.take() for _ in range(4)]
        self.assertEqual([p["n"] for p in st.list()], [4, 3, 2, 1])
        self.assertEqual(st.find(2), ids[1])
        st.delete(ids[3])
        st.delete(ids[1])
        self.assertEqual(st.take(), st.find(5))                         # not 4 again, nor 2
        self.assertEqual([p["n"] for p in st.list()], [5, 3, 1])
        for gone in (2, 4, 6, 0, None):
            with self.assertRaisesRegex(ValueError, "there is no photo"):
                st.find(gone)
        os.remove(os.path.join(st.folder, ids[0] + ".json"))            # its note lost: numbered again, as new
        self.assertEqual(sorted(p["n"] for p in st.list()), [3, 5, 6])
        self.assertEqual(st.find(6), ids[0])
        self.assertEqual(sorted(p["n"] for p in st.list()), [3, 5, 6])  # and keeps it
        os.remove(os.path.join(st.folder, "asked.json"))                # the count itself lost: on from above them all
        self.assertEqual(st.take(), st.find(7))
        self.assertEqual(sorted(p["n"] for p in st.list()), [3, 5, 6, 7])

    def test_numbers_with_two_at_once(self):
        """What is written beside the count (what was asked for, what was looked at) never takes a number back"""
        import threading
        st = self.store(Cam(PI5, jpeg(320, 240)))
        got, stop = [], threading.Event()

        def notes():
            while not stop.is_set():
                st.log(how="aprs", who="ZL1ABC-9", text="PHOTO", did="a new photo")
                st.set_seen({"aprs": len(got)})
        t = threading.Thread(target=notes)
        t.start()
        try:
            for _ in range(40):
                got.append(st._number())
        finally:
            stop.set()
            t.join()
        self.assertEqual(got, list(range(1, 41)))

    def test_the_sheet(self):
        st = self.store(Cam(PI5, jpeg(640, 480)))
        with self.assertRaisesRegex(ValueError, "no photos kept"):
            st.sheet(1, (640, 496), (4, 4))
        for k in range(20):
            with mock.patch.object(camera.time, "time", lambda k=k: 1_800_000_000.0 + k):
                st.take()
        im, info = st.sheet(1, (640, 496), (4, 4), "ZL1ABC")            # PD 120's: sixteen, the newest first
        self.assertEqual(info, {"page": 1, "pages": 2, "numbers": list(range(20, 4, -1))})
        self.assertEqual(im.size, (640, 496))
        self.assertGreater(im.getpixel((240, 30))[0], 150)              # a thumbnail's red top, in the first row
        self.assertGreater(im.getpixel((240, 100))[2], 150)             # and its blue bottom
        self.assertLess(max(im.getpixel((630, 490))), 60)               # the line at the bottom: dark
        im, info = st.sheet(2, (640, 496), (4, 4))
        self.assertEqual(info, {"page": 2, "pages": 2, "numbers": [4, 3, 2, 1]})
        self.assertLess(max(im.getpixel((400, 300))), 60)               # nothing in the places left over
        for bad in (0, 3):
            with self.assertRaisesRegex(ValueError, "no sheet %d, there are 2" % bad):
                st.sheet(bad, (640, 496), (4, 4))
        im, info = st.sheet(1, (320, 240), (3, 3))                      # another SSTV mode's: nine
        self.assertEqual((im.size, info), ((320, 240), {"page": 1, "pages": 3, "numbers": list(range(20, 11, -1))}))
        im, info = st.sheet(3, camera.sheet_size(160, (2, 1)), (2, 1), "ZL1ABC")     # as data, two to a sheet
        self.assertEqual((im.size, info), ((160, 74), {"page": 3, "pages": 10, "numbers": [16, 15]}))

    def test_a_sheet_softened(self):
        """Blurred thumbnails (photos of nothing but fine detail, to fit a way's bytes): the numbers as sharp"""
        st = self.store(Cam(PI5, busy(1)))
        for _ in range(2):
            st.take()
        size = camera.sheet_size(160, (2, 1))
        sharp, soft = st.sheet(1, size, (2, 1))[0], st.sheet(1, size, (2, 1), soft=2.2)[0]

        def rough(im, box):
            """How much one pixel differs from the next, across a part of it"""
            px = im.crop(box).convert("L").tobytes()
            return sum(abs(a - b) for a, b in zip(px, px[1:])) / len(px)
        self.assertGreater(rough(sharp, (30, 20, 78, 58)), 4 * rough(soft, (30, 20, 78, 58)))    # the photo itself
        white = [(x, y) for x in range(4, 26) for y in range(2, 18) if min(sharp.getpixel((x, y))) > 240]
        self.assertGreater(len(white), 20)                              # the number's own pixels: white in both
        self.assertTrue(all(min(soft.getpixel(xy)) > 240 for xy in white))

    def test_upside_down_from_before(self):
        """The switch there was, before a photo could be turned by quarters: kept as half a turn"""
        st = self.store(Cam(PI5, corners()))
        os.makedirs(st.folder)
        for flip, turn in ((True, 180), (False, 0)):
            with open(os.path.join(st.folder, "settings.json"), "w") as f:
                json.dump({"flip": flip, "ask": True, "ask_mode": "pd120", "ask_size": "small"}, f)
            self.assertEqual(st.settings(), {"turn": turn, "ask": True, "ask_mode": "pd120", "ask_size": "small"})
        with open(os.path.join(st.folder, "settings.json"), "w") as f:
            json.dump({"flip": True}, f)
        self.assertEqual(self.stands(st, st.take())[1], TURNED[180])
        st.set_settings({"turn": 90})                                   # and gone once it is set anew
        with open(os.path.join(st.folder, "settings.json")) as f:
            self.assertEqual(json.load(f), {"turn": 90, "ask": False, "ask_mode": "robot36", "ask_size": "medium"})

    def test_a_photo_whose_note_is_lost(self):
        """How far it was turned went with the note: as the camera gave it again, and which way it stands, from it"""
        st = self.store(Cam(PI5, corners(480, 640)))                    # (a camera whose own picture is upright)
        cid = st.take()
        st.turn(cid)
        self.assertEqual((st.list()[0]["turn"], st.list()[0]["upright"]), (90, False))
        os.remove(os.path.join(st.folder, cid + ".json"))
        self.assertEqual((st.list()[0]["turn"], st.list()[0]["upright"]), (0, True))
        self.assertEqual((st.list()[0]["w"], st.list()[0]["h"]), (480, 640))
        self.assertEqual(self.stands(st, cid), ((480, 640), AS_TAKEN))
        with open(os.path.join(st.folder, cid + ".json"), "w") as f:
            json.dump({"n": 1, "turn": "sideways"}, f)
        self.assertEqual(self.stands(st, cid)[1], AS_TAKEN)

    def test_a_sheet_of_upright_photos(self):
        """Its places stand upright too, each photo filling its own; one that lies is all there, under its number"""
        st = self.store(Cam(PI5, corners()))
        for k in range(9):
            with mock.patch.object(camera.time, "time", lambda k=k: 1_800_000_000.0 + k):
                st.set_settings({"turn": 90 if k else 0})               # the first taken lies, the others stand
                st.take()
        self.assertTrue(camera.mostly_upright(st.list()))
        self.assertEqual(camera.grid_sstv(320, True), (4, 2))
        im, info = st.sheet(1, (320, 240), (4, 2))
        self.assertEqual(info, {"page": 1, "pages": 2, "numbers": list(range(9, 1, -1))})
        for x, y in ((0, 0), (240, 113)):                               # places 80 by 113
            self.assertEqual(seen(im, (x, y, x + 80, y + 113)), TURNED[90])
        im, info = st.sheet(3, camera.sheet_size(300, (2, 2), True), (2, 2))
        self.assertEqual((im.size, info["numbers"]), ((300, 414), [1]))         # 150 by 200 each, and the line
        self.assertEqual(seen(im, (1, 88, 149, 199)), AS_TAKEN)         # the one that lies: at the bottom, whole
        above = im.crop((0, 0, 150, 86)).convert("L")                   # and nothing above it but its number
        self.assertGreater(sum(px > 240 for px in above.crop((0, 0, 40, 40)).tobytes()), 50)
        self.assertLess(max(above.crop((40, 0, 150, 86)).tobytes()), 60)
        im, _ = st.sheet(1, (320, 240), (3, 3))                         # an upright one in a place that lies: at the
        self.assertEqual(seen(im, (50, 1, 105, 74)), TURNED[90])        # right, whole, its number beside it
        self.assertLess(max(im.getpixel((40, 60))), 60)

    def test_mostly_upright(self):
        def of(*up):
            return camera.mostly_upright([{"upright": u} for u in up])
        self.assertEqual([of(), of(True), of(False), of(True, False), of(True, True, False)],
                         [False, True, False, False, True])

    def test_how_many_to_a_sheet(self):
        self.assertEqual([camera.grid_sstv(w) for w in (320, 640)], [(3, 3), (4, 4)])
        self.assertEqual([camera.grid_sstv(w, True) for w in (320, 640)], [(4, 2), (5, 3)])
        self.assertEqual(camera.sheet_size(240, (4, 3), True), (240, 254))      # 60 by 80 each: as big as 80 by 60
        self.assertEqual([camera.grid_data(n) for n in (100, 3599, 3600, 5399, 5400, 8099, 8100, 10799, 10800, 99999)],
                         [(2, 1), (2, 1), (2, 2), (2, 2), (3, 2), (3, 2), (3, 3), (3, 3), (4, 3), (4, 3)])
        self.assertEqual(camera.sheet_size(320, (4, 3)), (320, 194))    # 80 by 60 each, and the line under them
        self.assertEqual(camera.sheet_size(640, (2, 1)), (640, 266))
        self.assertEqual([camera.sheets(n, (3, 3)) for n in (0, 1, 9, 10, 100)], [1, 1, 1, 2, 12])

    def test_settings_and_what_was_asked(self):
        st = self.store(Cam(PI5))
        self.assertEqual(st.settings(), {"turn": 0, "ask": False, "ask_mode": "robot36", "ask_size": "medium"})
        self.assertEqual(st.set_settings({"ask": 1, "ask_mode": "pd120", "ask_size": "small", "other": 5}),
                         {"turn": 0, "ask": True, "ask_mode": "pd120", "ask_size": "small"})
        for bad in ({"ask_mode": "fax"}, {"ask_size": "huge"}, {"turn": 45}, {"turn": "90"}, {"turn": None},
                    {"turn": 360}):
            with self.assertRaises(ValueError):
                st.set_settings(bad)
        with open(os.path.join(st.folder, "settings.json"), "w") as f:
            json.dump({"ask_mode": "fax", "ask": True, "turn": 45}, f)     # written by hand, wrongly
        self.assertEqual((st.settings()["ask_mode"], st.settings()["turn"]), ("robot36", 0))
        self.assertIsNone(st.seen())
        st.set_seen({"aprs": 4, "dmr": 0, "tlink": 2})
        self.assertEqual(st.seen(), {"aprs": 4, "dmr": 0, "tlink": 2})
        for k in range(camera.LOG_KEEP + 5):
            st.log(how="aprs", who="ZL1ABC-7", text="PHOTO", did="Robot 36 SSTV", n=k)
        log = st.asked()
        self.assertEqual((len(log), log[0]["n"], log[-1]["n"]), (camera.LOG_KEEP, camera.LOG_KEEP + 4, 5))
        self.assertEqual(st.seen(), {"aprs": 4, "dmr": 0, "tlink": 2})      # the log's writing keeps it
        st.set_seen(None)
        self.assertIsNone(st.seen())
        self.assertEqual(len(st.asked()), camera.LOG_KEEP)


class TestLive(unittest.TestCase):
    """The live view: PROGRAM in the place of rpicam-vid or ffmpeg"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        # Each longer than a pipe holds (64 KB), as a real one can be: the program waits in the middle of writing it
        filler = 2 * (b"\xff\xfe" + (65000).to_bytes(2, "big") + b"." * 64998)
        self.pictures = [data[:2] + filler + data[2:] for data in (jpeg(80, 60, top=c) for c in (RED, GREEN, WHITE))]
        for k, data in enumerate(self.pictures):
            with open(os.path.join(self.dir, "%d.jpg" % k), "wb") as f:
                f.write(data)
        self.how("well")
        self.have = {"rpicam-still", "rpicam-vid", "ffmpeg"}
        self.cam, self.ran = Cam(PI5), []
        self.st = camera.Store(os.path.join(self.dir, "camera"), run=self.cam, popen=self.popen,
                               sys_video=os.path.join(self.dir, "video4linux"),
                               which=lambda n: "/usr/bin/" + n if n in self.have else None)
        self.live = self.st.live
        self.set(LIVE_IDLE_S=0.5, LIVE_STUCK_S=5.0, LIVE_END_S=2.0, LIVE_TOLD_S=0.2)
        self.addCleanup(self.over)

    def set(self, **times):
        for name, value in times.items():
            p = mock.patch.object(camera, name, value)
            p.start()
            self.addCleanup(p.stop)

    def how(self, how):
        with open(os.path.join(self.dir, "how"), "w") as f:
            f.write(how)

    def popen(self, cmd, **kw):
        p = subprocess.Popen([sys.executable, "-I", "-c", PROGRAM, self.dir] + list(cmd[1:]), **kw)
        self.ran.append((list(cmd), p))
        return p

    def log(self):
        try:
            with open(os.path.join(self.dir, "log")) as f:
                return f.read().split()
        except OSError:
            return []

    def until(self, what):
        end = time.monotonic() + 10
        while not what():
            self.assertLess(time.monotonic(), end, "it didn't come to that")
            time.sleep(0.01)

    def over(self):
        self.until(lambda: not self.live._on)

    def first(self, after=None):
        """The next picture, however long the program takes to start"""
        end = time.monotonic() + 10
        while time.monotonic() < end:
            n, got = self.live.frame(after)
            if n is not None:
                return n, got
            self.assertEqual(got, "starting")
        self.fail("no picture came")

    def test_one_picture_after_another(self):
        n, data = self.first()
        self.assertIn(data, self.pictures)
        for _ in range(5):
            m, data = self.live.frame(n)
            self.assertGreater(m, n)
            self.assertIn(data, self.pictures)
            n = m
        for behind in (n - 1, 100000):                              # one picture back, or from before a restart
            self.assertGreaterEqual(self.live.frame(behind, 0)[0], n)       # the newest, at once
        cmd = self.ran[0][0]
        self.assertEqual(cmd[0], "/usr/bin/rpicam-vid")
        for word, value in (("--codec", "mjpeg"), ("--output", "-"), ("--timeout", "0"), ("--camera", "0"),
                            ("--width", "800"), ("--height", "600"), ("--mode", "1600:1200:12")):       # (as a photo)
            self.assertEqual(cmd[cmd.index(word) + 1], value, word)
        for word in ("--nopreview", "--flush"):
            self.assertIn(word, cmd)
        self.have = {"rpicam-still", "libcamera-vid"}
        self.assertEqual(self.st.live_commands(self.st.camera())[0][0], "/usr/bin/libcamera-vid")

    def test_one_program_however_many_watch(self):
        got = []

        def watch():
            n = None
            for _ in range(8):
                n = self.first(n)[0]
            got.append(n)
        threads = [threading.Thread(target=watch) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(len(got), 5)
        self.assertEqual(self.log(), ["on"])

    def test_few_wait_at_once(self):
        self.how("mute")
        threads = [threading.Thread(target=self.live.frame, args=(None, 1.5)) for _ in range(camera.LIVE_WAITING)]
        for t in threads:
            t.start()
        self.until(lambda: self.live._waiting == camera.LIVE_WAITING)
        t0 = time.monotonic()
        self.assertEqual(self.live.frame(None, 1.5), (None, "starting"))     # one more is told so at once
        self.assertLess(time.monotonic() - t0, 0.5)
        for t in threads:
            t.join(5)
        self.assertEqual(self.live._waiting, 0)

    def test_off_when_nobody_watches(self):
        n = self.first()[0]
        self.assertEqual(self.log(), ["on"])
        self.until(lambda: self.log() == ["on", "off"])
        self.over()
        self.assertIsNotNone(self.ran[0][1].poll())
        self.assertIsNone(self.live._jpeg)                          # the last picture isn't shown as what is seen now
        self.assertGreater(self.first(n)[0], n)                     # on again, its numbers counted on
        self.assertEqual(self.log(), ["on", "off", "on"])

    def test_a_photo_has_the_camera_to_itself(self):
        inside, go_on, got = threading.Event(), threading.Event(), []

        def taking(cmd):
            got.append((self.log(), self.ran[0][1].poll() is not None))
            inside.set()
            go_on.wait(10)
            return False
        self.cam.fail = taking
        n = self.first()[0]
        t = threading.Thread(target=lambda: got.append(self.st.take(by="asked", who="ZL1ABC-7")))
        t.start()
        self.assertTrue(inside.wait(10))
        self.assertEqual(got, [(["on", "off"], True)])              # the live view's program had gone by then
        self.assertEqual(self.live.frame(n, 0.1), (None, "photo"))
        self.assertEqual(self.log(), ["on", "off"])                 # and asking doesn't start it meanwhile
        go_on.set()
        self.assertGreater(self.first_after_a_photo(n), n)          # it goes on for who watches
        t.join(10)
        self.assertEqual(got[1], self.st.list()[0]["id"])
        self.assertEqual(self.log(), ["on", "off", "on"])
        self.cam.fail = lambda cmd: True
        with self.assertRaises(ValueError):
            self.st.take()
        self.assertGreater(self.first_after_a_photo(n), n)          # after one that didn't work too

    def first_after_a_photo(self, n):
        got = (None, "photo")
        end = time.monotonic() + 10
        while got[0] is None and time.monotonic() < end:
            got = self.live.frame(n)
        return got[0]

    def test_the_camera_is_not_looked_for_meanwhile(self):
        def looks():
            return sum("--list-cameras" in c for c in self.cam.calls)
        self.first()
        n = looks()
        self.assertEqual(self.st.camera(again=True)["name"], "imx708_noir")     # as it was: looking would need it
        self.assertEqual(looks(), n)
        self.over()
        self.st.camera(again=True)
        self.assertEqual(looks(), n + 1)

    def test_one_that_will_not_start(self):
        self.how("broken")
        with self.assertRaises(ValueError) as e:
            self.first()
        self.assertEqual(str(e.exception), "The camera (imx708_noir) gave no picture: ERROR: *** it won't start ***")
        self.assertEqual(["--mode" in cmd for cmd, _ in self.ran], [True, False])
        with self.assertRaises(ValueError):
            self.live.frame()                                       # somebody else who watches is told the same
        self.assertEqual(len(self.ran), 2)
        self.how("well")
        time.sleep(0.25)
        self.first()                                                # tried again later

    def test_one_too_old_for_the_mode(self):
        self.how("older")
        self.first()
        self.assertEqual(["--mode" in cmd for cmd, _ in self.ran], [True, False])

    def test_one_that_goes(self):
        self.how("goes")
        n = self.first()[0]
        with self.assertRaises(ValueError) as e:
            while True:
                n = self.live.frame(n)[0] or n
        self.assertEqual(str(e.exception), "The camera (imx708_noir) stopped: ERROR: *** it has gone ***")
        self.assertEqual(len(self.ran), 1)                          # it worked as it was asked: not tried otherwise

    def test_one_that_gives_nothing(self):
        self.set(LIVE_STUCK_S=1.0)
        self.how("mute")
        with self.assertRaises(ValueError) as e:
            self.first()
        self.assertIn("gave no picture: nothing came from it for 1 s", str(e.exception))
        self.assertTrue(all(p.poll() is not None for _, p in self.ran))

    def test_one_that_will_not_stop(self):
        self.set(LIVE_END_S=0.3)
        self.how("deaf")
        self.first()
        self.over()
        self.assertEqual(self.ran[0][1].poll(), -9)

    def test_no_camera(self):
        self.cam.listing = "No cameras available!"
        with self.assertRaises(ValueError) as e:
            self.first()
        self.assertIn("No camera found", str(e.exception))
        self.cam.listing = PI5
        self.have = {"rpicam-still"}
        time.sleep(0.25)
        self.st.camera(again=True)
        with self.assertRaises(ValueError) as e:
            self.first()
        self.assertIn("needs rpicam-vid", str(e.exception))
        self.assertEqual(self.ran, [])

    def test_a_webcam(self):
        self.cam.listing = "No cameras available!"
        webcam(self.dir, 2)
        self.first()
        cmd = self.ran[0][0]
        self.assertEqual((cmd[0], cmd[-1], cmd[cmd.index("-i") + 1]), ("ffmpeg", "-", "/dev/video2"))
        self.assertEqual(cmd[cmd.index("-video_size") + 1], "1280x720")         # as for a photo: framed the same
        self.over()
        self.how("older")
        self.first()
        self.assertEqual(["-video_size" in cmd for cmd, _ in self.ran], [True, True, False])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg isn't here")
    def test_what_ffmpeg_gives(self):
        def popen(cmd, **kw):               # its own moving picture in the place of the webcam's
            its = ["-re", "-f", "lavfi", "-i", "testsrc=s=1280x720:r=30"]
            return subprocess.Popen(cmd[:cmd.index("v4l2") - 1] + its + cmd[cmd.index("-i") + 2:], **kw)
        self.cam.listing = "No cameras available!"
        webcam(self.dir, 0)
        self.live.popen = popen
        from PIL import Image
        n, data = self.first()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            self.assertEqual(im.size, (800, 450))
        self.assertNotEqual(self.first(n)[1], data)

    def test_a_stream_taken_apart(self):
        # A comment in one that holds the bytes a picture ends and starts with
        odd = self.pictures[0][:2] + b"\xff\xfe\x00\x0b\xff\xd9\xff\xd8\xff\xd9\xff\xd8\xff" + self.pictures[0][2:]
        want = [self.pictures[1], odd, self.pictures[2]]
        stream = b"\x00\xffsomething else" + b"".join(want)
        self.assertEqual(camera.split(stream), (want, b""))
        for size in (1, 2, 3, 7, 1000):                             # however it comes
            whole, rest = [], b""
            for k in range(0, len(stream), size):
                more, rest = camera.split(rest + stream[k:k + size])
                whole += more
            self.assertEqual((whole, rest), (want, b""), size)
        half = self.pictures[0][:-1]
        self.assertEqual(camera.split(self.pictures[1] + half), ([self.pictures[1]], half))


class TestPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TROPO"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cam = Cam(PI5)
        self.have = {"rpicam-still", "ffmpeg"}
        store = camera.Store(os.path.join(self.tmp.name, "camera"), run=self.cam,
                             sys_video=os.path.join(self.tmp.name, "none"),
                             which=lambda n: "/usr/bin/" + n if n in self.have else None)
        self.sent = []
        self.status = {"sstv": {"supported": True, "open": True}, "link": {"call": "ZL1ABC-7"}}
        self.settings = dict(tropo_pi.DEFAULTS, callsign="ZL1ABC")
        for target, name, value in ((tropo_pi, "CAM", store),
                                    (tropo_pi, "bridge_status", lambda: dict(self.status)),
                                    (tropo_pi, "load_settings", lambda: dict(self.settings)),
                                    (tropo_pi.sender, "start", lambda *a, **k: self.sent.append(a)),
                                    (tropo_pi.sender, "busy", lambda: False)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        tropo_pi._cam["last"] = 0.0
        self.photos = {p["id"] for p in tropo_pi.list_photos()}
        self.wipe()
        self.addCleanup(self.wipe)              # the stores are every test's: left as they were found
        pk = tropo_pi.pkt()
        pk.put("mycall", "ZL1ABC")
        self.addCleanup(pk.put, "mycall", None)
        d = tropo_pi.dmr()
        d.set_settings({"on": True, "peer_id": "5300456"})
        self.addCleanup(d.set_settings, {"on": False, "peer_id": ""})
        t = tropo_pi.tlink_db()
        t.set_settings({"on": True, "to": "ZL1ABC-5"})
        self.addCleanup(t.set_settings, {"on": False, "to": ""})

    def wipe(self):
        for lock, db, table in ((tropo_pi.pkt_lock, tropo_pi.pkt(), "aprs"),
                                (tropo_pi.dmr_lock, tropo_pi.dmr(), "msgs"),
                                (tropo_pi.tlink_lock, tropo_pi.tlink_db(), "msgs")):
            with lock:
                db.db.execute("DELETE FROM %s" % table)
                db.db.commit()
        tropo_pi.cam_tidy(time.time() + 3600)       # the pictures made for requests
        for p in tropo_pi.list_photos():
            if p["id"] not in self.photos:
                self.c.delete("/api/photos/" + p["id"], base_url=BASE)

    # --- the page ---

    def get(self, path):
        return self.c.get(path, base_url=BASE)

    def post(self, path, body=None, code=200):
        r = self.c.post(path, json=body or {}, base_url=BASE)
        self.assertEqual(r.status_code, code, r.get_json())
        return r.get_json()

    def test_the_page(self):
        j = self.get("/api/camera").get_json()
        self.assertEqual(j["camera"], {"kind": "module", "name": "imx708_noir", "number": 0})
        self.assertEqual((j["photos"], j["asked"], j["mine"]), ([], [], "ZL1ABC"))
        self.assertEqual(j["sheets"], {"sstv": {"per": 9, "pages": 0}, "dmr": {"per": 6, "pages": 0},
                                       "tlink": {"per": 4, "pages": 0}})
        for how in ("sstv", "dmr", "tlink"):
            self.assertEqual(self.get("/camera/sheet?how=" + how).status_code, 404)     # no photos, no sheet
        self.assertEqual(j["settings"], {"turn": 0, "ask": False, "ask_mode": "robot36", "ask_size": "medium"})
        self.assertEqual(j["ready"], {"sstv": None, "dmr": None, "tlink": None})
        cid = self.post("/api/camera/take")["id"]
        j = self.get("/api/camera").get_json()
        self.assertEqual([(p["id"], p["n"]) for p in j["photos"]], [(cid, 1)])
        self.assertEqual(j["sheets"]["dmr"], {"per": 6, "pages": 1})
        r = self.get("/camera/sheet")                                   # as it would go: an SSTV picture
        self.assertEqual((r.status_code, r.mimetype, r.data[:2]), (200, "image/jpeg", b"\xff\xd8"))
        for how in ("dmr", "tlink"):                                    # or as data: the bytes themselves
            r = self.get("/camera/sheet?how=" + how)
            self.assertEqual((r.status_code, r.mimetype, r.data[:4], r.data[8:16]),
                             (200, "image/webp", b"RIFF", b"WEBPVP8 "))
        for bad in ("?page=2", "?how=dmr&page=2", "?how=fax", "?page=two"):
            self.assertEqual(self.get("/camera/sheet" + bad).status_code, 404)
        for path in ("/camera/%s.jpg" % cid, "/camera/%s/thumb.jpg" % cid):
            r = self.get(path)
            self.assertEqual((r.status_code, r.mimetype, r.data[:2]), (200, "image/jpeg", b"\xff\xd8"))
            r.close()
        self.assertEqual(self.c.delete("/api/camera/" + cid, base_url=BASE).status_code, 200)
        self.assertEqual(self.get("/camera/%s.jpg" % cid).status_code, 404)
        self.assertEqual(self.get("/camera/..%2f..%2fsettings.jpg").status_code, 404)
        self.assertEqual(self.c.delete("/api/camera/" + cid, base_url=BASE).status_code, 400)

    def test_no_camera(self):
        self.cam.listing = "No cameras available!"
        j = self.get("/api/camera?again=1").get_json()
        self.assertIsNone(j["camera"]["kind"])
        self.assertIn("No camera found", self.post("/api/camera/take", code=400)["error"])

    def test_the_live_view(self):
        picture, asked = jpeg(), []
        answers = [(7, picture), (None, "starting"), (None, "photo")]
        with mock.patch.object(tropo_pi.CAM.live, "frame", lambda n: (asked.append(n), answers.pop(0))[1]):
            r = tropo_pi.app.test_client().get("/camera/live.jpg", base_url=BASE)
            self.assertEqual((r.status_code, asked), (403, []))     # no other page switches the camera on
            r = self.get("/camera/live.jpg?after=")
            self.assertEqual((r.status_code, r.mimetype, r.headers["X-Live"], r.headers["Cache-Control"], r.data),
                             (200, "image/jpeg", "7", "no-store", picture))
            for why in ("starting", "photo"):
                r = self.get("/camera/live.jpg?after=7")
                self.assertEqual((r.status_code, r.headers["X-Live"], r.data), (204, why, b""))
        self.assertEqual(asked, [None, 7, 7])
        self.cam.listing = "No cameras available!"
        end, r = time.monotonic() + 10, None
        while (r is None or r.status_code == 204) and time.monotonic() < end:
            r = self.get("/camera/live.jpg")
        self.assertEqual(r.status_code, 400)
        self.assertIn("No camera found", r.get_json()["error"])

    def test_only_from_the_panel(self):
        other = tropo_pi.app.test_client()
        for path in ("/api/camera/take", "/api/camera/settings", "/api/camera/000000000000/send",
                     "/api/camera/000000000000/turn"):
            self.assertEqual(other.post(path, json={}, base_url=BASE).status_code, 403, path)
        self.assertEqual(other.delete("/api/camera/000000000000", base_url=BASE).status_code, 403)
        self.assertEqual(self.cam.calls, [])

    def test_settings(self):
        s = self.post("/api/camera/settings", {"turn": 180, "ask_mode": "martin1", "ask_size": "large"})["settings"]
        self.assertEqual(s, {"turn": 180, "ask": False, "ask_mode": "martin1", "ask_size": "large"})
        self.assertIn("PD 120", self.post("/api/camera/settings", {"ask_mode": "fax"}, 400)["error"])
        self.assertIn("270 degrees", self.post("/api/camera/settings", {"turn": 45}, 400)["error"])

    def test_a_photo_turned(self):
        from PIL import Image
        self.cam.picture = corners()
        cid = self.post("/api/camera/take")["id"]

        def shown(path):
            r = self.get(path)
            self.assertEqual((r.status_code, r.mimetype), (200, "image/jpeg"))
            self.assertIn("max-age=86400", r.headers["Cache-Control"])
            with Image.open(io.BytesIO(r.data)) as im:
                return im.size, seen(im)
        j = self.post("/api/camera/%s/turn" % cid)
        self.assertEqual((j["turn"], j["settings"]["turn"]), (90, 90))
        p = self.get("/api/camera").get_json()["photos"][0]
        self.assertEqual((p["id"], p["turn"], p["upright"]), (cid, 90, True))
        self.assertEqual(shown("/camera/%s.jpg" % cid), ((1200, 1600), TURNED[90]))
        self.assertEqual(shown("/camera/%s/thumb.jpg" % cid), ((270, 360), TURNED[90]))
        # What the browser keeps under an address is that picture, however far the photo has been turned since
        for turn in camera.TURNS:
            for path in ("/camera/%s.jpg?turn=%d", "/camera/%s/thumb.jpg?turn=%d"):
                self.assertEqual(shown(path % (cid, turn))[1], TURNED[turn])
        self.assertEqual(shown("/camera/%s.jpg?turn=x" % cid)[1], TURNED[90])
        self.assertIn("gone", self.post("/api/camera/aaaaaaaaaaaa/turn", code=400)["error"])

    def strip(self, pid, mode, **settings):
        """A photo as the mode's picture, and how wide the strip beside it is"""
        im = tropo_pi.picture(pid, mode, dict(self.settings, **settings))
        w, h = im.size
        dark = next(x for x in range(w) if max(im.getpixel((x, h - 3))) > 60)
        return im, dark

    def test_an_upright_photo_by_sstv(self):
        """All of it, at the right, and the words in the strip beside it, none of them over it"""
        self.cam.picture = corners()
        self.post("/api/camera/settings", {"turn": 90})
        cid = self.post("/api/camera/take")["id"]
        pid = self.post("/api/camera/%s/send" % cid, {"via": "sstv"})["photo"]
        bare = dict(callsign="", caption="", add_weather=False)
        full = dict(callsign="ZL1ABC", caption="The camera at the hut by the river", add_weather=True)
        with mock.patch.object(tropo_pi, "weather_caption", lambda: "-14.2°C  71%  1016 hPa"):
            for mode, size, strip in (("robot36", (320, 240), 140), ("scottie1", (320, 256), 128),
                                      ("martin1", (320, 256), 128), ("pd120", (640, 496), 268)):
                with self.subTest(mode=mode):
                    im, wide = self.strip(pid, mode, **full)
                    self.assertEqual((im.size, wide), (size, strip))
                    self.assertEqual(seen(im, (strip, 0) + size), TURNED[90])
                    photo = (strip, 0) + size
                    self.assertEqual(im.crop(photo).tobytes(), self.strip(pid, mode, **bare)[0].crop(photo).tobytes())
                    words = im.crop((0, 0, strip, size[1])).convert("L")
                    self.assertGreater(sum(1 for px in words.tobytes() if px > 240), 500)
                    self.assertLess(max(words.crop((0, size[1] * 9 // 10, strip, size[1])).tobytes()), 60)  # it ends
        # One that lies, and a photo from the phone, fill the picture as ever
        self.post("/api/camera/settings", {"turn": 0})
        lying = self.post("/api/camera/%s/send" % self.post("/api/camera/take")["id"], {"via": "sstv"})["photo"]
        phone = tropo_pi.add_photo(io.BytesIO(corners(1200, 1600)))
        for other in (lying, phone):
            im, wide = self.strip(other, "robot36", **bare)
            self.assertEqual((wide, seen(im)[2:]), (0, AS_TAKEN[2:]))

    def test_words_that_fit_a_strip(self):
        from PIL import Image, ImageDraw, ImageFont
        d = ImageDraw.Draw(Image.new("RGB", (10, 10)))

        def fit(*lines, room=126):
            got = tropo_pi.in_strip(d, list(lines), room)
            for text, size in got:
                self.assertLessEqual(d.textlength(text, font=ImageFont.truetype(tropo_pi.FONT, size)), room, text)
            return got
        self.assertEqual(fit(("ZL1ABC", 20)), [("ZL1ABC", 20)])
        (call, size), = fit(("ZL1ABC", 34))                             # a word too wide: smaller
        self.assertEqual((call, 26 < size < 34), ("ZL1ABC", True))
        got = fit(("Hut camera at the river", 18))
        self.assertEqual((" ".join(t for t, _ in got), len(got) > 1, {z for _, z in got}),
                         ("Hut camera at the river", True, {18}))
        got = [t for t, _ in fit(("-14.2°C  71%  1016 hPa", 18))]
        self.assertEqual(("  ".join(got), "1016 hPa" in got[-1]), ("-14.2°C  71%  1016 hPa", True))     # never torn
        self.assertEqual(fit(("14.2°C  71%  1016 hPa", 18), room=400), [("14.2°C  71%  1016 hPa", 18)])
        self.assertEqual(fit((" ", 18), (" Hut ", 18), ("", 18)), [("Hut", 18)])        # a caption of spaces

    def test_how_big_it_is(self):
        """On the Pi, and each way: what the page says before a photo is sent"""
        self.post("/api/camera/%s/turn" % self.post("/api/camera/take")["id"])
        j = self.get("/api/camera").get_json()
        p = j["photos"][0]
        self.assertEqual((p["w"], p["h"], p["bytes"]), (1200, 1600, os.path.getsize(tropo_pi.CAM.path(p["id"]))))
        for size in camera.SIZES:
            self.post("/api/camera/settings", {"ask_size": size})
            data = self.get("/api/camera").get_json()["data"]
            for via, page in (("dmr", "/api/dmr"), ("tlink", "/api/tlink")):        # the same as that way's own page
                self.assertEqual(data[via], self.get(page).get_json()["limits"]["photo"][size])
        with open(os.path.join(os.path.dirname(tropo_pi.__file__), "panel.html"), encoding="utf-8") as f:
            page = f.read()
        biggest = max((tropo_pi.MODES[m][0].WIDTH, tropo_pi.MODES[m][0].HEIGHT) for m in tropo_pi.SEND_MODES)
        self.assertIn("By SSTV<small>up to %d × %d</small>" % biggest, page)

    def test_a_photo_of_nothing_but_fine_detail_goes_at_every_size(self):
        """Leaves, gravel: small, but never refused, upright or lying (an upright one was, for being as wide)"""
        from PIL import Image
        self.cam.picture = busy(3)
        cid = self.post("/api/camera/take")["id"]
        for upright in (False, True):
            for via, sizes in (("dmr", tropo_pi.DMR_PHOTO), ("tlink", tropo_pi.TLINK_PHOTO)):
                for size, most in sizes:
                    with self.subTest(via=via, size=size, upright=upright):
                        self.wipe()
                        sent = self.post("/api/camera/%s/send" % cid, {"via": via, "size": size})
                        self.assertLessEqual(sent["bytes"], most)
                        db, lock = (tropo_pi.dmr(), tropo_pi.dmr_lock) if via == "dmr" else \
                            (tropo_pi.tlink_db(), tropo_pi.tlink_lock)
                        with Image.open(io.BytesIO(self.queued(db, lock)[0][1])) as im:
                            self.assertEqual(im.height > im.width, upright)
                            self.assertGreaterEqual(max(im.size), 120)
            self.post("/api/camera/%s/turn" % cid)

    def test_an_upright_photo_as_data(self):
        """Upright at the other end as well: turned before it is shrunk"""
        from PIL import Image
        self.cam.picture = corners()
        cid = self.post("/api/camera/take")["id"]
        self.post("/api/camera/%s/turn" % cid)
        for via, db, lock in (("dmr", tropo_pi.dmr(), tropo_pi.dmr_lock),
                              ("tlink", tropo_pi.tlink_db(), tropo_pi.tlink_lock)):
            self.post("/api/camera/%s/send" % cid, {"via": via, "size": "small"})
            (_, blob), = self.queued(db, lock)
            with Image.open(io.BytesIO(blob)) as im:
                self.assertEqual((round(im.width * 4 / im.height, 2), seen(im)), (3, TURNED[90]))
        j = self.post("/api/camera/%s/send" % cid, {"via": "mail"})
        self.addCleanup(self.c.delete, "/api/mail/draft", base_url=BASE)
        self.assertGreater(j["draft"]["atts"][-1]["h"], j["draft"]["atts"][-1]["w"])

    def test_sent_on(self):
        cid = self.post("/api/camera/take")["id"]
        send = "/api/camera/%s/send" % cid
        pid = self.post(send, {"via": "sstv"})["photo"]        # among Send a picture's photos: its mode picked there
        self.assertIn(pid, [p["id"] for p in self.get("/api/photos").get_json()["photos"]])
        self.assertEqual(self.sent, [])
        j = self.post(send, {"via": "dmr", "size": "small"})
        self.assertEqual((j["kind"], j["state"], j["peer"], j["ftype"]),
                         ("file", "queued", 5300456, dmr_link.KIND_PHOTO))
        self.assertLessEqual(j["bytes"], 4000)
        j = self.post(send, {"via": "tlink"})
        self.assertEqual((j["kind"], j["state"], j["peer"], j["name"][-5:]),
                         ("file", "queued", "ZL1ABC-5", ".webp"))
        self.assertIn("Small, medium or large", self.post(send, {"via": "dmr", "size": "vast"}, 400)["error"])
        self.assertIn("By SSTV", self.post(send, {"via": "fax"}, 400)["error"])
        self.assertIn("gone", self.post("/api/camera/aaaaaaaaaaaa/send", {"via": "sstv"}, 400)["error"])
        tropo_pi.dmr().set_settings({"on": False})
        self.assertIn("Turn DMR data on", self.post(send, {"via": "dmr"}, 400)["error"])   # the DMR page's own check
        tropo_pi.tlink_db().set_settings({"to": ""})
        self.assertIn("which station", self.post(send, {"via": "tlink"}, 400)["error"])

    def test_into_an_email(self):
        cid = self.post("/api/camera/take")["id"]
        with tropo_pi.mail_lock:
            db = tropo_pi.mail()
            before = len(db.draft()["atts"])
        j = self.post("/api/camera/%s/send" % cid, {"via": "mail"})
        self.addCleanup(self.c.delete, "/api/mail/draft", base_url=BASE)
        atts = j["draft"]["atts"]
        self.assertEqual(len(atts), before + 1)
        self.assertEqual((atts[-1]["kind"], atts[-1]["name"][-5:]), ("photo", ".webp"))

    # --- asked for over the air ---

    def aprs(self, text, who="ZL1ABC-9", age=0.0):
        with tropo_pi.pkt_lock:
            db = tropo_pi.pkt()
            db.db.execute("INSERT INTO aprs (t, dir, station, text, state, read) VALUES (?, 'in', ?, ?, 'received', 0)",
                          (time.time() - age, who, text))
            db.db.commit()

    def answers(self):
        """The lines queued to go back by APRS: [(to, text, ack)]"""
        with tropo_pi.pkt_lock:
            return [(r["station"], r["text"], r["ack"]) for r in tropo_pi.pkt().db.execute(
                "SELECT station, text, ack FROM aprs WHERE dir = 'out' ORDER BY id")]

    def on(self):
        self.post("/api/camera/settings", {"ask": True})
        self.assertEqual(tropo_pi.cam_look(), 0)            # the first look: from here on

    def taken(self):
        return len(tropo_pi.CAM.list())

    def test_off(self):
        self.aprs("PHOTO")
        self.assertEqual(tropo_pi.cam_look(), 0)
        self.assertEqual((self.taken(), self.sent, tropo_pi.CAM.asked()), (0, [], []))

    def test_nothing_from_before_it_was_switched_on(self):
        self.aprs("PHOTO")
        self.on()
        self.assertEqual(tropo_pi.cam_look(), 0)
        self.assertEqual((self.taken(), self.sent), (0, []))
        self.post("/api/camera/settings", {"ask": False})   # off, a request comes, on again: not answered either
        self.aprs("PHOTO")
        self.on()
        self.assertEqual((self.taken(), self.sent), (0, []))

    def test_an_aprs_message_answered_by_sstv(self):
        self.on()
        self.aprs("PHOTO")
        self.assertEqual(tropo_pi.cam_look(), 1)
        self.assertEqual(self.taken(), 1)
        (kind, pid, mode), = self.sent
        self.assertEqual((kind, mode), ("picture", "robot36"))             # the mode set on the page
        self.assertTrue(os.path.exists(tropo_pi.photo_path(pid)))
        self.assertNotIn(pid, [p["id"] for p in tropo_pi.list_photos()])    # not among Send a picture's photos
        log = tropo_pi.CAM.asked()[0]
        self.assertEqual((log["how"], log["who"], log["text"], log["did"]),
                         ("aprs", "ZL1ABC-9", "PHOTO", "a new photo by Robot 36 SSTV"))
        self.assertEqual(tropo_pi.CAM.list()[0]["by"], "asked")
        self.assertEqual(self.answers(), [])                                # the picture is the answer
        self.assertEqual(tropo_pi.cam_look(), 0)                            # once
        self.assertEqual(len(self.sent), 1)

    def test_a_photo_asked_for_from_a_camera_on_its_side(self):
        """Turned with nobody at the Pi: as the page's newest photo was turned last"""
        self.cam.picture = corners()
        self.post("/api/camera/%s/turn" % self.post("/api/camera/take")["id"])
        self.on()
        self.aprs("PHOTO")
        self.assertEqual(tropo_pi.cam_look(), 1)
        im, wide = self.strip(self.sent[0][1], "robot36")
        self.assertEqual((wide, seen(im, (140, 0, 320, 240))), (140, TURNED[90]))

    def test_the_mode_asked_for(self):
        self.on()
        asks = (("photo pd120", "pd120"), ("PHOTO SCOTTIE 1", "scottie1"), ("Photo SSTV", "robot36"))
        for k, (text, mode) in enumerate(asks):
            tropo_pi._cam["last"] = 0.0
            self.aprs(text)
            tropo_pi.cam_look()
            self.assertEqual(self.sent[k][2], mode, text)

    def test_only_your_own_stations(self):
        self.on()
        self.aprs("PHOTO", who="ZL2XYZ-9")
        self.assertEqual(tropo_pi.cam_look(), 0)
        self.assertEqual((self.taken(), self.sent, self.answers()), (0, [], []))       # nothing goes on the air
        self.assertIn("not one of your own", tropo_pi.CAM.asked()[0]["error"])

    def test_talk_is_not_a_request(self):
        self.on()
        self.aprs("Photo of the hut came out well")
        self.aprs("PHOTO FAX")
        self.assertEqual(tropo_pi.cam_look(), 0)
        self.assertEqual((self.taken(), tropo_pi.CAM.asked(), self.answers()), (0, [], []))

    def test_an_old_request(self):
        self.on()
        self.aprs("PHOTO", age=tropo_pi.CAM_OLD_S + 60)     # it sat in the radio through a power cut
        self.assertEqual(tropo_pi.cam_look(), 0)
        self.assertEqual((self.taken(), self.answers()), (0, []))
        self.assertIn("too long ago", tropo_pi.CAM.asked()[0]["error"])

    def test_sstv_not_ready(self):
        self.on()
        self.status["sstv"] = {"supported": True, "open": False}       # the radio isn't on its SSTV screen
        self.aprs("PHOTO")
        tropo_pi.cam_look()
        self.assertEqual((self.taken(), self.sent), (0, []))
        self.assertEqual(self.answers(), [("ZL1ABC-9", "No photo: SSTV isn't open on the radio", 0)])
        self.settings["vox"] = True                                     # a radio that keys itself on the sound card
        self.aprs("PHOTO")
        tropo_pi.cam_look()
        self.assertEqual(len(self.sent), 1)

    def test_two_in_a_hurry(self):
        self.on()
        self.aprs("PHOTO")
        tropo_pi.cam_look()
        self.aprs("PHOTO")
        tropo_pi.cam_look()
        self.assertEqual((self.taken(), len(self.sent)), (1, 1))
        self.assertEqual(self.answers(), [("ZL1ABC-9", "No photo: busy, ask again in a minute", 0)])

    def test_no_camera_says_so_in_a_line_that_fits(self):
        self.on()
        self.cam.listing = "No cameras available!"
        tropo_pi.CAM.camera(again=True)
        self.aprs("PHOTO")
        tropo_pi.cam_look()
        (to, text, ack), = self.answers()
        self.assertTrue(text.startswith("No photo: No camera found"))
        self.assertLessEqual(len(text), 67)

    def test_over_dmr_data(self):
        self.on()
        d = tropo_pi.dmr()
        with tropo_pi.dmr_lock:
            d.add("in", 5300999, "text", "received", text="PHOTO")         # not your other station: not looked at
            d.add("in", 5300456, "text", "received", text="photo")
        self.assertEqual(tropo_pi.cam_look(), 1)
        with tropo_pi.dmr_lock:
            out = [m for m in d.list(50) if m["dir"] == "out"]
        self.assertEqual([(m["kind"], m["state"], m["peer"], m["ftype"]) for m in out],
                         [("file", "queued", 5300456, dmr_link.KIND_PHOTO)])
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "a new photo by DMR data")
        self.assertEqual(self.sent, [])
        tropo_pi._cam["last"] = 0.0
        d.set_settings({"on": False})                                       # asked for by APRS, to come by DMR data
        self.aprs("PHOTO DMR")
        tropo_pi.cam_look()
        self.assertEqual(self.answers(), [("ZL1ABC-9", "No photo: DMR data is off", 0)])

    def test_over_the_70_cm_link(self):
        self.on()
        t = tropo_pi.tlink_db()
        with tropo_pi.tlink_lock:
            t.add("in", "ZL2XYZ", "text", "received", text="PHOTO", bytes=5)
            t.add("in", "ZL1ABC-5", "text", "received", text="PHOTO", bytes=5)
        self.assertEqual(tropo_pi.cam_look(), 1)
        with tropo_pi.tlink_lock:
            out = [m for m in t.list(50) if m["dir"] == "out"]
        self.assertEqual([(m["kind"], m["state"], m["peer"]) for m in out], [("file", "queued", "ZL1ABC-5")])
        self.assertEqual([e.get("did") or e["error"] for e in tropo_pi.CAM.asked()],
                         ["a new photo by the 70 cm link", "not one of your own stations: nothing sent"])
        tropo_pi._cam["last"] = 0.0
        self.aprs("PHOTO SSTV", who="ZL1ABC-5")                             # by APRS, to come by the link
        self.aprs("PHOTO LINK", who="ZL1ABC-5")
        tropo_pi._cam["last"] = 0.0
        tropo_pi.cam_look()
        with tropo_pi.tlink_lock:
            self.assertEqual(len([m for m in t.list(50) if m["dir"] == "out" and m["kind"] == "file"]), 1)

    def ask(self, text, **kw):
        tropo_pi._cam["last"] = 0.0
        self.aprs(text, **kw)
        return tropo_pi.cam_look()

    def test_the_list_asked_for(self):
        from PIL import Image
        self.on()
        self.assertEqual(self.ask("LIST"), 1)
        self.assertEqual(self.answers(), [("ZL1ABC-9", "No list: no photos kept on the Pi", 0)])
        for _ in range(10):
            tropo_pi.CAM.take()
        self.cam.calls.clear()
        self.assertEqual(self.ask("LIST"), 1)
        (kind, pid, mode), = self.sent
        self.assertEqual((kind, mode, self.cam.calls), ("picture", "robot36", []))      # no photo taken for it
        with Image.open(tropo_pi.photo_path(pid)) as im:
            self.assertEqual(im.size, (320, 240))                           # the mode's own size: nine to a sheet
        out = tropo_pi.picture(pid, mode, dict(self.settings, caption="Hello", add_weather=False))
        with Image.open(tropo_pi.photo_path(pid)) as im:
            self.assertEqual(out.convert("RGB").tobytes(), im.convert("RGB").tobytes())    # nothing written over it
        self.assertNotIn(pid, [p["id"] for p in tropo_pi.list_photos()])
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "sheet 1 of 2 by Robot 36 SSTV")
        self.assertEqual(self.ask("list 2"), 1)                             # the tenth, on the next
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "sheet 2 of 2 by Robot 36 SSTV")
        self.assertEqual(self.ask("list pd120"), 1)                         # PD 120 is big enough for sixteen
        self.assertEqual(self.sent[-1][2], "pd120")
        with Image.open(tropo_pi.photo_path(self.sent[-1][1])) as im:
            self.assertEqual(im.size, (640, 496))
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "sheet 1 of 1 by PD 120 SSTV")
        self.assertEqual(self.ask("list 2 pd120"), 1)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.answers()[-1], ("ZL1ABC-9", "No list: no sheet 2, there is 1", 0))
        self.assertEqual(self.ask("LIST 9"), 1)
        self.assertEqual(self.answers()[-1], ("ZL1ABC-9", "No list: no sheet 9, there are 2", 0))

    def queued(self, db, lock):
        """The files waiting to go that way: [(its name, its bytes)]"""
        with lock:
            out = [m for m in db.list(50) if m["dir"] == "out" and m["kind"] == "file"]
        files = []
        for m in sorted(out, key=lambda m: m["id"]):
            with open(db.path(m["file"]), "rb") as f:
                files.append((m["name"], f.read()))
        return files

    def test_the_list_as_data(self):
        """Over DMR data and the link: the sheet's own bytes, made to the size picked, and queued as they are"""
        from PIL import Image
        self.on()
        for _ in range(10):
            tropo_pi.CAM.take()
        d, t = tropo_pi.dmr(), tropo_pi.tlink_db()
        with mock.patch.object(tropo_pi, "cam_sheet", wraps=tropo_pi.cam_sheet) as sheet:
            with tropo_pi.dmr_lock:
                d.add("in", 5300456, "text", "received", text="LIST")
            self.assertEqual(tropo_pi.cam_look(), 1)
            self.assertEqual(sheet.call_args[0], (1, "dmr", None, "medium"))
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "sheet 1 of 2 by DMR data")     # six to a sheet at medium
        (name, blob), = self.queued(d, tropo_pi.dmr_lock)
        made = tropo_pi.cam_sheet(1, "dmr", None, "medium")[0]
        self.assertEqual((name, blob), ("photos-1.webp", made))             # not made again on the way
        self.assertLessEqual(len(blob), dict(tropo_pi.DMR_PHOTO)["medium"])
        with Image.open(io.BytesIO(blob)) as im:
            self.assertEqual(im.size, camera.sheet_size(camera.SHEET_MAX, (3, 2)))  # plain photos: as wide as it gets
        with tropo_pi.dmr_lock:
            self.assertEqual([m["ftype"] for m in d.list(50) if m["dir"] == "out"], [dmr_link.KIND_PHOTO])
        self.post("/api/camera/settings", {"ask_size": "large"})            # the bigger, the more on a sheet
        tropo_pi._cam["last"] = 0.0
        with tropo_pi.tlink_lock:
            t.add("in", "ZL1ABC-5", "text", "received", text="list 2", bytes=6)
        self.assertEqual(tropo_pi.cam_look(), 1)
        self.assertEqual(tropo_pi.CAM.asked()[0]["did"], "sheet 2 of 2 by the 70 cm link")  # nine, and the tenth
        (name, blob), = self.queued(t, tropo_pi.tlink_lock)
        self.assertEqual((name, blob), ("photos-2.webp", tropo_pi.cam_sheet(2, "tlink", None, "large")[0]))
        self.assertEqual(self.sent, [])

    def test_how_many_each_way(self):
        def per(via, mode=None, size="medium"):
            across, down = tropo_pi.cam_per(via, mode, size)
            return across * down
        self.assertEqual([per("sstv", m) for m in ("robot36", "scottie1", "martin1", "pd120")], [9, 9, 9, 16])
        self.assertEqual([per("dmr", size=z) for z in camera.SIZES], [4, 6, 12])
        self.assertEqual([per("tlink", size=z) for z in camera.SIZES], [2, 4, 9])
        self.post("/api/camera/settings", {"turn": 90})                 # most of them upright: eight as a picture
        for n, sstv in ((1, 8), (2, 8)):
            self.post("/api/camera/take")
            j = self.get("/api/camera").get_json()["sheets"]
            self.assertEqual([j[via]["per"] for via in ("sstv", "dmr", "tlink")], [sstv, 6, 4])
        self.post("/api/camera/settings", {"ask_mode": "pd120", "turn": 0})
        self.assertEqual(self.get("/api/camera").get_json()["sheets"]["sstv"]["per"], 15)
        for _ in range(2):
            self.post("/api/camera/take")
        self.assertEqual(self.get("/api/camera").get_json()["sheets"]["sstv"]["per"], 16)       # half of them: no

    def test_a_sheet_of_nothing_but_fine_detail(self):
        """Photos whose bytes don't shrink away (grass, gravel): the sheet still goes, within the size's bytes,
        its thumbnails no smaller than is worth looking at, and the way takes it as it is"""
        from PIL import Image
        import mail_filter
        for k in range(13):
            self.cam.picture = busy(k)
            tropo_pi.CAM.take()
        for via, size, up in (("dmr", "small", False), ("dmr", "large", False), ("tlink", "small", False),
                              ("tlink", "medium", False), ("dmr", "small", True), ("tlink", "small", True)):
            if up and not tropo_pi.CAM.list()[0]["upright"]:
                for p in tropo_pi.CAM.list():                               # the same photos, upright
                    tropo_pi.CAM.turn(p["id"])
            with self.subTest(via=via, size=size, upright=up):
                room, widths = tropo_pi.cam_room(via, size)
                grid = tropo_pi.cam_per(via, None, size, up)
                blob, info = tropo_pi.cam_sheet(1, via, None, size)
                self.assertLessEqual(len(blob), room)
                self.assertGreater(len(blob), room // 3)                    # and uses its room
                with Image.open(io.BytesIO(blob)) as im:
                    self.assertGreaterEqual(im.width, grid[0] * camera.THUMB_MIN * (3 if up else 4) // 4)
                    self.assertEqual(im.size, camera.sheet_size(im.width, grid, up))
                    self.assertEqual(mail_filter.webp_ready(blob, im, room, widths[0]), (blob, im.width, im.height))
                self.assertEqual((info["type"], info["numbers"][0]), ("image/webp", 13))

    def test_a_kept_photo_by_its_number(self):
        self.on()
        ids = [tropo_pi.CAM.take() for _ in range(3)]
        self.cam.calls.clear()
        with mock.patch.object(tropo_pi, "cam_send", wraps=tropo_pi.cam_send) as send:
            self.assertEqual(self.ask("PHOTO 2"), 1)                        # by APRS: an SSTV picture, the sharpest
            self.assertEqual(send.call_args[0][:4], (ids[1], "sstv", "pd120", "large"))
            self.assertEqual(self.ask("photo 2 robot36"), 1)                # or the mode asked for
            self.assertEqual(send.call_args[0][:3], (ids[1], "sstv", "robot36"))
            self.assertEqual(self.ask("PHOTO 3 DMR"), 1)                    # as data: the large size
            self.assertEqual(send.call_args[0][:4], (ids[2], "dmr", None, "large"))
        self.assertEqual([m for _, _, m in self.sent], ["pd120", "robot36"])
        self.assertEqual((self.cam.calls, self.taken()), ([], 3))           # nothing taken for any of them
        self.assertEqual([e["did"] for e in tropo_pi.CAM.asked()],
                         ["photo 3 by DMR data", "photo 2 by Robot 36 SSTV", "photo 2 by PD 120 SSTV"])
        self.assertEqual(self.ask("PHOTO 99"), 1)
        self.assertEqual(self.answers(), [("ZL1ABC-9", "No photo: there is no photo 99", 0)])

    def test_pictures_made_for_requests_go_again(self):
        self.on()
        mine = self.post("/api/camera/%s/send" % self.post("/api/camera/take")["id"], {"via": "sstv"})["photo"]
        self.ask("PHOTO")
        made = self.sent[-1][1]
        tropo_pi.cam_tidy(time.time() + 300)
        self.assertTrue(os.path.exists(tropo_pi.photo_path(made)))          # five minutes on: still being sent, perhaps
        tropo_pi.cam_tidy(time.time() + 700)
        self.assertFalse(os.path.exists(tropo_pi.photo_path(made)))
        self.assertTrue(os.path.exists(tropo_pi.photo_path(mine)))          # the one you put there yourself stays
        self.assertIn(mine, [p["id"] for p in tropo_pi.list_photos()])

    def test_a_look_that_goes_wrong_is_not_the_last(self):
        calls = []

        class Stop(BaseException):
            pass

        def look():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("a look gone wrong")
            raise Stop()
        with mock.patch.object(tropo_pi, "cam_look", look), mock.patch.object(tropo_pi.time, "sleep", lambda s: None):
            self.assertRaises(Stop, tropo_pi.cam_loop)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
