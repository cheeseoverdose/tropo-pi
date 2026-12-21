# kestrel_explorer.py - find out what a Kestrel DROP sends over Bluetooth LE.
#
# Raspberry Pi Pico W, MicroPython, with the aioble library installed.
#
# What it does:
#   1. Scans and logs every advertisement it hears (raw bytes included -
#      some loggers put readings straight in their advertisements).
#   2. Connects to the DROP and lists every service and characteristic.
#   3. Reads everything readable, subscribes to everything that notifies,
#      then listens for LISTEN_S seconds, re-reading every REREAD_S seconds
#      and logging any value that changes.
# Everything goes to the screen and to LOG_FILE on the Pico.
#
# IMPORTANT: a DROP usually accepts only one connection at a time.
# Note the readings in the Kestrel LiNK app, CLOSE the app (or turn the
# phone's Bluetooth off), then run this within a minute or two.

import asyncio
import time
import aioble
from kutil import hexs, asc, uuid_str

# ---- settings -------------------------------------------------------------
NAME_HINT = "D3 -"     # part of the device name ("D3 - <serial>"), case-insensitive
TARGET_ADDR = ""       # or a fixed address like "aa:bb:cc:dd:ee:ff"
SCAN_MS = 8000         # how long to scan
LISTEN_S = 60          # how long to listen after connecting
REREAD_S = 5           # re-read readable characteristics this often
LOG_FILE = "kestrel_log.txt"   # change name for each session (log_1, log_2 ...)
# ---------------------------------------------------------------------------

_PROPS = ((0x02, "read"), (0x04, "write-nr"), (0x08, "write"),
          (0x10, "notify"), (0x20, "indicate"))

_fh = None


def log(kind, label, data=None, note=""):
    """One line per event: ticks KIND label | hex | ascii  note"""
    line = "{} {} {}".format(time.ticks_ms(), kind, label)
    if data is not None:
        line += " | " + hexs(data) + " | " + asc(data)
    if note:
        line += "  " + note
    print(line)
    if _fh:
        _fh.write(line + "\n")
        _fh.flush()


def props_text(p):
    return ",".join(n for bit, n in _PROPS if p & bit) or "-"


async def scan():
    seen = {}      # addr -> (result, last adv bytes)
    log("INFO", "scan", note="scanning {} s".format(SCAN_MS // 1000))
    async with aioble.scan(SCAN_MS, interval_us=30000, window_us=30000,
                           active=True) as scanner:
        async for r in scanner:
            addr = r.device.addr_hex()
            raw = bytes(r.adv_data or b"") + bytes(r.resp_data or b"")
            old = seen.get(addr)
            if old is None or old[1] != raw:
                name = r.name() or "?"
                log("ADV", "{} name={} rssi={}".format(addr, name, r.rssi), raw)
                for mid, mdata in r.manufacturer():
                    log("MFG", "{} id=0x{:04x}".format(addr, mid), mdata)
            seen[addr] = (r, raw)
    return seen


def pick(seen):
    if TARGET_ADDR:
        for addr, (r, _) in seen.items():
            if addr.lower() == TARGET_ADDR.lower():
                return r
        return None
    best = None
    for addr, (r, _) in seen.items():
        name = (r.name() or "").lower()
        if NAME_HINT.lower() in name:
            if best is None or r.rssi > best.rssi:
                best = r
    return best


async def explore(result):
    log("INFO", "connect", note="connecting to {} ({})".format(
        result.device.addr_hex(), result.name()))
    conn = await result.device.connect(timeout_ms=10000)
    log("INFO", "connect", note="connected")

    # aioble can only run one discovery at a time, so collect each level
    # completely before going down to the next one.
    services = []
    async for s in conn.services():
        services.append(s)

    chars = []     # (label, characteristic, properties)
    for s in services:
        su = uuid_str(s.uuid)
        found = []
        async for c in s.characteristics():
            found.append(c)
        for c in found:
            label = "svc={} chr={}".format(su, uuid_str(c.uuid))
            log("CHAR", label, note="[" + props_text(c.properties) + "]")
            chars.append((label, c, c.properties))

    # first read of everything readable
    last = {}
    for label, c, p in chars:
        if p & 0x02:
            try:
                v = bytes(await c.read(timeout_ms=3000))
                last[label] = v
                log("READ", label, v)
            except Exception as e:
                log("ERR", label, note="read failed: {!r}".format(e))

    # subscribe to everything that notifies or indicates
    listeners = []
    deadline = time.ticks_add(time.ticks_ms(), LISTEN_S * 1000)
    for label, c, p in chars:
        if p & 0x30:
            use_notify = bool(p & 0x10)
            try:
                await c.subscribe(notify=use_notify, indicate=not use_notify)
                log("INFO", label, note="subscribed")
                listeners.append(asyncio.create_task(
                    listen(c, label, use_notify, deadline)))
            except Exception as e:
                log("ERR", label, note="subscribe failed: {!r}".format(e))

    # keep re-reading, logging only changes
    while time.ticks_diff(deadline, time.ticks_ms()) > 0 and conn.is_connected():
        await asyncio.sleep(REREAD_S)
        for label, c, p in chars:
            if p & 0x02 and conn.is_connected():
                try:
                    v = bytes(await c.read(timeout_ms=3000))
                    if last.get(label) != v:
                        last[label] = v
                        log("READ", label, v, note="(changed)")
                except Exception as e:
                    log("ERR", label, note="re-read failed: {!r}".format(e))

    for t in listeners:
        t.cancel()
    if conn.is_connected():
        await conn.disconnect()
    log("INFO", "done", note="disconnected")


async def listen(c, label, use_notify, deadline):
    while time.ticks_diff(deadline, time.ticks_ms()) > 0:
        try:
            if use_notify:
                v = await c.notified(timeout_ms=2000)
            else:
                v = await c.indicated(timeout_ms=2000)
            log("NOTIFY", label, bytes(v))
        except asyncio.TimeoutError:
            pass
        except aioble.DeviceDisconnectedError:
            return
        except Exception as e:
            log("ERR", label, note="listen: {!r}".format(e))
            return


async def main():
    global _fh
    _fh = open(LOG_FILE, "w")
    try:
        seen = await scan()
        target = pick(seen)
        if target is None:
            log("INFO", "scan", note="no DROP found. Check the ADV lines above, "
                "then set NAME_HINT or TARGET_ADDR.")
            return
        await explore(target)
    finally:
        _fh.close()
        _fh = None
        print("log saved to", LOG_FILE)


asyncio.run(main())
