# radio_sstv.py - SSTV through the radio's programming cable (Tramper Nav Basic firmware, its debug link command 0x2A),
# with Tools > SSTV open on the radio: radio_link.py's thread uses these.
#
#   Sending: the picture as the radio's transmitter takes it from a computer. BEGIN's reply lists the mode's scans in
#   the order they go out; each scan's values (0-255: the luminance, a color, or JPEG's color differences) are sent as
#   6 bits, four to three bytes, a few dozen bytes a request, ahead of what goes out. The radio keys, sends and shows the
#   picture going out on its screen; no PTT to hold.
#   Hearing: the radio forwards what its SSTV screen hears and sends as the tone's frequency, measured by the radio
#   (4000 values a second, 32 ms a block): the colour decoder (sstv_rx.py's, past its demodulator) reads the pictures
#   from it and keeps them with the rest, marked as come through the radio.

import struct

import numpy as np

import sstv_rx

SSTV = 0x2A
OP_STATUS, OP_BEGIN, OP_DATA, OP_GO, OP_CANCEL, OP_TRACK = range(6)
OPEN, HOST = 0x01, 0x02
TX_STATES = ["idle", "waiting", "sending", "sent", "stopped", "refused"]
RX_STATES = ["no path", "not FM", "starting", "listening", "picture"]
FROM = {1: "radio", 2: "computer"}
MODE_NAMES = ["Robot 36", "Robot 72", "Martin 1", "Martin 2", "Scottie 1", "Scottie 2", "Scottie DX", "PD 50", "PD 90",
              "PD 120", "PD 180"]
# The panel's modes, as the radio numbers them (sstv_mode_t)
RADIO_MODE = {"robot36": 0, "robot72": 1, "martin1": 2, "martin2": 3, "scottie1": 4, "scottie2": 5, "scottiedx": 6,
              "pd50": 7, "pd90": 8, "pd120": 9, "pd180": 10}
TXS_Y, TXS_R, TXS_G, TXS_B, TXS_RY, TXS_BY, TXS_C = range(7)
DATA_MAX = 59               # bytes a DATA request carries (a request is at most 64)
TRK_VALUES, TRK_BLOCK, TRK_SENT = 128, 136, 0x01
TRK_RATE = 4000             # values a second: 900 Hz + 6.25 Hz x value


def decode_status(d):
    (version, flags, rx_state, rx_mode, picture, end, level, lines, total, tx, tx_mode, tx_from, tx_lines, tx_total,
     misses, wr, rd, stream, ring) = struct.unpack_from("<BBBBBBBHHBBBHHHIIIH", d, 0)
    return {"open": bool(flags & OPEN), "computer": bool(flags & HOST),
            "rx": RX_STATES[rx_state] if rx_state < len(RX_STATES) else str(rx_state),
            "rx_mode": MODE_NAMES[rx_mode] if rx_mode < len(MODE_NAMES) else None, "picture": picture,
            "rx_lines": lines, "rx_total": total, "level": level,
            "tx": TX_STATES[tx] if tx < len(TX_STATES) else str(tx),
            "tx_mode": MODE_NAMES[tx_mode] if tx_mode < len(MODE_NAMES) else None, "tx_from": FROM.get(tx_from),
            "tx_lines": tx_lines, "tx_total": tx_total, "tx_misses": misses,
            "written": wr, "read": rd, "stream": stream, "ring": ring}


def decode_begin(d):
    stream, ring, lines, periods, per, n = struct.unpack_from("<IHHHBB", d, 0)
    scans = [struct.unpack_from("<BBH", d, 13 + 4 * i) for i in range(n)]
    return {"stream": stream, "ring": ring, "lines": lines, "periods": periods, "per": per, "scans": scans}


def callsign(text):
    """What the radio's FSK ID can send: capitals, digits and a few marks, at most 10"""
    out = "".join(c for c in (text or "").upper() if 0x20 <= ord(c) <= 0x5F)
    return out[:10]


def stream(im, layout):
    """The picture (any size: scaled to each scan) as the bytes the radio's transmitter takes, in sending order"""
    from PIL import Image
    rgb = im.convert("RGB")
    lines = layout["lines"]
    planes = {}

    def plane(what, n):
        if (what, n) not in planes:
            img = rgb.resize((n, lines), Image.BILINEAR)
            if what in (TXS_R, TXS_G, TXS_B):
                planes[what, n] = np.asarray(img)[:, :, what - TXS_R]
            else:                                   # JPEG's full-range Y, Cb, Cr: what the radio's patterns use too
                ycc = np.asarray(img.convert("YCbCr"))
                planes[what, n] = ycc[:, :, {TXS_Y: 0, TXS_BY: 1, TXS_RY: 2}[what]]
        return planes[what, n]

    out = bytearray()
    for p in range(layout["periods"]):
        for at, what, n in layout["scans"]:
            line = p * layout["per"] + at
            if what == TXS_C:
                what = TXS_BY if line & 1 else TXS_RY      # Robot 36: one color difference a line, in turn
            q = (plane(what, n)[line].astype(np.uint32) * 63 + 127) // 255
            q = q.reshape(-1, 4)
            word = (q[:, 0] << 18) | (q[:, 1] << 12) | (q[:, 2] << 6) | q[:, 3]
            out += np.stack([word >> 16, (word >> 8) & 0xFF, word & 0xFF], axis=1).astype(np.uint8).tobytes()
    if len(out) != layout["stream"]:
        raise ValueError("the stream came to %d bytes, the radio wants %d" % (len(out), layout["stream"]))
    return bytes(out)


def track_block(b):
    """A forwarded block: (its first value's number, sent by the radio, its frequencies in Hz)"""
    seq, flags = struct.unpack_from("<IB", b, 0)
    return seq, bool(flags & TRK_SENT), 900.0 + 6.25 * np.frombuffer(b, np.uint8, TRK_VALUES, 8).astype(np.float32)


class Up4to12:
    """4000 to 12000 values a second (the colour decoder's rate), linear, carried across blocks"""

    def __init__(self):
        self.prev = None

    def feed(self, f):
        f = np.asarray(f, np.float32)
        if not len(f):
            return f
        prev = f[0] if self.prev is None else self.prev
        x = np.concatenate([[prev], f])
        # three between each value and the next: at 1/3, 2/3 and the value itself
        out = np.empty(3 * len(f), np.float32)
        out[0::3] = x[:-1] + (x[1:] - x[:-1]) / 3.0
        out[1::3] = x[:-1] + 2.0 * (x[1:] - x[:-1]) / 3.0
        out[2::3] = x[1:]
        self.prev = f[-1]
        return out


class Keeper(sstv_rx.Keeper):
    """The pictures read from what the radio forwards: kept with the rest, marked as come through the radio"""

    def __init__(self, data, run):
        super().__init__(data, run)
        self.sent_now = False

    def start(self, p):
        p.sent = self.sent_now
        super().start(p)

    def tags(self, p):
        sent = getattr(p, "sent", False)
        return ("-tx" if sent else ""), {"via": "radio", "sent": sent}


class Hearing:
    """What the radio's SSTV screen hears and sends, decoded on the Pi in colour"""

    GAP = TRK_RATE // 2                 # more missing than this: the picture being read has gone

    def __init__(self, data, run, log):
        self.keeper = Keeper(data, run)
        self.rx = sstv_rx.Receiver(12000, self.keeper.start, self.keeper.line, self.keeper.end)
        self.up = Up4to12()
        self.seq = None
        self.last = 1900.0
        self.log = log

    def blocks(self, data, count):
        for i in range(count):
            seq, sent, f = track_block(data[i * TRK_BLOCK:(i + 1) * TRK_BLOCK])
            if self.seq is not None and seq > self.seq:
                gap = seq - self.seq            # blocks the Pi was too slow for, or a turn to sending
                if gap > self.GAP and self.rx.pic is not None:
                    self.rx.finish()
                self.rx.feed_track(self.up.feed(np.full(min(gap, TRK_RATE), self.last, np.float32)))
            self.seq = seq + TRK_VALUES
            self.keeper.sent_now = sent
            self.last = float(f[-1])
            self.rx.feed_track(self.up.feed(f))

    def stop(self):
        """The forwarding ended (the screen closed, the cable out): the picture being read, as far as it came"""
        if self.rx.pic is not None:
            self.rx.finish()
        self.seq = None
        self.keeper.status(state="off")
