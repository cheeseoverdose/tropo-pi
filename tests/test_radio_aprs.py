# test_radio_aprs.py - the radio's own APRS beacon sent from the Pi's APRS page (pi/radio_aprs.py, through
# radio_packet.py's driver and tramper_pi.py's route): the radio's APRS state read for the page (its GET_VIEW sections),
# the SSID and the weather set before Send now, nothing sent off New Zealand's APRS frequency or while the radio can't,
# and how the beacon went (sent, a busy channel, failed) by the radio's counters. A stand-in radio answers as
# Tramper Nav Basic's debug link does (docs/spec/debuglink.md 3.7, 3.16).
#
#   python3 -m pytest tests/test_radio_aprs.py

import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))

import radio_aprs      # noqa: E402

STATUS = {2: "bad argument", 4: "unavailable", 7: "refused"}


class LinkError(Exception):
    pass


class NoAnswer(LinkError):
    pass


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t


class AprsRadio:
    """The radio's APRS on the debug link: the aprs and aprs_set view sections, SET (saved), Send now (refused while
    blocked); a beacon asked for goes 2 s later, or waits on a busy channel, or fails"""

    def __init__(self, clock, wx_field=True):
        self.clock, self.wx_field = clock, wx_field
        self.cfg = {"ssid": 7, "wx": 0, "region": 3, "tx": 0}
        self.freq_hz = 144575000
        self.block = "ok"
        self.c = {"rf_sent": 0, "rf_failed": 0, "rf_busy": 0, "dmr_sent": 0}
        self.rf_fail = "none"
        self.last_ms, self.last_why, self.last_info = 0, "none", ""
        self.job = None             # (when, outcome) of a beacon asked for
        self.busy_for = 0           # tries the channel is busy before it goes
        self.fail_next = None
        self.sets, self.sends = [], 0

    def ms(self):
        return int(self.clock.t * 1000)

    def tick(self):
        if self.job is not None and self.clock.t >= self.job:
            if self.fail_next:
                self.c["rf_failed"] += 1
                self.rf_fail, self.fail_next, self.job = self.fail_next, None, None
            elif self.busy_for:
                self.busy_for -= 1
                self.c["rf_busy"] += 1
                self.job = self.clock.t + 2
            else:
                self.c["rf_sent"] += 1
                self.last_ms, self.last_why = self.ms(), "manual"
                self.last_info = "!3841.14S/17604.21E[" + ("22.6C 59% 1017hPa " if self.cfg["wx"] != 1 else "") + "On the hill"
                self.job = None

    def request(self, cmd, payload=b""):
        if cmd == radio_aprs.GET_VIEW:
            if payload[0] == radio_aprs.SEC_APRS:
                keys = {"aprs.built": 1, "aprs.call": "ZL1ABC-%d" % self.cfg["ssid"], "aprs.block": self.block,
                        "aprs.freq_hz": self.freq_hz, "aprs.pos_valid": 1, "aprs.last_why": self.last_why,
                        "aprs.last_ms": self.last_ms, "aprs.last_info": self.last_info, "aprs.rf_fail": self.rf_fail}
                keys.update({"aprs." + k: v for k, v in self.c.items()})
            else:
                keys = {"aprs.built": 1, "set.aprs_tx": self.cfg["tx"], "set.aprs_region": self.cfg["region"],
                        "set.aprs_ssid": self.cfg["ssid"], "set.aprs_symbol": "/[", "set.aprs_path": "WIDE1-1,WIDE2-1"}
                if self.wx_field:
                    keys["set.aprs_wx"] = self.cfg["wx"]
            text = "section=x\n" + "".join("%s=%s\n" % kv for kv in keys.items())
            return struct.pack("<IB", self.ms() & 0xFFFFFFFF, payload[0] + 1) + text.encode()
        if cmd == radio_aprs.APRS:
            op = payload[0]
            if op == radio_aprs.OP_SET:
                field, value = struct.unpack_from("<BI", payload, 1)
                name = {radio_aprs.F_SSID: "ssid", radio_aprs.F_REGION: "region"}.get(field)
                if field == radio_aprs.F_WX and self.wx_field:
                    name = "wx"
                if name is None:
                    raise LinkError(STATUS[2])
                self.cfg[name] = value
                if name == "region":
                    self.freq_hz = {3: 144575000, 0: 144390000}[value]
                self.sets.append((name, value))
                return b""
            if op == radio_aprs.OP_SEND_NOW:
                if self.block != "ok":
                    raise LinkError(STATUS[7])
                self.sends += 1
                self.job = self.clock.t + 2
                return b""
        raise LinkError("unknown command")


class Bench(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.radio = AprsRadio(self.clock)
        self.status, self.logs = {}, []
        self.ctl = radio_aprs.Control(self.radio.request, self.status.update, lambda *a: self.logs.append(a),
                                      now=self.clock.now, wall=self.clock.now, link_error=LinkError, no_answer=NoAnswer)

    def run_for(self, seconds, step=0.25):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            self.radio.tick()
            if self.ctl.due(self.clock.t):
                self.ctl.step(self.clock.t)

    def beacon(self, **arg):
        self.ctl.command("aprs_beacon", arg)
        self.run_for(0.25)

    def result(self):
        return self.status.get("aprs_beacon") or {}


class TestControl(Bench):
    def test_view_for_the_page(self):
        self.radio.last_ms, self.radio.last_why = self.radio.ms() - 90000, "interval"
        self.run_for(0.5)
        r = self.status["aprs_radio"]
        self.assertEqual((r["built"], r["call"], r["freq_hz"], r["freq_ok"], r["ssid"], r["wx"], r["wx_settable"],
                          r["auto"], r["path"], r["block"]),
                         (True, "ZL1ABC-7", 144575000, True, 7, "comment", True, False, "WIDE1-1,WIDE2-1", "ok"))
        self.assertAlmostEqual(r["last_t"], self.clock.t - 90.25, 0)
        self.run_for(10)
        self.assertEqual(self.radio.sends, 0)                       # reading sends nothing

    def test_beacon_with_suffix_and_weather(self):
        self.beacon(ssid=9, wx="off")
        self.assertEqual(self.radio.sets, [("ssid", 9), ("wx", 1)])  # set first, then Send now
        self.assertEqual((self.radio.sends, self.result()["state"]), (1, "sending"))
        self.run_for(3)
        self.assertEqual(self.result()["state"], "sent")
        self.assertEqual(self.result()["info"], "!3841.14S/17604.21E[On the hill")      # no weather in it
        self.assertEqual(self.status["aprs_radio"]["call"], "ZL1ABC-9")
        # The same again: nothing to set, the weather in it this time
        self.beacon(ssid=9, wx="comment")
        self.assertEqual(self.radio.sets[2:], [("wx", 0)])
        self.run_for(3)
        self.assertIn("22.6C 59% 1017hPa", self.result()["info"])

    def test_not_off_the_aprs_frequency(self):
        for hz in (146500000, 144390000):
            self.radio.freq_hz = hz
            self.beacon(ssid=7, wx="comment")
            self.assertEqual(self.result()["state"], "refused")
            self.assertIn("not New Zealand's 144.575", self.result()["error"])
        self.assertEqual((self.radio.sends, self.radio.sets), (0, []))
        self.radio.freq_hz = 432575000                              # 70 cm's APRS channel goes
        self.beacon()
        self.assertEqual(self.radio.sends, 1)

    def test_region(self):
        self.radio.freq_hz, self.radio.cfg["region"] = 144390000, 0
        self.ctl.command("aprs_region", {})
        self.run_for(0.25)
        self.assertEqual(self.radio.sets, [("region", 3)])
        self.assertEqual((self.status["aprs_radio"]["freq_hz"], self.result()["state"]), (144575000, "done"))

    def test_blocked(self):
        self.radio.block = "no_position"
        self.beacon(ssid=7)
        self.assertEqual((self.result()["state"], self.radio.sends), ("refused", 0))
        self.assertIn("no position", self.result()["error"])

    def test_old_firmware(self):
        # Without the weather field: refused when a weather choice is asked for, sent without one
        self.radio.wx_field = False
        self.run_for(0.5)
        self.assertEqual((self.status["aprs_radio"]["wx"], self.status["aprs_radio"]["wx_settable"]), (None, False))
        self.beacon(ssid=7, wx="off")
        self.assertEqual(self.result()["state"], "refused")
        self.assertIn("update Tramper Nav Basic", self.result()["error"])
        self.beacon(ssid=7, wx=None)
        self.run_for(3)
        self.assertEqual(self.result()["state"], "sent")

    def test_busy_then_sent_and_failed(self):
        self.radio.busy_for = 2
        self.beacon()
        self.run_for(2.5)
        self.assertEqual(self.result()["state"], "waiting")
        self.run_for(5)
        self.assertEqual(self.result()["state"], "sent")
        self.radio.fail_next = "no_key"
        self.beacon()
        self.run_for(3)
        self.assertEqual(self.result()["state"], "failed")
        self.assertIn("the transmitter didn't key", self.result()["error"])

    def test_no_answer_goes_up(self):
        def gone(cmd, payload=b""):
            raise NoAnswer("no answer")
        self.ctl.request = gone
        self.ctl.command("aprs_beacon", {"ssid": 7})
        with self.assertRaises(NoAnswer):
            self.ctl.step(self.clock.t)


class TestDriverAndRoute(unittest.TestCase):
    """The page's button to the radio: the route's command, the driver taking it, the bridge's status back"""

    def test_route_to_radio(self):
        import packet_store
        import radio_packet
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        clock = Clock()
        radio = AprsRadio(clock)

        def request(cmd, payload=b""):
            if cmd == radio_packet.PKT:         # packet mode off: its status alone, nothing else to say
                if payload[0] != radio_packet.OP_POLL:
                    raise LinkError("busy")
                return struct.pack("<BBIIHBBIIIIIB", 1, 0, 144575000, 144575000, 0, 0, 8, 0, 0, 0, 0, 1, 8) + b"ZL1ABC-7"
            return radio.request(cmd, payload)
        store = packet_store.Store(os.path.join(tmp.name, "packet.db"))
        self.addCleanup(store.close)
        status = {}
        drv = radio_packet.Driver(request, store, status.update, lambda *a: None, now=clock.now, link_error=LinkError,
                                  no_answer=NoAnswer, kiss_port=0, wall=clock.now)
        drv.reset("radio-1")
        os.environ["TRAMPER_PI_DATA"] = tmp.name
        import tramper_pi
        saved = (tramper_pi.PACKET_DB, tramper_pi._pkt["db"], tramper_pi.BRIDGE_STATUS)
        try:
            tramper_pi.PACKET_DB, tramper_pi._pkt["db"] = os.path.join(tmp.name, "packet.db"), None
            c = tramper_pi.app.test_client()
            h = {"X-Tramper": "1"}
            self.assertEqual(c.post("/api/aprs/beacon", json={"ssid": 16}, headers=h, base_url="http://localhost").status_code, 400)
            self.assertEqual(c.post("/api/aprs/beacon", json={"wx": "maybe"}, headers=h, base_url="http://localhost").status_code, 400)
            self.assertEqual(c.post("/api/aprs/beacon", json={"ssid": 9}, base_url="http://localhost").status_code, 403)
            self.assertTrue(c.post("/api/aprs/beacon", json={"ssid": 9, "wx": "station"}, headers=h,
                                   base_url="http://localhost").get_json()["ok"])
            for _ in range(40):
                clock.t += 0.25
                radio.tick()
                drv.tick()
                if drv.due(clock.t):
                    drv.step(clock.t)
            self.assertEqual(radio.sets, [("ssid", 9), ("wx", 2)])
            self.assertEqual((radio.sends, status["aprs_beacon"]["state"]), (1, "sent"))
            # The page reads it with the packet status
            tramper_pi.BRIDGE_STATUS = os.path.join(tmp.name, "status.json")
            tramper_pi._bridge_cache = (0.0, None)
            with open(tramper_pi.BRIDGE_STATUS, "w") as f:
                json.dump(status, f)
            j = c.get("/api/packet", base_url="http://localhost").get_json()
            self.assertEqual((j["aprs_radio"]["ssid"], j["aprs_radio"]["wx"], j["aprs_beacon"]["state"]), (9, "station", "sent"))
        finally:
            if tramper_pi._pkt["db"] is not None:
                tramper_pi._pkt["db"].close()
            tramper_pi.PACKET_DB, tramper_pi._pkt["db"], tramper_pi.BRIDGE_STATUS = saved
            tramper_pi._bridge_cache = (0.0, None)


if __name__ == "__main__":
    unittest.main()
