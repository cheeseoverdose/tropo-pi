#!/usr/bin/env python3
# test_camera.py - the Pi's own camera (pi/camera.py) and its page (pi/tropo_pi.py): which camera there is (a camera
# module first, a USB webcam when there is none, neither); a photo taken with each (focused for the photo where the
# module can, upside down when asked), kept, listed, served, deleted, the oldest dropped; what a message asks of the
# camera and what is only talk; the page's settings; a photo sent on by SSTV, over DMR data and the 70 cm link and in
# an email, each through the panel's own checks; each photo's number, never used twice, and the sheets of numbered
# thumbnails: as many to a sheet as each way shows well, and as data made to the way's bytes, photos of nothing but
# fine detail too; and what is asked for over the air (a photo now, the list, a kept photo by its number): answered only
# for another station of your own callsign (your other station's DMR ID over DMR data), the way asked or the way the
# request came, a line back when it can't be done, and nothing at all for what came before asking was switched on,
# what is old, what is talk, or anyone else. The camera and the radio are stand-ins here.
#
#   python3 -m unittest discover -s tests

import io
import json
import os
import sys
import tempfile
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
        self.assertNotIn("--rotation", take)
        from PIL import Image
        with Image.open(st.path(cid)) as im:
            self.assertEqual(im.size, (1600, 1200))
        with Image.open(st.path(cid, "_t")) as im:
            self.assertEqual(max(im.size), 360)
        p = st.list()[0]
        self.assertEqual((p["id"], p["n"], p["by"], p["who"], p["camera"]), (cid, 1, "page", None, "imx708_noir"))
        self.assertLess(abs(p["t"] - time.time()), 5)
        self.assertFalse(os.path.exists(os.path.join(st.folder, "new.jpg")))
        st.set_settings({"flip": True})
        st.take(by="asked", who="ZL1ABC-7")
        self.assertEqual(cam.calls[-1][cam.calls[-1].index("--rotation") + 1], "180")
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
        st.set_settings({"flip": True})
        with Image.open(st.path(st.take())) as im:
            self.assertGreater(im.getpixel((320, 100))[2], 150)         # upside down: blue at the top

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

    def test_how_many_to_a_sheet(self):
        self.assertEqual([camera.grid_sstv(w) for w in (320, 640)], [(3, 3), (4, 4)])
        self.assertEqual([camera.grid_data(n) for n in (100, 3599, 3600, 5399, 5400, 8099, 8100, 10799, 10800, 99999)],
                         [(2, 1), (2, 1), (2, 2), (2, 2), (3, 2), (3, 2), (3, 3), (3, 3), (4, 3), (4, 3)])
        self.assertEqual(camera.sheet_size(320, (4, 3)), (320, 194))    # 80 by 60 each, and the line under them
        self.assertEqual(camera.sheet_size(640, (2, 1)), (640, 266))
        self.assertEqual([camera.sheets(n, (3, 3)) for n in (0, 1, 9, 10, 100)], [1, 1, 1, 2, 12])

    def test_settings_and_what_was_asked(self):
        st = self.store(Cam(PI5))
        self.assertEqual(st.settings(), {"flip": False, "ask": False, "ask_mode": "robot36", "ask_size": "medium"})
        self.assertEqual(st.set_settings({"ask": 1, "ask_mode": "pd120", "ask_size": "small", "other": 5}),
                         {"flip": False, "ask": True, "ask_mode": "pd120", "ask_size": "small"})
        for bad in ({"ask_mode": "fax"}, {"ask_size": "huge"}):
            with self.assertRaises(ValueError):
                st.set_settings(bad)
        with open(os.path.join(st.folder, "settings.json"), "w") as f:
            json.dump({"ask_mode": "fax", "ask": True}, f)             # written by hand, wrongly
        self.assertEqual(st.settings()["ask_mode"], "robot36")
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
        self.assertEqual(j["settings"], {"flip": False, "ask": False, "ask_mode": "robot36", "ask_size": "medium"})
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

    def test_only_from_the_panel(self):
        other = tropo_pi.app.test_client()
        for path in ("/api/camera/take", "/api/camera/settings", "/api/camera/000000000000/send"):
            self.assertEqual(other.post(path, json={}, base_url=BASE).status_code, 403, path)
        self.assertEqual(other.delete("/api/camera/000000000000", base_url=BASE).status_code, 403)
        self.assertEqual(self.cam.calls, [])

    def test_settings(self):
        s = self.post("/api/camera/settings", {"flip": True, "ask_mode": "martin1", "ask_size": "large"})["settings"]
        self.assertEqual(s, {"flip": True, "ask": False, "ask_mode": "martin1", "ask_size": "large"})
        self.assertIn("PD 120", self.post("/api/camera/settings", {"ask_mode": "fax"}, 400)["error"])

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

    def test_a_sheet_of_nothing_but_fine_detail(self):
        """Photos whose bytes don't shrink away (grass, gravel): the sheet still goes, within the size's bytes,
        its thumbnails no smaller than is worth looking at, and the way takes it as it is"""
        from PIL import Image
        import mail_filter
        for k in range(13):
            self.cam.picture = busy(k)
            tropo_pi.CAM.take()
        for via, size in (("dmr", "small"), ("dmr", "large"), ("tlink", "small"), ("tlink", "medium")):
            with self.subTest(via=via, size=size):
                room, widths = tropo_pi.cam_room(via, size)
                across = tropo_pi.cam_per(via, None, size)[0]
                blob, info = tropo_pi.cam_sheet(1, via, None, size)
                self.assertLessEqual(len(blob), room)
                self.assertGreater(len(blob), room // 3)                    # and uses its room
                with Image.open(io.BytesIO(blob)) as im:
                    self.assertGreaterEqual(im.width, across * camera.THUMB_MIN)
                    self.assertEqual(im.size, camera.sheet_size(im.width, tropo_pi.cam_per(via, None, size)))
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
