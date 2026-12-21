#!/usr/bin/env python3
# sstv_rx.py - colour SSTV receiver for the Pi: listens to the radio's speaker through the USB sound card and the
# APRS-K1 cable, and keeps every picture it hears, in colour, for the phone panel (tramper_pi.py shows them, live while
# they come in).
#
# Modes: Robot 36 and 72, Martin 1 and 2, Scottie 1, 2 and DX, PD 50, 90, 120 and 180, found by their VIS header.
# Each line's sync pulse is found and a straight line fitted through them, so a sound card or a sender whose clock is a
# little off doesn't slant the picture, and the VIS leader's tone gives a tuning offset (SSB) to take off.
#
#   python3 sstv_rx.py                          the service: arecord from the USB sound card, forever
#   python3 sstv_rx.py --file recording.wav     decode a recording (any rate, mono or stereo) into ./received
#
# Needs numpy and Pillow (python3-numpy, python3-pil). Only listens: it never transmits.

import argparse
import json
import os
import re
import subprocess
import time
import wave

import numpy as np

FS = 12000                  # the frequency track's rate
IN_RATE = 48000             # what arecord is asked for (plughw converts when the card can't)
ASOUND_CARDS = "/proc/asound/cards"     # the sound cards plugged in, by number and ALSA's name for each
F_SYNC, F_BLACK, F_WHITE, F_LEADER = 1200.0, 1500.0, 2300.0, 1900.0


def ms(x):
    return x * FS / 1000.0


class Mode:
    """A mode's line: what each scan is, where it starts in the line (ms) and how long it lasts"""

    def __init__(self, name, vis, width, rows, line_ms, scans, sync_at=0.0, sync_ms=9.0, first_ms=0.0, pairs=False,
                 robot36=False):
        self.name, self.vis, self.width, self.rows = name, vis, width, rows
        self.line_ms, self.scans, self.sync_at, self.sync_ms = line_ms, scans, sync_at, sync_ms
        self.first_ms, self.pairs, self.robot36 = first_ms, pairs, robot36
        self.lines = rows // 2 if pairs else rows      # PD sends two rows a line

    @property
    def seconds(self):
        return (self.first_ms + self.lines * self.line_ms) / 1000.0


def _pd(name, vis, width, rows, scan):
    return Mode(name, vis, width, rows, 22.08 + 4 * scan,
                [("Y0", 22.08, scan), ("RY", 22.08 + scan, scan), ("BY", 22.08 + 2 * scan, scan),
                 ("Y1", 22.08 + 3 * scan, scan)], sync_ms=20.0, pairs=True)


def _martin(name, vis, scan):
    g = 4.862 + 0.572
    return Mode(name, vis, 320, 256, 4.862 + 4 * 0.572 + 3 * scan,
                [("G", g, scan), ("B", g + scan + 0.572, scan), ("R", g + 2 * (scan + 0.572), scan)], sync_ms=4.862)


def _scottie(name, vis, scan):
    b = 1.5 + scan + 1.5
    sync = b + scan
    r = sync + 9.0 + 1.5
    return Mode(name, vis, 320, 256, r + scan, [("G", 1.5, scan), ("B", b, scan), ("R", r, scan)],
                sync_at=sync, first_ms=9.0)


MODES = {m.vis: m for m in [
    Mode("Robot 36", 8, 320, 240, 150.0, [("Y", 12.0, 88.0), ("C", 106.0, 44.0)], robot36=True),
    Mode("Robot 72", 12, 320, 240, 300.0, [("Y", 12.0, 138.0), ("RY", 156.0, 69.0), ("BY", 231.0, 69.0)]),
    _martin("Martin 1", 44, 146.432),
    _martin("Martin 2", 40, 73.216),
    _scottie("Scottie 1", 60, 138.24),
    _scottie("Scottie 2", 56, 88.064),
    _scottie("Scottie DX", 76, 345.6),
    _pd("PD 50", 93, 320, 256, 91.52),
    _pd("PD 90", 99, 320, 256, 170.24),
    _pd("PD 120", 95, 640, 496, 121.6),
    _pd("PD 180", 96, 640, 496, 183.04),
]}


def lowpass(cutoff, rate, taps):
    """A windowed-sinc low-pass filter's taps"""
    n = np.arange(taps) - (taps - 1) / 2.0
    h = np.sinc(2 * cutoff / rate * n) * np.blackman(taps)
    return (h / h.sum()).astype(np.float32)


class Demod:
    """Audio in (int16 at IN_RATE), the tone's frequency out (Hz at FS), one chunk after another"""

    def __init__(self, rate=IN_RATE):
        if rate % FS:
            raise ValueError("audio at a multiple of %d Hz (resample first)" % FS)
        self.rate = rate
        self.dec = rate // FS
        self.h1 = lowpass(3400.0, rate, 31) if self.dec > 1 else None
        self.h2 = lowpass(1050.0, FS, 63)
        self.tail1 = np.zeros(0 if self.h1 is None else len(self.h1) - 1, np.float32)
        self.taken = 0                  # input samples so far (which of them the decimation keeps)
        self.n = 0                      # samples at FS so far (the mixer's phase)
        self.tail2 = np.zeros(len(self.h2) - 1, np.complex64)
        self.last = np.complex64(1)

    def feed(self, pcm):
        x = pcm.astype(np.float32) / 32768.0
        if self.h1 is not None:
            x = np.concatenate([self.tail1, x])
            self.tail1 = x[len(x) - (len(self.h1) - 1):]
            y = np.convolve(x, self.h1, mode="valid")       # one output for each new input sample
            y = y[(-self.taken) % self.dec::self.dec]
            self.taken += len(x) - (len(self.h1) - 1)
        else:
            y = x
        k = np.arange(self.n, self.n + len(y))
        self.n += len(y)
        z = y * np.exp(-2j * np.pi * F_LEADER / FS * k).astype(np.complex64)
        z = np.concatenate([self.tail2, z.astype(np.complex64)])
        self.tail2 = z[len(z) - (len(self.h2) - 1):]
        zr = np.convolve(z.real, self.h2, mode="valid")
        zi = np.convolve(z.imag, self.h2, mode="valid")
        z = (zr + 1j * zi).astype(np.complex64)
        if len(z) == 0:
            return np.zeros(0, np.float32), np.zeros(0, np.float32)
        prev = np.concatenate([[self.last], z[:-1]])
        self.last = z[-1]
        f = F_LEADER + np.angle(z * np.conj(prev)) * FS / (2 * np.pi)
        return f.astype(np.float32), np.abs(z).astype(np.float32)


def _box(x, n):
    """Moving sums of n samples: out[i] = x[i:i+n].sum()"""
    c = np.concatenate([[0.0], np.cumsum(x, dtype=np.float64)])
    return c[n:] - c[:-n]


def find_vis(f, start=0):
    """A VIS header in the frequency track f, starting at index start or later: (mode vis, offset Hz, index where the
    picture starts) or None, and the index the next search can start from"""
    w20 = int(ms(20))
    m20 = _box(f, w20) / w20                 # the mean over 20 ms from each index
    bit = int(ms(30))
    need = int(ms(300)) + bit                # from the start bit's edge to the end of the stop bit, and a little
    lead = int(ms(150))
    i = max(start, lead)
    last = len(f) - need
    if last <= i:
        return None, i
    # The start bit: 1200 Hz (give or take a tuning offset) after 150 ms of the 1900 Hz leader
    cand = np.nonzero((np.abs(m20[i:last] - F_SYNC) < 150) &
                      (np.abs(m20[np.arange(i, last) - lead] - F_LEADER) < 150))[0] + i
    j = 0
    while j < len(cand):
        p = int(cand[j])
        leader = f[p - lead:p - int(ms(5))]
        med = float(np.median(leader))
        off = med - F_LEADER
        if abs(off) > 200 or np.mean(np.abs(leader - med) < 150) < 0.6:
            j += 1
            continue
        # The edge: where the tone first falls below halfway between the leader and the start bit
        mid = F_LEADER + off - 350
        k0 = p - int(ms(25))
        below = np.nonzero(f[k0:p + int(ms(5))] < mid)[0]
        edge = k0 + (int(below[0]) if len(below) else int(ms(25)))
        bits = []
        good = abs(m20[edge + int(ms(5))] - F_SYNC - off) < 80
        for b in range(9):          # 7 data bits LSB first, even parity, then the stop bit
            v = m20[edge + bit * (b + 1) + int(ms(5))] - off
            if b == 8:
                good &= abs(v - F_SYNC) < 80
            elif abs(v - 1100) < 80:
                bits.append(1)
            elif abs(v - 1300) < 80:
                bits.append(0)
            else:
                good = False
        if good and len(bits) == 8 and sum(bits) % 2 == 0:
            vis = sum(b << n for n, b in enumerate(bits[:7]))
            if vis in MODES:
                return (vis, off, edge + bit * 10), edge + bit * 10
        # not a header here: past this candidate's run
        j = int(np.searchsorted(cand, p + int(ms(10))))
    return None, max(i, last)


class Picture:
    """One picture as it comes in: lines placed by their syncs, pixels read off the frequency track"""

    def __init__(self, mode, off, start):
        self.m, self.off = mode, off
        self.t0 = start + ms(mode.first_ms)     # where line 0 starts in the track
        self.period = ms(mode.line_ms)          # samples a line, nominal
        self.syncs = {}                         # line -> where its sync was found (track index)
        self.done = 0                           # lines read so far
        self.missed = 0                         # syncs not found in a row
        self.img = np.zeros((mode.rows, mode.width, 3), np.uint8)
        self.ycc = {}                           # PD / Robot: the lines' Y and chroma rows
        self.chroma = {}                        # Robot 36: line -> ("RY" | "BY", row)
        self.a, self.b = self.t0, self.period   # the fit: line k starts at a + b k

    def predict(self, k):
        return self.a + self.b * k

    def fit(self):
        """The line timing from the syncs found: their offset alone until they span a few lines, then a straight
        line, refitted without the syncs that miss it (a noise burst)"""
        ks = np.array(sorted(self.syncs), float)
        if len(ks) == 0:
            return
        ts = np.array([self.syncs[int(k)] for k in ks]) - ms(self.m.sync_at)
        if ks[-1] - ks[0] < 8:
            self.a = float(np.median(ts - self.b * ks))
            return
        keep = np.ones(len(ks), bool)
        a, b = self.a, self.b
        for _ in range(4):
            if keep.sum() < 3:
                return
            b, a = np.polyfit(ks[keep], ts[keep], 1)
            res = np.abs(ts - (a + b * ks))
            keep = res < max(ms(1.0), 3 * np.median(res[keep]))
        if abs(b / self.period - 1) < 0.02:         # a sound card off by 2 % would be broken, not slow
            self.a, self.b = a, b

    def sync_near(self, f, k):
        """Find line k's sync near where the fit puts it: where it starts in the track, or None"""
        n = int(round(ms(self.m.sync_ms) * self.b / self.period))
        expect = self.predict(k) + ms(self.m.sync_at) * self.b / self.period
        span = ms(20) if len(self.syncs) < 3 else ms(4)
        lo, hi = int(expect - span), int(expect + span) + n
        m = int(ms(2))
        if lo < m or hi + m > len(f):
            return None
        x = np.clip(f[lo - m:hi + m] - self.off, 1100.0, 1700.0)
        # Is there one: most of a sync's length at the sync tone
        g = np.clip((1400.0 - x[m:-m]) / 150.0, 0, 1)
        if _box(g, n).max() < 0.5 * n:
            return None
        # Timed by its end, the step up from the sync tone to the porch: the first line's sync follows the VIS stop
        # bit, the same tone, so only its end marks it. The step's height over 2 ms each side of every place
        c = np.concatenate([[0.0], np.cumsum(x, dtype=np.float64)])
        e = np.arange(m + n // 2, len(x) - m + 1)
        step = (c[e + m] - c[e]) - (c[e] - c[e - m])
        i = int(np.argmax(step))
        frac = 0.0
        if 0 < i < len(step) - 1:
            y0, y1, y2 = step[i - 1], step[i], step[i + 1]
            d = y0 - 2 * y1 + y2
            frac = 0.5 * (y0 - y2) / d if d < 0 else 0.0
        if step[i] < 2 * m * 120.0:                 # a step of 240 Hz or more: the sync ends here
            return None
        return lo - m + e[i] + frac - n

    def read_scan(self, f, cf, k, start_ms, scan_ms):
        """One scan of line k: the mean tone over each pixel, as 0..255"""
        w = self.m.width
        ratio = self.b / self.period
        t = self.predict(k) + (ms(start_ms) + (np.arange(w) + 0.5) * ms(scan_ms) / w) * ratio
        h = ms(scan_ms) / w * ratio / 2
        v = (cum_at(f, cf, t + h) - cum_at(f, cf, t - h)) / (2 * h) - self.off
        # The filter blurs a scan's last 0.4 ms into the tone after it (often a sync, which would tint the right edge):
        # those pixels take the value before them
        edge = int(round(0.4 * w / scan_ms))
        if 0 < edge < w // 8:
            v[-edge:] = v[-edge - 1]
        return np.clip((v - F_BLACK) * (255.0 / (F_WHITE - F_BLACK)), 0, 255)

    def need(self, k):
        """Track samples needed before line k can be read"""
        return int(self.predict(k + 1) + ms(self.m.sync_at) + ms(self.m.sync_ms) + ms(25))

    def read_line(self, f, cf, k):
        m = self.m
        if k not in self.syncs:
            s = self.sync_near(f, k)
            if s is not None:
                self.syncs[k] = s
                self.missed = 0
                self.fit()
            else:
                self.missed += 1
        rows = {}
        for kind, start, scan in m.scans:
            rows[kind] = self.read_scan(f, cf, k, start, scan)
        if m.robot36:
            # The chroma line's separator says which it is: 1500 Hz before R-Y, 2300 Hz before B-Y
            sep_at = self.predict(k) + ms(101.0) * self.b / self.period
            sep = float(np.mean(f[int(sep_at):int(sep_at + ms(3))])) - self.off
            kind = "RY" if sep < F_LEADER else "BY"
            self.chroma[k] = (kind, rows["C"])
            self.ycc[k] = rows["Y"]
            self._robot36_pair(k)
        elif m.pairs:
            for r, y in ((2 * k, rows["Y0"]), (2 * k + 1, rows["Y1"])):
                self.img[r] = ycc_rgb(y, rows["BY"], rows["RY"])
        elif "Y" in rows:
            self.img[k] = ycc_rgb(rows["Y"], rows["BY"], rows["RY"])
        else:
            self.img[k] = np.stack([rows["R"], rows["G"], rows["B"]], axis=1).astype(np.uint8)

    def _robot36_pair(self, k):
        """Robot 36 sends R-Y on one line and B-Y on the next: each line takes the other from its neighbour"""
        for j in (k - 1, k):
            if j < 0 or j not in self.ycc:
                continue
            kind, c = self.chroma[j]
            other = None
            for n in (j - 1, j + 1):
                if n in self.chroma and self.chroma[n][0] != kind:
                    other = self.chroma[n][1]
                    break
            if other is None:
                other = np.full(self.m.width, 128.0)
            ry, by = (c, other) if kind == "RY" else (other, c)
            self.img[j] = ycc_rgb(self.ycc[j], by, ry)


def cum_at(f, cf, x):
    """The track's running sum at fractional positions x (cf[i] is the sum of f[:i])"""
    x = np.clip(x, 0, len(f) - 1e-6)
    i = x.astype(np.int64)
    return cf[i] + (x - i) * f[i]


def ycc_rgb(y, cb, cr):
    """Full-range YCbCr (as JPEG and most SSTV software) to RGB rows"""
    cb, cr = cb - 128.0, cr - 128.0
    rgb = np.stack([y + 1.402 * cr, y - 0.344136 * cb - 0.714136 * cr, y + 1.772 * cb], axis=1)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


class Track:
    """A growing array, filled in place (a picture's minutes of track, a quarter second at a time)"""

    def __init__(self, dtype, cap=1 << 15):
        self.buf = np.zeros(cap, dtype)
        self.n = 0

    @property
    def a(self):
        return self.buf[:self.n]

    def extend(self, x):
        if self.n + len(x) > len(self.buf):
            grown = np.zeros(max(2 * len(self.buf), self.n + len(x)), self.buf.dtype)
            grown[:self.n] = self.buf[:self.n]
            self.buf = grown
        self.buf[self.n:self.n + len(x)] = x
        self.n += len(x)

    def drop(self, k):
        """The first k values go"""
        k = min(k, self.n)
        self.buf[:self.n - k] = self.buf[k:self.n].copy()
        self.n -= k

    def clear(self):
        self.n = 0


class Receiver:
    """The frequency track and the state: listening for a VIS, or reading a picture"""

    KEEP_S = 2.0            # the track kept while listening
    LOST = 15               # syncs missed in a row: the picture has gone

    def __init__(self, rate=IN_RATE, on_start=None, on_line=None, on_end=None):
        self.demod = Demod(rate)
        self.f = Track(np.float32)
        self.cf = Track(np.float64)         # while a picture comes in: the track's running sums, cf[i] = sum f[:i]
        self.search = 0
        self.pic = None
        self.on_start, self.on_line, self.on_end = on_start, on_line, on_end
        self.paused = False

    def feed(self, pcm):
        self.feed_track(self.demod.feed(pcm)[0])

    def feed_track(self, f):
        """The tone's frequency (Hz at FS) as it comes: from the demodulator, or a radio that measured it itself"""
        if self.paused and self.pic is None:
            self.f.clear()
            self.search = 0
            return
        self.f.extend(f)
        if self.pic is None:
            hit, nxt = find_vis(self.f.a, self.search)
            if hit is None:
                drop = max(0, self.f.n - int(ms(self.KEEP_S * 1000)))
                self.f.drop(drop)
                self.search = max(0, nxt - drop)
                return
            vis, off, start = hit
            self.pic = Picture(MODES[vis], off, start)
            self.pic.started = time.time()
            self.cf.clear()
            self.cf.extend([0.0])
            self.cf.extend(np.cumsum(self.f.a, dtype=np.float64))
            if self.on_start:
                self.on_start(self.pic)
        else:
            self.cf.extend(self.cf.buf[self.cf.n - 1] + np.cumsum(f, dtype=np.float64))
        self._read()

    def _read(self):
        p = self.pic
        f, cf = self.f.a, self.cf.a
        while p.done < p.m.lines and len(f) >= p.need(p.done) and p.missed < self.LOST:
            p.read_line(f, cf, p.done)
            p.done += 1
            if self.on_line:
                self.on_line(p)
        if p.done >= p.m.lines or p.missed >= self.LOST:
            self.finish()

    def finish(self):
        """The picture ends: every line read again with the fit of all its syncs, then handed over"""
        p = self.pic
        if p is None:
            return
        self.pic = None
        f = self.f.a
        cf = np.concatenate([[0.0], np.cumsum(f, dtype=np.float64)])
        self.cf.clear()
        if p.missed >= self.LOST:
            # The signal went: the picture ends with the last line of three in a row whose syncs were found (after
            # it, noise can pass for a sync now and then)
            p.done = next((k + 1 for k in range(p.done - 1, 1, -1)
                           if k in p.syncs and k - 1 in p.syncs and k - 2 in p.syncs), 0)
        p.fit()
        done = p.done
        for k in range(done):
            if p.need(k) <= len(f) + ms(30):
                p.read_line(f, cf, k)
        p.complete = done >= p.m.lines
        self.f.drop(min(len(f), int(p.predict(done))) if done else len(f))
        self.search = 0
        if self.on_end:
            self.on_end(p)


def resample(pcm, rate, to=IN_RATE):
    """A recording at another rate, to the receiver's (linear: plenty for tones under 3 kHz at these rates)"""
    if rate == to:
        return pcm
    n = int(len(pcm) * to / rate)
    return np.interp(np.arange(n) * (rate / to), np.arange(len(pcm)), pcm.astype(np.float64)).astype(np.int16)


# --- Files: the received pictures, and what the panel reads -------------------------------------------------------

DATA = os.environ.get("TRAMPER_DATA", "/var/lib/tramper-pi")
RUN = os.environ.get("SSTV_RUN", "/run/sstv-rx")
TX_FLAG = "/run/tramper-pi/sending"     # tramper_pi.py's sender, while it sends: our own picture isn't one heard


class Keeper:
    """Writes the live picture and the finished ones where the panel finds them"""

    def __init__(self, data=DATA, run=RUN, keep=200):
        self.dir = os.path.join(data, "received")
        self.run, self.keep = run, keep
        os.makedirs(self.dir, exist_ok=True)
        os.makedirs(run, exist_ok=True)
        self.last_live = 0.0
        self.status(state="listening")

    def status(self, **kw):
        kw["updated"] = time.time()
        tmp = os.path.join(self.run, "status.json.tmp")
        try:
            with open(tmp, "w") as f:
                json.dump(kw, f)
            os.replace(tmp, os.path.join(self.run, "status.json"))
        except OSError:
            pass

    def _save(self, img, path, size=None, quality=85):
        from PIL import Image
        im = Image.fromarray(img)
        if size:
            im.thumbnail(size)
        tmp = path + ".tmp"
        im.save(tmp, "JPEG" if path.endswith(".jpg") else "PNG", **({"quality": quality} if path.endswith(".jpg") else {}))
        os.replace(tmp, path)

    def start(self, p):
        print(time.strftime("%H:%M:%S"), "Receiving", p.m.name, "(tuning %+.0f Hz)" % p.off, flush=True)
        self.status(state="receiving", mode=p.m.name, lines=0, total=p.m.lines, started=p.started,
                    seconds=round(p.m.seconds))

    def line(self, p):
        now = time.time()
        if now - self.last_live >= 1.0 or p.done == p.m.lines:
            self.last_live = now
            self._save(p.img, os.path.join(self.run, "live.jpg"), quality=80)
            self.status(state="receiving", mode=p.m.name, lines=p.done, total=p.m.lines, started=p.started,
                        seconds=round(p.m.seconds))

    def tags(self, p):
        """A picture's name ending and what its record adds (radio_sstv.py's: come through the radio, sent by it)"""
        return "", {}

    def end(self, p):
        if p.done < p.m.lines // 4:
            print(time.strftime("%H:%M:%S"), p.m.name, "lost after %d lines" % p.done, flush=True)
            self.status(state="listening", last=None)
            return
        rows = p.done * (2 if p.m.pairs else 1)
        img = p.img[:rows] if not p.complete else p.img
        suffix, extra = self.tags(p)
        pid = time.strftime("%Y%m%d-%H%M%S", time.localtime(p.started)) + suffix
        meta = {"id": pid, "mode": p.m.name, "time": p.started, "complete": p.complete, "lines": p.done,
                "total": p.m.lines, "tuning_hz": round(p.off), "clock_ppm": round((p.b / p.period - 1) * 1e6)}
        meta.update(extra)
        self._save(img, os.path.join(self.dir, pid + ".png"))
        self._save(img, os.path.join(self.dir, pid + ".jpg"), size=(360, 360), quality=80)
        with open(os.path.join(self.dir, pid + ".json"), "w") as f:
            json.dump(meta, f)
        print(time.strftime("%H:%M:%S"), "Saved", p.m.name, pid, "complete" if p.complete else "partial", flush=True)
        self.status(state="listening", last=pid)
        self.prune()

    def prune(self):
        ids = sorted(n[:-5] for n in os.listdir(self.dir) if n.endswith(".json"))
        for pid in ids[:-self.keep] if len(ids) > self.keep else []:
            for ext in (".png", ".jpg", ".json"):
                try:
                    os.remove(os.path.join(self.dir, pid + ext))
                except OSError:
                    pass


def sound_card():
    """The USB sound card's ALSA number: the one tramper-usb chose (usb_choice.py: a Pi with other radios' sound cards
    on USB too, which this leaves alone), else the first card that isn't the Pi's own audio or HDMI"""
    try:
        with open(ASOUND_CARDS) as f:
            text = f.read()
    except OSError:
        return None
    import usb_choice
    want = usb_choice.chosen("TRAMPER_SOUND")
    for num, cid, name in re.findall(r"^\s*(\d+)\s+\[([^\]]*)\]:\s*(.*)$", text, re.M):
        if want is not None:
            if cid.strip() in want:
                return num
        elif not re.search(r"bcm2835|vc4|hdmi|headphones", name, re.I):
            return num
    return None


def card_levels(card):
    """A USB sound card's microphone input on at a middle level, and not passed through to its output (the radio's
    microphone). Controls the card doesn't have are left alone"""
    for args in (["Mic", "capture", "60%", "cap"], ["Mic", "playback", "0%", "mute"], ["Auto Gain Control", "off"]):
        try:
            subprocess.run(["amixer", "-q", "-c", card, "sset"] + args, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass


def listen(keeper):
    rx = Receiver(IN_RATE, keeper.start, keeper.line, keeper.end)
    while True:
        card = sound_card()
        if card is None:
            keeper.status(state="no sound card")
            time.sleep(5)
            continue
        card_levels(card)
        proc = subprocess.Popen(["arecord", "-q", "-D", "plughw:%s,0" % card, "-f", "S16_LE", "-r", str(IN_RATE),
                                 "-c", "1", "-t", "raw"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        keeper.status(state="listening", card=card)
        print(time.strftime("%H:%M:%S"), "Listening on card", card, flush=True)
        try:
            while True:
                data = proc.stdout.read(IN_RATE // 4 * 2)      # a quarter second
                if not data:
                    break
                rx.paused = os.path.exists(TX_FLAG)
                rx.feed(np.frombuffer(data, np.int16))
        finally:
            proc.kill()
            proc.wait()
        if rx.pic is not None:
            rx.finish()
        err = proc.stderr.read().decode(errors="replace").strip()
        keeper.status(state="no sound card", error=err[-200:] if err else None)
        print(time.strftime("%H:%M:%S"), "Sound card gone:", err or "end of stream", flush=True)
        time.sleep(3)


def read_wav(path):
    with wave.open(path) as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise SystemExit("16-bit WAV files only")
    pcm = np.frombuffer(raw, np.int16)
    if ch > 1:
        pcm = pcm.reshape(-1, ch)[:, 0]
    return rate, pcm


def main():
    ap = argparse.ArgumentParser(description="Colour SSTV receiver (the radio's speaker through a USB sound card)")
    ap.add_argument("--file", help="decode a 16-bit WAV recording instead of listening")
    ap.add_argument("--out", default=None, help="where pictures go (default: the Pi's received folder, or "
                                                "./received with --file)")
    a = ap.parse_args()
    if a.file:
        rate, pcm = read_wav(a.file)
        pcm = resample(pcm, rate)
        data = a.out or "."
        keeper = Keeper(data, os.path.join(data, "received"))
        rx = Receiver(IN_RATE, keeper.start, keeper.line, keeper.end)
        step = IN_RATE // 4
        for i in range(0, len(pcm), step):
            rx.feed(pcm[i:i + step])
        rx.feed(np.zeros(IN_RATE * 2, np.int16))
        if rx.pic is not None:
            rx.finish()
        return
    listen(Keeper(a.out or DATA))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
