#!/usr/bin/env python3
# test_panel_chat.py - Tropo Chat on the phone panel (pi/tropo_pi.py, pi/panel.html): what is written on the page goes on the
# board and to another device on the Wi-Fi, what comes from there is on the page, its badge and the Summary, and it needs no
# radio for any of it.

import io
import os
import sys
import tempfile
import threading
import time
import unittest

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TROPO_PI_DATA", TMP.name)
os.environ.setdefault("TROPO_PI_RUN", os.path.join(TMP.name, "run"))
os.environ.setdefault("KESTREL_STATUS", os.path.join(TMP.name, "status.json"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import chat  # noqa: E402
import tropo_pi  # noqa: E402

PORT = 30000 + os.getpid() % 8000
PANEL = {"X-Tropo": "1"}


def until(get, s=8):
    end = time.monotonic() + s
    while not get() and time.monotonic() < end:
        time.sleep(0.05)
    return get()


class TestPanelChat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = tropo_pi.app.test_client()
        tropo_pi._slow.update(at=time.monotonic() + 1e6, v={"clock_synced": True, "wifi_name": "Tropo", "addresses": []})
        cls.tmp = tempfile.TemporaryDirectory()
        both = ["127.0.8.1", "127.0.8.2"]
        cls.pi = tropo_pi.CHAT
        cls.pi.port, cls.pi.at, cls.pi.ways = PORT, both[0], lambda: both
        cls.p4 = chat.Chat(cls.tmp.name, chat.P4, lambda: "P4", ways=lambda: both, port=PORT, at=both[1])
        for x in (cls.pi, cls.p4):
            threading.Thread(target=x.run, daemon=True).start()
        until(lambda: cls.pi._sock and cls.p4._sock)

    @classmethod
    def tearDownClass(cls):
        cls.p4.close()
        cls.pi.close()
        tropo_pi._slow.update(at=0.0, v=None)

    def get(self, path):
        r = self.c.get(path)
        self.assertEqual(r.status_code, 200, r.data)
        return r.get_json()

    def test_there_and_back(self):
        j = self.get("/api/chat")
        self.assertEqual((j["posts"], j["this"], j["why"]), ([], {"what": "Pi", "name": "Tropo"}, None))
        r = self.c.post("/api/chat", json={"text": "Fish are biting", "who": "Nathan"}, headers=PANEL)
        self.assertTrue(r.get_json()["ok"])
        self.assertTrue(until(lambda: self.p4.state()["posts"]))
        self.assertEqual({k: self.p4.state()["posts"][0][k] for k in ("who", "on", "what", "text")},
                         {"who": "Nathan", "on": "Tropo", "what": "Pi", "text": "Fish are biting"})
        self.p4.post("Where?", who="Sam")
        self.assertTrue(until(lambda: self.get("/api/status")["unread"]["chat"] == 1))
        news = [i for i in self.get("/api/summary")["items"] if i["kind"] == "chat"]
        self.assertEqual([(i["who"], i["text"]) for i in news], [("Sam", "Tropo Chat · Where?")])
        j = self.get("/api/chat?rev=0")
        self.assertEqual([p["text"] for p in j["posts"]], ["Fish are biting", "Where?"])
        self.assertEqual(j["name"], "Nathan")
        self.assertTrue(until(lambda: [(h["what"], h["name"]) for h in self.get("/api/chat")["here"]] == [("T-Display P4", "P4")]))
        self.assertNotIn("posts", self.get("/api/chat?rev=%d" % j["rev"]))
        self.c.post("/api/chat/read", json={}, headers=PANEL)
        self.assertEqual(self.get("/api/status")["unread"]["chat"], 0)
        # Taken down by who wrote it, and by nobody else
        mine, theirs = [p["id"] for p in j["posts"]]
        r = self.c.delete("/api/chat/" + theirs, headers=PANEL)
        self.assertEqual((r.status_code, "Only the device" in r.get_json()["error"]), (400, True))
        self.assertEqual(self.c.delete("/api/chat/" + mine, headers=PANEL).status_code, 200)
        self.assertTrue(until(lambda: [p["text"] for p in self.p4.state()["posts"]] == ["Where?"]))
        for bad in ({"text": "  "}, {"text": ""}, {}):
            self.assertEqual(self.c.post("/api/chat", json=bad, headers=PANEL).status_code, 400)

    def test_photos(self):
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (4000, 3000), (200, 30, 30)).save(b, "JPEG", quality=95)
        r = self.c.post("/api/chat", data={"text": "Look", "who": "Nathan", "photo": (io.BytesIO(b.getvalue()), "IMG_1.JPG")}, headers=PANEL)
        self.assertTrue(r.get_json()["ok"], r.data)
        pid = r.get_json()["id"]
        self.assertTrue(until(lambda: any(p["id"] == pid and p["photo"]["here"] for p in self.p4.state()["posts"])))
        self.assertEqual(self.c.get("/chat/%s.jpg" % pid).data, self.p4.photo(pid))
        self.assertEqual(Image.open(io.BytesIO(self.c.get("/chat/%s.jpg?small=1" % pid).data)).size, (640, 480))
        self.assertEqual(self.c.get("/chat/0000000000000000.jpg").status_code, 404)
        r = self.c.post("/api/chat", data={"text": "Look", "photo": (io.BytesIO(b"a letter"), "letter.txt")}, headers=PANEL)
        self.assertEqual((r.status_code, "isn't a photo" in r.get_json()["error"]), (400, True))
        self.c.delete("/api/chat/" + pid, headers=PANEL)
        self.assertEqual(self.c.get("/chat/%s.jpg" % pid).status_code, 404)
        self.assertTrue(until(lambda: not os.path.exists(self.pi.board.photo(int(pid, 16)))))

    def test_the_page_has_it_whatever_the_radio(self):
        with open(os.path.join(HERE, "..", "pi", "panel.html"), encoding="utf-8") as f:
            page = f.read()
        i = page.index('<button data-m="chat">')
        self.assertNotIn("w-dm32", page[i - 5:page.index("</button>", i)])
        part = page[page.index('<div id="m-chat"'):page.index("</section>", page.index('<div id="m-chat"'))]
        for needs_a_radio in ("w-dm32", "w-lily", "data-dm32"):
            self.assertNotIn(needs_a_radio, part)
        self.assertLess(part.index("A message board shared by every Tropo device on the same Wi-Fi"), part.index('id="ct-name"'))


if __name__ == "__main__":
    unittest.main()
