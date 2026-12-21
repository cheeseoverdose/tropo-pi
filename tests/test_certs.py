#!/usr/bin/env python3
# test_certs.py - the Pi's own certificates (pi/certs.py), with the openssl Raspberry Pi OS has: the authority made
# once, the panel's certificate signed by it for every name and address and nothing else (Apple's rules: SHA-256, a
# 2048 bit key, the names in the subject alternative name, server authentication only, 825 days at most), the keys
# root's alone, the same certificate kept while it covers the names, a new one for a new address with the old ones
# still in it and for one about to run out, the authority never changed, a TLS handshake with it, the authority for
# the phone as DER. Skipped without openssl.
#
#   python3 -m unittest discover -s tests

import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import certs  # noqa: E402

NAMES = ["tramper.local", "Tramper-Pi", "tramper-pi.local", "10.42.0.1", "127.0.0.1", "localhost", "192.168.1.23",
         "fe80::1"]


def read(path):
    with open(path, "rb") as f:
        return f.read()


def checkend(path, seconds):
    return subprocess.run(["openssl", "x509", "-in", path, "-noout", "-checkend", str(seconds)],
                          capture_output=True).returncode


def text(path):
    return subprocess.run(["openssl", "x509", "-in", path, "-noout", "-text"], capture_output=True, text=True,
                          check=True).stdout


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class TestCerts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = os.path.join(self.tmp.name, "tls")

    def tearDown(self):
        self.tmp.cleanup()

    def test_split(self):
        self.assertEqual(certs.split(["B.local", "10.0.0.2", "a", "", None, "10.0.0.2", "fe80::1"]),
                         (["a", "b.local"], ["10.0.0.2", "fe80::1"]))

    def test_made(self):
        crt, key = certs.ensure(self.d, NAMES)
        t = text(crt)
        for n in ("DNS:tramper.local", "DNS:tramper-pi", "DNS:tramper-pi.local", "DNS:localhost", "IP Address:10.42.0.1",
                  "IP Address:127.0.0.1", "IP Address:192.168.1.23", "IP Address:FE80:0:0:0:0:0:0:1"):
            self.assertIn(n, t)
        self.assertIn("TLS Web Server Authentication", t)
        self.assertNotIn("TLS Web Client Authentication", t)
        self.assertIn("sha256WithRSAEncryption", t)
        self.assertIn("Public-Key: (2048 bit)", t)
        self.assertIn("CA:FALSE", t)
        # 825 days at most (Apple), and the authority's own key isn't the panel's
        self.assertNotEqual(checkend(crt, 826 * 86400), 0)
        ca = text(os.path.join(self.d, "ca.crt"))
        self.assertIn("CA:TRUE", ca)
        self.assertIn("Certificate Sign", ca)
        for k in ("ca.key", "server.key"):
            self.assertEqual(os.stat(os.path.join(self.d, k)).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.d).st_mode & 0o777, 0o700)
        v = subprocess.run(["openssl", "verify", "-CAfile", os.path.join(self.d, "ca.crt"), crt], capture_output=True,
                           text=True)
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)

    def test_kept_and_made_again(self):
        crt, _ = certs.ensure(self.d, NAMES)
        first = read(crt)
        ca = read(os.path.join(self.d, "ca.crt"))
        self.assertEqual(read(certs.ensure(self.d, NAMES[:3])[0]), first)     # fewer: still covered
        # A new address: a new one, with the old names still in it, by the same authority
        crt2, _ = certs.ensure(self.d, NAMES + ["10.1.2.3"])
        self.assertNotEqual(read(crt2), first)
        t = text(crt2)
        self.assertIn("IP Address:10.1.2.3", t)
        self.assertIn("IP Address:192.168.1.23", t)
        self.assertEqual(read(os.path.join(self.d, "ca.crt")), ca)
        # One with less than a month left: made again
        with mock.patch.object(certs, "SERVER_DAYS", 10):
            certs._server(self.d, os.path.join(self.d, "ca.key"), os.path.join(self.d, "ca.crt"), *certs.split(NAMES))
        short = read(crt)
        self.assertNotEqual(read(certs.ensure(self.d, NAMES)[0]), short)
        self.assertEqual(checkend(crt, 700 * 86400), 0)
        # A spoilt record of what it was made for: made again
        with open(os.path.join(self.d, "server.json"), "w") as f:
            f.write("{")
        certs.ensure(self.d, NAMES)
        self.assertIn("IP Address:10.42.0.1", text(crt))

    def test_handshake(self):
        crt, key = certs.ensure(self.d, NAMES)
        srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv.load_cert_chain(crt, key)
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)
        port = ls.getsockname()[1]

        def serve():
            c, _ = ls.accept()
            try:
                with srv.wrap_socket(c, server_side=True) as s:
                    s.sendall(b"ok")
            except ssl.SSLError:
                pass
        th = threading.Thread(target=serve, daemon=True)
        th.start()
        cli = ssl.create_default_context(cafile=os.path.join(self.d, "ca.crt"))     # the phone, the authority installed
        with socket.create_connection(("127.0.0.1", port)) as raw:
            with cli.wrap_socket(raw, server_hostname="tramper.local") as s:
                self.assertEqual(s.recv(2), b"ok")
        th.join(5)
        ls.close()

    def test_for_the_phone(self):
        certs.ensure(self.d, NAMES)
        der = certs.ca_der(self.d)
        self.assertEqual(der[0], 0x30)          # DER: a SEQUENCE
        fp = certs.fingerprint(self.d)
        self.assertEqual(len(fp.split(":")), 32)
        self.assertTrue(certs.ca_name(self.d).startswith("Kerchunk "))
        # Two Pis' authorities aren't one
        other = os.path.join(self.tmp.name, "other")
        certs.ensure(other, NAMES)
        self.assertNotEqual(certs.fingerprint(other), fp)


if __name__ == "__main__":
    unittest.main()
