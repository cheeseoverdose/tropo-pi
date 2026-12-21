#!/usr/bin/env python3
# test_codeplug_edit.py - the Pi's own codeplug editor (pi/codeplug_edit.py): the fields as the radio encodes them, the
# editor's operations on an image and the references they keep whole, what changed, the working copy; and, with a
# Tramper Nav Basic checkout whose cpsSim is built, the radio's own reader: a simulated radio's codeplug read over the
# cable reads the same here as the radio reads it, and one edited here, written back and read by the radio, reads as
# edited.
#
#   python3 -m unittest discover -s tests
#   RFOUNDRY_CHECKOUT=../tramper-nav-basic python3 -m unittest discover -s tests

import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pi"))
import codeplug_edit as ce  # noqa: E402
import codeplug_store  # noqa: E402

CHECKOUT = os.environ.get("RFOUNDRY_CHECKOUT", "")
CPSSIM = os.path.join(CHECKOUT, "tests", "host", "cpsSim")


def blank():
    """An image as a backup of a radio with nothing stored holds it: erased (0xFF) everywhere"""
    return bytearray(b"\xff" * codeplug_store.IMAGE_SIZE)


def fm(name, mhz, **kw):
    c = {"name": name, "rx_hz": round(mhz * 1e6), "mode": "fm"}
    c.update(kw)
    return c


class TestFields(unittest.TestCase):
    def test_frequency(self):
        b = bytearray(4)
        ce.put_freq(b, 0, 438500000)
        self.assertEqual(bytes(b), bytes([0x00, 0x00, 0x85, 0x43]))   # open-firmware-cps.md 7.3.3's example
        self.assertEqual(ce.freq(b, 0), 438500000)
        self.assertIsNone(ce.freq(b"\xff" * 4, 0))
        self.assertIsNone(ce.freq(bytes(4), 0))

    def test_tones(self):
        self.assertEqual(ce.tone_word("88.5"), 0x0885)
        self.assertEqual(ce.tone_word("D023N"), 0x8023)
        self.assertEqual(ce.tone_word("D023I"), 0xC023)
        self.assertEqual(ce.tone_word(""), 0xFFFF)
        for w, t in ((0x0885, "88.5"), (0x8023, "D023N"), (0xC754, "D754I"), (0, ""), (0xFFFF, ""), (0x8029, ""),
                     (0x4885, ""), (0x0100, "")):
            self.assertEqual(ce.tone(w), t, hex(w))
        for bad in ("88.6", "D028N", "D999N", "loud"):
            with self.assertRaises(ce.EditError):
                ce.tone_word(bad)

    def test_power(self):
        # The radio's own scale for its five levels (core/codeplug power_to_byte / power_from_byte, 5 levels)
        self.assertEqual([ce.power_byte(k) for k in range(5)], [1, 3, 6, 8, 10])
        self.assertEqual([ce.power_of(b) for b in range(1, 11)], [0, 0, 1, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual([ce.power_of(ce.power_byte(k)) for k in range(5)], [0, 1, 2, 3, 4])
        self.assertIsNone(ce.power_of(0))
        self.assertEqual(ce.power_byte(None), 0)

    def test_names(self):
        self.assertEqual(ce.clean_name("Ngāruawāhia"), "Ngaruawahia")
        self.assertEqual(ce.clean_name("  Ruapehu’s hut "), "Ruapehu's hut")
        for bad in ("", "   ", "A" * 17, "雪山", "tab\there"):
            with self.assertRaises(ce.EditError):
                ce.clean_name(bad)
        self.assertEqual(ce.clean_name("ZL1ABC", 8), "ZL1ABC")


class TestEditor(unittest.TestCase):
    def setUp(self):
        self.ed = ce.Editor(blank())

    def test_a_codeplug_from_nothing(self):
        ed = self.ed
        ed.general({"name": "ZL1ABC", "dmr_id": 5300123})
        tg = ed.contact({"name": "NZ Wide", "id": 530, "type": "group"})
        ed.contact({"name": "Sam", "id": 5300456, "type": "private", "ts": 2})
        allc = ed.contact({"name": "All call", "type": "all"})
        lst = ed.group_list({"name": "NZ", "contacts": [tg, allc]})
        a = ed.channel(fm("Ngāruawāhia", 146.625, tx_hz=146025000, rx_tone="", tx_tone="123.0", wide=False, power=4,
                          tot=180))
        b = ed.channel(fm("Simplex", 146.5, power=None, rx_only=True, skip=True, vox=True, burst=True, wide=True,
                          rx_tone="D023N", tx_tone="D023N"))
        c = ed.channel({"name": "DMR S1", "rx_hz": 439550000, "mode": "dmr", "cc": 1, "ts": 2, "contact": tg,
                        "list": lst, "dmo": True, "power": 2})
        z = ed.zone({"name": "Home", "channels": [c, a, b]})
        m = ed.model()
        self.assertEqual(m["general"], {"name": "ZL1ABC", "dmr_id": 5300123})
        self.assertEqual((a, b, c, z), (1, 2, 3, 0))
        ch = {x["n"]: x for x in m["channels"]}
        self.assertEqual(ch[1], {"n": 1, "name": "Ngaruawahia", "rx_hz": 146625000, "tx_hz": 146025000, "mode": "fm",
                                 "power": 4, "tot": 180, "rx_tone": "", "tx_tone": "123.0", "wide": False, "cc": 0,
                                 "ts": 1, "contact": 0, "list": 0, "rx_only": False, "skip": False, "vox": False,
                                 "dmo": False, "burst": False})
        self.assertEqual((ch[2]["tx_hz"], ch[2]["power"], ch[2]["rx_tone"], ch[2]["wide"], ch[2]["rx_only"],
                          ch[2]["skip"], ch[2]["vox"], ch[2]["burst"]), (146500000, None, "D023N", True, True, True,
                                                                         True, True))
        self.assertEqual((ch[3]["mode"], ch[3]["cc"], ch[3]["ts"], ch[3]["contact"], ch[3]["list"], ch[3]["dmo"],
                          ch[3]["power"]), ("dmr", 1, 2, tg, lst, True, 2))
        self.assertEqual(m["zones"], [{"slot": 0, "name": "Home", "channels": [3, 1, 2]}])
        self.assertEqual(m["contacts"], [{"n": 1, "name": "NZ Wide", "id": 530, "type": "group", "ts": 0},
                                         {"n": 2, "name": "Sam", "id": 5300456, "type": "private", "ts": 2},
                                         {"n": 3, "name": "All call", "id": 16777215, "type": "all", "ts": 0}])
        self.assertEqual(m["lists"], [{"n": 1, "name": "NZ", "contacts": [1, 3]}])
        # The erased banks and tables were set up as the radio's own editor does: zeroed bitmaps, the 80-channel layout
        img = ed.img
        self.assertEqual(img[ce.BANK0], 0x07)
        self.assertEqual(bytes(img[ce.BANK0 + 1:ce.BANK0 + 16]), bytes(15))
        self.assertLessEqual(img[ce.ZONE_LAYOUT], 4)
        self.assertEqual(img[ce.LIST_COUNTS], 3)
        self.assertEqual(bytes(img[ce.LIST_COUNTS + 1:ce.LIST_COUNTS + ce.LISTS]), bytes(ce.LISTS - 1))
        # A channel in bank 2 (number 300): its bank's bitmap too
        n = ed.channel(dict(fm("Far", 145.5), n=300))
        self.assertEqual(n, 300)
        self.assertEqual(ce.read_channel(img, 300)["name"], "Far")
        self.assertEqual(ed.channel(fm("Next", 145.55)), 4)

    def test_references_kept_whole(self):
        ed = self.ed
        tg = ed.contact({"name": "TG 1", "id": 1, "type": "group"})
        tg2 = ed.contact({"name": "TG 2", "id": 2, "type": "group"})
        lst = ed.group_list({"name": "Both", "contacts": [tg, tg2]})
        chans = [ed.channel({"name": "D%d" % k, "rx_hz": 438000000 + k * 12500, "mode": "dmr", "contact": tg,
                             "list": lst}) for k in range(4)]
        ed.zone({"name": "Z1", "channels": chans})
        ed.zone({"name": "Z2", "channels": chans[::-1]})
        ed.delete_channel(chans[1])
        self.assertEqual([z["channels"] for z in ed.model()["zones"]], [[1, 3, 4], [4, 3, 1]])
        ed.delete_contact(tg)
        m = ed.model()
        self.assertEqual(m["lists"][0]["contacts"], [tg2])
        self.assertTrue(all(c["contact"] == 0 for c in m["channels"]))
        ed.delete_list(lst)
        m = ed.model()
        self.assertEqual(m["lists"], [])
        self.assertTrue(all(c["list"] == 0 for c in m["channels"]))
        with self.assertRaisesRegex(ce.EditError, "doesn't exist"):
            ed.channel({"name": "X", "rx_hz": 438500000, "mode": "dmr", "contact": tg})
        with self.assertRaisesRegex(ce.EditError, "doesn't exist"):
            ed.zone({"name": "Z3", "channels": [2]})
        # A zone moved up the radio's list swaps slots with the one above
        self.assertEqual(ed.move_zone(1, -1), 0)
        self.assertEqual([z["name"] for z in ed.model()["zones"]], ["Z2", "Z1"])
        ed.delete_zone(0)
        self.assertEqual([(z["slot"], z["name"]) for z in ed.model()["zones"]], [(1, "Z1")])
        self.assertEqual(ed.zone({"name": "Z4", "channels": []}), 0)       # the free slot again

    def test_bytes_it_doesnt_know_stay(self):
        ed = self.ed
        n = ed.channel(fm("Rep", 146.7, tx_hz=146100000, tx_tone="127.3"))
        _, _, at = ce.channel_at(n)
        img = ed.img
        # What a CPS or the radio set that this editor doesn't show: the location, APRS, talker alias, SFR, squelch
        img[at + 0x1A] = 0x12
        img[at + 0x1C:at + 0x20] = b"\x34\x56\x78\x9a"
        img[at + 0x26] |= 0x08 | 0x02 | 0x01
        img[at + 0x2D] = 3
        img[at + 0x30] = 0x0A
        img[at + 0x25] = 0x51
        img[at + 0x37] = 7
        before = bytes(img[at:at + ce.CH_SIZE])
        ed.channel(dict(fm("Repeater", 146.7, tx_hz=146100000, tx_tone="127.3"), n=n))
        after = bytes(img[at:at + ce.CH_SIZE])
        diff = [k for k in range(ce.CH_SIZE) if before[k] != after[k]]
        self.assertEqual(diff, list(range(3, 8)))                         # the name's "eater" only
        ed.channel(dict(fm("Repeater", 146.7, tx_hz=146100000, tx_tone="127.3", burst=True), n=n))
        self.assertEqual(img[at + 0x2A] & 0x40, 0x40)
        self.assertEqual(img[at + 0x26] & 0x0B, 0x0B)

    def test_checks(self):
        ed = self.ed
        for bad, why in ((fm("", 146.5), "empty"), (fm("Low", 30.0), "receives"),
                         (fm("Air", 120.5), "sends on 136-174"), (fm("Big", 146.5, tot=4000), "Time-out"),
                         ({"name": "D", "rx_hz": 120500000, "mode": "dmr", "rx_only": True}, "DMR channel"),
                         (fm("Odd", 146.5, power=7), "Power"), (fm("Tone", 146.5, tx_tone="100.1"), "CTCSS")):
            with self.assertRaisesRegex(ce.EditError, why):
                ed.channel(bad)
        self.assertEqual(ed.channel(fm("Air", 120.5, rx_only=True)), 1)    # receive only: fine
        with self.assertRaisesRegex(ce.EditError, "DMR ID"):
            ed.general({"name": "ZL1ABC", "dmr_id": 99999999})
        with self.assertRaisesRegex(ce.EditError, "8 at most"):
            ed.general({"name": "ZL1ABCDEF", "dmr_id": 1})
        with self.assertRaisesRegex(ce.EditError, "80 channels"):
            ed.zone({"name": "Big", "channels": list(range(1, 82))})

    def test_changes(self):
        ed = self.ed
        ed.channel(fm("A", 146.5))
        ed.channel(fm("B", 146.55))
        base = ed.model()
        ed.channel(dict(fm("A2", 146.5), n=1))
        ed.delete_channel(2)
        ed.channel(fm("C", 146.6))
        ed.zone({"name": "Z", "channels": [1]})
        ch = ce.changes(base, ed.model())
        self.assertEqual(ch["channels"], [0, 2, 0])     # 1 renamed; 2 deleted, and "C" took its number
        self.assertEqual(ch["zones"], [1, 0, 0])
        self.assertEqual(ch["total"], 3)

    def test_old_zone_layout(self):
        # A codeplug with the old 16-channel zones: rewritten in the 80-channel layout, every zone kept
        img = blank()
        img[ce.ZONE_BITMAP:ce.ZONE_BITMAP + 32] = bytes(32)
        ed = ce.Editor(img)
        for k in range(20):
            ed.channel(fm("C%d" % k, 146.0 + k * 0.025))
        for slot, (name, chans) in enumerate((("Old A", [1, 2, 3]), ("Old B", [4, 5]))):
            at = ce.ZONE_DATA + slot * 0x30
            ed.img[at:at + 0x30] = bytes(0x30)
            ce.put_name(ed.img, at, name)
            for i, c in enumerate(chans):
                ce._put16(ed.img, at + 16 + 2 * i, c)
            ed.img[ce.ZONE_BITMAP] |= 1 << slot
        ed.img[ce.ZONE_LAYOUT] = 0xFF               # the second zone's name's last byte: the 16-channel layout
        self.assertEqual(ce.zone_record(ed.img), 0x30)
        self.assertEqual([z["channels"] for z in ed.model()["zones"]], [[1, 2, 3], [4, 5]])
        ed.zone({"name": "New", "channels": list(range(1, 21))})
        self.assertEqual(ce.zone_record(ed.img), 0xB0)
        self.assertEqual([(z["name"], len(z["channels"])) for z in ed.model()["zones"]],
                         [("Old A", 3), ("Old B", 2), ("New", 20)])


class TestWorkingCopy(unittest.TestCase):
    def test_save_and_discard(self):
        tmp = tempfile.TemporaryDirectory()
        old = codeplug_store.ROOT
        codeplug_store.ROOT = tmp.name
        try:
            self.assertEqual(ce.working("radio1"), (None, None))
            img = blank()
            img[0x100] = 7
            meta = ce.save("radio1", img, "20261217-120000-abcdef12")
            m, got = ce.working("radio1")
            self.assertEqual((m["base"], got), ("20261217-120000-abcdef12", bytes(img)))
            self.assertEqual(m["sha256"], meta["sha256"])
            self.assertEqual(codeplug_store.backups("radio1"), [])      # not a backup
            ce.discard("radio1")
            self.assertEqual(ce.working("radio1"), (None, None))
        finally:
            codeplug_store.ROOT = old
            tmp.cleanup()


# --- against the radio's own reader ---
LINE = re.compile(r'^(\w+) (\d+) "([^"]*)"(.*)$')


def radio_view(cpssim, *args):
    """cpsSim --detail, as {"general", "channels", "zones", "contacts", "lists"} in this editor's terms"""
    out = subprocess.run([cpssim] + list(args) + ["--detail"], capture_output=True, text=True, timeout=60).stdout
    view = {"channels": [], "zones": [], "contacts": [], "lists": []}
    for line in out.splitlines():
        if line.startswith("general"):
            g = re.match(r'general name "([^"]*)" id (\d+)', line)
            view["general"] = {"name": g.group(1), "dmr_id": int(g.group(2))}
            continue
        m = LINE.match(line)
        if not m:
            continue
        kind, n, name, rest = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        if kind == "channel":
            f = rest.split()
            d = dict(zip(f[0::2], f[1::2]))
            tone = lambda t: "" if t == "-" else t     # noqa: E731
            view["channels"].append({
                "n": n, "name": name, "rx_hz": int(d["rx"]), "tx_hz": int(d["tx"]),
                "mode": "dmr" if d["mode"] == "1" else "fm", "tot": int(d["tot"]), "rx_tone": tone(d["rxtone"]),
                "tx_tone": tone(d["txtone"]), "wide": d["bw"] == "1", "cc": int(d["cc"]), "ts": int(d["ts"]),
                "contact": int(d["contact"]), "list": int(d["list"]), "rx_only": d["rxonly"] == "1",
                "skip": d["skip"] == "1", "vox": d["vox"] == "1", "dmo": d["dmo"] == "1",
                "burst": d["burst"] == "1", "default_power": d["power"] == "255"})
        elif kind == "zone":
            view["zones"].append({"name": name, "channels": [int(x) for x in rest.lstrip(":").split()]})
        elif kind == "contact":
            f = rest.split()
            d = dict(zip(f[0::2], f[1::2]))
            view["contacts"].append({"n": n, "name": name, "id": int(d["id"]),
                                     "type": ce.CONTACT_TYPES[int(d["type"])], "ts": int(d["ts"])})
        elif kind == "list":
            view["lists"].append({"n": n, "name": name, "contacts": [int(x) for x in rest.lstrip(":").split()]})
    return view


def ours(model):
    """Our decode in the same terms"""
    chans = []
    for c in model["channels"]:
        c = dict(c)
        c["default_power"] = c.pop("power") is None
        chans.append(c)
    return {"general": model["general"], "channels": chans,
            "zones": [{"name": z["name"], "channels": z["channels"]} for z in model["zones"]],
            "contacts": model["contacts"], "lists": model["lists"]}


@unittest.skipUnless(CHECKOUT and os.access(CPSSIM, os.X_OK), "needs RFOUNDRY_CHECKOUT with tests/host/cpsSim built")
class TestAgainstTheRadio(unittest.TestCase):
    def tools(self, *args):
        import json
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "pi", "radio_tools.py"), "--tools",
                            CHECKOUT] + list(args), capture_output=True, text=True, timeout=120)
        lines = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
        end = lines[-1] if lines else {"error": p.stdout + p.stderr}
        self.assertIn("result", end, end)
        return end["result"]

    def test_read_edit_write(self):
        from fake_radio import FakeRadio
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        first = os.path.join(tmp.name, "first.bin")
        with FakeRadio(CPSSIM) as radio:
            self.tools("--port", radio.port, "backup", "--out", first)
        with open(first, "rb") as f:
            img = f.read()
        # Read: what the radio reads of its codeplug, this editor reads the same
        self.assertEqual(ours(ce.decode(img)), radio_view(CPSSIM, "--populate"))

        # Edit: every kind of record, and the references
        ed = ce.Editor(img)
        ed.general({"name": "ZL1ABC", "dmr_id": 5300123})
        tg = ed.contact({"name": "NZ Wide", "id": 530, "type": "group"})
        pc = ed.contact({"name": "Sam", "id": 5300456, "type": "private", "ts": 2})
        ed.contact({"name": "All call", "type": "all"})
        lst = ed.group_list({"name": "NZ", "contacts": [tg, pc]})
        ed.channel(dict(fm("Pirongia", 146.625, tx_hz=146025000, tx_tone="123.0", power=4, tot=180, wide=True),
                        n=1))
        ed.channel(fm("Simplex D", 146.5, rx_tone="D023N", tx_tone="D754I", rx_only=True, skip=True, vox=True,
                      burst=True))
        ed.channel({"name": "DMR 439", "rx_hz": 439550000, "mode": "dmr", "cc": 3, "ts": 2, "contact": tg,
                    "list": lst, "dmo": True, "power": 1, "n": 200})
        ed.delete_channel(4)                    # in the populated zone: it leaves the zone
        ed.zone({"name": "Tramping", "channels": [200, 1, 41]})
        ed.move_zone(1, -1)
        edited = bytes(ed.img)
        changed = os.path.join(tmp.name, "changed.bin")
        with open(changed, "wb") as f:
            f.write(edited)
        dump = os.path.join(tmp.name, "dump.bin")
        # Write: the same simulated radio, the edited codeplug written back over the cable and compared
        with FakeRadio(CPSSIM, args=("--populate", "--dump", dump)) as radio:
            self.tools("--port", radio.port, "restore", "--image", changed)
        view = radio_view(CPSSIM, "--image", dump)
        self.assertEqual(ours(ce.decode(edited)), view)
        self.assertEqual([z["name"] for z in view["zones"]], ["Tramping", "Sim zone"])
        self.assertNotIn(4, view["zones"][1]["channels"])
        self.assertEqual(view["general"], {"name": "ZL1ABC", "dmr_id": 5300123})


if __name__ == "__main__":
    unittest.main()
