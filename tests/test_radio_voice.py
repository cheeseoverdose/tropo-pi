#!/usr/bin/env python3
# test_radio_voice.py - voice memos on FM through the cable (pi/radio_voice.py, radio_link.py's _voice_send): the
# stream the radio decodes, the recording made ready for FM, and a whole sending against a stand-in for the radio's
# VOICE command (as the firmware answers it: core/debuglink/debuglink_voice.c).
#
#   python3 -m unittest discover -s tests

import json
import math
import os
import struct
import sys
import tempfile
import threading
import time
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import gps_store         # noqa: E402
import packet_store      # noqa: E402
import radio_link        # noqa: E402
import radio_voice       # noqa: E402
import voice_memo        # noqa: E402

# The firmware's encoder (core/hostvoice/ima_adpcm.c) on 440 Hz at 20000: its first 16 bytes
GOLDEN = "707777f7ff0d312502a8cc9b19533302"


def tone(hz, n, amp=20000.0, rate=6000):
    return [int(amp * math.sin(2 * math.pi * hz * i / rate)) for i in range(n)]


def level(x, hz, rate=6000):
    """A tone's amplitude in x (Goertzel)"""
    w = 2 * math.pi * hz / rate
    c, s1, s2 = 2 * math.cos(w), 0.0, 0.0
    for v in x:
        s1, s2 = v + c * s1 - s2, s1
    return 2 * math.sqrt(max(0.0, s1 * s1 + s2 * s2 - c * s1 * s2)) / len(x)


class VoiceRadio:
    """The radio's VOICE command, its playing sped up (speed times real time)"""

    def __init__(self, call="ZL1ABC", channel_why=0, refuse=None, speed=4.0, features="FM,DEBUGLINK,HOST_VOICE"):
        self.call, self.channel_why, self.refuse, self.speed = call, channel_why, refuse, speed
        self.features = features
        self.state, self.why, self.deny, self.serial = 0, 0, 0, 0
        self.begun = self.on_air = self.go = self.stop = False
        self.total = self.wr = self.rd = 0
        self.data = bytearray()
        self.ops = []
        self.at = 0.0
        self.id_until = None

    def _run(self):
        now = time.monotonic()
        if self.begun and self.stop:
            self._end(5, self.why or 1)
            return
        if self.begun and not self.on_air and self.go and self.wr >= min(self.total, 2048):
            self.on_air, self.state, self.at = True, 2, now + 0.15 / self.speed
        if self.on_air and self.id_until is None and now > self.at:
            take = min(int((now - self.at) * 3000 * self.speed), self.wr - self.rd)
            self.rd += take
            self.at += take / (3000 * self.speed)
            if self.rd >= self.total:
                self.state, self.id_until = 3, now + 0.2
        if self.id_until is not None and now >= self.id_until:
            self._end(4, 0)

    def _end(self, state, why):
        self.state, self.why = state, why
        self.begun = self.on_air = self.go = self.stop = False
        self.id_until = None

    def request(self, cmd, payload=b"", timeout=None):
        if cmd == radio_link.PING:
            return b"tramper"
        if cmd == radio_link.VERSION:
            return ("board=DM-32UV\ngit=abc123\nfeatures=%s\n" % self.features).encode()
        if cmd == radio_link.INFO_CHIP:
            return bytes(6) + bytes(range(12))
        if cmd != radio_voice.VOICE or "HOST_VOICE" not in self.features:
            raise radio_link.LinkError("unknown command")
        self._run()
        op = payload[0]
        self.ops.append(op)
        if op == radio_voice.OP_STATUS:
            flags = (1 if self.begun else 0) | (2 if self.on_air else 0)
            c = self.call.encode()
            return struct.pack("<BBBBBHIIIIIHHHBBIHB", 1, flags, self.state, self.why, self.deny, self.serial,
                               self.wr, self.rd, self.total, int(self.rd * 2 / 6), 0, 2048, 6000, 110,
                               self.channel_why, 0, 146500000, 180, len(c)) + c
        if op == radio_voice.OP_BEGIN:
            n = struct.unpack_from("<I", payload, 1)[0]
            if self.refuse is not None:
                raise radio_link.LinkError("refused", bytes(self.refuse))
            if self.begun:
                raise radio_link.LinkError("busy")
            self.begun, self.go, self.stop = True, False, False
            self.total, self.wr, self.rd, self.state, self.why = n, 0, 0, 1, 0
            self.serial += 1
            self.data = bytearray()
            return struct.pack("<HHII", 2048, 6000, n // 3, n // 3 + 4650)
        if not self.begun and op in (radio_voice.OP_DATA, radio_voice.OP_GO):
            raise radio_link.LinkError("unavailable")
        if op == radio_voice.OP_DATA:
            off = struct.unpack_from("<I", payload, 1)[0]
            body = payload[5:]
            if body and off == self.wr:
                k = min(len(body), self.total - self.wr, 2048 - (self.wr - self.rd))
                self.data += body[:k]
                self.wr += k
            return struct.pack("<II", self.wr, self.rd)
        if op == radio_voice.OP_GO:
            self.go = True
            return b""
        if op == radio_voice.OP_CANCEL:
            if self.begun:
                self.stop, self.why = True, 1
            return b""
        raise radio_link.LinkError("bad argument")


class Serial:
    def write(self, data):
        pass

    def flush(self):
        pass


class TestStream(unittest.TestCase):
    def test_the_radios_stream(self):
        """The Pi's encoder makes the stream the radio's decoder takes: the same bytes as the firmware's"""
        x = tone(440, 1200)
        data = radio_voice.encode(x)
        self.assertEqual(len(data), 600)
        self.assertEqual(data[:16].hex(), GOLDEN)
        y = radio_voice.decode(data)
        self.assertLess(max(abs(a - b) for a, b in zip(x[60:], y[60:])), 1500)
        self.assertEqual(len(radio_voice.encode(x[:7])), 4)      # an odd count: the last byte's high nibble 0

    def test_status(self):
        r = VoiceRadio()
        st = radio_voice.decode_status(r.request(radio_voice.VOICE, bytes([radio_voice.OP_STATUS])))
        self.assertEqual((st["version"], st["state"], st["call"], st["ring"], st["rate"], st["max_s"]),
                         (1, "idle", "ZL1ABC", 2048, 6000, 110))
        self.assertTrue(radio_voice.channel_ok(st))
        self.assertAlmostEqual(st["channel_hz"] / 1e6, 146.5)
        self.assertEqual(radio_voice.why_text(10), "The channel isn't in an amateur band")
        self.assertEqual(radio_voice.why_text(13, 1), "The radio may not transmit on this channel: the channel is "
                                                      "receive only")

    @unittest.skipUnless(voice_memo.have_ffmpeg(), "needs ffmpeg")
    def test_prepare(self):
        """6 kHz, peaks at 89 % of full scale, 60 % on a 12.5 kHz channel"""
        tmp = tempfile.TemporaryDirectory()
        try:
            path = os.path.join(tmp.name, "memo.wav")
            pcm = struct.pack("<%dh" % 16000, *tone(600, 16000, 12000.0, 8000))
            voice_memo.write_wav(path, pcm)
            x = radio_voice.prepare(path)
            self.assertAlmostEqual(len(x), 12000, delta=60)
            self.assertAlmostEqual(int(abs(x).max()), int(0.89 * 32767), delta=2)
            self.assertGreater(level([int(v) for v in x[600:6600]], 600), 0.5 * 32767)
            y = radio_voice.prepare(path, narrow=True)
            self.assertAlmostEqual(int(abs(y).max()), int(0.60 * 32767), delta=2)
        finally:
            tmp.cleanup()


@unittest.skipUnless(voice_memo.have_ffmpeg(), "needs ffmpeg")
class TestSending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.spool = os.path.join(self.tmp.name, "voice")
        os.makedirs(self.spool)
        self.saved = radio_link.VOICE_SPOOL
        radio_link.VOICE_SPOOL = self.spool
        self.pstore = packet_store.Store(os.path.join(self.tmp.name, "p.db"))
        self.status = {}
        self.logs = []

    def tearDown(self):
        radio_link.VOICE_SPOOL = self.saved
        self.tmp.cleanup()

    def link(self, radio):
        rl = radio_link.RadioLink(None, gps_store.Store(os.path.join(self.tmp.name, "g.db")), self.status.update,
                                  lambda *a: self.logs.append(" ".join(str(x) for x in a)), clock=False)
        rl.ser, rl.link = Serial(), radio
        rl._find_radio()
        rl.packet = types.SimpleNamespace(store=self.pstore, tick=lambda: None, due=lambda now: False)
        return rl

    def job(self, seconds, hz=440):
        mid = self.pstore.memo_add("out", "fm", rec="r1", ms=int(seconds * 1000), state="queued")
        n = int(seconds * 8000)
        voice_memo.write_wav(os.path.join(self.spool, "job.wav"), struct.pack("<%dh" % n, *tone(hz, n, 15000.0, 8000)))
        with open(os.path.join(self.spool, "job.json"), "w") as f:
            json.dump({"id": mid, "rec": "r1", "ms": int(seconds * 1000)}, f)
        return mid

    def test_sent(self):
        """BEGIN, the stream ahead of what is played, GO: the radio's own stream is the recording, and it went out"""
        radio = VoiceRadio()
        rl = self.link(radio)
        self.assertTrue(self.status["gps"]["radio"])
        mid = self.job(2.0)
        job = rl._voice_job()
        self.assertEqual(job["id"], mid)
        rl._voice_send(job)
        m = self.pstore.memo_get(mid)
        self.assertEqual((m["state"], m["error"], m["done"], m["total"]), ("sent", None, 2, 2), self.logs)
        self.assertEqual(self.status["voice_tx"]["state"], "sent")
        self.assertEqual(radio.total, len(radio.data))
        self.assertAlmostEqual(radio.total, 6000, delta=40)
        self.assertEqual(radio.ops.count(radio_voice.OP_BEGIN), 1)
        self.assertEqual(radio.ops.count(radio_voice.OP_GO), 1)
        self.assertLess(radio.ops.index(radio_voice.OP_GO), len(radio.ops) - 10)  # GO with the ring full, not at the end
        y = radio_voice.decode(bytes(radio.data))
        self.assertGreater(level(y[1200:7200], 440), 0.4 * 32767)       # the tone, made louder by the compressor
        self.assertLess(level(y[1200:7200], 1000), level(y[1200:7200], 440) / 20)
        self.assertFalse(os.path.exists(os.path.join(self.spool, "job.wav")))

    def test_stopped_from_the_panel(self):
        radio = VoiceRadio(speed=1.0)
        rl = self.link(radio)
        mid = self.job(5.0)
        job = rl._voice_job()
        t = threading.Thread(target=rl._voice_send, args=(job,))
        t.start()
        end = time.monotonic() + 10
        while time.monotonic() < end and self.pstore.memo_get(mid)["state"] != "sending":
            time.sleep(0.05)
        open(os.path.join(self.spool, "cancel"), "w").close()
        t.join(15)
        m = self.pstore.memo_get(mid)
        self.assertEqual((m["state"], m["error"]), ("stopped", "Cancelled"))
        self.assertIn(radio_voice.OP_CANCEL, radio.ops)
        self.assertLess(m["done"], 5)
        # A stop asked before the next memo is taken drops that one
        mid = self.job(1.0)
        open(os.path.join(self.spool, "cancel"), "w").close()
        self.assertIsNone(rl._voice_job())
        self.assertEqual(self.pstore.memo_get(mid)["state"], "stopped")

    def test_refused(self):
        """The channel the radio is on, its callsign, its firmware: said in words, nothing sent"""
        cases = [(VoiceRadio(channel_why=10), "The channel isn't in an amateur band"),
                 (VoiceRadio(refuse=[11, 0]), "The radio has no callsign set (its name)"),
                 (VoiceRadio(features="FM,DEBUGLINK"), "The radio's firmware can't play memos: update Tramper Nav "
                                                       "Basic (More > Firmware)")]
        for radio, error in cases:
            rl = self.link(radio)
            mid = self.job(1.0)
            rl._voice_send(rl._voice_job())
            m = self.pstore.memo_get(mid)
            self.assertEqual((m["state"], m["error"]), ("error", error))
            self.assertNotIn(radio_voice.OP_GO, radio.ops)
        self.assertEqual(self.status["voice"]["supported"], False)

    def test_poll(self):
        """What the panel says before a memo is sent: the channel and the ID"""
        rl = self.link(VoiceRadio(channel_why=6))
        rl._voice_poll()
        v = self.status["voice"]
        self.assertEqual((v["supported"], v["channel_ok"], v["busy"], v["note"], v["call"]),
                         (True, True, True, None, "ZL1ABC"))
        rl = self.link(VoiceRadio(channel_why=7))
        rl._voice_poll()
        self.assertEqual(self.status["voice"]["note"], "The radio isn't on an FM channel")


if __name__ == "__main__":
    unittest.main()
