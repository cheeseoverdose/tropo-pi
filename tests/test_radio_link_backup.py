#!/usr/bin/env python3
# test_radio_link_backup.py - the codeplug backups the cable's owner makes by itself (pi/radio_link.py): due a moment
# after a radio with the fast codeplug protocol answers (never for one without), kept the first time, the last backup
# as the cache after, the same codeplug not kept again, a failed read tried again later, no build on the Pi yet.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import codeplug_store  # noqa: E402
import radio_link      # noqa: E402

CHIP = bytes(range(12))


class Link:
    def __init__(self, features):
        self.features = features

    def request(self, cmd, payload=b"", timeout=None):
        if cmd == radio_link.PING:
            return b"tramper"
        if cmd == radio_link.VERSION:
            return b"board=DM-32UV\ngit=b0c7aef5\nfeatures=" + self.features + b"\n"
        if cmd == radio_link.INFO_CHIP:
            return bytes(6) + CHIP
        raise radio_link.LinkError("unknown command")


class Serial:
    def write(self, data):
        pass

    def flush(self):
        pass


def fake_tools(state):
    """tools/cps_fast.py as the bridge uses it: FastLink(transport).read_image(regions, cache)"""
    class FastError(Exception):
        pass

    class FastLink:
        def __init__(self, transport, timeout=2.0):
            self.transport, self.moved = transport, 0

        def read_image(self, regions, cache=None, image=None, progress=None):
            state["caches"].append(cache)
            if state.get("fail"):
                raise FastError("op 1: no answer")
            self.moved = 1 if cache is not None else 34
            return bytearray(state["image"])
    return types.SimpleNamespace(FastLink=FastLink, FastError=FastError)


class TestRadioLinkBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        codeplug_store.ROOT = os.path.join(self.tmp.name, "codeplug")
        self.status, self.lines = {}, []
        self.rl = radio_link.RadioLink(None, None, self.status.update, lambda *a: self.lines.append(a), clock=False)
        self.rl.ser = Serial()

    def tearDown(self):
        self.tmp.cleanup()

    def find(self, features):
        self.rl.link = Link(features)
        self.rl._find_radio()

    def test_due_with_cps_fast_only(self):
        self.find(b"FM,DMR,HOSTLINK")
        self.assertIsNone(self.rl.backup_due)
        self.find(b"FM,DMR,CPS_FAST,HOSTLINK")
        self.assertAlmostEqual(self.rl.backup_due, time.monotonic() + radio_link.BACKUP_AFTER_S, delta=1)
        self.rl.backups = False
        self.find(b"FM,DMR,CPS_FAST,HOSTLINK")
        self.assertIsNone(self.rl.backup_due)

    def test_backups(self):
        self.find(b"CPS_FAST")
        state = {"image": b"\xff" * codeplug_store.IMAGE_SIZE, "caches": []}
        self.rl.cps_fast = fake_tools(state)
        self.rl._backup()
        uid = CHIP.hex()
        b = codeplug_store.backups(uid)
        self.assertEqual([(x["reason"], x["firmware"], x["board"]) for x in b], [("automatic", "b0c7aef5", "DM-32UV")])
        self.assertEqual(self.status["codeplug"]["backup"], b[0]["id"])
        self.assertTrue(self.status["codeplug"]["new"])
        self.assertIsNone(state["caches"][0])
        self.assertAlmostEqual(self.rl.backup_due, time.monotonic() + radio_link.BACKUP_EVERY_S, delta=1)
        # ten minutes on, nothing changed: read against the last backup, not kept again
        self.rl._backup()
        self.assertEqual(state["caches"][1], state["image"])
        self.assertFalse(self.status["codeplug"]["new"])
        self.assertEqual(len(codeplug_store.backups(uid)), 1)
        # a channel added on the radio: kept
        img = bytearray(state["image"])
        img[0x9B100] = 0x41
        state["image"] = bytes(img)
        self.rl._backup()
        self.assertEqual(len(codeplug_store.backups(uid)), 2)
        # a read that fails: tried again in two minutes, nothing kept
        state["fail"] = True
        self.rl._backup()
        self.assertEqual(self.status["codeplug"]["error"], "op 1: no answer")
        self.assertAlmostEqual(self.rl.backup_due, time.monotonic() + radio_link.BACKUP_RETRY_S, delta=1)
        self.assertEqual(len(codeplug_store.backups(uid)), 2)

    def test_no_build_yet(self):
        self.find(b"CPS_FAST")
        saved = sys.modules.get("fw_store")
        sys.modules["fw_store"] = types.SimpleNamespace(tools_dir=lambda: None)
        try:
            self.rl._backup()
        finally:
            if saved is not None:
                sys.modules["fw_store"] = saved
            else:
                del sys.modules["fw_store"]
        self.assertAlmostEqual(self.rl.backup_due, time.monotonic() + radio_link.BACKUP_EVERY_S, delta=1)
        self.assertEqual(codeplug_store.backups(), [])


if __name__ == "__main__":
    unittest.main()
