#!/usr/bin/env python3
# test_pi_update.py - Kerchunk updating itself (pi/pi_update.py) without GitHub: the newest version as GitHub's answer
# gives it and GitHub's refusals said plainly; a download unpacked only when it is plain files under one folder with
# pi/install.sh and the version asked for; install.sh's options from install.json (its name kept, --desktop on the shack
# Pi) or, without one, from the Pi itself; the update run end to end against a stand-in install.sh, its status, log
# and version, and how it fails. And the panel's side (tramper_pi.py): what More > The Pi > Updates reads, an update
# started as a unit of its own and what is refused, a running one whose unit has gone.
#
#   python3 -m unittest discover -s tests

import io
import json
import os
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TRAMPER_PI_DATA", TMP.name)
os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import pi_update   # noqa: E402

SHA = "42c150f0123456789abcdef0123456789abcdef0"
COMMIT = {"sha": SHA, "commit": {"message": "Rangefinder: the HELIX 1500's rangings to the radio\n\nMore words.",
                                 "committer": {"date": "2026-12-21T07:20:00Z"}}}


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def archive(files, sha=SHA, top=None, extra=None):
    """A GitHub archive: its files under one folder, the commit in the pax header as git archive puts it"""
    top = top or "kerchunk-" + sha
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": sha}) as t:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(top + "/" + name)
            ti.size, ti.mode = len(data), 0o755 if name.endswith(".sh") else 0o644
            t.addfile(ti, io.BytesIO(data))
        for ti in extra or []:
            t.addfile(ti, io.BytesIO(b"x" * ti.size) if ti.isfile() else None)
    return buf.getvalue()


class TestGitHub(unittest.TestCase):
    def test_newest(self):
        with mock.patch("urllib.request.urlopen", return_value=Answer(json.dumps(COMMIT).encode())) as u:
            v = pi_update.newest()
        self.assertEqual(v, {"sha": SHA, "date": "2026-12-21T07:20:00Z",
                             "subject": "Rangefinder: the HELIX 1500's rangings to the radio"})
        self.assertTrue(u.call_args[0][0].full_url.endswith("/repos/cheeseoverdose/kerchunk/commits/main"))
        with mock.patch("urllib.request.urlopen", return_value=Answer(b"<html>")):
            self.assertRaises(pi_update.UpdateError, pi_update.newest)

    def test_refused(self):
        for e, said in ((urllib.error.URLError("Temporary failure in name resolution"), "Can't reach GitHub"),
                        (urllib.error.HTTPError("u", 404, "Not Found", {}, None), "no such version"),
                        (urllib.error.HTTPError("u", 403, "rate limited", {}, None), "try later (HTTP 403)"),
                        (urllib.error.HTTPError("u", 502, "Bad Gateway", {}, None), "HTTP 502")):
            with mock.patch("urllib.request.urlopen", side_effect=e):
                with self.assertRaises(pi_update.UpdateError) as c:
                    pi_update.newest("abc1234")
                self.assertIn(said, str(c.exception))


class TestUnpack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = os.path.join(self.tmp.name, "src")

    def test_unpacked(self):
        os.makedirs(os.path.join(self.dest, "old"))             # what an earlier one left: gone
        top = pi_update.unpack(archive({"pi/install.sh": "echo hi\n", "README.md": "# Kerchunk\n"}), self.dest, SHA)
        self.assertEqual(top, os.path.join(self.dest, "kerchunk-" + SHA))
        self.assertTrue(os.path.isfile(os.path.join(top, "pi", "install.sh")))
        self.assertTrue(os.access(os.path.join(top, "pi", "install.sh"), os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(self.dest, "old")))
        self.assertTrue(pi_update.unpack(archive({"pi/install.sh": ""}), self.dest, SHA[:7]))  # a short sha will do

    def test_refused(self):
        def refused(data, sha=SHA):
            with self.assertRaises(pi_update.UpdateError) as c:
                pi_update.unpack(data, self.dest, sha)
            return str(c.exception)
        self.assertIn("not 0000000", refused(archive({"pi/install.sh": ""}), "0000000"))   # not the one asked for
        bad = tarfile.TarInfo("kerchunk-x/../../etc/passwd")
        bad.size = 1
        self.assertIn("refused", refused(archive({"pi/install.sh": ""}, extra=[bad])))
        link = tarfile.TarInfo("kerchunk-%s/pi/link" % SHA)
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
        self.assertIn("refused", refused(archive({"pi/install.sh": ""}, extra=[link])))
        other = tarfile.TarInfo("another/file")
        other.size = 1
        self.assertIn("isn't Kerchunk", refused(archive({"pi/install.sh": ""}, extra=[other])))
        self.assertIn("no pi/install.sh", refused(archive({"README.md": ""})))
        self.assertIn("didn't unpack", refused(b"not a tar file"))


class TestOptions(unittest.TestCase):
    def test_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            how = os.path.join(tmp, "install.json")
            lightdm = os.path.join(tmp, "lightdm")
            # Recorded by install.sh: the kit, the shack Pi
            with open(how, "w") as f:
                json.dump({"name": "tramper", "desktop": False, "readonly": True}, f)
            self.assertEqual(pi_update.options(how, "x", lightdm), ["--name", "tramper"])     # never --readonly
            with open(how, "w") as f:
                json.dump({"name": "shack", "desktop": True, "readonly": False}, f)
            self.assertEqual(pi_update.options(how, "x", lightdm), ["--name", "shack", "--desktop"])
            # Installed before install.json: the Pi's own name, and a desktop by its having one
            os.remove(how)
            self.assertEqual(pi_update.options(how, "tramper", lightdm), ["--name", "tramper"])
            open(lightdm, "w").close()
            self.assertEqual(pi_update.options(how, "shack", lightdm), ["--name", "shack", "--desktop"])
            # Who ran it by hand, as sudo says it to install.sh (the shack Pi's Pi Connect is theirs)
            self.assertEqual(pi_update.user_env(how), {})
            for who, want in (("pete", {"SUDO_USER": "pete"}), ("root", {}), ("", {}), ("a b;rm", {})):
                with open(how, "w") as f:
                    json.dump({"name": "shack", "desktop": True, "user": who}, f)
                self.assertEqual(pi_update.user_env(how), want, who)


class TestUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = os.path.join(self.tmp.name, "update")
        self.version = os.path.join(self.tmp.name, "version.json")
        for p in (mock.patch.object(pi_update, "read_only", return_value=False),
                  mock.patch.object(pi_update, "newest", return_value={
                      "sha": SHA, "date": "2026-12-21T07:20:00Z", "subject": "Rangefinder"}),
                  mock.patch.object(pi_update, "options", return_value=["--name", "tramper"]),
                  mock.patch.object(pi_update, "log", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, script):
        with mock.patch.object(pi_update, "download", return_value=archive({"pi/install.sh": script})):
            return pi_update.update(SHA[:7], self.folder, self.version)

    def test_installed(self):
        ok = self.run_with('echo "== installing with $* as $KERCHUNK_SHA in $(basename "$(pwd)")"\n')
        self.assertTrue(ok)
        st = pi_update.status(self.folder)
        self.assertEqual((st["state"], st["sha"], st["subject"], st["error"]), ("done", SHA, "Rangefinder", None))
        self.assertTrue(st["finished"] >= st["started"])
        self.assertEqual(pi_update.log_tail(folder=self.folder),
                         ["Kerchunk 42c150f: Rangefinder", "== installing with --name tramper as %s in pi" % SHA])
        v = pi_update.installed(self.version)
        self.assertEqual((v["sha"], v["subject"]), (SHA, "Rangefinder"))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "src")))     # unpacked only while it installs

    def test_failed(self):
        self.assertFalse(self.run_with('echo "== Packages"\necho "E: Unable to locate package nope"\nexit 100\n'))
        st = pi_update.status(self.folder)
        self.assertEqual(st["state"], "failed")
        self.assertEqual(st["error"], "The install stopped (100): E: Unable to locate package nope")
        self.assertIsNone(pi_update.installed(self.version))
        # GitHub away: said, nothing installed
        with mock.patch.object(pi_update, "newest", side_effect=pi_update.UpdateError("Can't reach GitHub: x")):
            self.assertFalse(pi_update.update(None, self.folder, self.version))
        self.assertEqual(pi_update.status(self.folder)["error"], "Can't reach GitHub: x")
        # A read-only card: not even tried
        with mock.patch.object(pi_update, "read_only", return_value=True), \
                mock.patch.object(pi_update, "download") as d:
            self.assertFalse(pi_update.update(None, self.folder, self.version))
            d.assert_not_called()
        self.assertIn("read-only", pi_update.status(self.folder)["error"])


class TestReadOnly(unittest.TestCase):
    def test_read_only(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("/dev/mmcblk0p2 /media/root-ro ext4 ro 0 0\noverlay / overlay rw 0 0\n")
        self.addCleanup(os.remove, f.name)
        self.assertTrue(pi_update.read_only(f.name))
        with open(f.name, "w") as g:
            g.write("/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n")
        self.assertFalse(pi_update.read_only(f.name))


class TestPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tramper_pi
        cls.tp = tramper_pi
        cls.c = tramper_pi.app.test_client()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        upd = os.path.join(self.tmp.name, "update")
        self.version = os.path.join(self.tmp.name, "version.json")
        self.ran = []
        self.answers = {}

        def run(*cmd, timeout=10):
            self.ran.append(cmd)
            return self.answers.get(cmd[0], (0, "active" if cmd[0] == "systemctl" else ""))
        for p in (mock.patch.object(pi_update, "UPDATE_DIR", upd), mock.patch.object(pi_update, "VERSION", self.version),
                  mock.patch.object(pi_update, "newest", return_value={
                      "sha": SHA, "date": "2026-12-21T07:20:00Z", "subject": "Rangefinder"}),
                  mock.patch.object(self.tp, "run", run), mock.patch.object(self.tp, "card_read_only", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.tp._newest.update(at=None, v=None, error=None)

    def get(self):
        return self.c.get("/api/system/update", base_url="http://localhost").get_json()

    def post(self, body=None, headers=True):
        return self.c.post("/api/system/update", json=body or {}, base_url="http://localhost",
                           headers={"X-Tramper": "1"} if headers else {})

    def test_state(self):
        j = self.get()
        self.assertIsNone(j["installed"])                       # installed by hand: not known
        self.assertEqual((j["newest"]["sha"], j["newest_error"], j["read_only"]), (SHA, None, False))
        self.assertFalse(j["run"]["running"])
        with open(self.version, "w") as f:
            json.dump({"sha": SHA, "date": "2026-12-21T07:20:00Z", "subject": "Rangefinder"}, f)
        self.assertEqual(self.get()["installed"]["sha"], SHA)
        # GitHub away: why, and asked again only after a while (or when asked to)
        with mock.patch.object(pi_update, "newest", side_effect=pi_update.UpdateError("Can't reach GitHub: x")) as n:
            self.assertEqual(self.get()["newest"]["sha"], SHA)  # the answer from before, for 10 minutes
            n.assert_not_called()
            j = self.c.get("/api/system/update?check=1", base_url="http://localhost").get_json()
            self.assertEqual(j["newest_error"], "Can't reach GitHub: x")

    def test_start(self):
        self.assertEqual(self.post({"sha": SHA}, headers=False).status_code, 403)
        self.assertEqual(self.post({"sha": "not-hex"}).status_code, 400)
        r = self.post({"sha": SHA})
        self.assertEqual(r.status_code, 200, r.get_json())
        cmd = [c for c in self.ran if c[0] == "systemd-run"][-1]
        self.assertEqual(cmd[1:4], ("--unit=tramper-update", "--collect", "--quiet"))
        self.assertTrue(cmd[5].endswith("pi_update.py"))
        self.assertEqual(cmd[-2:], ("--sha", SHA))
        st = self.get()["run"]
        self.assertEqual((st["state"], st["running"], st["sha"]), ("starting", True, SHA))
        self.assertEqual(self.post({"sha": SHA}).get_json()["error"], "An update is running already")
        # Its unit gone with it still said running: failed, with the log's end
        pi_update.set_status(state="installing", updated=0)
        os.makedirs(pi_update.UPDATE_DIR, exist_ok=True)
        with open(os.path.join(pi_update.UPDATE_DIR, "log.txt"), "w") as f:
            f.write("== Packages\n")
        with open(os.path.join(pi_update.UPDATE_DIR, "status.json")) as f:
            stale = json.load(f)
        stale["updated"] = time.time() - 60
        with open(os.path.join(pi_update.UPDATE_DIR, "status.json"), "w") as f:
            json.dump(stale, f)
        self.answers["systemctl"] = (3, "inactive")
        st = self.get()["run"]
        self.assertEqual((st["state"], st["running"], st["log"]), ("failed", False, ["== Packages"]))
        self.assertIn("stopped before it finished", st["error"])

    def test_refused(self):
        with mock.patch.object(self.tp, "card_read_only", return_value=True):
            self.assertIn("read-only", self.post().get_json()["error"])
        self.answers["systemd-run"] = (1, "Failed to start transient service unit: Unit tramper-update.service exists")
        r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertIn("didn't start", r.get_json()["error"])
        st = self.get()["run"]
        self.assertEqual((st["state"], st["running"]), ("failed", False))
        self.assertTrue([c for c in self.ran if c[0] == "systemd-run"][-1][-1].endswith("pi_update.py"))  # the newest


if __name__ == "__main__":
    unittest.main()
