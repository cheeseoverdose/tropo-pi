#!/usr/bin/env python3
# sea3d_store.py - the 3D sea floor's map on the Pi (the page is sea3d/, at /3d): the sea floor from Coromandel to
# White Island, and round it a plain map of the rest of the North Island, as squares of depths and heights (323 MB), with
# its names, soundings, tracks and tides. It is too big to come with every update of the Pi, so it has a branch of its own
# in this repository, and the Pi fetches it once, by itself, as soon as it has the internet (tropo-fetch.service, or the
# page's Get it now), and again only when an update brings a newer map: then what that map has in common with the one here
# is taken from there, and only the rest is fetched. It stays in /var/lib/tropo-pi/maps/3d, so the page works in the field.
#
# maps/sea3d.json, which comes with the update, says which map this version of the Pi has: the commit it is in and every
# file's length and SHA-256. Nothing is kept that isn't on that list to the byte. A map is a folder named after its
# version, put in place whole once all of it is here and right, so a download cut short is never half a map; the one
# before it is used until then.
#
#   python3 sea3d_store.py fetch       what tropo-fetch.timer runs: the map, if the Pi doesn't have it
#   python3 sea3d_store.py list        what the Pi has
#   python3 sea3d_store.py manifest FOLDER COMMIT      maps/sea3d.json for a map's folder (when a new one is made)

import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pi_update  # noqa: E402

DATA = os.environ.get("TROPO_PI_DATA") or os.environ.get("TROPO_DATA") or "/var/lib/tropo-pi"
ROOT = os.path.join(DATA, "maps", "3d")
MANIFEST = os.environ.get("TROPO_SEA3D", os.path.join(HERE, "maps", "sea3d.json"))
TARBALL = os.environ.get("TROPO_SEA3D_FROM", "https://codeload.github.com/%s/tar.gz/%s")
ONE = os.environ.get("TROPO_SEA3D_ONE", "https://raw.githubusercontent.com/%s/%s/%s/%s")      # a file by itself
NAME = re.compile(r"^(?:[a-z0-9_]{1,40}\.json|t/\d{1,2}_-?\d{1,3}_-?\d{1,3}\.png)$")     # (a square's: terrain.js)
VERSION = re.compile(r"^[0-9a-f]{12}$")
FILE_MAX = 16 << 20             # no file of a map is bigger than this (the spot depths, 6.3 MB of them, are the biggest)
MAP_MAX = 400 << 20             # nor all of them together
FILES_MAX = 4000
KEEP_FREE = 300 << 20           # room left on the Pi's card for everything else
FEW = 60                        # no more files than this, and no more than a quarter of the map, are fetched one by one
TIMEOUT_S = 60


class FetchError(Exception):
    pass


def log_print(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(path + ".part", path)


def version(files):
    """A map's version: the same for the same files, whatever commit they are in"""
    text = "".join("%s %d %s\n" % (n, size, sha) for n, (size, sha) in sorted(files.items()))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _checked(m):
    """A list of a map's files as it should be, with its version (v) and length (bytes); None when it isn't one"""
    files = m.get("files")
    if not isinstance(files, dict) or not 0 < len(files) <= FILES_MAX:
        return None
    for name, what in files.items():
        if not NAME.match(name) or not isinstance(what, list) or len(what) != 2 or not isinstance(what[0], int) or \
                not 0 <= what[0] <= FILE_MAX or not re.match(r"^[0-9a-f]{64}$", str(what[1])):
            return None
    total = sum(size for size, _ in files.values())
    if total > MAP_MAX:
        return None
    return dict(m, v=version(files), bytes=total)


# --- What this version of the Pi wants, and what is here -----------------------------------------------------------

def wanted(path=None):
    """The map this version of the Pi has: {title, place, repo, commit, folder, files: {name: [length, SHA-256]}, v,
    bytes}; None without one"""
    m = _checked(_read_json(path or MANIFEST))
    if m is None or not re.match(r"^\w[\w.-]*/\w[\w.-]*$", str(m.get("repo"))) or \
            not re.match(r"^[0-9a-f]{40}$", str(m.get("commit"))) or not re.match(r"^[\w-]+$", str(m.get("folder"))):
        return None
    return m


_here = {}          # folder: (when its list was written, the map or None): looked at again only when that changes


def _whole(v):
    """The map of a version, if all of it is here"""
    folder = os.path.join(ROOT, v)
    try:
        mark = os.stat(os.path.join(folder, "map.json")).st_mtime_ns
    except OSError:
        _here.pop(folder, None)
        return None
    if _here.get(folder, (None,))[0] != mark:
        m = _checked(_read_json(os.path.join(folder, "map.json")))
        try:
            if m is not None and (m["v"] != v or any(os.path.getsize(os.path.join(folder, *n.split("/"))) != size
                                                    for n, (size, _) in m["files"].items())):
                m = None
        except OSError:
            m = None
        _here[folder] = (mark, m)
    return _here[folder][1]


def current():
    """The map the page shows: this version's, or until that has come the one before it. None with neither"""
    want = wanted()
    if want is not None:
        m = _whole(want["v"])
        if m is not None:
            return m
    try:
        others = [d for d in os.listdir(ROOT) if VERSION.match(d)]
    except OSError:
        return None
    others.sort(key=lambda d: os.path.getmtime(os.path.join(ROOT, d)), reverse=True)
    return next((m for m in map(_whole, others) if m is not None), None)


def file_path(v, name):
    """A file of the map of version v, or None: only what is on that map's list"""
    if not VERSION.match(v or ""):
        return None
    m = _whole(v)
    return os.path.join(ROOT, v, *name.split("/")) if m is not None and name in m["files"] else None


def view():
    """For the page and the panel: map (what is shown: {v, title, place, bytes}) or None, size (this version's map, in
    bytes), newer: a newer one than that is to come, fetch: {running, done and total (bytes), checked, error}"""
    m, want, st = current(), wanted(), _read_json(os.path.join(ROOT, "state.json"))
    running = busy()
    error = st.get("error")
    if st.get("running") and not running:
        error = "It stopped before it finished (did the Pi restart?)"
    return {"map": {k: m.get(k) for k in ("v", "title", "place", "bytes")} if m else None,
            "size": want["bytes"] if want else None, "newer": bool(want and (m is None or m["v"] != want["v"])),
            "fetch": {"running": running, "done": st.get("done", 0), "total": st.get("total", 0),
                      "checked": st.get("checked"), "error": None if running else error}}


# --- Fetching it -----------------------------------------------------------------------------------------------------

class _Lock:
    """One fetch at a time, between the page's button and the hourly timer. tries: how often it's tried for, a twentieth
    of a second apart (busy() holds it for a moment each time it looks)"""

    def __init__(self, tries=1):
        self.tries = tries

    def __enter__(self):
        os.makedirs(ROOT, exist_ok=True)
        self.f = open(os.path.join(ROOT, ".lock"), "w")
        for i in range(self.tries):
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if i + 1 < self.tries:
                    time.sleep(0.05)
        self.f.close()
        raise FetchError("Already fetching it")

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def busy():
    """A fetch is running, here or in another program"""
    if not os.path.exists(os.path.join(ROOT, ".lock")):
        return False
    try:
        with _Lock():
            return False
    except FetchError:
        return True


def _state(**kw):
    path = os.path.join(ROOT, "state.json")
    st = _read_json(path)
    st.update(kw)
    _write_json(path, st)


def _size(files):
    return sum(size for size, _ in files.values())


def _right(data, what):
    return len(data) == what[0] and hashlib.sha256(data).hexdigest() == what[1]


def _put(folder, name, data):
    path = os.path.join(folder, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _in_common(want):
    """What the map here has as the wanted one has it: (that map's folder, {name: [length, SHA-256]})"""
    m = current()
    if m is None:
        return None, {}
    return os.path.join(ROOT, m["v"]), {n: what for n, what in m["files"].items() if want["files"].get(n) == what}


def _linked(old, new):
    """One file in two folders, which takes no room; False where the card or the system won't have that (Android)"""
    try:
        os.makedirs(os.path.dirname(new), exist_ok=True)
        os.link(old, new)
        return True
    except OSError:
        return False


def _take(have, same, folder):
    """Those files into the new map's folder, linked or else copied. -> the ones that have gone bad on the card since they
    came, to be fetched again"""
    bad = {}
    for n, what in same.items():
        old = os.path.join(have, *n.split("/"))
        with open(old, "rb") as f:
            data = f.read()
        if not _right(data, what):
            bad[n] = what
        elif not _linked(old, os.path.join(folder, *n.split("/"))):
            _put(folder, n, data)
    return bad


def _one_by_one(want, left, folder, said):
    """The files that are left, each by itself: for a map that differs from the one here in a few of them. Those that come
    are taken off left. Where GitHub doesn't give one so, the archive has it"""
    total = _size(left)
    for n in sorted(left):
        url = ONE % (want["repo"], want["commit"], want["folder"], n)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tropo-pi"}), timeout=TIMEOUT_S) as r:
                data = r.read(left[n][0] + 1)
        except (urllib.error.HTTPError, http.client.HTTPException):
            return
        if not _right(data, left[n]):
            return
        _put(folder, n, data)
        del left[n]
        said(total - _size(left))


def _download(want, left, folder, said):
    """The files that are left, out of the archive of the map's commit into a folder, each kept only if it is the one on
    the list. said(n): n bytes of them are here"""
    url = TARBALL % (want["repo"], want["commit"])
    req = urllib.request.Request(url, headers={"User-Agent": "tropo-pi", "Accept": "application/octet-stream"})
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r, tarfile.open(fileobj=r, mode="r|gz") as t:
            for m in t:
                parts = m.name.split("/", 2)        # the archive's own folder, the map's, the file
                if not m.isfile() or len(parts) != 3 or parts[1] != want["folder"] or parts[2] not in left:
                    continue
                what = left[parts[2]]
                data = t.extractfile(m).read(what[0] + 1) if m.size == what[0] else b""
                if not _right(data, what):
                    raise FetchError("%s came damaged: it will be tried again" % parts[2])
                _put(folder, parts[2], data)
                del left[parts[2]]
                done += what[0]
                said(done)
                if not left:
                    return
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FetchError("GitHub doesn't have the map this version of the Pi wants: update the Pi")
        raise FetchError("GitHub answered HTTP %d: it will be tried again" % e.code)
    except (tarfile.TarError, EOFError) as e:
        raise FetchError("The download was cut short: it will be tried again (%s)" % e)
    raise FetchError("%d of the map's files weren't in the download: update the Pi" % len(left))


def fetch(log=log_print):
    """The map this version of the Pi has, if it isn't here. -> {"new": its version, or None when nothing came, "error":
    None or why not}; never raises for a Pi without the internet"""
    want = wanted()
    if want is None:
        return {"new": None, "error": None}
    if _whole(want["v"]) is not None:
        _tidy(want["v"])
        return {"new": None, "error": None}
    part, started = os.path.join(ROOT, want["v"] + ".part"), False
    try:
        with _Lock(tries=20):
            if _whole(want["v"]) is not None:       # (another one got here first)
                return {"new": None, "error": None}
            started = True
            have, same = _in_common(want)
            left = {n: what for n, what in want["files"].items() if n not in same}
            _state(running=True, done=0, total=_size(left), error=None, checked=time.time())
            if pi_update.read_only():
                raise FetchError("The SD card is read-only: undo that first (the README says how), or the map is gone "
                                 "at the next restart")
            shutil.rmtree(part, ignore_errors=True)
            os.makedirs(part)
            needs, room = want["bytes"], shutil.disk_usage(ROOT).free - KEEP_FREE
            if same and _linked(os.path.join(have, "map.json"), os.path.join(part, "try")):
                os.remove(os.path.join(part, "try"))
                needs = _size(left)
            if needs > room:
                raise FetchError("Not enough room on the Pi: the map needs %d MB, and there's %d MB to spare" %
                                 (needs / 1e6 + 1, max(0, room) / 1e6))
            left.update(_take(have, same, part))
            total = _size(left)
            _state(total=total)
            log("Fetching the 3D sea floor: %d of its %d files, %.1f MB" % (len(left), len(want["files"]), total / 1e6))
            told = [0.0]

            def said(n):
                if time.monotonic() - told[0] > 0.4:
                    told[0] = time.monotonic()
                    _state(done=n)
            if len(left) <= FEW and total * 4 <= want["bytes"]:
                _one_by_one(want, left, part, said)
            if left:
                _download(want, left, part, said)
            _write_json(os.path.join(part, "map.json"),
                        {k: want[k] for k in ("title", "place", "commit", "files") if k in want})
            os.sync()                               # all of it on the card before it counts as here
            final = os.path.join(ROOT, want["v"])
            shutil.rmtree(final, ignore_errors=True)
            os.replace(part, final)
            _state(running=False, done=total, error=None, checked=time.time())
            log("The 3D sea floor is here:", want["v"])     # (the one before goes at the next look: a phone may be on it)
            return {"new": want["v"], "error": None}
    except FetchError as e:
        error = str(e)
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        error = "No internet (%s)" % reason if isinstance(e, (urllib.error.URLError, TimeoutError)) else str(e)
    if started:
        shutil.rmtree(part, ignore_errors=True)
        _state(running=False, error=error, checked=time.time())
    log("The 3D sea floor:", error)
    return {"new": None, "error": error}


def _tidy(keep):
    """Older maps go, once the new one has been here a while"""
    for d in os.listdir(ROOT):
        if d != keep and (VERSION.match(d) or d.endswith(".part") and VERSION.match(d[:-5])):
            shutil.rmtree(os.path.join(ROOT, d), ignore_errors=True)


def fetch_in_background(log=log_print):
    """The page's Get it now: started here, how it goes in view()"""
    if busy():
        return False
    threading.Thread(target=fetch, kwargs={"log": log}, daemon=True, name="sea3d-fetch").start()
    return True


def manifest(folder, commit, repo=pi_update.REPO):
    """maps/sea3d.json for a map's folder as it is in a commit"""
    files = {}
    for d, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(d, n)
            name = os.path.relpath(path, folder).replace(os.sep, "/")
            if not NAME.match(name):
                raise ValueError("%s isn't one of a map's files" % name)
            with open(path, "rb") as f:
                data = f.read()
            files[name] = [len(data), hashlib.sha256(data).hexdigest()]
    about = _read_json(os.path.join(folder, "about.json"))
    out = {"title": about.get("title"), "place": about.get("place"), "repo": repo, "commit": commit,
           "folder": os.path.basename(os.path.normpath(folder)), "files": dict(sorted(files.items()))}
    if _checked(out) is None:
        raise ValueError("That isn't a map's folder")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["fetch"]:
        r = fetch()
        return 0 if r["error"] is None or r["error"].startswith("No internet") else 1
    if argv[:1] == ["list"]:
        v = view()
        m = v["map"]
        print("%s  %s (%s), %.1f MB%s" % (m["v"], m["title"], m["place"], m["bytes"] / 1e6,
                                         "; a newer one is to come" if v["newer"] else "") if m else "None yet")
        return 0
    if argv[:1] == ["manifest"] and len(argv) == 3:
        head = manifest(argv[1], argv[2])
        rows = ",\n".join("  %s: %s" % (json.dumps(n), json.dumps(w)) for n, w in head.pop("files").items())
        print("{%s, \"files\": {\n%s\n}}" % (json.dumps(head, ensure_ascii=False)[1:-1], rows))
        return 0
    print("usage: sea3d_store.py fetch | list | manifest FOLDER COMMIT")
    return 2


if __name__ == "__main__":
    sys.exit(main())
