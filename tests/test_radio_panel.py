#!/usr/bin/env python3
# test_radio_panel.py - the panel's Radio tab (pi/radio_panel.py) through Flask's test client, with the radio jobs'
# tool (radio_tools.py) and systemd stood in for: a backup, a restore (backed up first, the same radio only), a
# firmware install, one job at a time, the stock file, the Codeplug Editor's link over a loopback port (bytes both
# ways, closed, closed when idle), the editor's page with pi_link.js, NZART's files, the Pi's own codeplug editor
# (its edits kept, checked and written: not over a codeplug that changed on the radio, unless asked), and the contour
# map (checked, loaded with the long job's time, not over a DMR ID database that needs its room unless asked, removed).
#
#   python3 -m unittest discover -s tests

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TRAMPER_PI_DATA", TMP.name)
os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import codeplug_edit   # noqa: E402
import codeplug_store  # noqa: E402
import fw_store        # noqa: E402
import nzart_store     # noqa: E402
import radio_panel     # noqa: E402
import tramper_pi      # noqa: E402

UID = "1234abcd"


def image(channels):
    img = bytearray(b"\xff" * codeplug_store.IMAGE_SIZE)
    img[codeplug_store.BANK0_BITMAP:codeplug_store.BANK0_BITMAP + 16] = b"\x00" * 16
    img[codeplug_store.BANK0_BITMAP] = (1 << channels) - 1
    return bytes(img)


class FakeRadio:
    """radio_tools.py as the jobs see it: the radio's codeplug, what was asked"""

    def __init__(self):
        self.codeplug = image(2)
        self.uid = UID
        self.calls = []
        self.timeouts = []
        self.hold = None            # an Event a job waits on
        self.topo = False           # the radio holds the contour map
        self.db = None              # its DMR ID database, as radio_tools.py tells it

    def tool(self, job, *args, timeout=None):
        a = [str(x) for x in args]
        self.calls.append(a)
        self.timeouts.append(timeout)
        if self.hold is not None:
            self.hold.wait(10)
        cmd = a[2] if a[0] == "--port" else a[0]
        if cmd == "backup":
            with open(a[a.index("--out") + 1], "wb") as f:
                f.write(self.codeplug)
            return {"uid": self.uid, "git": "b0c7aef5", "board": "DM-32UV", "moved": 2, "seconds": 0.4}
        if cmd == "restore":
            with open(a[a.index("--image") + 1], "rb") as f:
                img = f.read()
            if "--keep-settings" in a:                  # the radio's settings area as it is
                img = codeplug_store.with_settings(img, self.codeplug)
            self.codeplug = img
            return {"uid": self.uid, "written": 3}
        if cmd == "update":
            return {"route": "stub", "git": "c0ffee00", "expected_git": "c0ffee00", "codec": "dm32-049"}
        if cmd == "topo":
            base = {"uid": self.uid, "git": "b0c7aef5", "database": self.db}
            if "--erase" in a:
                was, self.topo = self.topo, False
                return dict(base, erased=was, state="none", have=0)
            if "--check" in a:
                return dict(base, state="loaded" if self.topo else "none", have=1576 if self.topo else 0, blocks=1576)
            if self.db and not self.db["fits"] and "--anyway" not in a:
                raise radio_panel.JobError("The radio's DMR ID database (%d callsigns) needs the room the map takes"
                                           % self.db["count"], code="database")
            written, self.topo = 0 if self.topo else 1576, True
            if "--anyway" in a:
                self.db = None
            return dict(base, state="loaded", written=written, have=1576, blocks=1576, seconds=1180.0,
                        database=self.db)
        if cmd == "stock":
            with open(a[a.index("--stock") + 1], "rb") as f:
                if not f.read().startswith(b"BAOFENG"):
                    raise radio_panel.JobError("Not a stock DM-32UV firmware file this build knows")
            return {"name": "DM32.01.01.049"}
        raise AssertionError(a)


class FakeCables:
    """radio_tools.py over several cables: a radio on each (by its port), what was asked of which, all at once"""

    def __init__(self):
        self.radios = {
            "/dev/ttyUSB0": {"uid": "aaaa0001", "name": "ALPHA", "dmr_id": 5300001, "git": "b0c7aef5"},
            "/dev/ttyUSB1": {"uid": "bbbb0002", "name": "BRAVO", "dmr_id": 5300002, "git": "b0c7aef5"},
            "/dev/ttyUSB2": {"uid": "cccc0003", "answer": False},            # switched off
        }
        self.calls = []
        self.busy = 0               # how many radios were being written at once, most
        self.now = 0
        self.lock = threading.Lock()
        self.fail_update = set()    # ports whose install stops
        self.db_big = set()         # ports whose DMR ID database needs the map's room

    def ports(self):
        return [{"device": d, "label": "USB 1-1.%d" % (i + 2)} for i, d in enumerate(sorted(self.radios))]

    def tool(self, job, *args, timeout=None):
        a = [str(x) for x in args]
        port, cmd = a[1], a[2]
        r = self.radios[port]
        with self.lock:
            self.calls.append((port, cmd, timeout, "--anyway" in a))
        if cmd in ("who", "probe"):
            if r.get("answer") is False:
                return {"answer": False}
            return {"answer": True, "uid": r["uid"], "git": r["git"], "board": "DM-32UV", "dm32": True, "stub": True,
                    "features": "FM,DMR,CPS_FAST", **({"name": r["name"], "dmr_id": r["dmr_id"]} if cmd == "who" else {})}
        if cmd == "backup":
            with open(a[a.index("--out") + 1], "wb") as f:
                f.write(image(1))
            return {"uid": r["uid"], "git": r["git"], "board": "DM-32UV", "moved": 2, "seconds": 0.1}
        with self.lock:
            self.now += 1
            self.busy = max(self.busy, self.now)
        try:
            time.sleep(0.15)        # the others start meanwhile
            if cmd == "update":
                if port in self.fail_update:
                    raise radio_panel.JobError("The radio stopped answering")
                r["git"] = "c0ffee00"
                return {"route": "stub", "git": "c0ffee00"}
            if cmd == "topo":
                if port in self.db_big and "--anyway" not in a:
                    raise radio_panel.JobError("The radio's DMR ID database (21000 callsigns) needs the room the map "
                                               "takes", code="database")
                return {"uid": r["uid"], "state": "loaded", "written": 1576, "have": 1576, "blocks": 1576,
                        "seconds": 1100.0, "database": None}
        finally:
            with self.lock:
                self.now -= 1
        raise AssertionError(a)


class PanelCase(unittest.TestCase):
    """The panel with the radio jobs' world in a temporary folder, the bridge and radio_tools.py stand-ins"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        fw_store.ROOT = os.path.join(d, "firmware")
        fw_store.RELEASES = os.path.join(fw_store.ROOT, "releases")
        fw_store.STATE = os.path.join(fw_store.ROOT, "state.json")
        fw_store.BRIDGE_STATUS = radio_panel.BRIDGE_STATUS = os.path.join(d, "status.json")
        codeplug_store.ROOT = os.path.join(d, "codeplug")
        nzart_store.ROOT = os.path.join(d, "nzart")
        nzart_store.FILES = os.path.join(nzart_store.ROOT, "files")
        nzart_store.INDEX = os.path.join(nzart_store.ROOT, "index.json")
        radio_panel.STOCK_DIR = os.path.join(fw_store.ROOT, "stock")
        radio_panel.STOCK_FILE = os.path.join(radio_panel.STOCK_DIR, "stock.bin")
        radio_panel.STOCK_INFO = os.path.join(radio_panel.STOCK_DIR, "stock.json")
        self.topo_saved = (radio_panel.TOPO_FILE, radio_panel.TOPO_STATE)
        radio_panel.TOPO_FILE = os.path.join(d, "north-island.topo")
        radio_panel.TOPO_STATE = os.path.join(fw_store.ROOT, "topo.json")
        with open(radio_panel.TOPO_FILE, "wb") as f:
            f.write(b"TNTP" + bytes(6000))
        self.radio = FakeRadio()
        self.bridge = {"active": True, "calls": []}
        self.saved = (radio_panel.tool, radio_panel.bridge_active, radio_panel.bridge_ctl,
                      radio_panel.radio_link.find_port, radio_panel.LINK_IDLE_S)
        radio_panel.tool = self.radio.tool
        radio_panel.bridge_active = lambda: self.bridge["active"]

        def ctl(action):
            self.bridge["calls"].append(action)
            self.bridge["active"] = action == "start"
        radio_panel.bridge_ctl = ctl
        radio_panel.radio_link.find_port = lambda: "loop://"
        radio_panel.jobs.job = None
        with open(radio_panel.BRIDGE_STATUS, "w") as f:
            json.dump({"gps": {"radio": {"id": UID, "board": "DM-32UV", "firmware": "b0c7aef5"}}}, f)
        self.c = tramper_pi.app.test_client()

    def tearDown(self):
        radio_panel.TOPO_FILE, radio_panel.TOPO_STATE = self.topo_saved
        radio_panel.link.close()
        (radio_panel.tool, radio_panel.bridge_active, radio_panel.bridge_ctl,
         radio_panel.radio_link.find_port, radio_panel.LINK_IDLE_S) = self.saved
        self.tmp.cleanup()

    def get(self, path, **kw):
        return self.c.get(path, base_url="http://localhost", **kw)

    def post(self, path, body=None, **kw):
        kw.setdefault("headers", {"X-Tramper": "1"})
        if "data" in kw:
            return self.c.post(path, base_url="http://localhost", **kw)
        return self.c.post(path, json=body or {}, base_url="http://localhost", **kw)

    def finish(self):
        for _ in range(200):
            j = radio_panel.jobs.status()
            if j and not j["running"]:
                return j
            time.sleep(0.02)
        self.fail("the job didn't finish")

    def make_build(self, tag="tnb-20261217-c0ffee0", git="c0ffee00", editor=True):
        path = os.path.join(fw_store.RELEASES, tag)
        os.makedirs(os.path.join(path, "tools", "tools"))
        with open(os.path.join(path, "tools", "tools", "cps_fast.py"), "w") as f:
            f.write("#")
        img = b"\x01\x02" * 100
        name = "tramper-nav-basic-dm32-%s.bin" % git[:7]
        with open(os.path.join(path, name), "wb") as f:
            f.write(img)
        with open(os.path.join(path, name[:-4] + ".json"), "w") as f:
            f.write("{}")
        if editor:
            os.makedirs(os.path.join(path, "editor", "codeplug"))
            os.makedirs(os.path.join(path, "editor", "static", "js"))
            with open(os.path.join(path, "editor", "codeplug", "index.html"), "w") as f:
                f.write('<!DOCTYPE html><html><head><title>Codeplug Editor</title>'
                        '<script type="module" src="../static/js/app.js?v=1"></script></head><body></body></html>')
            with open(os.path.join(path, "editor", "static", "js", "app.js"), "w") as f:
                f.write("export const x = 1;")
        with open(os.path.join(path, "release.json"), "w") as f:
            json.dump({"tag": tag, "git": git, "subject": "A build", "committed": 1765000000, "file": name,
                       "manifest": name[:-4] + ".json", "bytes": len(img), "sha256": hashlib.sha256(img).hexdigest()}, f)
        return tag


class TestRadioPanel(PanelCase):
    def test_backup(self):
        r = self.post("/api/codeplug/backup")
        self.assertEqual(r.status_code, 200, r.get_json())
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertTrue(j["result"]["new"])
        self.assertEqual(self.bridge["calls"], ["stop", "start"])
        cp = self.get("/api/codeplug").get_json()
        self.assertEqual(cp["radio"], UID)
        self.assertEqual(len(cp["backups"]), 1)
        self.assertEqual(cp["backups"][0]["reason"], "by hand")
        # the download is the image itself
        b = cp["backups"][0]
        r = self.get("/codeplug/%s/%s.bin" % (UID, b["id"]))
        self.assertEqual(r.data, self.radio.codeplug)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        # the next backup reads with the last one as its cache
        self.post("/api/codeplug/backup")
        self.finish()
        self.assertIn("--cache", self.radio.calls[-1])

    def test_restore(self):
        old, _ = codeplug_store.add(UID, image(5), "automatic", now=1000)
        r = self.post("/api/codeplug/%s/%s/restore" % (UID, old["id"]))
        self.assertEqual(r.status_code, 200)
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(self.radio.codeplug, image(5))
        self.assertNotIn("--keep-settings", self.radio.calls[-1])  # a restore puts the settings area back too
        undo = codeplug_store.read(UID, j["result"]["undo"])
        self.assertEqual(undo[1], image(2))             # what the radio had, kept first
        self.assertEqual(undo[0]["reason"], "before a restore")
        # another radio's backup isn't written to this one
        other, _ = codeplug_store.add("feedbeef", image(7), "automatic", now=1000)
        self.post("/api/codeplug/feedbeef/%s/restore" % other["id"])
        j = self.finish()
        self.assertIn("isn't the one", j["error"])
        self.assertEqual(self.radio.codeplug, image(5))
        self.assertEqual(self.bridge["active"], True)

    def delete(self, path):
        return self.c.delete(path, base_url="http://localhost", headers={"X-Tramper": "1"})

    def test_cpedit(self):
        self.assertIsNone(self.get("/api/cpedit").get_json()["model"])         # nothing backed up yet
        r = self.post("/api/cpedit/channel", {"name": "X", "rx_hz": 146500000})
        self.assertEqual(r.status_code, 400)
        self.assertIn("No codeplug to edit yet", r.get_json()["error"])
        ed = codeplug_edit.Editor(b"\xff" * codeplug_store.IMAGE_SIZE)
        ed.channel({"name": "Hamilton", "rx_hz": 146625000, "tx_hz": 146025000, "mode": "fm"})
        ed.channel({"name": "Simplex", "rx_hz": 146500000, "mode": "fm"})
        self.radio.codeplug = bytes(ed.img)
        codeplug_store.add(UID, self.radio.codeplug, "automatic", now=1000)
        j = self.get("/api/cpedit").get_json()
        self.assertEqual((j["radio"], j["editing"], j["connected"]), (UID, False, True))
        self.assertEqual([c["name"] for c in j["model"]["channels"]], ["Hamilton", "Simplex"])
        # Edits: each kept on the Pi at once, checked, and counted
        j = self.post("/api/cpedit/channel", {"name": "Pirongia", "rx_hz": 147250000, "tx_hz": 147850000,
                                              "mode": "fm", "tx_tone": "123.0"}).get_json()
        self.assertEqual((j["ok"], j["at"], j["editing"], j["changes"]["total"]), (True, 3, True, 1))
        r = self.post("/api/cpedit/channel", {"name": "", "rx_hz": 146500000})
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "The channel's name can't be empty"))
        self.assertEqual(self.post("/api/cpedit/zone", {"name": "Waikato", "channels": [3, 1]}).get_json()["at"], 0)
        tg = self.post("/api/cpedit/contact", {"name": "NZ Wide", "id": 530, "type": "group"}).get_json()["at"]
        self.post("/api/cpedit/list", {"name": "NZ", "contacts": [tg]})
        self.post("/api/cpedit/general", {"name": "ZL1ABC", "dmr_id": 5300123})
        j = self.delete("/api/cpedit/channel/1").get_json()
        self.assertEqual(j["model"]["zones"][0]["channels"], [3])
        self.assertEqual(j["changes"]["total"], 6)       # a channel, a zone, a contact, a list, the name; one gone
        self.assertEqual(self.post("/api/cpedit/zone-move", {"slot": 0, "by": 1}).status_code, 200)
        self.assertEqual(self.delete("/api/cpedit/thing/1").status_code, 404)
        edited = codeplug_edit.working(UID)[1]
        self.assertEqual(self.radio.codeplug, bytes(ed.img))                   # nothing on the radio yet
        # Written: a backup first, then the edits, which become the newest backup and are done with
        self.assertEqual(self.post("/api/cpedit/write").status_code, 200)
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(self.radio.codeplug, edited)
        # (the backup first found what the newest backup already held: not kept twice)
        self.assertEqual([b["reason"] for b in codeplug_store.backups(UID)], ["written by the editor", "automatic"])
        self.assertEqual(j["result"]["undo"], codeplug_store.backups(UID)[1]["id"])
        self.assertEqual(self.bridge["calls"], ["stop", "start"])
        j = self.get("/api/cpedit").get_json()
        self.assertFalse(j["editing"])
        self.assertEqual(j["model"]["general"]["name"], "ZL1ABC")
        self.assertEqual(self.post("/api/cpedit/write").status_code, 400)       # nothing to write
        # The radio's codeplug changed while edits waited (on its keypad, say): not written over unless asked
        self.post("/api/cpedit/channel", {"n": 2, "name": "Simplex 2", "rx_hz": 146500000, "mode": "fm"})
        other = codeplug_edit.Editor(self.radio.codeplug)
        other.channel({"n": 3, "name": "Changed here", "rx_hz": 147250000, "mode": "fm"})
        self.radio.codeplug = bytes(other.img)
        self.post("/api/cpedit/write")
        j = self.finish()
        self.assertEqual(j["code"], "changed", j)
        self.assertEqual(self.radio.codeplug, bytes(other.img))
        self.assertTrue(self.get("/api/cpedit").get_json()["editing"])         # the edits wait still
        self.post("/api/cpedit/write", {"force": True})
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(codeplug_edit.read_channel(self.radio.codeplug, 2)["name"], "Simplex 2")
        # Discarded: back to the radio's newest backup
        self.post("/api/cpedit/channel", {"n": 2, "name": "Gone", "rx_hz": 146500000, "mode": "fm"})
        j = self.post("/api/cpedit/discard").get_json()
        self.assertFalse(j["editing"])
        self.assertEqual({c["n"]: c["name"] for c in j["model"]["channels"]}[2], "Simplex 2")
        # Only from the panel
        r = self.c.post("/api/cpedit/channel", json={"name": "X", "rx_hz": 146500000}, base_url="http://localhost")
        self.assertEqual(r.status_code, 403)

    def settings(self, img, fill):
        s, e = codeplug_store.SETTINGS
        return img[:s] + bytes([fill]) * (e - s) + img[e:]

    def test_cpedit_keeps_settings(self):
        """The radio's own settings (its settings area: the ballistics calculator's) changed while edits wait: the
        write goes ahead and leaves them as the radio has them"""
        s, e = codeplug_store.SETTINGS
        ed = codeplug_edit.Editor(b"\xff" * codeplug_store.IMAGE_SIZE)
        ed.channel({"name": "Hamilton", "rx_hz": 146625000, "tx_hz": 146025000, "mode": "fm"})
        self.radio.codeplug = self.settings(bytes(ed.img), 0x11)
        codeplug_store.add(UID, self.radio.codeplug, "automatic", now=1000)
        self.post("/api/cpedit/channel", {"n": 1, "name": "Hamilton 2", "rx_hz": 146625000, "tx_hz": 146025000,
                                          "mode": "fm"})
        self.radio.codeplug = self.settings(self.radio.codeplug, 0x22)  # the range changed on the radio, say
        self.post("/api/cpedit/write")
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(codeplug_edit.read_channel(self.radio.codeplug, 1)["name"], "Hamilton 2")
        self.assertEqual(self.radio.codeplug[s:e], b"\x22" * (e - s))       # not put back
        self.assertIn("--keep-settings", self.radio.calls[-1])
        self.assertTrue(any("stay as the radio has them" in x for x in j["log"]), j["log"])
        newest = codeplug_store.backups(UID)[0]
        self.assertEqual(newest["reason"], "written by the editor")
        self.assertEqual(codeplug_store.read(UID, newest["id"])[1], self.radio.codeplug)  # what the radio has
        # A channel changed on the radio still stops it; Write anyway still leaves the settings area
        self.post("/api/cpedit/channel", {"n": 1, "name": "Hamilton 3", "rx_hz": 146625000, "tx_hz": 146025000,
                                          "mode": "fm"})
        other = codeplug_edit.Editor(self.radio.codeplug)
        other.channel({"n": 2, "name": "Changed here", "rx_hz": 147250000, "mode": "fm"})
        self.radio.codeplug = self.settings(bytes(other.img), 0x33)
        self.post("/api/cpedit/write")
        j = self.finish()
        self.assertEqual(j["code"], "changed", j)
        self.post("/api/cpedit/write", {"force": True})
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(codeplug_edit.read_channel(self.radio.codeplug, 1)["name"], "Hamilton 3")
        self.assertEqual(self.radio.codeplug[s:e], b"\x33" * (e - s))
        # Nothing changed on the radio since: no line about its settings
        self.post("/api/cpedit/channel", {"n": 1, "name": "Hamilton 4", "rx_hz": 146625000, "tx_hz": 146025000,
                                          "mode": "fm"})
        self.post("/api/cpedit/write")
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertFalse(any("stay as the radio has them" in x for x in j["log"]), j["log"])

    def test_install(self):
        tag = self.make_build()
        fw = self.get("/api/firmware").get_json()
        self.assertEqual(fw["builds"][0]["tag"], tag)
        self.assertEqual(fw["radio"]["git"], "b0c7aef5")
        self.assertIsNone(fw["radio"]["tag"])
        self.assertTrue(fw["editor"])
        r = self.post("/api/firmware/install", {"tag": tag})
        self.assertEqual(r.status_code, 200, r.get_json())
        j = self.finish()
        self.assertIsNone(j["error"], j)
        upd = self.radio.calls[-1]
        self.assertEqual(upd[2], "update")
        self.assertEqual(upd[upd.index("--route") + 1], "auto")
        self.assertNotIn("--stock", upd)
        self.assertEqual(self.radio.calls[0][2], "backup")         # the codeplug first
        self.assertEqual(fw_store.state()["installed"]["tag"], tag)
        # update mode needs the stock file
        self.post("/api/firmware/install", {"tag": tag, "route": "bootloader"})
        self.assertIn("stock firmware file", self.finish()["error"])
        self.assertEqual(self.post("/api/firmware/install", {"tag": "nope"}).status_code, 400)

    def test_map(self):
        """The contour map: checked, loaded (the long job's time), found older once the Pi's file changes, removed"""
        m = self.get("/api/firmware").get_json()["map"]
        self.assertEqual(m["file"], {"label": "North Island", "bytes": 6004, "blocks": 2})
        self.assertIsNone(m["radio"])
        self.assertEqual(self.post("/api/firmware/map", {"op": "check"}).status_code, 200)
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual((j["kind"], j["result"]["state"]), ("topo", "none"))
        self.assertIn("--check", self.radio.calls[-1])
        self.assertEqual(self.get("/api/firmware").get_json()["map"]["radio"]["state"], "none")
        self.assertEqual(self.bridge["calls"], ["stop", "start"])          # the cable lent, then given back
        self.post("/api/firmware/map", {"op": "load"})
        j = self.finish()
        self.assertIsNone(j["error"], j)
        a = self.radio.calls[-1]
        self.assertEqual(a[a.index("--map") + 1], radio_panel.TOPO_FILE)
        self.assertNotIn("--check", a)
        self.assertEqual(self.radio.timeouts[-1], radio_panel.TOPO_TIMEOUT_S)
        self.assertIn("holds the contour map", j["result"]["note"])
        m = self.get("/api/firmware").get_json()["map"]["radio"]
        self.assertEqual((m["state"], m["uid"]), ("loaded", UID))
        self.post("/api/firmware/map", {"op": "load"})                     # again: nothing to write
        self.assertIn("held the map already", self.finish()["result"]["note"])
        time.sleep(0.01)
        with open(radio_panel.TOPO_FILE, "wb") as f:                        # a new map on the Pi
            f.write(b"TNTP" + bytes(7000))
        self.assertEqual(self.get("/api/firmware").get_json()["map"]["radio"]["state"], "older")
        self.post("/api/firmware/map", {"op": "erase"})
        j = self.finish()
        self.assertIn("Removed", j["result"]["note"])
        self.assertEqual(self.get("/api/firmware").get_json()["map"]["radio"]["state"], "none")
        self.assertEqual(self.post("/api/firmware/map", {"op": "nonesuch"}).status_code, 400)
        r = self.c.post("/api/firmware/map", json={"op": "load"}, base_url="http://localhost")
        self.assertEqual(r.status_code, 403)                               # a page from anywhere else

    def test_map_database(self):
        """A DMR ID database that needs the map's room: the load stops first (Load it anyway), then goes on asked"""
        self.radio.db = {"format": "N", "count": 21000, "fits": False}
        self.post("/api/firmware/map", {"op": "load"})
        j = self.finish()
        self.assertEqual(j["code"], "database")
        self.assertIn("21000 callsigns", j["error"])
        self.assertFalse(self.radio.topo)
        self.post("/api/firmware/map", {"op": "load", "anyway": True})
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertIn("--anyway", self.radio.calls[-1])
        self.assertIn("wiped", j["result"]["note"])
        self.assertTrue(self.radio.topo)

    def test_map_no_file(self):
        os.remove(radio_panel.TOPO_FILE)
        self.assertIsNone(self.get("/api/firmware").get_json()["map"]["file"])
        self.post("/api/firmware/map", {"op": "load"})
        self.assertIn("no map file", self.finish()["error"])
        self.assertEqual(self.radio.calls, [])                             # the cable never taken

    def test_other_pages_refused(self):
        tag = self.make_build()
        for path, body in (("/api/firmware/install", {"tag": tag}), ("/api/codeplug/backup", {}), ("/api/link/open", {})):
            r = self.c.post(path, json=body, base_url="http://localhost")
            self.assertEqual(r.status_code, 403, path)
        self.assertEqual(self.c.post("/api/link/close?any=1", base_url="http://localhost").status_code, 200)
        self.assertEqual(self.get("/api/firmware").status_code, 200)
        self.assertIsNone(radio_panel.jobs.status())

    def test_one_at_a_time(self):
        self.radio.hold = threading.Event()
        self.assertEqual(self.post("/api/codeplug/backup").status_code, 200)
        r = self.post("/api/codeplug/backup")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.post("/api/link/open").status_code, 409)
        self.assertEqual(self.get("/api/status").get_json()["radio"]["cable"], "job")
        self.assertEqual(self.post("/api/bridge/start").status_code, 400)
        self.radio.hold.set()
        self.finish()
        self.assertIsNone(self.get("/api/status").get_json()["radio"]["cable"])

    def test_stock(self):
        r = self.post("/api/firmware/stock", data={"stock": (io.BytesIO(b"nothing"), "x.bin")},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(os.path.exists(radio_panel.STOCK_FILE))
        r = self.post("/api/firmware/stock", data={"stock": (io.BytesIO(b"BAOFENG..."), "DM32.01.01.049.bin")},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(os.stat(radio_panel.STOCK_FILE).st_mode & 0o777, 0o600)
        self.assertEqual(self.get("/api/firmware").get_json()["stock"]["name"], "DM32.01.01.049")
        tag = self.make_build()
        self.post("/api/firmware/install", {"tag": tag, "route": "bootloader"})
        self.assertIsNone(self.finish()["error"])
        upd = self.radio.calls[-1]
        self.assertEqual(upd[upd.index("--route") + 1], "bootloader")
        self.assertEqual(upd[upd.index("--stock") + 1], radio_panel.STOCK_FILE)
        self.assertNotIn("backup", [c[2] for c in self.radio.calls if c[0] == "--port"])
        self.c.delete("/api/firmware/stock", base_url="http://localhost", headers={"X-Tramper": "1"})
        self.assertFalse(os.path.exists(radio_panel.STOCK_FILE))
        # never served back
        self.assertEqual(self.get("/firmware/%s/stock.bin" % tag).status_code, 404)

    def test_link(self):
        r = self.post("/api/link/open")
        self.assertEqual(r.status_code, 200, r.get_json())
        sid = r.get_json()["session"]
        self.assertEqual(self.bridge["calls"], ["stop"])
        self.assertEqual(codeplug_store.backups(UID)[0]["reason"], "before the editor")
        self.assertEqual(self.post("/api/codeplug/backup").status_code, 409)
        tx = self.c.post("/api/link/tx?s=" + sid, data=b"\xa5\x5aHELLO", base_url="http://localhost",
                         content_type="application/octet-stream", headers={"X-Tramper": "1"})
        self.assertEqual(tx.status_code, 200)
        rx = self.get("/api/link/rx?s=%s&at=0&wait=2" % sid)
        self.assertEqual(rx.data, b"\xa5\x5aHELLO")         # loop://: what goes out comes back
        self.assertEqual(rx.headers["X-Link-At"], "7")
        t0 = time.monotonic()
        rx = self.get("/api/link/rx?s=%s&at=7&wait=0.3" % sid)
        self.assertEqual((rx.status_code, rx.data), (200, b""))
        self.assertGreater(time.monotonic() - t0, 0.25)
        self.assertEqual(self.get("/api/link/rx?s=wrong&at=0").status_code, 410)
        self.post("/api/link/close?s=" + sid)
        self.assertEqual(self.get("/api/link/rx?s=%s&at=0" % sid).status_code, 410)
        self.assertEqual(self.post("/api/link/tx?s=" + sid, data=b"x").status_code, 410)
        self.assertEqual(self.bridge["calls"], ["stop", "start"])

    def test_link_idle(self):
        radio_panel.LINK_IDLE_S = 0.5
        sid = self.post("/api/link/open").get_json()["session"]
        for _ in range(60):
            if radio_panel.link.session is None and len(self.bridge["calls"]) == 2:
                break
            time.sleep(0.1)
        self.assertIsNone(radio_panel.link.session)
        self.assertEqual(self.get("/api/link/rx?s=%s&at=0" % sid).status_code, 410)
        self.assertEqual(self.bridge["calls"], ["stop", "start"])

    def test_editor_page(self):
        r = self.get("/editor/codeplug/")
        self.assertEqual(r.status_code, 404)
        self.assertIn(b"No Codeplug Editor on the Pi yet", r.data)
        self.make_build()
        r = self.get("/editor/codeplug/")
        self.assertEqual(r.status_code, 200)
        html = r.data.decode()
        self.assertLess(html.index('<script src="/pi-link.js"></script>'), html.index("</head>"))
        self.assertEqual(self.get("/editor/").status_code, 302)
        self.assertEqual(self.get("/editor/static/js/app.js").data, b"export const x = 1;")
        r = self.get("/editor/index.html")
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/"))
        self.assertEqual(self.get("/editor/static/js/none.js").status_code, 404)
        self.assertEqual(self.get("/editor/..%2f..%2frelease.json").status_code, 404)
        js = self.get("/pi-link.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn(b"RFOUNDRY_HOST_LINK", js.data)

    def test_nzart(self):
        j = self.get("/api/nzart").get_json()
        self.assertEqual(j["maps"], [])
        self.assertNotIn("ok", j)           # the panel's api() takes "ok": false for a failure
        os.makedirs(nzart_store.FILES)
        with open(os.path.join(nzart_store.FILES, "VHF-NI-scaled.png"), "wb") as f:
            f.write(b"\x89PNG")
        with open(nzart_store.INDEX, "w") as f:
            json.dump({"ok": True, "maps": [{"title": "North Island VHF Repeaters", "file": "VHF-NI-scaled.png"}],
                       "plans": []}, f)
        j = self.get("/api/nzart").get_json()
        self.assertEqual(j["maps"][0]["title"], "North Island VHF Repeaters")
        self.assertTrue(j["fetch_ok"])
        self.assertEqual(self.get("/nzart/VHF-NI-scaled.png").data, b"\x89PNG")
        self.assertEqual(self.get("/nzart/index.json").status_code, 404)

    def test_firmware_file(self):
        tag = self.make_build()
        b = fw_store.get(tag)
        r = self.get("/firmware/%s/%s" % (tag, b["file"]))
        self.assertEqual(r.data, b"\x01\x02" * 100)
        self.assertEqual(self.get("/firmware/%s/release.json" % tag).status_code, 404)


if __name__ == "__main__":
    unittest.main()


class TestSeveralRadios(PanelCase):
    """Several radios, a cable each: found (who is on which), the newest build installed on the ticked ones at once
    (each backed up first, the one that stops said apart), the contour map loaded on them, a DMR ID database that needs
    its room refused until asked, the radios changed since the look refused"""

    def setUp(self):
        super().setUp()
        self.cables = FakeCables()
        radio_panel.tool = self.cables.tool
        self.saved_ports = radio_panel.radio_link.find_ports
        radio_panel.radio_link.find_ports = self.cables.ports
        radio_panel.radio_link.find_port = lambda: self.cables.ports()[0]["device"]
        radio_panel._radios.update(time=None, radios=[])

    def tearDown(self):
        radio_panel.radio_link.find_ports = self.saved_ports
        radio_panel._radios.update(time=None, radios=[])
        super().tearDown()

    def find(self):
        self.assertEqual(self.post("/api/firmware/radios", {"op": "find"}).status_code, 200)
        j = self.finish()
        self.assertIsNone(j["error"], j)
        return j, self.get("/api/firmware").get_json()["radios"]["radios"]

    def test_find(self):
        j, radios = self.find()
        self.assertEqual([r["name"] for r in radios], ["ALPHA", "BRAVO", None])
        self.assertEqual([r["ok"] for r in radios], [True, True, False])
        self.assertIn("Nothing answers", radios[2]["why"])
        self.assertEqual((radios[0]["dmr_id"], radios[0]["label"], radios[0]["uid"]), (5300001, "USB 1-1.2", "aaaa0001"))
        self.assertEqual(len(j["parts"]), 3)
        self.assertIn("3 cable(s): 2 radio(s) ready", j["result"]["note"])
        self.assertEqual(self.bridge["calls"], ["stop", "start"])          # the cables lent, then given back

    def tick(self, radios, *names):
        return [{"port": r["port"], "uid": r["uid"]} for r in radios if r["name"] in names]

    def test_install_several(self):
        self.make_build()
        _, radios = self.find()
        r = self.post("/api/firmware/radios", {"op": "install", "tag": "tnb-20261217-c0ffee0",
                                               "radios": self.tick(radios, "ALPHA", "BRAVO")})
        self.assertEqual(r.status_code, 200, r.get_json())
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(j["title"], "Installing tnb-20261217-c0ffee0 on 2 radios")
        self.assertEqual([p["name"] for p in j["parts"]], ["ALPHA", "BRAVO"])
        self.assertTrue(all(p["done"] and p["result"]["tag"] == "tnb-20261217-c0ffee0" for p in j["parts"]))
        self.assertEqual(self.cables.busy, 2)                               # at once
        for port in ("/dev/ttyUSB0", "/dev/ttyUSB1"):                      # each backed up first, then written
            cmds = [c[1] for c in self.cables.calls if c[0] == port]
            self.assertEqual(cmds[-3:], ["probe", "backup", "update"], cmds)
        self.assertEqual({u: len(codeplug_store.backups(u)) for u in ("aaaa0001", "bbbb0002")},
                         {"aaaa0001": 1, "bbbb0002": 1})
        self.assertNotIn("/dev/ttyUSB2", [c[0] for c in self.cables.calls if c[1] in ("backup", "update")])
        self.assertEqual(fw_store.state()["installed"]["tag"], "tnb-20261217-c0ffee0")
        listed = self.get("/api/firmware").get_json()["radios"]["radios"]
        self.assertEqual([x["tag"] for x in listed[:2]], ["tnb-20261217-c0ffee0"] * 2)

    def test_install_one_stops(self):
        self.make_build()
        _, radios = self.find()
        self.cables.fail_update.add("/dev/ttyUSB1")
        self.post("/api/firmware/radios", {"op": "install", "tag": "tnb-20261217-c0ffee0",
                                           "radios": self.tick(radios, "ALPHA", "BRAVO")})
        j = self.finish()
        self.assertIn("1 of 2 radio(s) didn't", j["error"])
        alpha, bravo = j["parts"]
        self.assertIsNone(alpha["error"])
        self.assertIn("stopped answering", bravo["error"])
        self.assertEqual(fw_store.state()["installed"]["tag"], "tnb-20261217-c0ffee0")   # ALPHA has it

    def test_another_radio_on_the_cable(self):
        self.make_build()
        _, radios = self.find()
        self.cables.radios["/dev/ttyUSB0"]["uid"] = "dddd0004"               # swapped since the look
        self.post("/api/firmware/radios", {"op": "install", "tag": "tnb-20261217-c0ffee0",
                                           "radios": self.tick(radios, "ALPHA")})
        j = self.finish()
        self.assertIn("Another radio is on this cable", j["parts"][0]["error"])
        self.assertNotIn("update", [c[1] for c in self.cables.calls])

    def test_refused(self):
        self.make_build()
        _, radios = self.find()
        for body in ({"op": "install", "tag": "tnb-20261217-c0ffee0", "radios": []},
                     {"op": "install", "tag": "nonesuch", "radios": self.tick(radios, "ALPHA")},
                     {"op": "install", "tag": "tnb-20261217-c0ffee0",
                      "radios": [{"port": "/dev/ttyUSB2", "uid": "cccc0003"}]},         # nothing answered there
                     {"op": "install", "tag": "tnb-20261217-c0ffee0",
                      "radios": [{"port": "/dev/ttyUSB0", "uid": "bbbb0002"}]},         # not who was there
                     {"op": "nonesuch"}):
            with self.subTest(body=body):
                r = self.post("/api/firmware/radios", body)
                self.assertEqual(r.status_code, 400, r.get_json())
        r = self.c.post("/api/firmware/radios", json={"op": "find"}, base_url="http://localhost")
        self.assertEqual(r.status_code, 403)                               # a page from anywhere else

    def test_map_several(self):
        _, radios = self.find()
        self.cables.db_big.add("/dev/ttyUSB1")
        self.post("/api/firmware/radios", {"op": "map", "radios": self.tick(radios, "ALPHA", "BRAVO")})
        j = self.finish()
        self.assertEqual(j["kind"], "topo")
        self.assertEqual(j["code"], "database")                            # BRAVO's database needs the room
        alpha, bravo = j["parts"]
        self.assertIn("Loaded: 1576 block(s)", alpha["result"]["note"])
        self.assertEqual(bravo["code"], "database")
        self.assertEqual({c[2] for c in self.cables.calls if c[1] == "topo"}, {radio_panel.TOPO_TIMEOUT_S})
        listed = self.get("/api/firmware").get_json()["radios"]["radios"]
        self.assertEqual([x["map"] for x in listed[:2]], ["loaded", None])
        self.post("/api/firmware/radios", {"op": "map", "anyway": True, "radios": self.tick(radios, "BRAVO")})
        j = self.finish()
        self.assertIsNone(j["error"], j)
        self.assertEqual(j["result"]["note"], "It holds the contour map.")
        self.assertTrue(self.cables.calls[-1][3])                          # --anyway
        self.assertEqual(self.get("/api/firmware").get_json()["radios"]["radios"][1]["map"], "loaded")

