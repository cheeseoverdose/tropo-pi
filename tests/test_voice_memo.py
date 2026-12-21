#!/usr/bin/env python3
# test_voice_memo.py - voice memos as packet data (pi/voice_memo.py): the published format, the audio and Codec2 (when
# ffmpeg and codec2 are installed), and two Pis on the stand-in radios of test_radio_packet.py: a memo for anyone heard
# whole, one for a station that loses chunks and asks for them again, one for another station left alone, the monitor
# and chat, packet turned off half way, a radio that won't send.
#
#   python3 -m unittest discover -s tests

import math
import os
import struct
import sys
import tempfile
import unittest
import wave
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ax25          # noqa: E402
import voice_memo    # noqa: E402
from test_radio_packet import Bench  # noqa: E402

CODEC = voice_memo.have_codec()
FFMPEG = voice_memo.have_ffmpeg()


def speechy(seconds, rate=8000):
    """Something like a voice for Codec2: a buzz at 120 Hz with a few formants, swelling and fading, between quiet"""
    out = bytearray()
    for i in range(int(seconds * rate)):
        t = i / rate
        env = max(0.0, math.sin(math.pi * t / seconds)) * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * t))
        s = sum(a * math.sin(2 * math.pi * f * t) for f, a in ((120, 0.5), (500, 0.3), (1500, 0.15), (2500, 0.05)))
        out += struct.pack("<h", int(12000 * env * s))
    return bytes(out)


class TestFormat(unittest.TestCase):
    def test_round_trip(self):
        info = voice_memo._info(voice_memo.HEADER, 513, "1300", 9, struct.pack(">II", 2000, 11500) + b"hello")
        m = voice_memo.parse(info)
        self.assertEqual((m["kind"], m["memo"], m["mode"], m["chunks"], m["bytes"], m["ms"], m["note"]),
                         (b"H", 513, "1300", 9, 2000, 11500, "hello"))
        self.assertTrue(info.startswith(b"VMEM\x01H\x02\x01\x00\x00\x09"))
        d = voice_memo.parse(voice_memo._info(voice_memo.DATA, 1, "700C", 3, struct.pack(">H", 2) + bytes(8)))
        self.assertEqual((d["chunk"], len(d["data"])), (2, 8))
        self.assertIsNone(voice_memo.parse(voice_memo._info(voice_memo.DATA, 1, "700C", 3, struct.pack(">H", 3) +
                                                            bytes(8))))     # past the last chunk
        self.assertIsNone(voice_memo.parse(voice_memo._info(voice_memo.DATA, 1, "1300", 3, struct.pack(">H", 0) +
                                                            bytes(8))))     # not whole 7-byte frames
        e = voice_memo.parse(voice_memo._info(voice_memo.END, 1, "1300", 3, struct.pack(">I", 0xDEADBEEF)))
        self.assertEqual(e["crc"], 0xDEADBEEF)
        r = voice_memo.parse(voice_memo._info(voice_memo.RESEND, 1, "1300", 5, bytes([3]) + struct.pack(">3H", 0, 4, 9)))
        self.assertEqual(r["missing"], [0, 4])      # 9 isn't a chunk of a five-chunk memo
        for bad in (b"", b"VMEM", b"VMEX\x01H" + bytes(9), b"VMEM\x02H" + bytes(20), b"VMEM\x01Q" + bytes(5)):
            self.assertIsNone(voice_memo.parse(bad))

    def test_monitor_line(self):
        f = ax25.decode(voice_memo.frame(("ZL1ABC", 7), ("VMEMO", 0), voice_memo._info(
            voice_memo.DATA, 4, "1300", 10, struct.pack(">H", 2) + bytes(7))))
        self.assertEqual(voice_memo.describe(f), "ZL1ABC-7>VMEMO: <UI C> voice memo 4 chunk 3 of 10 (Codec2 1300)")

    def test_outgoing_frames(self):
        o = voice_memo.Outgoing(1, ("ZL1ABC", 7), ("ZL2XYZ", 0), 77, "1300", bytes(range(210)) * 3, 5000)
        self.assertEqual([len(c) for c in o.chunks], [224, 224, 182])
        fs = [ax25.decode(x) for x in o.all_frames("ZL1ABC-7")]
        self.assertEqual([voice_memo.parse(f.info)["kind"] for f in fs], [b"H", b"D", b"D", b"D", b"E"])
        self.assertTrue(all(f.src == ("ZL1ABC", 7) and f.dst == ("ZL2XYZ", 0) and f.kind() == "UI" for f in fs))
        self.assertTrue(all(len(voice_memo.frame(o.src, o.dst, f.info)) <= 328 for f in fs))   # the radio's buffer
        h = voice_memo.parse(fs[0].info)
        self.assertIn("Voice memo from ZL1ABC-7, 5.0 s, Codec2 1300. The format: github.com/cheeseoverdose/kerchunk",
                      h["note"])
        self.assertEqual(voice_memo.parse(fs[-1].info)["crc"], zlib.crc32(b"".join(o.chunks)))
        again = [voice_memo.parse(ax25.decode(x).info) for x in o.again([2, 0, 2])]
        self.assertEqual([(m["kind"], m.get("chunk")) for m in again], [(b"D", 0), (b"D", 2), (b"E", None)])


@unittest.skipUnless(CODEC and FFMPEG, "needs ffmpeg and codec2 (c2enc, c2dec)")
class TestAudio(unittest.TestCase):
    def test_load_trim_normalize(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "in.wav")
            with wave.open(path, "wb") as w:        # 44.1 kHz stereo, a second of quiet either side
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(44100)
                quiet = bytes(4 * 44100)
                mono = speechy(2.0, 44100)
                w.writeframes(quiet + b"".join(mono[i:i + 2] * 2 for i in range(0, len(mono), 2)) + quiet)
            pcm, cut, ms = voice_memo.load_audio(path)
            self.assertFalse(cut)
            self.assertTrue(1900 <= ms <= 2400, ms)         # the quiet trimmed, 0.15 s kept either side
            peak = max(abs(v) for (v,) in struct.iter_unpack("<h", pcm))
            self.assertTrue(28500 <= peak <= 29300, peak)   # -1 dBFS
            pcm, cut, ms = voice_memo.load_audio(path, max_s=1.0)
            self.assertTrue(cut)
            self.assertEqual(ms, 1000)
            with open(os.path.join(tmp, "x.txt"), "w") as f:
                f.write("not sound")
            with self.assertRaises(ValueError):
                voice_memo.load_audio(os.path.join(tmp, "x.txt"))

    def test_codec2(self):
        pcm = speechy(1.0)
        for mode, rate in (("1300", 175), ("700C", 100)):
            bits = voice_memo.encode(pcm, mode)
            self.assertEqual(len(bits), rate)
            self.assertEqual(len(voice_memo.decode(bits, mode)), 16000)
            self.assertEqual(len(voice_memo.silence_frame(mode)), voice_memo.MODES[mode][1])


@unittest.skipUnless(CODEC, "needs codec2 (c2enc, c2dec)")
class TestTwoPis(Bench):
    def setUp(self):
        self.data = tempfile.TemporaryDirectory()
        os.environ["TRAMPER_DATA"] = self.data.name
        super().setUp()
        self.both_on()
        self.until(lambda: self.a.drv.memos.call and self.b.drv.memos.call, 5)

    def tearDown(self):
        super().tearDown()
        os.environ.pop("TRAMPER_DATA", None)
        self.data.cleanup()

    def memo(self, pi, peer, seconds=6.0, mode="1300"):
        """A recording on pi's Pi (as the panel leaves it) and its memo queued to send"""
        bits = voice_memo.encode(speechy(seconds), mode)
        folder = os.path.join(pi.drv.memo_dir, "rec", "r1")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "memo-%s.c2" % mode), "wb") as f:
            f.write(bits)
        mid = pi.store.memo_add("out", "packet", peer=peer, rec="r1", mode=mode, ms=int(seconds * 1000))
        pi.store.add_cmd("memo", {"id": mid})
        return mid, bits

    def heard(self, pi):
        return [m for m in pi.store.memo_list() if m["dir"] == "in"]

    def test_for_anyone(self):
        mid, bits = self.memo(self.a, None)
        self.assertTrue(self.until(lambda: self.a.store.memo_get(mid)["state"] == "sent", 60))
        self.assertTrue(self.until(lambda: self.heard(self.b) and self.heard(self.b)[0]["state"] == "heard", 60))
        m = self.heard(self.b)[0]
        self.assertEqual((m["peer"], m["dst"], m["mode"], m["ms"], m["missing_ms"]), ("ZL1ABC-7", "", "1300", 6000, 0))
        self.assertIn("Voice memo from ZL1ABC-7", m["note"])
        pcm = voice_memo.read_wav(os.path.join(self.b.drv.memo_dir, m["file"]))
        self.assertEqual(len(pcm), len(bits) // 7 * 640)
        sent = self.a.store.memo_get(mid)
        self.assertEqual((sent["done"], sent["total"]), (7, 7))    # the start, 5 chunks, the end
        # The monitor says what they are, the chat shows none of them
        mon = [r["text"] for r in self.b.store.frames_after(0, 100)]
        self.assertIn("ZL1ABC-7>VMEMO: <UI C> voice memo %d chunk 1 of 5 (Codec2 1300)" % sent["memo"], mon)
        self.assertEqual(self.b.term("ui"), [])
        self.assertEqual(self.heard(self.a), [])                    # ours, not heard back

    def test_lost_chunks_asked_again(self):
        lost = set()
        hear = self.rb.hear

        def lossy(f):
            m = voice_memo.parse(ax25.decode(f).info) if voice_memo.is_memo(ax25.decode(f).info) else None
            if m and m["kind"] == voice_memo.DATA and m["chunk"] in (1, 3) and m["chunk"] not in lost:
                lost.add(m["chunk"])
                return          # lost the first time
            hear(f)
        self.rb.hear = lossy
        mid, bits = self.memo(self.a, "ZL2XYZ")
        self.assertTrue(self.until(lambda: self.heard(self.b) and self.heard(self.b)[0]["state"] == "heard", 120))
        self.assertEqual(lost, {1, 3})
        m = self.heard(self.b)[0]
        self.assertEqual((m["dst"], m["missing_ms"], m["done"]), ("ZL2XYZ", 0, 5))
        self.assertTrue(self.until(lambda: self.a.store.memo_get(mid)["state"] == "sent, some sent again", 60))
        asks = [r["text"] for r in self.a.store.frames_after(0, 200) if "asks again" in r["text"]]
        self.assertEqual(len(asks), 1)
        self.assertIn("ZL2XYZ-9>ZL1ABC-7", asks[0])

    def test_lost_for_anyone_plays_silence(self):
        hear = self.rb.hear

        def lossy(f):
            m = voice_memo.parse(ax25.decode(f).info)
            if m and m["kind"] == voice_memo.DATA and m["chunk"] == 2:
                return
            hear(f)
        self.rb.hear = lossy
        self.memo(self.a, None, mode="700C", seconds=7.0)
        self.assertTrue(self.until(lambda: self.heard(self.b) and self.heard(self.b)[0]["file"], 120))
        m = self.heard(self.b)[0]
        self.assertEqual((m["state"], m["missing_ms"]), ("heard, 2.2 s missing", 2240))
        self.assertFalse([r for r in self.b.store.frames_after(0, 200) if "asks again" in r["text"]])

    def test_for_another_station(self):
        self.memo(self.a, "ZL3QQQ")
        self.run_for(40)
        self.assertEqual(self.heard(self.b), [])
        self.assertTrue([r for r in self.b.store.frames_after(0, 200) if ">ZL3QQQ: <UI C> voice memo" in r["text"]])

    def test_packet_off_half_way(self):
        mid, _ = self.memo(self.a, None, seconds=20.0)
        self.assertTrue(self.until(lambda: (self.a.store.memo_get(mid)["done"] or 0) >= 3, 30))
        self.a.store.set_settings({"on": False})
        self.run_for(1)
        m = self.a.store.memo_get(mid)
        self.assertEqual((m["state"], m["error"]), ("failed", "packet was turned off"))

    def test_packet_on_for_the_memo_only(self):
        # Packet off on the sender: the memo still goes, packet mode on for it and off again after; the setting stays off
        self.a.store.set_settings({"on": False})
        self.assertTrue(self.until(lambda: not self.ra.on, 5))
        mid, _ = self.memo(self.a, None)
        self.assertTrue(self.until(lambda: self.a.store.memo_get(mid)["state"] == "sent", 60))
        self.assertTrue(self.until(lambda: self.heard(self.b) and self.heard(self.b)[0]["state"] == "heard", 60))
        self.assertTrue(self.until(lambda: not self.ra.on, 10))
        self.assertFalse(self.a.store.settings()["on"])

    def test_radio_refuses(self):
        self.ra.can_send = False
        mid, _ = self.memo(self.a, None)
        self.assertTrue(self.until(lambda: self.a.store.memo_get(mid)["state"] == "failed", 10))
        self.assertIn("can't send packet", self.a.store.memo_get(mid)["error"])
        self.assertEqual(len(self.a.drv.out), 0)


if __name__ == "__main__":
    unittest.main()
