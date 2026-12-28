# tlink.py - the 70 cm link's data side, as the Pi runs it through the radio on the cable (radio_tlink.py drives the
# radio's LINK command with it; link_store.py keeps what the panel shows).
#
# The link (the firmware's docs/spec/link-data.md, and the air protocol in the T-Deck firmware's docs/air-link.md) is a
# 70 cm channel shared by radios of several speeds. Every transmission opens with a short header on the calling level,
# which every radio hears: who sends, to whom, how fast the blocks that follow are, and the fastest level the sender
# has. The receiver's acknowledgement says which blocks came and names the level it wants next. So nobody has to say
# "I'm slow": a DM-32UV's headers say its top level is the shared level (1 kbit/s through its FM audio path) and it is
# only ever sent that; two LilyGO radios step up to 15 kbit/s between themselves.
#
# The radio does what has to be quick: it takes the DATA bursts sent to its callsign, acknowledges each at once, and
# hands the Pi every header it hears and those bursts' blocks. This file is the rest: a message (a text, a file) cut
# into blocks and bursts, sent again where the other radio's acknowledgement says a block didn't come, given up after
# MAX_TRIES bursts with nothing new acknowledged; and the blocks heard put back together into messages.
#
# Time on the air: a burst is 4 blocks at most (under 5 s), then the radio listens. One message's bursts, repeats
# included, add up to AIR_MAX_S at most: a message that couldn't fit even with nothing lost is refused when it is
# queued, and one that runs out through repeats stops by itself.
#
# A message's bytes, by its type:
#   text (5)   UTF-8
#   file (4)   version 1, the name's length (1 byte), the name (UTF-8, 60 bytes at most), the CRC-32 of the content
#              (4 bytes, little endian), the content
# Nothing here is encrypted or obscured, and every header carries both callsigns in plain text.

import binascii
import os
import random
import struct
import time

L_SHARED = 0
# The levels: what a radio's "top" in a header means for the panel (name, bit/s as the user sees it moved)
LEVELS = (("1 kbit/s (FM radio)", 1000), ("LoRa 0.3 kbit/s", 290), ("LoRa 0.9 kbit/s", 900), ("LoRa 2.6 kbit/s", 2600),
          ("4.8 kbit/s", 4800), ("9.6 kbit/s", 9600), ("15 kbit/s", 15000),
          # ... and those that only LilyGO radios have between themselves
          ("LoRa 0.16 kbit/s", 160), ("LoRa 0.09 kbit/s", 90), ("LoRa 0.05 kbit/s", 50), ("LoRa 0.02 kbit/s", 24),
          ("38 kbit/s", 38400), ("100 kbit/s", 100000), ("300 kbit/s", 300000))
K_DATA, K_UI, K_ACK = 1, 2, 3
PT_AX25, PT_MAIL, PT_OBJECT, PT_FILE, PT_TEXT = 1, 2, 3, 4, 5
CALL_ALL = "QST"
HZ_DEFAULT = 432650000      # the link's channel until set: New Zealand's band plan's packet and data frequency
HZ_MIN, HZ_MAX = 430000000, 440000000   # the 70 cm band
HZ_STEP = 12500             # the panel's tuning step
BLEN_MAX = 127              # a block's bytes on the air at the shared level, at most
OVER = 9 + 2 + 16           # ... of them its head, CRC and Reed-Solomon parity
CAP = BLEN_MAX - OVER       # ... so 100 of data
BLEN_MIN = OVER + 1
BURST_BLOCKS = 4            # the radio's burst (its POLL says it)
FIRST_BLOCKS = 2            # a station not yet heard from gets a short burst first
MAX_MSG = 256 * 1024        # the link's longest message
AIR_MAX_S = 150.0           # one message of ours on the air, all its bursts told: 2 min 30 s, the most the owner allows
AIR_MAX_TEXT = "2 min 30 s"
LEADIN_S = 0.3              # a burst's lead-in as the radio sends it (its TX delay)
MAX_TRIES = 6               # bursts in a row with nothing new acknowledged: the message has failed
ACK_WAIT_S = 3.0            # the other radio's acknowledgement comes within this of our burst's end, or not at all
RETRY_S = (1.0, 3.0)        # then the burst goes again after a wait in this range
RADIO_WAIT_S = 30.0         # the radio says how a burst it took ended within this (a busy channel: 10 s), or it is lost
PARTIAL_S = 600.0           # a message with blocks missing this long after its last one is dropped
DONE_S = 300.0              # a message delivered is known this long: its blocks sent again are not a new one
PARTIALS = 4                # messages put together at a time
FLAG_RETRY = 1
FILE_VERSION = 1
NAME_MAX = 60
REC_HEADER, REC_BLOCK = ord("H"), ord("B")

QUEUED, SENDING, DELIVERED, SENT, FAILED = "queued", "sending", "delivered", "sent", "failed"


def level_name(level):
    return LEVELS[level][0] if 0 <= level < len(LEVELS) else "level %d" % level


def norm_call(call):
    """A callsign as the link carries it: upper case, an SSID of 0 left off. ValueError when it can't carry it"""
    c = str(call or "").strip().upper()
    base, _, ssid = c.partition("-")
    if ssid in ("", "0"):
        c = base
    elif not (ssid.isdigit() and 1 <= int(ssid) <= 15):
        raise ValueError("An SSID is a number from 1 to 15")
    if not (1 <= len(base) <= 6) or not all(ch.isalnum() and ch.isascii() for ch in base):
        raise ValueError("A callsign is up to 6 letters and digits, with an SSID like -7 if it has one")
    return c


def pack_file(name, content):
    nb = clean_name(name).encode("utf-8")
    while len(nb) > NAME_MAX:                   # whole characters off the end, the extension kept where there is one
        stem, dot, ext = nb.decode("utf-8", "ignore").rpartition(".")
        nb = ((stem[:-1] + dot + ext) if dot and len(stem) > 1 else nb.decode("utf-8", "ignore")[:-1]).encode("utf-8")
    return bytes([FILE_VERSION, len(nb)]) + nb + struct.pack("<I", binascii.crc32(content) & 0xFFFFFFFF) + bytes(content)


def unpack_file(data):
    """(name, content) of a file message. ValueError when it isn't one, or its content isn't what was sent"""
    if len(data) < 6 or data[0] != FILE_VERSION or len(data) < 6 + data[1]:
        raise ValueError("not a file as this version sends them")
    n = data[1]
    name = clean_name(bytes(data[2:2 + n]).decode("utf-8", "replace"))
    (crc,) = struct.unpack_from("<I", data, 2 + n)
    content = bytes(data[6 + n:])
    if binascii.crc32(content) & 0xFFFFFFFF != crc:
        raise ValueError("the file's check doesn't match: it didn't arrive whole")
    return name, content


def clean_name(name):
    """A file's name with nothing of a path or a control character in it"""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '/:*?"<>|').strip().lstrip(".")
    return name or "file"


def parse_records(d):
    """READ's reply after the status byte: the radio's records in order, as ("H", header) and ("B", block) pairs"""
    out, at = [], 1
    for _ in range(d[0]):
        kind, n = d[at], d[at + 1]
        p = bytes(d[at + 2:at + 2 + n])
        if len(p) != n:
            raise IndexError("a record cut short")
        at += 2 + n
        if kind == REC_HEADER and n >= 30:
            out.append(("H", {"kind": p[0], "level": p[1], "top": p[2], "nblk": p[3], "blen": p[4], "burst": p[5],
                              "flags": p[6], "bitmap": p[7] | p[8] << 8, "rssi": p[9],
                              "src": p[10:20].split(b"\0")[0].decode("ascii", "replace"),
                              "dst": p[20:30].split(b"\0")[0].decode("ascii", "replace")}))
        elif kind == REC_BLOCK and n >= 12 and n == 12 + p[11]:
            out.append(("B", {"idx": p[0], "burst4": p[1], "msg": p[2], "ptype": p[3], "mflags": p[4],
                              "offset": p[5] | p[6] << 8 | p[7] << 16, "total": p[8] | p[9] << 8 | p[10] << 16,
                              "data": p[12:]}))
    return out


def encode_slot(idx, msg, ptype, offset, total, data, mflags=0):
    """A block as the radio's staging area takes it (its slot: 10 bytes, then the data)"""
    return bytes([idx, msg, (ptype & 15) | (mflags & 15) << 4, offset & 255, offset >> 8 & 255, offset >> 16 & 255,
                  total & 255, total >> 8 & 255, total >> 16 & 255, len(data)]) + bytes(data)


def image_type(data):
    """The MIME type of a picture a browser shows, by how its bytes begin; None for anything else"""
    d = bytes(data[:16])
    if d[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP":
        return "image/webp"
    if d[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def burst_air_s(nblk, blen, leadin_s=LEADIN_S):
    """A burst of ours on the air at the shared level: the lead-in, the header, its blocks (2000 chips a second, a
    block of blen bytes behind 64 chips of preamble and sync)"""
    return leadin_s + (32 + 16 * 24) / 2000.0 + nblk * (64 + 16 * blen) / 2000.0


def least_air_s(nbytes, blocks=BURST_BLOCKS, first=None):
    """The least time nbytes are on the air: every block once, in a short first burst and then full ones (a burst's
    blocks are all as long as its longest)"""
    first = min(blocks, FIRST_BLOCKS) if first is None else first
    nblocks = max(1, -(-nbytes // CAP))
    last = nbytes - (nblocks - 1) * CAP
    t, at, n = 0.0, 0, first
    while at < nblocks:
        k = min(n, nblocks - at)
        alone = k == 1 and at == nblocks - 1        # the last block by itself: only as long as it needs
        t += burst_air_s(k, max(BLEN_MIN, last + OVER) if alone else BLEN_MAX)
        at, n = at + k, blocks
    return t


def mail_air_s(nbytes):
    """A mail frame of nbytes on the air as one message of the link, to a station the radio has heard: its bursts,
    every block once. A burst sent again adds to it (the driver tells the mail service what a frame really took)"""
    return least_air_s(nbytes, BURST_BLOCKS, BURST_BLOCKS)


OUT_OF_AIR = "Stopped: out of time on the air"      # a message given less than a message's full time, and it wasn't enough
MAIL_FRAME_S = 7.0          # a full mail frame of theirs, at the most: its burst on the air (some 3.7 s), our radio's
                            # acknowledgement and the turn-arounds, and the gap to the next


def air_s(nbytes, blocks=BURST_BLOCKS, leadin_s=0.3):
    """About how long nbytes take on the shared level between two radios that both go through their FM audio: each
    burst (its lead-in, header and blocks at 2000 chips a second), the acknowledgement and the turn-arounds"""
    nblocks = max(1, -(-nbytes // CAP))
    bursts = -(-nblocks // blocks)
    block_s = (32 + 32 + 16 * BLEN_MAX) / 2000.0
    header_s = (32 + 16 * 24) / 2000.0
    return nblocks * block_s + bursts * (leadin_s + header_s + 0.2 + 0.2 + header_s + 0.5)


class _Out:
    def __init__(self, handle, dst, ptype, data, reliable, air_max=AIR_MAX_S):
        self.handle, self.dst, self.ptype, self.data, self.reliable = handle, dst, ptype, bytes(data), reliable
        self.air_max = min(air_max, AIR_MAX_S)      # its bursts on the air at the most, those sent again included
        self.nblocks = max(1, -(-len(self.data) // CAP))
        self.todo = list(range(self.nblocks))       # the blocks not acknowledged yet (reliable) or not sent yet (UI)
        self.sent = set()                           # blocks that have been on the air
        self.tries = 0
        self.msg = None
        self.state = QUEUED
        self.air_s = 0.0                            # its bursts on the air so far


class Engine:
    """The link's messages in and out. Nothing here touches the radio: radio_tlink.Driver hands it the radio's
    records (records()), asks it for the next burst (next_burst()), and tells it how that burst went (burst_taken(),
    burst_result()). What happened comes back from events()"""

    def __init__(self, now=time.monotonic, blocks=BURST_BLOCKS, rand=random.random):
        self.now, self.blocks, self.rand = now, blocks, rand
        self.mycall = ""
        self.out = []
        self.burst = None           # ours with the radio or on the air: {"no", "out", "blocks", "state", "t"}
        self.wait_until = 0.0       # no burst before this (a retry's wait)
        self.next_msg = int(rand() * 256) & 255
        self.next_no = int(rand() * 256) & 255
        self.next_handle = 1
        self.asm = {}               # (src, msg) -> the message being put together
        self.done = {}              # (src, msg, total) -> when it was delivered
        self.peers = {}             # call -> {"top", "level", "t", "acked"}
        self.ctx = None             # the header the blocks that follow belong to
        self._events = []

    # --- our side ---
    def set_call(self, call):
        try:
            self.mycall = norm_call(call) if call else ""
        except ValueError:
            self.mycall = ""

    def send(self, dst, ptype, data, reliable=True, air_max=None):
        """Queue a message; its handle. ValueError when the link can't carry it. air_max: less time on the air for
        it than the time any message has, AIR_MAX_S (a mail frame: what its check-in has left)"""
        dst = norm_call(dst)
        if not data or len(data) > MAX_MSG:
            raise ValueError("A message is 1 byte to %d KB" % (MAX_MSG // 1024))
        if dst == CALL_ALL:
            reliable = False        # to everyone: nobody acknowledges it
        least = least_air_s(len(data), self.blocks, None if reliable else self.blocks)
        if least > AIR_MAX_S:
            raise ValueError("That would be %d s on the air: %s is the most for one message" % (round(least), AIR_MAX_TEXT))
        o = _Out(self.next_handle, dst, ptype, data, reliable, AIR_MAX_S if air_max is None else air_max)
        self.next_handle += 1
        self.out.append(o)
        return o.handle

    def cancel(self, handle, why="Stopped"):
        for o in list(self.out):
            if o.handle == handle:
                self._end(o, FAILED, why)

    def stop_all(self, why):
        for o in list(self.out):
            self._end(o, FAILED, why)

    def busy(self):
        return bool(self.out) or self.burst is not None

    def events(self):
        ev, self._events = self._events, []
        return ev

    def _end(self, o, state, error=None):
        if o in self.out:
            self.out.remove(o)
        if self.burst is not None and self.burst["out"] is o:
            self.burst = None
        o.state = state
        self._progress(o, state, error)

    def _progress(self, o, state, error=None):
        done = (o.nblocks - len(o.todo)) * CAP
        self._events.append(("progress", o.handle, state, min(done, len(o.data)), len(o.data), error,
                             round(o.air_s, 1)))

    def next_burst(self):
        """The burst to hand the radio now, or None: {"kind", "dst", "no", "flags", "blen", "slots"}"""
        if self.burst is not None or not self.out or not self.mycall or self.now() < self.wait_until:
            return None
        o = self.out[0]
        if o.msg is None:
            o.msg = self.next_msg
            self.next_msg = (self.next_msg + 1) & 255
        peer = self.peers.get(o.dst)
        n = self.blocks if not o.reliable or (peer and peer.get("acked")) else min(self.blocks, FIRST_BLOCKS)
        picked = o.todo[:n]
        parts = [o.data[k * CAP:(k + 1) * CAP] for k in picked]
        blen = BLEN_MAX if any(len(p) == CAP for p in parts) else max(len(p) for p in parts) + OVER
        air = burst_air_s(len(picked), blen)
        if o.air_s + air > o.air_max + 1e-9:
            self._end(o, FAILED, "Stopped: the rest wouldn't fit in %s on the air" % AIR_MAX_TEXT
                      if o.air_max >= AIR_MAX_S else OUT_OF_AIR)
            return None
        slots = [encode_slot(i, o.msg, o.ptype, k * CAP, len(o.data), p) for i, (k, p) in enumerate(zip(picked, parts))]
        no = self.next_no
        self.next_no = (self.next_no + 1) & 255
        flags = FLAG_RETRY if any(k in o.sent for k in picked) else 0
        self.burst = {"no": no, "out": o, "blocks": picked, "state": "radio", "t": self.now(), "air_s": air}
        if o.state == QUEUED:
            o.state = SENDING
            self._progress(o, SENDING)
        return {"kind": K_DATA if o.reliable else K_UI, "dst": o.dst, "no": no, "flags": flags, "blen": blen,
                "slots": slots}

    def burst_refused(self, why):
        """The radio didn't take the burst at all (no callsign, not a burst): the message can't go"""
        if self.burst is not None:
            self._end(self.burst["out"], FAILED, why)

    def burst_taken(self):
        if self.burst is not None:
            self.burst.update(state="air", t=self.now())

    def burst_result(self, sent):
        """The radio said how the burst it took ended: on the air, or not (the channel stayed busy, a key pressed)"""
        b = self.burst
        if b is None or b["state"] != "air":
            return
        o = b["out"]
        if not sent:
            self._no_progress(o, "The radio couldn't send: the channel stayed busy")
            return
        self._went(b)
        if o.reliable:
            b.update(state="ack", t=self.now())
            return
        o.todo = [k for k in o.todo if k not in b["blocks"]]     # to everyone: each block goes once
        self.burst = None
        if not o.todo:
            self._end(o, SENT)
        else:
            self._progress(o, SENDING)

    @staticmethod
    def _went(b):
        """The burst has been on the air: its blocks, and its time against the message's own (once)"""
        o = b["out"]
        o.sent.update(b["blocks"])
        o.air_s += b.pop("air_s", 0.0)

    def _no_progress(self, o, why):
        self.burst = None
        o.tries += 1
        if o.tries >= MAX_TRIES:
            self._end(o, FAILED, why)
        else:
            self.wait_until = self.now() + RETRY_S[0] + (RETRY_S[1] - RETRY_S[0]) * self.rand()

    def tick(self):
        now = self.now()
        b = self.burst
        if b is not None and b["state"] == "ack" and now - b["t"] > ACK_WAIT_S:
            self._no_progress(b["out"], "%s didn't acknowledge it" % b["out"].dst)
        elif b is not None and b["state"] in ("radio", "air") and now - b["t"] > RADIO_WAIT_S:
            self._no_progress(b["out"], "The radio never said how the burst went")
        for key in [k for k, a in self.asm.items() if now - a["t"] > PARTIAL_S]:
            del self.asm[key]
        for key in [k for k, t in self.done.items() if now - t > DONE_S]:
            del self.done[key]

    # --- what the radio heard ---
    def records(self, recs):
        for kind, r in recs:
            if kind == "H":
                self._header(r)
            elif kind == "B":
                self._block(r)

    def _header(self, h):
        now = self.now()
        src = h["src"].upper()
        self.ctx = h
        if not src:
            return
        p = self.peers.setdefault(src, {"top": h["top"], "level": L_SHARED, "t": now, "acked": False})
        p.update(top=h["top"], t=now)
        if h["kind"] != K_ACK:
            return
        p["level"] = h["level"]         # the level it asks for next: for a radio that had more than one
        # The acknowledgement of the burst the radio has from us. It can be read from the radio before the radio's POLL
        # says the burst has ended (the other radio answers a quarter second after it): it is the proof that it went
        b = self.burst
        if b is None or b["state"] not in ("air", "ack") or h["dst"].upper() != self.mycall or \
                src != b["out"].dst or h["burst"] != b["no"]:
            return
        o = b["out"]
        self._went(b)
        p["acked"] = True
        got = [k for i, k in enumerate(b["blocks"]) if h["bitmap"] >> i & 1]
        o.todo = [k for k in o.todo if k not in got]
        self.burst = None
        if not o.todo:
            self._end(o, DELIVERED)
        elif got:
            o.tries = 0
            self._progress(o, SENDING)
        else:
            self._no_progress(o, "%s heard the burst but none of its blocks" % o.dst)

    def _block(self, b):
        h = self.ctx
        if h is None or h["kind"] not in (K_DATA, K_UI):
            return
        src, total, off, data = h["src"].upper(), b["total"], b["offset"], b["data"]
        if not src or total == 0 or total > MAX_MSG or off + len(data) > total or not data:
            return
        now = self.now()
        if (src, b["msg"], total) in self.done:
            return                      # delivered already: its acknowledgement was lost, the blocks came again
        key = (src, b["msg"])
        a = self.asm.get(key)
        if a is None or a["total"] != total or a["ptype"] != b["ptype"]:
            if a is None and len(self.asm) >= PARTIALS:
                del self.asm[min(self.asm, key=lambda k: self.asm[k]["t"])]
            a = self.asm[key] = {"total": total, "ptype": b["ptype"], "buf": bytearray(total), "have": [],
                                 "dst": h["dst"].upper(), "t": now}
        a["t"] = now
        a["buf"][off:off + len(data)] = data
        a["have"] = _merge(a["have"], off, off + len(data))
        self._events.append(("receiving", src, b["msg"], sum(e - s for s, e in a["have"]), total, a["ptype"]))
        if a["have"] == [(0, total)]:
            del self.asm[key]
            self.done[(src, b["msg"], total)] = now
            self._events.append(("deliver", src, a["dst"], a["ptype"], bytes(a["buf"]), b["msg"]))

    def peer_list(self, max_age_s=3600.0):
        now = self.now()
        return [{"call": c, "top": p["top"], "level": p["level"], "age": round(now - p["t"]), "name": level_name(p["top"])}
                for c, p in sorted(self.peers.items(), key=lambda kv: -kv[1]["t"]) if now - p["t"] <= max_age_s]


def _merge(ranges, s, e):
    out, placed = [], False
    for a, b in ranges:
        if b < s:
            out.append((a, b))
        elif e < a:
            if not placed:
                out.append((s, e))
                placed = True
            out.append((a, b))
        else:
            s, e = min(a, s), max(b, e)
    if not placed:
        out.append((s, e))
    return sorted(out)
