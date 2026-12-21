#!/usr/bin/env python3
# test_fw_store.py - the firmware builds on the Pi (pi/fw_store.py) against a stand-in for GitHub on localhost: a new
# build fetched, checked and unpacked; nothing new (304, the ETag); the newest five kept and the radio's; a damaged
# file, a manifest that doesn't match, an archive reaching outside its folder all refused with nothing kept; no
# internet is an error to show, not an exception.
#
#   python3 -m unittest discover -s tests

import hashlib
import http.server
import io
import json
import os
import sys
import tarfile
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import fw_store  # noqa: E402


def tgz(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def make_release(tag, git, when, image=None, tamper=None, evil=False):
    """(GitHub's release JSON without URLs, {asset name: bytes})"""
    image = image or (b"\x00\x10\x00\x20" + git.encode() * 100)
    sha7 = git[:7]
    bin_name = "tramper-nav-basic-dm32-%s.bin" % sha7
    manifest = {"format": "rfoundry-release/1", "board": "dm32", "version": tag, "git": git[:8], "git_full": git,
                "image": {"file": bin_name, "size": len(image), "sha256": hashlib.sha256(image).hexdigest()},
                "ranges": [{"addr": "0x0300C000", "size": len(image)}], "codec": {"included": False},
                "tramper": {"tag": tag, "subject": "Build " + tag, "committed": when}}
    tools = {"LICENSE": b"MIT", "AUTHORS": b"The RadioFoundry Authors", "tools/cps_fast.py": b"# cps_fast\n",
             "stub/stubtool.py": b"# stubtool\n"}
    if evil:
        tools["../escape.py"] = b"bad"
    assets = {bin_name: image, bin_name[:-4] + ".json": json.dumps(manifest).encode(),
              "pi-tools-%s.tar.gz" % sha7: tgz(tools),
              "codeplug-editor-%s.tar.gz" % sha7: tgz({"codeplug/index.html": b"<html><head></head></html>",
                                                       "static/js/editor/app.js": b"//"})}
    sums = "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), n) for n, d in sorted(assets.items()))
    assets["SHA256SUMS"] = sums.encode()
    if tamper:
        assets[tamper(assets)] = b"tampered"
    rel = {"tag_name": tag, "name": "Tramper Nav Basic " + tag, "draft": False, "prerelease": False,
           "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)), "published_at": "2026-12-01T00:00:00Z",
           "html_url": "https://example/" + tag}
    return rel, assets


class FakeGitHub:
    def __init__(self):
        self.releases = []          # [(rel, assets)]
        self.requests = []
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.requests.append(self.path)
                if self.path.startswith("/repos/me/fw/releases"):
                    body = json.dumps(fake.listing()).encode()
                    etag = '"%s"' % hashlib.sha1(body).hexdigest()
                    if self.headers.get("If-None-Match") == etag:
                        self.send_response(304)
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("ETag", etag)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                parts = self.path.strip("/").split("/")
                if len(parts) == 3 and parts[0] == "dl":
                    for rel, assets in fake.releases:
                        if rel["tag_name"] == parts[1] and parts[2] in assets:
                            self.send_response(200)
                            self.end_headers()
                            self.wfile.write(assets[parts[2]])
                            return
                self.send_response(404)
                self.end_headers()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def listing(self):
        out = []
        for rel, assets in self.releases:
            r = dict(rel)
            r["assets"] = [{"name": n, "browser_download_url": "%s/dl/%s/%s" % (self.url, rel["tag_name"], n)}
                           for n in assets]
            out.append(r)
        return out[::-1]

    def stop(self):
        self.server.shutdown()


class TestFwStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        fw_store.ROOT = os.path.join(self.tmp.name, "firmware")
        fw_store.RELEASES = os.path.join(fw_store.ROOT, "releases")
        fw_store.STATE = os.path.join(fw_store.ROOT, "state.json")
        fw_store.BRIDGE_STATUS = os.path.join(self.tmp.name, "status.json")
        self.gh = FakeGitHub()
        fw_store.API, fw_store.REPO = self.gh.url, "me/fw"
        self.lines = []

    def tearDown(self):
        self.gh.stop()
        self.tmp.cleanup()

    def log(self, *a):
        self.lines.append(" ".join(str(x) for x in a))

    def add(self, n, **kw):
        git = ("%07x" % (0xa000000 + n)) + "1" + "0" * 32
        self.gh.releases.append(make_release("tnb-202612%02d-%s" % (n, git[:7]), git, 1765000000 + n * 1000, **kw))
        return self.gh.releases[-1][0]["tag_name"], git

    def test_fetch_check_unpack(self):
        tag, git = self.add(1)
        r = fw_store.fetch(log=self.log)
        self.assertEqual(r, {"new": tag, "latest": tag, "error": None})
        got = fw_store.get(tag)
        self.assertEqual(got["git"], git[:8])
        self.assertEqual(got["subject"], "Build " + tag)
        image, manifest = fw_store.image_paths(got)
        self.assertTrue(os.path.isfile(image) and os.path.isfile(manifest))
        self.assertTrue(fw_store.tools_dir().endswith(os.path.join(tag, "tools")))
        self.assertTrue(os.path.isfile(os.path.join(fw_store.tools_dir(), "LICENSE")))
        self.assertTrue(os.path.isfile(os.path.join(fw_store.editor_dir(), "codeplug", "index.html")))
        self.assertEqual(fw_store.by_git(git[:8])["tag"], tag)
        # nothing new: GitHub answers 304 to the ETag, nothing is downloaded
        before = len(self.gh.requests)
        r = fw_store.fetch(log=self.log)
        self.assertEqual(r["new"], None)
        self.assertEqual(len(self.gh.requests) - before, 1)
        self.assertTrue(fw_store.state()["ok"])

    def test_keep_five_and_the_radios(self):
        tags = []
        for n in range(1, 9):
            tags.append(self.add(n)[0])
            fw_store.fetch(log=self.log)
            if n == 2:          # the radio runs build 2: kept whatever comes after
                with open(fw_store.BRIDGE_STATUS, "w") as f:
                    json.dump({"gps": {"radio": {"firmware": fw_store.get(tags[1])["git"]}}}, f)
        kept = [r["tag"] for r in fw_store.releases()]
        self.assertEqual(kept, tags[::-1][:5] + [tags[1]])
        self.assertEqual(fw_store.radio_git(), fw_store.get(tags[1])["git"])

    def test_damaged_file_refused(self):
        tag, _ = self.add(1, tamper=lambda a: next(n for n in a if n.endswith(".bin")))
        r = fw_store.fetch(log=self.log)
        self.assertIn("doesn't match SHA256SUMS", r["error"])
        self.assertEqual(fw_store.releases(), [])
        self.assertFalse(fw_store.state()["ok"])
        self.assertEqual([n for n in os.listdir(fw_store.ROOT) if n.startswith(".incoming")], [])

    def test_manifest_must_match(self):
        # an image whose manifest names other bytes: SHA256SUMS agrees (the workflow made both), the manifest doesn't
        rel, assets = make_release("tnb-20261201-bad0000", "bad00001" + "0" * 32, 1765000000)
        name = next(n for n in assets if n.endswith(".bin"))
        assets[name] = b"other bytes"
        assets["SHA256SUMS"] = "".join("%s  %s\n" % (hashlib.sha256(d).hexdigest(), n) for n, d in sorted(
            assets.items()) if n != "SHA256SUMS").encode()
        self.gh.releases.append((rel, assets))
        r = fw_store.fetch(log=self.log)
        self.assertEqual(r["error"], "the image doesn't match its manifest")
        self.assertEqual(fw_store.releases(), [])

    def test_archive_outside_refused(self):
        self.add(1, evil=True)
        r = fw_store.fetch(log=self.log)
        self.assertIn("refused", r["error"])
        self.assertFalse(os.path.exists(os.path.join(fw_store.ROOT, "releases", "escape.py")))
        self.assertEqual(fw_store.releases(), [])

    def test_no_internet(self):
        self.gh.stop()
        fw_store.API = "http://127.0.0.1:9"     # nothing listens there
        r = fw_store.fetch(log=self.log)
        self.assertTrue(r["error"].startswith("No internet"), r["error"])
        self.assertFalse(fw_store.state()["ok"])
        self.gh = FakeGitHub()                  # for tearDown

    def test_other_releases_ignored(self):
        rel, assets = make_release("v26.12", "c0ffee00" + "0" * 32, 1765000000)
        self.gh.releases.append((rel, assets))
        r = fw_store.fetch(log=self.log)
        self.assertEqual(r, {"new": None, "latest": None, "error": None})


if __name__ == "__main__":
    unittest.main()
