#!/usr/bin/env python3
# test_sea3d_store.py - the 3D sea floor's map on the Pi (pi/sea3d_store.py), fetched from a stand-in for GitHub: all of
# it, checked to the byte, and only what is on the list; nothing kept of a download that is damaged, cut short or short
# of a file, or without the internet or the room, and the map before it shown until then; one fetch at a time; what the
# page is told. And the panel's side (tropo_pi.py): the page and its parts, the map's files, kept by the browser for
# good, and Get it now.
#
#   python3 -m unittest tests.test_sea3d_store

import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
os.environ.setdefault("TROPO_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import sea3d_store as store  # noqa: E402

FILES = {"about.json": b'{"title": "An island", "place": "A bay"}', "names.json": b"[]", "tiles.json": b"[[5,0,0,-9,9]]",
         "t/5_0_0.png": b"\x89PNG the whole of it", "t/0_12_3.png": os.urandom(70000), "t/2_-3_-1.png": b"\x89PNG west of it"}


def archive(files, commit, folder="an-island", extra=()):
    """What GitHub sends for a commit: its files under one folder of its own"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in [("README.md", b"The maps")] + [(folder + "/" + n, d) for n, d in files.items()]:
            ti = tarfile.TarInfo("tropo-pi-%s/%s" % (commit, name))
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
        for ti, data in extra:
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


class GitHub:
    """/owner/repo/commit -> an archive; slow: seconds it holds back the end of one. /one/owner/repo/commit/folder/file -> that
    file, unless alone is False (then it has to come out of the archive)"""
    def __init__(self):
        self.has, self.asked, self.cut, self.slow, self.files, self.alone = {}, [], None, 0, {}, True
        hub = self

        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                hub.asked.append(self.path)
                if self.path.startswith("/one/"):
                    commit, folder, name = self.path.split("/", 6)[4:]
                    data = hub.files.get(commit, {}).get(name) if hub.alone and folder == "an-island" else None
                    self.send_response(404 if data is None else 200)
                    self.end_headers()
                    self.wfile.write(data or b"404: Not Found")
                    return
                data = hub.has.get(self.path.rsplit("/", 1)[-1])
                if data is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.end_headers()              # (no length, as GitHub sends them)
                cut = len(data) if hub.cut is None else hub.cut
                try:
                    self.wfile.write(data[:cut - 20])
                    time.sleep(hub.slow)
                    self.wfile.write(data[cut - 20:cut])
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/%%s/%%s" % self.srv.server_port
        self.one = "http://127.0.0.1:%d/one/%%s/%%s/%%s/%%s" % self.srv.server_port

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hub = GitHub()
        self.addCleanup(self.hub.close)
        self.root, self.list = os.path.join(self.tmp.name, "3d"), os.path.join(self.tmp.name, "sea3d.json")
        for k, v in (("ROOT", self.root), ("MANIFEST", self.list), ("TARBALL", self.hub.url), ("ONE", self.hub.one), ("KEEP_FREE", 0)):
            p = mock.patch.object(store, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.said = []

    def map(self, files, commit="a" * 40):
        """An update of the Pi that wants this map, which GitHub has -> its version"""
        folder = os.path.join(self.tmp.name, "made", "an-island")
        shutil.rmtree(folder, ignore_errors=True)
        for n, data in files.items():
            path = os.path.join(folder, *n.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        m = store.manifest(folder, commit, "someone/tropo-pi")
        with open(self.list, "w", encoding="utf-8") as f:
            json.dump(m, f)
        self.hub.has[commit], self.hub.files[commit] = archive(files, commit), dict(files)
        return store.version(m["files"])

    def fetch(self):
        return store.fetch(log=lambda *a: self.said.append(" ".join(map(str, a))))

    def here(self):
        """What is on the Pi, less its own notes"""
        return sorted(d for d in os.listdir(self.root) if d not in (".lock", "state.json")) \
            if os.path.isdir(self.root) else []


class TestFetch(Case):
    def test_all_of_it(self):
        self.assertEqual(store.view()["map"], None)     # no list yet: an older version of the Pi
        self.assertEqual(self.fetch(), {"new": None, "error": None})
        v = self.map(FILES)
        w = store.view()
        self.assertEqual((w["map"], w["size"], w["newer"], w["fetch"]["running"]),
                         (None, sum(map(len, FILES.values())), True, False))
        self.assertEqual(self.fetch(), {"new": v, "error": None})
        self.assertEqual(self.hub.asked, ["/someone/tropo-pi/" + "a" * 40])
        self.assertEqual(self.here(), [v])
        for n, data in FILES.items():
            with open(store.file_path(v, n), "rb") as f:
                self.assertEqual(f.read(), data)
        w = store.view()
        self.assertEqual(w["map"], {"v": v, "title": "An island", "place": "A bay", "bytes": sum(map(len, FILES.values()))})
        self.assertFalse(w["newer"])
        self.assertEqual((w["fetch"]["error"], w["fetch"]["done"]), (None, w["size"]))
        self.fetch()                                    # it's here: GitHub isn't asked again
        self.assertEqual(len(self.hub.asked), 1)

    def test_only_what_is_on_the_list(self):
        v = self.map(FILES)
        link = tarfile.TarInfo("tropo-pi-x/an-island/t/5_0_0.png")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        more = [(link, b"")]
        for name in ("an-island/evil.sh", "an-island/../../out.png", "an-island/t/9_9_9.png", "other/names.json"):
            ti = tarfile.TarInfo("tropo-pi-x/" + name)
            ti.size = 1
            more.append((ti, b"x"))
        # (the strangers come first: the rest of a download isn't read once all that is wanted is here)
        more += [(self.info("tropo-pi-x/an-island/" + n, d), d) for n, d in FILES.items()]
        self.hub.has["a" * 40] = archive({}, "x", extra=more)
        self.assertEqual(self.fetch()["new"], v)
        got = sorted(os.path.relpath(os.path.join(d, n), os.path.join(self.root, v)) for d, _, names in
                     os.walk(os.path.join(self.root, v)) for n in names)
        self.assertEqual(got, sorted(list(FILES) + ["map.json"]))
        self.assertFalse(os.path.islink(store.file_path(v, "t/5_0_0.png")))
        for n in ("map.json", "evil.sh", "../state.json", "t/../names.json", "", "t/5_0_1.png"):
            self.assertIsNone(store.file_path(v, n), n)
        for x in ("0" * 12, "..", "", None, v + "/"):
            self.assertIsNone(store.file_path(x, "names.json"), x)

    @staticmethod
    def info(name, data):
        ti = tarfile.TarInfo(name)
        ti.size = len(data)
        return ti

    def refused(self, words, keeps=()):
        r = self.fetch()
        self.assertIsNone(r["new"])
        self.assertIn(words, r["error"])
        self.assertEqual(self.here(), list(keeps))
        self.assertIn(words, store.view()["fetch"]["error"])
        self.assertFalse(store.view()["fetch"]["running"])

    def test_nothing_kept_of_a_bad_one(self):
        self.map(FILES)
        good = self.hub.has["a" * 40]
        self.hub.has["a" * 40] = archive(dict(FILES, **{"t/5_0_0.png": b"\x89PNG the whole of iT"}), "x")
        self.refused("damaged")
        self.hub.has["a" * 40] = archive(dict(FILES, **{"t/5_0_0.png": b"\x89PNG"}), "x")
        self.refused("damaged")
        self.hub.has["a" * 40] = archive({n: d for n, d in FILES.items() if n != "names.json"}, "x")
        self.refused("1 of the map's files weren't in the download")
        self.hub.has["a" * 40], self.hub.cut = good, len(good) // 2
        self.refused("cut short")
        self.hub.has["a" * 40], self.hub.cut = b"<html>not a tarball</html>" * 9, None
        self.refused("cut short")
        del self.hub.has["a" * 40]
        self.refused("update the Pi")
        self.hub.has["a" * 40] = good
        self.assertIsNotNone(self.fetch()["new"])

    def test_no_internet(self):
        self.map(FILES)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Temporary failure in name resolution")):
            self.refused("No internet (Temporary failure in name resolution)")
            self.assertEqual(store.main(["fetch"]), 0)      # nothing wrong with the Pi: the timer tries again
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            self.refused("No internet (timed out)")

    def test_no_room_or_a_read_only_card(self):
        self.map(FILES)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=1000)):
            self.refused("Not enough room")
        with mock.patch.object(store.pi_update, "read_only", return_value=True):
            self.refused("read-only")
        self.assertEqual(self.hub.asked, [])

    def test_the_old_map_until_the_new_one_is_whole(self):
        old = self.map(FILES)
        self.fetch()
        new = self.map(dict(FILES, **{"t/2_-3_-1.png": b"\x89PNG a rock"}), "b" * 40)
        self.assertNotEqual(old, new)
        w = store.view()
        self.assertEqual((w["map"]["v"], w["newer"]), (old, True))
        self.hub.cut, self.hub.alone = 9000, False
        self.refused("cut short", keeps=[old])
        self.assertEqual(store.current()["v"], old)
        self.hub.cut = None
        self.assertEqual(self.fetch()["new"], new)
        self.assertEqual((store.current()["v"], store.view()["newer"]), (new, False))
        self.assertIsNotNone(store.file_path(old, "names.json"))    # a phone may still be on it
        self.fetch()
        self.assertEqual(self.here(), [new])
        # The same files in another commit are the same map: nothing to fetch
        self.assertEqual(self.map(dict(FILES, **{"t/2_-3_-1.png": b"\x89PNG a rock"}), "c" * 40), new)
        self.assertEqual(self.fetch(), {"new": None, "error": None})

    def test_only_what_is_new_in_a_newer_map(self):
        """What it has in common with the one here is taken from there"""
        self.map(FILES)
        self.fetch()
        for k, (links, alone) in enumerate(((True, True), (False, True), (True, False), (False, False))):
            old, commit = store.current()["v"], "%040x" % (k + 1)
            files = dict(FILES, **{"names.json": b'[["Rock %d"]]' % k, "sources.json": b"[%d]" % k})
            v = self.map(files, commit)
            self.hub.asked, self.hub.alone = [], alone
            with mock.patch("os.link", side_effect=os.link if links else PermissionError("not on Android")):
                self.assertEqual(self.fetch(), {"new": v, "error": None})
            one = "/one/someone/tropo-pi/%s/an-island/" % commit
            self.assertEqual(self.hub.asked, [one + "names.json", one + "sources.json"] if alone else [one + "names.json", "/someone/tropo-pi/" + commit])
            for n, data in files.items():
                with open(store.file_path(v, n), "rb") as f:
                    self.assertEqual(f.read(), data)
            tile = store.file_path(v, "t/0_12_3.png")
            self.assertEqual(os.path.samefile(tile, store.file_path(old, "t/0_12_3.png")), links)
            f = store.view()["fetch"]
            comes = len(files["names.json"]) + len(files["sources.json"])       # (what is said of how far it is, not all of the map)
            self.assertEqual((f["done"], f["total"], f["error"]), (comes, comes, None))
            self.fetch()                                # the one before goes, and nothing of this one with it
            self.assertEqual(self.here(), [v])
            self.assertEqual(os.path.getsize(tile), 70000)
        self.assertTrue(any("2 of its 7 files" in s for s in self.said))

    def test_what_went_bad_on_the_card_is_fetched_again(self):
        old = self.map(FILES)
        self.fetch()
        with open(store.file_path(old, "t/2_-3_-1.png"), "r+b") as f:
            f.write(b"x")
        v = self.map(dict(FILES, **{"names.json": b'[["A rock"]]'}), "b" * 40)
        self.assertEqual(self.fetch()["new"], v)
        with open(store.file_path(v, "t/2_-3_-1.png"), "rb") as f:
            self.assertEqual(f.read(), FILES["t/2_-3_-1.png"])

    def test_a_damaged_file_by_itself_comes_out_of_the_archive(self):
        self.map(FILES)
        self.fetch()
        v = self.map(dict(FILES, **{"names.json": b'[["A rock"]]'}), "b" * 40)
        self.hub.files["b" * 40]["names.json"] = b'[["A rack"]]'
        self.assertEqual(self.fetch()["new"], v)
        self.assertEqual(self.hub.asked[-1], "/someone/tropo-pi/" + "b" * 40)
        with open(store.file_path(v, "names.json"), "rb") as f:
            self.assertEqual(f.read(), b'[["A rock"]]')

    def test_room_for_a_newer_map(self):
        """Where a file can be in two folders at once a newer map needs no more room than what is new in it"""
        old = self.map(FILES)
        self.fetch()
        v = self.map(dict(FILES, **{"names.json": b'[["A rock"]]'}), "b" * 40)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=1000)):
            with mock.patch("os.link", side_effect=PermissionError("not on Android")):
                self.refused("Not enough room", keeps=[old])
            self.assertEqual(self.fetch()["new"], v)

    def test_most_of_it_new(self):
        """Then all that is new comes in one go"""
        self.map(FILES)
        self.fetch()
        v = self.map(dict(FILES, **{"t/0_12_3.png": os.urandom(70000)}), "b" * 40)
        self.assertEqual(self.fetch()["new"], v)
        self.assertEqual(self.hub.asked[1:], ["/someone/tropo-pi/" + "b" * 40])

    def test_one_at_a_time(self):
        v = self.map(FILES)
        self.hub.slow = 1.2
        self.assertTrue(store.fetch_in_background(log=lambda *a: None))
        until = time.monotonic() + 5
        while not store.view()["fetch"]["running"] and time.monotonic() < until:
            time.sleep(0.02)
        w = store.view()
        self.assertTrue(w["fetch"]["running"])
        self.assertEqual((w["map"], w["fetch"]["total"]), (None, w["size"]))
        self.assertFalse(store.fetch_in_background(log=lambda *a: None))
        while store.current() is None and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(store.current()["v"], v)
        while store.busy() and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(len(self.hub.asked), 1)

    def test_the_pi_restarted_in_the_middle(self):
        v = self.map(FILES)
        os.makedirs(os.path.join(self.root, v + ".part", "t"))
        store._state(running=True, done=5, total=9, error=None)
        w = store.view()["fetch"]
        self.assertFalse(w["running"])
        self.assertIn("stopped before it finished", w["error"])
        self.assertEqual(self.fetch()["new"], v)
        self.assertEqual(self.here(), [v])

    def test_a_map_with_a_file_gone(self):
        v = self.map(FILES)
        self.fetch()
        store._here.clear()                             # as after a restart
        os.remove(os.path.join(self.root, v, "names.json"))
        self.assertIsNone(store.current())
        self.assertEqual(self.fetch()["new"], v)
        self.assertEqual(store.current()["v"], v)


class TestList(Case):
    def test_what_is_a_list(self):
        self.map(FILES)
        good = store.wanted()
        self.assertEqual((good["title"], good["folder"], len(good["files"])), ("An island", "an-island", len(FILES)))
        for change in ({"files": {}}, {"files": []}, {"files": {"../x.json": [1, "0" * 64]}}, {"files": {"x.sh": [1, "0" * 64]}},
                       {"files": {"x.json": [1, "0"]}}, {"files": {"x.json": [store.FILE_MAX + 1, "0" * 64]}},
                       {"files": {"x.json": ["1", "0" * 64]}}, {"commit": "main"}, {"repo": "../.."}, {"repo": "x"},
                       {"folder": "a/b"}):
            with open(self.list, "w") as f:
                json.dump({k: v for k, v in dict(good, **change).items() if k not in ("v", "bytes")}, f)
            self.assertIsNone(store.wanted(), change)

    def test_a_folder_with_something_else_in_it(self):
        self.assertRaises(ValueError, self.map, dict(FILES, **{"notes.txt": b"x"}))

    def test_the_pis_own(self):
        """maps/sea3d.json, which comes with the Pi"""
        m = store.wanted(os.path.join(store.HERE, "maps", "sea3d.json"))
        self.assertEqual((m["title"], m["repo"], m["folder"]),
                         ("Coromandel to White Island", store.pi_update.REPO, "coromandel-to-tauranga"))
        for n in ("about", "names", "pinnacles", "reserve", "shore", "sources", "spots", "tides", "tiles", "tracks"):
            self.assertIn(n + ".json", m["files"])
        # the one square that is all of it, Mayor Island's own 32 m square where it lies in the bigger map, a 2 m
        # square of the Coromandel survey, whose column has three digits, and one on White Island; one off Motiti, and one of the
        # shipping lane's at 16 m; and two of the plain map's, Taranaki's and Wellington's
        for n in ("t/11_0_0.png", "t/5_9_6.png", "t/1_135_125.png", "t/1_231_78.png", "t/1_165_66.png", "t/4_19_15.png", "t/7_-1_-2.png",
                  "t/7_0_-6.png"):
            self.assertIn(n, m["files"])
        self.assertLess(m["bytes"], store.MAP_MAX)

    def test_names_of_a_bigger_map(self):
        """Squares of twelve levels, with columns and rows up to three digits, west and south of where the map began under
        nought; nothing else"""
        for n in ("t/9_0_0.png", "t/11_0_0.png", "t/0_511_511.png", "t/1_135_139.png", "t/7_-5_-3.png", "t/10_0_-1.png", "about.json"):
            self.assertTrue(store.NAME.match(n), n)
        for n in ("t/100_0_0.png", "t/1_1350_1.png", "t/1_--1_1.png", "t/-1_1_1.png", "t/1_-_1.png", "t/1_1-1.png", "t/a_1_1.png", "t/1_1_1.jpg", "u/1_1_1.png", "About.json"):
            self.assertFalse(store.NAME.match(n), n)


class TestPages(Case):
    def setUp(self):
        super().setUp()
        import tropo_pi
        self.c, self.h = tropo_pi.app.test_client(), {"X-Tropo": "1"}
        self.pi = tropo_pi

    def get(self, url):
        """-> (status, kind, Cache-Control, body)"""
        r = self.c.get(url)
        out = r.status_code, r.mimetype, r.headers.get("Cache-Control"), r.get_data()
        r.close()
        return out

    def test_the_page_and_its_parts(self):
        status, kind, _, page = self.get("/3d")
        self.assertEqual((status, kind), (200, "text/html"))
        folder = os.path.join(store.HERE, "sea3d")
        parts = {n for n in os.listdir(folder) if n.endswith(".js")}
        self.assertEqual(set(re.findall(r'src="/3d/([^"]+)"', page.decode())), parts)
        for n in parts:
            status, kind, keep, _ = self.get("/3d/" + n)
            self.assertEqual((status, kind), (200, "text/javascript"))
            self.assertRegex(keep, "no-cache|max-age=0")        # an update's are taken at the next look
        for n in ("/3d/nothing.js", "/3d/..%2ftropo_pi.js", "/3d/index.html"):
            self.assertEqual(self.get(n)[0], 404, n)
        self.assertIn(b'href="/3d"', self.get("/")[3])

    def test_the_map(self):
        v = self.map(FILES)
        j = self.c.get("/api/maps/3d").get_json()
        self.assertEqual((j["map"], j["read_only"], j["size"]), (None, False, sum(map(len, FILES.values()))))
        self.assertEqual(self.get("/maps/3d/%s/names.json" % v)[0], 404)
        self.assertEqual(self.c.post("/api/maps/3d/fetch").status_code, 403)       # only from the Pi's own page
        r = self.c.post("/api/maps/3d/fetch", headers=self.h)
        self.assertEqual(r.status_code, 200)
        until = time.monotonic() + 5
        while self.c.get("/api/maps/3d").get_json()["map"] is None and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(self.c.get("/api/maps/3d").get_json()["map"]["v"], v)
        for n, kind in (("names.json", "application/json"), ("t/0_12_3.png", "image/png")):
            self.assertEqual(self.get("/maps/3d/%s/%s" % (v, n)), (200, kind, "max-age=31536000, immutable", FILES[n]))
        for n in ("map.json", "nothing.json", "../state.json", "t/9_9_9.png"):
            self.assertEqual(self.get("/maps/3d/%s/%s" % (v, n))[0], 404, n)

    def test_a_read_only_card(self):
        self.map(FILES)
        with mock.patch.object(self.pi, "card_read_only", return_value=True):
            self.assertTrue(self.c.get("/api/maps/3d").get_json()["read_only"])
            r = self.c.post("/api/maps/3d/fetch", headers=self.h)
        self.assertEqual(r.status_code, 400)
        self.assertIn("read-only", r.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
