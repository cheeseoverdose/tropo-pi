# radio_voice.py - voice memos on FM through the radio's programming cable (Tramper Nav Basic firmware, its debug link
# command 0x2C VOICE): radio_link.py's thread uses these.
#
#   The recording is made ready for FM here: 6 kHz, the voice band, a little compression so it carries, its peaks at
#   89 % of full scale (60 % on a 12.5 kHz channel), then IMA ADPCM at 4 bits a sample (3000 bytes a second). The radio
#   takes it a few dozen bytes a request, ahead of what goes out (BEGIN, DATA, GO), keys the channel it is on with its
#   own transmit checks (FM, an amateur band, its power and time-out), plays it, and sends its callsign in Morse after
#   it. PTT on the radio, or CANCEL, stops it. The radio refuses anything that would be on the air longer than 2 minutes.

import struct
import subprocess

VOICE = 0x2C
OP_STATUS, OP_BEGIN, OP_DATA, OP_GO, OP_CANCEL = range(5)
BEGUN, ON_AIR, NARROW = 0x01, 0x02, 0x04
DATA_MAX = 59               # bytes a DATA request carries (a request is at most 64)
RATE = 6000                 # the stream's samples a second, two to a byte
AIR_MAX_S = 120             # the most the radio puts on the air for one

STATES = ["idle", "waiting", "sending", "sending its ID", "sent", "stopped", "refused"]
WHY = ["", "cancelled", "PTT on the radio stopped it", "the Pi fell behind", "the Pi stopped sending it",
       "it ran past its time limit", "the channel stayed busy", "the radio isn't on an FM channel",
       "the radio is scanning", "the radio has no way to play it", "the channel isn't in an amateur band",
       "the radio has no callsign set (its name)", "it's longer than the channel's time-out", "the radio may not "
       "transmit on this channel"]
WHY_BUSY = 6
DENY = {1: "the channel is receive only", 2: "the frequency is outside the radio's bands",
        4: "the channel has no transmit frequency", 13: "transmit inhibit is on", 14: "the battery is too low",
        15: "the air band is receive only", 16: "the broadcast band is receive only",
        18: "a hardware option isn't set yet", 19: "the transmitter refused"}

STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
         107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
         876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428,
         4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
         22385, 24623, 27086, 29794, 32767)
INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)


def decode_status(d):
    (version, flags, state, why, deny, serial, wr, rd, total, played, silence, ring, rate, max_s, cwhy, cdeny, chz,
     tot, n) = struct.unpack_from("<BBBBBHIIIIIHHHBBIHB", d, 0)
    return {"version": version, "begun": bool(flags & BEGUN), "on_air": bool(flags & ON_AIR),
            "narrow": bool(flags & NARROW), "state": STATES[state] if state < len(STATES) else str(state),
            "why": why, "deny": deny, "serial": serial, "written": wr, "read": rd, "stream": total,
            "played_ms": played, "silence_ms": silence, "ring": ring, "rate": rate, "max_s": max_s,
            "channel_why": cwhy, "channel_deny": cdeny, "channel_hz": chz, "timeout_s": tot,
            "call": d[42:42 + n].decode("ascii", "replace")}


def why_text(why, deny=0):
    """What stopped a memo, or keeps the channel from taking one, in words"""
    if why == len(WHY) - 1 and deny in DENY:
        return "The radio may not transmit on this channel: " + DENY[deny]
    text = WHY[why] if 0 < why < len(WHY) else "the radio said no (%d)" % why
    return text[:1].upper() + text[1:]


def channel_ok(st):
    """The channel takes a memo now, or once it is clear"""
    return st["channel_why"] in (0, WHY_BUSY)


def prepare(wav, narrow=False):
    """The recording as the radio plays it: 6 kHz 16-bit samples, the voice band, compressed a little, peaks at 89 %
    of full scale (60 % on a 12.5 kHz channel, whose deviation is half)"""
    import numpy as np
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", wav, "-af",
                          "highpass=f=250,lowpass=f=2800,acompressor=threshold=0.1:ratio=3:attack=10:release=100:makeup=2",
                          "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"], check=True, capture_output=True,
                         timeout=120).stdout
    x = np.frombuffer(out, dtype="<i2").astype(np.float64)
    peak = np.max(np.abs(x)) if len(x) else 0.0
    if peak > 0:
        x *= (0.60 if narrow else 0.89) * 32767.0 / peak
    return np.clip(np.round(x), -32768, 32767).astype(np.int16)


def encode(samples):
    """IMA ADPCM (the IMA's 1992 recommended practice), 4 bits a sample, low nibble first, from silence: the stream the
    radio decodes (core/hostvoice/ima_adpcm.c)"""
    pred, index = 0, 0
    out = bytearray((len(samples) + 1) // 2)
    steps, table = STEPS, INDEX
    for i, x in enumerate(int(v) for v in samples):
        step = steps[index]
        diff = x - pred
        code = 0
        if diff < 0:
            code = 8
            diff = -diff
        delta = step >> 3
        if diff >= step:
            code |= 4
            diff -= step
            delta += step
        if diff >= step >> 1:
            code |= 2
            diff -= step >> 1
            delta += step >> 1
        if diff >= step >> 2:
            code |= 1
            delta += step >> 2
        pred = pred - delta if code & 8 else pred + delta
        pred = 32767 if pred > 32767 else -32768 if pred < -32768 else pred
        index += table[code & 7]
        index = 0 if index < 0 else 88 if index > 88 else index
        if i & 1:
            out[i >> 1] |= code << 4
        else:
            out[i >> 1] = code
    return bytes(out)


def decode(data, n=None):
    """The samples a stream gives (for the tests): the radio's decoder"""
    pred, index = 0, 0
    out = []
    for i in range(2 * len(data) if n is None else n):
        code = data[i >> 1] >> 4 if i & 1 else data[i >> 1] & 15
        step = STEPS[index]
        delta = step >> 3
        if code & 4:
            delta += step
        if code & 2:
            delta += step >> 1
        if code & 1:
            delta += step >> 2
        pred = pred - delta if code & 8 else pred + delta
        pred = 32767 if pred > 32767 else -32768 if pred < -32768 else pred
        index = min(88, max(0, index + INDEX[code & 7]))
        out.append(pred)
    return out


def air_s(stream_bytes):
    """About how long a stream takes on the air with the key-up, the gap and a callsign's ID"""
    return stream_bytes * 2 / RATE + 0.15 + 0.5 + 4.0
