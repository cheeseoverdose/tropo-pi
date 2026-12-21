# kestrel_drop.py - read a Kestrel DROP D3 over Bluetooth LE (Pico W).
#
# Decoded from a real DROP D3 (firmware 1.56, HW Rev 7c), Dec 2026.
# Measurements live in the service the DROP advertises:
#     12630000-CC25-497D-9854-9B6C02C77054
# Each measurement is its own characteristic (read or notify):
#     byte 0   = 0x07 when the reading is valid, 0x00 when there isn't one
#     byte 1.. = little-endian signed number, then scaled
#
#   12630001  temperature        int16  / 100  -> °C
#   12630002  relative humidity  uint16 / 100  -> %
#   12630003  heat index         int24  / 100  -> °C
#   12630004  dew point          int16  / 100  -> °C
#   12630007  station pressure   uint16 / 10   -> hPa
#   1263000A  density altitude   int24  / 10   -> m
#
# Checks that proved it: dew point and density altitude worked out from the
# decoded temperature, humidity and pressure match the DROP's own values
# (14.25 vs 14.26 °C, 343.8 vs 343.8 m), and density altitude only matches
# if 12630007 is station pressure.
#
# The other characteristics 12630005/06/08/09/0B-0F read zero on a D3 (no sensor).
# 12630100-12630105 are Read/Write settings (logging rate, clock etc.) and
# 12630200 reads "1.05" (probably the protocol version). Don't write to them.
# 85920000-... is a separate command channel - never write to it.

import asyncio
import aioble
import bluetooth
from match_finder import decode_raw

NAME_HINT = "D3 -"      # the DROP advertises as "D3 - <serial>"
TARGET_ADDR = ""        # optional fixed address, e.g. "aa:bb:cc:dd:ee:ff"

_BASE = "-CC25-497D-9854-9B6C02C77054"
SVC = bluetooth.UUID("12630000" + _BASE) if hasattr(bluetooth, "UUID") else None

# field: (characteristic id, format, scale)
FIELDS = {
    "temp_c":        ("12630001", "<h", 0.01),
    "rh":            ("12630002", "<H", 0.01),
    "heat_index_c":  ("12630003", "<s24", 0.01),
    "dew_point_c":   ("12630004", "<h", 0.01),
    "station_hpa":   ("12630007", "<H", 0.1),
    "density_alt_m": ("1263000A", "<s24", 0.1),
}


def decode(data, fmt, scale):
    """One characteristic's bytes -> value, or None if flagged invalid."""
    if not data or data[0] == 0:
        return None
    raw = decode_raw(bytes(data), 1, fmt)
    return None if raw is None else round(raw * scale, 3)


def _is_drop(r):
    if TARGET_ADDR:
        return r.device.addr_hex().lower() == TARGET_ADDR.lower()
    try:
        for u in r.services():
            if u == SVC:
                return True
    except Exception:
        pass
    return NAME_HINT.lower() in (r.name() or "").lower()


async def _find(scan_ms=8000):
    best = None
    async with aioble.scan(scan_ms, interval_us=30000, window_us=30000,
                           active=True) as scanner:
        async for r in scanner:
            if _is_drop(r) and (best is None or r.rssi > best.rssi):
                best = r
    return best


async def read_once(scan_ms=8000):
    """Connect, read every field once, disconnect.
    Returns a dict of the FIELDS keys (None where the DROP has no reading)."""
    r = await _find(scan_ms)
    if r is None:
        raise OSError("DROP not found - is LiNK still connected to it?")
    out = {}
    conn = await r.device.connect(timeout_ms=10000)
    try:
        svc = await conn.service(SVC)
        for name, (cid, fmt, scale) in FIELDS.items():
            ch = await svc.characteristic(bluetooth.UUID(cid + _BASE))
            data = await ch.read(timeout_ms=3000)
            out[name] = decode(data, fmt, scale)
    finally:
        if conn.is_connected():
            await conn.disconnect()
    return out


if __name__ == "__main__":
    print(asyncio.run(read_once()))
