#!/usr/bin/env python3
# test_chat.py - Tropo Chat (pi/chat.py): several devices on one network, all of it on this computer: each on an address of
# its own in 127.0.0.0/8, where a packet for everybody goes to each of them, or gets lost.

import io
import os
import random
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import chat  # noqa: E402

PORT = 40000 + os.getpid() % 8000


def until(ok, s=10):
    end = time.monotonic() + s
    while not ok():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


class Air:
    """A network: who is on it, and how much of what is sent gets lost"""
    def __init__(self, loss=0.0):
        self.on, self.loss, self.sent = [], loss, 0

    def ways(self):
        return list(self.on)


class Lossy(chat.Chat):
    def _send(self, packet, to):
        for a in [to] if to else [(w, self.port) for w in self.ways()]:
            self.air.sent += 1
            if random.random() >= self.air.loss and self._sock is not None:
                self._sock.sendto(packet, a)


class ChatTest(unittest.TestCase):
    used = 0

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        random.seed(5)
        self.was, chat.HELLO_S = chat.HELLO_S, 1.0
        self.addCleanup(lambda: setattr(chat, "HELLO_S", self.was))
        self.n = 0

    def device(self, air, name, kind=chat.PI, at=None, start=True, **kw):
        self.n += 1
        ChatTest.used += 1                              # (a new one each time: another test's may still be closing)
        at = at or "127.0.%d.%d" % (os.getpid() % 250, 1 + ChatTest.used % 250)
        c = Lossy(os.path.join(self.tmp.name, name), kind, lambda: name, ways=air.ways, port=PORT, at=at, **kw)
        c.air, c.where = air, at
        if start:
            self.join(air, c)
        return c

    def join(self, air, c):
        air.on.append(c.where)
        c._end = False
        c.thread = threading.Thread(target=c.run, daemon=True)
        c.thread.start()

        def leave():
            if c.where in air.on:
                air.on.remove(c.where)
            c.close()
            c.thread.join(5)
        c.leave = leave
        self.addCleanup(leave)
        self.assertTrue(until(lambda: c._sock is not None))
        time.sleep(0.1)

    def texts(self, c):
        return [p["text"] for p in c.state()["posts"]]

    def test_a_message_is_on_all_of_them_at_once(self):
        air = Air()
        a, b, c = self.device(air, "tropo"), self.device(air, "Tropo Tab", chat.TABLET), self.device(air, "P4", chat.P4)
        a.post("Kia ora! \u2615\nLunch at 12", who="Kiri")
        self.assertTrue(until(lambda: len(self.texts(b)) == 1 and len(self.texts(c)) == 1, 2))
        p = b.state()["posts"][0]
        self.assertEqual((p["text"], p["who"], p["on"], p["what"], p["mine"]), ("Kia ora! \u2615\nLunch at 12", "Kiri", "tropo", "Pi", False))
        self.assertLess(abs(p["t"] - time.time()), 5)
        self.assertEqual((a.unread(), b.unread(), c.unread()), (0, 1, 1))
        self.assertEqual(b.newest()["who"], "Kiri")
        b.read()
        self.assertEqual((b.unread(), b.newest()), (0, None))
        b.post("On my way")                     # (it has no name yet: nobody's)
        self.assertTrue(until(lambda: self.texts(a) == self.texts(c) == ["Kia ora! \u2615\nLunch at 12", "On my way"], 2))
        self.assertTrue(until(lambda: [h["what"] for h in a.state()["here"]] == ["T-Display P4", "tablet"], 4))
        self.assertTrue(until(lambda: all(h["same"] for h in a.state()["here"]), 6))

    def test_one_that_was_off_gets_what_it_missed(self):
        air = Air()
        a = self.device(air, "a")
        for k in range(30):
            a.post("message %d" % k, who="A")
        late = self.device(air, "late")
        late_only = "written while I was away"
        self.assertTrue(until(lambda: len(self.texts(late)) == 30, 8))
        late.leave()
        a.post("while it was off", who="A")
        late.post(late_only, who="L")
        self.join(air, late)
        self.assertTrue(until(lambda: self.texts(a) == self.texts(late) and len(self.texts(a)) == 32, 10), (self.texts(a)[-3:], self.texts(late)[-3:]))

    def test_one_that_comes_hears_of_the_others_soon(self):
        chat.HELLO_S = 600.0                            # (not at their next turn)
        air = Air()
        a, b = self.device(air, "a"), self.device(air, "b", chat.TABLET)
        self.assertTrue(until(lambda: len(a.state()["here"]) == 1 and len(b.state()["here"]) == 1))
        c = self.device(air, "c", chat.P4, sure=lambda: False)
        self.assertTrue(until(lambda: [h["what"] for h in c.state()["here"]] == ["Pi", "tablet"], 5))
        self.assertTrue(c.now()[1], "and so what the time is")

    def test_much_is_lost_and_all_arrive(self):
        air = Air(loss=0.4)
        some = [self.device(air, "d%d" % k) for k in range(5)]
        for k in range(12):
            random.choice(some).post("m%d" % k, who="x")
            time.sleep(0.05)
        self.assertTrue(until(lambda: len({tuple(self.texts(d)) for d in some}) == 1 and len(self.texts(some[0])) == 12, 40),
                        [len(self.texts(d)) for d in some])

    def test_two_networks_and_one_on_both(self):
        house, hotspot = Air(), Air()
        a, b, pi = self.device(house, "a"), self.device(hotspot, "b"), self.device(house, "pi")
        hotspot.on.append(pi.where)
        pi.ways = lambda: [w for w in house.on + hotspot.on if w != pi.where]
        a.post("from the house", who="A")
        self.assertTrue(until(lambda: self.texts(b) == ["from the house"], 10))
        b.post("from the boat", who="B")
        self.assertTrue(until(lambda: self.texts(a) == ["from the house", "from the boat"], 10))

    def test_the_board_is_the_newest_hundred_everywhere(self):
        air = Air()
        a, b = self.device(air, "a"), self.device(air, "b", start=False)
        for k in range(130):
            a.post("a%d" % k, who="A")
        for k in range(20):
            b.post("b%d" % k, who="B")          # (it hasn't heard of the others: these are older than most of them)
        self.join(air, b)
        self.assertTrue(until(lambda: self.texts(a) == self.texts(b) and a.board.digest() == b.board.digest(), 15))
        self.assertEqual(len(self.texts(a)), chat.KEEP)
        time.sleep(3)
        sent = air.sent
        time.sleep(3)
        self.assertLess(air.sent - sent, 40)            # and then they are quiet

    def test_taken_down_everywhere(self):
        air = Air()
        a, b, c = self.device(air, "a"), self.device(air, "b"), self.device(air, "c")
        pid = a.post("wrong place", who="A")
        self.assertTrue(until(lambda: len(self.texts(b)) == len(self.texts(c)) == 1, 3))
        with self.assertRaisesRegex(ValueError, "Only the device it was written on"):
            b.down(pid)
        c.leave()
        a.down(pid)
        self.assertTrue(until(lambda: self.texts(b) == [], 3))
        self.join(air, c)                               # it still has it, and doesn't bring it back
        self.assertTrue(until(lambda: self.texts(c) == [], 8))
        time.sleep(1.5)
        self.assertEqual((self.texts(a), self.texts(b)), ([], []))
        with self.assertRaisesRegex(ValueError, "isn't there"):
            a.down(pid)

    def test_a_clock_that_isnt_right(self):
        air = Air()
        radio = self.device(air, "radio", chat.TBEAM, sure=lambda: False)
        radio.post("no idea when", who="R")
        p = radio.state()["posts"][0]
        self.assertIsNone(p["t"])
        b = self.device(air, "b")
        b.post("now", who="B")
        self.assertTrue(until(lambda: radio.off is not None and len(self.texts(b)) == 2, 5))
        real = time.time
        radio.off += 3600                               # (as if its own were an hour behind the others')
        radio.post("an hour on", who="R")
        self.assertTrue(until(lambda: "an hour on" in self.texts(b), 3))
        self.assertLess(abs(b.state()["posts"][-1]["t"] - real() - 3600), 5)
        # One days ahead isn't let onto the board by those who know better
        p = dict(id=77, t=int(real()) + 40 * chat.DAY, flags=0, kind=chat.PI, who="?", on="?", text="the future", mine=False)
        b.heard(radio._post(p), ("127.9.9.9", 1))
        self.assertNotIn("the future", self.texts(b))

    def test_it_is_kept(self):
        air = Air()
        a = self.device(air, "a")
        a.name_is("  Kiri \u0007 ")
        pid = a.post("kept")
        a.read()
        a.leave()
        again = chat.Chat(os.path.join(self.tmp.name, "a"), port=PORT)
        s = again.state()
        self.assertEqual((s["name"], s["posts"][0]["text"], s["posts"][0]["id"], s["posts"][0]["mine"], s["posts"][0]["who"], again.unread()),
                         ("Kiri", "kept", pid, True, "Kiri", 0))
        with open(os.path.join(self.tmp.name, "a", "chat.json"), "w") as f:
            f.write("{broken")
        self.assertEqual(chat.Chat(os.path.join(self.tmp.name, "a")).state()["posts"], [])

    def test_what_isnt_ours_does_nothing(self):
        a = chat.Chat(os.path.join(self.tmp.name, "a"), port=PORT)
        head = b"TCh1" + bytes([4, 1]) + b"abcdef"
        good = a._post(dict(id=5, t=int(time.time()), flags=0, kind=1, who="w", on="o", text="text"))
        good = good[:6] + b"abcdef" + good[12:]
        for d in (b"", b"TCh1", b"GET / HTTP/1.1", head, head + b"\xff" * 30, good[:-13], good[:30], head[:4] + bytes([2, 1]) + b"abcdef" + bytes([200]) + b"x" * 20,
                  head[:4] + bytes([1, 1]) + b"abcdef", head[:4] + bytes([9, 1]) + b"abcdef" + b"z" * 50):
            try:
                a.heard(d, ("127.0.0.9", 9))
            except (struct.error, IndexError, ValueError):
                pass
        self.assertEqual(self.texts(a), [])
        a.heard(good, ("127.0.0.9", 9))
        self.assertEqual(self.texts(a), ["text"])
        for _ in range(3000):                           # and nothing else gets out of it but those three
            d = bytearray(random.choice([good, a._hi(), a._have()]))
            for _ in range(random.randint(1, 6)):
                d[random.randrange(4, len(d))] = random.randrange(256)
            try:
                a.heard(bytes(d[:random.randint(5, len(d))]), ("127.0.0.%d" % random.randrange(1, 250), 9))
            except (struct.error, IndexError, ValueError):
                pass
            a._out.clear()
        a.board.save()
        self.assertLessEqual(len(a.state()["posts"]), chat.KEEP)

    @staticmethod
    def picture(size=(3000, 2000), noise=False, **kw):
        from PIL import Image
        im = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3)) if noise else Image.new("RGB", size, (30, 120, 60))
        im.paste((250, 200, 40), (0, 0, size[0] // 3, size[1] // 3))            # its top left corner
        b = io.BytesIO()
        im.save(b, "JPEG", quality=92, **kw)
        return b.getvalue()

    def test_a_photo_goes_with_a_message(self):
        from PIL import Image
        air = Air()
        a, b, c = self.device(air, "a"), self.device(air, "b"), self.device(air, "c")
        c.leave()
        e = Image.Exif()
        e[0x0112] = 6                                   # on its side; and where it was taken
        e.get_ifd(0x8825).update({1: "S", 2: (36.0, 50.0, 0.0), 3: "E", 4: (175.0, 42.0, 0.0)})
        pid = a.post("A kahawai", who="A", photo=self.picture(exif=e))
        self.assertTrue(until(lambda: self.texts(b) == ["A kahawai"], 3))
        self.assertTrue(until(lambda: b.state()["posts"][0]["photo"]["here"], 5))
        p = b.state()["posts"][0]["photo"]
        self.assertEqual((p["w"], p["h"]), (853, 1280))
        data = b.photo(pid)
        self.assertEqual(data, a.photo(pid))
        im = Image.open(io.BytesIO(data))
        self.assertEqual((im.size, dict(im.getexif()), im.info.get("progressive")), ((853, 1280), {}, None))
        self.assertGreater(im.getpixel((840, 20))[0], 200)                      # upright: that corner is at the top right
        self.assertNotIn(b"Exif", data)
        self.assertLess(len(b.photo(pid, small=True)), len(data))
        self.assertEqual(max(Image.open(io.BytesIO(b.photo(pid, small=True))).size), 640)
        # One that was off gets it from another than who took it
        a.leave()
        self.join(air, c)
        self.assertTrue(until(lambda: [p["photo"]["here"] for p in c.state()["posts"]] == [True], 12))
        self.assertEqual(c.photo(pid), data)
        # Taken down: its photo goes too
        self.join(air, a)
        a.down(pid)
        self.assertTrue(until(lambda: not self.texts(b) and not self.texts(c), 8))
        self.assertTrue(until(lambda: not any(n.endswith(".jpg") for x in (a, b, c) for n in os.listdir(x.board.photos)), 5))
        with self.assertRaisesRegex(ValueError, "isn't here"):
            b.photo(pid)

    def test_a_photo_posted_as_the_board_is_written_down(self):
        """When it is written down a photo that is no message's is cleared away: never one whose message is just being put up"""
        a = self.device(Air(), "Alpha", start=False)
        a.post("the first")
        put = a.board.put

        def as_it_is(pid, data):
            put(pid, data)

            def save():                                 # (as the program's own round does)
                with a.lock:
                    a.board.save()
            t = threading.Thread(target=save, daemon=True)
            t.start()
            t.join(0.3)
            self.saving = t
        a.board.put = as_it_is
        pid = a.post("a photo", photo=self.picture((800, 600)))
        self.saving.join(5)
        self.assertFalse(self.saving.is_alive())
        self.assertEqual(a.state()["posts"][-1]["photo"], {"w": 800, "h": 600, "here": True})
        self.assertGreater(len(a.photo(pid)), 1000)

    def test_photos_that_arent(self):
        a = chat.Chat(os.path.join(self.tmp.name, "a"))
        with self.assertRaisesRegex(ValueError, "isn't a photo"):
            a.post("x", photo=b"not a picture")
        self.assertEqual(self.texts(a), [])
        data, w, h = chat.shrink(self.picture((2600, 2600), noise=True))        # as hard to pack as a picture gets
        self.assertLessEqual(len(data), chat.PHOTO_MAX)
        a.post("", photo=self.picture((640, 480)))                              # without a word
        self.assertEqual(self.texts(a), [""])
        for bad in ("../../etc/passwd", "zz", "0" * 16, "-" + "1" * 15):
            with self.assertRaisesRegex(ValueError, "isn't here"):
                a.photo(bad)

    def test_a_photo_that_came_wrong_is_asked_for_elsewhere(self):
        air = Air()
        a, bad, c = self.device(air, "a"), self.device(air, "bad"), self.device(air, "c", start=False)
        pid = a.post("one", who="A", photo=self.picture())
        self.assertTrue(until(lambda: bad.state()["posts"] and bad.state()["posts"][0]["photo"]["here"], 5))
        whole = bad.photo(pid)
        with open(bad.board.photo(int(pid, 16)), "wb") as f:
            f.write(whole[:-2000] + bytes(2000))
        c._from[int(pid, 16)] = bad.where
        self.join(air, c)
        self.assertTrue(until(lambda: c.state()["posts"] and c.state()["posts"][0]["photo"]["here"], 12))
        self.assertEqual(c.photo(pid), whole)

    def test_text_is_cut_between_characters(self):
        self.assertEqual(chat.clean("a\tb\r\nc\x00", 99, lines=True), "a b\nc")
        self.assertEqual(chat.clean(" one\ntwo ", 99), "one two")
        for t in ("\u0101" * 300, "\U0001f44d\U0001f3fd" * 90, "e\u0301" * 200, "x" * 999):
            for most in range(1, 40):
                got = chat.clean(t, most)
                self.assertLessEqual(len(got.encode()), most)
                self.assertTrue(t.startswith(got))
        with self.assertRaisesRegex(ValueError, "nothing in that"):
            chat.Chat(os.path.join(self.tmp.name, "a")).post("  \n ")

    def test_where_a_packet_for_everybody_goes(self):
        for w in chat.broadcasts():
            self.assertRegex(w, r"^\d+\.\d+\.\d+\.\d+$")
        self.assertNotIn("127.255.255.255", chat.broadcasts())


if __name__ == "__main__":
    unittest.main()
