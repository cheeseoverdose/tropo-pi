# codeplug_store.py - the radio's codeplug backups on the Pi. A backup is the codeplug as the Codeplug Editor and
# RadioFoundry's tools keep it: one flat image, file offset = image address (the EEPROM image at 0, the flash image
# at 0x20000), the regions the editor reads and writes (REGIONS) and 0xFF elsewhere. Each is kept gzipped under the
# radio's chip ID, with what it was taken for. One the same as the newest of that radio is not kept twice: the live
# VFO A record aside, which a read shows as the VFO the radio is on (so turning the VFO doesn't make a backup). The
# newest KEEP of each radio stay.
#
# The bridge backs the codeplug up whenever the radio comes onto the cable, and checks it again every 10 minutes
# (radio_link.py); the panel backs it up before a restore, a firmware update and the editor (tramper_pi.py).

import gzip
import hashlib
import json
import os
import re
import time

DATA = os.environ.get("TRAMPER_PI_DATA") or os.environ.get("TRAMPER_DATA") or "/var/lib/tramper-pi"
ROOT = os.path.join(DATA, "codeplug")
KEEP = 30

IMAGE_SIZE = 0x120000
# The codeplug settings area (Tramper Nav Basic's docs/spec/codeplug-settings.md): settings the radio sets itself and
# keeps in its codeplug too, as the ballistics calculator's and the sound tones
SETTINGS = (0x0E000, 0x0F000)
# What a backup reads and a restore writes: the regions qdmr transfers and the codeplug settings area (tools/cps_client.py
# REGIONS["radio"], the editor's EDITOR_REGIONS)
REGIONS = [(0x00080, 0x06060), (0x07500, 0x0B000), SETTINGS, (0x20000, 0x211A0), (0x9B000, 0xAEE60)]
# The same without the settings area: what the Pi's codeplug editor writes (radio_panel.py)
REGIONS_NOT_SETTINGS = [r for r in REGIONS if r != SETTINGS]
VFO_A = (0x7590, 0x7590 + 56)
GENERAL = 0xE0                  # the radio's name (8 bytes) and DMR ID (8 BCD digits, big endian) (cps_client.py)
BANK0_BITMAP = 0x3780           # channels 1-128; banks 1-7 at 0x9B1B0 + 16 + 128 * 56 apart (cps_client.channel_addr)
BANK_BITMAPS = [BANK0_BITMAP] + [0x9B1B0 + i * (16 + 128 * 56) for i in range(7)]
UID_RE = re.compile(r"^[0-9a-zA-Z_-]{1,40}$")
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{8}$")


class StoreError(Exception):
    pass


def _norm(img):
    """The image with the VFO A record blanked, for telling two backups apart"""
    b = bytearray(img)
    if len(b) >= VFO_A[1]:
        b[VFO_A[0]:VFO_A[1]] = b"\xff" * (VFO_A[1] - VFO_A[0])
    return bytes(b)


def same(a, b):
    return _norm(a) == _norm(b)


def with_settings(img, frm):
    """img with frm's settings area: the radio's own settings as frm holds them"""
    b = bytearray(img)
    s, e = SETTINGS
    if len(b) < e:
        b += b"\xff" * (e - len(b))
    b[s:e] = bytes(frm[s:e]).ljust(e - s, b"\xff")
    return bytes(b)


def summary(img):
    """What a person recognizes a codeplug by: the radio's name, its DMR ID and how many channels"""
    out = {}
    if len(img) >= GENERAL + 12:
        name = bytes(img[GENERAL:GENERAL + 8]).split(b"\xff")[0].split(b"\0")[0].decode("ascii", "replace").strip()
        if name and name.isprintable():
            out["name"] = name
        digits = bytes(img[GENERAL + 8:GENERAL + 12]).hex()
        if digits.isdigit() and int(digits):
            out["dmr_id"] = int(digits)
    n = 0
    for at in BANK_BITMAPS:
        bm = bytes(img[at:at + 16])
        if len(bm) == 16 and bm != b"\xff" * 16:      # erased: no channels there
            n += sum(bin(x).count("1") for x in bm)
    out["channels"] = n
    return out


def _dir(uid):
    if not UID_RE.match(uid or ""):
        raise StoreError("not a radio")
    return os.path.join(ROOT, uid)


def radios():
    """The radios with backups: [uid]"""
    try:
        return sorted(u for u in os.listdir(ROOT) if UID_RE.match(u) and os.path.isdir(os.path.join(ROOT, u)))
    except OSError:
        return []


def backups(uid=None):
    """Backups newest first (one radio's, or every radio's): their .json"""
    out = []
    for u in [uid] if uid else radios():
        try:
            names = os.listdir(_dir(u))
        except (OSError, StoreError):
            continue
        for n in names:
            if n.endswith(".json") and ID_RE.match(n[:-5]):
                try:
                    with open(os.path.join(ROOT, u, n)) as f:
                        m = json.load(f)
                except (OSError, ValueError):
                    continue
                if m.get("id") == n[:-5] and m.get("uid") == u:
                    out.append(m)
    out.sort(key=lambda m: (m.get("time", 0), m["id"]), reverse=True)
    return out


def read(uid, bid):
    """(meta, image bytes) of a backup"""
    if not ID_RE.match(bid or ""):
        raise StoreError("no such backup")
    base = os.path.join(_dir(uid), bid)
    try:
        with open(base + ".json") as f:
            meta = json.load(f)
        with gzip.open(base + ".bin.gz", "rb") as f:
            img = f.read(IMAGE_SIZE * 8)
    except (OSError, ValueError, EOFError):
        raise StoreError("no such backup")
    if hashlib.sha256(img).hexdigest() != meta.get("sha256"):
        raise StoreError("the backup's file is damaged")
    return meta, img


def newest_image(uid):
    """The newest backup's image (a cache for the next read: blocks with the same CRC aren't read again), or None"""
    for m in backups(uid):
        try:
            return read(uid, m["id"])[1]
        except StoreError:
            continue
    return None


def add(uid, img, reason, firmware=None, board=None, keep=KEEP, now=None):
    """Keep img as a backup of radio uid. Returns (meta, True) for a new one, or (the newest's meta, False) when it is
    the same codeplug as the newest (its "checked" time updated)"""
    img = bytes(img)
    if len(img) < VFO_A[1]:
        raise StoreError("not a codeplug image")
    folder = _dir(uid)
    now = time.time() if now is None else now
    for m in backups(uid)[:1]:
        try:
            _, last = read(uid, m["id"])
        except StoreError:
            break
        if same(img, last):
            m["checked"] = now
            _write_meta(folder, m)
            return m, False
    digest = hashlib.sha256(img).hexdigest()
    bid = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)), digest[:8])
    meta = {"id": bid, "uid": uid, "time": now, "checked": now, "reason": reason, "sha256": digest,
            "bytes": len(img), "firmware": firmware, "board": board}
    meta.update(summary(img))
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, bid + ".bin.gz.tmp")
    with gzip.open(tmp, "wb", compresslevel=6) as f:
        f.write(img)
    os.replace(tmp, os.path.join(folder, bid + ".bin.gz"))
    _write_meta(folder, meta)
    for old in backups(uid)[keep:]:
        delete(uid, old["id"])
    return meta, True


def _write_meta(folder, meta):
    tmp = os.path.join(folder, meta["id"] + ".json.tmp")
    with open(tmp, "w") as f:
        json.dump(meta, f, indent=1)
    os.replace(tmp, os.path.join(folder, meta["id"] + ".json"))


def delete(uid, bid):
    if not ID_RE.match(bid or ""):
        raise StoreError("no such backup")
    base = os.path.join(_dir(uid), bid)
    for ext in (".json", ".bin.gz"):
        try:
            os.remove(base + ext)
        except OSError:
            pass
