# The installer (pi/install.sh) and the folder it installs from agree: every program, page and unit in pi/ is copied
# to the Pi, nothing is named that isn't there, the units it turns on are the ones it copies, and a Pi that ran
# Kerchunk has that switched off rather than left fighting for the radio's cable.
import os
import re
import subprocess
import unittest

PI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi")
SYSTEM = {"bluetooth.service", "ModemManager.service", "triggerhappy.service", "cups.service", "cups-browsed.service",
          "apt-daily.timer", "apt-daily-upgrade.timer", "man-db.timer"}
KERCHUNK = {"kestrel-bridge.service", "sstv-rx.service", "tramper-pi.service", "tramper-mail.service",
            "tramper-fetch.timer", "tramper-fetch.service", "tramper-chrono.service", "tramper-rangefinder.service"}
WRITTEN = {"install.sh", "install.json", "version.json", "settings.json"}      # itself, and what it or the app writes


class TestInstaller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(PI, "install.sh"), encoding="utf-8") as f:
            cls.sh = f.read()
        cls.named = set(re.findall(r"(?<![\w/.-])([A-Za-z0-9_-]+\.(?:py|html|js|service|timer|sh|json))\b", cls.sh))
        cls.here = set(os.listdir(PI))

    def test_shell_reads_it(self):
        self.assertEqual(subprocess.run(["sh", "-n", os.path.join(PI, "install.sh")]).returncode, 0)

    def test_everything_in_the_folder_is_installed(self):
        parts = {f for f in self.here if f.endswith((".py", ".html", ".js", ".service", ".timer"))}
        self.assertEqual(sorted(parts - self.named), [])
        for f in ("tropo-usb.sh", "nanovna-flash.sh"):
            self.assertIn(f, self.named)
        # The 3D sea floor's page is a folder of its own, copied by its kinds of file: it has no other
        self.assertIn("install -m 644 sea3d/*.html sea3d/*.js /opt/tropo-pi/sea3d/", self.sh)
        self.assertEqual({f.rsplit(".", 1)[-1] for f in os.listdir(os.path.join(PI, "sea3d"))}, {"html", "js"})
        self.assertRegex(self.sh, r"install -m 644 [^\n]*maps/sea3d\.json[^\n]* /opt/tropo-pi/maps/")

    def test_nothing_named_is_missing(self):
        self.assertEqual(sorted(self.named - self.here - SYSTEM - KERCHUNK - WRITTEN), [])

    def test_units_turned_on_are_the_ones_copied(self):
        ours = {f for f in self.here if f.endswith((".service", ".timer"))}
        self.assertEqual(ours, {"tropo-bridge.service", "tropo-sstv.service", "tropo-pi.service", "tropo-mail.service",
                                "tropo-fetch.service", "tropo-fetch.timer"})
        enable = re.search(r"systemctl enable ((?:[^\n]*\\\n)*[^\n]*)", self.sh).group(1)
        self.assertEqual(set(re.findall(r"[\w-]+\.(?:service|timer)", enable)),
                         (ours - {"tropo-fetch.service"}) | {"bluetooth.service"})
        for unit in ours:
            with open(os.path.join(PI, unit), encoding="utf-8") as f:
                body = f.read()
            for path in re.findall(r"ExecStart=\S+ (/opt/tropo-pi/\S+)", body):
                self.assertIn(os.path.basename(path), self.here, unit)
            self.assertNotIn("tramper", body, unit)

    def test_a_pi_that_ran_kerchunk(self):
        # its units are stopped and switched off before ours start, its hotspot replaced, its files left alone
        off = self.sh.index("systemctl disable --now \"$u\"")
        self.assertLess(off, self.sh.index("systemctl enable bluetooth.service"))
        loop = self.sh[self.sh.rindex("for u in", 0, off):off]
        self.assertEqual(set(re.findall(r"[\w-]+\.(?:service|timer)", loop)), KERCHUNK)
        self.assertIn("nmcli connection delete tramper-hotspot", self.sh)
        self.assertNotRegex(self.sh, r"rm -rf? [^\n]*(/opt/tramper-pi|/var/lib/tramper-pi)")
        self.assertIn("cp -a \"/var/lib/tramper-pi/$f\" /var/lib/tropo-pi/", self.sh)
        carried = re.search(r"for f in ([^;]+); do\n\t\t\t\[ -e \"/var/lib/tramper-pi/\$f\" \]", self.sh).group(1).split()
        self.assertEqual(carried, ["gps", "packet", "dmr", "mail", "memos", "photos", "received", "codeplug", "nzart",
                                   "settings.json", "icon.png"])       # not its firmware builds, version or the rest


if __name__ == "__main__":
    unittest.main()
