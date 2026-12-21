#!/usr/bin/env python3
# test_chrono.py - the chronograph listener (pi/chrono.py) without a chronograph: what the Pocket V2 and D1 broadcast
# and the Pro notifies, decoded; a broadcaster's shots from its counter; the shot log, the status file, the panel's
# listen and passkey files; and the listener itself against a stand-in for bleak: scanning while asked, a D1's shots,
# a Pro found, connected, paired and its shots, a pairing refused, the link lost, listening stopped.
#
#   python3 -m unittest discover -s tests

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import chrono  # noqa: E402


def adv_bytes(counter, fps, model=b"\x57\x65\xfd\xcd", battery=87, kind=0x30, signal=None):
    b = bytes([kind, 0x0e, 0x02, 0x00, 0x07, 0x00]) + model + bytes([battery, counter >> 8, counter & 0xff,
                                                                     fps >> 8, fps & 0xff])
    return b + (bytes([signal]) if signal is not None else b"")


class TestParse(unittest.TestCase):
    def test_adv(self):
        self.assertEqual(chrono.parse_adv(adv_bytes(300, 912, signal=12)),
                         {"model": "d1", "firmware": "2.7", "battery": 87, "counter": 300, "fps": 912})
        self.assertEqual(chrono.parse_adv(adv_bytes(1, 1050, model=b"\x57\x65\xfd\xce"))["model"], "v2")
        self.assertIsNone(chrono.parse_adv(adv_bytes(1, 900)[:14]))                 # short
        self.assertIsNone(chrono.parse_adv(adv_bytes(1, 900, kind=0x20)))           # not a Pocket
        older = chrono.parse_adv(adv_bytes(7, 868, model=b"\x57\x65\xfd\xcf"))   # the family's, not known by name
        self.assertEqual((older["model"], older["counter"], older["fps"]), ("pocket", 7, 868))
        self.assertIsNone(chrono.parse_adv(adv_bytes(1, 900, model=b"\x11\x22\x33\x44")))   # not an FX Pocket
        self.assertIsNone(chrono.parse_adv(b""))

    def test_pro(self):
        self.assertEqual(chrono.parse_pro(b"2787.4,1.5,0.000,0\x00"),
                         {"fps": 2787.4, "angle": 1.5, "bc": 0.0, "drag": None})
        self.assertEqual(chrono.parse_pro(b" 900 , -0.4 , 0.031 , 1 "),
                         {"fps": 900.0, "angle": -0.4, "bc": 0.031, "drag": "G1"})
        self.assertEqual(chrono.parse_pro(b"3200,1.5,0.013,2")["drag"], "G7")
        for bad in (b"3200,1.5,0.013", b"3200", b"", b"\x00\x00", b"abc,1.5,0.013,1", b"3200,1.5,0.013,x",
                    b"NaN,1.5,0.013,1", b"inf,1.5,0.013,1", b"-5,1.5,0.013,1", b"0,1.5,0.013,1",
                    b"99999,1.5,0.013,1", b"3200,nan,0.013,1", b"3200,1.5,-0.013,1", b"\xff\xfe,1,1,1"):
            self.assertIsNone(chrono.parse_pro(bad), bad)

    def test_counters(self):
        c = chrono.Counters()
        self.assertEqual(c.shot("a", 10), (False, 0))      # heard first: the shot before we listened
        self.assertEqual(c.shot("a", 10), (False, 0))      # the same broadcast again
        self.assertEqual(c.shot("a", 11), (True, 0))
        self.assertEqual(c.shot("a", 14), (True, 2))       # two not heard
        self.assertEqual(c.shot("b", 500), (False, 0))     # another chronograph: its own count
        self.assertEqual(c.shot("a", 3), (False, 0))       # started again
        self.assertEqual(c.shot("a", 4), (True, 0))
        c.shot("a", 65535)
        self.assertEqual(c.shot("a", 0), (True, 0))        # round
        self.assertEqual(c.shot("a", 2000), (False, 0))    # too far to be shots: a fresh count


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def test_log(self):
        sl = chrono.ShotLog(os.path.join(self.dir, "chrono"))
        sl.add({"t": 1.0, "fps": 2787.4})
        sl.add({"t": 2.0, "fps": 2790})
        with open(sl.path) as f:
            self.assertEqual([json.loads(x)["fps"] for x in f], [2787.4, 2790])
        with mock.patch.object(chrono, "TRIM_BYTES", 300), mock.patch.object(chrono, "KEEP", 5):
            for i in range(40):
                sl.add({"t": 10.0 + i, "fps": 2700 + i})
        with open(sl.path) as f:
            lines = [json.loads(x) for x in f]
        self.assertLessEqual(len(lines), 9)
        self.assertEqual(lines[-1]["fps"], 2739)                    # the newest kept
        self.assertEqual([x["t"] for x in lines], sorted(x["t"] for x in lines))

    def test_status(self):
        st = chrono.Status(self.dir)
        st(state="looking", device=None)
        path = os.path.join(self.dir, "status.json")
        with open(path) as f:
            self.assertEqual(json.load(f)["state"], "looking")
        t = os.path.getmtime(path)
        os.utime(path, (t - 100, t - 100))
        st(state="looking")                                         # nothing new: not written
        self.assertEqual(os.path.getmtime(path), t - 100)
        st(state="hearing", battery=80)
        with open(path) as f:
            self.assertEqual(json.load(f)["battery"], 80)
        chrono.Status(os.path.join(self.dir, "none"))(state="off")  # no folder: nowhere, no error

    def test_listening(self):
        self.assertIsNone(chrono.listening(self.dir))
        path = os.path.join(self.dir, "listen.json")
        for body, want in (('{"until": %f}' % (time.time() + 60), True), ('{"until": %f}' % (time.time() - 1), None),
                           ("not json", None), ("[1]", None), ('{"until": "x"}', None)):
            with open(path, "w") as f:
                f.write(body)
            got = chrono.listening(self.dir)
            self.assertEqual(got is not None, bool(want), body)

    def test_passkey(self):
        path = os.path.join(self.dir, "passkey")
        with open(path, "w") as f:
            f.write("123 456\n")
        self.assertEqual(chrono.passkey(self.dir, wait=0), "123 456")      # typed before: taken at once
        self.assertFalse(os.path.exists(path))
        with open(path, "w") as f:
            f.write("654321")
        old = time.time() - chrono.PASSKEY_OLD_S - 5
        os.utime(path, (old, old))
        self.assertIsNone(chrono.passkey(self.dir, wait=0))                # too old: not the one
        self.assertFalse(os.path.exists(path))
        said = []

        def later():
            time.sleep(0.4)
            with open(path, "w") as f:
                f.write("111222")
        threading.Thread(target=later).start()
        self.assertEqual(chrono.passkey(self.dir, wait=5, status=lambda **kw: said.append(kw)), "111222")
        self.assertEqual(said, [{"passkey": True}, {"passkey": False}])    # the page asked meanwhile
        said.clear()
        self.assertIsNone(chrono.passkey(self.dir, wait=0.3, status=lambda **kw: said.append(kw)))
        self.assertEqual(said, [{"passkey": True}, {"passkey": False}])


# --- The listener against a stand-in for bleak ------------------------------------------------------------------------

class Dev:
    def __init__(self, address, name=None):
        self.address, self.name = address, name


class Adv:
    def __init__(self, manufacturer_data=None, service_uuids=None, local_name=None):
        self.manufacturer_data = manufacturer_data or {}
        self.service_uuids = service_uuids or []
        self.local_name = local_name


class Scanner:
    made = []

    def __init__(self, detection_callback=None):
        self.cb, self.running = detection_callback, False
        Scanner.made.append(self)

    async def start(self):
        self.running = True

    async def stop(self):
        self.running = False


class Client:
    made = []
    pair_says = True

    def __init__(self, dev, timeout=None):
        self.dev, self.is_connected, self.notify, self.paired = dev, False, {}, False
        Client.made.append(self)

    async def connect(self):
        self.is_connected = True

    async def pair(self):
        if isinstance(Client.pair_says, Exception):
            raise Client.pair_says
        self.paired = Client.pair_says
        return Client.pair_says

    async def start_notify(self, uuid, cb):
        self.notify[uuid] = cb

    async def disconnect(self):
        self.is_connected = False


class TestListener(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run_dir = os.path.join(self.tmp.name, "run")
        os.makedirs(self.run_dir)
        Scanner.made, Client.made, Client.pair_says = [], [], True
        self.agent_calls = []

        async def start(path, ask, log, who):
            self.agent_calls.append(("start", path, who))
            self.ask = ask
            return ("bus", "mgr", path)

        async def make_default(agent):
            self.agent_calls.append(("default",))

        async def stop(agent):
            self.agent_calls.append(("stop",))
        for name, fn in (("start", start), ("make_default", make_default), ("stop", stop)):
            p = mock.patch.object(chrono.ble_agent, name, fn)
            p.start()
            self.addCleanup(p.stop)
        for p in (mock.patch.object(chrono, "bluetooth_on", lambda: None), mock.patch.object(chrono, "TICK", 0.01),
                  mock.patch.object(chrono, "log", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        self.bleak = types.SimpleNamespace(BleakScanner=Scanner, BleakClient=Client)
        self.shots = chrono.ShotLog(os.path.join(self.tmp.name, "chrono"))
        self.lst = chrono.Listener(self.bleak, chrono.Status(self.run_dir), self.shots, folder=self.run_dir)

    def listen(self, on=True):
        path = os.path.join(self.run_dir, "listen.json")
        if on:
            with open(path, "w") as f:
                json.dump({"until": time.time() + 3600}, f)
        elif os.path.exists(path):
            os.remove(path)

    def status(self):
        with open(os.path.join(self.run_dir, "status.json")) as f:
            return json.load(f)

    def logged(self):
        try:
            with open(self.shots.path) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def test_broadcaster(self):
        async def go():
            await self.lst.step()
            self.assertEqual(self.status()["state"], "off")
            self.assertEqual(Scanner.made, [])                      # not asked: no scan
            self.listen()
            await self.lst.step()
            self.assertEqual(self.agent_calls, [("start", chrono.AGENT_PATH, "chronograph")])
            sc = Scanner.made[-1]
            self.assertTrue(sc.running)
            self.assertEqual(self.status()["state"], "looking")
            d1 = Dev("C0:01")
            sc.cb(d1, Adv({chrono.NORDIC: adv_bytes(40, 905)}))      # heard: the shot before, not ours
            await self.lst.step()
            st = self.status()
            self.assertEqual((st["state"], st["device"], st["battery"]), ("hearing", "FX Pocket D1", 87))
            self.assertEqual(self.logged(), [])
            sc.cb(d1, Adv({chrono.NORDIC: adv_bytes(40, 905)}))
            sc.cb(d1, Adv({chrono.NORDIC: adv_bytes(41, 912)}))
            sc.cb(d1, Adv({chrono.NORDIC: adv_bytes(41, 912)}))
            sc.cb(d1, Adv({chrono.NORDIC: adv_bytes(44, 899)}))
            sc.cb(Dev("C0:02"), Adv({0x004c: b"\x02\x15"}))        # someone else's broadcast
            sc.cb(Dev("C0:03"), Adv({chrono.NORDIC: adv_bytes(5, 950, kind=0x31)}))
            got = self.logged()
            self.assertEqual([(s["fps"], s["kind"], s["missed"], s["n"]) for s in got],
                             [(912, "d1", 0, 41), (899, "d1", 2, 44)])
            self.assertEqual(self.status()["shots"], 2)
            self.assertEqual(self.status()["last"]["fps"], 899)
            self.lst.heard["C0:01"]["at"] -= chrono.HEARD_S + 1     # not heard for a while: gone
            await self.lst.step()
            self.assertEqual(self.status()["state"], "looking")
            self.listen(False)
            await self.lst.step()
            self.assertFalse(sc.running)
            self.assertEqual(self.status()["state"], "off")
            self.assertEqual(self.agent_calls[-1], ("stop",))
        asyncio.run(go())

    def test_pro(self):
        async def go():
            self.listen()
            await self.lst.step()
            sc = Scanner.made[-1]
            sc.cb(Dev("C1:00", "FX Pocket Pro 7731"), Adv(service_uuids=[chrono.PRO_SVC.upper()]))
            await self.lst.step()
            self.assertFalse(sc.running)                            # connecting: the scan stops
            for _ in range(20):
                await asyncio.sleep(0.01)
            cl = Client.made[-1]
            self.assertTrue(cl.is_connected and cl.paired)
            self.assertIn(("default",), self.agent_calls)           # the agent BlueZ's default for the pairing
            st = self.status()
            self.assertEqual((st["state"], st["device"], st["kind"], st["error"]),
                             ("connected", "FX Pocket Pro 7731", "pro", None))
            cb = cl.notify[chrono.PRO_SHOT]
            cb(None, bytearray(b"2787.4,1.5,0.000,0\x00"))
            cb(None, bytearray(b"912.36,0.2,0.0312,1"))
            cb(None, bytearray(b"garbage"))
            got = self.logged()
            self.assertEqual([(s["fps"], s["kind"], s["angle"], s.get("bc"), s.get("drag")) for s in got],
                             [(2787.4, "pro", 1.5, None, None), (912.4, "pro", 0.2, 0.0312, "G1")])
            cl.is_connected = False                                 # out of range
            for _ in range(10):
                await asyncio.sleep(0.01)
            await self.lst.step()
            self.assertIsNone(self.lst.task)
            self.assertTrue(Scanner.made[-1].running)               # looking again
            sc2 = Scanner.made[-1]
            sc2.cb(Dev("C1:00", None), Adv(local_name="FX Pocket Pro 7731"))   # by name alone
            await self.lst.step()
            self.assertIsNone(self.lst.task)                        # not before the wait between tries
            self.lst.retry = 0
            await self.lst.step()
            self.assertIsNotNone(self.lst.task)
            for _ in range(20):
                await asyncio.sleep(0.01)
            self.assertEqual(self.status()["state"], "connected")
            self.listen(False)                                      # stop: the link goes
            await self.lst.step()
            self.assertFalse(Client.made[-1].is_connected)
            self.assertEqual(self.status()["state"], "off")
        asyncio.run(go())

    def test_pairing_refused(self):
        async def go():
            self.listen()
            await self.lst.step()
            Client.pair_says = False
            Scanner.made[-1].cb(Dev("C1:00", "FX Pocket Pro"), Adv(service_uuids=[chrono.PRO_SVC]))
            await self.lst.step()
            for _ in range(20):
                await asyncio.sleep(0.01)
            await self.lst.step()
            st = self.status()
            self.assertIn("Not paired", st["error"])
            self.assertIn("About screen", st["error"])
            self.assertFalse(Client.made[-1].is_connected)
            self.assertTrue(Scanner.made[-1].running)
            Client.pair_says = RuntimeError("Authentication Failed")
            self.lst.retry = 0
            Scanner.made[-1].cb(Dev("C1:00", "FX Pocket Pro"), Adv(service_uuids=[chrono.PRO_SVC]))
            await self.lst.step()
            for _ in range(20):
                await asyncio.sleep(0.01)
            await self.lst.step()
            self.assertIn("Authentication Failed", self.status()["error"])
        asyncio.run(go())

    def test_unread(self):
        """An FX-looking device whose broadcast it doesn't read: the page says so, the log has what it sends"""
        lines = []
        with mock.patch.object(chrono, "log", lambda *a: lines.append(" ".join(str(x) for x in a))):
            async def go():
                self.listen()
                await self.lst.step()
                sc = Scanner.made[-1]
                sc.cb(Dev("C2:01", "FX Radar"),
                      Adv({0x0499: b"\x05\x01"}, service_uuids=["0000180f-0000-1000-8000-00805f9b34fb"]))
                old = Dev("C2:00", None)
                sc.cb(old, Adv({chrono.NORDIC: b"\x30\x09\x01\x00\x02"}, local_name="FX Chronograph"))
                sc.cb(old, Adv({chrono.NORDIC: b"\x30\x09\x01\x00\x02"}, local_name="FX Chronograph"))  # again
                sc.cb(old, Adv({chrono.NORDIC: b"\x30\x09\x01\x00\x03"}, local_name="FX Chronograph"))
                sc.cb(Dev("C2:02", "Headphones"), Adv({chrono.NORDIC: b"\x01\x02"}))      # not FX: nothing
                await self.lst.step()
                st = self.status()
                self.assertEqual((st["state"], st["device"]), ("unread", "FX Chronograph"))
                self.assertEqual(self.logged(), [])
                self.assertEqual(len([x for x in lines if x.startswith("Heard FX Chronograph")]), 2)
                self.assertTrue(any("0059:3009010002" in x for x in lines))
                self.assertTrue(any("Heard FX Radar (C2:01), not read: data 0499:0501, services 0000180f" in x
                                    for x in lines))
                self.assertFalse(any("Headphones" in x for x in lines))
                for i in range(40):                                     # a talkative one: so many lines at most
                    sc.cb(old, Adv({chrono.NORDIC: bytes([0x30, 0x09, i])}, local_name="FX Chronograph"))
                self.assertEqual(len([x for x in lines if "FX Chronograph" in x]), chrono.UNREAD_LINES)
                for u in self.lst.unread.values():
                    u["at"] -= chrono.HEARD_S + 1
                await self.lst.step()
                self.assertEqual(self.status()["state"], "looking")
            asyncio.run(go())

    def test_ask(self):
        """The agent's question goes to the panel: a code typed there"""
        async def go():
            self.listen()
            await self.lst.step()
            with open(os.path.join(self.run_dir, "passkey"), "w") as f:
                f.write("246810")
            self.assertEqual(self.ask("passkey", "Type the 6 digits"), "246810")
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
