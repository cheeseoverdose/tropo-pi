#!/usr/bin/env python3
# test_rangefinder.py - the rangefinder's reader (pi/rangefinder.py) without a rangefinder: the HELIX 1500's rangings
# as the explorer recorded them, decoded (in metres and along the line of sight whatever its display shows); what
# isn't one; which device heard is the rangefinder; the status file and its beat; and the reader itself against a
# stand-in for bleak: looking, the HELIX heard and connected, its rangings sent to the radio as aims, what isn't
# sent, the link lost and found again, a connection that fails; and an aim as the cable's owner finds it.
#
#   python3 -m unittest discover -s tests

import asyncio
import json
import os
import signal
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import aim          # noqa: E402
import rangefinder  # noqa: E402


class TestParse(unittest.TestCase):
    def test_recorded(self):
        # What a HELIX 1500 (firmware 3.0) sent, and what its display showed: metres, then yards, then HCD
        for hexed, want, shown in (
                ("f5 02 78 04", (63.2, 4), "63 m"), ("f5 00 52 06", (8.2, 6), "8 m"),
                ("f5 00 5a f4", (9.0, -12), "9 m"), ("f5 00 40 fe", (6.4, -2), "6 m"),
                ("f5 01 35 06", (30.9, 6), "31 m"),
                ("f5 01 38 06", (31.2, 6), "34 yd: metres all the same"),
                ("f5 01 cb 08", (45.9, 8), "50 yd"),
                ("f5 00 2f 16", (4.7, 22), "HCD 4 m: the line of sight's all the same")):
            p = rangefinder.parse(bytes.fromhex(hexed))
            self.assertEqual((p["range_m"], p["incline"]), want, shown)

    def test_not_a_ranging(self):
        self.assertIsNone(rangefinder.parse(bytes.fromhex("f4 02 78 04")))     # another first byte
        self.assertIsNone(rangefinder.parse(bytes.fromhex("f5 02 78")))        # short
        self.assertIsNone(rangefinder.parse(bytes.fromhex("f5 02 78 04 00")))  # long
        self.assertIsNone(rangefinder.parse(bytes.fromhex("f5 02 78 5b")))     # 91° up
        self.assertIsNone(rangefinder.parse(b""))
        self.assertEqual(rangefinder.parse(bytes.fromhex("f5 00 00 05")), {"range_m": None, "incline": 5})
        self.assertEqual(rangefinder.parse(bytes.fromhex("f5 ff ff fb")), {"range_m": None, "incline": -5})
        self.assertEqual(rangefinder.parse(bytearray.fromhex("f5 00 0a a6"))["incline"], -90)


class Dev:
    def __init__(self, address, name=None):
        self.address, self.name = address, name


class Adv:
    def __init__(self, service_uuids=None, local_name=None):
        self.service_uuids = service_uuids or []
        self.local_name = local_name


class TestMatch(unittest.TestCase):
    def test_which(self):
        helix = Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K")
        self.assertTrue(rangefinder.is_rangefinder(helix, Adv(local_name="Helix 1.5K")))
        self.assertTrue(rangefinder.is_rangefinder(Dev("E4:1D:B2:0B:57:9F"), Adv(
            service_uuids=["0000180a-0000-1000-8000-00805f9b34fb", rangefinder.ELEMENT_SVC.upper()])))
        self.assertTrue(rangefinder.is_rangefinder(helix, Adv()))                   # its name as BlueZ has it
        for d, a in ((Dev("7C:B8:DA:29:54:91", "EOSR6m2_295490"), Adv(["00010000-0000-1000-0000-d8492fffa821"])),
                     (Dev("4C:5B:B3:71:80:36", "LMC-368071-T716"), Adv()), (Dev("2A:C5:C8:08:7E:82"), Adv(["fdf7"])),
                     (Dev("11:22:33:44:55:66", "Helixer"), Adv())):
            self.assertFalse(rangefinder.is_rangefinder(d, a), d.name)
        # One asked for by its address: that one only
        self.assertTrue(rangefinder.is_rangefinder(Dev("e4:1d:b2:0b:57:9f"), Adv(), "E4:1D:B2:0B:57:9F"))
        self.assertFalse(rangefinder.is_rangefinder(helix, Adv(local_name="Helix 1.5K"), "AA:BB:CC:DD:EE:FF"))


class TestStatus(unittest.TestCase):
    def test_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = rangefinder.Status(tmp)
            path = os.path.join(tmp, "status.json")
            st(state="looking", connected=False)
            with open(path) as f:
                got = json.load(f)
            self.assertEqual((got["state"], got["connected"]), ("looking", False))
            os.remove(path)
            st(state="looking")                         # no change: not written
            self.assertFalse(os.path.exists(path))
            st.beat()                                   # not yet
            self.assertFalse(os.path.exists(path))
            with mock.patch.object(rangefinder, "BEAT_S", 0):
                st.beat()                               # the beat: written again, as it was
            with open(path) as f:
                self.assertEqual(json.load(f)["state"], "looking")
        rangefinder.Status(os.path.join(tmp, "gone"))(state="looking")      # no folder: nothing, and no error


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
    fails = None

    def __init__(self, dev, timeout=None):
        self.dev, self.timeout, self.is_connected, self.notify = dev, timeout, False, {}
        Client.made.append(self)

    async def connect(self):
        if Client.fails:
            raise Client.fails
        self.is_connected = True

    async def start_notify(self, uuid, cb):
        self.notify[uuid] = cb

    async def disconnect(self):
        self.is_connected = False


class TestReader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        Scanner.made, Client.made, Client.fails = [], [], None
        for p in (mock.patch.object(rangefinder, "TICK", 0.01), mock.patch.object(rangefinder, "log", lambda *a: None),
                  mock.patch.object(rangefinder, "bluetooth_on", lambda: None)):
            p.start()
            self.addCleanup(p.stop)
        self.sent = []

        def send(range_m, incline):
            if range_m > 9999:
                raise ValueError("A range is 1 to 9999 m")
            self.sent.append((range_m, incline))
        self.rd = rangefinder.Reader(types.SimpleNamespace(BleakScanner=Scanner, BleakClient=Client),
                                     rangefinder.Status(self.tmp.name), send=send)

    def status(self):
        with open(os.path.join(self.tmp.name, "status.json")) as f:
            return json.load(f)

    async def settle(self):
        for _ in range(20):
            await asyncio.sleep(0.01)

    def test_rangings(self):
        async def go():
            await self.rd.step()
            sc = Scanner.made[-1]
            self.assertTrue(sc.running)
            self.assertEqual((self.status()["state"], self.status()["connected"]), ("looking", False))
            sc.cb(Dev("7C:B8:DA:29:54:91", "EOSR6m2_295490"), Adv(local_name="EOSR6m2_295490"))   # a camera
            await self.rd.step()
            self.assertEqual(Client.made, [])
            sc.cb(Dev("E4:1D:B2:0B:57:9F", None), Adv(["0000180a-0000-1000-8000-00805f9b34fb",
                                                      rangefinder.ELEMENT_SVC], "Helix 1.5K"))
            await self.rd.step()
            self.assertFalse(sc.running)                # the scan stops for the connection
            await self.settle()
            cl = Client.made[-1]
            self.assertTrue(cl.is_connected)
            self.assertEqual(cl.timeout, rangefinder.CONNECT_S)
            st = self.status()
            self.assertEqual((st["state"], st["connected"], st["device"], st["addr"]),
                             ("connected", True, "Helix 1.5K", "E4:1D:B2:0B:57:9F"))
            cb = cl.notify[rangefinder.NUS_TX]
            cb(None, bytearray.fromhex("f5 02 78 04"))
            cb(None, bytearray.fromhex("f5 00 5a f4"))
            cb(None, bytearray(b"hello"))               # not a ranging: left
            cb(None, bytearray.fromhex("f5 00 00 03"))  # no range: not sent
            self.assertEqual(self.sent, [(63.2, 4), (9.0, -12)])
            st = self.status()
            self.assertEqual((st["readings"], st["last"]["range_m"], st["last"]["incline"]), (2, 9.0, -12))
            self.assertNotIn("error", st["last"])
            cb(None, bytearray.fromhex("f5 ff fe 00"))  # 6553.4 m: sent; past the radio's 9999 it would be refused
            self.assertEqual(self.sent[-1], (6553.4, 0))
            # Switched off: looking again, and once it's back (after the wait between tries) connected again
            cl.is_connected = False
            await self.settle()
            await self.rd.step()
            self.assertIsNone(self.rd.task)
            self.assertTrue(Scanner.made[-1].running)
            self.assertEqual((self.status()["state"], self.status()["connected"]), ("looking", False))
            Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
            await self.rd.step()
            self.assertIsNone(self.rd.task)             # not before the wait
            self.rd.retry = 0
            await self.rd.step()
            await self.settle()
            self.assertEqual(len(Client.made), 2)
            self.assertEqual(self.status()["state"], "connected")
        asyncio.run(go())

    def test_refused(self):
        async def go():
            async def connect():
                await self.rd.step()
                Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
                await self.rd.step()
                await self.settle()
            await connect()
            cl = Client.made[-1]
            with mock.patch.object(self.rd, "send", side_effect=ValueError("A range is 1 to 9999 m")):
                cl.notify[rangefinder.NUS_TX](None, bytearray.fromhex("f5 02 78 04"))
            last = self.status()["last"]
            self.assertEqual((last["range_m"], last["error"]), (63.2, "A range is 1 to 9999 m"))
            cl.is_connected = False
            await self.settle()
            # A connection that fails: said, and tried again after the wait
            Client.fails = TimeoutError("timed out")
            await self.rd.step()
            self.rd.retry = 0
            Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
            await self.rd.step()
            await self.settle()
            await self.rd.step()
            st = self.status()
            self.assertEqual((st["state"], st["connected"], st["error"]), ("looking", False, "timed out"))
            self.assertTrue(Scanner.made[-1].running)
        asyncio.run(go())

    def test_idle(self):
        """Connected, it never switches itself off: let go 30 s after the last ranging; still on 8 s later,
        connected again; quiet, off till it's switched on again"""
        async def go():
            now = [1000.0]

            def heard():
                Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
            with mock.patch.object(rangefinder, "clock", lambda: now[0]):
                await self.rd.step()
                heard()
                await self.rd.step()
                await self.settle()
                cl = Client.made[-1]
                self.assertTrue(cl.is_connected)
                # A ranging keeps it: 30 s from that one
                now[0] += rangefinder.IDLE_S - 10
                cl.notify[rangefinder.NUS_TX](None, bytearray.fromhex("f5 02 78 04"))
                now[0] += rangefinder.IDLE_S - 10
                await self.settle()
                self.assertTrue(cl.is_connected)
                now[0] += 20
                await self.settle()
                self.assertFalse(cl.is_connected)       # let go
                await self.rd.step()
                st = self.status()
                self.assertEqual((st["state"], st["connected"], st["readings"]), ("resting", False, 1))
                self.assertTrue(Scanner.made[-1].running)
                # Heard as it switches itself off: left alone, past the wait between tries too
                now[0] += 4
                heard()
                await self.rd.step()
                self.assertIsNone(self.rd.task)
                self.assertEqual(self.status()["state"], "resting")
                # Then quiet: it's off. On again: connected again
                now[0] += rangefinder.QUIET_S
                await self.rd.step()
                self.assertEqual(self.status()["state"], "looking")
                heard()
                await self.rd.step()
                await self.settle()
                self.assertEqual(len(Client.made), 2)
                cl = Client.made[-1]
                self.assertTrue(cl.is_connected)
                self.assertEqual(self.status()["state"], "connected")
                # Its own timeout longer than the minute: still heard 8 s after the let-go, so connected again
                now[0] += rangefinder.IDLE_S
                await self.settle()
                self.assertFalse(cl.is_connected)
                await self.rd.step()
                now[0] += rangefinder.STILL_ON_S
                heard()
                self.assertIsNone(self.rd.rest)
                await self.rd.step()
                await self.settle()
                self.assertEqual(len(Client.made), 3)
                self.assertTrue(Client.made[-1].is_connected)
        asyncio.run(go())

    def test_stopped(self):
        """Stopped (systemd's SIGTERM): the rangefinder let go before it ends, else BlueZ keeps the link and it stays
        on; the status file gone"""
        async def go():
            t = asyncio.ensure_future(rangefinder.serve(self.rd))
            await self.settle()
            Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
            await self.settle()
            cl = Client.made[-1]
            self.assertTrue(cl.is_connected)
            self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "status.json")))
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.wait_for(t, 5)
            self.assertFalse(cl.is_connected)
            self.assertFalse(Scanner.made[-1].running)
            self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "status.json")))
        asyncio.run(go())

    def test_one_asked_for(self):
        async def go():
            self.rd.address = "AA:BB:CC:DD:EE:FF"
            await self.rd.step()
            Scanner.made[-1].cb(Dev("E4:1D:B2:0B:57:9F", "Helix 1.5K"), Adv(local_name="Helix 1.5K"))
            await self.rd.step()
            self.assertEqual(Client.made, [])           # not that one
        asyncio.run(go())


class TestSend(unittest.TestCase):
    def test_aim(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(aim, "SPOOL", tmp):
            rangefinder.send(63.2, 4)
            a = aim.peek()
            self.assertEqual((a["source"], a["bearing"], a["incline"], a["range"]), ("R", None, 4, 63.2))
            self.assertTrue(aim.sentence(a["seq"], a["source"], a["bearing"], a["ref"], a["incline"], a["range"])
                            .startswith("$PTNBA,%d,R,,,4.0,63.2*" % (a["seq"] % 100000)))
            with self.assertRaises(ValueError):
                rangefinder.send(12000.0, 4)        # past what the radio takes


if __name__ == "__main__":
    unittest.main()
