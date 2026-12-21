# mail_format.py - an email as it goes over the radio between your field station and your home station: its header
# and text packed with deflate and a short dictionary both ends hold, its photos as WebP, its other files packed with
# deflate. Pure functions: mail_link.py sends these in pieces, mail_filter.py and the panel make them.
#
# The format, version 1 (published: pi/README.md, Mail). An email is one block of bytes:
#
#   "M1"                    the format and its version
#   u16 n, then n bytes     the header and the text: raw DEFLATE (RFC 1951) with DICT below as the preset dictionary,
#                           of UTF-8 lines "From: Name <address>", "To: address, address", "Subject: ...",
#                           "Date: <unix seconds>", "More: <characters still at home>", "Approve: 1" (add the
#                           addresses written to to the approved list), "Note: ..." (an attachment that didn't come),
#                           then an empty line and the text
#   u8 count, then each     an attachment: its kind ("P" a photo, WebP; "F" any other file, raw DEFLATE), u8 n and its
#                           name (n bytes, UTF-8), u16 n and its data (n bytes)
#
# Numbers are big endian. Nothing is encrypted: anyone listening can read it with this description.

import re
import struct
import zlib

MAGIC = b"M1"
PIECE = 232                 # bytes of an email in one frame (mail_link.py): a frame of 260 bytes, under the radio's 328
FRAME_HEAD = 14             # mail_link.py's header in a piece's frame
AX25_HEAD = 16              # two addresses, the control byte and the PID
TEXT_MAX = 1500             # characters of an email's text that go at once; the rest waits at home
FILE_MAX = 5 * 1024         # a file other than a photo, packed
EMAIL_AIR_S = 60.0          # one email on the air, all told
CHECKIN_AIR_S = 150.0       # one station's frames in one check-in: 2.5 minutes, the most the owner allows
NAME_MAX = 60

# Words and phrases emails between family and friends use, for the deflate dictionary: a short email shrinks more
# with it. Both ends hold the same; the most likely near the end.
DICT = (b"Forwarded message Original message Sent from my iPhone Sent from my phone Get Outlook "
        b"tramp trip walk track hut river crossing bridge swing bridge car park road end summit ridge saddle bush "
        b"weather forecast rain wind snow ice fine sunny cloud showers heavy gale warning flood high low "
        b"degrees km hours minutes metres o'clock am pm "
        b"Monday Tuesday Wednesday Thursday Friday Saturday Sunday tomorrow today tonight yesterday "
        b"morning afternoon evening night week weekend "
        b"please let me know if you have been would could should can't don't I'm it's that's there here "
        b"how are you doing all good safe okay ok back out by when where what who why "
        b"Hi Hello Dear Thanks thank you Cheers Love love you xx see you soon Mum Dad "
        b"the and to of a in is that it for on with be at this are we your from was our just get got not have will ")

ATT_PHOTO, ATT_FILE = b"P", b"F"
ADDR_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


class FormatError(ValueError):
    pass


def deflate(data, zdict=None):
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, *([zdict] if zdict else []))
    return c.compress(data) + c.flush()


def inflate(data, zdict=None, limit=1 << 20):
    d = zlib.decompressobj(-15, *([zdict] if zdict else []))
    try:
        out = d.decompress(data, limit)
    except zlib.error as ex:
        raise FormatError("damaged: %s" % ex)
    if d.unconsumed_tail:
        raise FormatError("too big when unpacked")
    return out


def clean_name(name):
    """A file's name as it travels: no folders, no control characters, at most NAME_MAX bytes of UTF-8"""
    name = re.sub(r"[\x00-\x1f/\\]", "_", str(name or "").strip()).lstrip(".") or "file"
    while len(name.encode("utf-8")) > NAME_MAX:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:-1] + dot + ext) if dot and len(ext) < 10 and stem else name[:-1]
    return name


def norm_addr(text):
    """An email address on its own, lower case; ValueError if it isn't one"""
    a = str(text or "").strip()
    m = re.search(r"<([^<>]+)>", a)
    if m:
        a = m.group(1).strip()
    if not ADDR_RE.match(a):
        raise ValueError("%s isn't an email address" % (text or "That"))
    return a.lower()


def parse_addrs(text):
    """The To field: addresses split at commas or semicolons, each checked, no repeats"""
    out = []
    for part in re.split(r"[,;]", str(text or "")):
        if part.strip():
            a = norm_addr(part)
            if a not in out:
                out.append(a)
    if not out:
        raise ValueError("Who is it to? An email address, like name@example.com")
    return out


def pack(email):
    """email: {"from", "to" (list), "subject", "date", "more", "approve", "notes" (list), "text", "atts": [{"name",
    "kind": "photo"|"file", "data": the bytes as they travel (WebP, or the file deflated)}]} -> bytes"""
    lines = []
    if email.get("from"):
        lines.append("From: " + email["from"])
    if email.get("to"):
        lines.append("To: " + ", ".join(email["to"]))
    lines.append("Subject: " + (email.get("subject") or ""))
    if email.get("date"):
        lines.append("Date: %d" % int(email["date"]))
    if email.get("more"):
        lines.append("More: %d" % int(email["more"]))
    if email.get("approve"):
        lines.append("Approve: 1")
    for n in email.get("notes") or ():
        lines.append("Note: " + n.replace("\n", " "))
    head = ("\n".join(l.replace("\r", "") for l in lines) + "\n\n" + (email.get("text") or "")).encode("utf-8")
    hz = deflate(head, DICT)
    if len(hz) > 0xFFFF:
        raise FormatError("the text is too long")
    out = [MAGIC, struct.pack(">H", len(hz)), hz]
    atts = email.get("atts") or []
    if len(atts) > 20:
        raise FormatError("too many attachments")
    out.append(bytes([len(atts)]))
    for a in atts:
        name = clean_name(a["name"]).encode("utf-8")
        data = bytes(a["data"])
        if len(data) > 0xFFFF:
            raise FormatError("%s is too big" % a["name"])
        out += [ATT_PHOTO if a["kind"] == "photo" else ATT_FILE, bytes([len(name)]), name, struct.pack(">H", len(data)),
                data]
    return b"".join(out)


def unpack(blob):
    """bytes -> the email as pack() takes it ("to" a list, "date" and "more" numbers); FormatError if it isn't one"""
    b = bytes(blob)
    if b[:2] != MAGIC or len(b) < 5:
        raise FormatError("not an email in this format")
    n = struct.unpack_from(">H", b, 2)[0]
    at = 4 + n
    if at + 1 > len(b):
        raise FormatError("cut short")
    head = inflate(b[4:at], DICT).decode("utf-8", "replace")
    top, _, text = head.partition("\n\n")
    e = {"from": "", "to": [], "subject": "", "date": 0, "more": 0, "approve": False, "notes": [], "text": text,
         "atts": []}
    for line in top.split("\n"):
        k, _, v = line.partition(": ")
        if k == "From":
            e["from"] = v
        elif k == "To":
            e["to"] = [a.strip() for a in v.split(",") if a.strip()]
        elif k == "Subject":
            e["subject"] = v
        elif k == "Date" and v.isdigit():
            e["date"] = int(v)
        elif k == "More" and v.isdigit():
            e["more"] = int(v)
        elif k == "Approve":
            e["approve"] = v == "1"
        elif k == "Note":
            e["notes"].append(v)
    count = b[at]
    at += 1
    for _ in range(count):
        if at + 2 > len(b):
            raise FormatError("cut short")
        kind = b[at:at + 1]
        ln = b[at + 1]
        name = b[at + 2:at + 2 + ln].decode("utf-8", "replace")
        at += 2 + ln
        if at + 2 > len(b):
            raise FormatError("cut short")
        dn = struct.unpack_from(">H", b, at)[0]
        data = b[at + 2:at + 2 + dn]
        if len(data) != dn:
            raise FormatError("cut short")
        at += 2 + dn
        e["atts"].append({"name": clean_name(name), "kind": "photo" if kind == ATT_PHOTO else "file", "data": data})
    return e


def pack_file(data):
    """A file as it travels: deflated"""
    return deflate(bytes(data))


def unpack_file(data):
    return inflate(bytes(data), limit=16 << 20)


def frame_air_s(nbytes):
    """A frame's time on the air at 1200 baud: its bytes with the FCS and flags, bit stuffing, and its share of a
    key-up (the radio sends two or so back to back). As voice_memo.frame_air_s"""
    return (nbytes + 4) * 8 * 1.03 / 1200 + 0.25


def pieces(nbytes):
    return max(1, -(-int(nbytes) // PIECE))


def air_s(nbytes):
    """An email of nbytes on the air, in its pieces"""
    n, total = pieces(nbytes), 0.0
    for i in range(n):
        size = min(PIECE, nbytes - i * PIECE) if nbytes else 0
        total += frame_air_s(AX25_HEAD + FRAME_HEAD + max(0, size))
    return total


def bytes_for(seconds):
    """About how many bytes of an email fit in seconds on the air"""
    per = frame_air_s(AX25_HEAD + FRAME_HEAD + PIECE)
    return max(0, int(seconds // per) * PIECE)
