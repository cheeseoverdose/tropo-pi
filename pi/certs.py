# certs.py - the Pi's own certificates, for the panel over HTTPS. A phone gives a web page its camera and its motion
# sensors only over HTTPS, so the Sight page (More > Ballistics) needs it: a certificate authority of this Pi's own,
# made once and good for ten years, that you install on the phone once; and the panel's certificate, signed by it, for
# every name and address the Pi answers on (tramper.local, its hostname, 10.42.0.1 and whatever its Wi-Fi gave it). The
# panel's is made again when the Pi's addresses change or it has a month left, by the same authority: the phone never
# needs the new one. Apple's rules for a trusted server certificate hold: a 2048 bit RSA key, SHA-256, the names in the
# subject alternative name, server authentication only, 825 days at most.
#
#   ensure(folder, names) -> (cert, key)    the panel's certificate for these names and addresses, made if need be
#   ca_der(folder) -> bytes                 the authority's certificate, DER, for the phone to install
#   fingerprint(folder) -> "AB:CD:..."      its SHA-256, to tell it from another Pi's
#
# With openssl (Raspberry Pi OS has it). The keys stay in the folder, readable by root alone.

import hashlib
import ipaddress
import json
import os
import secrets
import subprocess
import tempfile
import time

CA_DAYS = 3650
SERVER_DAYS = 800               # under Apple's 825
RENEW_S = 30 * 86400            # a month before it runs out


def _openssl(*args):
    p = subprocess.run(("openssl",) + args, capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError("openssl %s: %s" % (args[0], (p.stderr or p.stdout).strip()[-300:]))
    return p.stdout


def _private(path):
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def split(names):
    """The DNS names and the IP addresses among some names, each sorted, without duplicates"""
    dns, ips = set(), set()
    for n in names:
        n = (n or "").strip().lower()
        if not n:
            continue
        try:
            ips.add(str(ipaddress.ip_address(n)))
        except ValueError:
            dns.add(n)
    return sorted(dns), sorted(ips, key=lambda a: (":" in a, a))


def _ca(folder):
    key, crt = os.path.join(folder, "ca.key"), os.path.join(folder, "ca.crt")
    if os.path.exists(key) and os.path.exists(crt):
        return key, crt
    name = "Kerchunk %s" % secrets.token_hex(2).upper()       # its own: two Pis' authorities aren't the same one
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", str(CA_DAYS),
             "-keyout", key, "-out", crt, "-subj", "/CN=%s/O=Kerchunk" % name,
             "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign",
             "-addext", "subjectKeyIdentifier=hash")
    _private(key)
    return key, crt


def _lasts(crt, seconds):
    """The certificate is good for this long yet (openssl's own clock check: no dates to read)"""
    p = subprocess.run(("openssl", "x509", "-in", crt, "-noout", "-checkend", str(int(seconds))),
                       capture_output=True, text=True, timeout=60)
    return p.returncode == 0


def _server(folder, ca_key, ca_crt, dns, ips):
    key, crt = os.path.join(folder, "server.key"), os.path.join(folder, "server.crt")
    with tempfile.TemporaryDirectory() as tmp:
        csr, ext = os.path.join(tmp, "server.csr"), os.path.join(tmp, "ext.cnf")
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-sha256", "-keyout", key + ".new", "-out", csr,
                 "-subj", "/CN=%s" % (dns[0] if dns else "tramper.local"))
        alt = ",".join(["DNS:" + d for d in dns] + ["IP:" + a for a in ips])
        with open(ext, "w") as f:
            f.write("basicConstraints=critical,CA:FALSE\n"
                    "keyUsage=critical,digitalSignature,keyEncipherment\n"
                    "extendedKeyUsage=serverAuth\n"
                    "subjectAltName=%s\n"
                    "authorityKeyIdentifier=keyid\n" % alt)
        _openssl("x509", "-req", "-in", csr, "-CA", ca_crt, "-CAkey", ca_key, "-sha256",
                 "-set_serial", "0x" + secrets.token_hex(15), "-days", str(SERVER_DAYS), "-extfile", ext,
                 "-out", crt + ".new")
    _private(key + ".new")
    os.replace(key + ".new", key)
    os.replace(crt + ".new", crt)
    with open(os.path.join(folder, "server.json"), "w") as f:
        json.dump({"dns": dns, "ips": ips, "made": time.time()}, f)
    return crt, key


def ensure(folder, names):
    """The panel's certificate and key for these names and addresses (with the authority made first if there is none
    yet): the one there while it covers them all and has a month left, else a new one"""
    os.makedirs(folder, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    ca_key, ca_crt = _ca(folder)
    dns, ips = split(names)
    crt, key = os.path.join(folder, "server.crt"), os.path.join(folder, "server.key")
    try:
        with open(os.path.join(folder, "server.json")) as f:
            made = json.load(f)
        fresh = (set(dns) <= set(made["dns"]) and set(ips) <= set(made["ips"]) and os.path.exists(key) and
                 os.path.exists(crt) and _lasts(crt, RENEW_S))
    except (OSError, ValueError, KeyError):
        fresh = False
    if fresh:
        return crt, key
    # the names already covered stay covered: a phone that used one of them before still can
    try:
        with open(os.path.join(folder, "server.json")) as f:
            made = json.load(f)
        dns, ips = split(list(dns) + made.get("dns", []) + made.get("ips", []) + list(ips))
    except (OSError, ValueError):
        pass
    return _server(folder, ca_key, ca_crt, dns, ips)


def ca_der(folder):
    """The authority's certificate as DER, the form a phone installs"""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "ca.der")
        _openssl("x509", "-in", os.path.join(folder, "ca.crt"), "-outform", "DER", "-out", out)
        with open(out, "rb") as f:
            return f.read()


def fingerprint(folder):
    """The authority's SHA-256 fingerprint, "AB:CD:...", as Settings shows it on the phone"""
    h = hashlib.sha256(ca_der(folder)).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def ca_name(folder):
    """The authority's name ("Kerchunk 4F2A"), as the phone lists it"""
    out = _openssl("x509", "-in", os.path.join(folder, "ca.crt"), "-noout", "-subject", "-nameopt", "multiline")
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("commonName"):
            return line.split("=", 1)[1].strip()
    return "Kerchunk"
