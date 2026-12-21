#!/usr/bin/env python3
# test_panel_packet.py - the phone panel's packet radio API (pi/tramper_pi.py): settings, the terminal's commands, APRS
# messages queued and listed, the owner's mailbox, the terminal as a file, errors as the panel shows them.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ["TRAMPER_PI_DATA"] = TMP.name
os.environ["TRAMPER_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import tramper_pi  # noqa: E402


class TestPanelPacket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tramper_pi.app.test_client()
        cls.c.environ_base["HTTP_X_TRAMPER"] = "1"      # as the panel's page sends it

    def post(self, path, body=None):
        return self.c.post(path, json=body or {}, base_url="http://localhost")

    def get(self, path):
        return self.c.get(path, base_url="http://localhost")

    def test_flow(self):
        j = self.get("/api/packet").get_json()
        self.assertEqual(j["settings"]["on"], False)
        self.assertIsNone(j["status"])          # no bridge running here
        self.assertEqual(j["term"], [])
        r = self.post("/api/packet/settings", {"on": True, "unproto_via": "wide1-1", "beacon": "Kerchunk QRV",
                                               "beacon_min": 30})
        self.assertEqual(r.get_json()["settings"]["unproto_via"], "WIDE1-1")
        r = self.post("/api/packet/settings", {"term_ssid": 1})
        self.assertEqual(r.status_code, 400)
        self.assertIn("SSIDs of their own", r.get_json()["error"])
        self.assertEqual(self.post("/api/packet/settings", {"beacon_min": 7}).status_code, 400)

        self.assertTrue(self.post("/api/packet/connect", {"call": "zl2bbs-1", "via": "via zl2dig"}).get_json()["ok"])
        r = self.post("/api/packet/connect", {"call": "not a call"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't a callsign", r.get_json()["error"])
        self.post("/api/packet/line", {"text": "L"})
        self.post("/api/packet/line", {"text": ""})        # Enter alone: "more" on a BBS
        cmds = tramper_pi.pkt().take_cmds()
        self.assertEqual(cmds, [("connect", {"call": "ZL2BBS-1", "via": "ZL2DIG"}), ("line", {"text": "L"}),
                                ("line", {"text": ""})])
        self.assertEqual(self.get("/api/packet").get_json()["recent"], [["ZL2BBS-1", "ZL2DIG"]])

        r = self.post("/api/packet/aprs", {"to": "zl2xyz-9", "text": "Back by six"})
        self.assertEqual(r.get_json()["station"], "ZL2XYZ-9")
        conv = self.get("/api/packet/aprs").get_json()["conversations"]
        self.assertEqual([(c["station"], c["last_text"], c["last_state"]) for c in conv],
                         [("ZL2XYZ-9", "Back by six", "queued")])
        msgs = self.get("/api/packet/aprs/ZL2XYZ-9").get_json()["messages"]
        self.assertEqual(len(msgs), 1)
        self.assertEqual(self.post("/api/packet/aprs", {"to": "ZL2XYZ-9", "text": "x" * 68}).status_code, 400)
        self.assertEqual(self.c.delete("/api/packet/aprs/msg/%d" % msgs[0]["id"], base_url="http://localhost")
                         .status_code, 200)
        self.assertEqual(self.get("/api/packet/aprs").get_json()["conversations"], [])

        r = self.post("/api/packet/mail", {"to": "ZL2XYZ", "subject": "Hut", "body": "See you"})
        self.assertEqual(r.status_code, 400)        # no callsign known yet
        tramper_pi.pkt().put("mycall", "ZL1ABC")
        mid = self.post("/api/packet/mail", {"to": "zl2xyz", "subject": "Hut", "body": "See you\r\nthere"}).get_json()["id"]
        tramper_pi.pkt().add_mail("ZL2XYZ", "ZL1ABC", "Re: Hut", "OK")
        j = self.get("/api/packet").get_json()
        self.assertEqual(j["unread"], {"aprs": 0, "mail": 1})
        mail = self.get("/api/packet/mail").get_json()["mail"]
        self.assertEqual([(m["from"], m["to"]) for m in mail], [("ZL2XYZ", "ZL1ABC"), ("ZL1ABC", "ZL2XYZ")])
        self.assertEqual(self.get("/api/packet/mail/%d" % mid).get_json()["body"], "See you\nthere")
        self.get("/api/packet/mail/%d" % mail[0]["id"])
        self.assertEqual(self.get("/api/packet").get_json()["unread"]["mail"], 0)
        self.c.delete("/api/packet/mail/%d" % mid, base_url="http://localhost")
        self.assertEqual(len(self.get("/api/packet/mail").get_json()["mail"]), 1)

        tramper_pi.pkt().add_events([("term", {"kind": "rx", "peer": "ZL2BBS-1", "text": "Welcome", "t": 1.8e9}),
                                     ("term", {"kind": "tx", "peer": "ZL2BBS-1", "text": "L", "t": 1.8e9})])
        r = self.get("/packet/terminal.txt")
        self.assertIn("Welcome", r.get_data(as_text=True))
        self.assertIn("> L", r.get_data(as_text=True))
        last = self.get("/api/packet").get_json()["term"][-1]["id"]
        self.assertEqual(self.get("/api/packet?term=%d" % last).get_json()["term"], [])
        self.assertEqual(self.get("/api/packet?mon=0").get_json()["mon"], [])
        self.assertIn("packet_unread", self.get("/api/status").get_json())


if __name__ == "__main__":
    unittest.main()
