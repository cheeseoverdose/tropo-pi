# test_ball_copy.py - the Pi's own copy of the radio's calculator (ball_copy.py): what waits for the radio, sent by
# the names its saved profiles had; the radio's records taken while nothing waits; the Kestrel's reading as the radio
# cuts it; the engine found for this machine. With a firmware checkout's engine (tests/host/ballEngine built), the
# changes worked out as the radio does them:
#
#   RFOUNDRY_CHECKOUT=../tramper-nav-basic python3 -m unittest tests.test_ball_copy

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import ball_copy  # noqa: E402
import ball_profile  # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
ENGINE = os.path.join(CHECKOUT, "tests", "host", "ballEngine")
PROFILE = os.path.join(CHECKOUT, "tests", "host", "ballProfile")


def book_rec(name, values=None):
    """A saved profile's record (version 1) named so, with values {index: value}"""
    values = values or {7: 100}
    b = bytes([1, len(name)]) + name.encode("latin-1") + bytes([len(values)])
    for i, v in sorted(values.items()):
        b += bytes([i]) + int(v).to_bytes(2, "little", signed=True)
    return b.hex()


class Copy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(ball_copy, "DIR", self.tmp.name)
        p.start()
        self.addCleanup(p.stop)


class TestPlan(Copy):
    def test_by_name(self):
        """Operations go to the slot the radio has under the name the profile had: renamed or deleted on the radio,
        left out with a note; a new one needs a free slot"""
        ch = [{"id": 1, "kind": "set", "index": 7, "value": 200},
              {"id": 2, "kind": "op", "op": "S", "slot": 2, "name": "", "target": "Tikka 308"},
              {"id": 3, "kind": "op", "op": "R", "slot": 2, "name": "Tikka T3x", "target": "Tikka 308"},
              {"id": 4, "kind": "op", "op": "L", "slot": 2, "name": "", "target": "Tikka T3x"},
              {"id": 5, "kind": "op", "op": "S", "slot": 0, "name": "Ruger 223", "target": None},
              {"id": 6, "kind": "op", "op": "D", "slot": 1, "name": "", "target": "Old one"},
              {"id": 7, "kind": "op", "op": "S", "slot": 3, "name": "", "target": "Gone"}]
        # the radio meanwhile: Tikka 308 moved to slot 4, Old one deleted, Gone renamed
        out, left, ids = ball_copy.plan(ch, [None, "Gone now", None, "Tikka 308", None, None, None, None])
        self.assertEqual(out, [{"index": 7, "value": 200}, {"op": "S", "slot": 4, "name": ""},
                               {"op": "R", "slot": 4, "name": "Tikka T3x"}, {"op": "L", "slot": 4, "name": ""},
                               {"op": "S", "slot": 0, "name": "Ruger 223"}])
        self.assertEqual(left, ["Old one wasn't deleted: the radio has no profile by that name now",
                                "Changes to Gone weren't saved: the radio has no profile by that name now"])
        self.assertEqual(ids, [1, 2, 3, 4, 5, 6, 7])
        out, left, _ = ball_copy.plan([{"id": 1, "kind": "op", "op": "S", "slot": 0, "name": "Ninth", "target": None}],
                                      ["p%d" % i for i in range(8)])
        self.assertEqual((out, left), ([], ["Ninth wasn't saved: the radio has 8 profiles already"]))

    def test_sent(self):
        ball_copy._write("waiting.json", {"changes": [{"id": 1, "kind": "set", "index": 7, "value": 1},
                                                      {"id": 2, "kind": "set", "index": 7, "value": 2}], "next": 3})
        ball_copy.sent([1], 1, ["a note"])
        w = ball_copy.waiting()
        self.assertEqual([c["id"] for c in w["changes"]], [2])
        self.assertEqual((ball_copy.notes()["sent"], ball_copy.notes()["left"]), (1, ["a note"]))


class TestTake(Copy):
    def test_take(self):
        """The radio's records and state into the copy, the counter moving with the records; not while changes wait"""
        self.assertIsNone(ball_copy.load()["record"])
        rec = ball_copy.record_of([0, 0, 620], 3)
        self.assertEqual(rec, "0303000000006c02")
        book = [book_rec("Tikka 308")] + [None] * 7
        self.assertTrue(ball_copy.take("r1", rec, book, {"serial": 4, "flags": 15, "values": [0, 0, 620],
                                                         "main": "Up 1.4 mil"}, {"rows": [{"m": 100}]}))
        c = ball_copy.load()
        self.assertEqual((c["record"], c["book"][0], c["book"][1], c["rev"], c["radio"], c["by"]),
                         (rec, book[0], "", 1, "r1", "radio"))
        self.assertEqual((c["state"]["main"], c["rows"]), ("Up 1.4 mil", [{"m": 100}]))
        self.assertFalse(ball_copy.take("r1", rec, book))
        self.assertEqual(ball_copy.names(c["book"]), ["Tikka 308"] + [None] * 7)
        ball_copy._write("waiting.json", {"changes": [{"id": 1, "kind": "set", "index": 7, "value": 1}], "next": 2})
        self.assertFalse(ball_copy.take("r1", ball_copy.record_of([1, 1, 1], 3)))
        self.assertEqual(ball_copy.load()["record"], rec)


class TestWeather(unittest.TestCase):
    def test_cut(self):
        """As the radio reads the bridge's MDA: tenths, cut toward zero, not rounded; none when stale"""
        now = time.time()
        st = {"reading": {"temp_c": -5.37, "rh": 81.29, "press_hpa": 1009.3, "time": now}}
        self.assertEqual(ball_copy.weather_now(st), (-53, 812, 10093))
        st["reading"].update(temp_c=12.39, rh=None)
        self.assertEqual(ball_copy.weather_now(st), (123, None, 10093))
        st["reading"]["time"] = now - ball_copy.WX_FRESH_S - 1
        self.assertIsNone(ball_copy.weather_now(st))
        self.assertIsNone(ball_copy.weather_now({}))


class TestEngineFound(unittest.TestCase):
    def test_arch(self):
        """The build for this machine, the radio's release first; $BALL_ENGINE over all"""
        with tempfile.TemporaryDirectory() as tmp:
            dirs = []
            for name in ("tnb-1", "tnb-2"):
                d = os.path.join(tmp, name)
                os.makedirs(os.path.join(d, "tools", "tools"))
                dirs.append(d)
            path = os.path.join(dirs[1], "tools", "tools", "ball-engine-aarch64")
            with open(path, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(path, 0o644)                   # as an artifact keeps it: made runnable
            with mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: ""}), \
                    mock.patch.object(ball_copy.platform, "machine", return_value="aarch64"):
                self.assertEqual(ball_copy.engine(dirs), path)
                self.assertTrue(os.access(path, os.X_OK))
            with mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: ""}), \
                    mock.patch.object(ball_copy.platform, "machine", return_value="armv7l"):
                self.assertIsNone(ball_copy.engine(dirs))   # no 32-bit build there
            with mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: ""}), \
                    mock.patch.object(ball_copy.platform, "machine", return_value="x86_64"):
                self.assertIsNone(ball_copy.engine(dirs))
            with mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: path}):
                self.assertEqual(ball_copy.engine([]), path)


@unittest.skipUnless(CHECKOUT and os.access(ENGINE, os.X_OK) and os.access(PROFILE, os.X_OK),
                     "needs RFOUNDRY_CHECKOUT with tests/host/ballEngine and ballProfile built")
class TestApply(Copy):
    """Changes without the radio, worked out by the radio's own calculator"""

    @classmethod
    def setUpClass(cls):
        import subprocess
        cls.desc = json.loads(subprocess.run([PROFILE], capture_output=True, check=True).stdout)
        cls.key = {v["key"]: v["index"] for v in cls.desc["values"]}

    def setUp(self):
        super().setUp()
        defs = [v["def"] for v in self.desc["values"]]
        ball_copy.take("r1", ball_copy.record_of(defs, self.desc["record"]["version"]), [None] * 8)

    def test_settings(self):
        k = self.key
        said = ball_copy.apply([{"kind": "set", "index": k["range"], "value": 450},
                                {"kind": "set", "index": k["zero"], "value": 200}], ENGINE)
        self.assertEqual(said, ["From the Pi: Range 450 m", "From the Pi: Zero range 200 m"])
        c = ball_copy.load()
        self.assertEqual((c["state"]["values"][k["range"]], c["state"]["values"][k["zero"]], c["by"]),
                         (450, 200, "engine"))
        self.assertEqual(ball_copy._values(c["record"])[k["zero"]], 200)
        self.assertTrue(c["state"]["main"] and c["rows"])
        w = ball_copy.waiting()["changes"]
        self.assertEqual([(x["kind"], x["index"], x["value"], x["id"]) for x in w],
                         [("set", k["range"], 450, 1), ("set", k["zero"], 200, 2)])
        # the radio's records aren't taken over the waiting changes
        self.assertFalse(ball_copy.take("r1", ball_copy.record_of([0] * 65, 3)))

    def test_profiles(self):
        """A new one, its changes saved: each waits with the name its slot had"""
        said = ball_copy.apply([{"kind": "op", "op": "S", "slot": 0, "name": "Tikka 308"}], ENGINE)
        self.assertEqual(said, ["From the Pi: Saved Tikka 308"])
        ball_copy.apply([{"kind": "set", "index": self.key["zero"], "value": 200}], ENGINE)
        ball_copy.apply([{"kind": "op", "op": "S", "slot": 1, "name": ""}], ENGINE)
        said = ball_copy.apply([{"kind": "op", "op": "R", "slot": 1, "name": "Tikka T3x"}], ENGINE)
        self.assertEqual(said, ["From the Pi: Renamed Tikka T3x"])
        c = ball_copy.load()
        self.assertEqual(ball_copy.names(c["book"])[0], "Tikka T3x")
        self.assertEqual(c["state"]["values"][self.key["profile"]], 1)
        w = ball_copy.waiting()["changes"]
        self.assertEqual([(x["kind"], x.get("op"), x.get("target")) for x in w],
                         [("op", "S", None), ("set", None, None), ("op", "S", "Tikka 308"), ("op", "R", "Tikka 308")])
        out, left, _ = ball_copy.plan(w, [None] * 8)
        self.assertEqual([o.get("op") for o in out], ["S", None, "S", "R"])
        self.assertEqual(left, [])

    def test_aim(self):
        """An aim waits as the values it changed: the range and the angle"""
        said = ball_copy.apply([{"kind": "aim", "source": "R", "bearing": None, "ref": "T", "incline": 4.0,
                                 "range": 63.2}], ENGINE)
        self.assertEqual(said, ["From the rangefinder: 63 m, +4\u00b0"])
        w = ball_copy.waiting()["changes"]
        self.assertEqual(sorted((x["index"], x["value"]) for x in w),
                         sorted([(self.key["range"], 63), (self.key["incl"], 4)]))

    def test_weather(self):
        """The Kestrel's reading in the solution, worked out again when it changes"""
        c = ball_copy.fresh(ENGINE, (123, 810, 10090))
        self.assertEqual((c["state"]["sensor"], c["wx"]), ("12.3\u00b0 81% 1009hPa", [123, 810, 10090]))
        main = c["state"]["main"]
        self.assertEqual(ball_copy.fresh(ENGINE, (123, 810, 10090))["worked"], c["worked"])   # nothing new
        ball_copy.apply([{"kind": "set", "index": self.key["range"], "value": 900}], ENGINE, (123, 810, 10090))
        far = ball_copy.load()["state"]["main"]
        c = ball_copy.fresh(ENGINE, (-100, 300, 7000))
        self.assertNotEqual(c["state"]["main"], far)
        self.assertNotEqual(main, far)

    def test_unread(self):
        with mock.patch.object(ball_copy, "DIR", os.path.join(self.tmp.name, "none")):
            with self.assertRaises(ValueError):
                ball_copy.apply([{"kind": "set", "index": 7, "value": 200}], ENGINE)
        with mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: "/nonexistent"}):
            with self.assertRaises(ball_copy.EngineError):
                ball_copy.apply([{"kind": "set", "index": 7, "value": 200}])


if __name__ == "__main__":
    unittest.main()
