#!/usr/bin/env python3
# test_sat_store.py - the satellites the Pi keeps (pi/sat_store.py), with AMSAT's bulletin, ARISS's and CelesTrak's
# elements and AMSAT's status API stood in for by texts in their shapes: the bulletin read (its header and footer, a
# broken set refused, the newer of two kept), each check a pair of lines has to pass, what the reports of a mode add
# up to, the list with your own frequencies and with what only the status page knows, the fetches (what is due, an
# error kept for the page while the other fetch still runs, the back-off, the status never more often than AMSAT asks,
# nothing kept of who reported), the page's view (the place following the radio's GPS, the ones chosen for the radio
# and why one can't go), what the radio is given, and elements pasted in. And the list file itself: every satellite
# and mode in it well formed.
#
#   python3 -m unittest discover -s tests

import json
import os
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import sat_store as ss  # noqa: E402

EPOCH = 1797854400.0        # 26355.5: 21 December 2026, 12:00 UTC


def ck(line):
    return line + str((sum(int(c) for c in line if c.isdigit()) + line.count("-")) % 10)


def pair(norad, day="26355.50000000", incl=51.64, motion=15.5):
    l1 = "1 %05dU 98067A   %s  .00001000  00000-0  10000-3 0  999" % (norad, day)
    l2 = "2 %05d %8.4f 120.0000 0005000  10.0000  20.0000 %11.8f12345" % (norad, incl, motion)
    assert len(l1) == 68 and len(l2) == 68
    return ck(l1), ck(l2)


def three(norad, name, **kw):
    return "%s\n%s\n%s\n" % ((name,) + pair(norad, **kw))


NAMES = {25544: "ISS", 27607: "SO-50", 43017: "AO-91", 61781: "AO-123", 43678: "PO-101", 67291: "RS95S (QMR-KWT-2)",
         40908: "LILACSAT-2", 7530: "AO-07", 44909: "RS-44", 24278: "FO-29", 14781: "UO-11", 43804: "Suomi 100"}
BULLETIN = ("SB KEPS @ AMSAT $ORB26355.1\n2Line Orbital Elements 26355.AMSAT\n\nHR AMSAT ORBITAL ELEMENTS FOR AMATEUR "
            "SATELLITES\nFROM AN EXAMPLE STATION December 21, 2026\nBID: $ORB26355.1\n\n" +
            "".join(three(n, name) for n, name in NAMES.items()) +
            "IO-86\n1 40931U 15052B   26355.5 a line that was cut short\n" + pair(40931)[1] + "\n/EX\n")
CAT = {"data": [
    {"id": 1, "name": "SO-50_[FM]", "display_name": "SO-50 [FM]", "website": "", "norad_cat_id": 27607,
     "links": {"self": "x", "reports": "y"}, "report_count": 9, "latest_observation_time": "2026-12-21T17:00:00Z"},
    {"id": 2, "name": "AO-123_[FM]", "display_name": "AO-123 [FM]", "norad_cat_id": 61781, "report_count": 2950,
     "latest_observation_time": "2026-12-21T18:20:15Z"},
    {"id": 3, "name": "NEWSAT-1_[FM]", "display_name": "NEWSAT-1 [FM]", "norad_cat_id": 70001, "report_count": 3,
     "latest_observation_time": "2026-12-20T01:00:00+00:00"},
    {"id": 4, "name": "ISS_[DATV]", "display_name": "ISS [DATV]", "norad_cat_id": 25544, "report_count": 0,
     "latest_observation_time": None},
    {"id": 5, "name": "SO-131_[V/u_FM]", "display_name": "SO-131 [V/u FM]", "norad_cat_id": 101101,
     "report_count": 20, "latest_observation_time": "2026-12-21T10:00:00Z"}],
    "meta": {"count": 5, "api_version": "1.5"}}
SUMM = {"data": [
    {"name": "AO-123_[FM]", "satellite_display_name": "AO-123 [FM]", "report": "Telemetry Only", "report_count": 11,
     "latest_observation_time": "2026-12-21T18:20:15Z", "callsign": "Q0TST", "grid_square": "AA00"},
    {"name": "AO-123_[FM]", "report": "Not Heard", "report_count": 4, "latest_observation_time": "2026-12-21T14:04:00Z"},
    {"name": "AO-123_[FM]", "report": "Heard", "report_count": 4, "latest_observation_time": "2026-12-21T03:29:07Z"},
    {"name": "SO-50_[FM]", "report": "Heard", "report_count": 6, "latest_observation_time": "2026-12-21T17:00:00Z"},
    {"name": "SO-50_[FM]", "report": "Made Up", "report_count": 99, "latest_observation_time": "2026-12-21T17:00:00Z"},
    {"name": "ISS_[FM]", "report": "Crew Active", "report_count": 1, "latest_observation_time": "2026-12-21T12:00:00Z"}],
    "meta": {"hours": 72, "count": 6, "api_version": "1.5"}}


class Web:
    """What the store fetches, by address: a text, or an error to raise"""

    def __init__(self, **pages):
        self.pages = {"daily-bulletin": BULLETIN, "catalog.php": json.dumps(CAT), "summary.php": json.dumps(SUMM)}
        self.pages.update(pages)
        self.asked = []

    def __call__(self, url, accept=None):
        self.asked.append(url)
        for key, page in self.pages.items():
            if key in url:
                if isinstance(page, Exception):
                    raise page
                return page
        raise ss.FetchError("no such page here: " + url)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_was, ss.ROOT = ss.ROOT, os.path.join(self.tmp.name, "sat")
        self.now = EPOCH + 6 * 3600
        self.logs = []

    def tearDown(self):
        ss.ROOT = self.root_was
        self.tmp.cleanup()

    def fetch(self, web=None, **kw):
        kw.setdefault("now", self.now)
        return ss.fetch(force=kw.pop("force", True), get=web or Web(), log=lambda *a: self.logs.append(" ".join(a)), **kw)


class TestElements(StoreCase):
    def test_the_bulletin(self):
        sets, bad = ss.parse_elements(BULLETIN)
        self.assertEqual(sorted(sets), sorted(NAMES))
        self.assertEqual(bad, 1)                                # IO-86's cut line
        self.assertEqual(sets[25544]["name"], "ISS")
        self.assertEqual(sets[67291]["name"], "RS95S (QMR-KWT-2)")
        self.assertEqual(sets[25544]["epoch"], EPOCH)
        self.assertEqual(len(sets[25544]["l1"]), 69)

    def test_two_lines_three_lines_and_the_newer_of_two(self):
        a, b = pair(25544), pair(25544, day="26356.25000000")
        sets, bad = ss.parse_elements("%s\n%s\n0 ISS (ZARYA)\n%s\n%s\n\n%s\r\n%s\r\n" % (a + b + pair(27607)))
        self.assertEqual((sorted(sets), bad), ([25544, 27607], 0))
        self.assertEqual(sets[25544]["epoch"], EPOCH + 0.75 * 86400)
        self.assertEqual(sets[25544]["name"], "ISS (ZARYA)")
        self.assertEqual(sets[27607]["name"], "")
        self.assertEqual(ss.parse_elements("nothing here\n1 2 3\n"), ({}, 0))

    def test_each_check_of_a_pair(self):
        l1, l2 = pair(25544)
        self.assertEqual(ss.tle_pair(" The  ISS \x07", l1, l2)["name"], "The ISS")
        for a, b, why in ((l1[:-1] + str((int(l1[-1]) + 1) % 10), l2, "checksum"), (l1, pair(27607)[1], "catalog"),
                          (l1[:68], l2, "69"), (l2, l1, "69"), (ck("1 A5544" + l1[7:68]), ck("2 A5544" + l2[7:68]), "catalog"),
                          (l1, ck(l2[:52] + "99.00000000" + l2[63:68]), "range"),
                          (l1, ck(l2[:8] + "181.0000" + l2[16:68]), "range"),
                          (ck(l1[:20] + "400.50000000" + l1[32:68]), l2, "number"),
                          (l1, ck(l2[:26] + "00x5000" + l2[33:68]), "number"), (l1.replace("U", "\u00dc"), l2, "")):
            with self.assertRaises(ValueError, msg=why) as e:
                ss.tle_pair("x", a, b)
            self.assertIn(why, str(e.exception))
        self.assertEqual(ss.tle_epoch(pair(1, day="00001.00000000")[0]), 946684800.0)          # 1 January 2000
        self.assertEqual(ss.tle_epoch(pair(1, day="99365.00000000")[0]), 946598400.0)          # 31 December 1999

    def test_pasted(self):
        with self.assertRaises(ValueError):
            ss.paste("no elements in this", self.now)
        with self.assertRaises(ValueError) as e:
            ss.paste("\n".join(pair(25544, day="26365.00000000")), self.now)
        self.assertIn("ahead", str(e.exception))
        r = ss.paste("NEW ONE\n%s\n%s\n" % pair(70123), self.now)
        self.assertEqual(r, {"sets": 1, "changed": 1, "refused": 0})
        self.assertEqual(ss.keps()["records"]["70123"]["src"], "pasted")
        self.assertEqual(ss.paste("%s\n%s\n" % pair(70123), self.now)["changed"], 0)            # the same again
        self.fetch(Web(**{"daily-bulletin": BULLETIN + three(70123, "NEW-1", day="26355.75000000")}))
        r = ss.keps()["records"]["70123"]
        self.assertEqual((r["src"], r["name"]), ("amsat", "NEW-1"))                           # newer from AMSAT: kept
        ss.paste("%s\n%s\n" % pair(70123), self.now)                                           # older, pasted after
        self.assertEqual(ss.keps()["records"]["70123"]["src"], "amsat")


class TestStatus(StoreCase):
    def test_what_the_reports_say(self):
        v = ss.verdict
        self.assertEqual(v({"Heard": [6, 100]})["v"], "working")
        self.assertEqual(v({"Heard": [1, 100], "Not Heard": [9, 90]})["v"], "working")         # heard since
        self.assertEqual(v({"Heard": [4, 50], "Not Heard": [4, 90], "Telemetry Only": [11, 99]}),
                         {"v": "mixed", "h": 4, "t": 11, "n": 4, "heard": 50, "last": 99})
        self.assertEqual(v({"Crew Active": [1, 70]})["v"], "working")
        self.assertEqual(v({"Telemetry Only": [3, 80]})["v"], "telemetry")
        self.assertEqual(v({"Telemetry Only": [3, 80], "Not Heard": [1, 90]})["v"], "quiet")
        self.assertEqual(v({"Not Heard": [2, 90]})["v"], "quiet")
        self.assertEqual(v({}, 12), {"v": "none", "h": 0, "t": 0, "n": 0, "heard": None, "last": 12})
        self.assertEqual(v({"Heard": "x", "Not Heard": [None, 3]})["v"], "none")               # not counts: nothing

    def test_names(self):
        self.assertEqual(ss._split("AO-123_[FM]"), ("AO-123", "FM"))
        self.assertEqual(ss._split("SO-131_[V/u_FM]"), ("SO-131", "V/u FM"))
        self.assertEqual(ss._split("Out_of_the_Box_[Music]"), ("Out_of_the_Box", "Music"))
        self.assertEqual(ss._split("Plain_Name"), ("Plain Name", ""))
        self.assertEqual([ss._kind(m) for m in ("FM", "V/u FM", "VHF Digi", "SSTV", "SSDV", "TLM", "U/v", "NB", "Music", "Crew")],
                         ["fm", "fm", "digi", "sstv", "ssdv", "tlm", "linear", "linear", "other", "fm"])

    def test_the_status_kept_is_counts_only(self):
        self.fetch()
        with open(os.path.join(ss.ROOT, "status.json")) as f:
            text = f.read()
        st = json.loads(text)
        self.assertNotIn("Q0TST", text)
        self.assertNotIn("callsign", text)
        self.assertNotIn("grid", text)
        self.assertEqual(st["sum"]["SO-50_[FM]"], {"Heard": [6, 1797872400]})                  # the made-up kind is left out
        self.assertEqual(st["names"]["NEWSAT-1_[FM]"], {"display": "NEWSAT-1 [FM]", "norad": 70001, "last": 1797728400, "n": 3})
        self.assertEqual((st["hours"], st["api"]), (72, "1.5"))

    def test_a_status_page_that_sends_something_else(self):
        for page in ("<html>busy</html>", "[]", '{"data": {}}', json.dumps({"data": [], "meta": {}})):
            r = self.fetch(Web(**{"catalog.php": page}), what=("status",))
            self.assertIn("error", r["status"], page)
            self.assertFalse(os.path.exists(os.path.join(ss.ROOT, "status.json")))
            self.now += 600


class TestFetch(StoreCase):
    def test_everything_due(self):
        web = Web()
        r = self.fetch(web)
        self.assertEqual(r["keps"], {"sets": 12, "changed": 12, "refused": 1})
        self.assertEqual(r["status"], {"modes": 5, "reported": 3})
        k = ss.keps()
        self.assertEqual((k["bulletin"], k["sets"], k["fetched"]), ("ORB26355.1", 12, int(self.now)))
        self.assertTrue(all(u.startswith("https://") for u in web.asked))
        # CelesTrak is asked only for the listed satellites the bulletin lacks, by catalog number, never for a group
        cel = [u for u in web.asked if "celestrak" in u]
        self.assertEqual(len(cel), 1)
        self.assertIn("CATNR=", cel[0])
        self.assertNotIn("GROUP", cel[0])
        asked = {int(i) for i in cel[0].split("CATNR=")[1].split("&")[0].split(",")}
        self.assertFalse(asked & set(NAMES))
        self.assertIn(26931, asked)                                 # NO-44: listed, not in this bulletin
        self.assertEqual(ss.state(), {})

    def test_ariss_newer_and_celestrak(self):
        iss = "ISS\n%s\n%s\n" % pair(25544, day="26355.70000000")
        cel = three(26931, "PCSAT (NO-44)") + three(99999, "NOT ASKED FOR")
        self.fetch(Web(**{"iss.txt": iss, "celestrak": cel}))
        recs = ss.keps()["records"]
        self.assertEqual((recs["25544"]["src"], recs["25544"]["epoch"]), ("ariss", EPOCH + 0.2 * 86400))
        self.assertEqual(recs["26931"]["src"], "celestrak")
        self.assertNotIn("99999", recs)
        self.assertEqual(recs["27607"]["src"], "amsat")
        # an older set from ARISS never replaces a newer one
        self.now += 13 * 3600
        self.fetch(Web(**{"iss.txt": "ISS\n%s\n%s\n" % pair(25544, day="26355.10000000")}))
        self.assertEqual(ss.keps()["records"]["25544"]["epoch"], EPOCH + 0.2 * 86400)

    def test_what_is_due(self):
        web = Web()
        self.fetch(web)
        n = len(web.asked)
        self.assertEqual(self.fetch(web, force=False), {})                      # nothing due yet
        self.assertEqual(len(web.asked), n)
        r = self.fetch(web)                                                     # Update now, a moment later
        self.assertIn("keps", r)
        self.assertEqual(r["status"], {"waited": 300})                          # AMSAT's 5 minutes
        self.assertFalse([u for u in web.asked[n:] if "status.amsat" in u])
        self.now += 301
        self.assertIn("modes", self.fetch(web, what=("status",))["status"])
        self.now += 3600
        r = self.fetch(web, force=False)                                        # the hourly timer
        self.assertEqual(list(r), ["status"])
        self.now += 12 * 3600
        self.assertEqual(sorted(self.fetch(web, force=False)), ["keps", "status"])

    def test_one_fails_the_other_runs(self):
        r = self.fetch(Web(**{"daily-bulletin": ss.FetchError("no answer from www.amsat.org: is the Pi on the internet?")}))
        self.assertIn("error", r["keps"])
        self.assertIn("modes", r["status"])
        v = ss.view(self.now)
        self.assertIn("no answer", v["keps"]["error"])
        self.assertIsNone(v["status"]["error"])
        self.now += 400
        self.fetch()                                                            # it works again: the note goes
        self.assertIsNone(ss.view(self.now)["keps"]["error"])

    def test_a_short_bulletin_isnt_kept(self):
        self.fetch()
        r = self.fetch(Web(**{"daily-bulletin": three(25544, "ISS", day="26356.00000000")}))
        self.assertIn("1 element set", r["keps"]["error"])
        self.assertEqual(ss.keps()["records"]["25544"]["epoch"], EPOCH)

    def test_back_off(self):
        web = Web(**{"catalog.php": ss.FetchError("status.amsat.org: HTTP 429", back_off=True),
                     "daily-bulletin": ss.FetchError("www.amsat.org: HTTP 503", back_off=True)})
        self.fetch(web)
        n = len(web.asked)
        self.now += 600
        self.assertEqual(self.fetch(web), {})                                   # asked to wait: nothing asked
        self.assertEqual(len(web.asked), n)
        self.now += ss.BACK_OFF_S
        self.assertEqual(sorted(self.fetch(Web())), ["keps", "status"])

    def test_only_https(self):
        with self.assertRaises(ss.FetchError):
            ss._get("http://www.amsat.org/tle/daily-bulletin.txt")
        with self.assertRaises(ss.FetchError):
            ss._get("file:///etc/hostname")


class TestView(StoreCase):
    def test_the_list_with_what_amsat_knows(self):
        self.fetch()
        v = ss.view(self.now)
        by = {s["id"]: s for s in v["sats"]}
        self.assertEqual(by["SO-50"]["tr"][0]["st"]["v"], "working")
        self.assertEqual(by["SO-50"]["tle"]["src"], "amsat")
        self.assertEqual(by["AO-123"]["tr"][0]["st"]["v"], "mixed")
        self.assertEqual(by["ISS"]["tr"][0]["st"], {"v": "working", "h": 1, "t": 0, "n": 0, "heard": 1797854400,
                                                    "last": 1797854400})       # the crew heard on it
        self.assertEqual(by["ISS"]["tr"][-1], {"id": "datv", "kind": "ssdv", "label": "DATV", "amsat": "ISS_[DATV]",
                                               "auto": True, "st": ss.verdict({}, None)})
        new = by["NEWSAT-1"]                                                    # only the status page has it
        self.assertEqual((new["norad"], new["listed"], new["tr"][0]["kind"]), (70001, "amsat", "fm"))
        self.assertEqual(new["tr"][0]["st"]["last"], 1797728400)
        self.assertIsNone(by["SO-131"]["norad"])                                # AMSAT's 101101 is no catalog number
        self.assertNotIn("st", by["PO-101"]["tr"][0])                           # not on the status page here
        self.assertEqual([o["name"] for o in v["others"]], ["Suomi 100"])       # elements only
        self.assertEqual(v["status"]["credit"], "Satellite status data: AMSAT, https://status.amsat.org")
        self.assertEqual(v["keps"]["sets"], 12)

    def test_your_own_frequencies(self):
        self.fetch()
        ss.save_settings({"custom": {"id": "NEWSAT-1", "up": "145.9", "down": "436,3875", "tone": "88.5"}})
        s = {x["id"]: x for x in ss.view(self.now)["sats"]}["NEWSAT-1"]
        self.assertEqual(s["tr"][0], {"id": "mine", "kind": "fm", "label": "Your own frequencies", "up": 145900000,
                                      "down": 436387500, "tone": 885})
        # One with elements only (in the bulletin, in no list) joins the list once it has frequencies
        ss.save_settings({"custom": {"id": "Suomi 100", "up": "145.95", "down": "437.775"}})
        v = ss.view(self.now)
        suomi = {x["id"]: x for x in v["sats"]}["Suomi 100"]
        self.assertEqual((suomi["norad"], suomi["tr"][0]["down"], suomi["tle"]["src"]), (43804, 437775000, "amsat"))
        self.assertEqual(v["others"], [])
        ss.save_settings({"chosen": [{"id": "Suomi 100"}]})
        self.assertEqual(ss.bundle(self.now)["profiles"], [{"catalog_id": 43804, "rx_hz": 437775000, "tx_hz": 145950000,
                                                            "tx_tone_tenths": 0}])
        ss.save_settings({"custom": {"id": "Suomi 100"}})                       # taken off: elements only again
        self.assertEqual([o["name"] for o in ss.view(self.now)["others"]], ["Suomi 100"])
        self.assertEqual(ss.settings()["chosen"], [])
        ss.save_settings({"custom": {"id": "SO-50", "up": 145.86, "down": 436.8}})
        ss.save_settings({"chosen": [{"id": "SO-50", "tr": "mine"}, {"id": "ISS"}]})
        self.assertEqual(ss.settings()["chosen"], [{"id": "SO-50", "tr": "mine"}, {"id": "ISS", "tr": "fm"}])
        ss.save_settings({"custom": {"id": "SO-50"}})                           # taken off: back to the list's mode
        self.assertEqual(ss.settings()["chosen"][0], {"id": "SO-50", "tr": "fm"})
        self.assertNotIn("SO-50", ss.settings()["custom"])
        for bad in ({"id": "SO-50", "up": "145.85"}, {"id": "SO-50", "up": "abc", "down": "436.8"},
                    {"id": "SO-50", "up": "145.85", "down": "436.8", "tone": "300"}, {"id": "NOPE", "up": "1", "down": "2"},
                    {"id": "SO-50", "up": "0.5", "down": "436.8"}):
            with self.assertRaises(ValueError, msg=bad):
                ss.save_settings({"custom": bad})

    def test_choosing_for_the_radio(self):
        self.fetch()
        self.assertEqual([c["id"] for c in ss.view(self.now)["chosen"]],
                         ["ISS", "SO-50", "AO-91", "AO-123", "PO-101", "RS95S", "CAS-3H"])
        with self.assertRaises(ValueError):
            ss.save_settings({"chosen": [{"id": "NOT-A-SAT"}]})
        with self.assertRaises(ValueError):
            ss.save_settings({"chosen": [{"id": "ISS", "tr": "nope"}]})
        with self.assertRaises(ValueError):
            ss.save_settings({"chosen": [{"id": "TEVEL2-%d" % n} for n in range(1, 10)] + [{"id": "ISS"}, {"id": "SO-50"}]})
        ss.save_settings({"chosen": [{"id": "ISS", "tr": "aprs"}, {"id": "ISS"}, {"id": "IO-86"}, {"id": "SO-132"},
                                     {"id": "RS-44"}, {"id": "TEVEL2-1"}, {"id": "SO-50"}]})
        c = {x["id"]: x for x in ss.view(self.now)["chosen"]}
        self.assertEqual(len(c), 6)                                             # the ISS once
        self.assertEqual((c["ISS"]["tr"], c["ISS"]["ok"]), ("aprs", True))      # 437.825 both ways
        self.assertEqual((c["SO-50"]["ok"], c["SO-50"]["why"]), (True, ""))
        self.assertIn("No Keplerian elements", c["IO-86"]["why"])               # its set in the bulletin was cut
        self.assertIn("catalog number", c["SO-132"]["why"])
        self.assertIn("Not an FM mode", c["RS-44"]["why"])
        self.assertIn("No Keplerian elements", c["TEVEL2-1"]["why"])
        old = ss.view(self.now + 31 * 86400)                                    # a month on with nothing fetched
        self.assertIn("over 30 days", {x["id"]: x for x in old["chosen"]}["SO-50"]["why"])

    def test_what_the_radio_is_given(self):
        self.fetch()
        ss.save_settings({"custom": {"id": "PO-101", "up": "29.6", "down": "145.9"}})
        ss.save_settings({"chosen": [{"id": "SO-50"}, {"id": "ISS"}, {"id": "PO-101", "tr": "mine"}, {"id": "AO-91"}]})
        b = ss.bundle(self.now)
        self.assertEqual(b["names"], ["SO-50", "ISS", "AO-91"])
        self.assertEqual(b["left"], [{"id": "PO-101", "why": "A frequency outside the radio's 2 m and 70 cm bands"}])
        l1, l2 = pair(27607)
        self.assertEqual(b["records"][0], {"catalog_id": 27607, "name": "SO-50", "line1": l1, "line2": l2})
        self.assertEqual(b["profiles"], [
            {"catalog_id": 27607, "rx_hz": 436795000, "tx_hz": 145850000, "tx_tone_tenths": 670},
            {"catalog_id": 25544, "rx_hz": 437800000, "tx_hz": 145990000, "tx_tone_tenths": 670},
            {"catalog_id": 43017, "rx_hz": 145960000, "tx_hz": 435250000, "tx_tone_tenths": 0}])
        self.assertEqual([set(r) for r in b["records"]], [{"catalog_id", "name", "line1", "line2"}] * 3)

    def test_the_place(self):
        self.fetch()
        self.assertIsNone(ss.view(self.now)["place"])
        v = ss.view(self.now, fix={"lat": -38.1234567, "lon": 175.7654321, "alt": 312})
        self.assertEqual(v["place"], {"lat": -38.12346, "lon": 175.76543, "alt": 312, "name": "The radio's GPS",
                                      "src": "radio", "t": int(self.now)})
        ss.save_settings({"place": {"lat": 52.0, "lon": 5.0, "alt": 3, "name": "JO22"}, "follow": False, "min_el": 15})
        v = ss.view(self.now, fix={"lat": -38.1, "lon": 175.7, "alt": 300})      # not followed now
        self.assertEqual((v["place"]["lat"], v["place"]["src"], v["follow"], v["min_el"]), (52.0, "typed", False, 15))
        for bad in ({"lat": 91, "lon": 0}, {"lat": "x", "lon": 0}, {"lat": 0, "lon": 181}):
            with self.assertRaises(ValueError):
                ss.set_place(bad["lat"], bad["lon"])
        with self.assertRaises(ValueError):
            ss.save_settings({"min_el": 80})

    def test_the_radio_as_last_seen(self):
        ss.radio_seen({"uid": "abc", "capacity": 10, "inventory": [[25544, 1797854400]], "profiles": [], "loaded": 1}, self.now)
        self.assertEqual(ss.view(self.now)["radio"], {"time": int(self.now), "uid": "abc", "capacity": 10,
                                                      "inventory": [[25544, 1797854400]], "profiles": []})


class TestTheList(unittest.TestCase):
    def test_every_satellite_and_mode(self):
        cat = ss.catalog()
        sats = cat["satellites"]
        self.assertGreaterEqual(len(sats), 60)
        self.assertRegex(cat["as_of"], r"^20\d\d-\d\d-\d\d$")
        ids = [s["id"] for s in sats]
        self.assertEqual(len(ids), len(set(ids)))
        norads = [s["norad"] for s in sats if s["norad"] is not None]
        self.assertEqual(len(norads), len(set(norads)))
        amsat = []
        for s in sats:
            self.assertTrue(s["norad"] is None or (isinstance(s["norad"], int) and 0 < s["norad"] <= 99999), s["id"])
            self.assertTrue(s["tr"], s["id"])
            self.assertEqual(len({t["id"] for t in s["tr"]}), len(s["tr"]), s["id"])
            for t in s["tr"]:
                self.assertIn(t["kind"], ss.KINDS, s["id"])
                self.assertTrue(t["label"])
                for key in ("up", "up_hi", "down", "down_hi"):
                    if key in t:
                        self.assertTrue(isinstance(t[key], int) and 28000000 <= t[key] <= 10500000000, (s["id"], key))
                if "up_hi" in t:
                    self.assertGreater(t["up_hi"], t["up"])
                if "tone" in t:
                    self.assertTrue(t["tone"] == 0 or 600 <= t["tone"] <= 2600, s["id"])
                if "amsat" in t:
                    self.assertRegex(t["amsat"], r"^[A-Za-z0-9._-]+_\[[A-Za-z0-9./_-]+\]$")
                    self.assertEqual(ss._split(t["amsat"])[0].upper(), s["id"].upper())
                    amsat.append(t["amsat"])
        self.assertEqual(len(amsat), len(set(amsat)))
        by = {s["id"]: s for s in sats}
        so50 = by["SO-50"]["tr"][0]
        self.assertEqual((so50["up"], so50["down"], so50["tone"], so50["arm"]), (145850000, 436795000, 670, 744))
        iss = {t["id"]: t for t in by["ISS"]["tr"]}
        self.assertEqual((by["ISS"]["norad"], by["ISS"]["tr"][0]["id"], iss["fm"]["down"]), (25544, "fm", 437800000))
        # Its APRS is on 70 cm (ARISS's status page, December 2026); 2 m, where it was before, stays in the list
        for tid, hz, status in (("aprs", 437825000, "ISS_[UHF_Digi]"), ("aprs-2m", 145825000, "ISS_[VHF_Digi]")):
            self.assertEqual((iss[tid]["up"], iss[tid]["down"], iss[tid]["amsat"]), (hz, hz, status))
        for c in ss.DEFAULT_CHOSEN:                 # what the radio gets until you choose: FM, in its bands
            t = next(t for t in by[c["id"]]["tr"] if t["id"] == c["tr"])
            self.assertTrue(by[c["id"]]["norad"] and t["kind"] == "fm" and ss.in_bands(t["up"]) and ss.in_bands(t["down"]), c)


if __name__ == "__main__":
    unittest.main()
