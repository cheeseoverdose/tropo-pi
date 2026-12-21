#!/usr/bin/env python3
# fw_store.py - the radio's firmware on the Pi: Tramper Nav Basic's builds, fetched by themselves from the firmware
# repository's GitHub releases whenever the Pi has the internet. Each push that builds clean is a release there
# (tnb-<date>-<commit>): the DM-32UV image without the codec (the radio keeps its own), RadioFoundry's manifest for it,
# the RadioFoundry tools the Pi updates the radio and reads its codeplug with, and the Codeplug Editor the panel serves
# to the phone. Every file is checked against the release's SHA256SUMS and the image against its manifest before it
# is kept. The newest KEEP builds are kept, and the one on the radio too.
#
#   python3 fw_store.py fetch       what tramper-fw-fetch.timer runs: the newest build, if the Pi doesn't have it
#   python3 fw_store.py list        the builds on the Pi
#
# The Pi trusts the releases of that repository as it trusts the install from GitHub (install.sh): the tools in them
# run on the Pi, as root, when the radio is updated or its codeplug read.

import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request

DATA = os.environ.get("TRAMPER_PI_DATA") or os.environ.get("TRAMPER_DATA") or "/var/lib/tramper-pi"
ROOT = os.path.join(DATA, "firmware")
RELEASES = os.path.join(ROOT, "releases")
STATE = os.path.join(ROOT, "state.json")
REPO = os.environ.get("TRAMPER_FW_REPO", "cheeseoverdose/tramper-nav-basic")
API = os.environ.get("TRAMPER_FW_API", "https://api.github.com")
BRIDGE_STATUS = os.environ.get("KESTREL_STATUS", "/run/kestrel-bridge/status.json")
PREFIX = "tnb-"                 # the firmware workflow's release tags
BOARD = "dm32"
KEEP = 5                        # the newest builds kept (and the one on the radio)
ASSET_MAX = 24 << 20            # no file of a release is bigger than this
UNPACKED_MAX = 64 << 20         # nor what its archives hold
TIMEOUT_S = 30
TAG_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


class FetchError(Exception):
    pass


def log_print(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# --- What the Pi has ---------------------------------------------------------------------------------------------

def _read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(value, f, indent=1)
    os.replace(tmp, path)


def state():
    """When the Pi last looked, what it found, and the radio's firmware as last seen"""
    return _read_json(STATE, {}) or {}


def _update_state(**kw):
    s = state()
    s.update(kw)
    _write_json(STATE, s)
    return s


def releases():
    """The builds on the Pi, newest first: each release.json, with "path" """
    out = []
    try:
        names = os.listdir(RELEASES)
    except OSError:
        return out
    for name in names:
        if not TAG_RE.match(name):
            continue
        path = os.path.join(RELEASES, name)
        r = _read_json(os.path.join(path, "release.json"))
        if isinstance(r, dict) and r.get("tag") == name:
            r["path"] = path
            out.append(r)
    out.sort(key=lambda r: (r.get("committed") or 0, r.get("tag")), reverse=True)
    return out


def get(tag):
    for r in releases():
        if r["tag"] == tag:
            return r
    return None


def by_git(git):
    """The build of a commit the radio reports (its 8 characters), or None"""
    git = (git or "").lower()
    if len(git) < 7:
        return None
    for r in releases():
        if (r.get("git") or "").lower().startswith(git[:8]):
            return r
    return None


def image_paths(r):
    """(image, manifest) of a build"""
    return os.path.join(r["path"], r["file"]), os.path.join(r["path"], r["manifest"])


def tools_dir():
    """The RadioFoundry tools of the newest build that has them (tools/, stub/), or None"""
    for r in releases():
        path = os.path.join(r["path"], "tools")
        if os.path.isfile(os.path.join(path, "tools", "cps_fast.py")):
            return path
    return None


def editor_dir():
    """The Codeplug Editor of the newest build that has it, or None"""
    for r in releases():
        path = os.path.join(r["path"], "editor")
        if os.path.isfile(os.path.join(path, "codeplug", "index.html")):
            return path
    return None


def radio_git():
    """The firmware on the radio as the bridge last saw it (the live status, else the last one noted)"""
    st = _read_json(BRIDGE_STATUS, {}) or {}
    radio = (st.get("gps") or {}).get("radio") or {}
    git = radio.get("firmware")
    if git:
        if state().get("radio_git") != git:
            try:
                _update_state(radio_git=git, radio_seen=time.time())
            except OSError:
                pass
        return git
    return state().get("radio_git")


# --- From GitHub ---------------------------------------------------------------------------------------------------

def _request(url, accept="application/vnd.github+json", etag=None):
    headers = {"Accept": accept, "User-Agent": "tramper-pi"}
    if etag:
        headers["If-None-Match"] = etag
    return urllib.request.Request(url, headers=headers)


def _get(url, accept="application/octet-stream", limit=ASSET_MAX):
    try:
        with urllib.request.urlopen(_request(url, accept), timeout=TIMEOUT_S) as r:
            data = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise FetchError("%s: HTTP %d" % (url.rsplit("/", 1)[-1], e.code))
    if len(data) > limit:
        raise FetchError("%s is bigger than a release file can be" % url.rsplit("/", 1)[-1])
    return data


def list_releases(etag=None):
    """(releases, etag) of the repository, newest first: GitHub's JSON. (None, etag) when nothing changed since etag
    (GitHub doesn't count such an answer against the hourly limit for a Pi without an account)"""
    url = "%s/repos/%s/releases?per_page=30" % (API, REPO)
    try:
        with urllib.request.urlopen(_request(url, etag=etag), timeout=TIMEOUT_S) as r:
            return json.loads(r.read(4 << 20)), r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, etag
        if e.code == 403 and e.headers.get("X-RateLimit-Remaining") == "0":
            raise FetchError("GitHub's limit for a computer without an account: the Pi tries again in an hour")
        if e.code == 404:
            raise FetchError("No releases at github.com/%s" % REPO)
        raise FetchError("GitHub answered HTTP %d" % e.code)


def builds(listed):
    """The firmware workflow's releases in GitHub's list, newest first"""
    out = [r for r in listed or [] if isinstance(r, dict) and str(r.get("tag_name", "")).startswith(PREFIX)
           and not r.get("draft") and not r.get("prerelease") and TAG_RE.match(r["tag_name"])]
    out.sort(key=lambda r: (r.get("created_at") or "", r["tag_name"]), reverse=True)
    return out


def sums(text):
    """{file name: sha256} of a SHA256SUMS file"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64}) [ *]?(\S+)$", line.strip())
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def check_manifest(m, image, file_name):
    """RadioFoundry's release manifest (rfoundry-release/1) of the image: for this radio, this file, these bytes, no
    codec. Returns the commit (8 characters)"""
    if not isinstance(m, dict) or m.get("format") != "rfoundry-release/1":
        raise FetchError("the manifest isn't RadioFoundry's (rfoundry-release/1)")
    if m.get("board") != BOARD:
        raise FetchError("the image is for %s, not the DM-32UV" % m.get("board"))
    img = m.get("image") or {}
    if img.get("file") != file_name or img.get("size") != len(image) or \
            img.get("sha256") != hashlib.sha256(image).hexdigest():
        raise FetchError("the image doesn't match its manifest")
    if (m.get("codec") or {}).get("included"):
        raise FetchError("the image carries a codec: a release never does")
    if not re.fullmatch(r"[0-9a-f]{8}", str(m.get("git", ""))):
        raise FetchError("the manifest has no commit")
    return m["git"]


def safe_extract(data, dest, what):
    """A .tar.gz into dest: plain files and folders only, nothing outside dest"""
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            members = t.getmembers()
            for m in members:
                parts = m.name.split("/")
                if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                    raise FetchError("%s holds %s: refused" % (what, m.name))
                total += max(0, m.size)
            if total > UNPACKED_MAX:
                raise FetchError("%s unpacks to more than %d MB" % (what, UNPACKED_MAX >> 20))
            for m in members:
                path = os.path.join(dest, *[p for p in m.name.split("/") if p not in ("", ".")])
                if m.isdir():
                    os.makedirs(path, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with t.extractfile(m) as src, open(path, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(path, 0o755 if m.mode & 0o111 else 0o644)
    except (tarfile.TarError, EOFError, OSError) as e:
        raise FetchError("%s: %s" % (what, e))


def download(rel, log=log_print):
    """One release into RELEASES/<tag>: every file checked, the archives unpacked. Returns its release.json"""
    tag = rel["tag_name"]
    assets = {a.get("name"): a for a in rel.get("assets") or [] if isinstance(a, dict)}
    if "SHA256SUMS" not in assets:
        raise FetchError("%s has no SHA256SUMS" % tag)
    want = sums(_get(assets["SHA256SUMS"]["browser_download_url"], limit=1 << 16).decode("utf-8", "replace"))
    bins = [n for n in assets if n.endswith(".bin") and n in want]
    if len(bins) != 1:
        raise FetchError("%s: expected one firmware image, found %d" % (tag, len(bins)))
    image_name = bins[0]
    manifest_name = image_name[:-4] + ".json"
    tools_name = next((n for n in assets if n.startswith("pi-tools-") and n.endswith(".tar.gz")), None)
    editor_name = next((n for n in assets if n.startswith("codeplug-editor-") and n.endswith(".tar.gz")), None)
    files = {}
    for name in [image_name, manifest_name, tools_name, editor_name]:
        if name is None:
            continue
        if name not in assets or name not in want:
            raise FetchError("%s: %s is missing or not in SHA256SUMS" % (tag, name))
        log("Downloading", name)
        data = _get(assets[name]["browser_download_url"])
        if hashlib.sha256(data).hexdigest() != want[name]:
            raise FetchError("%s: %s doesn't match SHA256SUMS (a damaged download)" % (tag, name))
        files[name] = data
    try:
        manifest = json.loads(files[manifest_name])
    except ValueError:
        raise FetchError("%s: the manifest isn't JSON" % tag)
    git = check_manifest(manifest, files[image_name], image_name)
    tramper = manifest.get("tramper") or {}

    os.makedirs(RELEASES, exist_ok=True)
    tmp = os.path.join(ROOT, ".incoming-" + tag)
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        for name, data in files.items():
            if name.endswith(".tar.gz"):
                continue
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(data)
        with open(os.path.join(tmp, "SHA256SUMS"), "w") as f:
            f.write("".join("%s  %s\n" % (want[n], n) for n in sorted(files)))
        if tools_name:
            safe_extract(files[tools_name], os.path.join(tmp, "tools"), tools_name)
        if editor_name:
            safe_extract(files[editor_name], os.path.join(tmp, "editor"), editor_name)
        info = {"tag": tag, "git": git, "subject": tramper.get("subject") or rel.get("name") or tag,
                "committed": tramper.get("committed") or 0, "published": rel.get("published_at"),
                "url": rel.get("html_url"), "file": image_name, "manifest": manifest_name,
                "bytes": len(files[image_name]), "sha256": manifest["image"]["sha256"], "fetched": time.time(),
                "tools": tools_name is not None, "editor": editor_name is not None}
        _write_json(os.path.join(tmp, "release.json"), info)
        final = os.path.join(RELEASES, tag)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    info["path"] = final
    return info


def prune(keep=KEEP, protect=(), log=log_print):
    """The newest `keep` builds stay, and those whose commit is in protect (the radio's); the rest go"""
    protect = {g[:8].lower() for g in protect if g}
    gone = []
    for i, r in enumerate(releases()):
        if i < keep or (r.get("git") or "")[:8].lower() in protect:
            continue
        shutil.rmtree(r["path"], ignore_errors=True)
        gone.append(r["tag"])
        log("Removed the older build", r["tag"])
    return gone


class _Lock:
    """One fetch at a time, between the panel's "Check now" and the hourly timer"""

    def __enter__(self):
        os.makedirs(ROOT, exist_ok=True)
        self.f = open(os.path.join(ROOT, ".lock"), "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            raise FetchError("Already checking")
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def fetch(log=log_print, keep=KEEP):
    """Look for a newer build and keep it. Returns {"new": tag or None, "latest": tag or None, "error": None or text};
    never raises for a Pi without the internet"""
    now = time.time()
    try:
        with _Lock():
            st = state()
            listed, etag = list_releases(st.get("etag") if get(st.get("latest") or "") else None)
            if listed is None:
                _update_state(checked=now, ok=True, error=None)
                log("No new build")
                return {"new": None, "latest": st.get("latest"), "error": None}
            found = builds(listed)
            if not found:
                _update_state(checked=now, ok=True, error=None, etag=etag, latest=None)
                log("No Tramper Nav Basic builds released yet")
                return {"new": None, "latest": None, "error": None}
            newest = found[0]
            new = None
            if get(newest["tag_name"]) is None:
                log("New build:", newest["tag_name"])
                download(newest, log)
                new = newest["tag_name"]
            prune(keep, protect=[radio_git()], log=log)
            _update_state(checked=now, ok=True, error=None, etag=etag, latest=newest["tag_name"])
            if new is None:
                log("Up to date:", newest["tag_name"])
            return {"new": new, "latest": newest["tag_name"], "error": None}
    except FetchError as e:
        error = str(e)
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        error = "No internet (%s)" % reason if isinstance(e, urllib.error.URLError) else str(e)
    if error != "Already checking":
        _update_state(checked=now, ok=False, error=error)
    log("Firmware check:", error)
    return {"new": None, "latest": state().get("latest"), "error": error}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Tramper Nav Basic's builds on the Pi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch", help="get the newest build if the Pi doesn't have it")
    sub.add_parser("list", help="the builds on the Pi")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        r = fetch()
        return 0 if r["error"] is None or r["error"].startswith("No internet") else 1
    for r in releases():
        print("%s  %s  %7d bytes  %s" % (r["tag"], r["git"], r["bytes"], r.get("subject", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
