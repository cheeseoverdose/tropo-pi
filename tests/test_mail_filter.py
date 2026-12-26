#!/usr/bin/env python3
# test_mail_filter.py - what the home station does with an email before any of it goes on the air
# (pi/mail_filter.py): who may write (the approved list, the provider's check), what stays at home (encrypted,
# newsletters, sign-in codes), the text tidied and cut, photos shrunk and files packed to fit the email's minute.
#
#   python3 -m unittest discover -s tests

import io
import os
import sys
import unittest
from email.message import EmailMessage

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import mail_filter  # noqa: E402
import mail_format as mf  # noqa: E402

APPROVED = {"mum@example.com"}
AUTH = "mx.google.com; dkim=pass header.i=@example.com header.s=s1; spf=pass smtp.mailfrom=mum@example.com; " \
       "dmarc=pass (p=NONE) header.from=example.com"


def email(text="Hi love, all good here?", frm="Mum <mum@example.com>", subject="Hello", auth=AUTH, html=None,
          headers=(), files=()):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = "radio@example.com"
    m["Subject"] = subject
    m["Date"] = "Wed, 17 Dec 2026 09:30:00 +1300"
    if auth:
        m["Authentication-Results"] = auth
    for k, v in headers:
        m[k] = v
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype="html")
    for name, ctype, data in files:
        main, sub = ctype.split("/")
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m


def jpeg(w=1600, h=1200):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (70, 120, 60))
    d = ImageDraw.Draw(im)
    for k in range(0, w, 40):
        d.line([(k, 0), (w - k, h)], fill=(200, 200 - k % 150, 90), width=7)
    d.ellipse([w // 3, h // 4, w // 2, h // 2], fill=(240, 230, 200))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


class TestWho(unittest.TestCase):
    def test_approved_and_genuine(self):
        r = mail_filter.intake(email(), APPROVED)
        self.assertEqual(r["verdict"], "wait", r["why"])
        self.assertEqual((r["from"], r["name"], r["subject"]), ("mum@example.com", "Mum", "Hello"))
        self.assertEqual(mf.unpack(r["blob"])["from"], "Mum <mum@example.com>")
        self.assertLessEqual(r["air_s"], mf.EMAIL_AIR_S)

    def test_not_approved(self):
        r = mail_filter.intake(email(frm="Stranger <x@spam.example>"), APPROVED)
        self.assertEqual((r["verdict"], r["why"]), ("held", "not on your approved list"))
        self.assertEqual(r["blob"], b"")

    def test_forged_sender(self):
        for auth in (None, "mx.google.com; dkim=fail; spf=softfail; dmarc=fail",
                     "mx.google.com; dkim=pass header.i=@evil.example; spf=pass smtp.mailfrom=x@evil.example"):
            r = mail_filter.intake(email(auth=auth), APPROVED)
            self.assertEqual(r["verdict"], "held", auth)

    def test_kinds_that_stay_home(self):
        cases = [
            email(headers=[("List-Unsubscribe", "<mailto:u@example.com>")]),
            email(headers=[("Precedence", "bulk")]),
            email(headers=[("Auto-Submitted", "auto-replied")]),
            email(subject="Your verification code"),
            email(text="Use 123456 to sign in. Your one-time code expires soon."),
            email(text="-----BEGIN PGP MESSAGE-----\nhQEMA...\n-----END PGP MESSAGE-----"),
        ]
        for m in cases:
            r = mail_filter.intake(m, APPROVED)
            self.assertEqual(r["verdict"], "held", m["Subject"])
            self.assertTrue(r["why"])


class TestText(unittest.TestCase):
    def test_tidy(self):
        text = ("Hi love,\n\nYes the forecast is fine.\nOn the way back call me.\n\nMum\n\nSent from my iPhone\n\n"
                "On Tue, 16 Dec 2026 at 18:02, Sam <sam@example.com>\nwrote:\n> Are we still on?\n> xx")
        got = mail_filter.tidy(text)
        self.assertEqual(got, "Hi love,\n\nYes the forecast is fine.\nOn the way back call me.\n\nMum")
        self.assertEqual(mail_filter.tidy("Hi\n> quoted\nBye\n-- \nSam Smith\n0211234567"), "Hi\nBye")
        self.assertEqual(mail_filter.tidy("Hello\u200b there\n\n\n\nBye"), "Hello there\n\nBye")

    def test_html_only(self):
        m = EmailMessage()
        m["From"] = "Mum <mum@example.com>"
        m["Subject"] = "Web"
        m["Authentication-Results"] = AUTH
        m.set_content("<html><head><style>p{}</style></head><body><p>Hello <b>there</b></p><ul><li>bread</li>"
                      "<li>milk</li></ul><p>See <a href='https://www.metservice.com/x'>the forecast</a></p>"
                      "<blockquote>old stuff</blockquote></body></html>", subtype="html")
        r = mail_filter.intake(m, APPROVED)
        self.assertEqual(r["text"], "Hello there\n\n- bread\n\n- milk\n\nSee the forecast [metservice.com]")

    def test_long_text_cut(self):
        para = "The river is up after the rain and the track to the hut is muddy but fine. "
        r = mail_filter.intake(email(text=(para * 40).strip()), APPROVED)
        self.assertLessEqual(len(r["text"]), mf.TEXT_MAX)
        self.assertTrue(r["text"].endswith("."))
        self.assertGreater(len(r["rest"]), 1000)
        self.assertEqual(mf.unpack(r["blob"])["more"], len(r["rest"]))


class TestAttachments(unittest.TestCase):
    def test_photo_shrunk_to_fit(self):
        big = jpeg()
        r = mail_filter.intake(email(files=[("IMG_0042.jpg", "image/jpeg", big)]), APPROVED)
        self.assertEqual(r["verdict"], "wait")
        self.assertEqual(len(r["atts"]), 1)
        a = r["atts"][0]
        self.assertEqual((a["name"], a["kind"]), ("IMG_0042.webp", "photo"))
        self.assertEqual(a["data"][:4], b"RIFF")
        self.assertLessEqual(max(a["w"], a["h"]), 480)
        self.assertLessEqual(r["air_s"], mf.EMAIL_AIR_S)
        self.assertGreater(r["air_s"], 20)      # it uses its room: a bigger photo, not a tiny one

    def test_an_upright_photo_may_be_as_small_as_one_that_lies(self):
        """The least width there is made an upright photo's smallest nearly twice the bytes: it was refused where the
        same photo on its side went"""
        import numpy as np
        from PIL import Image
        grain = np.random.default_rng(5).integers(0, 256, (60, 80, 3), dtype=np.uint8)
        lies = Image.fromarray(grain).resize((1200, 900), Image.BICUBIC)
        stands, tall = lies.rotate(90, expand=True), lies.crop((0, 0, 1200, 675)).rotate(90, expand=True)
        least = [len(mail_filter.webp(im, w, 42)[0]) for im, w in ((lies, 160), (stands, 160))]
        self.assertGreater(least[1], 1.4 * least[0])
        room = int(least[0] * 1.1)
        self.assertEqual(mail_filter.fit_photo(lies, room)[1:], (160, 120))
        self.assertEqual(mail_filter.fit_photo(stands, room)[1:], (120, 160))
        self.assertEqual(mail_filter.fit_photo(tall, int(room * 0.75))[1:], (90, 160))
        self.assertIsNone(mail_filter.fit_photo(lies, 200))                 # nothing fits: said so, upright too
        self.assertIsNone(mail_filter.fit_photo(stands, 200))
        self.assertEqual(mail_filter.fit_photo(stands, 10 ** 6)[1:], (480, 640))        # with room, as wide as ever
        blob, w, h = mail_filter.fit_photo(stands, 1000, soft=(0.5, 1, 2, 4))           # or blurred until it does fit
        self.assertEqual((w, h, len(blob) <= 1000), (120, 160, True))
        self.assertIsNone(mail_filter.fit_photo(stands, 100, soft=(0.5, 1, 2, 4)))

    def test_a_photo_ready_as_it_is(self):
        """What the shrinker makes itself isn't made again; anything else is"""
        im = mail_filter.open_image(jpeg())
        blob, w, h = mail_filter.fit_photo(im, 4000)
        small = mail_filter.open_image(blob)
        self.assertEqual(mail_filter.webp_ready(blob, small, 4000, 480), (blob, w, h))
        self.assertIsNone(mail_filter.webp_ready(blob, small, len(blob) - 1, 480))      # too many bytes
        self.assertIsNone(mail_filter.webp_ready(blob, small, 4000, w - 1))             # too wide
        self.assertIsNone(mail_filter.webp_ready(jpeg(), im, 10 ** 9, 10 ** 6))         # not a WebP
        buf = io.BytesIO()
        small.save(buf, "WEBP", lossless=True)                                           # nor the plain kind of one
        self.assertIsNone(mail_filter.webp_ready(buf.getvalue(), small, 10 ** 9, 480))

    def test_files(self):
        small = b"waypoint,lat,lon\n" + b"hut,-39.2,175.6\n" * 40
        big = os.urandom(20000)
        r = mail_filter.intake(email(files=[("pts.csv", "text/csv", small), ("big.bin", "application/octet-stream",
                                                                              big)]), APPROVED)
        self.assertEqual([a["name"] for a in r["atts"]], ["pts.csv"])
        self.assertEqual(mf.unpack_file(r["atts"][0]["data"]), small)
        self.assertEqual(r["notes"], ["[big.bin, 20 KB, not sent]"])
        self.assertIn("Note: [big.bin, 20 KB, not sent]".split(": ", 1)[1], mf.unpack(r["blob"])["notes"])

    def test_many_photos_share(self):
        r = mail_filter.intake(email(files=[("a.jpg", "image/jpeg", jpeg(1200, 900)),
                                            ("b.jpg", "image/jpeg", jpeg(900, 1200)),
                                            ("c.jpg", "image/jpeg", jpeg(800, 800))]), APPROVED)
        self.assertLessEqual(r["air_s"], mf.EMAIL_AIR_S)
        self.assertEqual(len(r["atts"]) + len(r["notes"]), 3)
        self.assertGreaterEqual(len(r["atts"]), 2)

    def test_unreadable_photo(self):
        r = mail_filter.intake(email(files=[("x.jpg", "image/jpeg", b"not a jpeg at all")]), APPROVED)
        self.assertEqual(r["atts"], [])
        self.assertTrue(r["notes"][0].startswith("[x.jpg: the Pi can't read it"))


if __name__ == "__main__":
    unittest.main()
