#!/usr/bin/env python3
# test_radio_tools_sim.py - the panel's radio jobs (pi/radio_tools.py) with RadioFoundry's real tools against a
# simulated DM-32UV (fake_radio.py: RadioFoundry's cpsSim on a pseudo-terminal): the radio found, its codeplug read over
# the fast protocol, read again with the backup as cache (one block moves), a restore written and compared, and the
# codeplug editor's restore, which leaves the radio's settings area as it is; and the contour map with the build's
# topo_write.py against cpsSimTopo (a radio that draws contour lines): checked, loaded, loaded again (nothing to write),
# refused over a DMR ID database that needs its room until asked, removed.
#
# Needs a Tramper Nav Basic checkout with cpsSim and cpsSimTopo built (make -C tests/host cpsSim cpsSimTopo):
#   RFOUNDRY_CHECKOUT=../tramper-nav-basic python3 -m unittest discover -s tests

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import codeplug_store  # noqa: E402
from fake_radio import FakeRadio  # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
CPSSIM = os.path.join(CHECKOUT, "tests", "host", "cpsSim")
CPSSIM_TOPO = os.path.join(CHECKOUT, "tests", "host", "cpsSimTopo")
TOPO = os.path.join(CHECKOUT, "tests", "data", "topo", "whakapapa.topo")


def area(value):
    """A valid codeplug settings area (docs/spec/codeplug-settings.md 2) holding the ballistics profile key"""
    entries = struct.pack("<HH", 0x000A, len(value)) + value
    head = b"RFKV" + bytes([1, 16]) + struct.pack("<HI", len(entries), zlib.crc32(entries)) + bytes(4)
    return (head + entries).ljust(0x1000, b"\xff")


def tools(*args):
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "pi", "radio_tools.py"), "--tools", CHECKOUT]
                       + list(args), capture_output=True, text=True, timeout=120)
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
    end = lines[-1] if lines else {"error": p.stdout + p.stderr}
    return end, lines


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM, os.X_OK), "needs RFOUNDRY_CHECKOUT with tests/host/cpsSim built")
class TestRadioToolsSim(unittest.TestCase):
    def test_probe_backup_restore(self):
        tmp = tempfile.TemporaryDirectory()
        with FakeRadio(CPSSIM) as radio:
            end, _ = tools("--port", radio.port, "probe")
            self.assertEqual(end["result"]["board"], "DM-32UV", end)
            self.assertEqual(end["result"]["uid"], bytes(range(0x30, 0x3C)).hex())
            self.assertFalse(end["result"]["stub"])          # cpsSim has no stub entry
            # who: the same, a DM-32UV, with its name and DMR ID from the codeplug's first block (as a backup reads it)
            end, _ = tools("--port", radio.port, "who")
            who = end["result"]
            self.assertTrue(who["answer"] and who["dm32"], who)
            self.assertEqual(who["uid"], bytes(range(0x30, 0x3C)).hex())
            first = os.path.join(tmp.name, "first.bin")
            end, lines = tools("--port", radio.port, "backup", "--out", first)
            self.assertIn("result", end, end)
            self.assertGreater(end["result"]["moved"], 0)
            with open(first, "rb") as f:
                img = bytearray(f.read())
            summary = codeplug_store.summary(img)
            self.assertEqual({k: who.get(k) for k in ("name", "dmr_id")}, {k: summary.get(k) for k in ("name", "dmr_id")})
            self.assertEqual(len(img), codeplug_store.IMAGE_SIZE)
            self.assertGreaterEqual(codeplug_store.summary(img)["channels"], 1)
            self.assertTrue(any("progress" in x for x in lines))
            # again with it as the cache: nothing moves
            again = os.path.join(tmp.name, "again.bin")
            end, _ = tools("--port", radio.port, "backup", "--out", again, "--cache", first)
            self.assertEqual(end["result"]["moved"], 0, end)
            # a channel renamed in the backup, written back and compared, then read back
            name_at = 0x3790                    # channel 1's record in bank 0 (cps_client.channel_addr)
            img[name_at:name_at + 16] = b"Kerchunk test".ljust(16, b"\xff")
            changed = os.path.join(tmp.name, "changed.bin")
            with open(changed, "wb") as f:
                f.write(img)
            end, _ = tools("--port", radio.port, "restore", "--image", changed)
            self.assertIn("result", end, end)
            self.assertGreaterEqual(end["result"]["written"], 1)
            end, _ = tools("--port", radio.port, "backup", "--out", again, "--cache", first)
            with open(again, "rb") as f:
                back = f.read()
            self.assertEqual(back[name_at:name_at + 16], b"Kerchunk test".ljust(16, b"\xff"))
            self.assertEqual(end["result"]["moved"], 1)
        tmp.cleanup()

    def test_keep_settings(self):
        """restore --keep-settings (the Pi's codeplug editor's write) leaves the radio's settings area as the radio
        has it and writes the rest; a plain restore (a backup put back) writes the area too"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lo, hi = codeplug_store.SETTINGS
        name_at = 0x3790                        # channel 1's name
        path = os.path.join(tmp.name, "img.bin")
        with FakeRadio(CPSSIM) as radio:
            end, _ = tools("--port", radio.port, "backup", "--out", path)
            self.assertIn("result", end, end)
            with open(path, "rb") as f:
                img = bytearray(f.read())
            # A plain restore: the area goes in (the ballistics profile key, as the radio would have saved it)
            radios = area(b"\x03\x01\x64\x00")
            img[lo:hi] = radios
            self.restore(radio, path, img)
            self.assertEqual(self.read(radio, tmp)[lo:hi], radios)
            # --keep-settings: a channel renamed and an older area, the channel goes in and the radio's area stays
            img[name_at:name_at + 16] = b"Keep settings".ljust(16, b"\xff")
            img[lo:hi] = area(b"\x03\x01\xc8\x00")
            self.restore(radio, path, img, "--keep-settings")
            back = self.read(radio, tmp)
            self.assertEqual(back[name_at:name_at + 16], b"Keep settings".ljust(16, b"\xff"))
            self.assertEqual(back[lo:hi], radios)

    def restore(self, radio, path, img, *more):
        with open(path, "wb") as f:
            f.write(img)
        end, _ = tools("--port", radio.port, "restore", "--image", path, *more)
        self.assertIn("result", end, end)

    def read(self, radio, tmp):
        out = os.path.join(tmp.name, "back.bin")
        end, _ = tools("--port", radio.port, "backup", "--out", out)
        self.assertIn("result", end, end)
        with open(out, "rb") as f:
            return f.read()

    def test_no_radio(self):
        master, slave = os.openpty()
        try:
            end, _ = tools("--port", os.ttyname(slave), "backup", "--out", "/dev/null")
            self.assertIn("doesn't answer", end["error"])
        finally:
            os.close(master)
            os.close(slave)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM_TOPO, os.X_OK) and os.path.exists(TOPO),
                     "needs RFOUNDRY_CHECKOUT with tests/host/cpsSimTopo built")
class TestTopoSim(unittest.TestCase):
    def topo(self, radio, *more):
        end, lines = tools("--port", radio.port, "topo", *more)
        return end, lines

    def test_topo(self):
        with FakeRadio(CPSSIM_TOPO) as radio:
            end, _ = self.topo(radio, "--map", TOPO, "--check")
            self.assertIn("result", end, end)
            n = end["result"]["blocks"]
            self.assertEqual((end["result"]["state"], end["result"]["have"]), ("none", 0))
            end, lines = self.topo(radio, "--map", TOPO)
            r = end.get("result") or self.fail(end)
            self.assertEqual((r["state"], r["written"], r["have"]), ("loaded", n, n))
            self.assertTrue(any("progress" in x for x in lines))
            self.assertEqual(self.topo(radio, "--map", TOPO, "--check")[0]["result"]["state"], "loaded")
            self.assertEqual(self.topo(radio, "--map", TOPO)[0]["result"]["written"], 0)     # held already
            # Removed: the header's block alone goes, the rest is there for a load to go on from
            end, _ = self.topo(radio, "--erase")
            self.assertTrue(end["result"]["erased"], end)
            r = self.topo(radio, "--map", TOPO, "--check")[0]["result"]
            self.assertEqual((r["state"], r["have"]), ("part", n - 1))
            # A DMR ID database that needs the map's room: the load refused first, then done when asked
            sys.path.insert(0, os.path.join(CHECKOUT, "tools"))
            import cps_client
            import cps_fast
            import iddb_write
            link = cps_fast.FastLink(cps_client.SerialTransport(radio.port), timeout=2.0)
            try:
                iddb_write.put(link, iddb_write.encode_n(iddb_write.synthetic_records(20000)))
            finally:
                link.close()
            end, _ = self.topo(radio, "--map", TOPO)
            self.assertEqual(end.get("code"), "database", end)
            self.assertIn("20000 callsigns", end["error"])
            db = self.topo(radio, "--map", TOPO, "--check")[0]["result"]["database"]
            self.assertEqual((db["format"], db["count"], db["fits"]), ("N", 20000, False))
            end, _ = self.topo(radio, "--map", TOPO, "--anyway")
            r = end.get("result") or self.fail(end)
            self.assertEqual((r["state"], r["written"]), ("loaded", 1))     # the header's block: the rest was there
            self.assertEqual(r["database"]["shown"], 0)                     # none, as the radio counts it, beside it
