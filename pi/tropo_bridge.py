#!/usr/bin/env python3
# tropo_bridge.py - Kestrel DROP D3 -> the radio's programming cable, from a
# Raspberry Pi (as a service: see install.sh) or a laptop (by hand).
#
# Reads the DROP over Bluetooth LE and sends its temperature, humidity, dew point
# and station pressure to the radio as an NMEA MDA sentence through an ordinary,
# uncut USB programming cable, every 15 seconds:
#
#     $WIMDA,29.887,I,1.0121,B,22.57,C,,C,59.39,,14.26,C,,T,,M,,N,,M*20
#
# Whenever the radio answers on the cable (Tropo firmware), it also copies
# the radio's track, waypoints and courses to the Pi (radio_link.py, gps_store.py):
# only the points it doesn't have yet, each time the cable goes in. No DROP needed for that.
# And it runs packet radio through the radio and its APRS messages (radio_packet.py,
# packet.py, packet_store.py), for the phone panel's Packet tab, and DMR data
# (radio_dgram.py, dmr_link.py, dmr_store.py), for its DMR data page.
#
# On the radio: Tools > APRS > KISS on USB OFF (then it only talks back when asked).
#
#   python3 tropo_bridge.py                 the first USB serial port it finds
#   python3 tropo_bridge.py --port COM5     (Windows; /dev/ttyUSB0 on Linux)
#   python3 tropo_bridge.py --dry-run       print the sentences, no cable
#
# Needs bleak and pyserial: on Raspberry Pi OS "sudo apt install python3-bleak
# python3-serial", elsewhere "pip install bleak pyserial". Close Kestrel LiNK on your
# phone first: the DROP talks to one thing at a time. It only ever reads the DROP.

import argparse
import asyncio
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gps_store     # noqa: E402
import dmr_store     # noqa: E402
import link_store    # noqa: E402
import packet_store  # noqa: E402
import radio_link    # noqa: E402

NAME_HINT = "D3 -"      # the DROP advertises as "D3 - <serial>"
_BASE = "-cc25-497d-9854-9b6c02c77054"
SVC = "12630000" + _BASE
# name: (characteristic, bytes, signed). Byte 0 is a flag: 0x00 = no reading. The value
# follows, little endian: temperature and dew point in 0.01 C, humidity in 0.01 %,
# station pressure in 0.1 hPa (decoded from a D3, firmware 1.56)
CHARS = {
    "temp": ("12630001" + _BASE, 2, True),
    "rh": ("12630002" + _BASE, 2, False),
    "dew": ("12630004" + _BASE, 2, True),
    "press": ("12630007" + _BASE, 2, False),
}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# What the bridge is doing, for the Pi's phone panel (tropo_pi.py): a small JSON file in the service's runtime
# folder, rewritten on each change. Nothing is written where the folder doesn't exist (a laptop, --dry-run)
STATUS_FILE = os.environ.get("KESTREL_STATUS", "/run/tropo-bridge/status.json")
_status = {}
_status_lock = threading.Lock()     # the DROP's loop and the radio's thread both report


def status(**kw):
    with _status_lock:
        _status.update(kw, updated=time.time())
        folder = os.path.dirname(STATUS_FILE)
        if not os.path.isdir(folder):
            return
        try:
            tmp = STATUS_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(_status, f)
            os.replace(tmp, STATUS_FILE)
        except OSError:
            pass


def value(data, nbytes, signed):
    """A characteristic's raw value, or None when the DROP has no reading."""
    if not data or len(data) < 1 + nbytes or data[0] == 0:
        return None
    return int.from_bytes(bytes(data[1:1 + nbytes]), "little", signed=signed)


def fixed(v, places):
    """An integer in 10^-places units as text, exactly: fixed(-345, 2) = '-3.45'."""
    if v is None:
        return ""
    sign = "-" if v < 0 else ""
    v = abs(v)
    d = 10 ** places
    return "%s%d.%0*d" % (sign, v // d, places, v % d)


def mda(r, talker="WI"):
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
    body = talker + "MDA," + ",".join(f)
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return "$%s*%02X\r\n" % (body, cs)


# --- The serial port: radio_link.RadioLink owns it (weather out, the GPS copy in) ----------

# --- The Pi's green LED: one blink a reading, quick flashes while looking ---------------

class Led:
    def __init__(self):
        self.path = None
        for name in ("ACT", "led0"):
            p = "/sys/class/leds/" + name
            if os.access(p + "/trigger", os.W_OK):
                try:
                    with open(p + "/trigger", "w") as f:
                        f.write("none")
                    self.path = p + "/brightness"
                except OSError:
                    pass
                break

    def set(self, on):
        if self.path:
            try:
                with open(self.path, "w") as f:
                    f.write("1" if on else "0")
            except OSError:
                pass

    async def blink(self, n=1, ms=120):
        for _ in range(n):
            self.set(True)
            await asyncio.sleep(ms / 1000)
            self.set(False)
            await asyncio.sleep(ms / 1000)


# --- The DROP ------------------------------------------------------------------------

def bluetooth_on():
    """On Linux: unblock and power the adapter (it may come up after this service)."""
    if not sys.platform.startswith("linux"):
        return
    for cmd in (["rfkill", "unblock", "bluetooth"], ["bluetoothctl", "power", "on"]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            pass


def is_drop(device, adv, address):
    if address:
        return device.address.lower() == address.lower()
    if SVC in [u.lower() for u in (adv.service_uuids or [])]:
        return True
    return NAME_HINT.lower() in (adv.local_name or device.name or "").lower()


async def session(client, radio, led, every):
    """Connected: a reading every `every` seconds until the link drops."""
    while client.is_connected:
        t0 = time.monotonic()
        r = {}
        for name, (uuid, n, signed) in CHARS.items():
            try:
                r[name] = value(await client.read_gatt_char(uuid), n, signed)
            except Exception as e:
                if not client.is_connected:
                    raise
                log("Read", name, "failed:", e)
                r[name] = None
        if r["temp"] is None and r["press"] is None:
            log("The DROP has no reading yet")
        else:
            line = mda(r)
            reading = {"temp_c": r["temp"] / 100 if r["temp"] is not None else None,
                       "rh": r["rh"] / 100 if r["rh"] is not None else None,
                       "dew_c": r["dew"] / 100 if r["dew"] is not None else None,
                       "press_hpa": r["press"] / 10 if r["press"] is not None else None,
                       "time": time.time()}
            queued = radio.weather(line)
            status(reading=reading)
            if queued:
                log(line.strip())
                await led.blink(1)
        await asyncio.sleep(max(1.0, every - (time.monotonic() - t0)))


async def main():
    ap = argparse.ArgumentParser(description="Kestrel DROP D3 to the radio's programming cable")
    ap.add_argument("--port", help="the cable's serial port (default: the one tropo-usb chose, else the first USB "
                                   "serial port)")
    ap.add_argument("--address", help="the DROP's Bluetooth address, to pick one DROP of several")
    ap.add_argument("--every", type=float, default=15.0, help="seconds between readings (default 15)")
    ap.add_argument("--dry-run", action="store_true", help="print the sentences, send nothing")
    ap.add_argument("--gps-db", default=None,
                    help="where the radio's GPS copy goes (default: /var/lib/tropo-pi/gps/gps.db on the Pi, "
                         "else tropo-gps.db here)")
    ap.add_argument("--packet-db", default=None,
                    help="packet radio's store (default: /var/lib/tropo-pi/packet/packet.db on the Pi, else "
                         "tropo-packet.db here)")
    ap.add_argument("--no-packet", action="store_true", help="no packet radio or APRS messages")
    ap.add_argument("--dmr-dir", default=None,
                    help="DMR data's store (default: /var/lib/tropo-pi/dmr on the Pi, else tropo-dmr here)")
    ap.add_argument("--no-dmr", action="store_true", help="no DMR data")
    ap.add_argument("--link-dir", default=None,
                    help="the 70 cm link's store (default: /var/lib/tropo-pi/link on the Pi, else tropo-link here)")
    ap.add_argument("--no-link", action="store_true", help="no messages or files over the 70 cm link")
    ap.add_argument("--no-clock", action="store_true", help="leave the computer's clock alone")
    ap.add_argument("--no-drop", action="store_true", help="no Kestrel DROP: only the radio's GPS copy")
    a = ap.parse_args()

    on_pi = os.path.isdir("/var/lib/tropo-pi")
    db = a.gps_db or (gps_store.DEFAULT_PATH if on_pi else "tropo-gps.db")
    pkt = None if a.no_packet else packet_store.Store(
        a.packet_db or (packet_store.DEFAULT_PATH if on_pi else "tropo-packet.db"))
    dmr = None if a.no_dmr else dmr_store.Store(a.dmr_dir or (dmr_store.DEFAULT_DIR if on_pi else "tropo-dmr"))
    lnk = None if a.no_link else link_store.Store(a.link_dir or (link_store.DEFAULT_DIR if on_pi else "tropo-link"))
    radio = radio_link.RadioLink(a.port, gps_store.Store(db), status, log, a.dry_run, clock=not a.no_clock,
                                 packet_store=pkt, dmr_store=dmr, link_store=lnk)
    radio.start()
    led = Led()
    if a.no_drop:
        status(state="off", drop=None, error=None)
        while True:
            await asyncio.sleep(3600)

    from bleak import BleakClient, BleakScanner
    log("Kestrel bridge: looking for the DROP (close Kestrel LiNK on your phone)")
    status(state="looking", drop=None, error=None)
    bluetooth_on()
    while True:
        try:
            dev = await BleakScanner.find_device_by_filter(
                lambda d, adv: is_drop(d, adv, a.address), timeout=15.0)
            if dev is None:
                log("DROP not found; looking again")
                status(state="looking", drop=None)
                await led.blink(3, 60)
                continue
            async with BleakClient(dev, timeout=20.0) as client:
                log("Connected to", dev.name or dev.address)
                status(state="connected", drop=dev.name or dev.address, error=None)
                await session(client, radio, led, a.every)
            log("Link lost; looking again")
            status(state="looking", drop=None)
        except Exception as e:      # unattended: whatever went wrong, start again
            log("Bluetooth:", e)
            status(state="looking", drop=None, error=str(e))
            bluetooth_on()
            await led.blink(6, 50)
            await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
