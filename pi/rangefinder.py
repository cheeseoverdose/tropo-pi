#!/usr/bin/env python3
# rangefinder.py - a Bluetooth rangefinder's range and angle on the Pi, for the radio's ballistic calculator: each
# ranging goes to the radio as an aim from the rangefinder (aim.py, "R"), and while one is connected its angle is the
# one the radio takes (the Sight page then sends only its bearing). Read: Element Optics' HELIX 1500, from what
# rangefinder_explorer.py recorded of one (firmware 3.0, December 2026):
#
#   Nordic UART TX (6e400003-b5a3-f393-e0a9-e50e24dcca9e) notifies each ranging as 4 bytes: F5, the range along the
#   line of sight in 0.1 m (2 bytes, big endian), the angle in whole degrees, up + (1 byte, signed):
#   f5 02 78 04 is 63.2 m, +4°
#
# It advertises (as "Helix 1.5K", with Element's service 6e40f1fa-0000-8000-e0a9-e50e24dcca9e) only while it is on.
# While it is connected it never switches itself off (its screen timeout, set in the Element Ballistics app, waits),
# and let go after that timeout has passed it switches off at once. As a service (tramper-rangefinder.service) this
# looks for it whenever it isn't connected, connects as soon as it hears it (no pairing), and lets go of it 30 s
# after the last ranging. Still heard 8 s later, its timeout is longer: connected again, and let go again 30 s on.
# It keeps:
#
#   /run/tramper-rangefinder/status.json    what it is doing (looking, connecting, connected, resting: let go so it
#                                           can switch off), the rangefinder, its last reading and how many came;
#                                           rewritten on a change and every 15 s
#
# which the panel takes as the bridge's "rangefinder" (tramper_pi.py, aim.rangefinder_connected).
#
#   sudo python3 rangefinder.py                            as the service runs it
#   sudo python3 rangefinder.py --address E4:1D:B2:0B:57:9F  that rangefinder only
#
# It only ever reads the rangefinder: it asks for its notifications and never writes to it. It holds the rangefinder
# while connected, so the Element Ballistics app and rangefinder_explorer.py can't have it then: stop the service
# first (sudo systemctl stop tramper-rangefinder). Stopped, it lets go of the rangefinder before it ends: BlueZ would
# otherwise keep the link up after it has gone, and the rangefinder stays connected (and awake).

import argparse
import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aim  # noqa: E402

NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"     # what the HELIX notifies its rangings on
ELEMENT_SVC = "6e40f1fa-0000-8000-e0a9-e50e24dcca9e"     # the service it advertises
NAME = re.compile(r"\bhelix\b", re.I)                   # the name it advertises ("Helix 1.5K")
READING = 0xF5              # a ranging's first byte

RUN = os.environ.get("RANGEFINDER_RUN", "/run/tramper-rangefinder")
CONNECT_S = 10.0            # a connection's time to come up
RETRY_S = 3.0               # between tries to connect
IDLE_S = 30.0               # let go this long after the last ranging (or the connection, without one)
STILL_ON_S = 8.0            # ... and still heard this long after: still on, connected again
QUIET_S = 10.0              # ... unheard this long: it switched itself off
BEAT_S = 15.0               # the status file rewritten at least this often: the panel takes an older one as stale
TICK = 0.5


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


clock = time.monotonic      # the reader's waits (the tests set their own)


def parse(data):
    """A ranging: {range_m, incline}, the range None when it got none; None when it isn't one"""
    b = bytes(data)
    if len(b) != 4 or b[0] != READING:
        return None
    r = (b[1] << 8) | b[2]
    a = b[3] - 256 if b[3] > 127 else b[3]
    if abs(a) > 90:
        return None
    return {"range_m": None if r in (0, 0xFFFF) else r / 10.0, "incline": a}


def is_rangefinder(dev, adv, address=None):
    """A device heard is the rangefinder: the one asked for, else a HELIX by its service or name"""
    if address:
        return dev.address.lower() == address.lower()
    uuids = [u.lower() for u in (getattr(adv, "service_uuids", None) or [])]
    return ELEMENT_SVC in uuids or bool(NAME.search(getattr(adv, "local_name", None) or dev.name or ""))


class Status:
    """What it is doing, for the panel: a small JSON file, rewritten on each change and every BEAT_S (nowhere without
    the folder)"""

    def __init__(self, folder=None):
        self.folder = folder or RUN
        self.st = {}

    def __call__(self, **kw):
        if all(self.st.get(k) == v for k, v in kw.items()):
            return
        self.st.update(kw)
        self.write()

    def beat(self):
        if time.time() - self.st.get("updated", 0) >= BEAT_S:
            self.write()

    def write(self):
        self.st["updated"] = time.time()
        if not os.path.isdir(self.folder):
            return
        path = os.path.join(self.folder, "status.json")
        try:
            with open(path + ".part", "w") as f:
                json.dump(self.st, f)
            os.replace(path + ".part", path)
        except OSError:
            pass

    def gone(self):
        """Stopped: no file, so the panel says at once that the reader isn't running"""
        try:
            os.remove(os.path.join(self.folder, "status.json"))
        except OSError:
            pass


def bluetooth_on():
    """On Linux: unblock and power the adapter"""
    if not sys.platform.startswith("linux"):
        return
    for cmd in (["rfkill", "unblock", "bluetooth"], ["bluetoothctl", "power", "on"]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            pass


def send(range_m, incline):
    """A ranging to the radio, as an aim from the rangefinder"""
    return aim.put("R", None, "T", incline, range_m)


class Reader:
    """A scan while not connected; the rangefinder's connection when it's heard, each ranging sent on"""

    def __init__(self, bleak, status, address=None, send=send):
        self.bleak, self.status, self.address, self.send = bleak, status, address, send
        self.found = None           # (the rangefinder last heard, its name): to connect to
        self.task = None            # the connection
        self.scanner = None
        self.retry = 0.0
        self.count = 0
        self.used = 0.0             # the last ranging, or the connection (clock())
        self.rest = None            # let go to switch itself off: {addr, since, heard}

    def advert(self, dev, adv):
        if self.rest is not None and dev.address == self.rest["addr"]:
            now = clock()
            self.rest["heard"] = now
            if now - self.rest["since"] < STILL_ON_S:
                return                  # switching itself off
            self.rest = None            # still on: its timeout is longer than IDLE_S, so connected again
            log("Still on: connecting again")
        if self.task is None and is_rangefinder(dev, adv, self.address):
            self.found = (dev, getattr(adv, "local_name", None) or dev.name or "Rangefinder")

    def reading(self, data):
        p = parse(data)
        if p is None:
            log("Not a ranging:", bytes(data).hex(" "))
            return
        if p["range_m"] is None:
            log("A ranging without a range (%+d°): not sent" % p["incline"])
            return
        self.count += 1
        self.used = clock()
        last = {"t": round(time.time(), 1), "range_m": p["range_m"], "incline": p["incline"]}
        try:
            self.send(p["range_m"], p["incline"])
        except ValueError as e:         # beyond what the radio takes
            last["error"] = str(e)
        log("%.1f m, %+d°%s" % (p["range_m"], p["incline"], ": " + last["error"] if "error" in last else ""))
        self.status(last=last, readings=self.count)

    async def session(self, dev, name):
        """Connected: each ranging it notifies, till the link drops (switched off, or out of reach)"""
        self.status(state="connecting", connected=False, device=name, addr=dev.address, error=None)
        log("Connecting to", name)
        client = self.bleak.BleakClient(dev, timeout=CONNECT_S)
        await client.connect()
        try:
            await client.start_notify(NUS_TX, lambda _sender, data: self.reading(data))
            self.status(state="connected", connected=True, error=None)
            log("Connected: each ranging goes to the radio")
            self.used = clock()
            while client.is_connected:
                if clock() - self.used >= IDLE_S:
                    # Connected, it wouldn't switch itself off: let go
                    self.rest = {"addr": dev.address, "since": clock(), "heard": clock()}
                    log("No ranging for %d s: let go so it can switch itself off" % IDLE_S)
                    return
                await asyncio.sleep(TICK)
            log("Link lost")
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def scan(self, on):
        if on and self.scanner is None:
            self.scanner = self.bleak.BleakScanner(detection_callback=self.advert)
            await self.scanner.start()
        elif not on and self.scanner is not None:
            s, self.scanner = self.scanner, None
            try:
                await s.stop()
            except Exception:
                pass

    async def step(self):
        now = clock()
        if self.task is not None and self.task.done():
            e = None if self.task.cancelled() else self.task.exception()
            self.task = None
            self.retry = now + RETRY_S
            if e is not None:
                log("Rangefinder:", e)
            self.status(state=self.idle(), connected=False, error=None if e is None else str(e))
        if self.rest is not None and now - self.rest["heard"] >= QUIET_S:
            self.rest = None
            log("It's off: connecting again when it's switched on")
        if self.task is None:
            if self.found is not None and now >= self.retry:
                dev, name = self.found
                self.found = None
                await self.scan(False)          # BlueZ connects better without its own scan running
                self.task = asyncio.create_task(self.session(dev, name))
            else:
                await self.scan(True)
                self.status(state=self.idle(), connected=False)
        self.status.beat()

    def idle(self):
        """What it does without a connection: rests (let go so it can switch off), else looks"""
        return "resting" if self.rest is not None else "looking"

    async def close(self):
        """Stopping: the connection ended (its session disconnects the rangefinder) and the scan stopped"""
        t, self.task = self.task, None
        if t is not None:
            t.cancel()
            try:
                await t
            except BaseException:       # its cancellation, or whatever ended it
                pass
        await self.scan(False)
        self.status.gone()

    async def run(self):
        bluetooth_on()
        self.status(state="looking", connected=False, device=None, addr=None, error=None, readings=0)
        log("Looking for the rangefinder (switch it on)")
        while True:
            try:
                await self.step()
            except Exception as e:      # unattended: whatever went wrong, start again
                log("Bluetooth:", e)
                self.status(state="looking", connected=False, error=str(e))
                await self.scan(False)
                bluetooth_on()
                await asyncio.sleep(5)
            await asyncio.sleep(TICK)


async def serve(reader):
    """The reader till systemd stops it (SIGTERM) or Ctrl-C: then it lets go of the rangefinder before it ends"""
    loop = asyncio.get_running_loop()
    me = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, me.cancel)
    try:
        await reader.run()
    except asyncio.CancelledError:
        pass
    finally:
        await reader.close()
        log("Stopped")


def main():
    ap = argparse.ArgumentParser(description="A Bluetooth rangefinder's rangings to the radio's ballistic calculator")
    ap.add_argument("--address", help="that rangefinder's Bluetooth address only")
    a = ap.parse_args()
    import bleak
    asyncio.run(serve(Reader(bleak, Status(), a.address)))


if __name__ == "__main__":
    main()
