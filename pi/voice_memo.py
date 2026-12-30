# voice_memo.py - voice memos: a recording from the phone sent as packet data for another Tropo Pi, in the format
# below, and the memos heard put back together to play. radio_packet.py runs the Service beside packet.py's engine (the
# same queue of frames to the radio, the same frames heard); the phone panel (tropo_pi.py) makes the recordings with
# load_audio() and encode(). A recording can also go out on FM, the radio playing it itself (radio_voice.py).
#
# Within the amateur licence: the speech is Codec2 (an open codec, the one FreeDV uses), never encrypted, in UI frames
# whose every source address is our callsign (the radio sends no other: Tropo's debuglink.md 3.33), and the
# first frame of each memo says in plain text what it is and where this format is written down. A memo goes only when
# its owner sends it, and the Pi never passes on anyone else's.
#
# The format, version 1. AX.25 UI frames, PID F0 (no layer 3), to the station a memo is for, or to VMEMO for anyone.
# The information field, its numbers big endian:
#
#   "VMEM"  version u8 (1)  kind (an ASCII letter)  memo u16  mode u8  chunks u16, then by kind:
#   H  a memo starts: bytes u32 (its Codec2 data), milliseconds u32 (its speech), then a line of text for anyone listening
#   D  a chunk: its number u16 (from 0), then whole Codec2 frames as c2enc writes them
#   E  the memo ends: the CRC-32 (zlib's) u32 of all the chunks' Codec2 bytes in order
#   R  asked again, by the station the memo was for, to its sender: count u8, then each missing chunk's number u16
#
# Mode 0 is Codec2 1300 (7 bytes each 40 ms frame, 32 frames or 1.28 s a chunk), mode 1 Codec2 700C (4 bytes, 56 frames
# or 2.24 s a chunk). A memo is its chunks in order. A receiver that misses one plays silence in its place; the station
# a memo was for asks for what it missed, twice at most, and its sender sends those chunks and the end again.

import os
import shutil
import struct
import subprocess
import tempfile
import time
import wave
import zlib

import ax25

MAGIC = b"VMEM"
VERSION = 1
HEADER, DATA, END, RESEND = b"H", b"D", b"E", b"R"
ANYONE = "VMEMO"            # the destination of a memo for anyone
RATE = 8000                 # Codec2's audio: 8 kHz, 16 bits, mono
FRAME_SAMPLES = 320         # a Codec2 frame: 40 ms in both modes
MAX_S = 60.0                # a memo's speech, at most
# mode name -> (its number in the frames, bytes a Codec2 frame, frames a chunk)
MODES = {"1300": (0, 7, 32), "700C": (1, 4, 56)}
MODE_NAMES = {code: name for name, (code, _, _) in MODES.items()}
HEAD = struct.Struct(">4sBcHBH")    # magic, version, kind, memo, mode, chunks: 11 bytes
FORMAT_AT = "github.com/cheeseoverdose/tropo-pi, pi/README.md: Voice memos"
END_WAIT_S = 15.0           # a memo heard that goes this quiet before its end: put together as far as it came
RESEND_WAIT_S = 20.0        # the sender listens this long after its end for the station it was for to ask again
ASK_WAIT_S = 30.0           # the station that asked waits this long for the chunks it asked for
ASK_ROUNDS = 2              # times the station a memo is for asks again
ASK_MAX = 100               # chunks in one ask (fits a frame easily)
AIR_MAX_S = 150.0           # one memo's frames on the air in all, the chunks sent again included: 2.5 minutes
DONE_KEEP_S = 600.0         # a memo put together: more of its frames (sent again for us or another) left alone


# --- audio and Codec2 (the panel's side and the receiver's) ---

def have_codec():
    return shutil.which("c2enc") is not None and shutil.which("c2dec") is not None


def have_ffmpeg():
    return shutil.which("ffmpeg") is not None


def load_audio(path, max_s=MAX_S):
    """Any recording ffmpeg reads (an iPhone's .m4a, a .caf, .wav, .mp3, a video's sound) as 8 kHz mono 16-bit bytes,
    the voice band, the quiet at either end trimmed, the loudest part at -1 dBFS; with whether it was cut at max_s and
    its length in ms. ValueError for a file without sound the Pi can read"""
    try:
        out = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar",
                              str(RATE), "-af", "highpass=f=150,lowpass=f=3600", "-f", "s16le", "-"],
                             capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise ValueError("The Pi couldn't read that recording (%s)" % ex)
    if out.returncode != 0 or len(out.stdout) < RATE // 5:
        raise ValueError("That file has no sound the Pi can read")
    import numpy as np
    pcm = np.frombuffer(out.stdout[:len(out.stdout) // 2 * 2], "<i2").astype(np.float32)
    pcm = trim(pcm)
    cut = len(pcm) > max_s * RATE
    pcm = pcm[:int(max_s * RATE)]
    peak = float(np.abs(pcm).max()) if len(pcm) else 0.0
    if peak < 32.0:
        raise ValueError("That recording is silent")
    pcm = np.clip(pcm * (0.89 * 32767.0 / peak), -32767, 32767).astype("<i2")
    return pcm.tobytes(), cut, len(pcm) * 1000 // RATE


def trim(pcm):
    """The quiet before the first sound and after the last cut off, keeping 0.15 s either side (20 ms windows: quiet is
    30 dB under the loudest window, and under -55 dBFS at least)"""
    import numpy as np
    n = len(pcm) // 160
    if n < 2:
        return pcm
    rms = np.sqrt((pcm[:n * 160].reshape(n, 160) ** 2).mean(axis=1))
    loud = rms > max(rms.max() * 0.0316, 58.0)
    idx = np.flatnonzero(loud)
    if not len(idx):
        return pcm[:0]
    a = max(0, idx[0] * 160 - 1200)
    b = min(len(pcm), (idx[-1] + 1) * 160 + 1200)
    return pcm[a:b]


def _run(args, data):
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = os.path.join(tmp, "in"), os.path.join(tmp, "out")
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run(args + [src, dst], capture_output=True, timeout=120)
        if r.returncode != 0 or not os.path.exists(dst):
            raise ValueError("%s failed: %s" % (args[0], r.stderr.decode("utf-8", "replace").strip()[:200]))
        with open(dst, "rb") as f:
            return f.read()


def encode(pcm, mode):
    """8 kHz 16-bit mono bytes to Codec2 bits (whole 40 ms frames: the end padded with silence)"""
    if mode not in MODES:
        raise ValueError("No such Codec2 mode: %s" % mode)
    step = FRAME_SAMPLES * 2
    pcm = bytes(pcm) + bytes(-len(pcm) % step)
    return _run(["c2enc", mode], pcm)


def decode(bits, mode):
    """Codec2 bits to 8 kHz 16-bit mono bytes"""
    return _run(["c2dec", mode], bytes(bits))


_silence = {}


def silence_frame(mode):
    """One 40 ms frame of Codec2 for silence: what a missing chunk is played as"""
    if mode not in _silence:
        _silence[mode] = encode(bytes(FRAME_SAMPLES * 2), mode)[:MODES[mode][1]]
    return _silence[mode]


def write_wav(path, pcm, rate=RATE):
    tmp = path + ".part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    os.replace(tmp, path)


def read_wav(path):
    """A WAV this module wrote: (8 kHz 16-bit mono bytes)"""
    with wave.open(path, "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != RATE:
            raise ValueError("not an 8 kHz 16-bit mono WAV")
        return w.readframes(w.getnframes())


def chunk_bytes(mode):
    _, fb, per = MODES[mode]
    return fb * per


def chunk_ms(mode):
    return MODES[mode][2] * 40


def air_seconds(ms, mode):
    """About how long a memo keeps the channel: each chunk a frame of about 250 bytes at 1200 baud with the radio's
    keying, then the header and the end"""
    chunks = max(1, -(-int(ms) // chunk_ms(mode)))
    return round((chunks + 2) * 2.0)


def frame_air_s(f):
    """A frame's time on the air at 1200 baud: its bytes with the FCS and flags, bit stuffing, and its share of a
    key-up (the radio sends two or so back to back)"""
    return (len(f) + 4) * 8 * 1.03 / 1200 + 0.25


# --- frames ---

def _info(kind, memo, mode, chunks, rest=b""):
    return HEAD.pack(MAGIC, VERSION, kind, memo & 0xFFFF, MODES[mode][0], chunks) + rest


def is_memo(info):
    return bytes(info[:4]) == MAGIC


def parse(info):
    """A memo frame's information field as a dict (kind, memo, mode, chunks and the kind's own), or None"""
    info = bytes(info)
    if len(info) < HEAD.size or info[:4] != MAGIC:
        return None
    try:
        _, ver, kind, memo, mode, chunks = HEAD.unpack_from(info)
        if ver != VERSION or mode not in MODE_NAMES:
            return None
        rest = info[HEAD.size:]
        m = {"kind": kind, "memo": memo, "mode": MODE_NAMES[mode], "chunks": chunks}
        if kind == HEADER:
            nbytes, ms = struct.unpack_from(">II", rest)
            m.update(bytes=nbytes, ms=ms, note=rest[8:].decode("utf-8", "replace"))
        elif kind == DATA:
            (m["chunk"],) = struct.unpack_from(">H", rest)
            m["data"] = rest[2:]
            if m["chunk"] >= chunks or not m["data"] or len(m["data"]) % MODES[m["mode"]][1]:
                return None
        elif kind == END:
            (m["crc"],) = struct.unpack_from(">I", rest)
        elif kind == RESEND:
            n = rest[0]
            m["missing"] = [k for k in struct.unpack_from(">%dH" % n, rest, 1) if k < chunks]
        else:
            return None
        return m
    except (struct.error, IndexError):
        return None


def describe(f):
    """A memo frame as the monitor shows it"""
    m = parse(f.info)
    head = ax25.monitor(ax25.Frame(f.dst, f.src, f.control, b"", f.pid, f.digis, f.command)).rstrip()
    if m is None:
        return head + " (voice memo, unreadable)"
    what = {HEADER: "starts, %.1f s" % (m.get("ms", 0) / 1000.0), DATA: "chunk %d of %d" % (m.get("chunk", 0) + 1,
            m["chunks"]), END: "ends", RESEND: "asks again for %d chunks" % len(m.get("missing", ()))}[m["kind"]]
    return "%s voice memo %d %s (Codec2 %s)" % (head, m["memo"], what, m["mode"])


def frame(src, dst, info, via=()):
    return ax25.encode(ax25.Frame(dst, src, ax25.u_control(ax25.UI), info, ax25.PID_NONE, via))


class Outgoing:
    """One memo of ours: its frames, and the ones a station asks for again"""

    def __init__(self, row, src, dst, memo, mode, bits, ms, via=()):
        self.row, self.src, self.dst, self.memo, self.mode, self.via = row, src, dst, memo, mode, list(via)
        size = chunk_bytes(mode)
        self.chunks = [bits[i:i + size] for i in range(0, len(bits), size)] or [silence_frame(mode)]
        self.ms = ms
        self.crc = zlib.crc32(b"".join(self.chunks)) & 0xFFFFFFFF
        self.sent = 0               # frames handed to the radio
        self.total = 0              # frames queued for it
        self.rounds = 0             # times it was asked again
        self.ended_t = None         # its end handed to the radio (then a station may ask again)
        self.waiting = set()        # frames queued, not yet handed to the radio
        self.air = 0.0              # seconds on the air its frames queued take

    def _f(self, kind, rest=b""):
        return frame(self.src, self.dst, _info(kind, self.memo, self.mode, len(self.chunks), rest), self.via)

    def note(self, call):
        return "Voice memo from %s, %.1f s, Codec2 %s. The format: %s" % (call, self.ms / 1000.0, self.mode, FORMAT_AT)

    def all_frames(self, call):
        out = [self._f(HEADER, struct.pack(">II", sum(len(c) for c in self.chunks), self.ms) +
                       self.note(call).encode())]
        out += [self._f(DATA, struct.pack(">H", i) + c) for i, c in enumerate(self.chunks)]
        out.append(self._f(END, struct.pack(">I", self.crc)))
        return out

    def again(self, missing):
        return [self._f(DATA, struct.pack(">H", i) + self.chunks[i]) for i in sorted(set(missing))] + \
            [self._f(END, struct.pack(">I", self.crc))]


class Incoming:
    """One memo heard, as far as it has come"""

    def __init__(self, src, dst, memo, mode, chunks, now):
        self.src, self.dst, self.memo, self.mode, self.chunks = src, dst, memo, mode, chunks
        self.data = {}
        self.ms = self.nbytes = None
        self.note = ""
        self.crc = None
        self.ended = False
        self.last = now
        self.asked = 0
        self.ask_t = None
        self.row = None

    def missing(self):
        return [i for i in range(self.chunks) if i not in self.data]

    def bits(self):
        """The chunks in order, silence where one is missing"""
        size = chunk_bytes(self.mode)
        fb = MODES[self.mode][1]
        out = bytearray()
        for i in range(self.chunks):
            if i in self.data:
                out += self.data[i]
            else:
                n = size
                if i == self.chunks - 1 and self.nbytes is not None:
                    n = max(fb, self.nbytes - size * (self.chunks - 1))
                out += silence_frame(self.mode) * (n // fb)
        return bytes(out)


class Service:
    """Voice memos beside the packet engine. send(bytes) puts a frame in the driver's queue for the radio; store is
    packet_store.Store (the memos table, the commands); folder keeps the memos heard as WAV files"""

    def __init__(self, send, store, folder, now=time.monotonic, wall=time.time, log=print, codec=None):
        self._send, self.store, self.folder, self.now, self.wall, self.log = send, store, folder, now, wall, log
        self.codec = codec if codec is not None else have_codec()
        self.call = None                # ours with its SSID, (call, ssid): the frames' source
        self.out = {}                   # memo number -> Outgoing
        self.sent_frames = {}           # frame bytes -> memo number, for sent()
        self.heard = {}                 # (src text, memo) -> Incoming
        self.finished = {}              # (src text, memo) -> when it was put together
        self.next_memo = int(wall()) & 0xFFFF
        self._events = []
        self._dropped = set()

    # --- setup ---
    def set_call(self, call):
        """The radio's callsign ("ZL1ABC-7"), or None"""
        try:
            self.call = ax25.parse_call(call) if call else None
        except ax25.FrameError:
            self.call = None

    def events(self):
        ev, self._events = self._events, []
        return ev

    def _event(self, what, **kw):
        kw["t"] = self.wall()
        self._events.append((what, kw))

    # --- ours ---
    def start(self, row, bits, via=()):
        """A memo the panel asked to send: its store row (id, peer, mode, ms) and its Codec2 bits. Its frames go to the
        driver's queue at once, in order"""
        if self.call is None:
            raise ValueError("The radio has no callsign: set it in its settings (a DM-32UV's Tools > APRS)")
        dst = (ANYONE, 0) if not row.get("peer") else ax25.parse_call(row["peer"])
        o = Outgoing(row["id"], self.call, dst, self.next_memo, row["mode"], bits, row["ms"], via)
        frames = o.all_frames(ax25.call_text(*self.call))
        air = sum(frame_air_s(f) for f in frames)
        if air > AIR_MAX_S:
            raise ValueError("Too long: about %d s on the air, and the most is %d" % (air, AIR_MAX_S))
        memo = o.memo
        self.next_memo = (self.next_memo + 1) & 0xFFFF
        self.out[memo] = o
        self._queue(o, frames)
        self.store.memo_set(row["id"], state="sending", done=0, total=len(frames), memo=memo)
        return memo

    def _queue(self, o, frames):
        for f in frames:
            self.sent_frames[f] = o.memo
            o.waiting.add(f)
            o.total += 1
            o.air += frame_air_s(f)
            self._send(f)

    def sent(self, data):
        """The driver handed this frame to the radio"""
        memo = self.sent_frames.pop(bytes(data), None)
        o = self.out.get(memo)
        if o is None:
            return
        o.waiting.discard(bytes(data))
        o.sent += 1
        f = ax25.decode(data)
        self._event("frame", dir="tx", text=describe(f), raw=bytes(data).hex())
        m = parse(f.info)
        if m["kind"] == END:
            o.ended_t = self.now()
        if not o.waiting:
            self.store.memo_set(o.row, done=o.total, total=o.total,
                                state="sent" if o.dst[0] == ANYONE else "waiting for an answer")
        else:
            self.store.memo_set(o.row, done=o.sent, total=o.total)

    def refused(self, data, why):
        """The radio wouldn't send this frame. True when it was a memo's: that memo fails, and dropped() gives its other
        frames, for the driver to take out of its queue"""
        memo = self.sent_frames.pop(bytes(data), None)
        o = self.out.pop(memo, None) if memo is not None else None
        if o is None:
            return False
        o.waiting.discard(bytes(data))
        self._dropped = set(o.waiting)
        for f in o.waiting:
            self.sent_frames.pop(f, None)
        self.store.memo_set(o.row, state="failed", error="The radio didn't send it: " + why)
        return True

    def dropped(self):
        d, self._dropped = self._dropped, set()
        return d

    def wants_packet(self):
        """Packet mode has to be on: a memo of ours going, or listening for its station asking for what it missed"""
        return bool(self.out)

    def failed(self, why):
        """Nothing can go now (packet mode off, the radio gone): ours still waiting fail"""
        for memo, o in list(self.out.items()):
            if o.waiting:
                self.store.memo_set(o.row, state="failed", error=why)
                for f in o.waiting:
                    self.sent_frames.pop(f, None)
                del self.out[memo]

    # --- heard ---
    def receive(self, f):
        """A memo frame heard (not ours, through its digipeaters)"""
        m = parse(f.info)
        if m is None:
            return
        src, dst = ax25.call_text(*f.src), tuple(f.dst)
        if m["kind"] == RESEND:
            self._asked(f, m)
            return
        mine = self.call is not None and dst[0] == self.call[0]
        if not (mine or dst[0] == ANYONE):
            return          # for another station: in the monitor only
        key = (src, m["memo"])
        if key in self.finished:
            return          # put together already: what comes now was sent again (for us, or for another station)
        rx = self.heard.get(key)
        now = self.now()
        if rx is None:
            rx = Incoming(src, ax25.call_text(*dst), m["memo"], m["mode"], m["chunks"], now)
            rx.reply_path = ax25.reply_path(f)
            self.heard[key] = rx
            rx.row = self.store.memo_add(dir="in", peer=src, to=rx.dst if mine else "", mode=m["mode"],
                                         state="receiving", total=m["chunks"], ms=0)
        if rx.mode != m["mode"] or rx.chunks != m["chunks"] or rx.row is None:
            return
        rx.last = now
        if m["kind"] == HEADER:
            rx.ms, rx.nbytes, rx.note = m["ms"], m["bytes"], m["note"]
            self.store.memo_set(rx.row, ms=rx.ms, note=rx.note[:200])
        elif m["kind"] == DATA:
            rx.data[m["chunk"]] = m["data"]
            self.store.memo_set(rx.row, done=len(rx.data))
        elif m["kind"] == END:
            rx.ended, rx.crc = True, m["crc"]
        if rx.ended and not rx.missing():
            self._finish(key)

    def _asked(self, f, m):
        o = self.out.get(m["memo"])
        if o is None or self.call is None or tuple(f.dst[:2]) != tuple(self.call) or f.src[0] != o.dst[0] or \
                o.rounds >= ASK_ROUNDS:
            return      # only the station it was for (any SSID of its callsign) asks again, twice at most
        o.rounds += 1
        missing = sorted(set(k for k in m["missing"] if k < len(o.chunks)))
        self.log("Voice memo %d: %s asks again for %d chunks" % (o.memo, ax25.call_text(*f.src), len(missing)))
        # As many as fit the memo's 2.5 minutes on the air, its end frame included
        used = o.air + frame_air_s(o.again([])[0])
        keep = []
        for k in missing:
            t = frame_air_s(o.again([k])[0])
            if used + t > AIR_MAX_S:
                break
            keep.append(k)
            used += t
        if missing and not keep:
            self.log("Voice memo %d: its 2.5 minutes on the air are used, nothing sent again" % o.memo)
            self.store.memo_set(o.row, state="sent", error="Not all of it arrived; its 2.5 minutes on the air are used")
            return
        o.ended_t = None
        self.store.memo_set(o.row, state="sending again", error=None)
        self._queue(o, o.again(keep))

    def _ask(self, key, rx):
        missing = rx.missing()[:ASK_MAX]
        rx.asked += 1
        rx.ask_t = self.now()
        info = _info(RESEND, rx.memo, rx.mode, rx.chunks, bytes([len(missing)]) + struct.pack(">%dH" % len(missing),
                                                                                           *missing))
        data = frame(self.call, ax25.parse_call(rx.src), info, rx.reply_path)
        self._event("frame", dir="tx", text=describe(ax25.decode(data)), raw=data.hex())
        self._send(data)
        self.store.memo_set(rx.row, state="asking again for %d chunks" % len(missing))

    def _finish(self, key):
        rx = self.heard.pop(key)
        self.finished[key] = self.now()
        missing = rx.missing()
        bits = rx.bits()
        damaged = not missing and rx.crc is not None and zlib.crc32(bits) & 0xFFFFFFFF != rx.crc
        if not self.codec:
            self.store.memo_set(rx.row, state="heard, but the Pi has no Codec2 decoder (install codec2)")
            return
        try:
            pcm = decode(bits, rx.mode)
            os.makedirs(self.folder, exist_ok=True)
            name = "heard-%d.wav" % rx.row
            write_wav(os.path.join(self.folder, name), pcm)
        except (OSError, ValueError) as ex:
            self.log("Voice memo heard: couldn't keep it:", ex)
            self.store.memo_set(rx.row, state="failed", error=str(ex))
            return
        ms = len(pcm) * 1000 // (2 * RATE)
        gap = len(missing) * chunk_ms(rx.mode)
        state = "heard" if not missing and not damaged else "damaged" if damaged else \
            "heard, %.1f s missing" % (gap / 1000.0)
        self.store.memo_set(rx.row, state=state, file=name, ms=rx.ms or ms, missing_ms=gap, done=len(rx.data))
        self.log("Voice memo from %s: %s" % (rx.src, state))

    # --- the clock ---
    def tick(self):
        now = self.now()
        for key in [k for k, t in self.finished.items() if now - t >= DONE_KEEP_S]:
            del self.finished[key]
        for key, rx in list(self.heard.items()):
            if rx.ask_t is not None:
                if now - rx.ask_t >= ASK_WAIT_S and now - rx.last >= ASK_WAIT_S / 3:
                    if rx.missing() and rx.asked < ASK_ROUNDS and self.call is not None:
                        self._ask(key, rx)
                    else:
                        self._finish(key)
                elif rx.ended and not rx.missing():
                    self._finish(key)
                continue
            quiet = now - rx.last >= END_WAIT_S
            if not (rx.ended or quiet):
                continue
            if rx.missing() and rx.dst != ANYONE and self.call is not None and rx.asked < ASK_ROUNDS:
                self._ask(key, rx)          # it was for us: ask for what didn't come
            else:
                self._finish(key)
        for memo, o in list(self.out.items()):
            if o.waiting:
                continue
            if o.dst[0] == ANYONE or (o.ended_t is not None and now - o.ended_t >= RESEND_WAIT_S):
                if o.dst[0] != ANYONE:
                    self.store.memo_set(o.row, state="sent" + (", some sent again" if o.rounds else ""))
                del self.out[memo]
