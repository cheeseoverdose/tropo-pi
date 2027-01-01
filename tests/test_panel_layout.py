#!/usr/bin/env python3
# test_panel_layout.py - the phone panel's five tabs (pi/panel.html, pi/tropo_pi.py): every element the page's script
# asks for by id is in the page, every link to a page goes somewhere, the status carries what the Summary and the
# badges show, the Summary's list of what's new, pictures go out only in modes under 2.5 minutes on the air, and the
# GPS tab's map gets its script and the radio's two map files (and nothing else from that folder).
#
#   python3 -m unittest discover -s tests

import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ["TROPO_PI_DATA"] = TMP.name
os.environ["TROPO_PI_RUN"] = os.path.join(TMP.name, "run")
os.environ["KESTREL_STATUS"] = os.path.join(TMP.name, "status.json")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import tropo_pi  # noqa: E402

PANEL = os.path.join(HERE, "..", "pi", "panel.html")


class TestPanelPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PANEL, encoding="utf-8") as f:
            cls.page = f.read()
        cls.html, cls.js = cls.page.split("<script>", 1)
        cls.ids = set(re.findall(r'\bid="([^"]+)"', cls.html))

    def test_ids_the_script_uses(self):
        used = set(re.findall(r'\$\("([^"]+)"\)', self.js))
        self.assertEqual(sorted(used - self.ids), [])

    def test_ids_once(self):
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])

    def test_pages(self):
        sections = re.findall(r'<section id="([^"]+)"([^>]*)>', self.html)
        names = {s for s, _ in sections}
        tabs = re.findall(r'<button data-s="([^"]+)"', self.html)
        self.assertEqual(tabs, ["s-sum", "s-msg", "s-pics", "s-gps", "s-more"])
        self.assertTrue(set(tabs) <= names)
        under = {}
        for sid, attrs in sections:
            self.assertIn('data-title="', attrs, sid)
            parent = re.search(r'data-tab="([^"]+)"', attrs)
            if parent:
                under[sid] = parent.group(1)
        for sid, parent in under.items():
            # under a tab, or under a page that is: one level more at most
            self.assertTrue(parent in tabs or under.get(parent) in tabs, sid)
        for target in re.findall(r'data-go="([^"]+)"', self.html):
            self.assertIn(target, names)
        # every page under More has its row there, and nothing is left without a way to it
        more = [s for s, a in sections if 'data-tab="s-more"' in a]
        go = set(re.findall(r'data-go="([^"]+)"', self.html))
        self.assertEqual(sorted(set(more) - go), [])
        # a page under one of More's has its row on that page
        body = dict(re.findall(r'<section id="([^"]+)"[^>]*>(.*?)</section>', self.html, re.S))
        for sid, parent in under.items():
            if parent not in tabs:
                self.assertIn('data-go="%s"' % sid, body[parent], sid)

    def test_questions_in_the_page(self):
        # The window an iPhone opens as it joins the Pi's Wi-Fi never shows the browser's own pop-ups: confirm()
        # answers Cancel there unseen, so a button that asked with it did nothing. The page asks with its own sheet
        for name in ("confirm", "alert", "prompt"):
            self.assertIsNone(re.search(r"(?<![\w.$])%s\(" % name, self.js), name)
        self.assertIn("function ask(", self.js)
        self.assertIn('id="ask"', self.html)

    def test_scrolling_clear_of_the_header(self):
        # The header stays at the top: scrollIntoView puts what it brings into view under it (a map's + button, an
        # email's subject), so the page scrolls with its own scrollToEl, which leaves room for it
        self.assertNotIn("scrollIntoView(", self.js)
        self.assertIn("function scrollToEl(", self.js)

    def test_writes_from_the_panel(self):
        # Every request of the page's that changes something carries X-Tropo, which the Pi asks for (api() sends it;
        # the uploads that go by XMLHttpRequest or fetch set it themselves)
        self.assertIn('headers: { "X-Tropo": "1" }', re.search(r"async function api\(.*?\n}", self.js, re.S).group(0))
        for line in self.js.splitlines():
            if re.search(r'\.open\("POST"', line) or re.search(r'fetch\("/api/[^"]*", \{ method: "(POST|DELETE)"', line):
                self.assertIn('"X-Tropo"', line, line.strip())

    def test_wide_layout(self):
        self.assertIn("@media (min-width: 1000px)", self.page)
        self.assertIn('matchMedia("(min-width: 1000px)")', self.js)

    def test_pc_layout(self):
        # A PC (a mouse and a window 1200 px wide or more) gets its own layout, picked by itself; The Pi > This screen
        # picks another for that device. Its sidebar has every page: made from More's rows, so none is left out
        self.assertIn('matchMedia("(min-width: 1200px) and (hover: hover) and (pointer: fine)")', self.js)
        self.assertIn("body.pc #nav-more", self.page)
        self.assertEqual(re.findall(r'data-l="(\w+)"', self.html), ["auto", "touch", "pc"])
        self.assertIn('localStorage.getItem("layout")', self.js)
        self.assertIn('$("s-more").children', self.js)

    def test_map(self):
        self.assertIn('<script src="/map.js"></script>', self.html)
        for name in tropo_pi.MAP_FILES[:2]:
            self.assertIn('"/maps/%s"' % name, self.js)
        with open(os.path.join(HERE, "..", "pi", "map.js"), encoding="utf-8") as f:
            self.assertIn('"%s"' % tropo_pi.MAP_FILES[2], f.read())     # (the world's: from where the first of them is)


class TestPanelStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()

    def get(self, path):
        return self.c.get(path, base_url="http://localhost")

    def post(self, path, body=None):
        return self.c.post(path, json=body or {}, headers={"X-Tropo": "1"}, base_url="http://localhost")

    def test_only_from_the_panel(self):
        # Anything that changes something only from the panel's page (it sends X-Tropo): a web page from anywhere
        # else, open on the phone, can't make the radio send or delete a thing. Reading stays open, and the editor's
        # page closing (a beacon, with no headers) still gives the cable back
        refused = {"ok": False, "error": "Only from the Tropo Pi panel"}
        with mock.patch.object(tropo_pi.sender, "start") as start, \
                mock.patch.object(tropo_pi, "run", return_value=(0, "")) as run:
            for method, path in (("post", "/api/tone"), ("post", "/api/send"), ("post", "/api/packet/line"),
                                 ("post", "/api/packet/aprs"), ("post", "/api/packet/connect"),
                                 ("post", "/api/mail/checkin"), ("post", "/api/memos/fm/stop"),
                                 ("post", "/api/bridge/stop"), ("post", "/api/settings"), ("post", "/api/clock"),
                                 ("delete", "/api/photos/0123456789ab"), ("delete", "/api/aprs")):
                r = getattr(self.c, method)(path, json={}, base_url="http://localhost")
                self.assertEqual((r.status_code, r.get_json()), (403, refused), path)
            start.assert_not_called()
            run.assert_not_called()
        self.assertEqual(self.get("/api/patterns").status_code, 200)
        self.assertEqual(self.c.post("/api/link/close?s=gone", base_url="http://localhost").get_json(), {"ok": True})
        self.assertEqual(self.post("/api/settings", {"vox": False}).status_code, 200)

    def test_restart_and_shut_down(self):
        # The Pi page's two buttons: systemctl reboot or poweroff a second after the answer (run here at once, and
        # stood in for); only from the panel; if systemctl says no, the Pi page says why
        ran = []

        class Now:
            def __init__(self, delay, fn, args=()):
                self.fn, self.args = fn, args

            def start(self):
                self.fn(*self.args)
        answers = {"poweroff": (1, "Failed to power off system via logind: Access denied")}
        with mock.patch.object(tropo_pi.threading, "Timer", Now), \
                mock.patch.object(tropo_pi, "run", lambda *cmd, **kw: (ran.append(cmd), answers.get(cmd[-1], (0, "")))[1]):
            for action in ("reboot", "poweroff"):
                r = self.c.post("/api/system/" + action, json={}, base_url="http://localhost")
                self.assertEqual(r.status_code, 403, action)                # not from the panel: refused
                r = self.c.post("/api/system/" + action, json={}, headers={"X-Tropo": "1"}, base_url="http://localhost")
                self.assertEqual(r.get_json(), {"ok": True}, action)
            self.assertEqual([c for c in ran if c[0] == "systemctl"], [("systemctl", "reboot"), ("systemctl", "poweroff")])
            self.assertEqual(tropo_pi.pi_status()["power_error"],
                             "Didn't shut down: Failed to power off system via logind: Access denied")
            self.assertEqual(self.c.post("/api/system/halt", headers={"X-Tropo": "1"}, base_url="http://localhost").status_code, 404)
            self.c.post("/api/system/reboot", json={}, headers={"X-Tropo": "1"}, base_url="http://localhost")
            self.assertNotIn("power_error", tropo_pi.pi_status())          # that one went

    def test_status_commands_not_every_poll(self):
        # The status comes every second or so (every 0.4 s while a picture goes out): what changes seldom and costs a
        # command (the addresses, the clock's sync, the sound card) is asked every 10 s, the receiver's service every 1 s
        tropo_pi._slow["v"] = None
        tropo_pi._rx_unit["state"] = None
        with mock.patch.object(tropo_pi, "run", return_value=(0, "active")) as run:
            for _ in range(5):
                self.assertEqual(self.get("/api/status").status_code, 200)
        cmds = [c.args for c in run.call_args_list]
        for cmd in (("hostname", "-I"), ("aplay", "-l"), ("systemctl", "is-active", tropo_pi.RX_UNIT)):
            self.assertEqual(sum(1 for c in cmds if c[:len(cmd)] == cmd), 1, cmd)
        self.assertEqual(sum(1 for c in cmds if c[0] == "timedatectl"), 1)
        tropo_pi._slow["v"] = None
        tropo_pi._rx_unit["state"] = None

    def test_status(self):
        j = self.get("/api/status").get_json()
        self.assertEqual([m["id"] for m in j["modes"]], ["robot36", "scottie1", "martin1", "pd120"])
        self.assertEqual(set(j["unread"]), {"aprs", "mailbox", "memos", "email", "dmr", "tlink", "chat"})
        self.assertIs(j["packet_on"], False)
        self.assertIs(j["dmr_on"], False)

    def test_modes_under_the_most_on_air(self):
        self.assertTrue(all(tropo_pi.MODE_SECONDS[m] < tropo_pi.AIR_MAX_S for m in tropo_pi.SEND_MODES))
        self.assertEqual(tropo_pi.AIR_MAX_S, 150)
        r = self.post("/api/settings", {"mode": "scottie2"})
        self.assertEqual(r.status_code, 400)
        with open(tropo_pi.SETTINGS_FILE, "w") as f:
            json.dump({"mode": "scottie2"}, f)
        self.assertEqual(tropo_pi.load_settings()["mode"], "robot36")
        os.remove(tropo_pi.SETTINGS_FILE)

    def test_summary(self):
        self.assertEqual(self.get("/api/summary").get_json()["items"], [])
        db = tropo_pi.pkt()
        db.aprs_import("ZL1ABC-7", [{"ms": 1000, "state": 0, "state_name": "received", "station": "ZL2XYZ-7",
                                     "msgno": "1", "text": "Saw your track", "read": 0, "age": 60}], [], now=1797400000)
        items = self.get("/api/summary").get_json()["items"]
        self.assertEqual([(i["kind"], i["who"], i["ref"]) for i in items], [("aprs", "ZL2XYZ-7", "ZL2XYZ-7")])
        self.assertIn("Saw your track", items[0]["text"])
        self.assertEqual(self.get("/api/status").get_json()["unread"]["aprs"], 1)
        db.aprs_read("ZL2XYZ-7")
        self.assertEqual(self.get("/api/summary").get_json()["items"], [])
        db.aprs_delete("ZL2XYZ-7")          # the module, and so its packet file, is shared with the other tests

    def test_map_files(self):
        r = self.get("/map.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r.headers["Content-Type"])
        self.assertIn(b"class TropoMap", r.data)
        r.close()
        for name in tropo_pi.MAP_FILES:
            r = self.get("/maps/" + name)
            self.assertEqual(r.status_code, 200, name)
            self.assertIn("ETag", r.headers)
            self.assertEqual(int(r.headers["Content-Length"]), os.path.getsize(os.path.join(tropo_pi.MAPS, name)))
            etag = r.headers["ETag"]
            r.close()
            # The phone asks again each time and gets "not modified" while the file is the same
            r = self.c.get("/maps/" + name, base_url="http://localhost", headers={"If-None-Match": etag})
            self.assertEqual(r.status_code, 304, name)
            r.close()
        for bad in ("README.md", "..%2Fpanel.html", "../tropo_pi.py", "nope.bin"):
            self.assertEqual(self.get("/maps/" + bad).status_code, 404, bad)


if __name__ == "__main__":
    unittest.main()
