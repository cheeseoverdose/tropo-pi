#!/usr/bin/env python3
# pi_update.py - Kerchunk updating itself from GitHub, as the panel's More > The Pi > Updates asks (tramper_pi.py): the
# newest on main (or the version asked for) downloaded, unpacked and installed as the README's two lines do, with the
# options it was installed with (install.json, which install.sh writes: its name, and the shack Pi's --desktop). The
# panel starts it as a unit of its own (systemd-run --unit tramper-update), so it carries on while install.sh restarts
# the panel. It keeps:
#
#   /var/lib/tramper-pi/update/status.json   what it is doing: checking, downloading, installing, then done or failed
#   /var/lib/tramper-pi/update/log.txt       what install.sh said
#   /var/lib/tramper-pi/version.json         what is installed: the commit, its date and its first line (install.sh
#                                            run by hand removes it: that one's version isn't known)
#
#   sudo python3 pi_update.py                  the newest
#   sudo python3 pi_update.py --sha 42c150f    that version
#
# A card made read-only (install.sh --readonly) isn't updated: what it installed would be gone at the next restart.

import argparse
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

REPO = "cheeseoverdose/kerchunk"
API = "https://api.github.com/repos/%s/commits/%s"
TARBALL = "https://codeload.github.com/%s/tar.gz/%s"
DATA = os.environ.get("TRAMPER_PI_DATA", "/var/lib/tramper-pi")
UPDATE_DIR = os.path.join(DATA, "update")
VERSION = os.path.join(DATA, "version.json")
INSTALLED_WITH = os.path.join(DATA, "install.json")
LIGHTDM = "/etc/init.d/lightdm"     # a Pi with a desktop: install.sh --desktop, when install.json doesn't say
ARCHIVE_MAX = 64 << 20
UNPACKED_MAX = 160 << 20
TIMEOUT_S = 60
INSTALL_S = 3600                    # install.sh's apt-get on a Pi 3 can take a while
RUNNING = ("starting", "checking", "downloading", "installing")
SHA = re.compile(r"^[0-9a-f]{7,40}$")


class UpdateError(Exception):
    pass


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _read_json(path, default=None):
    try:
        with open(path) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else default
    except (OSError, ValueError):
        return default


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w") as f:
        json.dump(value, f)
    os.replace(path + ".part", path)


def status(folder=None):
    """What the last update did or is doing: {state, sha, subject, started, finished, error}"""
    return _read_json(os.path.join(folder or UPDATE_DIR, "status.json"), {})


def set_status(folder=None, **kw):
    st = status(folder)
    st.update(kw, updated=time.time())
    _write_json(os.path.join(folder or UPDATE_DIR, "status.json"), st)
    return st


def log_tail(n=15, folder=None):
    try:
        with open(os.path.join(folder or UPDATE_DIR, "log.txt"), errors="replace") as f:
            return [line.rstrip("\n") for line in f.readlines()[-n:]]
    except OSError:
        return []


def installed(path=None):
    """The version installed by the last update ({sha, date, subject, installed}); None when not known"""
    v = _read_json(path or VERSION)
    return v if v and SHA.match(str(v.get("sha", ""))) else None


def _open(url, accept):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "kerchunk"})
    try:
        return urllib.request.urlopen(req, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("GitHub has no such version")
        if e.code in (403, 429):
            raise UpdateError("GitHub says to try later (HTTP %d)" % e.code)
        raise UpdateError("GitHub answered HTTP %d" % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError("Can't reach GitHub: is the Pi on the internet? (%s)" % (getattr(e, "reason", None) or e))


def newest(ref="main"):
    """A version on GitHub (the newest on main): {sha, date, subject}"""
    with _open(API % (REPO, ref), "application/vnd.github+json") as r:
        try:
            j = json.loads(r.read(1 << 20).decode("utf-8"))
            sha, c = j["sha"], j["commit"]
            return {"sha": sha, "date": c["committer"]["date"], "subject": c["message"].split("\n", 1)[0][:200]}
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UpdateError("GitHub's answer wasn't a version")


def download(sha):
    with _open(TARBALL % (REPO, sha), "application/octet-stream") as r:
        data = r.read(ARCHIVE_MAX + 1)
    if len(data) > ARCHIVE_MAX:
        raise UpdateError("The download is bigger than Kerchunk can be")
    return data


def unpack(data, dest, sha=None):
    """A GitHub archive into dest (emptied first): plain files and folders only, nothing outside dest, one folder at
    the top holding pi/install.sh, and the commit it says it is the one asked for. Returns that folder"""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            said = (t.pax_headers or {}).get("comment")
            if sha and said and not said.startswith(sha):
                raise UpdateError("The download is %s, not %s" % (said[:7], sha[:7]))
            members, tops, total = t.getmembers(), set(), 0
            for m in members:
                parts = [p for p in m.name.split("/") if p not in ("", ".")]
                if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                    raise UpdateError("The download holds %s: refused" % m.name)
                if parts:
                    tops.add(parts[0])
                total += max(0, m.size)
            if total > UNPACKED_MAX or len(tops) != 1:
                raise UpdateError("The download isn't Kerchunk")
            shutil.rmtree(dest, ignore_errors=True)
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
        raise UpdateError("The download didn't unpack: %s" % e)
    top = os.path.join(dest, tops.pop())
    if not os.path.isfile(os.path.join(top, "pi", "install.sh")):
        raise UpdateError("The download has no pi/install.sh")
    return top


def options(path=None, hostname=None, lightdm=LIGHTDM):
    """install.sh's options for this Pi: its own name, so an update never renames it, and --desktop on the shack Pi"""
    how = _read_json(path or INSTALLED_WITH, {})
    name = how.get("name") or hostname or socket.gethostname()
    desktop = how["desktop"] if isinstance(how.get("desktop"), bool) else os.path.exists(lightdm)
    return ["--name", name] + (["--desktop"] if desktop else [])


def user_env(path=None):
    """Who ran install.sh by hand (install.json), as sudo would say it: the shack Pi's Pi Connect is that user's"""
    who = str(_read_json(path or INSTALLED_WITH, {}).get("user") or "")
    return {"SUDO_USER": who} if re.match(r"^[a-z_][a-z0-9_-]{0,31}$", who) and who != "root" else {}


def read_only(mounts="/proc/mounts"):
    try:
        with open(mounts) as f:
            return any(line.split()[1:3] == ["/", "overlay"] for line in f)
    except OSError:
        return False


def update(sha=None, folder=None, version=None, install_s=INSTALL_S):
    """Check, download, unpack and install; the status says how it went. True when installed"""
    folder = folder or UPDATE_DIR
    os.makedirs(folder, exist_ok=True)
    set_status(folder, state="checking", sha=sha, subject=None, started=time.time(), finished=None, error=None)
    try:
        if read_only():
            raise UpdateError("The SD card is read-only: undo that first (README), or the update is gone at the next "
                              "restart")
        v = newest(sha or "main")
        set_status(folder, state="downloading", sha=v["sha"], subject=v["subject"])
        log("Downloading", v["sha"][:7], v["subject"])
        top = unpack(download(v["sha"]), os.path.join(folder, "src"), v["sha"])
        set_status(folder, state="installing")
        opts = options()
        log("Installing:", "sh install.sh", " ".join(opts))
        with open(os.path.join(folder, "log.txt"), "w") as out:
            out.write("Kerchunk %s: %s\n" % (v["sha"][:7], v["subject"]))
            out.flush()
            try:
                p = subprocess.run(["sh", os.path.join(top, "pi", "install.sh")] + opts, cwd=os.path.join(top, "pi"),
                                   stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=install_s,
                                   env=dict(os.environ, DEBIAN_FRONTEND="noninteractive", KERCHUNK_SHA=v["sha"],
                                            **user_env()))
            except subprocess.TimeoutExpired:
                raise UpdateError("The install took longer than an hour: stopped")
        if p.returncode != 0:
            last = next((x for x in reversed(log_tail(30, folder)) if x.strip()), "")
            raise UpdateError("The install stopped (%d)%s" % (p.returncode, ": " + last[:200] if last else ""))
        _write_json(version or VERSION, dict(v, installed=time.time()))
        shutil.rmtree(os.path.join(folder, "src"), ignore_errors=True)
        set_status(folder, state="done", finished=time.time())
        log("Updated to", v["sha"][:7])
        return True
    except UpdateError as e:
        set_status(folder, state="failed", finished=time.time(), error=str(e))
        log("Not updated:", e)
        return False


def main():
    ap = argparse.ArgumentParser(description="Update Kerchunk on this Pi from GitHub")
    ap.add_argument("--sha", help="that version (default: the newest)")
    a = ap.parse_args()
    if a.sha and not SHA.match(a.sha):
        sys.exit("A version is 7 to 40 hex digits")
    sys.exit(0 if update(a.sha) else 1)


if __name__ == "__main__":
    main()
