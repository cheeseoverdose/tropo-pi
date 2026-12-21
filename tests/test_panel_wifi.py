#!/usr/bin/env python3
# test_panel_wifi.py - the Pi's Wi-Fi renamed from the panel (pi/tramper_pi.py): the name read from NetworkManager, a
# new one set at once and the hotspot started again under it after the answer has gone (only if it was up), what is
# refused (nothing, too long, control characters, no hotspot, NetworkManager saying no, a page from elsewhere), a
# restart that failed said on the Pi page, and a read-only card told apart. NetworkManager is a stand-in here.
#
#   python3 -m unittest discover -s tests

import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tramper_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TRAMPER_PI_DATA", _TMP.name)
    os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import tramper_pi  # noqa: E402

BASE = "http://localhost"


class Nmcli:
    """NetworkManager's nmcli as the panel runs it: what it was asked, and what it answers"""

    def __init__(self, active=True, modify_ok=True, up_ok=True):
        self.calls, self.active, self.modify_ok, self.up_ok = [], active, modify_ok, up_ok

    def __call__(self, *cmd, timeout=10):
        self.calls.append(cmd)
        if cmd[:3] == ("nmcli", "connection", "modify"):
            return (0, "") if self.modify_ok else (10, "Error: invalid SSID")
        if cmd[:3] == ("nmcli", "-g", "NAME"):
            return 0, "Wired connection 1\n" + ("tramper-hotspot\n" if self.active else "")
        if cmd[:3] == ("nmcli", "connection", "up"):
            return (0, "Connection successfully activated") if self.up_ok else (4, "Error: no device for it")
        return 0, ""


class TestWifi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def setUp(self):
        self.nm = Nmcli()
        self.timers = []
        for name, value in (("run", self.nm), ("hotspot_name", lambda: "TramperPi")):
            p = mock.patch.object(tramper_pi, name, value)
            p.start()
            self.addCleanup(p.stop)

        class Timer:
            def __init__(t, delay, fn, args=()):
                t.delay, t.fn = delay, fn

            def start(t):
                self.timers.append(t)
        p = mock.patch.object(tramper_pi.threading, "Timer", Timer)
        p.start()
        self.addCleanup(p.stop)
        tramper_pi._wifi.update(error=None, t=0.0)

    def post(self, name, status=200, client=None):
        r = (client or self.c).post("/api/wifi", json={"name": name}, base_url=BASE)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def test_rename(self):
        self.assertEqual(self.post("  Bush Radio  ")["name"], "Bush Radio")
        self.assertIn(("nmcli", "connection", "modify", "tramper-hotspot", "802-11-wireless.ssid", "Bush Radio"),
                      self.nm.calls)
        self.assertNotIn(("nmcli", "connection", "up", "tramper-hotspot"), self.nm.calls)   # not before the answer
        self.assertEqual(len(self.timers), 1)
        self.assertGreaterEqual(self.timers[0].delay, 1.0)
        self.timers[0].fn()                                         # then: up again under the new name
        self.assertEqual(self.nm.calls[-1], ("nmcli", "connection", "up", "tramper-hotspot"))
        self.post("Kerchunk \u00e9t\u00e9 \u2615")                # letters with accents, an emoji: fine

    def test_not_up(self):
        self.nm.active = False                                      # no Wi-Fi for it now: renamed, not started
        self.post("Bush Radio")
        self.timers[0].fn()
        self.assertNotIn(("nmcli", "connection", "up", "tramper-hotspot"), self.nm.calls)

    def test_up_failed(self):
        self.nm.up_ok = False
        self.post("Bush Radio")
        self.timers[0].fn()
        with mock.patch.object(tramper_pi, "pi_slow", lambda: {}):
            st = tramper_pi.pi_status()
        self.assertIn("no device for it", st["wifi_error"])

    def test_refused(self):
        for name, why in (("", "A name"), ("   ", "A name"), ("x" * 33, "32 bytes"), ("\u00e9" * 17, "32 bytes"),
                          ("Bush\nRadio", "Letters"), ("Bush\x7fRadio", "Letters")):
            with self.subTest(name=name):
                self.assertIn(why, self.post(name, 400)["error"])
        self.post("x" * 32)                                         # 32 bytes: fine
        self.nm.modify_ok = False
        self.assertIn("invalid SSID", self.post("Bush Radio", 400)["error"])
        with mock.patch.object(tramper_pi, "hotspot_name", lambda: None):
            self.assertIn("no hotspot", self.post("Bush Radio", 400)["error"])
        other = tramper_pi.app.test_client()                        # a page from anywhere else
        self.post("Bush Radio", 403, client=other)
        self.assertEqual(len(self.timers), 1)                       # only the one that went


class TestName(unittest.TestCase):
    def test_read(self):
        def nmcli(out, code=0):
            return lambda *a, **k: types.SimpleNamespace(returncode=code, stdout=out, stderr="")
        with mock.patch.object(tramper_pi.subprocess, "run", nmcli("Bush Radio: 1\n")):
            self.assertEqual(tramper_pi.hotspot_name(), "Bush Radio: 1")       # as it is, colon and all
        with mock.patch.object(tramper_pi.subprocess, "run", nmcli("", 10)):
            self.assertIsNone(tramper_pi.hotspot_name())                       # no such connection

        def missing(*a, **k):
            raise FileNotFoundError("nmcli")
        with mock.patch.object(tramper_pi.subprocess, "run", missing):
            self.assertIsNone(tramper_pi.hotspot_name())                       # no NetworkManager

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("nmcli", 10)
        with mock.patch.object(tramper_pi.subprocess, "run", slow):
            self.assertIsNone(tramper_pi.hotspot_name())

    def test_on_the_pi_page(self):
        with mock.patch.object(tramper_pi, "hotspot_name", lambda: "Bush Radio"):
            tramper_pi._slow["v"] = None
            self.assertEqual(tramper_pi.pi_status()["wifi_name"], "Bush Radio")
        tramper_pi._slow["v"] = None

    def test_read_only(self):
        """A card made read-only (the root an overlay): the page says a new name lasts until a restart"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "mounts")
            with open(path, "w") as f:
                f.write("/dev/mmcblk0p2 /media/root-ro ext4 ro,noatime 0 0\n"
                        "overlayroot / overlay rw,relatime,lowerdir=/media/root-ro,upperdir=/media/root-rw/overlay 0 0\n"
                        "/dev/mmcblk0p1 /boot/firmware vfat ro,relatime 0 0\n")
            self.assertTrue(tramper_pi.card_read_only(path))
            with open(path, "w") as f:
                f.write("/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n/dev/mmcblk0p1 /boot/firmware vfat rw,relatime 0 0\n"
                        "overlay /var/lib/docker/overlay2/x/merged overlay rw 0 0\n")
            self.assertFalse(tramper_pi.card_read_only(path))
            self.assertFalse(tramper_pi.card_read_only(os.path.join(d, "none")))


if __name__ == "__main__":
    unittest.main()
