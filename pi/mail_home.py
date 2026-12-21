#!/usr/bin/env python3
# mail_home.py - the home station's mailbox side (tramper-mail.service on the home Pi). Every few minutes it reads the
# radio's mailbox (Gmail, by IMAP with an app password), puts each new email through mail_filter.py (waiting for the
# field, or held at home with the reason), and sends what the field wrote (SMTP), adding whoever it wrote to to the
# approved list when the field asked. It does nothing until More > Mail makes this Pi the home station and has the
# mailbox's address and app password. The password is in secret.json beside mail.db (mail_store.py), on this Pi only.
#
# The mailbox is left as it is: new emails are read without marking them read, and only those that came after mail
# was set up. A bounce for an email the field sent marks that email failed, and the field hears so at its next
# check-in.
#
#   mail_home.py              the service: round and round
#   mail_home.py --once       one round, then stop
#   mail_home.py --check      sign in to the mailbox and say how it went

import argparse
import email
import email.policy
import hashlib
import imaplib
import json
import mimetypes
import os
import re
import smtplib
import socket
import ssl
import sys
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import mail_filter
import mail_store

TIMEOUT_S = 60
FETCH_MAX = 30              # new emails read in one round
SIZE_MAX = 30 << 20         # bigger than this isn't fetched at all (Gmail's own limit is 25 MB)
RAW_MAX = 5 << 20           # a held email kept whole (to let it through once its sender is approved) up to this
SEND_DAY_S = 24 * 3600      # an email from the field that can't go for a day: failed
IDLE_S = 60                 # off, or not set up: look again after this


def foot(call, approve):
    s = "\n\n--\nSent over amateur radio by %s, out in the field." % call
    if approve:
        s += " A short reply reaches them at their next radio check-in: plain text is best; photos are shrunk, " \
             "and other files over 5 KB stay behind."
    return s


# --- in: the mailbox's new emails ---

def file_incoming(store, raw, ref=None):
    """One email from the mailbox: waiting for the field, or held (or a bounce of ours). -> the row's id, or None"""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    msgid = str(msg.get("Message-ID", "") or "").strip()[:250]
    ref = ref or ("msgid:" + msgid if re.match(r"^<[^<>\s]+@[^<>\s]+>$", msgid) else
                  "sha1:" + hashlib.sha1(raw).hexdigest())
    if ref and store.db.execute("SELECT 1 FROM msgs WHERE ref = ?", (ref,)).fetchone():
        return None
    if bounce(store, msg):
        return None
    st = store.settings()
    r = mail_filter.intake(msg, store.approved_set(), {"text": int(st["text_max"]), "email_s": float(st["email_s"])})
    rid = _file(store, r, ref)
    if r["verdict"] == "held" and len(raw) <= RAW_MAX:
        os.makedirs(store.folder_of(rid), exist_ok=True)
        with open(os.path.join(store.folder_of(rid), "raw.eml"), "wb") as f:
            f.write(raw)
    return rid


def _file(store, r, ref, rid=None):
    atts = [{"name": a["name"], "kind": a["kind"], "bytes": len(a["data"]), "orig": a.get("orig"), "w": a.get("w"),
             "h": a.get("h")} for a in r["atts"]]
    cols = dict(t=r["date"] or None, frm=r["from"], name=r["name"], subject=r["subject"], body=r["text"],
                rest=r["rest"] or None, more=len(r["rest"]), atts=atts, notes=r["notes"], blob=r["blob"] or None,
                bytes=r["bytes"], air_s=round(r["air_s"], 1), state=r["verdict"], why=r["why"] or None)
    if rid is None:
        return store.add(r["verdict"], ref=ref, **cols)
    if cols["t"] is None:
        del cols["t"]
    store.set(rid, box=r["verdict"], **cols)
    return rid


def let_through(store, addr):
    """The owner approved addr: its held emails filed again (those that were held only for that go to the field)"""
    n = 0
    for row in store.db.execute("SELECT id FROM msgs WHERE box = 'held' AND frm = ?", (addr,)).fetchall():
        path = os.path.join(store.folder_of(row["id"]), "raw.eml")
        try:
            with open(path, "rb") as f:
                msg = email.message_from_bytes(f.read(), policy=email.policy.default)
        except OSError:
            continue
        st = store.settings()
        r = mail_filter.intake(msg, store.approved_set(), {"text": int(st["text_max"]),
                                                           "email_s": float(st["email_s"])})
        _file(store, r, None, row["id"])
        if r["verdict"] == "wait":
            os.remove(path)
            n += 1
    return n


def bounce(store, msg):
    """A delivery failure report for an email the field sent: that email failed. -> True if it was one"""
    if msg.get_content_type() != "multipart/report" or \
            str(msg.get_param("report-type", "")).lower() != "delivery-status":
        return False
    ids, why = set(), ""
    for part in msg.walk():
        t = part.get_content_type()
        if t in ("message/rfc822", "text/rfc822-headers", "message/rfc822-headers"):
            text = part.as_string() if t == "message/rfc822" else str(part.get_payload(decode=True) or b"", "latin-1")
            ids |= set(re.findall(r"^Message-ID:\s*(<[^>]+>)", text, re.I | re.M))
        elif t == "message/delivery-status":
            text = part.as_string()
            m = re.search(r"^Diagnostic-Code:\s*[^;]*;\s*(.+)$", text, re.I | re.M)
            if m:
                why = m.group(1).strip()[:150]
    for mid in ids:
        row = store.db.execute("SELECT id FROM msgs WHERE box = 'mailed' AND msgid = ?", (mid,)).fetchone()
        if row is not None:
            store.set(row["id"], box="failed", state="failed", reported=0,
                      error="It bounced" + (": " + why if why else ""))
    return True


def imap_connect(st, password):
    m = imaplib.IMAP4_SSL(st["imap_host"], ssl_context=ssl.create_default_context(), timeout=TIMEOUT_S)
    m.login(st["address"], password)
    return m


def fetch_new(store, st, password, connect=imap_connect):
    """The mailbox's emails since last time, filed. The first time, nothing older than now. -> how many"""
    m = connect(st, password)
    try:
        typ, _ = m.select("INBOX", readonly=True)
        if typ != "OK":
            raise imaplib.IMAP4.error("no inbox")
        _, data = m.response("UIDVALIDITY")
        uv = int(data[0]) if data and data[0] else 0
        seen = store.get("imap") or {}
        if seen.get("uidvalidity") != uv or seen.get("address") != st["address"]:
            _, data = m.uid("SEARCH", None, "ALL")
            uids = [int(x) for x in (data[0] or b"").split()] if data else []
            store.put("imap", {"uidvalidity": uv, "address": st["address"], "last": max(uids) if uids else 0})
            return 0
        last = int(seen.get("last", 0))
        _, data = m.uid("SEARCH", None, "UID %d:*" % (last + 1))
        uids = sorted(u for u in (int(x) for x in (data[0] or b"").split()) if u > last)[:FETCH_MAX]
        n = 0
        for u in uids:
            _, data = m.uid("FETCH", str(u), "(RFC822.SIZE)")
            size = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x if isinstance(x, bytes) else b" ".join(x)
                                                                for x in data if x))
            if size is None or int(size.group(1)) <= SIZE_MAX:
                _, data = m.uid("FETCH", str(u), "(BODY.PEEK[])")
                raw = next((x[1] for x in data if isinstance(x, tuple) and len(x) > 1), None)
                if raw is not None:
                    if file_incoming(store, raw, "imap:%d:%d" % (uv, u)) is not None:
                        n += 1
            store.put("imap", {"uidvalidity": uv, "address": st["address"], "last": u})
        return n
    finally:
        try:
            m.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


# --- out: what the field wrote ---

def outgoing(store, row, st):
    """A row the field sent, as the email that goes"""
    m = EmailMessage()
    m["From"] = formataddr((st["name"] or "Kerchunk", st["address"]))
    m["To"] = ", ".join(a for a in (row["rcpt"] or "").split(",") if a)
    m["Subject"] = re.sub(r"[\r\n]+", " ", row["subject"] or "") or "(no subject)"
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid("tramper", st["address"].rpartition("@")[2] or None)
    m.set_content((row["body"] or "") + foot(row["frm"] or "the field station", row["approve"]))
    for a in json.loads(row["atts"] or "[]"):
        try:
            with open(os.path.join(store.folder_of(row["id"]), a["file"]), "rb") as f:
                data = f.read()
        except (OSError, KeyError):
            continue
        ctype = "image/webp" if a["kind"] == "photo" else mimetypes.guess_type(a["name"])[0] or \
            "application/octet-stream"
        main, sub = ctype.split("/", 1)
        m.add_attachment(data, maintype=main, subtype=sub, filename=a["name"])
    return m


def smtp_connect(st, password):
    s = smtplib.SMTP_SSL(st["smtp_host"], 465, context=ssl.create_default_context(), timeout=TIMEOUT_S)
    s.login(st["address"], password)
    return s


def send_waiting(store, st, password, connect=smtp_connect, now=time.time):
    """The field's emails waiting to go: sent, or failed for good. -> how many went"""
    rows = store.db.execute("SELECT * FROM msgs WHERE box = 'send' ORDER BY id").fetchall()
    if not rows:
        return 0
    n = 0
    s = connect(st, password)
    try:
        for r in rows:
            if not (r["rcpt"] or "").strip(","):
                store.set(r["id"], box="failed", state="failed", error="No one to send it to")
                continue
            m = outgoing(store, r, st)
            try:
                refused = s.send_message(m)
            except smtplib.SMTPRecipientsRefused as ex:
                store.set(r["id"], box="failed", state="failed", error="Refused: " + ", ".join(ex.recipients))
                continue
            except smtplib.SMTPResponseException as ex:
                if 500 <= ex.smtp_code < 600:
                    store.set(r["id"], box="failed", state="failed", error="Refused by the mail server: %s" %
                              _text(ex.smtp_error))
                    continue
                if now() - r["t_box"] > SEND_DAY_S:
                    store.set(r["id"], box="failed", state="failed", error="Couldn't go for a day: %s" %
                              _text(ex.smtp_error))
                    continue
                raise
            note = "Not taken for: " + ", ".join(refused) if refused else None
            store.set(r["id"], box="mailed", state="mailed", error=note, msgid=m["Message-ID"])
            if r["approve"]:
                for a in (r["rcpt"] or "").split(","):
                    try:
                        if a and a not in refused:
                            store.approve(a, how="you wrote to them")
                    except ValueError:
                        pass
            n += 1
    finally:
        try:
            s.quit()
        except (OSError, smtplib.SMTPException):
            pass
    return n


def _text(b):
    return (b.decode("utf-8", "replace") if isinstance(b, bytes) else str(b)).strip()[:150]


# --- the service ---

def ready(store):
    st = store.settings()
    return st["role"] == "home" and bool(st["address"]) and bool(store.secret())


def one_round(store, imap=imap_connect, smtp=smtp_connect):
    """Send what the field wrote, then read the mailbox. The result goes in the store for the panel"""
    st = store.settings()
    pw = store.secret()
    errors, sent, new = [], 0, 0
    try:
        sent = send_waiting(store, st, pw, smtp)
    except smtplib.SMTPAuthenticationError:
        errors.append("Gmail didn't take the app password")
    except (OSError, smtplib.SMTPException) as ex:
        errors.append("Sending: %s" % (ex or type(ex).__name__))
    try:
        new = fetch_new(store, st, pw, imap)
    except imaplib.IMAP4.error as ex:
        errors.append("Gmail didn't take the app password" if "AUTH" in str(ex).upper() or "credentials" in
                      str(ex).lower() else "Reading the mailbox: %s" % _text(str(ex)))
    except (OSError, ValueError) as ex:
        errors.append("Reading the mailbox: %s" % (ex or type(ex).__name__))
    store.put("mailbox", {"t": time.time(), "ok": not errors, "error": "; ".join(errors), "sent": sent, "new": new},
              bump="mailbox")
    return not errors


def check(store):
    """Sign in to the mailbox, both ways: (ok, what happened)"""
    return check_login(store.settings(), store.secret())


def check_login(st, pw):
    if not st["address"] or not pw:
        return False, "Put in the mailbox's address and app password first"
    try:
        m = imap_connect(st, pw)
        m.logout()
    except imaplib.IMAP4.error:
        return False, "Gmail didn't take the app password for %s" % st["address"]
    except (OSError, ssl.SSLError) as ex:
        return False, "Couldn't reach %s: %s" % (st["imap_host"], ex or type(ex).__name__)
    try:
        s = smtp_connect(st, pw)
        s.quit()
    except smtplib.SMTPAuthenticationError:
        return False, "Gmail took the app password for reading but not for sending"
    except (OSError, smtplib.SMTPException) as ex:
        return False, "Couldn't reach %s: %s" % (st["smtp_host"], ex or type(ex).__name__)
    return True, "Signed in to %s: reading and sending work" % st["address"]


def main():
    ap = argparse.ArgumentParser(description="The home station's mailbox, for email by radio")
    ap.add_argument("--dir", default=mail_store.DEFAULT_DIR, help="the mail store's folder")
    ap.add_argument("--once", action="store_true", help="one round, then stop")
    ap.add_argument("--check", action="store_true", help="sign in to the mailbox and say how it went")
    a = ap.parse_args()
    socket.setdefaulttimeout(TIMEOUT_S)
    store = mail_store.Store(a.dir)
    if a.check:
        ok, text = check(store)
        print(text)
        return 0 if ok else 1
    while True:
        if ready(store):
            one_round(store)
            if a.once:
                return 0
            wait = max(60, int(store.settings()["every_min"]) * 60)
        elif a.once:
            print("Mail isn't set up as the home station on this Pi (More > Mail)")
            return 1
        else:
            wait = IDLE_S
        # A round sooner when the panel asks (it bumps "mailbox_now"), or the field's emails came in
        end = time.time() + wait
        start = store.revs()
        while time.time() < end:
            time.sleep(2)
            r = store.revs()
            if r.get("mailbox_now") != start.get("mailbox_now") or (
                    r.get("msgs") != start.get("msgs") and store.db.execute(
                        "SELECT 1 FROM msgs WHERE box = 'send' LIMIT 1").fetchone()):
                break


if __name__ == "__main__":
    sys.exit(main())
