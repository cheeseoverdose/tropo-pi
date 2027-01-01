#!/usr/bin/env python3
# tropo_pi.py - the Pi's control panel for your phone, over the Pi's own Wi-Fi hotspot (install.sh sets it up).
#
# Join the Pi's Wi-Fi and the panel pops up by itself (a captive portal: install.sh points the phone's "is there
# internet?" check at the Pi). In Safari it is at http://tropo.local (or http://10.42.0.1); Share > Add to Home
# Screen gives it an icon. Five tabs (a sidebar on an iPad in landscape or a laptop: the screen's width decides):
#   Summary   the radio, the GPS, the weather and packet at a glance, and what's new
#   Messages  APRS text messages (the bridge's packet radio: radio_packet.py, packet.py, packet_store.py), voice memos
#             as packet data or on FM (voice_memo.py, radio_voice.py), and mail through the home station
#   Pictures  every SSTV picture sent (SENT) and heard on the radio (HEARD, sstv_rx.py), in colour, live while one
#             comes in; Send a picture: a photo or a test pattern as an SSTV picture with your callsign; Camera: the
#             Pi's own camera (camera.py), what it sees live, its photos sent on, or asked for over the air by your
#             other station
#   GPS       the radio's tracks, waypoints and courses, copied whenever the programming cable is in
#             (radio_link.py, gps_store.py): each day's walk, GPX files to download; the sea floor and the aerial
#             photos under its map (map_packs.py), and the points of interest you put on it yourself (places_store.py);
#             and, on a page of its own, the 3D sea floor from Coromandel to White Island with you on it (sea3d/, sea3d_store.py)
#   More      NZART's repeater maps and band plan; packet radio (a terminal for BBSs, nodes and other stations, your
#             own mailbox others connect to, the unproto chat, the stations heard and the monitor, the radio as a KISS
#             TNC); the weather station (the Kestrel bridge: what the DROP reads, start and stop it); the radio's
#             firmware and codeplug (radio_panel.py); the callsign and picture
#             settings, the sound card, mail; the Pi's clock, temperature, storage, restart and shut down
#
# SSTV goes two ways. With the programming cable in and Tools > SSTV open on the radio (Tropo), the
# radio sends the picture itself (the cable's owner, tropo_bridge.py, hands it over: radio_link.py) and
# forwards what it hears, decoded here in colour: no PTT to hold, and the weather and GPS copy go on. With the BTECH
# APRS-K1 cable in instead, SSTV goes out of a USB sound card into the radio's microphone and comes back from its
# speaker (sstv_rx.py); the DM-32UV's VOX can't be relied on, so the panel counts down and you hold PTT. Send through:
# Auto takes the radio when it answers on the cable with its SSTV screen open, else the sound card.
#
#   sudo /opt/tropo-pi/venv/bin/python tropo_pi.py [--port 80]

import argparse
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave

import numpy as np
from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pysstv.color import MartinM1, PD120, Robot36, ScottieS1
from pysstv.sstv import FREQ_BLACK, FREQ_SYNC, byte_to_freq

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import camera       # noqa: E402
import chat         # noqa: E402
import dmr_link     # noqa: E402
import dmr_store    # noqa: E402
import link_store   # noqa: E402
import gps_store    # noqa: E402
import hotspot_awake  # noqa: E402
import mail_filter  # noqa: E402
import mail_format as mf  # noqa: E402
import mail_home    # noqa: E402
import mail_store   # noqa: E402
import map_packs    # noqa: E402
import packet_store  # noqa: E402
import pi_update    # noqa: E402
import places_store  # noqa: E402
import radio_aprs  # noqa: E402
import radio_lily  # noqa: E402
import radio_panel  # noqa: E402
import radio_power  # noqa: E402
import sea3d_store  # noqa: E402
import tlink        # noqa: E402
import usb_choice   # noqa: E402
import voice_memo   # noqa: E402
import wifi_adapter  # noqa: E402
DATA = os.environ.get("TROPO_PI_DATA", "/var/lib/tropo-pi")
RUN = os.environ.get("TROPO_PI_RUN", "/run/tropo-pi")
PHOTOS = os.path.join(DATA, "photos")
SETTINGS_FILE = os.path.join(DATA, "settings.json")
BRIDGE_STATUS = os.environ.get("KESTREL_STATUS", "/run/tropo-bridge/status.json")
BRIDGE_UNIT = "tropo-bridge.service"
RX_UNIT = "tropo-sstv.service"
RX_RUN = os.environ.get("SSTV_RUN", "/run/tropo-sstv")
RECEIVED = os.path.join(DATA, "received")
SSTV_SPOOL = os.environ.get("SSTV_SPOOL", "/run/tropo-bridge/sstv")        # radio_link.py takes pictures from here
RADIO_RX_RUN = os.environ.get("SSTV_RADIO_RUN", "/run/tropo-bridge/tropo-sstv")  # the radio's pictures, coming in
SENDING_FLAG = os.path.join(RUN, "sending")      # sstv_rx.py doesn't take our own picture for one heard
GPS_DB = os.environ.get("TROPO_GPS_DB", os.path.join(DATA, "gps", "gps.db"))
PLACES_DB = os.environ.get("TROPO_PLACES_DB", os.path.join(DATA, "places", "places.db"))   # the places put on the map by hand
PACKET_DB = os.environ.get("TROPO_PACKET_DB", os.path.join(DATA, "packet", "packet.db"))
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
RATE = 22050            # SSTV audio samples a second

class Scottie1(ScottieS1):
    """Scottie 1 with the standard line: PySSTV's puts 3 ms between the scans and shortens each by 1.5 ms, which a
    decoder timing the standard line shows as the colours a few pixels apart. A Scottie picture also starts with a
    sync of its own"""
    SCAN = 138.24

    def gen_image_tuples(self):
        yield FREQ_SYNC, self.SYNC
        yield from super().gen_image_tuples()

    def encode_line(self, line):
        px, ms = self.pixels, self.SCAN / self.WIDTH
        for c, before in ((1, [(FREQ_BLACK, 1.5)]), (2, [(FREQ_BLACK, 1.5)]), (0, [(FREQ_SYNC, 9.0), (FREQ_BLACK, 1.5)])):
            yield from before
            for col in range(self.WIDTH):
                yield byte_to_freq(px[col, line][c]), ms


# The modes to send in (the radio's SSTV screen and sstv_rx.py decode them all), fastest first
MODES = {
    "robot36": (Robot36, "Robot 36"),
    "martin1": (MartinM1, "Martin 1"),
    "scottie1": (Scottie1, "Scottie 1"),
    "pd120": (PD120, "PD 120"),
}
# The modes a picture is sent in, shortest first: each well under the 2.5 minutes on the air the owner set as the most
# for anything the Pi sends (PD 120 is 2 min 7 s with its FSK ID). The radio's own time-out is 3 minutes.
AIR_MAX_S = 150
SEND_MODES = ("robot36", "scottie1", "martin1", "pd120")
DEFAULTS = {
    "callsign": "",
    "caption": "",
    "add_weather": True,
    "mode": "robot36",
    "level": 40,            # % of full scale out of the sound card: start low, raise it while a friend listens
    "fsk_id": True,         # the callsign as FSK after the picture (MMSSTV and most apps show it)
    "countdown": 3,         # seconds to pick up the radio and hold PTT
    "vox": False,           # the radio keys itself on the sound card's audio (VOX on: a KG-UV8D, a UV-5R): no PTT to hold
    "send_via": "auto",     # auto, radio (the programming cable), card (the sound card and the APRS-K1 cable)
}
VIA = ("auto", "radio", "card")

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
app.register_blueprint(radio_panel.bp)
lock = threading.Lock()


# --- Settings ---------------------------------------------------------------------------------------------------

def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE) as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if s["mode"] not in SEND_MODES:
        s["mode"] = DEFAULTS["mode"]
    return s


def save_settings(new):
    s = load_settings()
    if "callsign" in new:
        call = str(new["callsign"]).strip().upper()
        if call and not re.fullmatch(r"[A-Z0-9/]{3,10}", call):
            raise ValueError("A callsign is 3 to 10 letters, digits or /")
        s["callsign"] = call
    if "caption" in new:
        s["caption"] = str(new["caption"])[:40]
    if "add_weather" in new:
        s["add_weather"] = bool(new["add_weather"])
    if "fsk_id" in new:
        s["fsk_id"] = bool(new["fsk_id"])
    if "mode" in new:
        if new["mode"] not in SEND_MODES:
            raise ValueError("Unknown mode")
        s["mode"] = new["mode"]
    if "level" in new:
        s["level"] = max(5, min(100, int(new["level"])))
    if "countdown" in new:
        s["countdown"] = max(0, min(10, int(new["countdown"])))
    if "vox" in new:
        s["vox"] = bool(new["vox"])
    if "send_via" in new:
        if new["send_via"] not in VIA:
            raise ValueError("Send through: auto, radio or card")
        s["send_via"] = new["send_via"]
    os.makedirs(DATA, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=1)
    os.replace(tmp, SETTINGS_FILE)
    return s


# --- Commands (systemctl, journalctl, aplay, date): run without a shell -------------------------------------------

def run(*cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


# --- The weather bridge ------------------------------------------------------------------------------------------

_bridge_cache = (0.0, None)


def bridge_status():
    """What the bridge says it is doing (read at most every half second: a page's poll asks for it more than once)"""
    global _bridge_cache
    if time.monotonic() - _bridge_cache[0] < 0.5 and _bridge_cache[1] is not None:
        return dict(_bridge_cache[1])
    code, out = run("systemctl", "is-active", BRIDGE_UNIT)
    st = {"service": out.splitlines()[0] if out else "unknown"}
    try:
        with open(BRIDGE_STATUS) as f:
            st.update(json.load(f))
    except (OSError, ValueError):
        pass
    r = st.get("reading")
    if r and time.time() - r.get("time", 0) > 600:
        st["reading"] = None            # as the radio does: a reading 10 minutes old is no reading
    _bridge_cache = (time.monotonic(), st)
    return dict(st)


def weather_caption():
    r = bridge_status().get("reading")
    if not r:
        return ""
    parts = []
    if r.get("temp_c") is not None:
        parts.append("%.1f°C" % r["temp_c"])
    if r.get("rh") is not None:
        parts.append("%d%%" % round(r["rh"]))
    if r.get("press_hpa") is not None:
        parts.append("%d hPa" % round(r["press_hpa"]))
    return "  ".join(parts)


# --- Photos ------------------------------------------------------------------------------------------------------

def photo_path(pid, kind=""):
    if not re.fullmatch(r"[0-9a-f]{12}", pid or ""):
        abort(404)
    return os.path.join(PHOTOS, pid + kind + ".jpg")


def add_photo(stream, text_at="top", temp=False, whole=False):
    """A photo kept for sending; text_at says where its callsign goes (a picture heard already has the sender's
    at the top; "none": it has its own). temp: made to answer a request over the air (the camera's), so not among
    Send a picture's photos, and gone again soon. whole: one that stands upright goes whole, with the words beside it,
    not cropped to the picture's shape"""
    try:
        im = Image.open(stream)
        im = ImageOps.exif_transpose(im)        # an iPhone photo stands the way it was taken
        im = im.convert("RGB")
    except Exception:
        raise ValueError("That isn't a photo the Pi can read. On the iPhone: Settings > Camera > Formats > Most Compatible")
    im.thumbnail((1600, 1600))
    pid = secrets.token_hex(6)
    os.makedirs(PHOTOS, exist_ok=True)
    im.save(photo_path(pid), quality=88)
    t = im.copy()
    t.thumbnail((360, 360))
    t.save(photo_path(pid, "_t"), quality=80)
    note = {"text_at": text_at}
    if temp:
        note["temp"] = time.time()
    if whole:
        note["whole"] = True
    if note != {"text_at": "top"}:
        with open(os.path.join(PHOTOS, pid + ".json"), "w") as f:
            json.dump(note, f)
    return pid


def photo_meta(pid):
    try:
        with open(os.path.join(PHOTOS, pid + ".json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def list_photos():
    try:
        names = [n[:-4] for n in os.listdir(PHOTOS) if re.fullmatch(r"[0-9a-f]{12}\.jpg", n)]
    except OSError:
        return []
    names = [n for n in names if not photo_meta(n).get("temp")]
    names.sort(key=lambda n: os.path.getmtime(os.path.join(PHOTOS, n + ".jpg")), reverse=True)
    return [{"id": n, "time": os.path.getmtime(os.path.join(PHOTOS, n + ".jpg"))} for n in names]


# --- Test patterns: pictures the Pi draws itself, at each mode's size, sent like a photo ------------------------

PATTERNS = {
    "pat-bars": "Colour bars",
    "pat-gray": "Grey steps",
    "pat-grid": "Grid",
    "pat-card": "Test card",
}
BARS = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 0, 255), (255, 0, 0), (0, 0, 255),
        (0, 0, 0)]


def is_pattern(pid):
    return pid in PATTERNS


def _call_band(d, w, y0, y1, s, fill=(0, 0, 0)):
    """A band across the picture with the callsign in it: sent on every pattern, as on a photo."""
    d.rectangle((0, y0, w, y1), fill=fill)
    call = s.get("callsign") or "NOCALL"
    size = max(8, int((y1 - y0) * 0.7))
    font = ImageFont.truetype(FONT, size)
    tw = d.textlength(call, font=font)
    d.text(((w - tw) / 2, y0 + (y1 - y0 - size) / 2 - size * 0.08), call, font=font, fill=(255, 255, 255))


def _steps(d, x0, y0, x1, y1, n=16):
    for i in range(n):
        v = round(255 * i / (n - 1))
        d.rectangle((x0 + (x1 - x0) * i // n, y0, x0 + (x1 - x0) * (i + 1) // n, y1), fill=(v, v, v))


def make_pattern(pid, w, h, s):
    """A test pattern w x h: colour bars, gray steps, a grid (lines and a circle: slant and shape), or a test card."""
    im = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(im)
    if pid == "pat-bars":
        # Full colour bars, a gray scale under them, the callsign at the foot
        for i, c in enumerate(BARS):
            d.rectangle((w * i // 8, 0, w * (i + 1) // 8, h * 64 // 100), fill=c)
        _steps(d, 0, h * 64 // 100, w, h * 80 // 100)
        _call_band(d, w, h * 80 // 100, h, s)
    elif pid == "pat-gray":
        # 16 steps of gray, a smooth ramp under them
        _steps(d, 0, 0, w, h * 55 // 100)
        for x in range(w):
            v = round(255 * x / (w - 1))
            d.line((x, h * 55 // 100, x, h * 80 // 100), fill=(v, v, v))
        _call_band(d, w, h * 80 // 100, h, s)
    elif pid == "pat-grid":
        # White lines on black every 1/16 of the width, a circle and a cross: a slanted or squashed picture shows
        step = w / 16
        x = 0.0
        while x <= w:
            d.line((round(x), 0, round(x), h), fill=(255, 255, 255))
            x += step
        y = 0.0
        while y <= h:
            d.line((0, round(y), w, round(y)), fill=(255, 255, 255))
            y += step
        r = h * 0.42
        d.ellipse((w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r), outline=(255, 255, 0), width=max(2, h // 120))
        d.line((w / 2, h / 2 - h * 0.08, w / 2, h / 2 + h * 0.08), fill=(255, 0, 0), width=max(2, h // 120))
        d.line((w / 2 - h * 0.08, h / 2, w / 2 + h * 0.08, h / 2), fill=(255, 0, 0), width=max(2, h // 120))
        _call_band(d, w, h * 86 // 100, h, s)
    else:
        # The test card: a gray field, a circle, colour bars and gray steps across the middle, fine lines (how much
        # detail comes through), the callsign big, the mode and the time
        d.rectangle((0, 0, w, h), fill=(128, 128, 128))
        step = w / 12
        for i in range(13):
            d.line((round(i * step), 0, round(i * step), h), fill=(200, 200, 200))
        for j in range(int(h / step) + 1):
            d.line((0, round(j * step), w, round(j * step)), fill=(200, 200, 200))
        r = h * 0.45
        d.ellipse((w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r), fill=(40, 40, 40), outline=(255, 255, 255),
                  width=max(2, h // 100))
        bx0, bx1 = int(w / 2 - r * 0.85), int(w / 2 + r * 0.85)
        for i, c in enumerate(BARS):
            d.rectangle((bx0 + (bx1 - bx0) * i // 8, int(h * 0.20), bx0 + (bx1 - bx0) * (i + 1) // 8, int(h * 0.36)),
                        fill=c)
        _steps(d, bx0, int(h * 0.62), bx1, int(h * 0.72), 10)
        # Line pairs 1, 2, 3 and 4 pixels wide, left to right
        x = bx0
        for k in (1, 2, 3, 4):
            for _ in range(4):
                d.rectangle((x, int(h * 0.74), x + k - 1, int(h * 0.82)), fill=(255, 255, 255))
                x += 2 * k
            x += 6
        call = s.get("callsign") or "NOCALL"
        size = max(10, int(h * 0.16))
        font = ImageFont.truetype(FONT, size)
        while d.textlength(call, font=font) > (bx1 - bx0) and size > 10:
            size -= 2
            font = ImageFont.truetype(FONT, size)
        d.text(((w - d.textlength(call, font=font)) / 2, h * 0.40), call, font=font, fill=(255, 255, 255))
        small = ImageFont.truetype(FONT, max(8, h // 22))
        line = time.strftime("%Y-%m-%d %H:%M")
        d.text(((w - d.textlength(line, font=small)) / 2, h * 0.86), line, font=small, fill=(255, 255, 255))
    return im


def in_strip(d, lines, room):
    """The words of a picture (each line's text and size) as they fit a strip that wide: broken at their spaces, the
    weather's readings each kept whole, and smaller where one word alone is too wide"""
    out = []
    for text, size in lines:
        gap = "  " if "  " in text.strip() else " "
        words = [w.strip() for w in text.split(gap) if w.strip()]
        if not words:
            continue
        font = ImageFont.truetype(FONT, size)
        while size > 8 and max(d.textlength(w, font=font) for w in words) > room:
            size -= 1
            font = ImageFont.truetype(FONT, size)
        line = words[0]
        for w in words[1:]:
            if d.textlength(line + gap + w, font=font) <= room:
                line += gap + w
            else:
                out.append((line, size))
                line = w
        out.append((line, size))
    return out


def picture(pid, mode, s):
    """The photo as the mode's picture, with the callsign, the caption and the weather on it (a test pattern as
    it is). An upright photo of the Pi's camera (add_photo's whole) goes at the right, all of it, with the words in
    the strip beside it: cropped to the picture's shape it would lose nearly half, the top and the bottom."""
    cls = MODES[mode][0]
    if is_pattern(pid):
        return make_pattern(pid, cls.WIDTH, cls.HEIGHT, s)
    meta, strip = photo_meta(pid), 0
    im = Image.open(photo_path(pid)).convert("RGB")
    if meta.get("whole") and im.height > im.width:
        up = ImageOps.contain(im, (cls.WIDTH, cls.HEIGHT), Image.LANCZOS)
        strip = cls.WIDTH - up.width
        im = Image.new("RGB", (cls.WIDTH, cls.HEIGHT), (16, 20, 24))
        im.paste(up, (strip, 0))
    else:
        im = ImageOps.fit(im, (cls.WIDTH, cls.HEIGHT), Image.LANCZOS)
    if meta.get("text_at") == "none":
        return im                       # the camera's sheet of thumbnails: your callsign is in its own bottom line
    d = ImageDraw.Draw(im)
    h = cls.HEIGHT
    lines = [(s["callsign"] or "NOCALL", h // 7)]
    if s["caption"]:
        lines.append((s["caption"], h // 13))
    if s["add_weather"]:
        wx = weather_caption()
        if wx:
            lines.append((wx, h // 13))
    if strip:
        lines = in_strip(d, lines, strip - 2 * max(5, h // 32))
    y = max(4, h // 40)
    if meta.get("text_at") == "bottom":
        y = h - max(4, h // 40) - sum(int(size * 1.2) for _, size in lines)
    for text, size in lines:
        font = ImageFont.truetype(FONT, size)
        d.text((max(5, h // 32), y), text, font=font, fill=(255, 255, 255),
               stroke_width=max(2, size // 12), stroke_fill=(0, 0, 0))
        y += int(size * 1.2)
    return im


# --- Sending -----------------------------------------------------------------------------------------------------

def sound_card():
    """The plugged-in sound card's ALSA device (not the Pi's own headphone or HDMI output), or the default output
    when there is none: (device, its name or None). Where tropo-usb chose the card (usb_choice.py: a Pi with other
    radios' sound cards on USB too) only that one, and with it missing nowhere at all ("null"): the default output
    there could be an Icom's, and the picture would go into that radio."""
    code, out = run("aplay", "-l")
    want = usb_choice.chosen("TROPO_SOUND")
    for line in out.splitlines():
        m = re.match(r"card (\d+): (\S+) \[([^\]]*)\], device (\d+):", line)
        if not m:
            continue
        if (m.group(2) in want if want is not None else
                not re.search(r"bcm2835|vc4|hdmi|headphones", m.group(2) + " " + m.group(3), re.I)):
            return "plughw:%s,%s" % (m.group(1), m.group(4)), m.group(3)
    return ("null" if want is not None else "default"), None


class Sender:
    """One picture, voice memo or test tone at a time through the sound card: prepare the audio, count down for PTT
    (none with VOX: the radio keys itself on the sound), play it. A picture may go through the radio instead"""

    def __init__(self):
        self.st = {"state": "idle"}
        self.proc = None
        self.cancel = False

    def status(self):
        st = dict(self.st)
        if st["state"] == "sending":
            st["elapsed"] = round(time.time() - st["start"], 1)
        elif st["state"] == "countdown":
            st["left"] = max(0, round(st["start"] - time.time(), 1))
        return st

    def busy(self):
        return self.st["state"] in ("preparing", "countdown", "sending")

    def start(self, kind, pid=None, mode=None, memo=None):
        """kind: "picture" (pid, mode), "tone", or "memo" (pid: the recording, memo: its row in the memos list)"""
        with lock:
            if self.busy():
                raise ValueError("Already sending")
            self.cancel = False
            self.st = {"state": "preparing", "kind": kind, "photo": pid, "mode": mode}
        threading.Thread(target=self._run, args=(kind, pid, mode, memo), daemon=True).start()

    def stop(self):
        self.cancel = True
        p = self.proc
        if p and p.poll() is None:
            p.terminate()

    def _run(self, kind, pid, mode, memo=None):
        s = load_settings()
        if kind == "picture" and send_path(s) == "radio":
            return self._run_radio(pid, mode, s)
        im = None
        try:
            gain = s["level"] / 100.0
            if kind == "tone":                          # 1900 Hz, the middle of the picture's tones
                t = np.arange(int(RATE * 5)) / RATE
                pcm = np.sin(2 * np.pi * 1900 * t)
                title = "Test tone"
            elif kind == "memo":
                pcm, title = memo_audio(pid, s), "Voice memo"
                self._memo(memo, state="preparing")
            else:
                cls, title = MODES[mode]
                im = picture(pid, mode, s)
                sstv = cls(im, RATE, 16)
                sstv.vox_enabled = True                 # a second of tones first: VOX radios key, decoders ignore it
                if s["fsk_id"] and s["callsign"]:
                    sstv.add_fskid_text(s["callsign"])
                pcm = np.fromiter(sstv.gen_samples(), dtype=np.float64) / 32768.0
            pcm = (np.clip(pcm * gain, -1, 1) * 32767).astype("<i2")
            os.makedirs(RUN, exist_ok=True)
            wav_path = os.path.join(RUN, "tx.wav")
            with wave.open(wav_path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(pcm.tobytes())
            seconds = len(pcm) / RATE
            device, card = sound_card()
            if device == "null":                    # tropo-usb chose the cards, and the one for this isn't here
                raise RuntimeError("The sound card chosen for this isn't plugged in"
                                   if usb_choice.chosen("TROPO_SOUND") else
                                   "No sound card chosen for this yet (sudo tropo-usb on the Pi)")
            start = time.time() + (0 if s["vox"] else s["countdown"])
            open(SENDING_FLAG, "w").close()
            self.st.update(state="countdown", title=title, seconds=round(seconds, 1), start=start, card=card, vox=s["vox"])
            while time.time() < start:
                if self.cancel:
                    raise InterruptedError
                time.sleep(0.05)
            self.st.update(state="sending", start=time.time())
            sent_at = time.time()
            self._memo(memo, state="sending", done=0, total=round(seconds))
            self.proc = subprocess.Popen(["aplay", "-q", "-D", device, wav_path],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            while self.proc.poll() is None:         # the memo's progress on the Voice tab, a second at a time
                try:
                    self.proc.wait(1.0)
                except subprocess.TimeoutExpired:
                    self._memo(memo, done=min(round(seconds), round(time.time() - sent_at)))
            err = self.proc.stderr.read().decode(errors="replace").strip()
            if kind == "picture" and (not self.cancel or time.time() - sent_at > seconds / 4):
                keep_sent(im, title, sent_at, not self.cancel and self.proc.returncode == 0)
            if self.cancel:
                raise InterruptedError
            if self.proc.returncode != 0:
                raise RuntimeError(err or "aplay failed")
            self.st.update(state="done", finished=time.time())
            self._memo(memo, state="sent", done=round(seconds))
        except InterruptedError:
            self.st.update(state="stopped", finished=time.time())
            self._memo(memo, state="stopped", error="Stopped on the panel")
        except Exception as e:
            self.st.update(state="error", error=str(e), finished=time.time())
            self._memo(memo, state="error", error=str(e))
        finally:
            self.proc = None
            try:
                os.remove(SENDING_FLAG)
            except OSError:
                pass


    @staticmethod
    def _memo(mid, **kw):
        """A memo's row in the memos list (the Voice tab), as it goes through the sound card"""
        if mid is not None:
            with pkt_lock:
                pkt().memo_set(mid, **kw)

    def _run_radio(self, pid, mode, s):
        """Through the programming cable: the bridge hands the picture to the radio, which keys and sends it"""
        title = MODES[mode][1]
        jid = "%d-%s" % (int(time.time() * 1000), secrets.token_hex(3))
        started = None
        try:
            im = picture(pid, mode, s)
            os.makedirs(SSTV_SPOOL, exist_ok=True)
            for name in ("cancel", "job.json"):
                try:
                    os.remove(os.path.join(SSTV_SPOOL, name))
                except OSError:
                    pass
            im.save(os.path.join(SSTV_SPOOL, "job.png"))
            tmp = os.path.join(SSTV_SPOOL, "job.json.tmp")
            with open(tmp, "w") as f:
                json.dump({"id": jid, "mode": mode, "callsign": s["callsign"], "fsk_id": s["fsk_id"]}, f)
            os.replace(tmp, os.path.join(SSTV_SPOOL, "job.json"))
            self.st.update(state="sending", via="radio", radio="starting", title=title, start=time.time(),
                           seconds=round(MODE_SECONDS.get(mode, 0)))
            asked = time.time()
            while True:
                if self.cancel and not os.path.exists(os.path.join(SSTV_SPOOL, "cancel")):
                    open(os.path.join(SSTV_SPOOL, "cancel"), "w").close()
                tx = bridge_status().get("sstv_tx") or {}
                if tx.get("id") != jid:
                    if time.time() - asked > 8:
                        raise RuntimeError("The bridge didn't take the picture: is tropo-bridge running?")
                    time.sleep(0.25)
                    continue
                state = tx.get("state")
                if state == "sending" and started is None:
                    started = time.time()
                    self.st.update(start=started)
                self.st.update(radio=state, lines=tx.get("lines", 0), total=tx.get("total", 0))
                if state == "error":
                    raise RuntimeError(tx.get("error") or "The radio didn't send it")
                if state in ("sent", "stopped"):
                    break
                time.sleep(0.25)
            done = state == "sent"
            if started is not None and (done or tx.get("lines", 0) * 4 >= max(1, tx.get("total", 1))):
                keep_sent(im, title, started, done)
            self.st.update(state="done" if done else "stopped", finished=time.time())
        except Exception as e:
            self.st.update(state="error", error=str(e), finished=time.time())


# --- A voice memo through the sound card (a radio with VOX, or any radio with PTT held): its recording, a tone first
# for VOX to key on (the first part of what it hears goes before the radio is on the air), then your callsign in Morse
VOX_LEAD_S = 0.5            # 1 kHz at half the level: VOX keys on it
MORSE = {"A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..",
         "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
         "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
         "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
         "7": "--...", "8": "---..", "9": "----.", "/": "-..-."}


def morse(text, wpm=20, hz=750, rate=RATE):
    """Text as Morse at wpm (PARIS timing), a tone with soft edges: float samples"""
    dot = int(rate * 1.2 / wpm)
    ramp = np.minimum(1, np.minimum(np.arange(dot), np.arange(dot)[::-1]) / max(1, int(rate * 0.005)))
    out = []
    for i, word in enumerate(text.upper().split()):
        if i:
            out.append(np.zeros(dot * 4))           # 7 dots between words (3 after the letter, 4 more)
        for ch in word:
            for j, sym in enumerate(MORSE.get(ch, "")):
                n = dot * (3 if sym == "-" else 1)
                t = np.arange(n) / rate
                env = np.ones(n)
                k = min(len(ramp) // 2, n // 2)
                env[:k], env[n - k:] = ramp[:k], ramp[len(ramp) - k:]
                out += [np.sin(2 * np.pi * hz * t) * env, np.zeros(dot)]
            out.append(np.zeros(dot * 2))           # 3 dots between letters
    return np.concatenate(out) if out else np.zeros(0)


def memo_audio(rid, s):
    """A recording ready for the sound card: VOX's tone (with VOX), the memo at full level, a pause, DE and the
    callsign in Morse. Float samples at RATE"""
    if not s["callsign"]:
        raise ValueError("Put your callsign in first: More > Callsign and pictures")
    with wave.open(os.path.join(rec_dir(rid), "memo.wav")) as w:
        rate, raw = w.getframerate(), w.readframes(w.getnframes())
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    pcm = np.interp(np.arange(int(len(pcm) * RATE / rate)) * rate / RATE, np.arange(len(pcm)), pcm)
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    if peak > 0:
        pcm = pcm * (0.9 / peak)
    parts = []
    if s["vox"]:
        t = np.arange(int(RATE * VOX_LEAD_S)) / RATE
        parts.append(0.5 * np.sin(2 * np.pi * 1000 * t))
    parts += [pcm, np.zeros(int(RATE * 0.4)), 0.7 * morse("DE " + s["callsign"]), np.zeros(int(RATE * 0.2))]
    out = np.concatenate(parts)
    if len(out) / RATE > AIR_MAX_S:
        raise ValueError("Too long for one go on the air")
    return out


def memo_path(s):
    """radio or card, for a memo on FM: Auto takes the radio when it answers on the cable and can play memos"""
    if s["send_via"] != "auto":
        return s["send_via"]
    st = bridge_status()
    up = (st.get("gps") or {}).get("state") in ("connected", "copying", "up to date")
    return "radio" if up and (st.get("voice") or {}).get("supported") else "card"


# How long each mode takes on the air (the panel's progress before the radio says how far it is)
MODE_SECONDS = {"robot36": 36, "martin1": 114, "scottie1": 110, "pd120": 127}


def send_path(s):
    """radio or card: Auto takes the radio when it answers on the cable with its SSTV screen open"""
    if s["send_via"] != "auto":
        return s["send_via"]
    st = (bridge_status().get("sstv") or {})
    return "radio" if st.get("supported") and st.get("open") else "card"


sender = Sender()


# --- Pictures heard (sstv_rx.py, tropo-sstv.service) ----------------------------------------------------------------

_rx_unit = {"at": 0.0, "state": None}


def rx_unit_state():
    """tropo-sstv.service: active or not (asked at most once a second: the page's poll and the live picture ask)"""
    now = time.monotonic()
    if _rx_unit["state"] is None or now - _rx_unit["at"] > 1.0:
        code, out = run("systemctl", "is-active", RX_UNIT)
        _rx_unit.update(at=now, state=out.splitlines()[0] if out else "unknown")
    return _rx_unit["state"]


def rx_status():
    st = {"service": rx_unit_state(), "via": "card"}
    try:
        with open(os.path.join(RX_RUN, "status.json")) as f:
            st.update(json.load(f))
    except (OSError, ValueError):
        pass
    if st["service"] != "active":
        st["state"] = "off"
    # The radio's pictures through the programming cable: shown while one comes in, or when the card isn't listening
    radio = (bridge_status().get("sstv") or {})
    if radio.get("forwarding"):
        try:
            with open(os.path.join(RADIO_RX_RUN, "status.json")) as f:
                r = json.load(f)
        except (OSError, ValueError):
            r = {"state": "listening"}
        if r.get("state") == "receiving" or st.get("state") != "receiving":
            r.update(via="radio", service=st["service"], radio_tx=radio.get("tx"), radio_rx=radio.get("rx"))
            return r
    return st


def received_id(rid):
    if not re.fullmatch(r"\d{8}-\d{6}(-tx)?", rid or ""):
        abort(404)
    return os.path.join(RECEIVED, rid)


def keep_sent(im, title, started, complete):
    """A picture sent, kept with the ones heard (the Pictures tab marks it Sent): exactly what went out."""
    try:
        os.makedirs(RECEIVED, exist_ok=True)
        pid = time.strftime("%Y%m%d-%H%M%S", time.localtime(started)) + "-tx"
        base = os.path.join(RECEIVED, pid)
        im.save(base + ".png")
        t = im.copy()
        t.thumbnail((360, 360))
        t.save(base + ".jpg", quality=80)
        with open(base + ".json", "w") as f:
            json.dump({"id": pid, "mode": title, "time": started, "complete": complete, "sent": True}, f)
    except OSError as e:
        print("Couldn't keep the sent picture:", e, flush=True)


def list_received():
    out = []
    try:
        names = sorted((n[:-5] for n in os.listdir(RECEIVED) if n.endswith(".json")), reverse=True)
    except OSError:
        return out
    for n in names:
        try:
            with open(os.path.join(RECEIVED, n + ".json")) as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            pass
    return out


# --- The radio's GPS copy (radio_link.py in the bridge writes it, gps_store.py) ----------------------------------

def gps_db():
    return gps_store.Store(GPS_DB)


# --- Packet radio (the bridge runs it; both open packet_store.py's file) -----------------------------------------

_pkt = {"db": None}
pkt_lock = threading.Lock()     # one connection, shared by the server's threads in turn


def pkt():
    if _pkt["db"] is None:
        _pkt["db"] = packet_store.Store(PACKET_DB)
    return _pkt["db"]


def pkt_unread():
    with pkt_lock:
        db = pkt()
        return db.aprs_unread() + db.mail_unread(db.get("mycall"))


def unread():
    """What hasn't been read yet, for the badges: the Messages tab's (APRS, emails, voice memos, Tropo Chat), the packet
    mailbox's (More > Packet radio), DMR data's (More > DMR data) and the 70 cm link's (More > 70 cm link)"""
    with pkt_lock:
        db = pkt()
        out = {"aprs": db.aprs_unread(), "mailbox": db.mail_unread(db.get("mycall")), "memos": db.memo_unread(),
               "packet_on": bool(db.settings().get("on"))}
    out["email"] = mail_unread()
    out["dmr"] = dmr_unread()
    out["tlink"] = tlink_unread()
    out["chat"] = CHAT.unread()
    return out


def summary_items(limit=5):
    """The newest things not read yet, for the Summary: APRS conversations, voice memos heard, the packet mailbox's
    messages for us"""
    items = []
    with pkt_lock:
        db = pkt()
        for c in db.aprs_conversations():
            if c["unread"]:
                items.append({"kind": "aprs", "who": (c["last_from"] or "You") + ", to everyone" if c["everyone"] else c["station"],
                              "t": c["last_t"], "ref": c["station"],
                              "text": "APRS · " + c["last_text"]})
        for m in db.memo_list(50):
            if m["dir"] == "in" and not m["read"] and m["file"]:
                items.append({"kind": "memo", "who": m["peer"] or "?", "t": m["t"], "ref": m["id"],
                              "text": "Voice memo · %.0f s" % ((m["ms"] or 0) / 1000)})
        me = (db.get("mycall") or "").split("-")[0]
        if me:
            for m in db.list_mail():
                if not m.get("read") and m["to"].split("-")[0] == me:
                    items.append({"kind": "mailbox", "who": m["from"], "t": m["t"], "ref": m["id"],
                                  "text": "Packet mailbox · " + m["subject"]})
    items += mail_summary_items()
    items += dmr_summary_items()
    items += tlink_summary_items()
    said = CHAT.newest()
    if said:
        items.append({"kind": "chat", "who": said["who"] or said["on"] or said["what"], "t": said["t"] or time.time(),
                      "ref": said["id"], "text": "Tropo Chat · " + (said["text"] or "A photo")})
    items.sort(key=lambda x: x["t"] or 0, reverse=True)
    return items[:limit]


# --- Tropo Chat (chat.py): a board of messages that every Tropo device on the same Wi-Fi has -------------------------

CHAT_DIR = os.path.join(DATA, "chat")
_clock = {"set": False}         # a phone's page has seen to it that this Pi's clock is right, or that it was


def chat_name():
    """What this Pi is called there: its hotspot's name, as its owner knows it by, or else its own"""
    return pi_slow().get("wifi_name") or socket.gethostname()


def clock_right():
    """Whether this Pi's clock can be gone by: set from the internet, from the radio's GPS, or by a phone's page"""
    return bool(_clock["set"] or pi_slow().get("clock_synced") or bridge_status().get("clock_set"))


CHAT = chat.Chat(CHAT_DIR, chat.PI, chat_name, sure=clock_right, log=lambda *a: print(*a, flush=True),
                 port=int(os.environ.get("TROPO_CHAT_PORT", chat.PORT)), at=os.environ.get("TROPO_CHAT_AT", ""))


@app.route("/api/chat", methods=["GET", "POST"])
def api_chat():
    """GET: the board, oldest message first, who else is on this Wi-Fi, and the name last written with (?rev=: without
    the messages when they are still those). POST {text, who, camera}: a message put on it, for everybody, with that one of
    the camera's photos; or as a form, with a photo of the phone's (photo)"""
    if request.method == "POST":
        if request.files:
            f = request.files.get("photo")
            return ok(id=CHAT.post(request.form.get("text") or "", request.form.get("who"), photo=f.stream if f else None))
        j = request.get_json(force=True) or {}
        return ok(id=CHAT.post(j.get("text") or "", j.get("who"), photo=CAM.photo(str(j["camera"])) if j.get("camera") else None))
    rev = request.args.get("rev", type=int)
    if not rev:
        CHAT.look()                     # it was opened just now
    return jsonify(ok=True, **CHAT.state(rev))


@app.route("/chat/<pid>.jpg")
def chat_photo(pid):
    """A message's photo (?small=1: for the list)"""
    try:
        return send_file(io.BytesIO(CHAT.photo(pid, small=request.args.get("small") == "1")), mimetype="image/jpeg", max_age=86400)
    except ValueError:
        abort(404)


@app.route("/api/chat/read", methods=["POST"])
def api_chat_read():
    CHAT.read()
    return ok()


@app.route("/api/chat/<pid>", methods=["DELETE"])
def api_chat_down(pid):
    """A message that was written on this Pi, taken down again everywhere"""
    CHAT.down(pid)
    return ok()


# --- Email by radio (mail_store.py's file, shared with the bridge, whose mail_link.py checks in over the radio, and at
# home with mail_home.py, which reads and sends the Gmail) --------------------------------------------------------

MAIL_DIR = os.path.join(DATA, "mail")
_mail = {"db": None}
mail_lock = threading.Lock()    # one connection, shared by the server's threads in turn
LIVE = ("asked", "starting", "calling", "exchanging", "hello", "relaying")


def mail():
    if _mail["db"] is None:
        _mail["db"] = mail_store.Store(MAIL_DIR)
    return _mail["db"]


def mail_mycall():
    """The radio's callsign as the bridge last read it, without its SSID"""
    with pkt_lock:
        return pkt().get("mycall")


def mail_unread():
    with mail_lock:
        return mail().unread()


def mail_summary_items():
    with mail_lock:
        return [{"kind": "email", "who": m["name"] or m["frm"] or "?", "t": m["t"], "ref": m["id"],
                 "text": "Email · " + (m["subject"] or "(no subject)")}
                for m in mail().box("in", limit=20) if not m["read"]]


def checkin_now(db):
    """The check-in as the page shows it. One the radio's side stopped telling about is over: the bridge isn't running
    (it takes the panel's ask within a second or two), or it stopped partway"""
    c = db.get("checkin")
    if c and c.get("state") in LIVE:
        asked = c["state"] == "asked"
        # Through a relay, and on the relay, a turn's answer takes three turns' time: longer between steps
        slow = c.get("via") or c.get("role") == "relay"
        if time.time() - (c.get("at") or c.get("t0") or 0) > (30 if asked else 150 if slow else 90):
            why = "The radio's side didn't answer: is the cable's bridge running (More > Weather station)?" if asked \
                else "The check-in stopped: the radio's side went quiet"
            c = dict(c, state="failed", error=why, step=why, t=time.time())
            db.put("checkin", c, bump="checkin")
            if c.get("role") in ("field", "relay"):
                db.put("last_checkin", c)
    return c


def mail_public(st, db):
    """The settings for the page: never the password, only whether there is one"""
    out = dict(st)
    out.update(has_password=bool(db.secret()), mycall=mail_mycall(), text_max=mf.TEXT_MAX, file_max=mf.FILE_MAX)
    return out


def mail_power(st):
    """The Mail page's power picker (radio_power.py): the radio's levels by name for the way mail goes, the one picked
    (None: the radio's own setting), and what the bridge says of the radio: the level it sends at by itself, whether
    mail's is on it now"""
    return radio_power.page(st, bridge_status().get("mail_power"))


def mail_status_kw():
    """For /api/status: how mail stands, in a few words"""
    with mail_lock:
        db = mail()
        st = db.settings()
        out = {"role": st["role"], "home_call": st["home_call"], "unread": db.unread(), "checkin": checkin_now(db),
               "last": db.get("last_checkin"), "revs": db.revs(), "outbox": len(db.box("out")),
               "ready": st["role"] in ("field", "relay") and bool(st["home_call"])}
        if st["role"] == "home":
            out.update(ready=bool(st["address"]) and bool(db.secret()), answer=st["answer"],
                       mailbox=db.get("mailbox"), waiting=len(db.box("wait")))
    out["power"] = mail_power(st)       # (the bridge's status is read outside mail's lock)
    return {"mail": out}


def mail_book(db):
    """Addresses for the To field: those written to and heard from, the newest first"""
    seen = []
    for m in db.box("in", "out", "sent", limit=200):
        for a in ([m["frm"]] if m["box"] == "in" else m["rcpt"]):
            if a and "@" in a and a not in seen:
                seen.append(a)
    return seen[:40]


def field_call(db):
    me = mail_mycall()
    return "%s-%d" % (me, db.settings()["field_ssid"]) if me else ""


def draft_view(db, d):
    st = db.settings()
    blob = db.draft_blob(d, field_call(db))
    return {"draft": d, "bytes": len(blob), "air_s": round(mf.air_s(len(blob)), 1), "max_s": st["email_s"],
            "room": max(0, mf.bytes_for(st["email_s"]) - len(blob))}


@app.route("/api/mail")
def api_mail():
    """What the Mail screen shows. In the field: the inbox, what waits at home, the outbox, the check-in. At home: the
    mailbox, what waits for the field, what's held, what the field sent"""
    with mail_lock:
        db = mail()
        st = db.settings()
        out = {"settings": mail_public(st, db), "revs": db.revs(), "checkin": checkin_now(db),
               "last": db.get("last_checkin")}
        if st["role"] == "home":
            out["home"] = {"mailbox": db.get("mailbox"), "wait": db.box("wait", limit=50),
                           "held": db.box("held", limit=50), "sent": db.box("send", "mailed", "failed", limit=50),
                           "approved": len(db.approved())}
        else:
            d = db.draft(create=False)
            out.update(inbox=db.box("in", limit=100), outbox=list(reversed(db.box("out", limit=50))),
                       sent=db.box("sent", limit=30), waiting=db.waiting(), want=db.get("want", []),
                       rest=db.get("rest", []), book=mail_book(db),
                       draft=bool(d and (d["subject"] or d["body"] or d["rcpt"] or d["atts"])))
    out["power"] = mail_power(st)
    return jsonify(out)


@app.route("/api/mail/<int:mid>")
def api_mail_get(mid):
    with mail_lock:
        db = mail()
        m = db.msg(mid)
        if m is None:
            abort(404)
        if m["box"] == "in" and not m["read"]:
            db.mark_read(mid)
    return jsonify(msg=m)


@app.route("/api/mail/<int:mid>", methods=["DELETE"])
def api_mail_delete(mid):
    with mail_lock:
        db = mail()
        m = db.msg(mid, full=False)
        if m is not None and m["box"] == "send":
            raise ValueError("It's on its way to the mailbox")
        if m is not None:
            db.delete(mid)
    return ok()


@app.route("/mail/files/<int:mid>/<name>")
def mail_file(mid, name):
    with mail_lock:
        db = mail()
        m = db.msg(mid, full=False)
        folder = db.folder_of(mid)
    a = m and next((a for a in m["atts"] if name in (a.get("file"), a.get("sent_file"))), None)
    if a is None or (m["box"] == "draft" and a["kind"] != "photo"):
        abort(404)
    path = os.path.join(folder, os.path.basename(name))
    if a["kind"] == "photo":
        return send_file(path, mimetype="image/webp", max_age=0)
    return send_file(path, as_attachment=True, download_name=a["name"], max_age=0)


# The email being written (one at a time): its text, then photos shrunk to fit its minute on the air and files of
# 5 KB at most, packed; queued for the next check-in when it's done

@app.route("/api/mail/draft")
def api_mail_draft():
    with mail_lock:
        db = mail()
        return jsonify(ok=True, **draft_view(db, db.draft()))


@app.route("/api/mail/draft", methods=["POST"])
def api_mail_draft_save():
    j = request.get_json(force=True) or {}
    with mail_lock:
        db = mail()
        d = db.draft()
        kw = {}
        if "to" in j:
            kw["rcpt"] = [a for a in re.split(r"[,;\s]+", str(j["to"]).strip()) if a][:10]
        if "subject" in j:
            kw["subject"] = re.sub(r"[\r\n]+", " ", str(j["subject"]))[:120]
        if "text" in j:
            kw["body"] = str(j["text"]).replace("\r\n", "\n")[:mf.TEXT_MAX]
        if "approve" in j:
            kw["approve"] = 1 if j["approve"] else 0
        db.set(d["id"], **kw)
        return jsonify(ok=True, **draft_view(db, db.msg(d["id"])))


PHOTO_SIZES = (("small", 2600), ("medium", 4200), ("large", 6000))  # a photo's bytes at most, by the size picked:
                                                                      # about 24, 38 and 54 s on the air


def draft_add(kind, name, data, extra, orig=None):
    """An attachment into the draft: its file (and for a photo, the photo as it came, for another size), its entry"""
    with mail_lock:
        db = mail()
        d = db.draft()
        folder = db.folder_of(d["id"])
        os.makedirs(folder, exist_ok=True)
        k = max([int(a["sent_file"].split("-")[0]) for a in d["atts"]] + [-1]) + 1
        fn = "%d-%s" % (k, name) + (".z" if kind == "file" else "")
        with open(os.path.join(folder, fn), "wb") as f:
            f.write(data)
        a = {"name": name, "kind": kind, "sent_file": fn, "bytes": len(data)}
        if orig is not None:
            a["file"], a["orig_file"] = fn, "%d-orig" % k
            with open(os.path.join(folder, a["orig_file"]), "wb") as f:
                f.write(orig)
        a.update(extra)
        db.set(d["id"], atts=d["atts"] + [a])
        v = draft_view(db, db.msg(d["id"]))
        if v["air_s"] > v["max_s"] + 0.05:          # written meanwhile: too much now
            db.set(d["id"], atts=d["atts"])
            for x in (fn, a.get("orig_file")):
                if x:
                    os.remove(os.path.join(folder, x))
            raise ValueError("No room for it in this email's %.0f s on the air" % v["max_s"])
        return v


def photo_sizes(data, room):
    """The photo at each size that fits in room bytes, as WebP: {size: (bytes, width, height)}"""
    im = mail_filter.open_image(data)
    out = {}
    for name, most in PHOTO_SIZES:
        got = mail_filter.fit_photo(im, min(most, room))
        if got is not None and (not out or got[1] > list(out.values())[-1][1]):
            out[name] = got             # a size only if it's bigger than the one before
        if most >= room:
            break
    return out


@app.route("/api/mail/draft/photo", methods=["POST"])
def api_mail_draft_photo():
    """A photo: shrunk to the biggest of three sizes that fits what's left of the email's minute (smaller still if
    none does). The page shrinks a camera's photo to 1280 px before it comes"""
    f = request.files.get("photo")
    if f is None:
        raise ValueError("No photo came")
    data = f.read()
    oname = mf.clean_name(request.form.get("name") or f.filename or "photo")
    stem = os.path.splitext(oname)[0][:40] or "photo"
    with mail_lock:
        db = mail()
        v = draft_view(db, db.draft())
    budget = v["room"] - len(stem) - 12
    if budget < 900:
        raise ValueError("No room for a photo: this email takes %.0f s of its %.0f on the air already" % (
            v["air_s"], v["max_s"]))
    try:
        sizes = photo_sizes(data, budget)
    except ValueError as ex:
        raise ValueError("That photo: %s" % ex)
    if not sizes:
        raise ValueError("Even shrunk, the photo doesn't fit what's left of this email's %.0f s" % v["max_s"])
    pick = list(sizes)[-1]
    webp, w, h = sizes[pick]
    extra = {"w": w, "h": h, "orig": int(request.form.get("orig_bytes") or len(data)), "orig_name": oname,
             "size": pick, "sizes": {n: len(b[0]) for n, b in sizes.items()}}
    return ok(**draft_add("photo", stem + ".webp", webp, extra, orig=data))


@app.route("/api/mail/draft/att/<int:k>/size", methods=["POST"])
def api_mail_draft_photo_size(k):
    """A photo in the draft at another size"""
    size = (request.get_json(force=True) or {}).get("size")
    most = dict(PHOTO_SIZES).get(size)
    if most is None:
        raise ValueError("Smaller, medium or larger")
    with mail_lock:
        db = mail()
        d = db.draft()
        if not 0 <= k < len(d["atts"]) or not d["atts"][k].get("orig_file"):
            raise ValueError("That photo has gone")
        a = dict(d["atts"][k])
        folder = db.folder_of(d["id"])
        with open(os.path.join(folder, a["orig_file"]), "rb") as f:
            data = f.read()
        room = draft_view(db, d)["room"] + a["bytes"]
    got = mail_filter.fit_photo(mail_filter.open_image(data), min(most, room))
    if got is None:
        raise ValueError("At that size it doesn't fit this email's minute on the air")
    webp, w, h = got
    with mail_lock:
        db = mail()
        d = db.draft()
        with open(os.path.join(folder, a["sent_file"]), "wb") as f:
            f.write(webp)
        a.update(bytes=len(webp), w=w, h=h, size=size)
        db.set(d["id"], atts=d["atts"][:k] + [a] + d["atts"][k + 1:])
        return ok(**draft_view(db, db.msg(d["id"])))


@app.route("/api/mail/draft/file", methods=["POST"])
def api_mail_draft_file():
    f = request.files.get("file")
    if f is None:
        raise ValueError("No file came")
    data = f.read()
    name = mf.clean_name(f.filename or "file")
    packed = mf.pack_file(data)
    if len(packed) > mf.FILE_MAX:
        raise ValueError("%s is %s packed: a file can be %d KB at most by radio (photos are shrunk instead)" % (
            name, mail_filter.size_text(len(packed)), mf.FILE_MAX // 1024))
    return ok(**draft_add("file", name, packed, {"orig": len(data)}))


@app.route("/api/mail/draft/att/<int:k>", methods=["DELETE"])
def api_mail_draft_att(k):
    with mail_lock:
        db = mail()
        d = db.draft()
        if 0 <= k < len(d["atts"]):
            for x in (d["atts"][k]["sent_file"], d["atts"][k].get("orig_file")):
                try:
                    if x:
                        os.remove(os.path.join(db.folder_of(d["id"]), x))
                except OSError:
                    pass
            db.set(d["id"], atts=d["atts"][:k] + d["atts"][k + 1:])
        return jsonify(ok=True, **draft_view(db, db.msg(d["id"])))


@app.route("/api/mail/draft", methods=["DELETE"])
def api_mail_draft_discard():
    with mail_lock:
        db = mail()
        d = db.draft(create=False)
        if d is not None:
            db.delete(d["id"])
    return ok()


@app.route("/api/mail/draft/send", methods=["POST"])
def api_mail_draft_send():
    """The draft into the outbox: it goes at the next check-in"""
    with mail_lock:
        db = mail()
        st = db.settings()
        if st["role"] != "field":
            raise ValueError("Make this Pi the field station first (More > Mail)")
        d = db.draft(create=False)
        if d is None:
            raise ValueError("Nothing to send")
        rcpt = mf.parse_addrs(",".join(d["rcpt"]))
        if not (d["subject"].strip() or d["body"].strip() or d["atts"]):
            raise ValueError("Write something first")
        v = draft_view(db, d)
        if v["air_s"] > v["max_s"] + 0.05:
            raise ValueError("It takes %.0f s on the air, %.0f at most: take out a photo or some text" % (
                v["air_s"], v["max_s"]))
        blob = db.draft_blob(dict(d, rcpt=rcpt), field_call(db))
        db.set(d["id"], box="out", rcpt=rcpt, blob=blob, bytes=len(blob), air_s=round(mf.air_s(len(blob)), 1),
               state="out", t=time.time())
    return ok(id=d["id"])


@app.route("/api/mail/<int:mid>/reply", methods=["POST"])
def api_mail_reply(mid):
    """A new draft, to whoever sent this one"""
    with mail_lock:
        db = mail()
        m = db.msg(mid)
        if m is None or m["box"] != "in" or "@" not in (m["frm"] or ""):
            raise ValueError("There's no address to reply to")
        old = db.draft(create=False)
        if old is not None:
            db.delete(old["id"])
        subject = m["subject"] or ""
        d = db.draft()
        db.set(d["id"], rcpt=[m["frm"]], subject=subject if subject.lower().startswith("re:") else "Re: " + subject)
        return jsonify(ok=True, **draft_view(db, db.msg(d["id"])))


@app.route("/api/mail/<int:mid>/rest", methods=["POST"])
def api_mail_rest(mid):
    """The rest of a long email, at the next check-in"""
    with mail_lock:
        db = mail()
        m = db.msg(mid, full=False)
        if m is None or m["box"] != "in" or not m["more"]:
            raise ValueError("There's no more of it at home")
        rest = db.get("rest", [])
        if m["num"] not in rest:
            db.put("rest", (rest + [m["num"]])[-5:], bump="waiting")
    return ok()


@app.route("/api/mail/want", methods=["POST"])
def api_mail_want():
    """An email waiting at home: get it first at the next check-in, or not"""
    j = request.get_json(force=True) or {}
    num = int(j.get("num", -1))
    with mail_lock:
        db = mail()
        want = [n for n in db.get("want", []) if n != num]
        if j.get("on"):
            want.append(num)
        db.put("want", want[-20:], bump="waiting")
    return ok(want=want)


@app.route("/api/mail/checkin", methods=["POST"])
def api_mail_checkin():
    with mail_lock:
        db = mail()
        st = db.settings()
        if st["role"] != "field" or not st["home_call"]:
            raise ValueError("Set mail up first (More > Mail)")
        if (checkin_now(db) or {}).get("state") in LIVE:
            raise ValueError("A check-in is under way")
        db.put("checkin", {"role": "field", "state": "asked", "step": "Asking the radio", "t0": time.time(),
                           "at": time.time(), "tx_s": 0, "budget": st["checkin_s"]}, bump="checkin")
        db.add_cmd("checkin")
    return ok()


@app.route("/api/mail/cancel", methods=["POST"])
def api_mail_cancel():
    with mail_lock:
        db = mail()
        db.add_cmd("cancel")
        c = db.get("checkin") or {}
        if c.get("state") == "asked":
            db.put("checkin", dict(c, state="stopped", step="Stopped", t=time.time()), bump="checkin")
    return ok()


@app.route("/api/mail/settings")
def api_mail_settings():
    with mail_lock:
        db = mail()
        st = db.settings()
        pub, approved = mail_public(st, db), db.approved()
    return jsonify(settings=pub, approved=approved, power=mail_power(st))


@app.route("/api/mail/settings", methods=["POST"])
def api_mail_settings_save():
    j = request.get_json(force=True) or {}
    with mail_lock:
        db = mail()
        if "password" in j:
            pw = re.sub(r"\s+", "", str(j.pop("password") or ""))
            if pw and not 8 <= len(pw) <= 64:
                raise ValueError("That isn't an app password: Gmail's are 16 letters")
            db.set_secret(pw)
        st = db.set_settings({k: v for k, v in j.items() if k in mail_store.DEFAULTS})
        pub = mail_public(st, db)
    return ok(settings=pub, power=mail_power(st))


@app.route("/api/mail/approved", methods=["POST"])
def api_mail_approve():
    """A sender approved: their emails go to the field, and those held for want of it go now"""
    j = request.get_json(force=True) or {}
    with mail_lock:
        db = mail()
        if j.get("id"):
            m = db.msg(int(j["id"]), full=False)
            if m is None or m["box"] != "held":
                raise ValueError("It's no longer held")
            addr = db.approve(m["frm"], m["name"] or "", how="by hand")
        else:
            addr = db.approve(j.get("addr", ""), j.get("name", ""), how="by hand")
        n = mail_home.let_through(db, addr)
        return ok(addr=addr, let=n, approved=db.approved())


@app.route("/api/mail/approved", methods=["DELETE"])
def api_mail_unapprove():
    with mail_lock:
        db = mail()
        db.unapprove(request.args.get("addr", ""))
        return ok(approved=db.approved())


@app.route("/api/mail/home/check", methods=["POST"])
def api_mail_home_check():
    """Sign in to the mailbox now, to see the address and app password work"""
    with mail_lock:
        db = mail()
        st, pw = db.settings(), db.secret()
    good, text = mail_home.check_login(st, pw)
    return ok(good=good, text=text)


@app.route("/api/mail/home/now", methods=["POST"])
def api_mail_home_now():
    """Read the mailbox now, not at its next turn"""
    with mail_lock:
        mail().put("mailbox_now", time.time(), bump="mailbox_now")
    return ok()


# --- Voice memos (voice_memo.py): recordings from the phone, sent as packet data (the bridge's packet radio) or on FM
# (the radio plays it: radio_link.py takes it from VOICE_SPOOL); the memos heard (the bridge keeps them) ----------

MEMOS = os.path.join(DATA, "memos")             # the bridge's TROPO_DATA/memos: heard-<id>.wav, rec/<id>/
MEMO_REC = os.path.join(MEMOS, "rec")
VOICE_SPOOL = os.environ.get("VOICE_SPOOL", "/run/tropo-bridge/voice")   # radio_link.py takes job.* from here
REC_RE = re.compile(r"^[0-9a-f]{12}$")
memo_lock = threading.Lock()                    # one encoding at a time (a Pi has little to spare)


def memo_unread():
    with pkt_lock:
        return pkt().memo_unread()


def rec_dir(rid):
    if not REC_RE.match(str(rid)):
        abort(404)
    path = os.path.join(MEMO_REC, rid)
    if not os.path.isdir(path):
        abort(404)
    return path


def list_recordings():
    out = []
    try:
        names = os.listdir(MEMO_REC)
    except OSError:
        return out
    for n in names:
        try:
            with open(os.path.join(MEMO_REC, n, "meta.json")) as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            pass
    return sorted(out, key=lambda m: m.get("t", 0), reverse=True)


def memo_bits(folder, mode):
    """The recording's Codec2 bits in mode, made once"""
    path = os.path.join(folder, "memo-%s.c2" % mode)
    if not os.path.exists(path):
        if not voice_memo.have_codec():
            raise ValueError("The Pi needs Codec2 for voice memos as data: run the install again")
        with memo_lock:
            bits = voice_memo.encode(voice_memo.read_wav(os.path.join(folder, "memo.wav")), mode)
        with open(path + ".part", "wb") as f:
            f.write(bits)
        os.replace(path + ".part", path)
    return path


# --- The Pi ------------------------------------------------------------------------------------------------------

_slow = {"at": 0.0, "v": None}


def pi_slow():
    """The Pi's addresses, whether its clock is set from the internet, its sound card, its Wi-Fi's name, what a USB
    Wi-Fi adapter is joined to: a command each, and they change seldom, so asked every 10 s rather than on each poll
    of the page (a Pi 3 has little to spare while it sends)"""
    now = time.monotonic()
    if _slow["v"] is None or now - _slow["at"] > 10:
        code, out = run("timedatectl", "show", "-p", "NTPSynchronized", "--value")
        _slow.update(at=now, v={"addresses": run("hostname", "-I")[1].split(), "clock_synced": out.strip() == "yes",
                                "card": sound_card()[1], "wifi_name": hotspot_name(),
                                "read_only": card_read_only(), "wifi_adapter_link": adapter_link(),
                                "wifi_band": hotspot_band(), "wifi_5": wifi_can_5()})
    return dict(_slow["v"])


def card_read_only(mounts="/proc/mounts"):
    """Whether the SD card was made read-only (install.sh --readonly: the root an overlay in memory), so that what is
    changed lasts only until the Pi restarts"""
    try:
        with open(mounts) as f:
            return any(line.split()[1:3] == ["/", "overlay"] for line in f)
    except OSError:
        return False


# --- The Pi's own Wi-Fi: the hotspot install.sh makes (NetworkManager's tropo-hotspot). Renamed from the Pi page; an
# update keeps the name and the password ----------------------------------------------------------------------------

HOTSPOT = "tropo-hotspot"
_wifi = {"error": None, "t": 0.0}
# The hotspot's band. install.sh makes it on 2.4 GHz: everything can join it and it reaches furthest, at the slowest a
# Pi's Wi-Fi goes (one aerial and a 20 MHz channel: 72 Mbit/s at the very best). A Pi whose own Wi-Fi has 5 GHz (a
# 3 B+, a 4, a 5) can have it there instead, 80 MHz wide (433 Mbit/s): several times faster up close, not as far, and
# no use to what has 2.4 GHz alone (a Tropo Deck, a Pico W). The Pi page changes it; NetworkManager's profile keeps
# it, and install.sh carries it through an update. Asked for there, 5 GHz is on trial until something has joined it:
# BAND_WAIT_S after the hotspot started there with nothing on it, the Pi goes back to 2.4 GHz by itself, so that a
# Wi-Fi nothing can join never shuts you out of a Pi in the field. BAND_TRIAL is there as long as the trial lasts, so
# a restart of the panel or the Pi doesn't lose it; 5 GHz put there by hand (nmcli) has none and is left alone.
#
# Channel 36: every 5 GHz radio has it, it needs no watch for radar, New Zealand allows it indoors and out (the GURL
# for short range devices, 2022: 5150 to 5350 MHz for WLAN, 1 W e.i.r.p.), and from channel 149 up NetworkManager
# 1.52 works out the middle of an 80 MHz channel wrongly. The width is NetworkManager's own number for it (80, 0 for
# its choice, which is 20 MHz); one that knows no widths (before 1.50: Bookworm's) makes 5 GHz 20 MHz wide.
BANDS = {"2.4": ("bg", "6", "0"), "5": ("a", "36", "80")}
BAND_WAIT_S = 300
BAND_NOTE_S = 900
BAND_TRIAL = os.path.join(DATA, "hotspot5.json")
_band = {"trial": None, "until": None, "note": None, "t": 0.0, "can5": {}}
_band_lock = threading.RLock()
# The shack Pi with a USB Wi-Fi adapter plugged in: the hotspot on the Pi's own Wi-Fi and the home network on the
# adapter, by themselves (wifi_adapter.py). Started below, on the shack Pi only
WIFI = wifi_adapter.Watch(run)


def shack_pi():
    """Whether this is the shack Pi (install.sh --desktop), as its updates know it"""
    return "--desktop" in pi_update.options()


def adapter_link():
    """What the shack Pi's USB Wi-Fi adapter is joined to, and how fast: the network, the band, the Wi-Fi generation,
    the channel's width and the rate it last sent at (wifi_adapter.link). When it isn't on a network, {"home"}:
    whether one is set up on the Pi for it to join, where that can be told. None with no adapter in, or when it can't
    be told"""
    if WIFI.done != "both":
        return None
    usb = wifi_adapter.radios(WIFI.sys_net)[1]
    got = wifi_adapter.link(usb[0], run) if usb else None
    if got == {}:
        home = wifi_adapter.home_network(run)
        if home is not None:
            got["home"] = bool(home)
    return got


def hotspot_name():
    """The hotspot's name (its SSID), or None where there is none"""
    try:
        p = subprocess.run(("nmcli", "-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", HOTSPOT),
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    name = p.stdout.rstrip("\n")
    return name if p.returncode == 0 and name else None


def hotspot_restart():
    """The hotspot up again under its new name, if it was up (every phone on it drops off and joins the new one)"""
    code, out = run("nmcli", "-g", "NAME", "connection", "show", "--active")
    if code == 0 and HOTSPOT in out.splitlines():
        code, out = run("nmcli", "connection", "up", HOTSPOT, timeout=60)
        if code != 0:
            _wifi.update(error=out or "nmcli connection up failed", t=time.time())
            print("The hotspot didn't come up again:", out, flush=True)


@app.route("/api/wifi", methods=["POST"])
def api_wifi():
    """A new name for the Pi's Wi-Fi: set at once, the hotspot started again under it a second and a half after the
    answer has gone (the phone asking drops off with the rest). Only from the panel (X-Tropo)"""
    if request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    name = str((request.get_json(force=True) or {}).get("name", "")).strip()
    if not name:
        raise ValueError("A name, please")
    if len(name.encode("utf-8")) > 32:
        raise ValueError("A Wi-Fi name is 32 bytes at most (fewer letters with accents or emoji)")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Letters, numbers, spaces and punctuation only")
    if hotspot_name() is None:
        raise ValueError("The Pi has no hotspot to rename: update it (More > The Pi)")
    code, out = run("nmcli", "connection", "modify", HOTSPOT, "802-11-wireless.ssid", name)
    if code != 0:
        raise ValueError("NetworkManager said no: " + (out or "nmcli failed"))
    _slow["v"] = None                       # the Pi page shows the new name at its next look
    _wifi.update(error=None, t=time.time())
    threading.Timer(1.5, hotspot_restart).start()
    return ok(name=name)


def hotspot_band():
    """The band the hotspot's profile is on, "2.4" or "5"; None where there is no hotspot (or NetworkManager isn't
    answering)"""
    code, out = run("nmcli", "-e", "no", "-g", "802-11-wireless.band", "connection", "show", HOTSPOT)
    return None if code != 0 else "5" if out.strip() == "a" else "2.4"


def hotspot_device():
    """The radio the hotspot is up on, or None when it isn't up"""
    up = wifi_adapter.running(run) or {}
    return next((dev for dev, name in up.items() if name == HOTSPOT), None)


def wifi_can_5():
    """Whether the hotspot's radio (the Pi's own Wi-Fi; a Pi with none, its first adapter) may be an access point on
    5 GHz's channel 36, as iw lists that radio's channels. True as well when that can't be asked: the try tells"""
    own, usb = wifi_adapter.radios(WIFI.sys_net)
    dev = (own + usb + [None])[0]
    if dev is None:
        return False
    can, at = _band["can5"].get(dev, (None, 0.0))
    if can is None or (not can and time.monotonic() - at > 300):
        # (a yes is kept; a no is asked again every 5 minutes: until the country is set at boot, no 5 GHz is allowed)
        try:
            with open(os.path.join(WIFI.sys_net, dev, "phy80211", "name")) as f:
                phy = f.read().strip()
        except OSError:
            return True
        code, out = run("iw", "phy", phy, "info")
        if code != 0:
            return True
        m = re.search(r"^\s*\* 5180(?:\.\d+)? MHz \[36\](.*)$", out, re.M)
        can = bool(m) and not re.search(r"disabled|no IR|passive", m.group(1), re.I)
        _band["can5"][dev] = (can, time.monotonic())
    return can


def hotspot_set(band):
    """The hotspot's profile put on a band (BANDS), with its channel's width where NetworkManager knows widths:
    (True, "") when NetworkManager took it, else (False, why not)"""
    b, channel, width = BANDS[band]
    cmd = ("nmcli", "connection", "modify", HOTSPOT, "802-11-wireless.band", b, "802-11-wireless.channel", channel)
    code, out = run(*cmd, "802-11-wireless.channel-width", width)
    if code != 0:
        code, out = run(*cmd)
    return code == 0, out


def hotspot_up():
    """The hotspot started, or started again: None when it is up, else why not"""
    code, out = run("nmcli", "-w", "45", "connection", "up", HOTSPOT, timeout=60)
    return None if code == 0 else out or "nmcli connection up failed"


def band_trial(on):
    """5 GHz on trial (just asked for on the Pi page), or no longer: joined, or given up"""
    _band.update(trial=on, until=None)
    try:
        if on:
            os.makedirs(DATA, exist_ok=True)
            with open(BAND_TRIAL, "w") as f:
                json.dump({"t": time.time()}, f)
        elif os.path.exists(BAND_TRIAL):
            os.remove(BAND_TRIAL)
    except OSError as e:
        print("The hotspot's band:", e, flush=True)


def band_restart(band):
    """The hotspot started again on the band its profile was just given, if it was up (whoever is on it drops off
    and joins again: the name and the password stay). 5 GHz that doesn't start is given up: back on 2.4 GHz, and the
    Pi page says why"""
    with _band_lock:
        if hotspot_device() is None:
            return                              # not up (the shack Pi with no adapter in): there when it next is
        why = hotspot_up()
        if why is None:
            return
        print("The hotspot didn't start on %s GHz: %s" % (band, why), flush=True)
        if band == "5":
            hotspot_set("2.4")
            again = hotspot_up()
            band_trial(False)
            _band.update(note="The Wi-Fi didn't start on 5 GHz (%s), so it is back on 2.4 GHz." % why, t=time.time())
            if again is not None:
                _wifi.update(error=again, t=time.time())
        else:
            _wifi.update(error=why, t=time.time())
        _slow["v"] = None


def hotspot_joined(dev):
    """Whether anything has joined the hotspot, up on this radio on 5 GHz: True or False. None when it can't be told:
    it is still on 2.4 GHz (its profile changed, not started again yet), or iw can't say. The Pi's own USB Wi-Fi
    adapter doesn't count (wifi_adapter.off_own)"""
    code, out = run("iw", "dev", dev, "info")
    m = re.search(r"^\s*channel \d+ \((\d+)", out, re.M) if code == 0 else None
    if m and int(m.group(1)) < 4900:
        return None
    code, out = run("iw", "dev", dev, "station", "dump")
    if code != 0:
        return None
    own = {wifi_adapter.address_now(n, WIFI.sys_net) for n in sum(wifi_adapter.radios(WIFI.sys_net), [])}
    return any(who.upper() not in own for who in re.findall(r"^Station (\S+)", out, re.M))


def band_look(now=None):
    """One look at a hotspot whose 5 GHz is on trial: "joined" when something is on it (it stays there from now on),
    "back" when nothing was BAND_WAIT_S after it started and it was put back on 2.4 GHz, else None. The clock runs
    only while the hotspot is up there, and not at all where it can't be told who is on it"""
    now = time.time() if now is None else now
    with _band_lock:
        if _band["trial"] is None:                  # the panel just started
            _band["trial"] = os.path.exists(BAND_TRIAL)
        if not _band["trial"]:
            return None
        band = hotspot_band()
        if band == "2.4":
            band_trial(False)                       # put back by hand
            return None
        dev = hotspot_device() if band else None
        joined = hotspot_joined(dev) if dev else None
        if joined is None:
            _band["until"] = None
            return None
        if joined:
            band_trial(False)
            return "joined"
        if _band["until"] is None:
            _band["until"] = now + BAND_WAIT_S
        if now < _band["until"] or not hotspot_set("2.4")[0]:
            return None                             # (NetworkManager saying no: at the next look, then)
        why = hotspot_up()
        band_trial(False)
        _band.update(note="Nothing joined the Wi-Fi on 5 GHz in %d minutes, so it is back on 2.4 GHz."
                     % (BAND_WAIT_S // 60), t=now)
        if why is not None:
            _wifi.update(error=why, t=now)
        _slow["v"] = None
        print(_band["note"], flush=True)
        return "back"


def band_loop():
    while True:
        try:
            band_look()
        except Exception as e:                  # a look that went wrong must not be the last
            print("Hotspot band look-out:", repr(e), flush=True)
        time.sleep(5)


def awake_loop():
    """The phones that have gone quiet kept on the hotspot (hotspot_awake.py), as long as the panel runs"""
    said = None
    while True:
        try:
            hotspot_awake.look(HOTSPOT_IP, run, WIFI.sys_net)
            said = None
        except Exception as e:                  # said once, not at every look
            if repr(e) != said:
                said = repr(e)
                print("Hotspot, keeping quiet phones on it:", said, flush=True)
        time.sleep(hotspot_awake.LOOK_S)


@app.route("/api/wifi/band", methods=["POST"])
def api_wifi_band():
    """The Pi's Wi-Fi on 2.4 GHz or on 5 GHz: its profile changed at once, and the hotspot, if it is up, started
    again there a second and a half after the answer has gone (the phone asking drops off with the rest, and joins
    again by itself: the name and the password stay). Only from the panel (X-Tropo)"""
    if request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    band = str((request.get_json(force=True) or {}).get("band", ""))
    if band not in BANDS:
        raise ValueError("2.4 or 5")
    was = hotspot_band()
    if was is None:
        raise ValueError("The Pi has no hotspot to change: update it (More > The Pi)")
    if band == "5" and not wifi_can_5():
        raise ValueError("This Pi's Wi-Fi has no 5 GHz it may use for this")
    if band != was:
        with _band_lock:
            took, why = hotspot_set(band)
            if not took:
                raise ValueError("NetworkManager said no: " + (why or "nmcli failed"))
            band_trial(band == "5")
            _band["note"] = None
        _slow["v"] = None                       # the Pi page shows it at its next look
        _wifi.update(error=None, t=time.time())
        threading.Timer(1.5, band_restart, (band,)).start()
    return ok(band=band)


def pi_status():
    st = {"time": time.time()}
    try:
        with open("/proc/uptime") as f:
            st["uptime"] = float(f.read().split()[0])
    except OSError:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            st["cpu_c"] = int(f.read()) / 1000
    except (OSError, ValueError):
        pass
    try:
        du = shutil.disk_usage(DATA if os.path.isdir(DATA) else "/")
        st["free_mb"] = du.free // 1048576
    except OSError:
        pass
    st.update(pi_slow())
    st["name"] = os.uname().nodename + ".local"
    if _power["error"] and time.time() - _power["t"] < 300:
        st["power_error"] = ("Didn't restart: " if _power["action"] == "reboot" else "Didn't shut down: ") + _power["error"]
    if _wifi["error"] and time.time() - _wifi["t"] < 300:
        st["wifi_error"] = "The hotspot didn't start again: " + _wifi["error"]
    if _band["until"]:                              # on 5 GHz with nothing on it yet: how long it has
        st["wifi_band_left"] = max(0, int(_band["until"] - time.time()))
    if _band["note"] and time.time() - _band["t"] < BAND_NOTE_S:
        st["wifi_band_note"] = _band["note"]
    st["wifi_adapter"] = WIFI.done == "both"        # a USB Wi-Fi adapter is in, and the Pi is on both
    if WIFI.done == "both" and WIFI.own:            # it had been joined to the Pi's own hotspot, and was taken off
        st["wifi_adapter_own"] = True
    if WIFI.done == "left" and WIFI.why:
        st["wifi_adapter_error"] = WIFI.why + ", so the Pi's own Wi-Fi stays on it and the hotspot stays off. " \
            "Take the adapter out and plug it in again to try once more."
    return st


# --- The web page and its API ------------------------------------------------------------------------------------

def ok(**kw):
    return jsonify(ok=True, **kw)


@app.errorhandler(ValueError)
def bad_request(e):
    return jsonify(ok=False, error=str(e)), 400


# --- The captive portal ----------------------------------------------------------------------------------------
# install.sh points the names phones ask "is there internet?" (captive.apple.com and the like) at the Pi, on its
# hotspot only. Such a request isn't for one of the Pi's own names, so it is sent to the panel: the phone takes that
# for a Wi-Fi with a sign-in page and opens the panel by itself as it joins. The Pi never says "internet here" while it
# has none, so the phone keeps using its mobile data (on an iPhone: Cancel, then Use Without Internet, when done). At
# home, with the internet through the Pi's Ethernet, a phone that has seen the panel is told there is internet, so it
# can use it (its pop-up then shows Done).

HOTSPOT_IP = "10.42.0.1"
PORTAL_URL = "http://%s/?portal=1" % HOTSPOT_IP
PORTAL_SEEN_S = 6 * 3600        # a phone that saw the panel this long ago gets the answer "internet here" at home
portal_seen = {}                # client address -> when it last loaded the panel
_online = {"at": 0.0, "yes": False}
_own = {"at": 0.0, "hosts": set()}


def own_hosts():
    """The names and addresses that are the Pi itself (worked out once a minute): anything else came here through
    the portal's DNS."""
    now = time.time()
    if now - _own["at"] > 60:
        name = os.uname().nodename.lower()
        hosts = {HOTSPOT_IP, "localhost", "127.0.0.1", name, name + ".local", "tropo.local", "raspberrypi.local"}
        code, out = run("hostname", "-I")
        if code == 0:
            hosts.update(out.split())
        _own.update(at=now, hosts=hosts)
    return _own["hosts"]


def online():
    """The Pi reaches the internet: a default route that isn't the hotspot's (checked every 30 s)."""
    now = time.time()
    if now - _online["at"] > 30:
        code, out = run("ip", "-4", "route", "show", "default")
        _online["yes"] = code == 0 and bool(out.strip())
        _online["at"] = now
    return _online["yes"]


# The answer each system's check wants when there is internet
PROBE_OK = {
    "/hotspot-detect.html": ("<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>", 200,
                             "text/html"),                                           # Apple
    "/library/test/success.html": ("<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>", 200,
                                   "text/html"),                                     # Apple, older
    "/generate_204": ("", 204, "text/plain"),                                        # Android
    "/gen_204": ("", 204, "text/plain"),
    "/connecttest.txt": ("Microsoft Connect Test", 200, "text/plain"),               # Windows
    "/ncsi.txt": ("Microsoft NCSI", 200, "text/plain"),
    "/success.txt": ("success\n", 200, "text/plain"),                                # Firefox
}


@app.before_request
def captive_portal():
    host = (request.host or "").split(":")[0].lower()
    if host in own_hosts():
        return None
    client = request.remote_addr or ""
    seen = portal_seen.get(client)
    answer = PROBE_OK.get(request.path)
    if answer and seen is not None and time.time() - seen < PORTAL_SEEN_S and online():
        body, code, kind = answer
        return Response(body, status=code, mimetype=kind)
    return Response('<html><head><meta http-equiv="refresh" content="0;url=%s"></head>'
                    '<body><a href="%s">Tropo Pi</a></body></html>' % (PORTAL_URL, PORTAL_URL),
                    status=302, headers={"Location": PORTAL_URL, "Cache-Control": "no-store"})


@app.before_request
def from_the_panel_only():
    """Anything that changes something (a POST or a DELETE to /api/) only from the Pi's own page: it sends X-Tropo,
    which a page from anywhere else can send only after asking the Pi (CORS), and the Pi never agrees. So no web page
    open on the phone can make the radio send, or delete anything. The editor's page closing (a beacon, which can't
    carry it) only gives the cable back"""
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/") and \
            request.path != "/api/link/close" and request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    return None


@app.route("/")
def index():
    if request.args.get("portal"):
        portal_seen[request.remote_addr or ""] = time.time()
    return send_from_directory(HERE, "panel.html")


# The GPS page's map: map.js draws it on the phone from the radio's own two map files, kept in maps/ (install.sh puts
# them beside the panel). They change only with an update, so a phone asks each time whether its copy is current
MAPS = os.environ.get("TROPO_MAPS", os.path.join(HERE, "maps"))
MAP_FILES = ("basemap.bin", "north-island.topo", "world.map")


@app.route("/map.js")
def map_js():
    return send_from_directory(HERE, "map.js", mimetype="text/javascript", max_age=0)


# The Satellites page's sums (where a satellite is, its passes, its Doppler shift), done on the phone
@app.route("/sat.js")
def sat_js():
    return send_from_directory(HERE, "sat.js", mimetype="text/javascript", max_age=0)


@app.route("/maps/<name>")
def map_file(name):
    if name not in MAP_FILES:
        abort(404)
    return send_from_directory(MAPS, name, mimetype="application/octet-stream", max_age=0)


# The T-Deck's own maps over both maps here: the sea floor and the aerial photos (its card's maps/sea and maps/aerial
# folders, map_packs.py), kept with what the Pi keeps, so an update leaves them alone. The page loads each from a
# computer with that card in it
SEA = map_packs.Pack(os.path.join(DATA, "maps", "sea"))
AERIAL = map_packs.Pack(os.path.join(DATA, "maps", "aerial"), "aerial")


def _pack(name):
    """The pack a page names, "sea" or "aerial" (looked up at each call: a test puts its own in their places)"""
    return AERIAL if name == "aerial" else SEA


def _kept(r, v, name="sea"):
    """An answer about version v of a pack: a browser may keep it for good, when that's the one here"""
    r.headers["Cache-Control"] = "max-age=31536000, immutable" if v == _pack(name).version() else "no-store"
    return r


@app.route("/api/maps")
def api_maps():
    return ok(sea=SEA.info(), aerial=AERIAL.info(), read_only=card_read_only())


@app.route("/maps/<any(sea, aerial):name>/<v>/have.json")
def pack_have(name, v):
    return _kept(jsonify(_pack(name).have()), v, name)


@app.route("/maps/<any(sea, aerial):name>/<v>/names.txt")
def pack_names(name, v):
    return _kept(Response(_pack(name).names(), mimetype="text/plain"), v, name)


@app.route("/maps/<any(sea, aerial):name>/<v>/<int:z>/<int:x>/<int:y>")
def pack_tile(name, v, z, x, y):
    t = _pack(name).tile(z, x, y, request.args.get("c") == "dark")
    if t is None:
        abort(404)
    return _kept(Response(t[1], mimetype=t[0]), v, name)


@app.route("/api/maps/<any(sea, aerial):name>/start", methods=["POST"])
def api_pack_start(name):
    if card_read_only():
        raise ValueError("The Pi's SD card is read-only: a map would be gone at the next restart. Undo that first "
                         "(the README says how)")
    return ok(**_pack(name).start((request.get_json(force=True) or {}).get("files")))


@app.route("/api/maps/<any(sea, aerial):name>/file", methods=["PUT"])
def api_pack_file(name):
    """A piece of one of its files, as it is: ?id= start()'s, &name= the file, &at= the byte it goes on from"""
    a = request.args
    return ok(**_pack(name).put(a.get("id", ""), a.get("name", ""), int(a.get("at") or 0),
                                request.get_data(cache=False)))


@app.route("/api/maps/<any(sea, aerial):name>/finish", methods=["POST"])
def api_pack_finish(name):
    j = request.get_json(force=True) or {}
    return ok(**{name: _pack(name).finish(str(j.get("id") or ""), j.get("info"), j.get("names"), j.get("colours"))})


@app.route("/api/maps/<any(sea, aerial):name>", methods=["DELETE"])
def api_pack_remove(name):
    _pack(name).remove()
    return ok(**{name: None})


# The 3D sea floor: a page of its own (sea3d/), whose map the Pi fetches once (sea3d_store.py). A map's files never change
# (their address has its version in it), so a browser keeps them
SEA3D = os.path.join(HERE, "sea3d")


@app.route("/3d")
def sea3d_page():
    return send_from_directory(SEA3D, "index.html", max_age=0)


@app.route("/3d/<name>.js")
def sea3d_js(name):
    return send_from_directory(SEA3D, name + ".js", mimetype="text/javascript", max_age=0)


@app.route("/maps/3d/<v>/<path:name>")
def sea3d_file(v, name):
    path = sea3d_store.file_path(v, name)
    if path is None:
        abort(404)
    r = send_file(path, mimetype="image/png" if name.endswith(".png") else "application/json")
    r.headers["Cache-Control"] = "max-age=31536000, immutable"
    return r


@app.route("/api/maps/3d")
def api_sea3d():
    return ok(read_only=card_read_only(), **sea3d_store.view())


@app.route("/api/maps/3d/fetch", methods=["POST"])
def api_sea3d_fetch():
    """The page's Get it now: started here, how it goes in GET /api/maps/3d"""
    if card_read_only():
        raise ValueError("The Pi's SD card is read-only: a map would be gone at the next restart. Undo that first "
                         "(the README says how)")
    sea3d_store.fetch_in_background()
    return ok(**sea3d_store.view())


@app.route("/manifest.json")
def manifest():
    return jsonify(name="Tropo Pi", short_name="Tropo Pi", start_url="/", display="standalone",
                   background_color="#101418", theme_color="#101418",
                   icons=[{"src": "/icon.png", "sizes": "180x180", "type": "image/png"}])


@app.route("/favicon.ico")
@app.route("/icon.png")
def icon():
    path = os.path.join(DATA, "icon.png")
    if not os.path.exists(path):
        os.makedirs(DATA, exist_ok=True)
        im = Image.new("RGB", (180, 180), (16, 20, 24))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((14, 14, 166, 166), 30, outline=(102, 187, 106), width=8)
        f = ImageFont.truetype(FONT, 46)
        for i, t in enumerate(("WX", "TV")):
            w = d.textlength(t, font=f)
            d.text(((180 - w) / 2, 34 + i * 58), t, font=f, fill=(230, 238, 233))
        im.save(path)
    return send_file(path, mimetype="image/png")


@app.route("/api/status")
def api_status():
    s = load_settings()
    u = unread()
    packet_on = u.pop("packet_on")
    with pkt_lock:
        aprs_heard = pkt().aprs_count(1.0)     # More > APRS: how many with a position in the last hour
    with dmr_lock:
        dmr_on = bool(dmr().settings()["on"])
    with tlink_lock:
        tlink_up = tlink_on(tlink_db())
    return jsonify(settings=s, sender=sender.status(), bridge=bridge_status(), pi=pi_status(), rx=rx_status(),
                   path=send_path(s), modes=[{"id": k, "name": MODES[k][1]} for k in SEND_MODES],
                   packet_unread=u["aprs"] + u["mailbox"], memos_unread=u["memos"], unread=u, packet_on=packet_on,
                   aprs_heard=aprs_heard, dmr_on=dmr_on, tlink_on=tlink_up,
                   radio=radio_panel.status(), **mail_status_kw())


@app.route("/api/summary")
def api_summary():
    return jsonify(items=summary_items())


@app.route("/api/settings", methods=["POST"])
def api_settings():
    return ok(settings=save_settings(request.get_json(force=True) or {}))


@app.route("/api/photos", methods=["GET"])
def api_photos():
    return jsonify(photos=list_photos())


@app.route("/api/photos", methods=["POST"])
def api_photo_add():
    f = request.files.get("photo")
    if f is None:
        raise ValueError("No photo came")
    return ok(id=add_photo(f.stream))


@app.route("/api/photos/<pid>", methods=["DELETE"])
def api_photo_delete(pid):
    for path in (photo_path(pid), photo_path(pid, "_t"), os.path.join(PHOTOS, pid + ".json")):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    return ok()


@app.route("/api/patterns")
def api_patterns():
    return jsonify(patterns=[{"id": k, "name": v} for k, v in PATTERNS.items()])


@app.route("/photos/<pid>/thumb.jpg")
def photo_thumb(pid):
    if is_pattern(pid):
        from io import BytesIO
        buf = BytesIO()
        make_pattern(pid, 320, 256, load_settings()).resize((180, 144), Image.LANCZOS).save(buf, "JPEG", quality=85)
        buf.seek(0)
        return send_file(buf, mimetype="image/jpeg", max_age=0)
    path = photo_path(pid, "_t")
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="image/jpeg", max_age=86400)


@app.route("/photos/<pid>/sstv.png")
def photo_sstv(pid):
    mode = request.args.get("mode", "robot36")
    if mode not in MODES or not (is_pattern(pid) or os.path.exists(photo_path(pid))):
        abort(404)
    from io import BytesIO
    buf = BytesIO()
    picture(pid, mode, load_settings()).save(buf, "PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", max_age=0)


@app.route("/api/send", methods=["POST"])
def api_send():
    j = request.get_json(force=True) or {}
    s = load_settings()
    if not s["callsign"]:
        raise ValueError("Put your callsign in first: More > Callsign and pictures")
    mode = j.get("mode", s["mode"])
    pid = j.get("photo")
    if mode not in SEND_MODES or not (is_pattern(pid) or os.path.exists(photo_path(pid))):
        raise ValueError("Pick a picture and a mode")
    sender.start("picture", pid, mode)
    return ok()


@app.route("/api/tone", methods=["POST"])
def api_tone():
    sender.start("tone")        # through the sound card always: a tone to set its level by
    return ok()


@app.route("/api/stop", methods=["POST"])
def api_stop():
    sender.stop()
    return ok()


@app.route("/api/bridge/<action>", methods=["POST"])
def api_bridge(action):
    if action not in ("start", "stop", "restart"):
        abort(404)
    if action != "stop" and radio_panel.cable.owner:
        raise ValueError("The programming cable is in use (%s): the bridge starts again by itself when that is done"
                         % ("the Codeplug Editor" if radio_panel.cable.owner == "editor" else "a radio job"))
    global _bridge_cache
    code, out = run("systemctl", action, BRIDGE_UNIT, timeout=30)
    _bridge_cache = (0.0, None)
    if code != 0:
        raise ValueError(out or "systemctl failed")
    return ok()


@app.route("/api/bridge/log")
def api_bridge_log():
    code, out = run("journalctl", "-u", BRIDGE_UNIT, "-n", "40", "--no-pager", "-o", "cat")
    return jsonify(log=out)


@app.route("/api/received")
def api_received():
    return jsonify(pictures=list_received())


@app.route("/received/<rid>.<kind>")
def received_file(rid, kind):
    if kind not in ("jpg", "png"):
        abort(404)
    path = received_id(rid) + "." + kind
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="image/" + ("jpeg" if kind == "jpg" else "png"), max_age=86400,
                     download_name="sstv-%s.%s" % (rid, kind))


@app.route("/api/received/<rid>", methods=["DELETE"])
def api_received_delete(rid):
    for ext in (".png", ".jpg", ".json"):
        try:
            os.remove(received_id(rid) + ext)
        except FileNotFoundError:
            pass
    return ok()


@app.route("/api/received/<rid>/use", methods=["POST"])
def api_received_use(rid):
    """A picture heard, to send on or back: into the photos"""
    path = received_id(rid) + ".png"
    if not os.path.exists(path):
        abort(404)
    with open(path, "rb") as f:
        return ok(id=add_photo(io.BytesIO(f.read()), text_at="bottom"))


@app.route("/live.jpg")
def live_jpg():
    path = os.path.join(RADIO_RX_RUN if rx_status().get("via") == "radio" else RX_RUN, "live.jpg")
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="image/jpeg", max_age=0)


@app.route("/api/rx/<action>", methods=["POST"])
def api_rx(action):
    if action not in ("start", "stop"):
        abort(404)
    code, out = run("systemctl", action, RX_UNIT, timeout=30)
    _rx_unit["state"] = None            # asked again at the page's next poll
    if code != 0:
        raise ValueError(out or "systemctl failed")
    return ok()


def gps_waiting(db, link):
    """The days deleted here that a radio hasn't deleted from its own track yet: {"here": {"days", "spans"} (the radio
    on the cable now), "away": {...} (any other), "firmware": the radio on the cable can't (its firmware is from
    before the radio could)}"""
    radio = link.get("radio") or {}
    out = db.waiting(radio.get("id"))
    out["firmware"] = bool(radio) and not radio.get("forgets")
    return out


@app.route("/api/gps")
def api_gps():
    db = gps_db()
    try:
        link = bridge_status().get("gps") or {"state": "off"}
        return jsonify(link=link, forgets=gps_waiting(db, link), **db.summary())
    finally:
        db.close()


GPS_NOW_S = 15.0        # a position older than this isn't where the radio is now


@app.route("/api/gps/now")
def api_gps_now():
    """Where the radio is now, for a map that follows it (the 3D sea floor, each second while it's open). Asking has the
    cable's owner ask the radio as often. state: off (no bridge), no cable, looking, no answer, or connected; fix: {lat,
    lon, speed_kmh, course, sats, hdop, alt} as last heard, or None; age: how many seconds ago that was; live: it is
    where the radio is now"""
    gps_store.watch()
    st = bridge_status()
    link = st.get("gps") or {}
    state = link.get("state") or "off"
    if link.get("radio"):
        state = "connected"
    if st.get("service") in ("inactive", "failed"):
        state = "off"                   # what it said last is still in its file
    info, at = link.get("info") or {}, link.get("info_at")
    fix, age = info.get("fix"), None
    if fix and at is not None:
        age = max(0.0, time.monotonic() - at) + fix.get("age_ms", 0) / 1000.0
    live = bool(age is not None and age < GPS_NOW_S and state == "connected" and "fix" in info.get("flags", ()))
    keys = ("lat", "lon", "speed_kmh", "course", "sats", "hdop", "alt")
    return jsonify(state=state, live=live, age=None if age is None else round(age, 2),
                   fix={k: fix.get(k) for k in keys} if age is not None else None)


SKY_S = 6.0             # what it heard of the satellites longer ago than this isn't so now


def radio_gps(st):
    """The radio's GPS, for the GPS status page; None with no radio there, or one that has no GPS. st: what the bridge says.
    who: "radio"; board; lily: it is one of LilyGO's; sky: it tells its satellites (False: it doesn't, and what follows is
    worked out from its position alone). Then as the radio has it (the firmware's docs/cable.md, BOARD): fix, word and why,
    used and heard, off_m (how far off it may be; off_own: by its own word), hdop...; stars: [[system, number, height over
    the horizon, bearing (-1: not known), signal, used], ...]; and where: {lat, lon, alt, speed_kmh, course, time}, or last:
    the same as it was, with age"""
    link = st.get("gps") or {}
    radio = link.get("radio")
    if not radio or radio.get("gps") is False or st.get("service") in ("inactive", "failed"):       # (False: a relay's)
        return None
    now = time.monotonic()
    sky = st.get("sky") or {}
    sky = sky if now - (sky.get("at") or -1e9) < SKY_S else {}
    if sky.get("has") is False or ((st.get("board") or {}).get("state") or {}).get("gps") == "none":
        return None
    info, at = link.get("info") or {}, link.get("info_at")
    fix = info.get("fix") if at is not None else None
    age = now - at + fix.get("age_ms", 0) / 1000.0 if fix else None
    live = bool(fix and age < GPS_NOW_S and "fix" in info.get("flags", ()))
    out = {"who": "radio", "board": radio.get("board"), "lily": bool(radio.get("lily")), "sky": bool(radio.get("sky")),
           "fix": live, "word": "Fix" if live else "No fix", "used": (fix or {}).get("sats") or 0, "stars": []}
    if sky:
        out.update({k: v for k, v in sky.items() if k not in ("has", "sky", "at")}, stars=sky.get("sky") or [])
    elif live and fix.get("hdop"):
        out.update(hdop=fix["hdop"], off_m=round(fix["hdop"] * 4), off_own=False)
    if fix:
        place = {k: fix.get(k) for k in ("lat", "lon", "alt", "speed_kmh", "course", "time")}
        out.update({"where": place} if live else {"last": dict(place, age=round(age))})
    return out


def gps_receivers(who):
    """Every GPS that can be looked at from here, the radio's here. who: the one that is being looked at. (A tablet has one of
    its own, and can have a phone's: Tropo Tab puts those in)"""
    return [r for r in (radio_gps(bridge_status()),) if r]


@app.route("/api/gps/status")
def api_gps_status():
    """The GPS status page, each second while it is open: {"receivers": [...]} (radio_gps). Asking has the cable's owner ask
    the radio for its satellites as often"""
    who = request.args.get("who") or ""
    if who in ("", "radio"):
        gps_store.watch()
        gps_store.watch(gps_store.SKY)
    return jsonify(receivers=gps_receivers(who))


@app.route("/api/gps/delete", methods=["POST"])
def api_gps_delete():
    """Days of the track deleted: {"days": ["2026-12-20", ...]}. They go from the Pi's copy now, and from the radio's
    own track too: the cable's owner asks it to (radio_link.py), now if the radio is on the cable, else when it next
    is. Waypoints and courses stay. Answers how many days and points went, and what still waits for a radio"""
    days = (request.get_json(silent=True) or {}).get("days")
    if not isinstance(days, list) or not days or len(days) > 5000 or \
            not all(isinstance(d, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in days):
        raise ValueError("Which days?")
    db = gps_db()
    try:
        out = db.delete_days(days)
        if not out["days"]:
            raise ValueError("Those days aren't on the Pi any more")
        gps_store.nudge()
        return ok(deleted=out["days"], points=out["points"],
                  forgets=gps_waiting(db, bridge_status().get("gps") or {}))
    finally:
        db.close()


@app.route("/api/gps/day/<day>")
def api_gps_day(day):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        abort(404)
    db = gps_db()
    try:
        pts = db.day_points(day, max_points=1200)
        if not pts:
            abort(404)
        lats = [p[1] for p in pts]
        lons = [p[2] for p in pts]
        pad = 3000      # waypoints within about 300 m of the day's track
        box = (min(lats) - pad, max(lats) + pad, min(lons) - pad, max(lons) + pad)
        wpts = [{"t": w[0], "lat": w[1], "lon": w[2], "name": w[3], "alt": w[5], "symbol": w[6], "on_radio": w[7]}
                for w in db.waypoints(box)]
        summary = next((d for d in db.summary()["days"] if d["day"] == day), None)
        return jsonify(day=day, summary=summary, points=[list(p) for p in pts], waypoints=wpts)
    finally:
        db.close()


@app.route("/gps/<name>.gpx")
def gps_gpx(name):
    if name != "all" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", name):
        abort(404)
    db = gps_db()
    try:
        text = db.gpx(None if name == "all" else name, "Tropo " + name)
    finally:
        db.close()
    return Response(text, mimetype="application/gpx+xml",
                    headers={"Content-Disposition": 'attachment; filename="tropo-%s.gpx"' % name})


# --- Places: what you put on the map yourself (places_store.py) --------------------------------------------------
def places_db():
    return places_store.Store(PLACES_DB)


def _places(db, **more):
    """What every answer about them carries: all of them, and the mark that changes when any of them does"""
    return dict(places=db.all(), v=db.version(), **more)


@app.route("/api/places")
def api_places():
    """Every place (positions in 10^-7 degree), the kinds one can be, and v: with ?v= of what the page has, nothing but
    the v while they are still the same (the maps ask now and then, for a place added on another phone)"""
    db = places_db()
    try:
        v = db.version()
        if request.args.get("v") == v:
            return jsonify(v=v)
        return jsonify(kinds=[[k, title] for k, title, _ in places_store.KINDS], most=places_store.MOST,
                       name_max=places_store.NAME_MAX, note_max=places_store.NOTE_MAX, **_places(db))
    finally:
        db.close()


@app.route("/api/places", methods=["POST"])
def api_places_add():
    """A new place: {"lat", "lon" (10^-7 degree), "name", "note", "kind"}; with no name it is Spot 1, Spot 2..."""
    j = request.get_json(silent=True)
    if not isinstance(j, dict):
        raise ValueError("Where?")
    db = places_db()
    try:
        p = db.add(j.get("lat"), j.get("lon"), j.get("name", ""), j.get("note", ""), j.get("kind", "spot"))
        return ok(place=p, **_places(db))
    finally:
        db.close()


@app.route("/api/places/<int:pid>", methods=["POST"])
def api_places_change(pid):
    """A place changed: whichever of "name", "note", "kind" and ("lat", "lon") are given; the rest stays"""
    j = request.get_json(silent=True)
    if not isinstance(j, dict):
        raise ValueError("What of it?")
    db = places_db()
    try:
        p = db.change(pid, **{k: j[k] for k in ("name", "note", "kind", "lat", "lon") if k in j})
        if p is None:
            raise ValueError("That point isn't on the Pi any more")
        return ok(place=p, **_places(db))
    finally:
        db.close()


@app.route("/api/places/<int:pid>", methods=["DELETE"])
def api_places_delete(pid):
    db = places_db()
    try:
        if not db.delete(pid):
            raise ValueError("That point isn't on the Pi any more")
        return ok(**_places(db))
    finally:
        db.close()


@app.route("/api/places/gpx", methods=["POST"])
def api_places_gpx():
    """A GPX file's waypoints as places (a plotter's, a map app's, or the Pi's own back again): those not here yet"""
    f = request.files.get("file")
    if f is None:
        raise ValueError("No file came")
    data = f.read(places_store.FILE_MAX + 1)
    db = places_db()
    try:
        return ok(**_places(db, **db.add_gpx(data)))
    finally:
        db.close()


@app.route("/places.gpx")
def places_gpx():
    db = places_db()
    try:
        text = db.gpx()
    finally:
        db.close()
    return Response(text, mimetype="application/gpx+xml",
                    headers={"Content-Disposition": 'attachment; filename="tropo-places.gpx"'})


@app.route("/api/packet")
def api_packet():
    """What the Packet tab shows: the bridge's packet status, the settings, the terminal's lines after ?term=, the
    monitor's after ?mon= (when asked), the lists' counters (a list is read again when its counter moves)"""
    after = int(request.args.get("term", 0) or 0)
    with pkt_lock:
        db = pkt()
        mycall = db.get("mycall")
        br = bridge_status()
        out = {"status": br.get("packet"), "service": br.get("service"), "aprs_radio": br.get("aprs_radio"),
               "aprs_beacon": br.get("aprs_beacon"),
               "settings": db.settings(), "mycall": mycall, "revs": db.revs(), "recent": db.get("recent", []),
               "unread": {"aprs": db.aprs_unread(), "mail": db.mail_unread(mycall)},
               "term": db.term_after(after, 400 if after else 300)}
        if "mon" in request.args:
            out["mon"] = db.frames_after(int(request.args.get("mon") or 0), 200)
    return jsonify(out)


@app.route("/api/packet/settings", methods=["POST"])
def api_packet_settings():
    with pkt_lock:
        return ok(settings=pkt().set_settings(request.get_json(force=True) or {}))


@app.route("/api/packet/connect", methods=["POST"])
def api_packet_connect():
    j = request.get_json(force=True) or {}
    call, via = packet_store.norm_call(j.get("call")), packet_store.norm_path(j.get("via", ""))
    with pkt_lock:
        db = pkt()
        recent = [r for r in db.get("recent", []) if r != [call, via]]
        db.put("recent", ([[call, via]] + recent)[:6])
        db.add_cmd("connect", {"call": call, "via": via})
    return ok()


@app.route("/api/packet/disconnect", methods=["POST"])
def api_packet_disconnect():
    with pkt_lock:
        pkt().add_cmd("disconnect")
    return ok()


@app.route("/api/packet/line", methods=["POST"])
def api_packet_line():
    text = str((request.get_json(force=True) or {}).get("text", ""))[:2000]     # empty: Enter alone, on a link
    with pkt_lock:
        pkt().add_cmd("line", {"text": text})
    return ok()


@app.route("/api/packet/term", methods=["DELETE"])
def api_packet_term_clear():
    with pkt_lock:
        pkt().term_clear()
    return ok()


@app.route("/packet/terminal.txt")
def packet_terminal_txt():
    with pkt_lock:
        text = pkt().term_text()
    return Response(text, mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="packet-terminal-%s.txt"' %
                             time.strftime("%Y%m%d-%H%M")})


@app.route("/api/packet/heard")
def api_packet_heard():
    with pkt_lock:
        return jsonify(heard=pkt().heard_list(200))


@app.route("/api/packet/heard", methods=["DELETE"])
def api_packet_heard_clear():
    with pkt_lock:
        pkt().heard_clear()
    return ok()


@app.route("/api/aprs")
def api_aprs():
    """The APRS page: the stations heard in the last ?hours= (24 unless asked, 48 at most), each with its trail; when
    our own beacon last came back through a digipeater; the radio's position and callsign (the map's "you")"""
    try:
        hours = min(max(float(request.args.get("hours") or 24), 0.25), 48.0)
    except ValueError:
        hours = 24.0
    with pkt_lock:
        db = pkt()
        stations, echo, rev = db.aprs_stations(hours), db.get("aprs_echo"), db.revs().get("stations", 0)
    br = bridge_status()
    info = (br.get("gps") or {}).get("info") or {}
    fix = info.get("fix")
    me = {"lat": fix["lat"], "lon": fix["lon"], "now": "fix" in (info.get("flags") or [])} if fix else None
    return jsonify(stations=stations, echo=echo, rev=rev, me=me, call=(br.get("packet") or {}).get("call"))


def from_panel():
    """A request that puts something on the air comes from the panel only (X-Tropo, which a page from anywhere else
    can't send without asking the Pi first, and the Pi never agrees)"""
    if request.headers.get("X-Tropo") != "1":
        abort(403)


@app.route("/api/aprs/beacon", methods=["POST"])
def api_aprs_beacon():
    """The radio's own APRS beacon, now (radio_aprs.py): on its APRS frequency, with this SSID (0-15) and the weather in
    it or not ("comment", "off", "station"; none: as the radio has it). The bridge asks the radio, and says how it went
    in its status (aprs_beacon)"""
    from_panel()
    j = request.get_json(force=True) or {}
    ssid, wx = j.get("ssid"), j.get("wx")
    if ssid is not None:
        ssid = int(ssid)
        if not 0 <= ssid <= 15:
            raise ValueError("The SSID is 0 to 15")
    if wx is not None and wx not in radio_aprs.WX:
        raise ValueError("Weather: off, in the beacon or a weather station")
    with pkt_lock:
        pkt().add_cmd("aprs_beacon", {"ssid": ssid, "wx": wx})
    return ok()


@app.route("/api/aprs/region", methods=["POST"])
def api_aprs_region():
    """The radio's APRS frequency to New Zealand's (144.575 MHz), as Tools > APRS > Frequency sets it"""
    from_panel()
    with pkt_lock:
        pkt().add_cmd("aprs_region", {})
    return ok()


@app.route("/api/sat/track", methods=["POST"])
def api_sat_track():
    """The radio tuned to a satellite it holds and kept on it, Doppler and all, by the radio itself (radio_sat.py):
    {"id": the satellite's name in the list} starts it, {"stop": true} ends it and puts the radio's channel back.
    The bridge asks the radio, and says how it went in its status (sat_track); what the radio follows is in
    sat_radio. Refused here when the bridge can't ask now, so that nothing waits and happens later"""
    from_panel()
    j = request.get_json(force=True) or {}
    stop = j.get("stop") is True
    sat = None if stop else radio_panel.sat_to_track(str(j.get("id") or ""))
    if radio_panel.cable.owner:
        raise ValueError("The programming cable is busy with %s: try again when it is done"
                         % ("the Codeplug Editor" if radio_panel.cable.owner == "editor" else "a radio job"))
    if not (bridge_status().get("sat_radio") or {}).get("radio"):
        raise ValueError("The radio isn't answering on the programming cable")
    with pkt_lock:
        if stop:
            pkt().add_cmd("sat_stop", {"t": time.time()})
        else:
            pkt().add_cmd("sat_track", {"norad": sat["norad"], "name": sat["id"], "t": time.time()})
    return ok()


@app.route("/api/aprs", methods=["DELETE"])
def api_aprs_clear():
    with pkt_lock:
        pkt().aprs_clear()
    return ok()


@app.route("/api/packet/aprs")
def api_packet_aprs():
    with pkt_lock:
        return jsonify(conversations=pkt().aprs_conversations())


@app.route("/api/packet/aprs", methods=["POST"])
def api_packet_aprs_send():
    j = request.get_json(force=True) or {}
    with pkt_lock:
        mid = pkt().aprs_queue(j.get("to"), j.get("text"), bool(j.get("ack", True)), bool(j.get("pos", False)))
    return ok(id=mid, station=packet_store.norm_call(j.get("to")))


@app.route("/api/packet/aprs/<station>")
def api_packet_thread(station):
    station = packet_store.norm_call(station)
    with pkt_lock:
        return jsonify(station=station, messages=pkt().aprs_thread(station))


@app.route("/api/packet/aprs/<station>/read", methods=["POST"])
def api_packet_thread_read(station):
    with pkt_lock:
        return ok(marked=pkt().aprs_read(packet_store.norm_call(station)))


@app.route("/api/packet/aprs/<station>", methods=["DELETE"])
def api_packet_thread_delete(station):
    with pkt_lock:
        pkt().aprs_delete(station=packet_store.norm_call(station))
    return ok()


@app.route("/api/packet/aprs/msg/<int:mid>", methods=["DELETE"])
def api_packet_msg_delete(mid):
    with pkt_lock:
        pkt().aprs_delete(mid=mid)
    return ok()


@app.route("/api/packet/aprs/msg/<int:mid>/again", methods=["POST"])
def api_packet_msg_again(mid):
    with pkt_lock:
        return ok(id=pkt().aprs_again(mid))


@app.route("/api/packet/mail")
def api_packet_mail():
    with pkt_lock:
        db = pkt()
        return jsonify(owner=db.get("mycall"), mail=db.list_mail()[::-1])


@app.route("/api/packet/mail/<int:mid>")
def api_packet_mail_get(mid):
    with pkt_lock:
        db = pkt()
        m = db.get_mail(mid)
        if m is None:
            abort(404)
        owner = db.get("mycall") or ""
        if not m["read"] and owner and m["to"].split("-")[0] == owner:
            db.mark_mail(mid, True)     # for the owner, read on the phone
    return jsonify(m)


@app.route("/api/packet/mail", methods=["POST"])
def api_packet_mail_add():
    j = request.get_json(force=True) or {}
    to = packet_store.norm_call(j.get("to"))
    subject = " ".join(str(j.get("subject", "")).split())[:60]
    body = str(j.get("body", "")).replace("\r\n", "\n").replace("\r", "\n").strip("\n")[:4000]
    if not body.strip():
        raise ValueError("Write the message first")
    with pkt_lock:
        db = pkt()
        owner = db.get("mycall")
        if not owner:
            raise ValueError("The Pi doesn't know your callsign yet: plug in the radio with its callsign set")
        return ok(id=db.add_mail(owner, to, subject, body))


@app.route("/api/packet/mail/<int:mid>", methods=["DELETE"])
def api_packet_mail_delete(mid):
    with pkt_lock:
        pkt().delete_mail(mid)
    return ok()


@app.route("/api/memos")
def api_memos():
    """The Voice tab: the recordings, the memos sent and heard (the list read again when rev moves), what the Pi can do"""
    with pkt_lock:
        db = pkt()
        memos, rev, mycall = db.memo_list(), db.revs().get("memos", 0), db.get("mycall")
    st = bridge_status()
    s = load_settings()
    return jsonify(recordings=list_recordings(), memos=memos, rev=rev, mycall=mycall, codec=voice_memo.have_codec(),
                   ffmpeg=voice_memo.have_ffmpeg(), packet=st.get("packet"), voice=st.get("voice_tx"),
                   radio_voice=st.get("voice"), max_s=voice_memo.MAX_S, fm_via=memo_path(s), vox=s["vox"],
                   callsign=s["callsign"])


@app.route("/api/memos", methods=["POST"])
def api_memo_add():
    f = request.files.get("audio")
    if f is None:
        raise ValueError("No recording came")
    if not voice_memo.have_ffmpeg():
        raise ValueError("The Pi needs ffmpeg to read recordings: run the install again")
    rid = secrets.token_hex(6)
    folder = os.path.join(MEMO_REC, rid)
    os.makedirs(folder, exist_ok=True)
    src = os.path.join(folder, "upload")
    try:
        f.save(src)
        with memo_lock:
            pcm, cut, ms = voice_memo.load_audio(src)
        voice_memo.write_wav(os.path.join(folder, "memo.wav"), pcm)
    except ValueError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    name = os.path.splitext(os.path.basename(f.filename or ""))[0][:60] or time.strftime("Recording %H:%M")
    meta = {"id": rid, "name": name, "ms": ms, "cut": cut, "t": time.time()}
    with open(os.path.join(folder, "meta.json"), "w") as out:
        json.dump(meta, out)
    return ok(recording=meta)


@app.route("/memos/rec/<rid>.wav")
def memo_rec_wav(rid):
    return send_file(os.path.join(rec_dir(rid), "memo.wav"), mimetype="audio/wav", max_age=0)


@app.route("/memos/heard/<int:mid>.wav")
def memo_heard_wav(mid):
    with pkt_lock:
        db = pkt()
        m = db.memo_get(mid)
        if m is None or m["dir"] != "in" or not m["file"]:
            abort(404)
        if not m["read"]:
            db.memo_set(mid, read=1)
    return send_file(os.path.join(MEMOS, os.path.basename(m["file"])), mimetype="audio/wav", max_age=0)


@app.route("/api/memos/rec/<rid>", methods=["DELETE"])
def api_memo_rec_delete(rid):
    shutil.rmtree(rec_dir(rid), ignore_errors=True)
    return ok()


@app.route("/api/memos/rec/<rid>/packet", methods=["POST"])
def api_memo_packet(rid):
    """Send a recording as packet data: to a station (its Tropo Pi plays it), or to anyone. Packet mode goes on for it
    and off after, unless you had it on"""
    folder = rec_dir(rid)
    j = request.get_json(force=True) or {}
    to = packet_store.norm_call(j["to"]) if str(j.get("to") or "").strip() else None
    mode = j.get("mode", "1300")
    if mode not in voice_memo.MODES:
        raise ValueError("Pick Clear or Short")
    with open(os.path.join(folder, "meta.json")) as f:
        meta = json.load(f)
    memo_bits(folder, mode)
    with pkt_lock:
        db = pkt()
        mid = db.memo_add("out", "packet", peer=to, rec=rid, mode=mode, ms=meta["ms"], state="queued")
        db.add_cmd("memo", {"id": mid})
    return ok(id=mid)


@app.route("/api/memos/rec/<rid>/fm", methods=["POST"])
def api_memo_fm(rid):
    """Send a recording on FM: the radio plays it on its channel, then its callsign in Morse (radio_voice.py); or,
    with no DM-32UV on the cable (or Send through set to the sound card), the sound card plays it into whichever radio
    is on the APRS-K1 cable, keyed by its VOX or your PTT, the Morse from here"""
    folder = rec_dir(rid)
    with open(os.path.join(folder, "meta.json")) as f:
        meta = json.load(f)
    s = load_settings()
    if memo_path(s) == "card":
        if not s["callsign"]:
            raise ValueError("Put your callsign in first: More > Callsign and pictures")
        if sender.busy():
            raise ValueError("The sound card is sending already")
        with pkt_lock:
            mid = pkt().memo_add("out", "fm", rec=rid, ms=meta["ms"], state="queued")
        try:
            sender.start("memo", pid=rid, memo=mid)
        except ValueError:                  # the sound card taken meanwhile: this one never was
            with pkt_lock:
                pkt().memo_delete(mid)
            raise
        return ok(id=mid, via="card", vox=s["vox"])
    os.makedirs(VOICE_SPOOL, exist_ok=True)
    if os.path.exists(os.path.join(VOICE_SPOOL, "job.json")):
        raise ValueError("A memo is waiting to go on FM already: Stop it, or wait till it has gone")
    try:
        os.remove(os.path.join(VOICE_SPOOL, "cancel"))     # a Stop left from before: not for this one
    except OSError:
        pass
    with pkt_lock:
        mid = pkt().memo_add("out", "fm", rec=rid, ms=meta["ms"], state="queued")
    shutil.copyfile(os.path.join(folder, "memo.wav"), os.path.join(VOICE_SPOOL, "job.wav"))
    with open(os.path.join(VOICE_SPOOL, "job.json.part"), "w") as f:
        json.dump({"id": mid, "rec": rid, "ms": meta["ms"]}, f)
    os.replace(os.path.join(VOICE_SPOOL, "job.json.part"), os.path.join(VOICE_SPOOL, "job.json"))
    return ok(id=mid, via="radio")


@app.route("/api/memos/fm/stop", methods=["POST"])
def api_memo_fm_stop():
    """Stop the memo on FM: through the sound card, or through the radio. One the bridge hasn't taken yet is taken
    back here (with the radio off the cable, or the bridge stopped, it never would); one the bridge has, it stops"""
    if sender.busy() and sender.st.get("kind") == "memo":
        sender.stop()
    os.makedirs(VOICE_SPOOL, exist_ok=True)
    path = os.path.join(VOICE_SPOOL, "job.json")
    try:
        with open(path) as f:
            job = json.load(f)
        os.remove(path)                     # before the bridge took it: the bridge finds it gone and leaves it
    except (OSError, ValueError):
        job = None
    if job is None:
        with open(os.path.join(VOICE_SPOOL, "cancel"), "w"):
            pass
        return ok()
    try:
        os.remove(os.path.join(VOICE_SPOOL, "job.wav"))
    except OSError:
        pass
    if job.get("id") is not None:
        with pkt_lock:
            pkt().memo_set(job["id"], state="stopped", error="Stopped before it went to the radio")
    return ok()


@app.route("/api/memos/<int:mid>", methods=["DELETE"])
def api_memo_delete(mid):
    with pkt_lock:
        m = pkt().memo_delete(mid)
    if m and m["dir"] == "in" and m["file"]:
        try:
            os.remove(os.path.join(MEMOS, os.path.basename(m["file"])))
        except OSError:
            pass
    return ok()


# --- DMR data (the bridge runs it; both open dmr_store.py's file): messages and files between your two stations, each
# acknowledged ----------------------------------------------------------------------------------------------------

DMR_DIR = os.path.join(DATA, "dmr")
_dmr = {"db": None}
dmr_lock = threading.Lock()     # one connection, shared by the server's threads in turn
# A photo over DMR data, by the size picked: its bytes at most (about 30 s, 1 minute and 2 minutes on the air at rate
# 1/2, as the DM-32UV sends data)
DMR_PHOTO = (("small", 4000), ("medium", 8000), ("large", dmr_link.FILE_MAX - 200))
# (the last two for a photo that is all fine detail, leaves or gravel, at a small size: small, but it goes)
DMR_WIDTHS = (800, 720, 640, 560) + mail_filter.WIDTHS + (140, 120)
DMR_UPLOAD_MAX = 30 << 20       # what the phone may send the Pi to shrink or pack


def dmr():
    if _dmr["db"] is None:
        _dmr["db"] = dmr_store.Store(DMR_DIR)
    return _dmr["db"]


def dmr_unread():
    with dmr_lock:
        return dmr().unread()


def dmr_summary_items():
    """What came over DMR data and hasn't been seen, for the Summary"""
    with dmr_lock:
        return [{"kind": "dmr", "who": m["call"] or str(m["peer"]), "t": m["t"], "ref": m["id"],
                 "text": "DMR data · " + ((m["text"] or "").split("\n")[0][:80] if m["kind"] == "text" else m["name"])}
                for m in dmr().list(50) if m["dir"] == "in" and not m["read"] and m["state"] == "received"]


def dmr_block(br=None):
    """The bytes of a datagram one block carries on this radio, for the times on the air the page shows: what the
    radio last said (10 at rate 1/2, 16 at rate 3/4), or the DM-32UV's"""
    block = ((br if br is not None else bridge_status()).get("dmr") or {}).get("block")
    return block if block in dmr_link.BLOCKS else dmr_link.BLOCK


def dmr_view(m, block=None):
    """A message or file as the page shows it"""
    v = {k: m[k] for k in ("id", "t", "dir", "peer", "call", "kind", "text", "name", "bytes", "orig", "ftype", "w", "h",
                           "state", "error", "pieces", "done", "t_sent", "t_ack", "t_rcpt", "rcpt", "air_ms", "read")}
    v["has_file"] = bool(m["file"]) and (m["dir"] == "in" or m["ftype"] == dmr_link.KIND_PHOTO)
    if m["kind"] == "file" and m["dir"] == "out":
        v["est_s"] = round(dmr_link.air_s(m["bytes"] or 0, block or dmr_block()))
    return v


def dmr_ready(db):
    """The other station's DMR ID, with DMR data on: ValueError saying what's missing"""
    st = db.settings()
    if not st["peer_id"]:
        raise ValueError("Set your other station's DMR ID first")
    if not st["on"]:
        raise ValueError("Turn DMR data on first")
    return st["peer_id"]


@app.route("/api/dmr")
def api_dmr():
    """What the DMR data page shows: the bridge's status, the settings, the test, and the messages and files when
    their counter isn't the one the page has (?msgs=)"""
    with dmr_lock:
        db = dmr()
        if request.args.get("read"):
            db.mark_read()
        br = bridge_status()
        block = dmr_block(br)
        revs = db.revs()
        out = {"status": br.get("dmr"), "service": br.get("service"), "settings": db.settings(), "revs": revs,
               "test": db.get("test"), "unread": db.unread(),
               "limits": {"text": dmr_link.TEXT_MAX, "file": dmr_link.FILE_MAX, "air_s": dmr_link.AIR_MAX_S,
                          "file_s": round(dmr_link.air_s(dmr_link.FILE_MAX, block)),
                          "test_s": round(dmr_link.SPEED_PIECES * dmr_link.dgram_s(dmr_link.PAYLOAD_MAX, block=block)),
                          "test_bytes": dmr_link.SPEED_PIECES * dmr_link.PAYLOAD_MAX,
                          "photo": {n: {"bytes": b, "air_s": round(dmr_link.air_s(b, block))} for n, b in DMR_PHOTO}}}
        if request.args.get("msgs") != str(revs.get("msgs", 0)):
            out["msgs"] = [dmr_view(m, block) for m in db.list(200)]
    return jsonify(out)


@app.route("/api/dmr/settings", methods=["POST"])
def api_dmr_settings():
    with dmr_lock:
        return ok(settings=dmr().set_settings(request.get_json(force=True) or {}))


@app.route("/api/dmr/send", methods=["POST"])
def api_dmr_send():
    text = str((request.get_json(force=True) or {}).get("text", "")).replace("\r\n", "\n").strip()
    if not text:
        raise ValueError("Type a message first")
    size = len(text.encode("utf-8"))
    if size > dmr_link.TEXT_MAX:
        raise ValueError("That is %d bytes: a message is %d at most" % (size, dmr_link.TEXT_MAX))
    with dmr_lock:
        db = dmr()
        return ok(id=db.add("out", dmr_ready(db), "text", "queued", text=text, bytes=size))


@app.route("/api/dmr/file", methods=["POST"])
def api_dmr_file():
    """A photo or a file for the other station. A photo is shrunk to the size picked (WebP); another file goes as it
    is or packed, if it is 16 KB or less that way (dmr_link.FILE_MAX)"""
    f = request.files.get("file")
    if f is None:
        raise ValueError("No file came")
    data = f.read(DMR_UPLOAD_MAX + 1)
    if len(data) > DMR_UPLOAD_MAX:
        raise ValueError("That is too big for the Pi to take")
    if not data:
        raise ValueError("That file is empty")
    name = dmr_link.clean_name(request.form.get("name") or f.filename or "file")
    with dmr_lock:
        peer = dmr_ready(dmr())
    extra = {}
    photo = (f.mimetype or "").lower() in mail_filter.PHOTO_TYPES or \
        name.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "webp", "gif", "heic", "heif")
    if photo:
        most = dict(DMR_PHOTO).get(request.form.get("size") or "medium")
        if most is None:
            raise ValueError("Small, medium or large")
        try:
            im = mail_filter.open_image(data)
            got = mail_filter.webp_ready(data, im, most, DMR_WIDTHS[0]) or \
                mail_filter.fit_photo(im, most, DMR_WIDTHS, camera.SOFTER)
        except ValueError as ex:
            raise ValueError("That photo: %s" % ex)
        if got is None:
            raise ValueError("Even shrunk, that photo doesn't fit")
        blob, extra["w"], extra["h"] = got
        name = dmr_link.clean_name((os.path.splitext(name)[0][:30] or "photo") + ".webp")
        kind = dmr_link.KIND_PHOTO
    else:
        kind, blob = dmr_link.pack_file(name, data)
        if len(blob) > dmr_link.FILE_MAX:
            raise ValueError("%s is %s%s: a file can be %d KB at most over DMR data (photos are shrunk instead)" % (
                name, mail_filter.size_text(len(blob)), " packed" if kind == dmr_link.KIND_PACKED else "",
                dmr_link.FILE_MAX // 1024))
    with dmr_lock:
        db = dmr()
        orig = request.form.get("orig_bytes") or ""     # the photo's size on the phone, before it was shrunk
        mid = db.add("out", peer, "file", "queued", name=name, file=db.save_file(name, blob), ftype=kind,
                     bytes=len(blob), orig=int(orig) if orig.isdigit() else len(data),
                     pieces=dmr_link.pieces(len(blob)), **extra)
        return ok(**dmr_view(db.msg(mid)))


@app.route("/api/dmr/msg/<int:mid>/again", methods=["POST"])
def api_dmr_again(mid):
    with dmr_lock:
        db = dmr()
        dmr_ready(db)
        return ok(id=db.again(mid))


@app.route("/api/dmr/msg/<int:mid>", methods=["DELETE"])
def api_dmr_delete(mid):
    with dmr_lock:
        dmr().delete(mid)
    return ok()


@app.route("/api/dmr/msgs", methods=["DELETE"])
def api_dmr_clear():
    with dmr_lock:
        dmr().clear()
    return ok()


@app.route("/api/dmr/test", methods=["POST"])
def api_dmr_test():
    kind = (request.get_json(force=True) or {}).get("kind")
    if kind not in ("link", "speed"):
        raise ValueError("A link test or a speed test")
    with dmr_lock:
        db = dmr()
        dmr_ready(db)
        if (db.get("test") or {}).get("state") in ("queued", "running", "waiting"):
            raise ValueError("A test is under way")
        db.add_cmd("test", {"kind": kind})
    return ok()


@app.route("/api/dmr/test/stop", methods=["POST"])
def api_dmr_test_stop():
    with dmr_lock:
        dmr().add_cmd("test_stop")
    return ok()


@app.route("/dmr/file/<int:mid>")
def dmr_file(mid):
    """A file that came, or a photo of ours as it went: a photo to look at, anything else to save"""
    with dmr_lock:
        db = dmr()
        m = db.msg(mid)
        if m is None or not m["file"] or not (m["dir"] == "in" or m["ftype"] == dmr_link.KIND_PHOTO):
            abort(404)
        path = db.path(m["file"])
    if not os.path.exists(path):
        abort(404)
    if m["ftype"] == dmr_link.KIND_PHOTO:
        with open(path, "rb") as f:
            head = f.read(16)
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":       # a picture only if it is one: else it is saved
            return send_file(path, mimetype="image/webp")
    return send_file(path, mimetype="application/octet-stream", as_attachment=True,
                     download_name=dmr_link.clean_name(m["name"]))


# --- A LilyGO radio on the cable (radio_lily.py): its own settings and its state, read and changed through the bridge ------

@app.route("/api/board")
def api_board():
    """What the radio's own page shows: which radio, its settings, its state, and what became of the last change"""
    br = bridge_status()
    return jsonify(ok=True, board=br.get("board"), radio=(br.get("gps") or {}).get("radio"), service=br.get("service"),
                   now=time.time())


BOARD_SETS = {"radio_on": bool, "call": str, "ssid": int, "freq_mhz": str, "power_dbm": int, "calling": int, "top": int,
              "beacon_min": int, "beacon_text": str, "beacon_wx": bool, "trim_ppm": (int, float), "replies": list,
              "screen_off": int, "contrast": int, "flip": bool, "blink": bool, "track_m": int, "usb_charge": bool}
# (and those that only the radio on the cable has, by what it says of them itself: radio_lily.own_rows)


@app.route("/api/board", methods=["POST"])
def api_board_set():
    """Settings to change on it: the radio checks each itself, and says which it refused (board's result, soon after)"""
    new = (request.get_json(force=True) or {}).get("settings") or {}
    board = bridge_status().get("board") or {}
    if not board.get("on"):
        raise ValueError("The radio isn't answering on the cable")
    own = radio_lily.own_rows(board.get("settings"))
    for k, v in new.items():
        if k in own:
            if not radio_lily.own_ok(own[k], v):
                raise ValueError("%s can't be that" % own[k].get("name", k))
        elif k not in BOARD_SETS or not isinstance(v, BOARD_SETS[k]) or (isinstance(v, bool) and BOARD_SETS[k] is not bool):
            raise ValueError("No such setting: %s" % k)
    if "replies" in new and not (len(new["replies"]) <= 8 and all(isinstance(r, str) and len(r) <= 80 for r in new["replies"])):
        raise ValueError("Eight replies at most")
    if not new:
        raise ValueError("Nothing was changed")
    t = time.time()         # (the page waits for a result from after this)
    with pkt_lock:
        pkt().add_cmd("board_set", new)
    return ok(t=t)


# --- The 70 cm link (the bridge runs it; both open link_store.py's file): messages and files with the stations on the
# link's channel (the LilyGO radios, another Pi with its radio), each block acknowledged by the other radio ----------

TLINK_DIR = os.path.join(DATA, "link")
_tlink = {"db": None}
tlink_lock = threading.Lock()   # one connection, shared by the server's threads in turn
# A photo over the link through an FM radio, by the size picked: its bytes at most (about half a minute, a minute and
# a minute and a half on the air when nothing is lost)
TLINK_PHOTO = (("small", 2400), ("medium", 5000), ("large", link_store.FILE_MAX - 200))
TLINK_WIDTHS = (640, 560) + mail_filter.WIDTHS + (140, 120)
TLINK_UPLOAD_MAX = 30 << 20     # what the phone may send the Pi to shrink
# A LilyGO radio on the cable (radio_lily.py) runs the link by itself, at whatever speed each station takes: 15 kbit/s and
# more where the DM-32UV's is 1. More goes in the same time on the air then
LILY_PHOTO = (("small", 6000), ("medium", 20000), ("large", 60000))
LILY_FILE_MAX = 250 << 10


def tlink_lily(br=None):
    """The link's status when the radio on the cable is a LilyGO one, which runs the link itself; else None"""
    st = (br if br is not None else bridge_status()).get("link") or {}
    return st if st.get("radio") and st.get("whole") else None


def tlink_on(db, br=None):
    """The link is on: turned on here, or always, as a LilyGO radio has it. With that radio off the cable what is written
    waits for it (the store knows which kind was there last)"""
    br = bridge_status() if br is None else br
    return bool(db.settings()["on"]) or tlink_lily(br) is not None or \
        bool(db.get("whole") and not (br.get("link") or {}).get("radio"))


def tlink_photo(br=None):
    return LILY_PHOTO if tlink_lily(br) else TLINK_PHOTO


def tlink_room(lily, to):
    """The biggest file a LilyGO radio could get to that station now (to one it hasn't heard, by its best guess)"""
    fits = lily.get("fits") or {}
    n = fits.get(to or "", fits.get(""))
    return LILY_FILE_MAX if n is None else min(LILY_FILE_MAX, n)


def tlink_secs(nbytes, lily=None, level=None):
    """About how long that is on the air: through a DM-32UV as its level has it; through a LilyGO radio at the level it
    uses to that station (15 kbit/s to one it hasn't heard), its headers and checks told"""
    if lily is None:
        return tlink.least_air_s(nbytes)
    rate = tlink.LEVELS[level][1] if level is not None and 0 < level < len(tlink.LEVELS) else 15000
    return 1.5 + nbytes * 8 * 1.45 / rate


def tlink_db():
    if _tlink["db"] is None:
        _tlink["db"] = link_store.Store(TLINK_DIR)
    return _tlink["db"]


def tlink_unread():
    with tlink_lock:
        return tlink_db().unread()


def tlink_summary_items():
    """What came over the 70 cm link and hasn't been seen, for the Summary"""
    with tlink_lock:
        return [{"kind": "tlink", "who": m["peer"], "t": m["t"], "ref": m["id"],
                 "text": "70 cm link · " + ((m["text"] or "").split("\n")[0][:80] if m["kind"] == "text" else m["name"])}
                for m in tlink_db().list(50) if m["dir"] == "in" and not m["read"] and m["state"] == "received"]


def tlink_view(m, lily=None, levels=None):
    """A message or file as the page shows it"""
    v = {k: m[k] for k in ("id", "t", "dir", "peer", "kind", "text", "name", "bytes", "state", "error", "done", "total",
                           "t_done", "read", "img", "air_ms")}
    v["has_file"] = bool(m["file"])
    if m["dir"] == "out" and m["state"] in ("queued", "sending"):
        n = m["total"] or m["bytes"] or 0
        v["est_s"] = round(tlink.air_s(n) if lily is None else tlink_secs(n, lily, (levels or {}).get(m["peer"])))
    return v


def tlink_to(db, to=None):
    """The station to send to (the one given, or the one the page last sent to), with the link on: ValueError saying
    what's missing. It is the page's station from then on"""
    st = db.settings()
    if not tlink_on(db):
        raise ValueError("Turn the link on first")
    call = tlink.norm_call(to) if str(to or "").strip() else st["to"]
    if not call:
        raise ValueError("Say which station it is for: its callsign, or QST for everyone")
    mine = ((bridge_status().get("link") or {}).get("call") or "").upper()
    if mine and call == mine:
        raise ValueError("%s is this station's own radio" % call)
    if call != st["to"]:
        db.set_settings({"to": call})
    return call


@app.route("/api/tlink")
def api_tlink():
    """What the 70 cm link's page shows: the bridge's status, the settings, the stations heard, and the messages and
    files when their counter isn't the one the page has (?msgs=)"""
    with tlink_lock:
        db = tlink_db()
        br = bridge_status()
        lily = tlink_lily(br)
        if request.args.get("read"):
            if lily and db.unread():
                db.add_cmd("seen")          # the radio has them on its own list too: read there as well
            db.mark_read()
        revs, st, peers = db.revs(), db.settings(), db.peers()
        levels = {p["call"]: p["level"] for p in peers}
        file_max = tlink_room(lily, st["to"]) if lily else link_store.FILE_MAX
        out = {"status": br.get("link"), "service": br.get("service"), "settings": st, "revs": revs,
               "unread": db.unread(), "peers": peers,
               "channel": tlink_channel(br, lily),
               "limits": {"text": link_store.TEXT_MAX, "file": file_max, "air_s": tlink.AIR_MAX_S,
                          "file_s": round(tlink_secs(file_max, lily, levels.get(st["to"]))),
                          "photo": {n: {"bytes": b, "air_s": round(tlink_secs(b, lily, levels.get(st["to"])))}
                                    for n, b in tlink_photo(br)}}}
        if request.args.get("msgs") != str(revs.get("msgs", 0)):
            out["msgs"] = [tlink_view(m, lily, levels) for m in db.list(200)]
    return jsonify(out)


@app.route("/api/tlink/settings", methods=["POST"])
def api_tlink_settings():
    with tlink_lock:
        return ok(settings=tlink_db().set_settings(request.get_json(force=True) or {}))


# The link's channel: New Zealand's band plan's frequencies for this kind of use (NZART's 2 m / 70 cm band plan),
# offered first on the page; any other in the 70 cm band can be tuned to or typed
TLINK_SPOTS = ((tlink.HZ_DEFAULT, "Packet and data (the default)"), (432575000, "APRS and simplex data"),
               (432550000, "Narrow digital modes"))


def tlink_channel(br, lily):
    """Where the link's channel may be, and the frequencies to pick from: a DM-32UV's in 70 cm; a LilyGO radio's as that
    radio says (the T-Beam Supreme's is 865.000 MHz in the first place)"""
    s = ((br.get("board") or {}).get("settings") or {}) if lily else {}
    spots = [{"hz": round(float(x["mhz"]) * 1e6), "what": x["what"][:1].upper() + x["what"][1:]} for x in s.get("freq_spots") or []]
    if not lily or not spots:
        return {"default": tlink.HZ_DEFAULT, "step": tlink.HZ_STEP, "spots": [{"hz": hz, "what": what} for hz, what in TLINK_SPOTS],
                "ranges": [[tlink.HZ_MIN, tlink.HZ_MAX]], "text": "430 to 440 MHz"}
    return {"default": spots[0]["hz"], "step": tlink.HZ_STEP, "spots": spots,
            "ranges": [[round(a * 1e6), round(b * 1e6)] for a, b in s.get("freq_ranges") or []], "text": s.get("freq_range") or ""}


@app.route("/api/tlink/hz", methods=["POST"])
def api_tlink_hz():
    """The link's channel, set on the radio through the cable: {"hz": ...}, {"mhz": "432.65"}, {"step": 1 or -1}
    from where the radio is now (12.5 kHz), or {"default": true}"""
    j = request.get_json(force=True) or {}
    br = bridge_status()
    st, ch = br.get("link") or {}, tlink_channel(br, tlink_lily(br))
    if not st.get("radio"):
        raise ValueError("The radio isn't answering on the programming cable")
    if st.get("supported") is False:
        raise ValueError("The radio's firmware has no data over the link: put Tropo on it in More > Firmware")
    if st.get("going") or st.get("coming"):
        raise ValueError("Something is going over the link: change the channel when it is done")
    try:
        if j.get("default"):
            hz = ch["default"]
        elif "step" in j:
            if not st.get("hz"):
                raise ValueError("The radio hasn't said where the link's channel is yet")
            hz = int(st["hz"]) + (1 if int(j["step"]) > 0 else -1) * tlink.HZ_STEP
        elif "mhz" in j:
            hz = int(round(float(str(j["mhz"]).replace(",", ".")) * 10000)) * 100
        else:
            hz = int(j["hz"])
    except (KeyError, TypeError, ValueError) as ex:
        if isinstance(ex, ValueError) and str(ex).startswith("The radio"):
            raise
        raise ValueError("A frequency in MHz, like %.3f" % (ch["default"] / 1e6)) from ex
    if not any(a <= hz <= b for a, b in ch["ranges"]):
        raise ValueError("The 70 cm band is 430 to 440 MHz" if not tlink_lily(br) else
                         "This radio's channel can be %s" % ch["text"])
    with tlink_lock:
        tlink_db().add_cmd("hz", hz)
    return ok(hz=hz)


@app.route("/api/tlink/send", methods=["POST"])
def api_tlink_send():
    j = request.get_json(force=True) or {}
    text = str(j.get("text", "")).replace("\r\n", "\n").strip()
    if not text:
        raise ValueError("Type a message first")
    size = len(text.encode("utf-8"))
    if size > link_store.TEXT_MAX:
        raise ValueError("That is %d bytes: a message is %d at most" % (size, link_store.TEXT_MAX))
    with tlink_lock:
        db = tlink_db()
        return ok(id=db.add("out", tlink_to(db, j.get("to")), "text", "queued", text=text, bytes=size))


@app.route("/api/tlink/file", methods=["POST"])
def api_tlink_file():
    """A photo or a file for a station on the link. A photo is shrunk to the size picked (WebP); another file goes as it
    is, if it is 10 KB or less (link_store.FILE_MAX): through an FM radio that is most of the time one message may have
    on the air"""
    f = request.files.get("file")
    if f is None:
        raise ValueError("No file came")
    data = f.read(TLINK_UPLOAD_MAX + 1)
    if len(data) > TLINK_UPLOAD_MAX:
        raise ValueError("That is too big for the Pi to take")
    if not data:
        raise ValueError("That file is empty")
    name = tlink.clean_name(request.form.get("name") or f.filename or "file")
    lily = tlink_lily()
    with tlink_lock:
        peer = tlink_to(tlink_db(), request.form.get("to"))
    if peer == tlink.CALL_ALL:
        raise ValueError("A file goes to one station, which acknowledges each block: give its callsign")
    photo = (f.mimetype or "").lower() in mail_filter.PHOTO_TYPES or \
        name.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "webp", "gif", "heic", "heif")
    if photo:
        most = dict(tlink_photo()).get(request.form.get("size") or "medium")
        if most is None:
            raise ValueError("Small, medium or large")
        if lily:        # no more than would get there now: a weak station's level is slow
            most = max(1500, min(most, tlink_room(lily, peer) - 200))
        try:
            im = mail_filter.open_image(data)
            got = mail_filter.webp_ready(data, im, most, TLINK_WIDTHS[0]) or \
                mail_filter.fit_photo(im, most, TLINK_WIDTHS, camera.SOFTER)
        except ValueError as ex:
            raise ValueError("That photo: %s" % ex)
        if got is None:
            raise ValueError("Even shrunk, that photo doesn't fit")
        blob = got[0]
        name = tlink.clean_name((os.path.splitext(name)[0][:30] or "photo") + ".webp")
    else:
        blob = data
        if lily and len(blob) > tlink_room(lily, peer):
            raise ValueError("%s is %s: a file to %s can be %s at most now, to fit in %s on the air (photos are shrunk "
                             "instead)" % (name, mail_filter.size_text(len(blob)), peer,
                                           mail_filter.size_text(tlink_room(lily, peer)), tlink.AIR_MAX_TEXT))
        if not lily and len(blob) > link_store.FILE_MAX:
            raise ValueError("%s is %s: a file can be %d KB at most over the link through this radio (photos are "
                             "shrunk instead)" % (name, mail_filter.size_text(len(blob)), link_store.FILE_MAX // 1024))
    with tlink_lock:
        db = tlink_db()
        mid = db.add("out", peer, "file", "queued", name=name, file=db.save_file(name, blob), bytes=len(blob),
                     img=1 if tlink.image_type(blob) else 0)
        return ok(**tlink_view(db.msg(mid)))


@app.route("/api/tlink/msg/<int:mid>/again", methods=["POST"])
def api_tlink_again(mid):
    with tlink_lock:
        db = tlink_db()
        if not tlink_on(db):
            raise ValueError("Turn the link on first")
        return ok(id=db.again(mid))


@app.route("/api/tlink/msg/<int:mid>", methods=["DELETE"])
def api_tlink_delete(mid):
    with tlink_lock:
        tlink_db().delete(mid)
    return ok()


@app.route("/api/tlink/msgs", methods=["DELETE"])
def api_tlink_clear():
    with tlink_lock:
        tlink_db().clear()
    return ok()


@app.route("/tlink/file/<int:mid>")
def tlink_file(mid):
    """A file that came or one of ours as it went: a picture to look at (only when its bytes are one's: what comes off
    the air is anybody's), anything else to save"""
    with tlink_lock:
        db = tlink_db()
        m = db.msg(mid)
        if m is None or not m["file"]:
            abort(404)
        path = db.path(m["file"])
    if not os.path.exists(path):
        abort(404)
    with open(path, "rb") as f:
        mime = tlink.image_type(f.read(16))
    if mime and not request.args.get("save"):
        r = send_file(path, mimetype=mime)
    else:
        r = send_file(path, mimetype="application/octet-stream", as_attachment=True,
                      download_name=tlink.clean_name(m["name"]))
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r


# --- The camera: a Pi camera module or a USB webcam (camera.py), on its own page under Pictures. A photo taken there,
# or asked for over the air by another of your own stations, goes out like any other picture: by SSTV, as a photo over
# DMR data or the 70 cm link, or in an email ------------------------------------------------------------------------

CAM = camera.Store(os.path.join(DATA, "camera"))
CAM_OLD_S = 300.0       # a request this old isn't answered: it waited out a power cut, or a radio that was off
CAM_GAP_S = 20.0        # at least this long between two photos asked for over the air
CAM_LOOK_S = 3.0
_cam = {"last": 0.0}


def inner(method, path, **kw):
    """One of the panel's own requests, made from inside: a camera photo goes the way a phone's does, through the
    same checks. Its answer; ValueError with what it said when it refused"""
    r = app.test_client().open(path, method=method, headers={"X-Tropo": "1"}, base_url="http://localhost", **kw)
    j = r.get_json(silent=True) or {}
    if r.status_code != 200 or j.pop("ok", True) is False:
        raise ValueError(j.get("error") or "HTTP %d" % r.status_code)
    return j


def cam_put(data, name, via, mode=None, size="medium", to=None, text_at="top", temp=False, whole=False):
    """A JPEG on its way. sstv: among the photos to send (its id there; whole: add_photo's), and sent now when a mode
    is given; dmr, tlink: queued as a photo for the other station, shrunk to the size; mail: in the email being
    written"""
    if via == "sstv":
        if mode is not None and mode not in SEND_MODES:
            raise ValueError("Unknown mode")
        pid = add_photo(io.BytesIO(data), text_at, temp, whole)
        if mode is not None:
            sender.start("picture", pid, mode)
        return {"photo": pid}
    if via == "dmr":
        return inner("POST", "/api/dmr/file", data={"file": (io.BytesIO(data), name), "size": size,
                                                    "orig_bytes": str(len(data))})
    if via == "tlink":
        return inner("POST", "/api/tlink/file", data={"file": (io.BytesIO(data), name), "size": size, "to": to or ""})
    if via == "mail":
        return inner("POST", "/api/mail/draft/photo", data={"photo": (io.BytesIO(data), name), "name": name,
                                                            "orig_bytes": str(len(data))})
    raise ValueError("By SSTV, DMR data, the 70 cm link or mail")


def cam_send(cid, via, mode=None, size="medium", to=None, temp=False):
    """A kept camera photo on its way (cam_put), turned as it stands, and all of it when that is upright"""
    data = CAM.photo(cid)
    name = "camera-%s.jpg" % time.strftime("%H%M%S", time.localtime(CAM.meta(cid).get("t") or time.time()))
    return cam_put(data, name, via, mode, size, to, temp=temp, whole=True)


def cam_room(via, size):
    """A photo as data that way at that size: (the bytes it may be, the widths the way's shrinker tries)"""
    return (dict(DMR_PHOTO)[size], DMR_WIDTHS) if via == "dmr" else (dict(tlink_photo())[size], TLINK_WIDTHS)


def cam_per(via, mode=None, size="medium", upright=False):
    """The thumbnails across and down on a sheet that goes that way (camera.grid_sstv, grid_data); upright: most of
    the photos stand so (camera.mostly_upright)"""
    return camera.grid_sstv(MODES[mode][0].WIDTH, upright) if via == "sstv" else \
        camera.grid_data(cam_room(via, size)[0])


def cam_sheet(page, via, mode=None, size="medium"):
    """A sheet of the camera's kept photos as it goes one way: (its bytes, {"page", "pages", "numbers", "per": how
    many a sheet holds, "type"}). As an SSTV picture: a JPEG of the mode's own size. As data: the WebP itself, made
    to the size's bytes here (the way's shrinker takes it as it is, mail_filter.webp_ready), in this order: as wide
    as fits at the shrinker's best quality, but no narrower than its thumbnails stay worth looking at; there, a
    lower quality (which costs the eye far less than a blur); and only for photos that are all fine detail (grass,
    gravel), the thumbnails blurred as well. The numbers stay as sharp as they were drawn"""
    upright = camera.mostly_upright(CAM.list())
    grid, title = cam_per(via, mode, size, upright), load_settings()["callsign"]
    if via == "sstv":
        im, info = CAM.sheet(page, (MODES[mode][0].WIDTH, MODES[mode][0].HEIGHT), grid, title)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=95)
        return buf.getvalue(), dict(info, per=grid[0] * grid[1], type="image/jpeg")
    room, widths = cam_room(via, size)
    widths = [w for w in widths if grid[0] * camera.THUMB_MIN <= w <= camera.SHEET_MAX]
    if upright:                 # places 3 by 4: the sheet narrower by as much as they are higher, so as many bytes
        widths = [w * 3 // 4 for w in widths]
    best = mail_filter.QUALITIES[0]

    def made(width, soft=0, quality=best):
        im, info = CAM.sheet(page, camera.sheet_size(width, grid, upright), grid, title, soft)
        return mail_filter.webp(im, width, quality)[0], info

    k = 0
    while True:
        blob, info = made(widths[k])
        if len(blob) <= room or k == len(widths) - 1:
            break
        # The bytes go about with the area: on to the width that should fit, then a step at a time
        guess = widths[k] * (room / len(blob)) ** 0.5
        k = max(k + 1, next((i for i, w in enumerate(widths) if w <= guess * 1.08), len(widths) - 1))
    for soft, quality in [(0, q) for q in mail_filter.QUALITIES[1:]] + \
            [(r, mail_filter.QUALITIES[-1]) for r in camera.SOFTER]:
        if len(blob) <= room:
            break
        blob, info = made(widths[k], soft, quality)
    if len(blob) > room:
        raise ValueError("the sheet doesn't fit %d bytes" % room)
    return blob, dict(info, per=grid[0] * grid[1], type="image/webp")


def cam_tidy(now=None):
    """The pictures made to answer earlier requests (add_photo's temp), gone from the photos to send once they are
    ten minutes old: sent by then, and kept on the Pictures tab as every picture sent is"""
    now = now or time.time()
    try:
        names = [n[:-5] for n in os.listdir(PHOTOS) if re.fullmatch(r"[0-9a-f]{12}\.json", n)]
    except OSError:
        return
    for pid in names:
        made = photo_meta(pid).get("temp")
        if made and now - float(made) > 600:
            for end in (".jpg", "_t.jpg", ".json"):
                try:
                    os.remove(os.path.join(PHOTOS, pid + end))
                except OSError:
                    pass


def cam_ready():
    """Why a photo couldn't go each way right now with nobody at the Pi (None: it could): {"sstv", "dmr", "tlink"}"""
    s = load_settings()
    sstv = None
    if not s["callsign"]:
        sstv = "no callsign set for pictures"
    elif sender.busy():
        sstv = "busy sending"
    elif send_path(s) != "radio" and not s["vox"]:
        sstv = "SSTV isn't open on the radio"       # (Tools > SSTV: the radio keys itself there; a sound card can't)
    with dmr_lock:
        try:
            dmr_ready(dmr())
            by_dmr = None
        except ValueError:
            by_dmr = "DMR data is off"
    with tlink_lock:
        by_link = None if tlink_on(tlink_db()) else "the 70 cm link is off"
    return {"sstv": sstv, "dmr": by_dmr, "tlink": by_link}


def cam_say(how, who, text):
    """A line back to the station that asked, the way it asked: only when there is no photo to send it"""
    try:
        if how == "aprs":
            with pkt_lock:
                pkt().aprs_queue(who, text[:packet_store.APRS_TEXT_MAX], False)
        elif how == "dmr":
            inner("POST", "/api/dmr/send", json={"text": text})
        else:
            inner("POST", "/api/tlink/send", json={"text": text, "to": who})
    except ValueError as e:
        print("Camera: no answer went to %s: %s" % (who, e), flush=True)


def cam_answer(how, who, ask, text):
    """What a station of your own asked of the camera (ask: camera.parse's what, number and how), done and sent the
    way it asked or the way the request came: a photo taken now; a sheet of the kept photos' thumbnails with their
    numbers (cam_sheet: as many to a sheet as the way shows well); or a kept photo by its number, in the most detail
    the way carries (the large size as data, PD 120 by SSTV unless another mode is asked for). What came of it is kept
    for the Camera page"""
    what, n, word = ask
    s = CAM.settings()
    via = {"": {"aprs": "sstv", "dmr": "dmr", "tlink": "tlink"}[how], "dmr": "dmr", "link": "tlink"}.get(word, "sstv")
    mode = None
    if via == "sstv":
        mode = word if word in SEND_MODES else "pd120" if what == "get" and word == "" else s["ask_mode"]
    by = " by " + (MODES[mode][1] + " SSTV" if mode else {"dmr": "DMR data", "tlink": "the 70 cm link"}[via])
    to = who if how == "tlink" else None
    try:
        if time.time() - _cam["last"] < CAM_GAP_S:
            raise ValueError("busy, ask again in a minute")
        why = cam_ready()[via]
        if why:
            raise ValueError(why)
        cam_tidy()
        if what == "list":
            data, info = cam_sheet(n, via, mode, s["ask_size"])
            _cam["last"] = time.time()
            name = "photos-%d.%s" % (info["page"], info["type"].split("/")[1].replace("jpeg", "jpg"))
            cam_put(data, name, via, mode, s["ask_size"], to, text_at="none", temp=True)
            did = "sheet %d of %d%s" % (info["page"], info["pages"], by)
            CAM.log(how=how, who=str(who), text=text, did=did)
        else:
            cid = CAM.find(n) if what == "get" else CAM.take(by="asked", who=str(who))
            _cam["last"] = time.time()
            cam_send(cid, via, mode, "large" if what == "get" else s["ask_size"], to, temp=True)
            did = ("photo %d%s" % (n, by)) if what == "get" else "a new photo" + by
            CAM.log(how=how, who=str(who), text=text, did=did, photo=cid)
        print("Camera: for %s, %s" % (who, did), flush=True)
    except ValueError as e:
        CAM.log(how=how, who=str(who), text=text, error=str(e))
        print("Camera: nothing for %s (%s): %s" % (who, text, e), flush=True)
        cam_say(how, who, "%s: %s" % ("No list" if what == "list" else "No photo", e))


def cam_look():
    """One look at the messages that came in, for one asking the camera for something (camera.parse: a photo now,
    the list, a kept photo), every CAM_LOOK_S while that is on. Only another station of your own callsign may ask,
    or over DMR data your other station: this one transmitting at its owner's request, never at anyone else's.
    Nothing from before asking was switched on counts, nor anything old"""
    if not CAM.settings()["ask"]:
        return 0
    with pkt_lock:
        db = pkt()
        mine = db.get("mycall") or load_settings()["callsign"]
        last = {"aprs": db.aprs_incoming_last()}
        seen = CAM.seen()
        new = [("aprs", m["id"], m["t"], m["station"], m["text"]) for m in db.aprs_incoming(seen["aprs"])] \
            if seen and "aprs" in seen else []
    for how, lock, store in (("dmr", dmr_lock, dmr), ("tlink", tlink_lock, tlink_db)):
        with lock:
            db = store()
            rows = [m for m in db.list(50) if m["dir"] == "in"]
            peer = db.settings().get("peer_id") if how == "dmr" else None
        last[how] = max([m["id"] for m in rows] + [0])
        if seen and how in seen:
            new += [(how, m["id"], m["t"], m["peer"], m["text"] or "") for m in rows
                    if m["id"] > seen[how] and m["kind"] == "text" and m["state"] == "received"
                    and (how != "dmr" or (peer and int(m["peer"]) == int(peer)))]
    if seen != last:
        CAM.set_seen(last)
    done = 0
    for how, _, t, who, text in sorted(new, key=lambda m: m[2]):
        ask = camera.parse(text)
        if ask is None:
            continue
        own = mine
        if how == "tlink":                  # the link's own callsign for this station, as the bridge has it
            own = (bridge_status().get("link") or {}).get("call") or mine
        if how != "dmr" and not camera.same_owner(who, own):
            CAM.log(how=how, who=str(who), text=text, error="not one of your own stations: nothing sent")
            continue
        if time.time() - t > CAM_OLD_S:
            CAM.log(how=how, who=str(who), text=text, error="it came too long ago: nothing sent")
            continue
        cam_answer(how, who, ask, text)
        done += 1
    return done


def cam_loop():
    while True:
        try:
            cam_look()
        except Exception as e:          # a look that went wrong must not be the last
            print("Camera: looking for requests:", repr(e), flush=True)
        time.sleep(CAM_LOOK_S)


@app.route("/api/camera")
def api_camera():
    """What the Camera page shows: the camera there is (?again=1: looked for now), its photos, the settings, what
    was asked for over the air and how a photo could be sent right now"""
    cam = CAM.camera(again=request.args.get("again") == "1")
    cam.pop("tool", None)
    with pkt_lock:
        mine = pkt().get("mycall") or load_settings()["callsign"]
    photos, st = CAM.list(), CAM.settings()
    up, size = camera.mostly_upright(photos), st["ask_size"]
    per = {via: cam_per(via, st["ask_mode"], size, up) for via in ("sstv", "dmr", "tlink")}
    # A photo sent as data in that size: its bytes at most, and how long those take on the air
    most = {via: cam_room(via, size)[0] for via in ("dmr", "tlink")}
    air = {"dmr": dmr_link.air_s(most["dmr"], dmr_block()), "tlink": tlink_secs(most["tlink"], tlink_lily())}
    return jsonify(ok=True, camera=cam, photos=photos, settings=st, asked=CAM.asked(), ready=cam_ready(), mine=mine,
                   data={via: {"bytes": n, "air_s": round(air[via])} for via, n in most.items()},
                   sheets={via: {"per": g[0] * g[1], "pages": camera.sheets(len(photos), g) if photos else 0}
                           for via, g in per.items()})


@app.route("/camera/sheet")
def camera_sheet():
    """The list as it goes when asked for over the air, to look at: a sheet of thumbnails with their numbers
    (?how=sstv, in the page's mode; dmr or tlink, at the page's size, the very bytes that would go; ?page=2: the
    next)"""
    via, st = request.args.get("how") or "sstv", CAM.settings()
    try:
        if via not in ("sstv", "dmr", "tlink"):
            raise ValueError("how")
        data, info = cam_sheet(int(request.args.get("page") or 1), via, st["ask_mode"], st["ask_size"])
    except ValueError:
        abort(404)
    return send_file(io.BytesIO(data), mimetype=info["type"], max_age=0)


@app.route("/api/camera/take", methods=["POST"])
def api_camera_take():
    return ok(id=CAM.take())


@app.route("/camera/live.jpg")
def camera_live():
    """What the camera sees now (camera.Live): the newest picture other than the one numbered ?after=, as soon as there
    is one, its number in X-Live. With none within a second 204, and why in X-Live: starting, or photo while one is
    being taken. Asking is what keeps the camera on, so only the panel can (X-Tropo): no other web page open on the
    phone switches it on"""
    if request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    n, got = CAM.live.frame(request.args.get("after", type=int))
    r = Response(status=204) if n is None else Response(got, mimetype="image/jpeg")
    r.headers["X-Live"] = got if n is None else str(n)
    r.headers["Cache-Control"] = "no-store"
    return r


@app.route("/camera/<cid>.jpg")
@app.route("/camera/<cid>/thumb.jpg", defaults={"kind": "_t"})
def camera_photo(cid, kind=""):
    """A photo, or its thumbnail, as it stands, or turned as far as the address says (?turn=90: the page's, so that
    what the browser keeps under an address is always that picture)"""
    try:
        return send_file(io.BytesIO(CAM.photo(cid, kind, request.args.get("turn", type=int))), mimetype="image/jpeg",
                         max_age=86400)
    except ValueError:
        abort(404)


@app.route("/api/camera/<cid>/turn", methods=["POST"])
def api_camera_turn(cid):
    """A photo turned a quarter further to the right (and new photos with it, when it is the newest: camera.py)"""
    return ok(turn=CAM.turn(cid), settings=CAM.settings())


@app.route("/api/camera/<cid>", methods=["DELETE"])
def api_camera_delete(cid):
    CAM.delete(cid)
    return ok()


@app.route("/api/camera/<cid>/send", methods=["POST"])
def api_camera_send(cid):
    """A camera photo sent on: {via: sstv (it joins the photos of Send a picture, where its mode is picked), dmr or
    tlink (size, and for the link the station it is for), or mail}"""
    j = request.get_json(force=True) or {}
    size = j.get("size") or "medium"
    if size not in camera.SIZES:
        raise ValueError("Small, medium or large")
    return ok(**cam_send(cid, str(j.get("via") or ""), size=size, to=j.get("to")))


@app.route("/api/camera/settings", methods=["POST"])
def api_camera_settings():
    """How far new photos are turned, and photos asked for over the air. Switched on, only what comes from then on
    counts"""
    was = CAM.settings()["ask"]
    s = CAM.set_settings(request.get_json(force=True) or {})
    if s["ask"] and not was:
        CAM.set_seen(None)
    return ok(settings=s)


@app.route("/api/clock", methods=["POST"])
def api_clock():
    """The phone's clock, for a Pi with no internet and no clock of its own: set when it is a minute out."""
    phone = float((request.get_json(force=True) or {}).get("time", 0))
    if phone < 1.7e9:
        raise ValueError("No time")
    if pi_status()["clock_synced"] or abs(phone - time.time()) < 60:
        _clock["set"] = True
        return ok(set=False)
    code, out = run("date", "-s", "@%d" % int(phone))
    _clock["set"] = _clock["set"] or code == 0
    return ok(set=code == 0)


_power = {"action": None, "error": None, "t": 0.0}


def power(action):
    """Restart or shut down: systemctl, as root (the panel's service). If it didn't, why, for the Pi page"""
    code, out = run("systemctl", action)
    if code != 0:
        _power.update(action=action, error=out or "systemctl %s failed" % action, t=time.time())
        print("The Pi: systemctl %s didn't: %s" % (action, out), flush=True)


@app.route("/api/system/<action>", methods=["POST"])
def api_system(action):
    """Restart or shut down the Pi, a second after the answer has gone. Only from the panel (X-Tropo, as on the
    radio's routes): a page from anywhere else can't send that without asking the Pi first, and the Pi never agrees"""
    if action not in ("reboot", "poweroff"):
        abort(404)
    if request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    _power.update(action=action, error=None, t=time.time())
    threading.Timer(1.0, power, args=(action,)).start()
    return ok()


# --- Updates: Tropo Pi updating itself from GitHub (pi_update.py), from More > The Pi > Updates. GitHub is asked for the
# newest at most every 10 minutes; the update runs as a unit of its own (systemd-run), so it outlives the panel, which
# install.sh restarts on the way -------------------------------------------------------------------------------------

UPDATE_UNIT = "tropo-update"
NEWEST_S = 600
_newest = {"at": None, "v": None, "error": None}


def pi_newest(again=False):
    """The newest version on GitHub ({sha, date, subject}) and why there's none, asked at most every NEWEST_S"""
    now = time.monotonic()
    if again or _newest["at"] is None or now - _newest["at"] > NEWEST_S:
        try:
            _newest.update(v=pi_update.newest(), error=None)
        except pi_update.UpdateError as e:
            _newest.update(error=str(e))
        _newest["at"] = now
    return _newest["v"], _newest["error"]


def update_run():
    """The last update: how it went or where it is (one said running whose unit has gone counts as failed), and the
    end of its log when it failed"""
    st = pi_update.status()
    running = st.get("state") in pi_update.RUNNING
    if running and time.time() - float(st.get("updated", 0)) > 20:
        code, out = run("systemctl", "is-active", UPDATE_UNIT + ".service")
        if out.strip() not in ("active", "activating"):
            st = dict(st, state="failed", error="It stopped before it finished (did the Pi restart?)")
            running = False
    st["running"] = running
    if st.get("state") == "failed":
        st["log"] = pi_update.log_tail(15)
    return st


@app.route("/api/system/update", methods=["GET", "POST"])
def api_update():
    """GET: what is installed, the newest on GitHub (?check=1: asked again now), the last update. POST {sha}: update to
    that version, only from the panel (X-Tropo, as for a restart)"""
    if request.method == "POST":
        if request.headers.get("X-Tropo") != "1":
            return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
        sha = str((request.get_json(silent=True) or {}).get("sha") or "")
        if sha and not pi_update.SHA.match(sha):
            raise ValueError("A version is 7 to 40 hex digits")
        if card_read_only():
            raise ValueError("The SD card is read-only: an update would be gone at the next restart. Undo that first "
                             "(the README says how)")
        if update_run()["running"]:
            raise ValueError("An update is running already")
        pi_update.set_status(state="starting", sha=sha or None, subject=None, started=time.time(), finished=None,
                             error=None)
        code, out = run("systemd-run", "--unit=" + UPDATE_UNIT, "--collect", "--quiet", "/usr/bin/python3",
                        os.path.join(HERE, "pi_update.py"), *(["--sha", sha] if sha else []), timeout=30)
        if code != 0:
            why = out or "systemd-run failed"
            pi_update.set_status(state="failed", finished=time.time(), error="It didn't start: " + why)
            raise ValueError("The update didn't start: " + why)
        return ok()
    v, err = pi_newest(request.args.get("check") == "1")
    return jsonify(ok=True, installed=pi_update.installed(), newest=v, newest_error=err, run=update_run(),
                   read_only=card_read_only())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="The Pi's phone control panel")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=80)
    a = ap.parse_args()
    os.makedirs(PHOTOS, exist_ok=True)
    if shack_pi():
        WIFI.start()
    threading.Thread(target=band_loop, daemon=True).start()
    threading.Thread(target=awake_loop, daemon=True).start()
    threading.Thread(target=cam_loop, daemon=True).start()      # photos asked for over the air, when that is on
    threading.Thread(target=CHAT.run, daemon=True).start()      # Tropo Chat, with the others on this Wi-Fi
    try:
        from waitress import serve
        serve(app, host=a.host, port=a.port, threads=6)
    except ImportError:
        app.run(host=a.host, port=a.port, threaded=True)
