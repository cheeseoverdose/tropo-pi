#!/usr/bin/env python3
# nzart_store.py - NZART's repeater maps and its 2 m / 70 cm band plan on the Pi, for the panel's Radio tab, so they are
# there in the field: fetched from nzart.org.nz when the Pi has the internet, at most once a day, and then only what
# changed (each file is asked for with its ETag). The maps and the band plan page come from NZART's own pages, so a
# newer year's maps are found by themselves; the files the pages linked in June 2026 stand in when a page can't be
# read. The band plan's pages are drawn as pictures (pdftoppm) so a phone shows them without a PDF viewer.
#
# They are NZART's work, kept on this Pi for its owner as NZART's page invites ("touch and hold to save"): nothing of
# them goes to GitHub.
#
#   python3 nzart_store.py fetch [--force]      what tramper-fetch.timer runs (--force: even if checked today)
#   python3 nzart_store.py list

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DATA = os.environ.get("TRAMPER_PI_DATA") or os.environ.get("TRAMPER_DATA") or "/var/lib/tramper-pi"
ROOT = os.path.join(DATA, "nzart")
FILES = os.path.join(ROOT, "files")
INDEX = os.path.join(ROOT, "index.json")
MAPS_PAGE = os.environ.get("TRAMPER_NZART_MAPS", "https://www.nzart.org.nz/info/repeater-maps")
PLANS_PAGE = os.environ.get("TRAMPER_NZART_PLANS", "https://nzart.org.nz/info/band-plans/")
EVERY_S = 20 * 3600             # a check this long after the last one that worked
FILE_MAX = 40 << 20
TIMEOUT_S = 40
PAGE_DPI = 150                  # the band plan's pages as pictures

UP = "https://nzart.org.nz/wp-content/uploads/"
# What NZART's pages linked in June 2026: used when a page can't be read
KNOWN_MAPS = [
    ("North Island VHF Repeaters", "2026/07/VHF-NI"), ("South Island VHF Repeaters", "2026/07/VHF-SI"),
    ("North Island UHF Repeaters", "2026/07/UHF-NI"), ("South Island UHF Repeaters", "2026/07/UHF-SI"),
    ("North Island ADPR, Data (& Voice), Digipeaters", "2026/07/Di-NI"),
    ("South Island ADPR, Data (& Voice), Digipeaters", "2026/07/Di-SI"),
    ("Wellington & Wairarapa UHF & VHF Repeaters", "2026/07/WW"), ("National System Repeater Network", "2026/07/NS"),
    ("AREC ZL TRBO (MARC) DMR Repeater Network", "2026/07/DMR"), ("Beacon Map", "2026/07/Beacon_Map"),
]
KNOWN_MAPS_PDF = UP + "2026/07/repeater-maps-2026-July.pdf"
KNOWN_PLAN_2M70 = UP + "2024/11/NZ-2m-70cm-Band-Plan-2022-final.pdf"
KNOWN_PLAN_ALL = UP + "2026/07/Bandplan-2026-June.pdf"


class FetchError(Exception):
    pass


FILE_ERRORS = (FetchError, urllib.error.URLError, OSError)     # one file that can't be had: the others still come


def log_print(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def index():
    try:
        with open(INDEX) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(ix):
    os.makedirs(ROOT, exist_ok=True)
    tmp = INDEX + ".tmp"
    with open(tmp, "w") as f:
        json.dump(ix, f, indent=1)
    os.replace(tmp, INDEX)


def file_path(name):
    """A kept file by its name, or None: nothing outside FILES"""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", name or "") or name.startswith("."):
        return None
    path = os.path.join(FILES, name)
    return path if os.path.isfile(path) else None


# --- NZART's pages ------------------------------------------------------------------------------------------------

def _req(url, headers=None):
    h = {"User-Agent": "Mozilla/5.0 (compatible; Kerchunk/1.0; +https://github.com/cheeseoverdose/kerchunk)"}
    h.update(headers or {})
    return urllib.request.Request(url, headers=h)


def get_page(url):
    try:
        with urllib.request.urlopen(_req(url), timeout=TIMEOUT_S) as r:
            return r.read(4 << 20).decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        raise FetchError("%s: HTTP %d" % (url, e.code))


ATTR = re.compile(r'([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')


def _attrs(tag):
    return {m.group(1).lower(): html.unescape(m.group(2) if m.group(2) is not None else m.group(3))
            for m in ATTR.finditer(tag)}


def _text(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def _base(name):
    """A WordPress upload's name without its size: VHF-NI-400x284.png and VHF-NI-scaled.png are VHF-NI"""
    stem = os.path.splitext(os.path.basename(urllib.parse.urlparse(name).path))[0]
    return re.sub(r"-(\d+x\d+|scaled)$", "", stem)


def parse_maps(page, base_url):
    """[{title, url, thumb}] of the maps on NZART's repeater maps page, the all-maps PDF's URL, and when the page says
    they were updated"""
    maps, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        a = _attrs(m.group(1))
        href = urllib.parse.urljoin(base_url, a.get("href", ""))
        if not re.search(r"/wp-content/uploads/.+\.(png|jpe?g)$", href, re.I):
            continue
        key = _base(href)
        if key in seen:
            continue
        img = re.search(r"<img\b([^>]*)>", m.group(2), re.I)
        ia = _attrs(img.group(1)) if img else {}
        title = a.get("title") or ia.get("alt") or ""
        if not title:
            after = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", page[m.end():m.end() + 600], re.S | re.I)
            title = _text(after.group(1)) if after else key.replace("-", " ").replace("_", " ")
        seen.add(key)
        maps.append({"title": " ".join(title.split()), "url": href,
                     "thumb": urllib.parse.urljoin(base_url, ia["src"]) if ia.get("src") else None})
    pdf = None
    for m in re.finditer(r"<a\b([^>]*)>", page, re.I):
        href = urllib.parse.urljoin(base_url, _attrs(m.group(1)).get("href", ""))
        if re.search(r"/wp-content/uploads/.+\.pdf$", href, re.I) and "map" in href.lower():
            pdf = href
            break
    upd = re.search(r"updated in ([A-Z][a-z]+ \d{4})", _text(page))
    return maps, pdf, upd.group(1) if upd else None


def parse_plans(page, base_url):
    """(the 2 m / 70 cm plan's URL, the whole band plan's URL, when the page says the whole one was updated) from
    NZART's band plans page"""
    p2 = pall = updated = None
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page, re.S | re.I):
        href = urllib.parse.urljoin(base_url, _attrs(m.group(1)).get("href", ""))
        if not re.search(r"\.pdf$", href, re.I):
            continue
        name, text = os.path.basename(href).lower(), _text(m.group(2))
        if p2 is None and ("2m-70cm" in name or re.search(r"2 ?m ?/ ?70 ?cm", text, re.I)):
            p2 = href
        elif pall is None and ("bandplan" in name or "band-plan" in name) and "33cm" not in name:
            pall = href
            upd = re.search(r"updated ([A-Z][a-z]+ \d{4})", text)
            updated = upd.group(1) if upd else None
    return p2, pall, updated


# --- Files ---------------------------------------------------------------------------------------------------------

def download(url, ix, log=log_print):
    """url into FILES (its own name), asked for with what the last download of it said (ETag, Last-Modified): (name,
    changed)"""
    name = os.path.basename(urllib.parse.urlparse(url).path)
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", name) or name.startswith("."):
        raise FetchError("an odd file name: %s" % url)
    seen = ix.setdefault("http", {}).get(url) or {}
    path = os.path.join(FILES, name)
    headers = {}
    if os.path.isfile(path):
        if seen.get("etag"):
            headers["If-None-Match"] = seen["etag"]
        if seen.get("modified"):
            headers["If-Modified-Since"] = seen["modified"]
    try:
        with urllib.request.urlopen(_req(url, headers), timeout=TIMEOUT_S) as r:
            data = r.read(FILE_MAX + 1)
            etag, modified = r.headers.get("ETag"), r.headers.get("Last-Modified")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return name, False
        raise FetchError("%s: HTTP %d" % (name, e.code))
    if len(data) > FILE_MAX:
        raise FetchError("%s is too big" % name)
    os.makedirs(FILES, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    ix["http"][url] = {"etag": etag, "modified": modified, "bytes": len(data)}
    log("Downloaded", name, "(%d KB)" % (len(data) // 1024))
    return name, True


def pdf_pages(name, changed, log=log_print, dpi=PAGE_DPI, most=8):
    """The PDF's pages as PNG pictures beside it (name-p1.png ...), drawn again when the PDF changed: [names]"""
    stem = os.path.splitext(name)[0]
    have = sorted((n for n in os.listdir(FILES) if re.fullmatch(re.escape(stem) + r"-p\d+\.png", n)),
                  key=lambda n: int(re.search(r"-p(\d+)\.png$", n).group(1)))
    if have and not changed:
        return have
    if shutil.which("pdftoppm") is None:
        log("No pdftoppm (apt install poppler-utils): the band plan stays a PDF")
        return have
    tmp = os.path.join(FILES, ".pages")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-l", str(most), os.path.join(FILES, name),
                            os.path.join(tmp, "p")], capture_output=True, timeout=300)
        if r.returncode != 0:
            log("pdftoppm:", r.stderr.decode("utf-8", "replace").strip()[:200])
            return have
        out = sorted(os.listdir(tmp), key=lambda n: int(re.search(r"(\d+)\.png$", n).group(1)))
        for old in have:
            os.remove(os.path.join(FILES, old))
        names = []
        for i, n in enumerate(out, 1):
            dest = "%s-p%d.png" % (stem, i)
            os.replace(os.path.join(tmp, n), os.path.join(FILES, dest))
            names.append(dest)
        return names
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tidy(ix):
    """Files no longer listed (last year's maps) go"""
    keep = set()
    for m in ix.get("maps", []):
        keep.update(x for x in (m.get("file"), m.get("thumb_file")) if x)
    for p in ix.get("plans", []):
        keep.add(p.get("file"))
        keep.update(p.get("pages") or [])
    if ix.get("maps_pdf"):
        keep.add(ix["maps_pdf"].get("file"))
    try:
        names = os.listdir(FILES)
    except OSError:
        return
    for n in names:
        if n not in keep and not n.startswith("."):
            os.remove(os.path.join(FILES, n))
    urls = set()
    for m in ix.get("maps", []):
        urls.update(x for x in (m.get("url"), m.get("thumb")) if x)
    for p in ix.get("plans", []):
        urls.add(p.get("url"))
    if ix.get("maps_pdf"):
        urls.add(ix["maps_pdf"].get("url"))
    ix["http"] = {u: v for u, v in (ix.get("http") or {}).items() if u in urls}


def fetch(force=False, log=log_print):
    """The maps and band plans, if the last check is a day old (or force). Returns the index; never raises for a Pi
    without the internet"""
    ix = index()
    now = time.time()
    if not force and ix.get("ok") and now - (ix.get("checked") or 0) < EVERY_S:
        return ix
    try:
        try:
            page, where = get_page(MAPS_PAGE)
            found, pdf, updated = parse_maps(page, where)
        except FetchError as e:
            log("The repeater maps page:", e)
            found, pdf, updated = [], None, None
        if len(found) < 3:              # not the page we know: the files it linked in June 2026
            found = [{"title": t, "url": UP + p + "-scaled.png", "thumb": UP + p + "-400x284.png"} for t, p in KNOWN_MAPS]
            pdf = pdf or KNOWN_MAPS_PDF
            updated = updated or ix.get("maps_updated") or "June 2026"
        maps = []
        for m in found:
            entry = {"title": m["title"], "url": m["url"], "thumb": m.get("thumb")}
            try:
                entry["file"], _ = download(m["url"], ix, log)
            except FILE_ERRORS as e:
                log("Map", m["title"], ":", e)
                continue
            if m.get("thumb"):
                try:
                    entry["thumb_file"], _ = download(m["thumb"], ix, log)
                except FILE_ERRORS:
                    pass
            maps.append(entry)
        if not maps:
            raise FetchError("No map could be downloaded")
        maps_pdf = None
        if pdf:
            try:
                maps_pdf = {"url": pdf, "file": download(pdf, ix, log)[0]}
            except FILE_ERRORS as e:
                log("The maps' PDF:", e)
        try:
            page, where = get_page(PLANS_PAGE)
            p2, pall, all_updated = parse_plans(page, where)
        except FetchError as e:
            log("The band plans page:", e)
            p2 = pall = all_updated = None
        if pall is None:
            all_updated = "June 2026"
        plans = []
        for url, title, kind in ((p2 or KNOWN_PLAN_2M70, "2 m and 70 cm band plan", "2m70"),
                                 (pall or KNOWN_PLAN_ALL, "New Zealand band plan, all bands", "all")):
            try:
                name, changed = download(url, ix, log)
            except FILE_ERRORS as e:
                log("Band plan:", e)
                continue
            plan = {"kind": kind, "title": title, "url": url, "file": name}
            if kind == "2m70":
                plan["pages"] = pdf_pages(name, changed, log)
                year = re.search(r"(20\d\d)", name)
                plan["updated"] = year.group(1) if year else None
            else:
                plan["updated"] = all_updated
            plans.append(plan)
        ix.update(maps=maps, maps_pdf=maps_pdf, maps_updated=updated, plans=plans, checked=now, ok=True, error=None,
                  fetched=now, maps_page=MAPS_PAGE, plans_page=PLANS_PAGE)
        tidy(ix)
        _save(ix)
        log("NZART: %d maps, %d band plans" % (len(maps), len(plans)))
    except (FetchError, urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", None)
        ix.update(checked=now, ok=False, error=("No internet (%s)" % reason) if reason is not None else str(e))
        try:
            _save(ix)
        except OSError:
            pass
        log("NZART:", ix["error"])
    return ix


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="NZART's repeater maps and band plans on the Pi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--force", action="store_true", help="even if checked in the last day")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        ix = fetch(force=a.force)
        return 0 if ix.get("ok") or str(ix.get("error", "")).startswith("No internet") else 1
    ix = index()
    for m in ix.get("maps", []):
        print("map   %-55s %s" % (m["title"], m.get("file")))
    for p in ix.get("plans", []):
        print("plan  %-55s %s %s" % (p["title"], p.get("file"), " ".join(p.get("pages") or [])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
