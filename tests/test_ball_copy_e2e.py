# test_ball_copy_e2e.py - the Pi's own copy of the radio's calculator, end to end (ball_copy.py, radio_link.py,
# tramper_pi.py): a radio whose calculator is the firmware's own (a checkout's tests/host/ballEngine answering BALL and
# CPKV GET, taking the sentences the cable carries) is read; it goes away; the phone changes a setting, saves a new
# profile, renames one and aims, worked out on the Pi; meanwhile on the radio a profile is renamed and the velocity
# changed; it comes back. What waited is sent first: the phone's changes made over the radio's to the same values, the
# radio's own kept, the new profile saved, the rename of a profile the radio renamed meanwhile left out with a note;
# the radio's state then taken back into the copy.
#
#   RFOUNDRY_CHECKOUT=../tramper-nav-basic python3 -m unittest tests.test_ball_copy_e2e

import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["TRAMPER_PI_DATA"] = TMP.name
os.environ["TRAMPER_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
os.environ["AIM_SPOOL"] = os.path.join(TMP.name, "aim")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import ball_copy     # noqa: E402
import ball_profile  # noqa: E402
import radio_link    # noqa: E402
import tramper_pi    # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
ENGINE = os.path.join(CHECKOUT, "tests", "host", "ballEngine")
BASE = "http://localhost"


class Radio:
    """A radio whose calculator is the firmware's own: its records, the sentences it was sent taken in order"""

    def __init__(self, record, book):
        self.record, self.book, self.out, self.state = record, list(book), [], None
        self.book_counter = 40
        self.serial = 0

    # the cable: what the Pi writes
    def write(self, data):
        self.out.append(data.decode("latin-1"))

    def flush(self):
        pass

    def take(self, sentences=()):
        """The sentences, as the radio takes them (each three times: once), and its state worked out"""
        a = ball_copy.run(ENGINE, self.record, self.book, list(sentences), None)
        if a["book"] != self.book:
            self.book_counter += 1
        self.record, self.book = a["record"] or self.record, a["book"]
        self.serial += 1
        self.state = a
        return a

    def request(self, cmd, payload=b""):
        """The debug link: BALL (state, rows), CPKV GET of a saved profile"""
        if self.out:                        # what the cable carried since: taken first
            self.take(self.out)
            self.out = []
        if self.state is None:
            self.take()
        if cmd == ball_profile.CMD and payload[0] == ball_profile.OP_STATE:
            s = self.state["state"]
            d = struct.pack("<BIBBB", 2, self.serial, s["flags"], s["unit"], s["count"]) + bytes([self.book_counter])
            d += struct.pack("<%dh" % s["count"], *s["values"])
            for t in (s["main"], s["effect"], s["sensor"]):
                b = t.encode("latin-1")
                d += bytes([len(b)]) + b
            return d
        if cmd == ball_profile.CMD and payload[0] == ball_profile.OP_ROWS:
            return struct.pack("<IBBB", self.serial, self.state["state"]["flags"], 0, 0)
        if cmd == radio_link.CPKV:
            _, key, _ = struct.unpack("<BHH", payload)
            rec = bytes.fromhex(self.book[key - ball_profile.BOOK_KEY] or "")
            if not rec:
                raise radio_link.LinkError("unavailable")
            return struct.pack("<H", len(rec)) + rec
        raise AssertionError("not asked of this radio: %r" % cmd)


def book_rec(name, values):
    b = bytes([1, len(name)]) + name.encode("latin-1") + bytes([len(values)])
    return (b + b"".join(struct.pack("<Bh", i, v) for i, v in sorted(values.items()))).hex()


@unittest.skipUnless(CHECKOUT and os.access(ENGINE, os.X_OK), "needs RFOUNDRY_CHECKOUT with tests/host/ballEngine built")
class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(os.environ, {ball_copy.ENGINE_ENV: ENGINE}),
                  mock.patch.object(ball_profile, "SPOOL", os.path.join(TMP.name, "spool")),
                  mock.patch("time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        tramper_pi._engine_kept.update(at=-1e9, path=None)
        self.desc, _ = ball_profile.description()
        self.key = {v["key"]: v["index"] for v in self.desc["values"]}
        self.c = tramper_pi.app.test_client()
        self.c.environ_base["HTTP_X_TRAMPER"] = "1"

    def bridge(self, radio):
        st = {"gps": {"state": "connected" if radio else "no answer",
                      "radio": {"id": "uid1", "board": "dm32", "firmware": "f4", "aims": True, "sets": True,
                                "book": True} if radio else None}}
        with open(tramper_pi.BRIDGE_STATUS, "w") as f:
            json.dump(st, f)
        tramper_pi._bridge_cache = (0.0, None)

    def test_away_and_back(self):
        k = self.key
        # The radio: two saved profiles, Tikka 308 in use
        radio = Radio("", [book_rec("Tikka 308", {k["zero"]: 100}), book_rec("Ruger 223", {k["zero"]: 50})] + [""] * 6)
        radio.take([ball_profile.op_sentence(1, "L", 1).strip()])
        link = radio_link.RadioLink(None, None, lambda **kw: None, lambda *a: None)
        link.ser, link._request = radio, radio.request
        link.features = ["BALL_AIM", "BALL_SET", "BALL_LIVE", "BALL_BOOK"]
        link.radio = {"id": "uid1", "board": "dm32", "firmware": "f4"}
        link._ball_read()                                   # read: the copy follows it
        c = ball_copy.load()
        self.assertEqual(c["record"], radio.record)
        self.assertEqual(ball_copy.names(c["book"])[:2], ["Tikka 308", "Ruger 223"])

        # Away: the phone changes the zero, saves a new profile, renames Ruger 223, and aims (the rangefinder)
        link.radio = None
        self.bridge(radio=False)
        post = lambda path, body: self.c.post(path, json=body, base_url=BASE)  # noqa: E731
        self.assertEqual(post("/api/ballistics/set", {"changes": [{"key": "zero", "value": 200}]}).status_code, 200)
        r = post("/api/ballistics/profiles", {"op": "save", "slot": 0, "name": "Sako 85"})
        self.assertEqual(r.status_code, 200, r.get_json())
        r = post("/api/ballistics/profiles", {"op": "rename", "slot": 2, "name": "Ruger Mini"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(link._copy_take([{"kind": "aim", "source": "R", "bearing": None, "ref": "T", "incline": 3.0,
                                          "range": 250.0}]))
        j = self.c.get("/api/ballistics/profile?desc=0", base_url=BASE).get_json()
        self.assertEqual((j["copy"], j["waiting"], j["values"][k["zero"]], j["values"][k["range"]]), (True, 5, 200, 250))
        self.assertEqual([s and s["name"] for s in j["book"]["slots"][:3]], ["Tikka 308", "Ruger Mini", "Sako 85"])

        # Meanwhile on the radio: Ruger 223 renamed, the velocity changed
        radio.take([ball_profile.op_sentence(2, "R", 2, "Ruger 10/22").strip(),
                    ball_profile.sentence(3, k["mv"], 2650).strip()])
        self.assertFalse(ball_copy.take("uid1", radio.record))  # not taken over what waits

        # Back: what waited goes first, by name; then read back into the copy
        link.radio = {"id": "uid1", "board": "dm32", "firmware": "f4"}
        self.bridge(radio=True)
        link.book_slots = None
        self.assertFalse(link._copy_due())                  # its profiles read first
        link._ball_read()
        self.assertTrue(link._copy_due())
        link._copy_send()
        link._ball_read()                                   # the radio takes them, and is read back
        v = struct.unpack_from("<%dh" % (len(bytes.fromhex(radio.record)) // 2 - 1), bytes.fromhex(radio.record), 2)
        self.assertEqual((v[k["zero"]], v[k["range"]], v[k["incl"]], v[k["mv"]]), (200, 250, 3, 2650))
        self.assertEqual(ball_copy.names(radio.book)[:3], ["Tikka 308", "Ruger 10/22", "Sako 85"])
        self.assertEqual(ball_copy.waiting()["changes"], [])
        self.assertEqual(ball_copy.notes()["left"],
                         ["Ruger 223 wasn't renamed: the radio has no profile by that name now"])
        c = ball_copy.load()
        self.assertEqual((c["record"], c["book"], c["by"]), (radio.record, radio.book, "radio"))
        j = self.c.get("/api/ballistics/profile?desc=0", base_url=BASE).get_json()
        self.assertEqual((j["copy"], j["waiting"], j["notes"]["sent"]), (False, 0, 4))


if __name__ == "__main__":
    unittest.main()
