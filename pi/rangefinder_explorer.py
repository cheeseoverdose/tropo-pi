#!/usr/bin/env python3
# rangefinder_explorer.py - find out what a Bluetooth LE rangefinder sends, so the Pi can take its range and angle for
# the radio's ballistic calculator (Element Optics' HELIX 1500 was found out so, and rangefinder.py reads it; their
# TITAN 3K's Bluetooth isn't published either). Run it on the Pi, the rangefinder switched on beside it, and the Pi's
# own reader stopped (it holds a rangefinder it knows while connected):
#
#   sudo systemctl stop tramper-rangefinder
#   sudo python3 /opt/tramper-pi/rangefinder_explorer.py
#   sudo systemctl start tramper-rangefinder             (afterwards)
#
# 1. It lists the Bluetooth LE devices it hears for 15 seconds: pick the rangefinder.
# 2. It connects (if the rangefinder asks to pair, type the code it shows), lists its services and characteristics,
#    reads what can be read and listens to everything that notifies. It never writes to the rangefinder, but to ask
#    for its notifications.
# 3. Range a target, then type what the rangefinder showed, the range and the angle ("412.5 -8"): it looks for those
#    numbers in what came in, in the usual encodings, and after a few targets says where they are.
# Everything goes to the screen and to a file: in /var/lib/tramper-pi/rangefinder on the Pi, else here.
#
# Close the Element Ballistics app on your phone first (or turn the phone's Bluetooth off) and keep a HYPR-7 off: a
# rangefinder may take one connection at a time.
#
#   --address AA:BB:CC:DD:EE:FF   the rangefinder (no list)
#   --scan 15                     seconds to look
#   --adverts                     don't connect: watch only what it advertises

import argparse
import asyncio
import math
import os
import queue
import re
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ble_agent  # noqa: E402

HINTS = ("titan", "helix", "element", "elm", "lrf", "range", "rf")     # names a rangefinder may advertise
YARD = 0.9144
OUT_DIR = "/var/lib/tramper-pi/rangefinder"


# --- Where a number is: the decoding -------------------------------------------------------------------------------

def _ints(b, at):
    """(encoding, value) for the integers starting at `at`: 8 to 32 bits, both byte orders, signed and not"""
    out = []
    for n in (1, 2, 3, 4):
        if at + n > len(b):
            break
        chunk = bytes(b[at:at + n])
        for order in (("little", "le"), ("big", "be")) if n > 1 else (("little", ""),):
            out.append(("u%d%s" % (8 * n, order[1]), int.from_bytes(chunk, order[0])))
            out.append(("i%d%s" % (8 * n, order[1]), int.from_bytes(chunk, order[0], signed=True)))
    return out


def _floats(b, at):
    out = []
    for fmt, name in (("<f", "f32le"), (">f", "f32be"), ("<d", "f64le"), (">d", "f64be")):
        if at + struct.calcsize(fmt) <= len(b):
            v = struct.unpack_from(fmt, bytes(b), at)[0]
            if math.isfinite(v) and abs(v) < 1e7:
                out.append((name, v))
    return out


def _bcd(b, at):
    """Packed BCD, 2 to 4 bytes: 0x04 0x12 0x50 is 41250"""
    out, digits = [], ""
    for n, x in enumerate(bytes(b[at:at + 4]), 1):
        if x >> 4 > 9 or x & 15 > 9:
            break
        digits += "%d%d" % (x >> 4, x & 15)
        if n >= 2:
            out.append(("bcd%d" % (8 * n), int(digits)))
    return out


def tolerance(decimals):
    """Half the screen's last digit and a little: the rangefinder may round what it sends otherwise"""
    return 0.5 * 10 ** -decimals + 0.05


def targets(kind, value, tol, unit="m"):
    """What a number may be sent as: [(label, value, tolerance, scales)]. A distance ("range", or "level", the
    horizontal distance) in the unit shown or the other; an angle in degrees (or degrees + 90, or without its sign,
    the sign elsewhere), its cosine or radians"""
    if kind in ("range", "level"):
        other, k = ("yd", 1 / YARD) if unit == "m" else ("m", YARD)
        return [(unit, value, tol, (1, 10, 100, 1000)), (other, value * k, tol * k, (1, 10, 100, 1000))]
    rad = math.radians(value)
    tol_rad = math.radians(tol)
    return [("deg", value, tol, (1, 10, 100, 1000)),
            ("deg+90", value + 90, tol, (1, 10, 100, 1000)),
            ("|deg|", abs(value), tol, (1, 10, 100, 1000)),
            ("cos", math.cos(rad), abs(math.sin(rad)) * tol_rad + 2e-5, (1, 1000, 10000, 100000)),
            ("rad", rad, tol_rad, (1, 1000, 10000))]


def hits(payload, kind, value, tol, unit="m"):
    """Every place in `payload` that holds `value` (a distance, or an angle in degrees, as the screen showed it, to
    within `tol`): [(offset, encoding, label, scale, decoded)]. A number in text is at offset -1, its encoding
    "ascii#2" for the third number in the text"""
    found = []
    ts = targets(kind, value, tol, unit)
    for at in range(len(payload)):
        for enc, raw in _ints(payload, at) + _bcd(payload, at):
            for label, want, tol, scales in ts:
                for s in scales:
                    if s == 1 and label in ("cos", "rad"):
                        continue                    # whole numbers: no cosine or radians
                    if raw != 0 and abs(raw / s - want) <= tol:
                        found.append((at, enc, label, s, raw / s))
        for enc, v in _floats(payload, at):
            for label, want, tol, _ in ts:
                if abs(v - want) <= tol and v != 0:
                    found.append((at, enc, label, 1, v))
    text = bytes(payload).decode("latin-1")
    for n, m in enumerate(re.finditer(r"[-+]?\d+(?:\.\d+)?", text)):
        v = float(m.group())
        for label, want, tol, _ in ts:
            for s in (1, 10, 100):
                if v != 0 and abs(v / s - want) <= tol:
                    found.append((-1, "ascii#%d" % n, label, s, v / s))
    return found


def describe(enc, label, scale):
    names = {"m": "meters", "yd": "yards", "deg": "degrees", "deg+90": "degrees + 90",
             "|deg|": "degrees without the sign (it is elsewhere)", "cos": "its cosine", "rad": "radians"}
    what = names.get(label, label)
    if enc.startswith("f"):
        return "%s float%s" % (what, enc[1:])
    if enc.startswith("ascii"):
        return "%s as text%s" % (what, "" if scale == 1 else " in 1/%d" % scale)
    return "%s in 1/%d, %s" % (what, scale, enc) if scale != 1 else "%s, %s" % (what, enc)


def consistent(marks, kind):
    """The places that held the number in every mark that had one: [(key, count)], key = (source, offset, encoding,
    label, scale), best first (most marks, then plain encodings)"""
    sets = [m[kind] for m in marks if m.get(kind) is not None]
    if not sets:
        return []
    keys = set.intersection(*[set(s) for s in sets])
    plain = {"u": 0, "i": 1, "f": 2, "a": 3, "b": 4}
    return sorted(((k, len(sets)) for k in keys), key=lambda kc: (plain.get(kc[0][2][0], 5), kc[0][0], kc[0][1]))


# --- The console: one reader of what you type, for the marks and a pairing code ------------------------------------

class Console:
    def __init__(self):
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in sys.stdin:
                self.lines.put(line.strip())
        except (OSError, ValueError):   # the terminal gone
            pass
        finally:
            self.lines.put(None)        # stdin closed: whatever waits for a line gets None

    def ask(self, prompt, timeout=None):
        print(prompt, end="", flush=True)
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            return None


class Log:
    def __init__(self, path, quiet=False):
        self.path, self.quiet = path, quiet
        self.f = open(path, "a", encoding="utf-8") if path else None

    def __call__(self, kind, text="", data=None):
        line = "%s.%03d %-7s %s" % (time.strftime("%H:%M:%S"), int(time.time() * 1000) % 1000, kind, text)
        if data is not None:
            b = bytes(data)
            line += " (%d) | %s | %s" % (len(b), b.hex(" "), "".join(chr(x) if 32 <= x < 127 else "." for x in b))
        if not self.quiet:
            print(line, flush=True)
        if self.f:
            self.f.write(line + "\n")
            self.f.flush()

    def close(self):
        if self.f:
            self.f.close()
            self.f = None


def short(uuid):
    """0000fff1-0000-1000-8000-00805f9b34fb: fff1; anything else as it is"""
    u = str(uuid).lower()
    return u[4:8] if u.startswith("0000") and u.endswith("-0000-1000-8000-00805f9b34fb") else u


# --- Pairing: a BlueZ agent that asks you for the code the rangefinder shows (ble_agent.py) --------------------------

AGENT_PATH = "/tramper/rangefinder_agent"


async def agent_start(console, log):
    """Register as BlueZ's pairing agent (keyboard and display) for this run: None where there is no BlueZ"""
    return await ble_agent.start(AGENT_PATH, lambda kind, prompt: console.ask(prompt, 60), log, "rangefinder")


async def agent_stop(agent):
    await ble_agent.stop(agent)


# --- The run --------------------------------------------------------------------------------------------------------

class Explorer:
    def __init__(self, log, console, unit="m"):
        self.log, self.console, self.unit = log, console, unit
        self.pending = []           # [(source, payload)] since the last mark: notifications and adverts
        self.readable = []          # characteristics to read at each mark
        self.marks = []             # [{"range": {key}, "angle": {key}, ...}]
        self.adverts = {}           # the last of each advert part, to log changes only

    def advert(self, adv):
        parts = [("mfr %04x" % k, v) for k, v in (adv.manufacturer_data or {}).items()]
        parts += [("svc %s" % short(k), v) for k, v in (adv.service_data or {}).items()]
        for name, data in parts:
            if self.adverts.get(name) != bytes(data):
                self.adverts[name] = bytes(data)
                self.log("ADVERT", name, data)
                self.pending.append(("advert " + name, bytes(data)))

    def notified(self, uuid):
        def cb(_sender, data):
            self.log("NOTIFY", short(uuid), data)
            self.pending.append(("notify " + short(uuid), bytes(data)))
        return cb

    def parse(self, line):
        """'412.5 -8' or '412' or '412 +3.5': [(kind, value, tolerance)]; with both, the horizontal distance worked
        out from them too ("level"; its tolerance takes the angle's)"""
        nums = re.findall(r"[-+]?\d+(?:[.,]\d+)?", line)
        out = []
        for kind, txt in zip(("range", "angle"), nums):
            txt = txt.replace(",", ".")
            out.append((kind, float(txt), tolerance(len(txt.split(".")[1]) if "." in txt else 0)))
        if len(out) == 2:
            (_, r, tr), (_, a, ta) = out
            out.append(("level", r * math.cos(math.radians(a)), tr + r * abs(math.sin(math.radians(a))) *
                        math.radians(ta)))
        return out

    def mark(self, typed, reads):
        """What came since the last mark, and what reads now, searched for the numbers typed. A level target's angle
        (under a degree) finds nothing: left out"""
        payloads = self.pending + reads
        self.pending = []
        m = {"typed": typed, "payloads": len(payloads)}
        parsed = self.parse(typed)
        level = any(k == "angle" and abs(v) < 1 for k, v, _ in parsed)
        for kind, value, tol in parsed:
            if level and kind in ("angle", "level"):
                continue
            keys = set()
            for source, data in payloads:
                for at, enc, label, scale, got in hits(data, kind, value, tol, self.unit):
                    keys.add((source, at, enc, label, scale))
            m[kind] = keys
        self.marks.append(m)
        return m

    def report(self, final=False):
        lines = []
        names = {"range": "Range", "angle": "Angle", "level": "Horizontal distance (from your range and angle)"}
        for kind in ("range", "angle", "level"):
            have = [m for m in self.marks if m.get(kind) is not None]
            if not have:
                continue
            best = consistent(self.marks, kind)
            n = len(have)
            if not best:
                if kind != "level":
                    lines.append("%s: %s" % (names[kind], "not found in what came in" if n == 1 else
                                             "not in the same place in all %d targets" % n))
                continue
            lines.append("%s: %s at %d place%s%s" % (
                names[kind], "in this target" if n == 1 else "in all %d targets" % n, len(best),
                "" if len(best) == 1 else "s",
                " (range a few more, at other distances and angles, to narrow it)" if len(best) > 3 or n < 3 else ""))
            for (source, at, enc, label, scale), _ in best[:6]:
                lines.append("   %s, byte %s: %s" % (source, at if at >= 0 else "-", describe(enc, label, scale)))
        if final and not self.marks:
            lines.append("No targets marked: nothing to compare")
        for line in lines:
            self.log("FOUND" if final else "SO FAR", line)


async def scan(log, seconds, explorer=None, address=None):
    from bleak import BleakScanner
    seen = {}

    def cb(dev, adv):
        seen[dev.address] = (dev, adv)
        if explorer and address and dev.address.lower() == address.lower():
            explorer.advert(adv)
    sc = BleakScanner(detection_callback=cb)
    await sc.start()
    await asyncio.sleep(seconds)
    await sc.stop()
    return seen


def listing(seen, log):
    rows = sorted(seen.values(), key=lambda da: -(getattr(da[1], "rssi", None) or -999))
    for n, (dev, adv) in enumerate(rows, 1):
        name = adv.local_name or dev.name or ""
        hint = any(h in name.lower() for h in HINTS)
        log("DEVICE", "%2d %s %-24s %4s dBm%s%s" % (
            n, dev.address, name or "(no name)", getattr(adv, "rssi", "?"), "  <- a rangefinder?" if hint else "",
            "  services " + ",".join(short(u) for u in adv.service_uuids) if adv.service_uuids else ""))
        for k, v in (adv.manufacturer_data or {}).items():
            log("", "     maker %04x" % k, v)
    return rows


async def gatt(client, ex, log):
    """List every service and characteristic, read what reads, listen to what notifies"""
    for svc in client.services:
        log("SERVICE", "%s %s" % (svc.uuid, svc.description))
        for ch in svc.characteristics:
            log("CHAR", "  %s handle %d: %s  %s" % (ch.uuid, ch.handle, ",".join(ch.properties), ch.description))
            for d in ch.descriptors:
                try:
                    log("DESC", "    %s" % d.uuid, await client.read_gatt_descriptor(d.handle))
                except Exception as e:
                    log("DESC", "    %s: %s" % (d.uuid, e))
            if "read" in ch.properties:
                ex.readable.append(ch)
                try:
                    log("READ", "    " + short(ch.uuid), await client.read_gatt_char(ch))
                except Exception as e:
                    log("READ", "    %s: %s" % (short(ch.uuid), e))
            if "notify" in ch.properties or "indicate" in ch.properties:
                try:
                    await client.start_notify(ch, ex.notified(ch.uuid))
                    log("LISTEN", "    " + short(ch.uuid))
                except Exception as e:
                    log("LISTEN", "    %s: %s" % (short(ch.uuid), e))


async def reread(client, ex, log):
    out = []
    for ch in ex.readable:
        try:
            data = bytes(await client.read_gatt_char(ch))
        except Exception:
            continue
        out.append(("read " + short(ch.uuid), data))
    return out


async def targets_loop(ex, console, log, client=None):
    if not getattr(log, "quiet", False):
        print("\nIn LOS mode (the straight-line distance), range a target, then type what the rangefinder showed: the")
        print("range and the angle, e.g. 412.5 -8. Five or so targets at different distances, some uphill and some")
        print("down (a level one can't show where the angle is). q and Enter to finish.\n", flush=True)
    while True:
        line = await asyncio.to_thread(console.ask, "range angle> ")
        if line is None or line.lower() in ("q", "quit", "exit"):
            return
        if not line:
            continue
        if not ex.parse(line):
            print("Type the numbers, e.g. 412.5 -8 (or q)")
            continue
        reads = await reread(client, ex, log) if client is not None else []
        for source, data in reads:
            log("READ", source, data)
        m = ex.mark(line, reads)
        log("MARK", "%s: %d things came in or read since the last" % (line, m["payloads"]))
        if m["payloads"] == len(reads) and client is not None:
            log("MARK", "nothing came from the rangefinder by itself for that target")
        ex.report()


async def run(a):
    console = Console()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = OUT_DIR if os.path.isdir(os.path.dirname(OUT_DIR)) else "."
    try:
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, ".w"), "w"):
            pass
        os.remove(os.path.join(folder, ".w"))
    except OSError:                     # not as root: here instead
        folder = "."
    path = os.path.join(folder, "explore-%s.txt" % stamp)
    log = Log(path)
    unit = (console.ask("Does the rangefinder show meters or yards? m or y (Enter: m): ") or "m").lower()[:1]
    ex = Explorer(log, console, "yd" if unit == "y" else "m")
    log("INFO", "rangefinder_explorer, showing %s, recording to %s" % (ex.unit, path))
    try:
        if not a.address:
            log("INFO", "looking for Bluetooth LE devices for %d s: switch the rangefinder on now" % a.scan)
            rows = listing(await scan(log, a.scan), log)
            if not rows:
                log("INFO", "nothing heard: is Bluetooth on (sudo rfkill unblock bluetooth)?")
                return
            got = console.ask("Which is the rangefinder? Its number: ")
            if not got or not got.strip().isdigit() or not 1 <= int(got) <= len(rows):
                return
            dev, adv = rows[int(got) - 1]
            a.address, a.device = dev.address, dev
            log("INFO", "picked %s %s" % (dev.address, adv.local_name or dev.name or ""))
        if a.adverts:
            log("INFO", "watching %s's adverts only" % a.address)
            stop = asyncio.Event()

            async def watch():
                while not stop.is_set():
                    await scan(log, 5, ex, a.address)
            task = asyncio.create_task(watch())
            await targets_loop(ex, console, log)
            stop.set()
            await task
            return
        await connected(a, ex, console, log)
    finally:
        ex.report(final=True)
        log("INFO", "the recording: %s" % path)
        log.close()
        print("\nSend on the FOUND lines, or the whole recording (above).")


async def connected(a, ex, console, log):
    from bleak import BleakClient
    agent = await agent_start(console, log)
    try:
        log("INFO", "connecting to %s" % a.address)
        try:
            client = BleakClient(getattr(a, "device", None) or a.address, timeout=30.0)
            await client.connect()
        except Exception as e:
            log("INFO", "no connection: %s. Is it on, near, and not connected to the app, a HYPR-7 or the Pi's own "
                "reader (sudo systemctl stop tramper-rangefinder)?" % e)
            return
        try:
            log("INFO", "connected, MTU %s" % getattr(client, "mtu_size", "?"))
            if a.pair:
                await pair(client, log)
            await gatt(client, ex, log)
            await targets_loop(ex, console, log, client)
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
    finally:
        await agent_stop(agent)


async def pair(client, log):
    try:
        ok = await client.pair()
        log("PAIR", "paired" if ok else "not paired")
    except Exception as e:
        log("PAIR", "pairing failed: %s" % e)


def main():
    ap = argparse.ArgumentParser(description="Find out what a Bluetooth LE rangefinder sends")
    ap.add_argument("--address", help="the rangefinder's Bluetooth address (no list)")
    ap.add_argument("--scan", type=int, default=15, help="seconds to look (default 15)")
    ap.add_argument("--adverts", action="store_true", help="don't connect: watch only what it advertises")
    ap.add_argument("--pair", action="store_true", help="pair as soon as it connects (it may ask for a code)")
    a = ap.parse_args()
    try:
        asyncio.run(run(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
