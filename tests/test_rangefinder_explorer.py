#!/usr/bin/env python3
# test_rangefinder_explorer.py - finding where a rangefinder puts its range and angle (pi/rangefinder_explorer.py):
# each encoding it looks for (integers of every width and order, scaled; floats; packed BCD; text), the other unit,
# the angle as degrees, degrees + 90, without its sign, its cosine or radians, the horizontal distance worked out; and
# a whole run against a made-up rangefinder (its GATT listed, read and listened to, five targets typed) that says
# where its numbers are, noise and all.
#
#   python3 -m unittest discover -s tests

import asyncio
import math
import os
import random
import struct
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import rangefinder_explorer as rx  # noqa: E402


def where(found, enc=None, label=None, scale=None):
    return {(at, e, lb, s) for at, e, lb, s, _ in found
            if (enc is None or e == enc) and (label is None or lb == label) and (scale is None or s == scale)}


class TestHits(unittest.TestCase):
    def test_integers(self):
        p = bytes([0xA5, 0x02]) + struct.pack("<H", 4125) + struct.pack("<h", -82) + b"\x00\x10"
        self.assertIn((2, "u16le", "m", 10), where(rx.hits(p, "range", 412.5, rx.tolerance(1))))
        self.assertIn((4, "i16le", "deg", 10), where(rx.hits(p, "angle", -8.2, rx.tolerance(1))))
        p = bytes([0x01]) + struct.pack(">I", 412500) + struct.pack(">h", 8200)
        self.assertIn((1, "u32be", "m", 1000), where(rx.hits(p, "range", 412.5, rx.tolerance(1))))
        self.assertIn((5, "i16be", "|deg|", 1000), where(rx.hits(p, "angle", -8.2, rx.tolerance(1))))
        p = struct.pack("<H", 4125 // 10 * 10 + 3)          # the screen showed 412, sent 412.3 in dm
        self.assertIn((0, "u16le", "m", 10), where(rx.hits(p, "range", 412, rx.tolerance(0))))

    def test_other_unit_and_angle_forms(self):
        yd = round(412.5 / rx.YARD * 10)                     # meters on the screen, yards in tenths sent
        self.assertIn((0, "u16le", "yd", 10), where(rx.hits(struct.pack("<H", yd), "range", 412.5, rx.tolerance(1))))
        self.assertIn((0, "u16le", "m", 1),
                      where(rx.hits(struct.pack("<H", 377), "range", 412.0, rx.tolerance(0), unit="yd")))
        a = -8.2
        self.assertIn((0, "u16le", "deg+90", 10), where(rx.hits(struct.pack("<H", 818), "angle", a, 0.1)))
        cos = round(math.cos(math.radians(a)) * 10000)
        self.assertIn((0, "u16le", "cos", 10000), where(rx.hits(struct.pack("<H", cos), "angle", a, 0.1)))
        self.assertIn((0, "f32le", "rad", 1),
                      where(rx.hits(struct.pack("<f", math.radians(a)), "angle", a, 0.1)))

    def test_floats_bcd_text(self):
        self.assertIn((3, "f32le", "m", 1),
                      where(rx.hits(b"\x10\x20\x30" + struct.pack("<f", 412.46), "range", 412.5, rx.tolerance(1))))
        self.assertIn((0, "f64be", "m", 1), where(rx.hits(struct.pack(">d", 412.5), "range", 412.5, 0.1)))
        self.assertIn((1, "bcd24", "m", 100), where(rx.hits(b"\xEE\x04\x12\x50", "range", 412.5, rx.tolerance(1))))
        t = b"$LRF,0412.5,M,-08.2*3A\r\n"
        self.assertIn((-1, "ascii#0", "m", 1), where(rx.hits(t, "range", 412.5, rx.tolerance(1))))
        self.assertIn((-1, "ascii#1", "deg", 1), where(rx.hits(t, "angle", -8.2, rx.tolerance(1))))

    def test_nothing_from_zeros(self):
        self.assertEqual(rx.hits(bytes(20), "range", 412.5, 0.1), [])

    def test_parse(self):
        ex = rx.Explorer(lambda *a: None, None)
        got = ex.parse("412,5 -8")
        self.assertEqual([(k, v) for k, v, _ in got][:2], [("range", 412.5), ("angle", -8.0)])
        self.assertEqual(got[2][0], "level")
        self.assertAlmostEqual(got[2][1], 412.5 * math.cos(math.radians(8)), places=6)
        self.assertEqual([k for k, _, _ in ex.parse("412")], ["range"])
        self.assertEqual(ex.parse("q"), [])

    def test_describe(self):
        self.assertEqual(rx.describe("u16le", "m", 10), "meters in 1/10, u16le")
        self.assertEqual(rx.describe("f32be", "rad", 1), "radians float32be")
        self.assertEqual(rx.describe("ascii#1", "deg", 1), "degrees as text")


# --- A made-up rangefinder: a packet per range on fff1 (type, range in dm, angle in 0.1 degree, the HCD in dm, a
# counter, noise), its battery readable on 2a19, its name on 2a00 -------------------------------------------------

class Desc:
    def __init__(self, uuid, handle):
        self.uuid, self.handle = uuid, handle


class Char:
    def __init__(self, uuid, handle, props, value=b""):
        self.uuid, self.handle, self.properties, self.value = uuid, handle, props, value
        self.description = "Unknown"
        self.descriptors = [Desc("00002902-0000-1000-8000-00805f9b34fb", handle + 1)] if "notify" in props else []


class Svc:
    def __init__(self, uuid, chars):
        self.uuid, self.characteristics, self.description = uuid, chars, "Unknown"


class FakeLrf:
    def __init__(self):
        self.data = Char("0000fff1-0000-1000-8000-00805f9b34fb", 10, ["notify"])
        self.batt = Char("00002a19-0000-1000-8000-00805f9b34fb", 20, ["read"], b"\x55")
        self.name = Char("00002a00-0000-1000-8000-00805f9b34fb", 3, ["read"], b"TITAN 3K")
        self.cmd = Char("0000fff2-0000-1000-8000-00805f9b34fb", 13, ["write-without-response"])
        self.services = [Svc("00001800-0000-1000-8000-00805f9b34fb", [self.name]),
                         Svc("0000180f-0000-1000-8000-00805f9b34fb", [self.batt]),
                         Svc("0000fff0-0000-1000-8000-00805f9b34fb", [self.data, self.cmd])]
        self.cb, self.n, self.writes = None, 0, []
        self.rng = random.Random(5)

    async def read_gatt_char(self, ch):
        return bytearray(ch.value)

    async def read_gatt_descriptor(self, handle):
        return bytearray(b"\x00\x00")

    async def start_notify(self, ch, cb):
        self.cb = cb

    async def write_gatt_char(self, *a, **k):
        self.writes.append(a)

    def fire(self, range_m, angle):
        self.n += 1
        hcd = range_m * math.cos(math.radians(angle))
        p = bytes([0x52]) + struct.pack("<HhHB", round(range_m * 10), round(angle * 10), round(hcd * 10), self.n)
        p += bytes(self.rng.randrange(256) for _ in range(9))
        self.cb(self.data, bytearray(p))
        self.cb(self.data, bytearray(b"\x42" + bytes(self.rng.randrange(256) for _ in range(12))))   # another kind


class FakeConsole:
    def __init__(self, items):
        self.items = list(items)

    def ask(self, prompt, timeout=None):
        while self.items:
            it = self.items.pop(0)
            if callable(it):
                it()                    # the rangefinder ranges before you type
                continue
            return it
        return None


class TestRun(unittest.TestCase):
    def test_finds_them(self):
        lrf = FakeLrf()
        shots = [(412.5, -8.2), (153.4, 3.1), (968.0, -14.6), (77.9, 21.4), (1520.3, -2.7)]
        items = []
        for r, a in shots:
            items += [lambda r=r, a=a: lrf.fire(r, a), "%.1f %.1f" % (r, a)]
        items.append("q")
        with tempfile.TemporaryDirectory() as d:
            log = rx.Log(os.path.join(d, "x.txt"), quiet=True)
            ex = rx.Explorer(log, FakeConsole(items))

            async def go():
                await rx.gatt(lrf, ex, log)
                await rx.targets_loop(ex, ex.console, log, lrf)
            asyncio.run(go())
            ex.report(final=True)
            log.close()
            with open(os.path.join(d, "x.txt")) as f:
                text = f.read()
        self.assertEqual(lrf.writes, [])                     # it never writes
        self.assertEqual(len(ex.marks), 5)
        rng = rx.consistent(ex.marks, "range")
        self.assertEqual(rng[0][0], ("notify fff1", 1, "u16le", "m", 10))
        self.assertEqual(rng[0][1], 5)
        ang = rx.consistent(ex.marks, "angle")
        self.assertEqual(ang[0][0], ("notify fff1", 3, "i16le", "deg", 10))
        self.assertTrue(all(k[1] == 3 for k, _ in ang))      # nothing else held all five
        lvl = rx.consistent(ex.marks, "level")
        self.assertIn(("notify fff1", 5, "u16le", "m", 10), [k for k, _ in lvl])
        self.assertIn("FOUND   Range: in all 5 targets", text)
        self.assertIn("notify fff1, byte 1: meters in 1/10, u16le", text)
        self.assertIn("notify fff1, byte 3: degrees in 1/10, i16le", text)
        self.assertIn("SERVICE 0000fff0", text)
        self.assertIn("LISTEN      fff1", text)
        self.assertIn("TITAN 3K", text)

    def test_level_and_quiet(self):
        lrf = FakeLrf()
        items = ["412.5 0.4", "q"]                           # a level target, and nothing came by itself
        with tempfile.TemporaryDirectory() as d:
            log = rx.Log(os.path.join(d, "x.txt"), quiet=True)
            ex = rx.Explorer(log, FakeConsole(items))

            async def go():
                await rx.gatt(lrf, ex, log)
                await rx.targets_loop(ex, ex.console, log, lrf)
            asyncio.run(go())
            log.close()
            with open(os.path.join(d, "x.txt")) as f:
                text = f.read()
        self.assertIsNone(ex.marks[0].get("angle"))
        self.assertIsNotNone(ex.marks[0].get("range"))
        self.assertIn("nothing came from the rangefinder by itself", text)


class TestConsole(unittest.TestCase):
    def test_lines_then_none(self):
        def lines():
            yield "412.5 -8\n"
            raise OSError("the terminal went")
        with unittest.mock.patch.object(sys, "stdin", lines()), unittest.mock.patch("builtins.print"):
            c = rx.Console()
            self.assertEqual(c.ask("> ", 5), "412.5 -8")
            self.assertIsNone(c.ask("> ", 5))           # not waiting for ever


class TestWholeRun(unittest.TestCase):
    """main's run with a stand-in bleak: the list, picking the rangefinder by number, connecting, the targets typed
    while it sends, the recording written where the panel finds it"""

    def test_run(self):
        import argparse
        import types
        lrf = FakeLrf()
        shots = [(412.5, -8.2), (153.4, 3.1), (968.0, -14.6)]

        class Dev:
            def __init__(self, address, name):
                self.address, self.name = address, name

        class Adv:
            def __init__(self, name, rssi):
                self.local_name, self.rssi, self.service_uuids = name, rssi, []
                self.manufacturer_data, self.service_data = {0x0059: b"\x01\x02"}, {}

        class Scanner:
            def __init__(self, detection_callback=None):
                self.cb = detection_callback

            async def start(self):
                self.cb(Dev("AA:00:00:00:00:01", "Phone"), Adv("Phone", -80))
                self.cb(Dev("C3:11:22:33:44:55", "TITAN 3K"), Adv("TITAN 3K", -48))

            async def stop(self):
                pass

        class Client(FakeLrf):
            def __init__(self, device, timeout=None):
                self.device = device
                self.__dict__.update(lrf.__dict__)

            async def connect(self):
                client_made.append(self.device)

            async def disconnect(self):
                pass

            async def start_notify(self, ch, cb):
                lrf.cb = cb

        client_made = []
        fake = types.ModuleType("bleak")
        fake.BleakScanner, fake.BleakClient = Scanner, Client

        items = ["", "1"]                    # meters; the TITAN, the strongest, first in the list
        for r, a in shots:
            items += [lambda r=r, a=a: lrf.fire(r, a), "%.1f %.1f" % (r, a)]       # it ranges, you type
        items.append("q")

        with tempfile.TemporaryDirectory() as d, \
                unittest.mock.patch.dict(sys.modules, {"bleak": fake}), \
                unittest.mock.patch.object(rx, "OUT_DIR", os.path.join(d, "rangefinder")), \
                unittest.mock.patch.object(rx, "Console", lambda: FakeConsole(items)), \
                unittest.mock.patch("builtins.print"):
            asyncio.run(rx.run(argparse.Namespace(address=None, scan=0, adverts=False, pair=False)))
            files = os.listdir(os.path.join(d, "rangefinder"))
            with open(os.path.join(d, "rangefinder", files[0])) as f:
                text = f.read()
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0], r"^explore-\d{8}-\d{6}\.txt$")       # as the panel lists them
        self.assertEqual(client_made[0].address, "C3:11:22:33:44:55")
        self.assertIn("DEVICE   1 C3:11:22:33:44:55 TITAN 3K", text)
        self.assertIn("<- a rangefinder?", text)
        self.assertIn("FOUND   Range: in all 3 targets", text)
        self.assertIn("notify fff1, byte 1: meters in 1/10, u16le", text)


if __name__ == "__main__":
    unittest.main()
