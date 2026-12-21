#!/usr/bin/env python3
# test_panel_voice.py - the phone panel's voice memos (pi/tramper_pi.py, the Voice tab): a recording added (any sound
# file ffmpeg reads), listened to, sent as packet data (packet turned on, the command for the bridge, the Codec2 kept)
# and on FM (the job for radio_link.py with the DM-32UV on the cable; else through the sound card, VOX's tone first
# and the callsign in Morse after), a memo heard played (and so read), deleting, errors as the panel shows them.
#
#   python3 -m unittest discover -s tests

import io
import json
import math
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TRAMPER_PI_DATA", TMP.name)
os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import tramper_pi  # noqa: E402
import voice_memo  # noqa: E402


def wav_bytes(seconds=3.0, rate=22050):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 220 * i / rate) *
                                                         math.sin(math.pi * i / (rate * seconds))))
                               for i in range(int(rate * seconds))))
    return buf.getvalue()


def bridge(dm32=True):
    """The bridge's status: the DM-32UV on the cable and able to play memos, or no radio there"""
    with open(tramper_pi.BRIDGE_STATUS, "w") as f:
        json.dump({"gps": {"state": "up to date" if dm32 else "no cable"}, "voice": {"supported": dm32}}, f)
    tramper_pi._bridge_cache = (0.0, None)


@unittest.skipUnless(voice_memo.have_ffmpeg() and voice_memo.have_codec(), "needs ffmpeg and codec2")
class TestPanelVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it
        cls.spool = tempfile.TemporaryDirectory()
        tramper_pi.VOICE_SPOOL = cls.spool.name
        bridge(True)

    @classmethod
    def tearDownClass(cls):
        cls.spool.cleanup()

    def post(self, path, body=None):
        return self.c.post(path, json=body or {}, base_url="http://localhost")

    def get(self, path):
        return self.c.get(path, base_url="http://localhost")

    def add(self, name="Hut at six.m4a", data=None):
        r = self.c.post("/api/memos", data={"audio": (io.BytesIO(data or wav_bytes()), name)},
                        content_type="multipart/form-data", base_url="http://localhost")
        return r

    def test_flow(self):
        db = tramper_pi.pkt()
        db.set_settings({"on": False})
        r = self.add()
        self.assertEqual(r.status_code, 200, r.get_json())
        rec = r.get_json()["recording"]
        self.assertEqual((rec["name"], rec["cut"]), ("Hut at six", False))
        self.assertTrue(2700 <= rec["ms"] <= 3200, rec["ms"])
        j = self.get("/api/memos").get_json()
        self.assertEqual([x["id"] for x in j["recordings"]][:1], [rec["id"]])
        self.assertTrue(j["codec"] and j["ffmpeg"])
        wav = self.get("/memos/rec/%s.wav" % rec["id"])
        self.assertEqual((wav.status_code, wav.mimetype), (200, "audio/wav"))
        wav.close()
        self.assertEqual(self.get("/memos/rec/zzzzzzzzzzzz.wav").status_code, 404)

        # As data: to a station, Short; the bridge's command (packet mode on for it there, the setting left off), the
        # Codec2 kept
        r = self.post("/api/memos/rec/%s/packet" % rec["id"], {"to": "zl2xyz", "mode": "700C"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertFalse(db.settings()["on"])
        mid = r.get_json()["id"]
        m = db.memo_get(mid)
        self.assertEqual((m["dir"], m["via"], m["peer"], m["mode"], m["state"]), ("out", "packet", "ZL2XYZ", "700C",
                                                                                   "queued"))
        self.assertIn(("memo", {"id": mid}), db.take_cmds())
        self.assertTrue(os.path.exists(os.path.join(tramper_pi.MEMO_REC, rec["id"], "memo-700C.c2")))
        r = self.post("/api/memos/rec/%s/packet" % rec["id"], {"to": "not a call"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't a callsign", r.get_json()["error"])
        self.assertEqual(self.post("/api/memos/rec/%s/packet" % rec["id"], {"mode": "3200"}).status_code, 400)

        # On FM: the job for the cable's owner, one at a time
        bridge(True)
        self.assertEqual(self.get("/api/memos").get_json()["fm_via"], "radio")
        r = self.post("/api/memos/rec/%s/fm" % rec["id"])
        self.assertEqual(r.status_code, 200, r.get_json())
        with open(os.path.join(self.spool.name, "job.json")) as f:
            job = json.load(f)
        self.assertEqual((job["id"], job["rec"]), (r.get_json()["id"], rec["id"]))
        self.assertEqual(voice_memo.read_wav(os.path.join(self.spool.name, "job.wav"))[:100],
                         voice_memo.read_wav(os.path.join(tramper_pi.MEMO_REC, rec["id"], "memo.wav"))[:100])
        self.assertIn("waiting to go on FM already", self.post("/api/memos/rec/%s/fm" % rec["id"]).get_json()["error"])
        # Stopped before the bridge took it (the radio off the cable, the bridge stopped: it never would): taken back
        # here, and another can go
        fm = r.get_json()["id"]
        self.post("/api/memos/fm/stop")
        self.assertEqual(sorted(os.listdir(self.spool.name)), [])
        m = db.memo_get(fm)
        self.assertEqual((m["state"], m["error"]), ("stopped", "Stopped before it went to the radio"))
        # One the bridge has (job.json gone from the spool): it's asked to stop. That ask is for that one only: the next
        # memo isn't stopped by it
        r = self.post("/api/memos/rec/%s/fm" % rec["id"])
        self.assertEqual(r.status_code, 200, r.get_json())
        os.remove(os.path.join(self.spool.name, "job.json"))        # the bridge took it
        self.post("/api/memos/fm/stop")
        self.assertTrue(os.path.exists(os.path.join(self.spool.name, "cancel")))
        self.assertEqual(self.post("/api/memos/rec/%s/fm" % rec["id"]).status_code, 200)
        self.assertEqual(sorted(os.listdir(self.spool.name)), ["job.json", "job.wav"])
        os.remove(os.path.join(self.spool.name, "job.json"))

        # A memo heard: played, and so read; deleted with its file
        hid = db.memo_add("in", "packet", peer="ZL1ABC-7", to="", mode="1300", state="heard")
        voice_memo.write_wav(os.path.join(tramper_pi.MEMOS, "heard-%d.wav" % hid), bytes(1600))
        db.memo_set(hid, file="heard-%d.wav" % hid)
        self.assertEqual(self.get("/api/status").get_json()["memos_unread"], 1)
        r = self.get("/memos/heard/%d.wav" % hid)
        self.assertEqual(r.status_code, 200)
        r.close()
        self.assertEqual(db.memo_get(hid)["read"], 1)
        self.assertEqual(self.get("/api/status").get_json()["memos_unread"], 0)
        self.assertTrue(self.c.delete("/api/memos/%d" % hid, base_url="http://localhost").get_json()["ok"])
        self.assertFalse(os.path.exists(os.path.join(tramper_pi.MEMOS, "heard-%d.wav" % hid)))
        self.assertEqual(self.get("/memos/heard/%d.wav" % mid).status_code, 404)     # ours: no such file

        self.assertTrue(self.c.delete("/api/memos/rec/%s" % rec["id"], base_url="http://localhost").get_json()["ok"])
        self.assertEqual(self.get("/memos/rec/%s.wav" % rec["id"]).status_code, 404)

    def test_fm_through_the_sound_card(self):
        # No DM-32UV on the cable: the sound card plays it, into whatever radio is on the APRS-K1 cable
        rec = self.add().get_json()["recording"]
        bridge(False)
        saved = tramper_pi.load_settings()
        try:
            tramper_pi.save_settings({"callsign": "", "vox": True})
            self.assertEqual(self.get("/api/memos").get_json()["fm_via"], "card")
            r = self.post("/api/memos/rec/%s/fm" % rec["id"])
            self.assertEqual(r.status_code, 400)
            self.assertIn("callsign", r.get_json()["error"])
            tramper_pi.save_settings({"callsign": "ZL1ABC"})
            with mock.patch.object(tramper_pi.sender, "start") as start:
                r = self.post("/api/memos/rec/%s/fm" % rec["id"])
            self.assertEqual(r.get_json(), {"ok": True, "id": mock.ANY, "via": "card", "vox": True})
            mid = r.get_json()["id"]
            start.assert_called_once_with("memo", pid=rec["id"], memo=mid)
            self.assertEqual(tramper_pi.pkt().memo_get(mid)["state"], "queued")
            # Send through: the radio, set by hand, goes to the radio's job whatever is plugged in
            tramper_pi.save_settings({"send_via": "radio"})
            self.assertEqual(self.get("/api/memos").get_json()["fm_via"], "radio")
        finally:
            tramper_pi.save_settings({k: saved[k] for k in ("callsign", "vox", "send_via")})
            bridge(True)

    def test_not_sound(self):
        r = self.add("notes.m4a", b"this is not sound at all" * 100)
        self.assertEqual(r.status_code, 400)
        self.assertIn("no sound", r.get_json()["error"])
        self.assertEqual(self.c.post("/api/memos", data={}, content_type="multipart/form-data",
                                     base_url="http://localhost").status_code, 400)


class TestSoundCardAudio(unittest.TestCase):
    """What a memo sounds like through the sound card, and the sender playing it (aplay stood in for)"""

    def setUp(self):
        self.rid = "a1b2c3d4e5f6"
        self.folder = os.path.join(tramper_pi.MEMO_REC, self.rid)
        os.makedirs(self.folder, exist_ok=True)
        pcm = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 8000))) for i in range(8000))
        voice_memo.write_wav(os.path.join(self.folder, "memo.wav"), pcm, 8000)
        with open(os.path.join(self.folder, "meta.json"), "w") as f:
            json.dump({"id": self.rid, "name": "Test", "ms": 1000, "cut": False, "t": 0}, f)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_morse(self):
        # PARIS timing at 20 wpm: a dot 60 ms. DE ZL1ABC is 98 dots long, gaps and all
        dot = int(tramper_pi.RATE * 1.2 / 20)
        self.assertEqual(len(tramper_pi.morse("DE ZL1ABC")), 98 * dot)
        self.assertEqual(len(tramper_pi.morse("E")), 4 * dot)
        self.assertLessEqual(max(abs(tramper_pi.morse("ZL1ABC"))), 1.0)

    def test_memo_audio(self):
        R = tramper_pi.RATE
        s = dict(tramper_pi.DEFAULTS, callsign="ZL1ABC", vox=True)
        with_vox = tramper_pi.memo_audio(self.rid, s)
        plain = tramper_pi.memo_audio(self.rid, dict(s, vox=False))
        morse = len(tramper_pi.morse("DE ZL1ABC"))
        self.assertEqual(len(plain), R + int(R * 0.4) + morse + int(R * 0.2))         # the memo, a pause, the ID
        self.assertEqual(len(with_vox) - len(plain), int(R * tramper_pi.VOX_LEAD_S))   # VOX's tone first
        self.assertAlmostEqual(float(max(abs(plain[:R]))), 0.9, 2)                   # the memo at full level
        self.assertGreater(float(max(abs(with_vox[:int(R * 0.4)]))), 0.4)            # the tone
        with self.assertRaises(ValueError):
            tramper_pi.memo_audio(self.rid, dict(s, callsign=""))

    def test_sender(self):
        # The sender with VOX: no countdown, the memo's row through its states, the WAV it plays
        played = []

        class Aplay:
            def __init__(self, args, **kw):
                played.append(args)
                self.returncode, self.stderr = 0, io.BytesIO(b"")

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0
        saved = tramper_pi.load_settings()
        db = tramper_pi.pkt()
        try:
            tramper_pi.save_settings({"callsign": "ZL1ABC", "vox": True, "countdown": 5})
            mid = db.memo_add("out", "fm", rec=self.rid, ms=1000, state="queued")
            with mock.patch.object(tramper_pi, "sound_card", return_value=("default", None)), \
                    mock.patch.object(tramper_pi.subprocess, "Popen", Aplay):
                t0 = time.time()
                tramper_pi.sender.start("memo", pid=self.rid, memo=mid)
                while tramper_pi.sender.busy() and time.time() - t0 < 10:
                    time.sleep(0.05)
            st = tramper_pi.sender.status()
            self.assertEqual((st["state"], st["title"], st["vox"]), ("done", "Voice memo", True))
            self.assertLess(time.time() - t0, 4)                      # no 5 s countdown with VOX
            self.assertEqual(played[0][:2], ["aplay", "-q"])
            m = db.memo_get(mid)
            self.assertEqual((m["state"], m["done"], m["total"]), ("sent", m["total"], round(st["seconds"])))
        finally:
            tramper_pi.save_settings({k: saved[k] for k in ("callsign", "vox", "countdown")})


if __name__ == "__main__":
    unittest.main()
