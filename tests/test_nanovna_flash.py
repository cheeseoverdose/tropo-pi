#!/usr/bin/env python3
# test_nanovna_flash.py - nanovna-flash (pi/nanovna-flash.sh), firmware onto a NanoVNA from the Pi with dfu-util: a
# backup of the whole flash, sized from what the bootloader says (an H's 128 KB, an H4's 256 KB); a .bin saved, flashed
# and read back; a write that comes back different caught; a file that isn't firmware, or is too big, refused before
# anything is touched; no NanoVNA in DFU mode; a backup put back; a .dfu flashed at its own address. dfu-util is a
# stand-in here, with a file for the NanoVNA's flash.
#
#   python3 -m unittest discover -s tests

import os
import struct
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi", "nanovna-flash.sh")

FAKE_DFU = r'''#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(" ".join(args) + "\n")
if "-l" in args:
    if not os.environ.get("FAKE_NODEV"):
        print('Found DFU: [0483:df11] ver=2200, devnum=5, cfg=1, intf=0, path="1-1.2", alt=1, '
              'name="@Option Bytes  /0x1FFFF800/01*016 e", serial="FFFFFFFEFFFF"')
        print('Found DFU: [0483:df11] ver=2200, devnum=5, cfg=1, intf=0, path="1-1.2", alt=0, '
              'name="@Internal Flash  /0x08000000/%s", serial="FFFFFFFEFFFF"' % os.environ["FAKE_PAGES"])
    sys.exit(0)
def opt(name):
    return args[args.index(name) + 1] if name in args else None
flash = os.environ["FAKE_FLASH"]
data = bytearray(open(flash, "rb").read())
s = opt("-s")
if opt("-U"):
    out = opt("-U")
    if os.path.exists(out):                     # as dfu-util: it never writes over a file
        print("Cannot open file %s for writing: File exists" % out, file=sys.stderr)
        sys.exit(74)
    addr, _, length = s.partition(":")
    start = int(addr, 16) - 0x08000000
    with open(out, "wb") as f:
        f.write(data[start:start + int(length)])
    sys.exit(0)
if opt("-D"):
    src = bytearray(open(opt("-D"), "rb").read())
    if s is None:                               # a DfuSe file: its address is inside it
        sys.exit(0)
    if os.environ.get("FAKE_CORRUPT"):
        src[100] ^= 0xFF
    start = int(s, 16) - 0x08000000
    data[start:start + len(src)] = src
    open(flash, "wb").write(data)
    sys.exit(0)
sys.exit(1)
'''


def firmware(size, seed):
    """An STM32 image: its stack in RAM, its reset address in flash, then something to tell builds apart"""
    body = bytes((i * seed + 7) & 0xFF for i in range(size - 8))
    return struct.pack("<II", 0x20004000, 0x08000EB1) + body


class NanovnaFlash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.dfu = os.path.join(t, "dfu-util")
        with open(self.dfu, "w") as f:
            f.write(FAKE_DFU)
        os.chmod(self.dfu, 0o755)
        self.flash = os.path.join(t, "flash.bin")
        self.log = os.path.join(t, "dfu.log")
        self.work = os.path.join(t, "work")
        os.makedirs(self.work)
        self.old = firmware(90000, 3)
        self.cal = b"\xA5" * 2048                   # a calibration slot near the end
        self.size = 131072
        self.set_flash(self.size)
        self.env = dict(os.environ, DFU_UTIL=self.dfu, FAKE_FLASH=self.flash, FAKE_LOG=self.log,
                        FAKE_PAGES="064*0002Kg")

    def tearDown(self):
        self.tmp.cleanup()

    def set_flash(self, size):
        image = bytearray(b"\xFF" * size)
        image[:len(self.old)] = self.old
        image[size - 8192:size - 8192 + len(self.cal)] = self.cal
        with open(self.flash, "wb") as f:
            f.write(image)

    def flash_now(self):
        with open(self.flash, "rb") as f:
            return f.read()

    def put(self, name, data):
        path = os.path.join(self.work, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def run_it(self, *args, **env):
        return subprocess.run(["sh", SCRIPT] + list(args), capture_output=True, text=True, cwd=self.work,
                              env=dict(self.env, **env), timeout=60)

    def backups(self):
        return sorted(n for n in os.listdir(self.work) if n.startswith("nanovna-backup-"))

    def test_backup_is_the_whole_flash(self):
        r = self.run_it("--backup", "saved.bin")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.work, "saved.bin"), "rb") as f:
            self.assertEqual(f.read(), self.flash_now())
        self.assertIn("Saved: saved.bin", r.stdout)

    def test_an_h4s_flash_is_backed_up_whole_too(self):
        self.size = 262144
        self.set_flash(self.size)
        r = self.run_it("--backup", "h4.bin", FAKE_PAGES="128*0002Kg")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.path.getsize(os.path.join(self.work, "h4.bin")), 262144)

    def test_flash_saves_writes_and_checks(self):
        new = self.put("analyzer.bin", firmware(100000, 5))
        r = self.run_it(new)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        image = self.flash_now()
        with open(new, "rb") as f:
            self.assertEqual(image[:100000], f.read())
        self.assertEqual(image[self.size - 8192:self.size - 8192 + len(self.cal)], self.cal)  # calibration kept
        self.assertIn("Checked: the NanoVNA has exactly", r.stdout)
        self.assertIn("Switch the NanoVNA off and on", r.stdout)
        (saved,) = self.backups()
        with open(os.path.join(self.work, saved), "rb") as f:
            self.assertEqual(f.read()[:len(self.old)], self.old)    # what was there before, kept

    def test_a_write_that_reads_back_wrong_is_caught(self):
        new = self.put("analyzer.bin", firmware(100000, 5))
        r = self.run_it(new, FAKE_CORRUPT="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("isn't what was sent", r.stderr)
        self.assertIn("--restore", r.stderr)

    def test_not_firmware_or_too_big_is_refused_before_anything(self):
        before = self.flash_now()
        junk = self.put("photo.bin", b"\xDE\xAD\xBE\xEF" * 2000)
        r = self.run_it(junk)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("doesn't look like NanoVNA firmware", r.stderr)
        big = self.put("big.bin", firmware(self.size + 4, 5))
        r = self.run_it(big)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("doesn't fit", r.stderr)
        self.assertEqual(self.flash_now(), before)
        self.assertEqual(self.backups(), [])
        with open(self.log) as f:
            self.assertNotIn("-D", f.read())

    def test_no_nanovna_in_dfu_mode(self):
        new = self.put("analyzer.bin", firmware(100000, 5))
        r = self.run_it(new, FAKE_NODEV="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no NanoVNA in DFU mode", r.stderr)

    def test_restore_puts_a_backup_back(self):
        self.assertEqual(self.run_it("--backup", "before.bin").returncode, 0)
        self.assertEqual(self.run_it(self.put("analyzer.bin", firmware(100000, 5))).returncode, 0)
        r = self.run_it("--restore", "before.bin")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.work, "before.bin"), "rb") as f:
            self.assertEqual(self.flash_now(), f.read())

    def test_a_dfu_file_goes_at_its_own_address(self):
        dfu = self.put("analyzer.dfu", b"DfuSe\x01" + bytes(300))
        r = self.run_it(dfu)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.log) as f:
            self.assertIn("-d 0483:df11 -a 0 -D %s" % dfu, f.read())
        self.assertEqual(len(self.backups()), 1)


if __name__ == "__main__":
    unittest.main()
