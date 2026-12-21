#!/usr/bin/env python3
# test_https.py - the panel over HTTPS (pi/tramper_pi.py's tls_server), as the Sight page needs it: a client that
# connects and says nothing, or that doesn't speak TLS, holds up no one (each handshake in its own thread) and is let
# go after its time; a request beside them is answered at once, with the Pi's own certificate.
# Skipped without openssl.
#
#   python3 -m unittest discover -s tests

import http.client
import os
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
if "tramper_pi" not in sys.modules:                 # alone: the panel's own places in a folder of ours
    _TMP = tempfile.TemporaryDirectory()
    os.environ.setdefault("TRAMPER_PI_DATA", _TMP.name)
    os.environ.setdefault("TRAMPER_PI_RUN", os.path.join(_TMP.name, "run"))
    os.environ.setdefault("KESTREL_STATUS", os.path.join(_TMP.name, "status.json"))
import certs       # noqa: E402
import tramper_pi  # noqa: E402


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class TestHttps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cert, key = certs.ensure(self.tmp.name, ["127.0.0.1", "localhost"])
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        p = mock.patch.object(tramper_pi, "TLS_HELLO_S", 1.0)
        p.start()
        self.addCleanup(p.stop)
        self.srv = tramper_pi.tls_server("127.0.0.1", 0, ctx)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.client = ssl.create_default_context(cafile=os.path.join(self.tmp.name, "ca.crt"))

    def get(self, path):
        c = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.client, timeout=5)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def test_a_silent_client_holds_up_no_one(self):
        silent = socket.create_connection(("127.0.0.1", self.port))      # connects, says nothing
        self.addCleanup(silent.close)
        plain = socket.create_connection(("127.0.0.1", self.port))       # not TLS at all
        self.addCleanup(plain.close)
        plain.sendall(b"GET /sight HTTP/1.0\r\n\r\n")
        t0 = time.monotonic()
        status, body = self.get("/sight")
        self.assertEqual(status, 200)
        self.assertIn(b"<!DOCTYPE html>", body)
        self.assertLess(time.monotonic() - t0, 3)                        # not after the silent one's time
        silent.settimeout(5)
        self.assertEqual(silent.recv(1), b"")                           # let go after its time
        plain.settimeout(5)
        try:
            got = plain.recv(100)
        except ConnectionResetError:
            got = b""
        self.assertFalse(got.startswith(b"HTTP"))                       # no page for it, just let go

    def test_https_requests(self):
        for path in ("/sight", "/sight.js", "/tramper-ca.crt"):
            status, _ = self.get(path)
            self.assertIn(status, (200, 404), path)                     # answered, over TLS (no CA in its folder)
        self.assertIsNotNone(self.srv.ssl_context)                      # what werkzeug takes for an HTTPS request

if __name__ == "__main__":
    unittest.main()
