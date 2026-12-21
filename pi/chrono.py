#!/usr/bin/env python3
# chrono.py - a radar chronograph's shots on the Pi, for the radio's ballistic calculator: FX's Pocket Chronograph Pro
# over its Bluetooth connection (paired once, with the 6-digit code its About screen shows), its Pocket D1 and V2 from
# what they broadcast (no connection, no pairing). The panel shows the string and puts its average into the radio's
# Velocity (More > Ballistics > Chronograph, tramper_pi.py).
#
# As a service (tramper-chrono.service) it listens only while the panel asks, and keeps:
#
#   /var/lib/tramper-pi/chrono/shots.jsonl   each shot heard, a JSON line: {"t", "fps", "kind", "dev", "addr", ...}
#   /run/tramper-chrono/status.json          what it is doing: off, looking, hearing, connecting, pairing, connected
#
# and reads what the panel leaves in /run/tramper-chrono: listen.json ({"until": <seconds since 1970>}: listen till
# then; no file, no listening) and passkey (the Pro's 6 digits, typed on the page: the next pairing takes them).
#
# What the chronographs send, as the MIT-licensed Chrono Lite client documents it (github.com/winedarksea/
# flutter-fx-pocket-chrono; FX calls the Pro an open platform):
#
#   Pocket V2, D1   manufacturer data under company 0x0059: 0x30, a length, the firmware (2 and 2 bytes), the model
#                   (57 65 FD CE: V2, 57 65 FD CD: D1), the battery in %, the shot counter and the last shot's
#                   velocity in fps (2 bytes each, big endian), maybe a signal byte. A shot is the counter moving on.
#                   Another model of the same family (57 65 FD and another byte: an older Pocket, say) is read the
#                   same way; an FX-looking device whose broadcast isn't read is logged, for the README's test
#   Pocket Pro      service 5445883a-3cab-42e5-b625-ca4e243f5a2c; its characteristic ...5a2d notifies each shot as
#                   ASCII "fps,angle,bc,drag" ("2787.4,1.5,0.000,0"; the BC only below 1280 fps)
#
#   sudo python3 chrono.py           as the service runs it
#   sudo python3 chrono.py --now     listen now, whatever the panel says (the Pro's code is asked for here)
#
# It only ever reads the chronograph, and pairs with the Pro.

import argparse
import asyncio
import json
import math
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ble_agent  # noqa: E402

NORDIC = 0x0059
POCKET = 0x30
MODELS = {b"\x57\x65\xfd\xce": "v2", b"\x57\x65\xfd\xcd": "d1"}
FAMILY = b"\x57\x65\xfd"       # an FX Pocket's model begins so: one not known by name is read the same way
PRO_SVC = "5445883a-3cab-42e5-b625-ca4e243f5a2c"
PRO_SHOT = "5445883a-3cab-42e5-b625-ca4e243f5a2d"
PRO_NAME = "FX Pocket Pro"
NAMES = {"v2": "FX Pocket V2", "d1": "FX Pocket D1", "pro": "FX Pocket Pro", "pocket": "FX Pocket Chronograph"}
FX_NAME = re.compile(r"\bFX\b|chrono", re.I)     # a name an FX chronograph may advertise
DRAG = {1: "G1", 2: "G7", 3: "RA4", 4: "GA"}        # the drag model of the Pro's BC; 0: none

DATA = os.environ.get("CHRONO_DIR", "/var/lib/tramper-pi/chrono")
RUN = os.environ.get("CHRONO_RUN", "/run/tramper-chrono")
SHOTS = "shots.jsonl"
KEEP = 2000                 # the newest shots kept in the log
TRIM_BYTES = 400000         # the log is cut back to KEEP shots past this size
HEARD_S = 5.0               # a broadcaster not heard for this long is gone
UNREAD_LINES = 20           # what an FX-looking device sends that isn't read: this many lines a listening, at most
PASSKEY_S = 25.0            # a pairing waits this long for the code (Bluetooth's own pairing gives up at 30 s)
PASSKEY_OLD_S = 600.0       # a code typed longer ago than this isn't taken
RETRY_S = 5.0               # between tries to connect to the Pro
TICK = 0.5
AGENT_PATH = "/tramper/chrono_agent"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# --- What the chronographs send ---------------------------------------------------------------------------------------

def parse_adv(data):
    """A Pocket V2 or D1's broadcast (the manufacturer data after its company): {model, firmware, battery, counter,
    fps}, or None for anything else"""
    b = bytes(data)
    if len(b) < 15 or b[0] != POCKET:
        return None
    model = MODELS.get(b[6:10]) or ("pocket" if b[6:9] == FAMILY else None)
    if model is None:
        return None
    return {"model": model, "firmware": "%d.%d" % (b[2] | b[3] << 8, b[4]), "battery": b[10],
            "counter": b[11] << 8 | b[12], "fps": b[13] << 8 | b[14]}


def parse_pro(data):
    """One of the Pro's shot notifications: {fps, angle, bc, drag}, or None when it isn't one"""
    try:
        parts = [p.strip() for p in bytes(data).rstrip(b"\0").decode("ascii").split(",")]
        fps, angle, bc, drag = float(parts[0]), float(parts[1]), float(parts[2]), int(parts[3])
    except (UnicodeDecodeError, ValueError, IndexError):
        return None
    if not (math.isfinite(fps) and 0 < fps <= 10000 and math.isfinite(angle) and math.isfinite(bc) and bc >= 0):
        return None
    return {"fps": fps, "angle": angle, "bc": bc, "drag": DRAG.get(drag)}


class Counters:
    """A broadcaster's shots: its counter moving on, by up to 1000 (through 65535 to 0). The first count heard isn't
    one (that shot came before we listened); a count going back is the chronograph started again"""

    def __init__(self):
        self.last = {}

    def shot(self, addr, counter):
        """(a new shot?, shots missed before it)"""
        prev = self.last.get(addr)
        self.last[addr] = counter
        if prev is None:
            return False, 0
        step = (counter - prev) % 65536
        if 0 < step <= 1000:
            return True, step - 1
        return False, 0


# --- What it keeps and says -------------------------------------------------------------------------------------------

class ShotLog:
    """The shots heard, a JSON line each, the newest KEEP of them"""

    def __init__(self, folder=None):
        self.folder = folder or DATA
        self.path = os.path.join(self.folder, SHOTS)

    def add(self, shot):
        os.makedirs(self.folder, exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(shot, separators=(",", ":")) + "\n")
        if os.path.getsize(self.path) > TRIM_BYTES:
            with open(self.path) as f:
                lines = f.readlines()[-KEEP:]
            with open(self.path + ".part", "w") as f:
                f.writelines(lines)
            os.replace(self.path + ".part", self.path)


class Status:
    """What it is doing, for the panel: a small JSON file, rewritten on each change (nowhere without the folder)"""

    def __init__(self, folder=None):
        self.folder = folder or RUN
        self.st = {}

    def __call__(self, **kw):
        if all(self.st.get(k) == v for k, v in kw.items()):
            return
        self.st.update(kw, updated=time.time())
        if not os.path.isdir(self.folder):
            return
        path = os.path.join(self.folder, "status.json")
        try:
            with open(path + ".part", "w") as f:
                json.dump(self.st, f)
            os.replace(path + ".part", path)
        except OSError:
            pass


def listening(folder=None, now=None):
    """Until when the panel wants it listening (seconds since 1970), or None"""
    try:
        with open(os.path.join(folder or RUN, "listen.json")) as f:
            until = float(json.load(f).get("until", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return until if until > (time.time() if now is None else now) else None


def passkey(folder=None, wait=PASSKEY_S, status=None):
    """The Pro's code as typed on the panel: one from the last ten minutes, else whatever comes within `wait` seconds
    (status(passkey=True) meanwhile, for the page to ask); None when none. Taken: the file goes"""
    path = os.path.join(folder or RUN, "passkey")
    end = time.monotonic() + wait
    asked = False
    try:
        while True:
            try:
                age = time.time() - os.path.getmtime(path)
                with open(path) as f:
                    code = f.read().strip()
                os.remove(path)
                if code and age <= PASSKEY_OLD_S:
                    return code
            except OSError:
                pass
            if time.monotonic() >= end:
                return None
            if not asked and status:
                status(passkey=True)
                asked = True
            time.sleep(0.25)
    finally:
        if asked:
            status(passkey=False)


def bluetooth_on():
    """On Linux: unblock and power the adapter"""
    if not sys.platform.startswith("linux"):
        return
    for cmd in (["rfkill", "unblock", "bluetooth"], ["bluetoothctl", "power", "on"]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            pass


# --- Listening --------------------------------------------------------------------------------------------------------

class Listener:
    """While wanted: a scan for the broadcasters' shots and for a Pro, and the Pro's connection when one is there"""

    def __init__(self, bleak, status, shots, always=False, ask=None, folder=None):
        self.bleak, self.status, self.shots = bleak, status, shots
        self.always, self.folder = always, folder
        self.ask = ask or (lambda kind, prompt: passkey(self.folder, status=self.status))
        self.counters = Counters()
        self.heard = {}             # a broadcaster's address: {at, model, battery}
        self.unread = {}            # an FX-looking device's address, its broadcast not read: {at, name, seen, lines}
        self.pro = None             # the Pro last seen, to connect to
        self.task = None            # the Pro's connection
        self.retry = 0.0
        self.scanner = None
        self.agent = None
        self.count = 0

    def wanted(self):
        return self.always or listening(self.folder) is not None

    def record(self, shot):
        shot["t"] = round(time.time(), 3)
        self.shots.add(shot)
        self.count += 1
        self.status(shots=self.count, last={"t": shot["t"], "fps": shot["fps"]})
        log("Shot: %.1f fps (%s)" % (shot["fps"], shot["dev"]) +
            (", %d missed before it" % shot["missed"] if shot.get("missed") else ""))

    def advert(self, dev, adv):
        md = (adv.manufacturer_data or {}).get(NORDIC)
        if md is not None:
            p = parse_adv(md)
            if p is None:
                if bytes(md[:1]) == bytes([POCKET]) or FX_NAME.search(adv.local_name or dev.name or ""):
                    self.not_read(dev, adv)
                return
            self.heard[dev.address] = {"at": time.monotonic(), "model": p["model"], "battery": p["battery"]}
            new, missed = self.counters.shot(dev.address, p["counter"])
            if new and p["fps"] > 0:
                self.record({"fps": p["fps"], "kind": p["model"], "dev": NAMES[p["model"]], "addr": dev.address,
                             "n": p["counter"], "missed": missed, "battery": p["battery"]})
            return
        if PRO_SVC in [u.lower() for u in (adv.service_uuids or [])] or \
                (adv.local_name or dev.name or "").startswith(PRO_NAME):
            self.pro = dev
        elif FX_NAME.search(adv.local_name or dev.name or ""):
            self.not_read(dev, adv)

    def not_read(self, dev, adv):
        """An FX-looking device whose broadcast isn't one it reads (an older model, say): the page says so, and each
        different broadcast is logged (UNREAD_LINES at most) for the README's test"""
        name = adv.local_name or dev.name or dev.address
        u = self.unread.setdefault(dev.address, {"seen": set(), "lines": 0})
        u.update(at=time.monotonic(), name=name)
        data = " ".join("%04x:%s" % (c, bytes(v).hex()) for c, v in sorted((adv.manufacturer_data or {}).items()))
        if data in u["seen"] or u["lines"] >= UNREAD_LINES:
            return
        u["seen"].add(data)
        u["lines"] += 1
        log("Heard %s (%s), not read: data %s, services %s" % (name, dev.address, data or "-",
                                                             ",".join(adv.service_uuids or []) or "-"))

    async def session(self, dev):
        """Connected to a Pro: paired (asking for its code the first time), each shot it notifies, till the link drops
        or listening stops"""
        name = getattr(dev, "name", None) or PRO_NAME
        self.status(state="connecting", device=name, kind="pro", battery=None, addr=dev.address)
        log("Connecting to", name)
        client = self.bleak.BleakClient(dev, timeout=20.0)
        await client.connect()
        try:
            self.status(state="pairing")
            await ble_agent.make_default(self.agent)
            try:
                paired = await client.pair()
            except Exception as e:
                paired, why = False, e
            else:
                why = "it said no"
            if not paired:
                raise RuntimeError("Not paired with the chronograph (%s): type the 6 digits its About screen shows, "
                                   "then it tries again" % why)

            def notified(_, data):
                p = parse_pro(data)
                if p is None:
                    log("Not a shot:", bytes(data)[:40])
                    return
                shot = {"fps": round(p["fps"], 1), "kind": "pro", "dev": name, "addr": dev.address,
                        "angle": round(p["angle"], 1)}
                if p["bc"] > 0 and p["drag"]:
                    shot.update(bc=round(p["bc"], 4), drag=p["drag"])
                self.record(shot)
            await client.start_notify(PRO_SHOT, notified)
            self.status(state="connected", error=None)
            log("Connected: each shot comes through")
            while client.is_connected and self.wanted():
                await asyncio.sleep(TICK)
            log("Link lost" if self.wanted() else "Stopped listening")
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

    async def quiet(self):
        """Not listening: no scan, no connection, no agent"""
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except BaseException:
                pass
            self.task = None
        await self.scan(False)
        if self.agent is not None:
            await ble_agent.stop(self.agent)
            self.agent = None
        self.heard.clear()
        self.unread.clear()
        self.counters = Counters()
        self.pro = None
        self.status(state="off", device=None, kind=None, battery=None, addr=None, passkey=False)

    async def step(self):
        """One look at what's wanted and what's there"""
        if not self.wanted():
            await self.quiet()
            return
        if self.agent is None:
            bluetooth_on()
            self.agent = await ble_agent.start(AGENT_PATH, self.ask, lambda kind, text: log(kind, text),
                                               "chronograph")
        if self.task is not None and self.task.done():
            try:
                self.task.result()
            except asyncio.CancelledError:
                pass
            except Exception as e:
                log("The Pro:", e)
                self.status(error=str(e))
            self.task, self.retry = None, time.monotonic() + RETRY_S
        if self.task is None:
            if self.pro is not None and time.monotonic() >= self.retry:
                await self.scan(False)
                dev, self.pro = self.pro, None
                self.task = asyncio.ensure_future(self.session(dev))
                return
            await self.scan(True)
            now = time.monotonic()
            near = [(a, h) for a, h in self.heard.items() if now - h["at"] <= HEARD_S]
            odd = [(a, u) for a, u in self.unread.items() if now - u["at"] <= HEARD_S]
            if near:
                addr, h = max(near, key=lambda x: x[1]["at"])
                self.status(state="hearing", device=NAMES[h["model"]], kind=h["model"], battery=h["battery"],
                            addr=addr)
            elif odd:
                addr, u = max(odd, key=lambda x: x[1]["at"])
                self.status(state="unread", device=u["name"], kind=None, battery=None, addr=addr)
            else:
                self.status(state="looking", device=None, kind=None, battery=None, addr=None)

    async def run(self):
        self.status(state="off", device=None, error=None, passkey=False, shots=0)
        while True:
            try:
                await self.step()
            except Exception as e:      # unattended: whatever went wrong, start again
                log("Bluetooth:", e)
                self.status(error=str(e))
                await self.scan(False)
                await asyncio.sleep(3)
            await asyncio.sleep(TICK)


def main():
    ap = argparse.ArgumentParser(description="A radar chronograph's shots for the Pi (FX Pocket Pro, D1, V2)")
    ap.add_argument("--now", action="store_true", help="listen now, whatever the panel says")
    a = ap.parse_args()
    import bleak
    ask = (lambda kind, prompt: input(prompt)) if a.now and sys.stdin.isatty() else None
    lst = Listener(bleak, Status(), ShotLog(), always=a.now, ask=ask)
    log("Chronograph: " + ("listening now" if a.now else "listening when the panel asks (More > Ballistics)"))
    try:
        asyncio.run(lst.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
