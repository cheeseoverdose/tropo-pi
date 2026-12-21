# kestrel_bridge.py - Kestrel DROP D3 -> DM-32UV programming port (Pico W, MicroPython).
#
# Reads the DROP over Bluetooth LE and sends its temperature, humidity, dew point
# and station pressure to the radio as an NMEA MDA sentence, the format the
# Tramper Nav Basic firmware takes on its programming port:
#
#     $WIMDA,29.887,I,1.0121,B,22.57,C,,C,59.39,,14.26,C,,T,,M,,N,,M*hh
#
# The radio uses it in Ballistics (Weather from: Sensor) and, if you want, in
# your APRS beacons (Tools > APRS > Weather). Leave Tools > APRS > KISS on USB
# OFF while this is plugged in: then the radio never talks back on the line.
#
# Wiring (see README.md): GP0 -> 10k -> NPN base, 100k base to emitter,
# emitter -> Pico GND -> radio ground, collector -> radio's data/PTT line.
# The UART's TX is inverted here, and the transistor inverts it back, so the
# line idles high and a Pico that is off or starting can't key the radio.
#
# Copy this file to the Pico as main.py to start it at power-up, with aioble
# installed (Thonny: Tools > Manage packages > aioble).

import asyncio
import time
from machine import Pin, UART

import aioble
import bluetooth

# --- Settings -----------------------------------------------------------------
NAME_HINT = "D3 -"      # the DROP advertises as "D3 - <serial>"
TARGET_ADDR = ""        # or its address, e.g. "aa:bb:cc:dd:ee:ff", to pick one DROP
READ_EVERY_S = 15       # one reading (and one sentence to the radio) this often
UART_ID = 0
TX_PIN = 0              # GP0 (pin 1)
BAUD = 115200           # the radio's programming port
INVERT = True           # True with the NPN transistor; False only for a direct test
TALKER = "WI"           # weather instrument
ECHO = True             # print each sentence to the USB console (Thonny)

# --- The DROP's measurement service (decoded from a D3, firmware 1.56) --------
_BASE = "-CC25-497D-9854-9B6C02C77054"
SVC = bluetooth.UUID("12630000" + _BASE)
# name: (characteristic, bytes, signed). Byte 0 is a flag: 0x00 = no reading.
# The value follows, little endian: temperature and dew point in 0.01 C,
# humidity in 0.01 %, station pressure in 0.1 hPa.
CHARS = {
    "temp": ("12630001", 2, True),
    "rh": ("12630002", 2, False),
    "dew": ("12630004", 2, True),
    "press": ("12630007", 2, False),
}
# Never write to the DROP: 85920000-... is its command channel, 12630100-... its
# settings.

led = Pin("LED", Pin.OUT)
uart = UART(UART_ID, baudrate=BAUD, tx=Pin(TX_PIN),
            invert=UART.INV_TX if INVERT else 0)


def value(data, nbytes, signed):
    """A characteristic's raw value, or None when the DROP has no reading."""
    if not data or len(data) < 1 + nbytes or data[0] == 0:
        return None
    v = int.from_bytes(bytes(data[1:1 + nbytes]), "little")
    if signed and v >= 1 << (8 * nbytes - 1):
        v -= 1 << (8 * nbytes)
    return v


def fixed(v, places):
    """An integer in 10^-places units as text, exactly: fixed(-345, 2) = '-3.45'."""
    if v is None:
        return ""
    sign = "-" if v < 0 else ""
    v = abs(v)
    d = 10 ** places
    frac = str(v % d)
    return sign + str(v // d) + "." + "0" * (places - len(frac)) + frac


def mda(r):
    """The NMEA MDA sentence for a reading (dict of raw values, None = unknown)."""
    p = r.get("press")              # 0.1 hPa
    f = [""] * 20
    if p is not None:
        f[0] = fixed((p * 2953 + 500) // 1000, 3)     # inHg x 1000 (1 hPa = 0.02953 inHg)
        f[2] = fixed(p, 4)                              # bar: 0.1 hPa = 0.0001 bar
    f[1], f[3] = "I", "B"
    f[4], f[5] = fixed(r.get("temp"), 2), "C"
    f[7] = "C"                                          # water temperature: none
    f[8] = fixed(r.get("rh"), 2)
    f[10], f[11] = fixed(r.get("dew"), 2), "C"
    f[13], f[15], f[17], f[19] = "T", "M", "N", "M"     # no wind on a D3
    body = TALKER + "MDA," + ",".join(f)
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return "$%s*%02X\r\n" % (body, cs)


def is_drop(res):
    if TARGET_ADDR:
        return res.device.addr_hex().lower() == TARGET_ADDR.lower()
    try:
        for u in res.services():
            if u == SVC:
                return True
    except Exception:
        pass
    return NAME_HINT.lower() in (res.name() or "").lower()


async def find(scan_ms=10000):
    best = None
    async with aioble.scan(scan_ms, interval_us=30000, window_us=30000,
                           active=True) as scanner:
        async for res in scanner:
            if is_drop(res) and (best is None or res.rssi > best.rssi):
                best = res
    return best


async def blink(n, ms=80):
    for _ in range(n):
        led.on()
        await asyncio.sleep_ms(ms)
        led.off()
        await asyncio.sleep_ms(ms)


async def session(res):
    """Connected to the DROP: read it and send the radio a sentence every
    READ_EVERY_S until the link drops."""
    conn = await res.device.connect(timeout_ms=10000)
    try:
        svc = await conn.service(SVC)
        if svc is None:
            raise OSError("no measurement service")
        chars = {}
        for name, (cid, n, signed) in CHARS.items():
            chars[name] = (await svc.characteristic(bluetooth.UUID(cid + _BASE)), n, signed)
        print("Connected to", res.name() or res.device.addr_hex())
        while conn.is_connected():
            t0 = time.ticks_ms()
            r = {}
            for name, (ch, n, signed) in chars.items():
                r[name] = value(await ch.read(timeout_ms=3000), n, signed) if ch else None
            if r["temp"] is not None or r["press"] is not None:
                line = mda(r)
                led.on()
                uart.write(line.encode())
                await asyncio.sleep_ms(30)
                led.off()
                if ECHO:
                    print(line, end="")
            else:
                print("The DROP has no reading yet")
            wait = READ_EVERY_S * 1000 - time.ticks_diff(time.ticks_ms(), t0)
            await asyncio.sleep_ms(max(wait, 1000))
    finally:
        if conn.is_connected():
            await conn.disconnect()


async def main():
    print("Kestrel bridge: looking for the DROP (close Kestrel LiNK on your phone)")
    while True:
        try:
            res = await find()
            if res is None:
                print("DROP not found; trying again")
                await blink(2, 200)
                continue
            await session(res)
            print("Link lost; looking again")
        except Exception as e:      # unattended: whatever went wrong, start again
            print("Bluetooth:", repr(e))
            await blink(5)
            await asyncio.sleep_ms(2000)


if __name__ == "__main__":
    asyncio.run(main())
