#!/usr/bin/env python3
# test_radio_link_aim.py - the cable's owner sending an aim from the Sight page (pi/radio_link.py, _flush_aim): three
# times with one sequence number once the radio answers and takes aims, the error for firmware that doesn't, waiting
# for a radio and given up after aim.WAIT_S, a dry run only logged, a spoilt aim dropped.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["AIM_SPOOL"] = os.path.join(TMP.name, "aim")
os.environ["SSTV_SPOOL"] = os.path.join(TMP.name, "sstv")
os.environ["VOICE_SPOOL"] = os.path.join(TMP.name, "voice")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import aim         # noqa: E402
import ball_copy   # noqa: E402
import radio_link  # noqa: E402


class Port:
    def __init__(self):
        self.out = []

    def write(self, data):
        self.out.append(data)

    def flush(self):
        pass


class TestAim(unittest.TestCase):
    def setUp(self):
        aim.drop()
        self.copy = tempfile.TemporaryDirectory()
        self.addCleanup(self.copy.cleanup)
        for p in (mock.patch.object(ball_copy, "DIR", self.copy.name),
                  mock.patch.object(ball_copy, "engine", return_value=None)):    # no calculator on the Pi
            p.start()
            self.addCleanup(p.stop)
        self.st, self.logged = {}, []
        self.r = radio_link.RadioLink(None, None, self.st.update, lambda *a: self.logged.append(" ".join(map(str, a))))
        self.port = Port()

    def radio(self, features=("FM", "DMR", "BALL_AIM")):
        self.r.ser = self.port
        self.r.features = list(features)
        self.r.radio = {"id": "x", "board": "DM-32UV", "firmware": "f4d4137", "aims": aim.FEATURE in features}

    def test_sent_three_times(self):
        self.radio()
        seq = aim.put("P", 87.6, "T", -12.4)
        with mock.patch("time.sleep"):
            self.r._flush_aim()
        self.assertEqual(self.port.out, [aim.sentence(seq, "P", 87.6, "T", -12.4).encode()] * 3)
        self.assertIsNone(aim.peek())
        self.assertEqual((self.st["aim"]["seq"], self.st["aim"]["error"]), (seq, None))
        self.assertTrue(self.st["aim"]["sent"])
        self.r._flush_aim()                              # nothing waiting: nothing more
        self.assertEqual(len(self.port.out), 3)

    def test_rangefinder(self):
        self.radio()
        seq = aim.put("R", None, "T", -8.2, 412.6)
        with mock.patch("time.sleep"):
            self.r._flush_aim()
        self.assertEqual(self.port.out[0], ("$PTNBA,%d,R,,,-8.2,412.6*" % seq).encode() +
                         aim.checksum("PTNBA,%d,R,,,-8.2,412.6" % seq).encode() + b"\r\n")

    def test_old_firmware(self):
        self.radio(features=("FM", "DMR"))
        aim.put("P", 10.0, "T", 1.0)
        self.r._flush_aim()
        self.assertEqual(self.port.out, [])
        self.assertIsNone(aim.peek())
        self.assertIn("firmware", self.st["aim"]["error"])

    def test_waits_for_the_radio(self):
        aim.put("P", 10.0, "T", 1.0)
        self.r._flush_aim()                              # no cable yet: it waits
        self.assertIsNotNone(aim.peek())
        self.assertNotIn("aim", self.st)
        self.r.ser = self.port                           # the cable, no radio answering yet
        self.r._flush_aim()
        self.assertIsNotNone(aim.peek())
        with mock.patch("time.time", return_value=time.time() + aim.WAIT_S + 1):
            self.r._flush_aim()
        self.assertIsNone(aim.peek())
        self.assertEqual(self.st["aim"]["error"], "No radio answered on the cable")
        self.assertEqual(self.port.out, [])
        self.r.ser = None
        aim.put("P", 10.0, "T", 1.0)
        with mock.patch("time.time", return_value=time.time() + aim.WAIT_S + 1):
            self.r._flush_aim()
        self.assertEqual(self.st["aim"]["error"], "No programming cable")

    def test_kept_on_the_pi(self):
        """No radio, the Pi's calculator there: the aim goes into the Pi's copy at once, to wait for the radio"""
        seq = aim.put("R", None, "T", -8.2, 412.6)
        with mock.patch.object(ball_copy, "apply", return_value=["From the rangefinder: 413 m, -8\u00b0"]) as ap:
            self.r._flush_aim()
        self.assertEqual(ap.call_args[0][0], [{"kind": "aim", "source": "R", "bearing": None, "ref": "T",
                                               "incline": -8.2, "range": 412.6}])
        self.assertIsNone(aim.peek())
        self.assertEqual((self.st["aim"]["seq"], self.st["aim"]["sent"], self.st["aim"]["error"]), (seq, None, None))
        self.assertTrue(self.st["aim"]["kept"])

    def test_after_what_waited(self):
        """The radio back with changes made without it waiting: the aim goes after them"""
        self.radio(features=("FM", "BALL_AIM", "BALL_SET"))
        aim.put("P", 10.0, "T", 1.0)
        with mock.patch.object(ball_copy, "waiting", return_value={"changes": [{"id": 1}]}):
            self.r._flush_aim()
            self.assertEqual(self.port.out, [])
            self.assertIsNotNone(aim.peek())
        self.r.copy_waits = (0.0, False)
        with mock.patch("time.sleep"):
            self.r._flush_aim()
        self.assertEqual(len(self.port.out), 3)

    def test_dry_run(self):
        self.r.dry_run = True
        aim.put("P", 10.0, "M", None)
        self.r._flush_aim()
        self.assertIsNone(aim.peek())
        self.assertTrue(any("$PTNBA" in line and ",M," in line for line in self.logged))

    def test_spoilt(self):
        self.radio()
        os.makedirs(aim.SPOOL, exist_ok=True)
        with open(os.path.join(aim.SPOOL, "aim.json"), "w") as f:
            f.write('{"seq": 5, "bearing": 500, "ref": "T"}')
        self.r._flush_aim()
        self.assertIsNone(aim.peek())
        self.assertEqual(self.port.out, [])
        self.assertTrue(self.st["aim"]["error"].startswith("Not an aim"))


if __name__ == "__main__":
    unittest.main()
