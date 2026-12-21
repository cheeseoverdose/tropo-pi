#!/usr/bin/env python3
# test_editor_e2e.py - RadioFoundry's Codeplug Editor as the Pi serves it (radio_panel.py, pi_link.js), in a headless
# Chromium, reading and writing a simulated DM-32UV (fake_radio.py: RadioFoundry's cpsSim on a pseudo-terminal) through
# the Pi's link: no Web Serial, the radio on the Pi's cable. The cable goes back to the bridge when the page closes.
#
# Needs a Tramper Nav Basic checkout with cpsSim built, the editor as the site builds it (python3 site/build.py: its
# folder, with codeplug/index.html), and Python's playwright with Chromium:
#   RFOUNDRY_CHECKOUT=../tramper-nav-basic RFOUNDRY_EDITOR=../tramper-nav-basic/build/site \
#       python3 -m unittest tests.test_editor_e2e

import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
EDITOR = os.environ.get("RFOUNDRY_EDITOR", "")
CPSSIM = os.path.join(CHECKOUT, "tests", "host", "cpsSim")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright and CHECKOUT and os.access(CPSSIM, os.X_OK) and
                     os.path.isfile(os.path.join(EDITOR, "codeplug", "index.html")),
                     "needs playwright, RFOUNDRY_CHECKOUT with cpsSim built and RFOUNDRY_EDITOR")
class TestEditorThroughThePi(unittest.TestCase):
    def test_read_and_write(self):
        import codeplug_store
        import fw_store
        import radio_panel
        import tramper_pi
        from fake_radio import FakeRadio
        from werkzeug.serving import make_server

        tmp = tempfile.TemporaryDirectory()
        fw_store.ROOT = os.path.join(tmp.name, "firmware")
        fw_store.RELEASES = os.path.join(fw_store.ROOT, "releases")
        fw_store.STATE = os.path.join(fw_store.ROOT, "state.json")
        fw_store.BRIDGE_STATUS = radio_panel.BRIDGE_STATUS = os.path.join(tmp.name, "status.json")
        codeplug_store.ROOT = os.path.join(tmp.name, "codeplug")
        rel = os.path.join(fw_store.RELEASES, "tnb-20261217-test000")
        os.makedirs(rel)
        os.symlink(os.path.abspath(CHECKOUT), os.path.join(rel, "tools"))
        os.symlink(os.path.abspath(EDITOR), os.path.join(rel, "editor"))
        with open(os.path.join(rel, "release.json"), "w") as f:
            json.dump({"tag": "tnb-20261217-test000", "git": "b0c7aef5", "file": "x.bin", "manifest": "x.json",
                       "committed": 1765000000, "bytes": 1, "subject": "test"}, f)
        dump = os.path.join(tmp.name, "flash.bin")
        radio = FakeRadio(CPSSIM, args=("--populate", "--dump", dump))
        bridge = []
        saved = (radio_panel.bridge_active, radio_panel.bridge_ctl, radio_panel.radio_link.find_port)
        radio_panel.bridge_active = lambda: True
        radio_panel.bridge_ctl = bridge.append
        radio_panel.radio_link.find_port = lambda: radio.port
        server = make_server("127.0.0.1", 0, tramper_pi.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = "http://localhost:%d/editor/codeplug/" % server.server_port
        errors = []
        try:
            with sync_playwright() as p:
                exe = "/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None
                browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
                page = browser.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.get_by_role("button", name="Read from Radio").click()
                page.get_by_text("Connected to", exact=False).first.wait_for(timeout=60000)
                page.get_by_text("Sim 40").first.wait_for(timeout=30000)
                self.assertEqual(bridge, ["stop"])
                self.assertEqual(codeplug_store.backups()[0]["reason"], "before the editor")
                self.assertIsNotNone(radio_panel.link.session)
                # a channel renamed in the grid's form, written to the radio through the Pi
                page.locator("tr", has_text="Sim 40").get_by_role("button", name="Edit").click()
                page.locator("#f-name").fill("Tramper 40")
                page.get_by_role("button", name="Save", exact=True).last.click()
                page.get_by_text("Tramper 40").first.wait_for(timeout=10000)
                page.get_by_role("button", name="Write to Radio").first.click()
                page.get_by_role("dialog").get_by_role("button", name="Write to Radio").click()
                page.get_by_text("now holds this codeplug", exact=False).first.wait_for(timeout=120000)
                page.close()                # pagehide: the cable back to the bridge
                for _ in range(50):
                    if radio_panel.link.session is None and len(bridge) == 2:
                        break
                    time.sleep(0.1)
                self.assertIsNone(radio_panel.link.session)
                self.assertEqual(bridge, ["stop", "start"])
                browser.close()
            radio.close()                   # cpsSim leaves its flash in dump
            with open(dump, "rb") as f:
                self.assertIn(b"Tramper 40", f.read())
        finally:
            server.shutdown()
            radio_panel.link.close()
            radio.close()
            radio_panel.bridge_active, radio_panel.bridge_ctl, radio_panel.radio_link.find_port = saved
            tmp.cleanup()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
