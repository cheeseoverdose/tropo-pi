# The Pi's side of the radio's LINK command against bytes from the radio's own side: the replies below are what the
# Tropo firmware's code answered in its host test (tests/host/aprsRadioTest.c, test_klink_data: the debug link's LINK
# handler on the real radio core), copied as they came, and the requests are the ones that test sends and the
# firmware takes. So the two sides agree on every offset, not only each with its own idea of the other. When the
# firmware's format changes (docs/spec/debuglink.md 3.36), take the bytes again from that test.
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import radio_tlink  # noqa: E402
import tlink        # noqa: E402

# Each reply with its status byte (0: OK) first, as it is on the cable; radio_link hands the driver what follows it
POLL = bytes.fromhex("00010710b7c919000000000464020000000200000000000000020000000000000000000000000000000000000751315453542d37")
READ = bytes.fromhex(
    "0004481e010006037f05000000005a4c3054444b2d37000051315453542d3700000042700005090400000000fa000064030a"
    "11181f262d343b424950575e656c737a81888f969da4abb2b9c0c7ced5dce3eaf1f8ff060d141b222930373e454c535a6168"
    "6f767d848b9299a0a7aeb5bcc3cad1d8dfe6edf4fb020910171e252c333a41484f565d646b727980878e959ca3aab1b84270"
    "0105090400640000fa000064bfc6cdd4dbe2e9f0f7fe050c131a21282f363d444b525960676e757c838a91989fa6adb4bbc2"
    "c9d0d7dee5ecf3fa01080f161d242b323940474e555c636a71787f868d949ba2a9b0b7bec5ccd3dae1e8eff6fd040b121920"
    "272e353c434a51585f666d74423e0205090400c80000fa0000327b828990979ea5acb3bac1c8cfd6dde4ebf2f900070e151c"
    "232a31383f464d545b626970777e858c939aa1a8afb6bdc4cbd2")
ACK = bytes.fromhex("0001481e030006000021000300475a4c3054444b2d37000051315453542d37000000")
FILE_BYTES = bytes((i * 7 + 3) & 255 for i in range(400))      # that test's message bytes


class Clock:
    t = 50.0

    def __call__(self):
        return self.t


class TestAgainstTheFirmwaresBytes(unittest.TestCase):
    def test_poll(self):
        self.assertEqual(POLL[0], 0)
        st = radio_tlink.decode_poll(POLL[1:])
        self.assertEqual(st, {
            "version": 1, "on": True, "rx": True, "on_channel": True, "queued": False, "ack_due": False,
            "hz": 432650000, "ring": 0, "last": radio_tlink.LAST_NONE, "serial": 0, "blocks": 4, "cap": 100,
            "headers": 2, "heard_blocks": 2, "bad": 0, "sent": 2, "taken": 0, "acks": 0, "lost": 0, "top": 0,
            "call": "Q1TST-7"})
        self.assertEqual((st["blocks"], st["cap"]), (tlink.BURST_BLOCKS, tlink.CAP))
        self.assertEqual(tlink.level_name(st["top"]), "1 kbit/s (FM radio)")

    def test_a_burst_taken_by_the_radio(self):
        # a faster radio's DATA burst to us: the header, then three blocks of a 250-byte message
        recs = tlink.parse_records(READ[1:])
        self.assertEqual([k for k, _ in recs], ["H", "B", "B", "B"])
        h = recs[0][1]
        self.assertEqual((h["kind"], h["level"], h["top"], h["nblk"], h["blen"], h["burst"], h["src"], h["dst"]),
                         (tlink.K_DATA, 0, 6, 3, 127, 5, "ZL0TDK-7", "Q1TST-7"))
        self.assertEqual([(b["idx"], b["burst4"], b["msg"], b["ptype"], b["offset"], b["total"], len(b["data"]))
                          for _, b in recs[1:]], [(0, 5, 9, tlink.PT_FILE, 0, 250, 100), (1, 5, 9, tlink.PT_FILE, 100, 250, 100),
                                                  (2, 5, 9, tlink.PT_FILE, 200, 250, 50)])
        # ... and the engine puts the message together from them
        e = tlink.Engine(now=Clock())
        e.set_call("Q1TST-7")
        e.records(recs)
        ev = e.events()
        self.assertEqual(ev[-1], ("deliver", "ZL0TDK-7", "Q1TST-7", tlink.PT_FILE, FILE_BYTES[:250], 9))
        self.assertEqual([x[3:5] for x in ev if x[0] == "receiving"], [(100, 250), (200, 250), (250, 250)])
        self.assertEqual(e.peer_list()[0]["name"], "15 kbit/s")

    def test_a_burst_of_ours_and_its_acknowledgement(self):
        # the same burst that test hands the firmware (150 bytes to ZL0TDK-7, message 33, burst 0x21, two blocks), as
        # the engine and the driver's encoders make it
        e = tlink.Engine(now=Clock(), rand=lambda: 0.0)
        e.set_call("Q1TST-7")
        e.next_msg, e.next_no = 33, 0x21
        handle = e.send("ZL0TDK-7", tlink.PT_FILE, FILE_BYTES[:150])
        b = e.next_burst()
        self.assertEqual((b["kind"], b["dst"], b["no"], b["flags"], b["blen"], len(b["slots"])),
                         (tlink.K_DATA, "ZL0TDK-7", 0x21, 0, 127, 2))
        self.assertEqual(b["slots"][0], bytes([0, 33, tlink.PT_FILE, 0, 0, 0, 150, 0, 0, 100]) + FILE_BYTES[:100])
        self.assertEqual(b["slots"][1], bytes([1, 33, tlink.PT_FILE, 100, 0, 0, 150, 0, 0, 50]) + FILE_BYTES[100:150])
        self.assertEqual(radio_tlink.encode_send(b["kind"], b["no"], b["flags"], len(b["slots"]), b["blen"], b["dst"]),
                         bytes([radio_tlink.OP_SEND, 1, 0x21, 0, 2, 127]) + b"ZL0TDK-7")
        # a slot goes in pieces a request can hold, each to its place in the staging area (slot 1 begins at 112)
        puts = [radio_tlink.encode_put(1 * radio_tlink.SLOT + at, b["slots"][1][at:at + radio_tlink.PUT_MAX])
                for at in range(0, len(b["slots"][1]), radio_tlink.PUT_MAX)]
        self.assertEqual([p[:3] for p in puts], [bytes([radio_tlink.OP_PUT, 112, 0])])
        self.assertTrue(all(len(p) <= 64 for p in puts))
        self.assertEqual(radio_tlink.encode_put(3 * 112 + 61, b"x")[:3], bytes([radio_tlink.OP_PUT, 0x8D, 0x01]))
        e.burst_taken()
        e.burst_result(True)
        # the other radio's acknowledgement, as the firmware hands it over: both blocks, and how fast that radio can go
        recs = tlink.parse_records(ACK[1:])
        self.assertEqual(len(recs), 1)
        h = recs[0][1]
        self.assertEqual((h["kind"], h["burst"], h["bitmap"], h["rssi"], h["top"], h["src"], h["dst"]),
                         (tlink.K_ACK, 0x21, 3, 71, 6, "ZL0TDK-7", "Q1TST-7"))
        e.records(recs)
        self.assertEqual(e.events()[-1][:5], ("progress", handle, tlink.DELIVERED, 150, 150))


if __name__ == "__main__":
    unittest.main()
