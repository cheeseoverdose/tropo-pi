# mail_filter.py - what the home station does with an email before anything of it goes on the air: who it is from
# (the approved list, and the provider's check that the sender is genuine), what kind it is (encrypted, a sign-in code
# or password reset, a newsletter: those stay at home), its text (the plain version, or the web version turned into
# text; quotes, signatures and footers off; 1,500 characters at a time), and its attachments (photos shrunk to WebP to
# fit the email's 60 s on the air, other files packed and kept to 5 KB). mail_home.py runs it on each new email.
#
# Pure: an email.message.EmailMessage in, a dict out (tests/test_mail_filter.py).

import html
import io
import re
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser

import mail_format as mf

QUOTE_HEAD_RE = re.compile(r"^\s*(On .{4,200}wrote:|-{2,} ?(Original|Forwarded) [Mm]essage ?-{2,}|_{5,})\s*$")
WROTE_RE = re.compile(r"^.{0,120}wrote:\s*$")
SIG_RE = re.compile(r"^(-- ?|Sent from my .{2,40}|Get Outlook for .{2,20}|Sent from Mail for Windows.*|"
                    r"Sent from Yahoo Mail.*|Sent with Proton Mail.*)$", re.I)
FOOTER_RE = re.compile(r"^(This (e-?mail|message)( and any attachments?)? (is|are|may be) (confidential|intended)|"
                       r"CONFIDENTIALITY NOTICE|DISCLAIMER|Please consider the environment before printing)", re.I)
CODE_RE = re.compile(r"(verification|security|sign[- ]?in|log[- ]?in|one[- ]time|confirmation|access|auth\w*) code|"
                     r"\b(passcode|OTP|2FA|two[- ](factor|step))\b|reset (your )?password|password reset|"
                     r"new sign[- ]?in|unusual (sign[- ]?in|activity)|verify (your|it's)|account (alert|security)|"
                     r"your (bank|card|statement)", re.I)
ZW_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif")
WIDTHS = (480, 440, 400, 380, 340, 320, 300, 280, 240, 200, 160)
QUALITIES = (42, 32, 24)


# --- who it is from, and what kind of email it is ---

def sender(msg):
    name, addr = parseaddr(str(msg.get("From", "")))
    try:
        addr = mf.norm_addr(addr)
    except ValueError:
        addr = ""
    return name.strip().strip('"') or addr.split("@")[0], addr


def _domain(addr):
    return addr.rpartition("@")[2].lower()


def _aligned(d, frm):
    d, frm = d.lower().strip("."), frm.lower()
    return bool(d) and (d == frm or frm.endswith("." + d) or d.endswith("." + frm))


def auth_ok(msg, addr):
    """The receiving provider's verdict (its Authentication-Results header, the top one): DMARC passed, or DKIM or SPF
    passed for the From address's own domain. A forged From has neither"""
    res = msg.get_all("Authentication-Results") or []
    if not res:
        return False, "the provider didn't check who sent it"
    r = str(res[0])
    frm = _domain(addr)
    if re.search(r"\bdmarc=pass\b", r, re.I):
        return True, "dmarc"
    for m in re.finditer(r"\bdkim=pass\b[^;]*?header\.(?:d|i)=@?([A-Za-z0-9.-]+)", r, re.I):
        if _aligned(m.group(1), frm):
            return True, "dkim"
    for m in re.finditer(r"\bspf=pass\b[^;]*?smtp\.mail(?:from)?=(?:[^@;\s]*@)?([A-Za-z0-9.-]+)", r, re.I):
        if _aligned(m.group(1), frm):
            return True, "spf"
    return False, "the provider couldn't confirm it is really from %s" % addr


def is_encrypted(msg):
    ct = msg.get_content_type()
    if ct in ("multipart/encrypted", "application/pgp-encrypted"):
        return True
    for part in msg.walk():
        t = part.get_content_type()
        if t == "application/pkcs7-mime" and "enveloped" in str(part.get_param("smime-type", "") or "enveloped"):
            return True
        if t == "application/pgp-encrypted":
            return True
        if t == "text/plain":
            try:
                if "-----BEGIN PGP MESSAGE-----" in part.get_content():
                    return True
            except (LookupError, ValueError):
                pass
    return False


def is_bulk(msg):
    if msg.get("List-Unsubscribe") or msg.get("List-Id"):
        return True
    if str(msg.get("Precedence", "")).strip().lower() in ("bulk", "list", "junk"):
        return True
    return str(msg.get("Auto-Submitted", "no")).strip().lower() not in ("", "no")


def looks_like_code(subject, text):
    return bool(CODE_RE.search(subject or "") or CODE_RE.search((text or "")[:600]))


# --- the text ---

class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "section",
             "article", "header", "footer", "ul", "ol"}
    SKIP = {"script", "style", "head", "title", "noscript", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.href, self.quote = [], 0, None, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "blockquote":
            self.quote += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag == "li":
            self.out.append("- ")
        if tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "blockquote":
            self.quote = max(0, self.quote - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a" and self.href:
            m = re.match(r"https?://(?:www\.)?([^/:?#]+)", self.href)
            if m:
                self.out.append(" [%s]" % m.group(1))
            self.href = None

    def handle_data(self, data):
        if not self.skip and not self.quote:
            self.out.append(re.sub(r"\s+", " ", data))


def html_to_text(src):
    p = _Text()
    try:
        p.feed(src)
        p.close()
    except Exception:       # a page too broken to read: its words without the tags
        return re.sub(r"<[^>]+>", " ", html.unescape(src))
    lines = [l.strip() for l in "".join(p.out).split("\n")]
    return "\n".join(lines)


def body_text(msg):
    """The plain version of the text if there is one, else the web version as text"""
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError):
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = html_to_text(text)
    return text


def tidy(text):
    """Quotes of earlier emails, signatures and footers off; invisible characters and runs of blank lines gone"""
    text = ZW_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    out, lines = [], text.split("\n")
    for i, line in enumerate(lines):
        s = line.rstrip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        quote = QUOTE_HEAD_RE.match(s) or (s.lstrip().startswith("On ") and WROTE_RE.match(nxt)) or (
            re.match(r"^\s*From: .+", s) and re.match(r"^(Sent|Date): ", nxt))
        if quote and out:
            break           # an earlier email quoted under this one
        if SIG_RE.match(s.strip()) or FOOTER_RE.match(s.strip()):
            break
        if s.lstrip().startswith(">"):
            continue
        out.append(s)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def split_text(text, limit=mf.TEXT_MAX):
    """The text that goes now, and the rest: cut at a paragraph, a sentence or a space near the limit"""
    if len(text) <= limit:
        return text, ""
    cut = max(text.rfind("\n", limit // 2, limit), text.rfind(". ", limit // 2, limit) + 1, text.rfind(" ", 0, limit))
    if cut <= limit // 3:
        cut = limit
    return text[:cut].rstrip(), text[cut:].lstrip()


# --- attachments ---

def attachments(msg):
    """[(name, content type, bytes)] of the files attached (not the text's own parts)"""
    out = []
    for part in msg.iter_attachments():
        if part.is_multipart():
            continue
        data = part.get_payload(decode=True) or b""
        name = part.get_filename() or ("photo.jpg" if part.get_content_type().startswith("image/") else "file")
        out.append((mf.clean_name(name), part.get_content_type(), data))
    return out


def open_image(data):
    """A photo, the right way up, in RGB; ValueError if the Pi can't read it"""
    from PIL import Image, ImageOps
    try:
        import pillow_heif                  # iPhone photos, when the Pi has it
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        im = Image.open(io.BytesIO(data))
        if im.format == "JPEG":
            im.draft("RGB", (1200, 1200))   # a camera's JPEG read at a fraction of its size: far quicker on a Pi
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
    except Exception as ex:
        raise ValueError("the Pi can't read it (%s)" % type(ex).__name__)


def webp(im, width, quality=40):
    """The photo at most width wide (and twice that high) as WebP: (bytes, width, height)"""
    scaled = im.copy()
    scaled.thumbnail((width, width * 2))
    buf = io.BytesIO()
    scaled.save(buf, "WEBP", quality=quality, method=6)
    return buf.getvalue(), scaled.width, scaled.height


def fit_photo(im, budget, widths=WIDTHS, soft=()):
    """The photo as a WebP of at most budget bytes, as wide as that allows (at most 480 px, or the widest of widths),
    the best quality first: (bytes, width, height), or None if even the smallest is too big. The smallest of an
    upright photo is as high as the least of widths, not as wide: no more to send than one that lies has. soft: with
    nothing small enough (a photo that is all fine detail), the smallest blurred by each of these in turn, until it is"""
    low = widths[-1]
    least = low * im.width // im.height if im.height > im.width else low
    if least < low:
        widths = tuple(widths) + tuple(range(low - 20, least, -20)) + (max(1, least),)
    widths = [w for w in widths if w <= max(im.width, im.height // 2, widths[-1])]
    probe = webp(im, widths[0], QUALITIES[0])
    if len(probe[0]) <= budget:
        return probe
    # The bytes go about with the area: start near the width that should fit, not at the top
    guess = probe[1] * (budget / len(probe[0])) ** 0.5
    start = next((k for k, w in enumerate(widths) if w <= guess * 1.08), len(widths) - 1)
    for q in QUALITIES:
        for w in widths[start:]:
            got = webp(im, w, q)
            if len(got[0]) <= budget:
                return got
        start = max(0, start - 2)       # a lower quality: a little wider may fit
    if soft:
        from PIL import ImageFilter
        small = im.copy()
        small.thumbnail((widths[-1], widths[-1] * 2))
        for blur in soft:
            got = webp(small.filter(ImageFilter.GaussianBlur(blur)), widths[-1], QUALITIES[-1])
            if len(got[0]) <= budget:
                return got
    return None


def webp_ready(data, im, budget, widest):
    """A photo that already is what fit_photo makes (a plain WebP of at most budget bytes, no wider than widest and
    at most twice that high): (its bytes as they are, width, height), else None. Not made again: every making takes
    a little more from it, and the camera's sheet of thumbnails comes fitted to its bytes"""
    if len(data) <= budget and data[:4] == b"RIFF" and data[8:16] == b"WEBPVP8 " and \
            im.width <= widest and im.height <= 2 * widest:
        return data, im.width, im.height
    return None


def shrink_photo(data, budget):
    """A photo's bytes as a WebP of at most budget bytes (fit_photo). ValueError if it can't be read"""
    return fit_photo(open_image(data), budget)


def size_text(n):
    return "%.1f MB" % (n / 1048576.0) if n >= 1048576 else "%d KB" % max(1, round(n / 1024.0))


def fit_attachments(files, budget):
    """Attachments into budget bytes: photos shrunk (sharing what's left), other files packed and kept if they fit and
    are at most 5 KB packed. -> (atts as pack() takes them, with "w", "h", "orig"; notes for those that didn't fit)"""
    atts, notes = [], []
    photos = [f for f in files if f[1] in PHOTO_TYPES]
    others = [f for f in files if f[1] not in PHOTO_TYPES]
    for name, _, data in others:
        packed = mf.pack_file(data)
        cost = len(packed) + len(name.encode("utf-8")) + 4
        if len(packed) <= mf.FILE_MAX and cost <= budget:
            atts.append({"name": name, "kind": "file", "data": packed, "orig": len(data)})
            budget -= cost
        else:
            notes.append("[%s, %s, not sent]" % (name, size_text(len(data))))
    for i, (name, _, data) in enumerate(photos):
        share = budget // (len(photos) - i)
        try:
            got = shrink_photo(data, share - len(name) - 4) if share > 600 else None
        except ValueError as ex:
            notes.append("[%s: %s]" % (name, ex))
            continue
        if got is None:
            notes.append("[%s, %s, not sent: no room]" % (name, size_text(len(data))))
            continue
        webp, w, h = got
        stem = name.rsplit(".", 1)[0] if "." in name else name
        atts.append({"name": stem + ".webp", "kind": "photo", "data": webp, "w": w, "h": h, "orig": len(data)})
        budget -= len(webp) + len(name) + 4
    return atts, notes


# --- an email in ---

def intake(msg, approved, limits=None):
    """An email that came to the radio's mailbox -> what happens to it:
    {"verdict": "wait" (for the field) or "held" (stays at home), "why", "from", "name", "subject", "date", "text",
     "rest" (the text still at home), "atts", "notes", "blob", "bytes", "air_s"}. approved: the addresses (lower case)"""
    lim = {"text": mf.TEXT_MAX, "email_s": mf.EMAIL_AIR_S}
    lim.update(limits or {})
    name, addr = sender(msg)
    subject = re.sub(r"\s+", " ", str(msg.get("Subject", "") or "")).strip()
    try:
        date = int(parsedate_to_datetime(str(msg.get("Date"))).timestamp())
    except (TypeError, ValueError, IndexError):
        date = 0
    out = {"verdict": "held", "why": "", "from": addr, "name": name, "subject": subject, "date": date, "text": "",
           "rest": "", "atts": [], "notes": [], "blob": b"", "bytes": 0, "air_s": 0.0}
    if not addr:
        out["why"] = "no sender address"
        return out
    if addr not in approved:
        out["why"] = "not on your approved list"
        return out
    ok, why = auth_ok(msg, addr)
    if not ok:
        out["why"] = why
        return out
    if is_encrypted(msg):
        out["why"] = "encrypted: never goes on the air"
        return out
    if is_bulk(msg):
        out["why"] = "a newsletter or bulk mail"
        return out
    text = tidy(body_text(msg))
    if looks_like_code(subject, text):
        out["why"] = "looks like a sign-in code, a password or a bank notice: anyone listening could read it"
        return out
    now, rest = split_text(text, lim["text"])
    out.update(text=now, rest=rest, verdict="wait")
    email = {"from": ("%s <%s>" % (name, addr)) if name and name != addr else addr, "subject": subject,
             "date": date, "more": len(rest), "text": now}
    base = len(mf.pack(email))
    budget = mf.bytes_for(lim["email_s"]) - base - 8
    atts, notes = fit_attachments(attachments(msg), max(0, budget))
    email["atts"], email["notes"] = atts, notes
    blob = mf.pack(email)
    while mf.air_s(len(blob)) > lim["email_s"] and email["atts"]:
        dropped = email["atts"].pop()
        email["notes"].append("[%s, not sent: no room]" % dropped["name"])
        blob = mf.pack(email)
    out.update(atts=email["atts"], notes=email["notes"], blob=blob, bytes=len(blob), air_s=mf.air_s(len(blob)))
    return out


def recipients(msg):
    return [a.lower() for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])) if a]
