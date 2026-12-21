# codeplug_edit.py - the Pi's own codeplug editor: the DM-32UV's codeplug, as a backup holds it (codeplug_store.py: one
# flat image, the EEPROM image at file offset 0 and the flash image at 0x20000), read as the radio's name and DMR ID,
# its channels, zones, contacts and RX group lists, and changed record by record in a working copy that the panel then
# writes to the radio (radio_panel.py: a restore of it, after a backup).
#
# The layout is RadioFoundry's open-firmware codeplug (Tramper Nav Basic's docs/spec/open-firmware-cps.md 7). Records
# are written as the radio's own editor writes them (core/codeplug/codeplug.c): a new channel starts from the blank
# record a CPS writes, and of a record that exists only the fields edited here change; every other byte stays as it
# was. Names are ASCII here (a macron is written without: Ngāruawāhia as Ngaruawahia), as the radio shows them.

import gzip
import hashlib
import json
import os
import time
import unicodedata

import codeplug_store

FLASH = 0x20000                 # the flash image's place in the file (codeplug_store's flat image)
GENERAL = 0x00E0                # the radio's name (8 bytes) and DMR ID (8 BCD digits, big endian)
NAME_LEN, RADIO_NAME_LEN = 16, 8

CH_MAX, CH_PER_BANK, CH_SIZE = 1024, 128, 56
BANK0 = 0x3780                  # bank 0's in-use bitmap; its channels after it. Banks 1-7 in the flash image
BANK1 = FLASH + 0x7B1B0
BANK_STRIDE = 16 + CH_PER_BANK * CH_SIZE
CH_RX, CH_TX, CH_MODE, CH_POWER, CH_TOT = 0x10, 0x14, 0x18, 0x19, 0x1B
CH_RX_TONE, CH_TX_TONE, CH_LFLAG1, CH_DMR_ID, CH_SFR_B = 0x20, 0x22, 0x26, 0x27, 0x2A
CH_LIST, CH_CC, CH_CONTACT, CH_FLAG2, CH_FLAG4 = 0x2B, 0x2C, 0x2E, 0x31, 0x33
FLAG2_TS2 = 0x40
FLAG4_VOX, FLAG4_ZONE_SKIP, FLAG4_ALL_SKIP, FLAG4_RX_ONLY, FLAG4_25K = 0x40, 0x20, 0x10, 0x04, 0x02
LFLAG1_DMO = 0x04
SFRB_TONE_BURST, SFRB_BAD_CRC_MASK = 0x40, 0x30

ZONES, ZONE_LEN = 68, 80
ZONE_BITMAP, ZONE_DATA, ZONE_LAYOUT = 0x8010, 0x8030, 0x806F
LUCZ = 0x6000                   # "LUCZ", then each zone slot's last used channel (an index within the zone)

CONTACTS, CONTACT_SIZE = 1024, 24
CONTACT_BASE = FLASH + 0x87620
LISTS, LIST_LEN, LIST_SIZE = 76, 32, 80
LIST_COUNTS, LIST_BASE = FLASH + 0x8D620, FLASH + 0x8D6A0
CONTACT_TYPES = ("group", "private", "all")
ALL_CALL_ID = 0xFFFFFF

# The DM-32UV: its five power levels (boards/dm32/board.c; the top one is 9 W on VHF) and its bands. It transmits on
# 136-174 and 400-480 MHz, and receives a little wider
POWER_NAMES = ("0.5 W", "1 W", "2.5 W", "5 W", "8 W")
POWER_COUNT = len(POWER_NAMES)
TX_BANDS = ((136000000, 174000000), (400000000, 480000000))
RX_RANGE = (65000000, 740000000)
HAM_BANDS = ((144000000, 148000000), (430000000, 440000000))      # New Zealand's 2 m and 70 cm
CTCSS = (67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9, 114.8,
         118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 150.0, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9, 171.3,
         173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1,
         233.6, 241.8, 250.3, 254.1)
DCS = (23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74, 114, 115, 116, 122, 125, 131, 132, 134, 143,
       145, 152, 155, 156, 162, 165, 172, 174, 205, 212, 223, 225, 226, 243, 244, 245, 246, 251, 252, 255, 261, 263,
       265, 266, 271, 274, 306, 311, 315, 325, 331, 332, 343, 346, 351, 356, 364, 365, 371, 411, 412, 413, 423, 431,
       432, 445, 446, 452, 454, 455, 462, 464, 465, 466, 503, 506, 516, 523, 526, 532, 546, 565, 606, 612, 624, 627,
       631, 632, 654, 662, 664, 703, 712, 723, 731, 732, 734, 743, 754)


class EditError(ValueError):
    pass


# --- fields ---
def _le16(b, at):
    return b[at] | b[at + 1] << 8


def _put16(b, at, v):
    b[at], b[at + 1] = v & 0xFF, v >> 8 & 0xFF


def _bcd(word, digits):
    v = 0
    for i in range(digits - 1, -1, -1):
        d = word >> 4 * i & 15
        if d > 9:
            return None
        v = v * 10 + d
    return v


def _to_bcd(v, digits):
    w = 0
    for i in range(digits):
        w |= v % 10 << 4 * i
        v //= 10
    return w


def freq(b, at):
    """A frequency field: BCD of 10 Hz units as a LE word. None when it isn't one"""
    v = _bcd(int.from_bytes(b[at:at + 4], "little"), 8)
    return v * 10 if v else None


def put_freq(b, at, hz):
    b[at:at + 4] = _to_bcd(hz // 10, 8).to_bytes(4, "little")


def bcd_id(b, at):
    v = _bcd(int.from_bytes(b[at:at + 4], "big"), 8)
    return v or 0


def put_bcd_id(b, at, v):
    b[at:at + 4] = _to_bcd(v, 8).to_bytes(4, "big")


def tone(word):
    """A tone field as text: "" none, "88.5" CTCSS, "D023N" or "D023I" DCS. Anything malformed reads as none"""
    if word in (0, 0xFFFF):
        return ""
    if word & 0x8000:
        digits = [word >> 8 & 15, word >> 4 & 15, word & 15]
        if max(digits) > 7:
            return ""
        return "D%d%d%d%s" % (*digits, "I" if word & 0x4000 else "N")
    if word & 0x4000:
        return ""
    tenths = _bcd(word, 4)
    if tenths is None or not 300 <= tenths <= 3000:
        return ""
    return "%.1f" % (tenths / 10)


def tone_word(text):
    t = str(text or "").strip().upper()
    if t in ("", "NONE", "OFF"):
        return 0xFFFF
    if t.startswith("D"):
        inv = t.endswith("I")
        code = t[1:].rstrip("NI")
        if len(code) != 3 or not code.isdigit() or max(code) > "7" or int(code) not in DCS:
            raise EditError("%s isn't a DCS code (D023N, D754I and the like)" % text)
        return 0x8000 | (0x4000 if inv else 0) | int(code, 16)
    try:
        hz = float(t)
    except ValueError:
        raise EditError("%s isn't a tone: a CTCSS tone in Hz (88.5) or a DCS code (D023N)" % text)
    if round(hz, 1) not in CTCSS:
        raise EditError("%s Hz isn't one of the CTCSS tones" % text)
    return _to_bcd(int(round(hz * 10)), 4)


def name_of(b, at, n=NAME_LEN):
    raw = bytes(b[at:at + n])
    for stop in (b"\xff", b"\0"):
        raw = raw.split(stop)[0]
    return raw.decode("latin-1")


def clean_name(text, n=NAME_LEN, what="The name"):
    """A name as the radio holds it: ASCII, macrons and other accents left off, n characters at most"""
    t = unicodedata.normalize("NFKD", str(text or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).strip()
    t = t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u2013", "-").replace("\u2014", "-")
    if not t:
        raise EditError("%s can't be empty" % what)
    bad = sorted({c for c in t if not " " <= c <= "~"})
    if bad:
        raise EditError("%s can't hold %s: letters, numbers and signs only" % (what, " ".join(bad)))
    if len(t) > n:
        raise EditError("%s is %d characters: %d at most" % (what, len(t), n))
    return t


def put_name(b, at, text, n=NAME_LEN):
    raw = text.encode("ascii")
    b[at:at + n] = raw + b"\xff" * (n - len(raw))


def power_of(byte):
    """The power byte as the radio reads it (qdmr's 10-step scale spread over its five levels): None for the radio's
    own power setting, else the level 0-4"""
    if byte == 0:
        return None
    step = min((byte - 1) & 0xFF, 9)
    return (step * (POWER_COUNT - 1) + 4) // 9


def power_byte(level):
    return 0 if level is None else (level * 9 + (POWER_COUNT - 1) // 2) // (POWER_COUNT - 1) + 1


# --- where the records are ---
def channel_at(n):
    """(bitmap, bit, record) of channel n (1-1024)"""
    i = n - 1
    bank = i // CH_PER_BANK
    bitmap = BANK0 if bank == 0 else BANK1 + (bank - 1) * BANK_STRIDE
    k = i % CH_PER_BANK
    return bitmap + k // 8, 1 << k % 8, bitmap + 16 + k * CH_SIZE


def _bank_erased(img, n):
    bitmap = BANK0 if n <= CH_PER_BANK else BANK1 + ((n - 1) // CH_PER_BANK - 1) * BANK_STRIDE
    return bytes(img[bitmap:bitmap + 16]) == b"\xff" * 16


def zone_record(img):
    """A zone record's size: the 80-channel layout, or the old 16-channel one (the byte at 0x806F, as the radio)"""
    return NAME_LEN + 2 * (80 if img[ZONE_LAYOUT] <= 4 else 16)


# --- reading ---
def read_channel(img, n):
    bm, bit, at = channel_at(n)
    if not img[bm] & bit or _bank_erased(img, n):
        return None
    r = img[at:at + CH_SIZE]
    rx, tx = freq(r, CH_RX), freq(r, CH_TX)
    if rx is None or tx is None:
        return None
    return {"n": n, "name": name_of(r, 0), "rx_hz": rx, "tx_hz": tx, "mode": "dmr" if r[CH_MODE] == 1 else "fm",
            "power": power_of(r[CH_POWER]), "tot": r[CH_TOT] * 15, "rx_tone": tone(_le16(r, CH_RX_TONE)),
            "tx_tone": tone(_le16(r, CH_TX_TONE)), "wide": bool(r[CH_FLAG4] & FLAG4_25K), "cc": r[CH_CC] & 15,
            "ts": 2 if r[CH_FLAG2] & FLAG2_TS2 else 1, "contact": _le16(r, CH_CONTACT), "list": r[CH_LIST],
            "rx_only": bool(r[CH_FLAG4] & FLAG4_RX_ONLY), "skip": bool(r[CH_FLAG4] & FLAG4_ZONE_SKIP),
            "vox": bool(r[CH_FLAG4] & FLAG4_VOX), "dmo": bool(r[CH_LFLAG1] & LFLAG1_DMO),
            "burst": r[CH_SFR_B] != 0xFF and bool(r[CH_SFR_B] & SFRB_TONE_BURST)}


def read_zones(img):
    size = zone_record(img)
    out = []
    for slot in range(ZONES):
        if not img[ZONE_BITMAP + slot // 8] & 1 << slot % 8:
            continue
        at = ZONE_DATA + slot * size
        if img[at] in (0x00, 0xFF):
            continue
        chans = []
        for i in range((size - NAME_LEN) // 2):
            c = _le16(img, at + NAME_LEN + 2 * i)
            if c == 0 or c == 0xFFFF:
                break
            chans.append(c)
        out.append({"slot": slot, "name": name_of(img, at), "channels": chans})
    return out


def read_contact(img, n):
    at = CONTACT_BASE + (n - 1) * CONTACT_SIZE
    r = img[at:at + CONTACT_SIZE]
    if r[0] == 0xFF or r[0x14] > 2:
        return None
    kind = CONTACT_TYPES[r[0x14]]
    cid = ALL_CALL_ID if kind == "all" else bcd_id(r, 0x10)
    if not cid:
        return None
    ts = 0 if r[0x17] == 0xFF or r[0x17] & 1 else 2 if r[0x17] & 2 else 1
    return {"n": n, "name": name_of(r, 0), "id": cid, "type": kind, "ts": ts}


def read_list(img, n):
    count = img[LIST_COUNTS + n - 1]
    if count in (0, 0xFF):
        return None
    at = LIST_BASE + (n - 1) * LIST_SIZE
    members = []
    for i in range(min(count - 1, LIST_LEN)):
        c = _le16(img, at + NAME_LEN + 2 * i)
        if c == 0 or c > CONTACTS:
            break
        members.append(c)
    return {"n": n, "name": name_of(img, at), "contacts": members}


def decode(img):
    """The codeplug as the page shows it"""
    img = bytes(img)
    return {"general": {"name": name_of(img, GENERAL, RADIO_NAME_LEN), "dmr_id": bcd_id(img, GENERAL + 8)},
            "channels": [c for c in (read_channel(img, n) for n in range(1, CH_MAX + 1)) if c],
            "zones": read_zones(img),
            "contacts": [c for c in (read_contact(img, n) for n in range(1, CONTACTS + 1)) if c],
            "lists": [g for g in (read_list(img, n) for n in range(1, LISTS + 1)) if g],
            "radio": {"power": POWER_NAMES, "channels": CH_MAX, "zones": ZONES, "zone_len": ZONE_LEN,
                      "contacts": CONTACTS, "lists": LISTS, "list_len": LIST_LEN, "ctcss": CTCSS, "dcs": DCS,
                      "ham": HAM_BANDS}}


# --- checking what the page sends ---
def _int(v, what, lo, hi):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise EditError("%s: a whole number, please" % what)
    if not lo <= n <= hi:
        raise EditError("%s: %d to %d" % (what, lo, hi))
    return n


def _hz(v, what):
    """Hz from the page (it sends Hz), on the 10 Hz grid the codeplug keeps"""
    try:
        hz = int(round(float(v) / 10)) * 10
    except (TypeError, ValueError):
        raise EditError("%s: a frequency, please" % what)
    return hz


def in_band(hz, bands):
    return any(lo <= hz <= hi for lo, hi in bands)


def check_channel(c, contacts=(), lists=()):
    """A channel from the page, checked: the fields the record holds"""
    out = {"name": clean_name(c.get("name"), what="The channel's name"),
           "rx_hz": _hz(c.get("rx_hz"), "Receive frequency"), "mode": "dmr" if c.get("mode") == "dmr" else "fm"}
    out["tx_hz"] = _hz(c.get("tx_hz") or out["rx_hz"], "Transmit frequency")
    if not RX_RANGE[0] <= out["rx_hz"] <= RX_RANGE[1]:
        raise EditError("Receive frequency: the radio receives %d-%d MHz" % (RX_RANGE[0] // 10 ** 6,
                                                                              RX_RANGE[1] // 10 ** 6))
    out["rx_only"] = bool(c.get("rx_only"))
    if not out["rx_only"] and not in_band(out["tx_hz"], TX_BANDS):
        raise EditError("Transmit frequency: the radio sends on 136-174 and 400-480 MHz only (tick Receive only for "
                        "a channel it only listens on)")
    if out["mode"] == "dmr" and not in_band(out["rx_hz"], TX_BANDS):
        raise EditError("A DMR channel is on 136-174 or 400-480 MHz")
    p = c.get("power")
    out["power"] = None if p in (None, "", "radio") else _int(p, "Power", 0, POWER_COUNT - 1)
    out["tot"] = _int(c.get("tot") or 0, "Time-out", 0, 255 * 15)
    out["rx_tone"] = tone(tone_word(c.get("rx_tone")))
    out["tx_tone"] = tone(tone_word(c.get("tx_tone")))
    out["wide"] = bool(c.get("wide"))
    out["cc"] = _int(c.get("cc") or 0, "Colour code", 0, 15)
    out["ts"] = 2 if str(c.get("ts")) == "2" else 1
    out["contact"] = _int(c.get("contact") or 0, "Contact", 0, CONTACTS)
    out["list"] = _int(c.get("list") or 0, "RX group list", 0, LISTS)
    if out["contact"] and out["contact"] not in contacts:
        raise EditError("Contact %d doesn't exist" % out["contact"])
    if out["list"] and out["list"] not in lists:
        raise EditError("RX group list %d doesn't exist" % out["list"])
    for k in ("skip", "vox", "dmo", "burst"):
        out[k] = bool(c.get(k))
    return out


# --- writing ---
def blank_channel():
    """What a CPS writes for a channel with nothing set (codeplug.c blank_channel)"""
    r = bytearray(CH_SIZE)
    r[0:NAME_LEN] = b"\xff" * NAME_LEN
    _put16(r, CH_RX_TONE, 0xFFFF)
    _put16(r, CH_TX_TONE, 0xFFFF)
    r[CH_DMR_ID + 1] = 0x16
    return r


def write_channel(img, n, c):
    """Channel n as c (check_channel's fields): a record that exists keeps every byte this doesn't set"""
    bm, bit, at = channel_at(n)
    if _bank_erased(img, n):
        bitmap = bm - (n - 1) % CH_PER_BANK // 8
        img[bitmap:bitmap + 16] = bytes(16)          # an erased bank: its bitmap cleared before the first channel
    r = img[at:at + CH_SIZE]
    if not img[bm] & bit or freq(r, CH_RX) is None:
        r = blank_channel()
    put_name(r, 0, c["name"])
    put_freq(r, CH_RX, c["rx_hz"])
    put_freq(r, CH_TX, c["tx_hz"])
    r[CH_MODE] = 1 if c["mode"] == "dmr" else 0
    r[CH_POWER] = power_byte(c["power"])
    r[CH_TOT] = min(255, (c["tot"] + 14) // 15)
    _put16(r, CH_RX_TONE, tone_word(c["rx_tone"]))
    _put16(r, CH_TX_TONE, tone_word(c["tx_tone"]))
    skip = FLAG4_ZONE_SKIP | FLAG4_ALL_SKIP if c["skip"] else 0
    r[CH_FLAG4] = (r[CH_FLAG4] & ~(FLAG4_VOX | FLAG4_ZONE_SKIP | FLAG4_ALL_SKIP | FLAG4_RX_ONLY | FLAG4_25K) |
                   (FLAG4_VOX if c["vox"] else 0) | skip | (FLAG4_RX_ONLY if c["rx_only"] else 0) |
                   (FLAG4_25K if c["wide"] else 0)) & 0xFF
    r[CH_FLAG2] = (r[CH_FLAG2] & ~FLAG2_TS2 | (FLAG2_TS2 if c["ts"] == 2 else 0)) & 0xFF
    r[CH_CC] = c["cc"]
    _put16(r, CH_CONTACT, c["contact"])
    r[CH_LIST] = c["list"]
    r[CH_LFLAG1] = (r[CH_LFLAG1] & ~LFLAG1_DMO | (LFLAG1_DMO if c["dmo"] else 0)) & 0xFF
    # SFR byte B: the tone burst; its bad-CRC bits always written, so the byte is never 0xFF (which reads as unset)
    sfr = r[CH_SFR_B] if r[CH_SFR_B] != 0xFF else 0
    r[CH_SFR_B] = (sfr & ~SFRB_TONE_BURST | (SFRB_TONE_BURST if c["burst"] else 0)) & 0xFF
    if r[CH_SFR_B] & SFRB_BAD_CRC_MASK not in (0x00, 0x20):
        r[CH_SFR_B] &= ~SFRB_BAD_CRC_MASK & 0xFF
    img[at:at + CH_SIZE] = r
    img[bm] |= bit


def delete_channel(img, n):
    bm, bit, _ = channel_at(n)
    if not _bank_erased(img, n):
        img[bm] &= ~bit & 0xFF


def write_zone(img, slot, name, channels):
    """A zone in its slot, in the 80-channel layout (an old 16-channel table is rewritten whole first)"""
    if zone_record(img) != NAME_LEN + 2 * ZONE_LEN:
        old = read_zones(img)
        img[ZONE_DATA:ZONE_DATA + ZONES * (NAME_LEN + 2 * ZONE_LEN)] = bytes(ZONES * (NAME_LEN + 2 * ZONE_LEN))
        img[ZONE_BITMAP:ZONE_BITMAP + 32] = bytes(32)
        for z in old:
            write_zone(img, z["slot"], z["name"], z["channels"])
    size = NAME_LEN + 2 * ZONE_LEN
    at = ZONE_DATA + slot * size
    r = bytearray(size)
    put_name(r, 0, name)
    for i, c in enumerate(channels[:ZONE_LEN]):
        _put16(r, NAME_LEN + 2 * i, c)
    if bytes(img[at:at + size]) != bytes(r):
        img[at:at + size] = r
        if bytes(img[LUCZ:LUCZ + 4]) == b"LUCZ":
            img[LUCZ + 4 + slot] = 0            # its last used channel: the first again
    if bytes(img[ZONE_BITMAP:ZONE_BITMAP + 32]) == b"\xff" * 32:
        img[ZONE_BITMAP:ZONE_BITMAP + 32] = bytes(32)   # erased: nothing in use yet
    img[ZONE_BITMAP + slot // 8] |= 1 << slot % 8


def delete_zone(img, slot):
    img[ZONE_BITMAP + slot // 8] &= ~(1 << slot % 8) & 0xFF


def write_contact(img, n, name, cid, kind, ts):
    at = CONTACT_BASE + (n - 1) * CONTACT_SIZE
    r = bytearray(CONTACT_SIZE)
    put_name(r, 0, name)
    put_bcd_id(r, 0x10, ALL_CALL_ID if kind == "all" else cid)
    r[0x14] = CONTACT_TYPES.index(kind)
    r[0x17] = 0x01 if not ts else (ts - 1) << 1
    old = img[at:at + CONTACT_SIZE]
    if old[0] != 0xFF:
        r[0x15:0x17] = old[0x15:0x17]           # the vendor's ring fields, as they were
    img[at:at + CONTACT_SIZE] = r


def delete_contact(img, n):
    at = CONTACT_BASE + (n - 1) * CONTACT_SIZE
    img[at:at + CONTACT_SIZE] = b"\xff" * CONTACT_SIZE


def write_list(img, n, name, members):
    at = LIST_BASE + (n - 1) * LIST_SIZE
    r = bytearray(LIST_SIZE)
    put_name(r, 0, name)
    for i, c in enumerate(members[:LIST_LEN]):
        _put16(r, NAME_LEN + 2 * i, c)
    img[at:at + LIST_SIZE] = r
    if bytes(img[LIST_COUNTS:LIST_COUNTS + LISTS]) == b"\xff" * LISTS:
        img[LIST_COUNTS:LIST_COUNTS + LISTS] = bytes(LISTS)
    img[LIST_COUNTS + n - 1] = len(members[:LIST_LEN]) + 1


def delete_list(img, n):
    img[LIST_COUNTS + n - 1] = 0


# --- the editor's operations: each checks, changes the image, and keeps the references whole ---
class Editor:
    """Edits on an image (a bytearray), as the page asks for them"""

    def __init__(self, img):
        self.img = bytearray(img)

    def model(self):
        return decode(self.img)

    def _contacts(self):
        return {c["n"] for c in self.model()["contacts"]}

    def _lists(self):
        return {g["n"] for g in self.model()["lists"]}

    def general(self, g):
        name = clean_name(g.get("name"), RADIO_NAME_LEN, "The radio's name")
        did = _int(g.get("dmr_id") or 0, "DMR ID", 0, 16776415)
        put_name(self.img, GENERAL, name, RADIO_NAME_LEN)
        put_bcd_id(self.img, GENERAL + 8, did)

    def channel(self, c):
        """Set channel c["n"], or a new one in the first free number. -> its number"""
        n = c.get("n")
        fields = check_channel(c, self._contacts(), self._lists())
        if n in (None, "", 0):
            used = {x["n"] for x in self.model()["channels"]}
            n = next((k for k in range(1, CH_MAX + 1) if k not in used), None)
            if n is None:
                raise EditError("The codeplug holds %d channels: delete one first" % CH_MAX)
        n = _int(n, "Channel number", 1, CH_MAX)
        write_channel(self.img, n, fields)
        return n

    def delete_channel(self, n):
        n = _int(n, "Channel number", 1, CH_MAX)
        for z in read_zones(self.img):
            if n in z["channels"]:
                write_zone(self.img, z["slot"], z["name"], [c for c in z["channels"] if c != n])
        delete_channel(self.img, n)

    def zone(self, z):
        """Set zone z["slot"], or a new one in the first free slot. -> its slot"""
        name = clean_name(z.get("name"), what="The zone's name")
        chans = [int(c) for c in z.get("channels") or []]
        if len(chans) > ZONE_LEN:
            raise EditError("A zone holds %d channels at most" % ZONE_LEN)
        have = {c["n"] for c in self.model()["channels"]}
        missing = [c for c in chans if c not in have]
        if missing:
            raise EditError("Channel %d doesn't exist" % missing[0])
        if len(set(chans)) != len(chans):
            raise EditError("A channel is in the zone twice")
        slot = z.get("slot")
        taken = {x["slot"] for x in read_zones(self.img)}
        if slot in (None, ""):
            slot = next((k for k in range(ZONES) if k not in taken), None)
            if slot is None:
                raise EditError("The codeplug holds %d zones: delete one first" % ZONES)
        slot = _int(slot, "Zone", 0, ZONES - 1)
        write_zone(self.img, slot, name, chans)
        return slot

    def delete_zone(self, slot):
        delete_zone(self.img, _int(slot, "Zone", 0, ZONES - 1))

    def move_zone(self, slot, by):
        """A zone one place up or down the radio's list: it swaps slots with its neighbour"""
        zones = read_zones(self.img)
        at = next((i for i, z in enumerate(zones) if z["slot"] == slot), None)
        if at is None:
            raise EditError("No such zone")
        to = at + (1 if by > 0 else -1)
        if not 0 <= to < len(zones):
            return slot
        a, b = zones[at], zones[to]
        write_zone(self.img, b["slot"], a["name"], a["channels"])
        write_zone(self.img, a["slot"], b["name"], b["channels"])
        return b["slot"]

    def contact(self, c):
        name = clean_name(c.get("name"), what="The contact's name")
        kind = c.get("type") if c.get("type") in CONTACT_TYPES else "group"
        cid = ALL_CALL_ID if kind == "all" else _int(c.get("id"), "Talkgroup or DMR ID", 1, 16776415)
        ts = _int(c.get("ts") or 0, "Timeslot", 0, 2)
        n = c.get("n")
        if n in (None, "", 0):
            used = self._contacts()
            n = next((k for k in range(1, CONTACTS + 1) if k not in used), None)
            if n is None:
                raise EditError("The codeplug holds %d contacts: delete one first" % CONTACTS)
        n = _int(n, "Contact number", 1, CONTACTS)
        write_contact(self.img, n, name, cid, kind, ts)
        return n

    def delete_contact(self, n):
        n = _int(n, "Contact number", 1, CONTACTS)
        for g in self.model()["lists"]:
            if n in g["contacts"]:
                write_list(self.img, g["n"], g["name"], [c for c in g["contacts"] if c != n])
        for ch in self.model()["channels"]:
            if ch["contact"] == n:
                _, _, at = channel_at(ch["n"])
                _put16(self.img, at + CH_CONTACT, 0)
        delete_contact(self.img, n)

    def group_list(self, g):
        name = clean_name(g.get("name"), what="The list's name")
        members = [int(c) for c in g.get("contacts") or []]
        if len(members) > LIST_LEN:
            raise EditError("An RX group list holds %d contacts at most" % LIST_LEN)
        have = self._contacts()
        missing = [c for c in members if c not in have]
        if missing:
            raise EditError("Contact %d doesn't exist" % missing[0])
        n = g.get("n")
        if n in (None, "", 0):
            used = self._lists()
            n = next((k for k in range(1, LISTS + 1) if k not in used), None)
            if n is None:
                raise EditError("The codeplug holds %d RX group lists: delete one first" % LISTS)
        n = _int(n, "List number", 1, LISTS)
        write_list(self.img, n, name, members)
        return n

    def delete_list(self, n):
        n = _int(n, "List number", 1, LISTS)
        for ch in self.model()["channels"]:
            if ch["list"] == n:
                _, _, at = channel_at(ch["n"])
                self.img[at + CH_LIST] = 0
        delete_list(self.img, n)


def changes(base, now):
    """What differs between two decoded codeplugs: {"channels": [added, changed, deleted], ...} and a total"""
    def keyed(items, key):
        return {x[key]: x for x in items}
    out, total = {}, 0
    for kind, key in (("channels", "n"), ("zones", "slot"), ("contacts", "n"), ("lists", "n")):
        a, b = keyed(base[kind], key), keyed(now[kind], key)
        added = sum(1 for k in b if k not in a)
        deleted = sum(1 for k in a if k not in b)
        changed = sum(1 for k in b if k in a and a[k] != b[k])
        out[kind] = [added, changed, deleted]
        total += added + changed + deleted
    out["general"] = int(base["general"] != now["general"])
    out["total"] = total + out["general"]
    return out


# --- the working copy: one per radio, beside its backups ---
def _paths(uid):
    folder = codeplug_store._dir(uid)
    return os.path.join(folder, "edit.json"), os.path.join(folder, "edit.bin.gz")


def working(uid):
    """(meta, image) of the radio's working copy, or (None, None)"""
    meta_path, img_path = _paths(uid)
    try:
        with open(meta_path) as f:
            meta = json.load(f)
        with gzip.open(img_path, "rb") as f:
            img = f.read(codeplug_store.IMAGE_SIZE * 2)
    except (OSError, ValueError, EOFError):
        return None, None
    if hashlib.sha256(img).hexdigest() != meta.get("sha256"):
        return None, None
    return meta, img


def save(uid, img, base, now=None):
    """The working copy kept: base is the backup it started from"""
    meta_path, img_path = _paths(uid)
    os.makedirs(os.path.dirname(meta_path), exist_ok=True)
    img = bytes(img)
    meta = {"uid": uid, "base": base, "time": time.time() if now is None else now,
            "sha256": hashlib.sha256(img).hexdigest()}
    with gzip.open(img_path + ".tmp", "wb", compresslevel=6) as f:
        f.write(img)
    os.replace(img_path + ".tmp", img_path)
    with open(meta_path + ".tmp", "w") as f:
        json.dump(meta, f)
    os.replace(meta_path + ".tmp", meta_path)
    return meta


def discard(uid):
    for p in _paths(uid):
        try:
            os.remove(p)
        except OSError:
            pass
