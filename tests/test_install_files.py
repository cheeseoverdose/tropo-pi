# The installer (pi/install.sh) and the folder it installs from agree: every program, page and unit in pi/ is copied
# to the Pi, nothing is named that isn't there, the units it turns on are the ones it copies, and a Pi that ran
# Kerchunk has that switched off rather than left fighting for the radio's cable. And two of its steps run for real
# under sh with stand-ins: the hotspot made again on the band it was on (5 GHz where the Pi page put it there), and the
# shack Pi's USB Wi-Fi adapter kept from dozing, against a made-up /sys and /etc.
import os
import re
import subprocess
import tempfile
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

    def hotspot_step(self, band_now, widths=True, five=True):
        """The installer making the hotspot again, under sh with nmcli a stand-in: band_now is the band of the one
        there is ("" for none yet), widths whether this NetworkManager knows channel widths, five whether it takes
        5 GHz at all. (How it ended, the band, channel and width of each hotspot it tried to make)"""
        a = self.sh.index("FIVE=\n")
        read = self.sh[a:self.sh.index("\n", self.sh.index("|| FIVE=1", a)) + 1]
        b = self.sh.index("hotspot() {")
        make = self.sh[b:self.sh.index("\nfi\n", b) + 4]
        with tempfile.TemporaryDirectory() as w:
            with open(os.path.join(w, "nmcli"), "w") as f:
                f.write('#!/bin/sh\n'
                        'case "$*" in\n'
                        '*"-g 802-11-wireless.band connection show tropo-hotspot")\n'
                        '\t[ -n "$BAND_NOW" ] || exit 10; echo "$BAND_NOW" ;;\n'
                        '*"connection add "*)\n'
                        '\techo "$*" >> "%s/made"\n'
                        '\tcase "$*" in *channel-width*) [ -n "$WIDTHS" ] || { echo "Error: invalid property" >&2; exit 2; } ;; esac\n'
                        '\tcase "$*" in *"band a "*) [ -n "$FIVE_OK" ] || { echo "Error: not supported" >&2; exit 4; } ;; esac ;;\n'
                        'esac\n' % w)
            os.chmod(os.path.join(w, "nmcli"), 0o755)
            env = {"PATH": w + ":/usr/bin:/bin", "BAND_NOW": band_now, "WIDTHS": "1" if widths else "",
                   "FIVE_OK": "1" if five else ""}
            done = subprocess.run(["sh", "-eu", "-c", "AUTO=yes PRIO=0 SSID='Tropo Pi' PASS=password1\n" + read + make],
                                  env=env, capture_output=True, text=True)
            made = []
            if os.path.exists(os.path.join(w, "made")):
                with open(os.path.join(w, "made")) as f:
                    for line in f.read().splitlines():
                        self.assertIn("con-name tropo-hotspot autoconnect yes ssid Tropo Pi", line)
                        self.assertIn("802-11-wireless.mode ap 802-11-wireless.band", line)
                        self.assertIn("wifi-sec.psk password1", line)
                        made.append(re.search(r"mode ap (.*) 802-11-wireless\.powersave 2", line).group(1)
                                    .replace("802-11-wireless.", ""))
            return done.returncode, made, done.stderr

    def test_the_hotspot_keeps_its_band(self):
        for now in ("", "bg"):                                      # a first install, or one on 2.4 GHz: as ever
            self.assertEqual(self.hotspot_step(now), (0, ["band bg channel 6"], ""))
        # On 5 GHz from the Pi page: made there again, 80 MHz wide
        self.assertEqual(self.hotspot_step("a"), (0, ["band a channel 36 channel-width 80"], ""))
        # A NetworkManager that knows no widths: 5 GHz all the same; one that won't have 5 GHz: 2.4 GHz, not nothing
        self.assertEqual(self.hotspot_step("a", widths=False),
                         (0, ["band a channel 36 channel-width 80", "band a channel 36"], ""))
        self.assertEqual(self.hotspot_step("a", five=False),
                         (0, ["band a channel 36 channel-width 80", "band a channel 36", "band bg channel 6"], ""))
        # and the band is read before the old hotspot is deleted
        self.assertLess(self.sh.index("|| FIVE=1"), self.sh.index("nmcli connection delete tropo-hotspot"))

    def home_step(self, *networks, desktop="1", code=0):
        """The installer looking for a home network on the shack Pi, under sh with nmcli a stand-in that has these
        Wi-Fi networks, (name, ssid), besides an Ethernet one and the hotspot, TropoPi: (the network it found or "",
        whether the hotspot is to start by itself, its place)"""
        a = self.sh.index("HOME_WIFI=\n")
        step = self.sh[a:self.sh.index("\nfi\n", a) + 4]
        with tempfile.TemporaryDirectory() as w:
            lines = ["Wired connection 1:802-3-ethernet", "tropo-hotspot:802-11-wireless", "lo:loopback"]
            lines[1:1] = [n + ":802-11-wireless" for n, _ in networks]
            with open(os.path.join(w, "shown"), "w") as f:
                f.write("\n".join(lines) + "\n")
            for name, ssid in networks:
                with open(os.path.join(w, "ssid of " + name), "w") as f:
                    f.write(ssid + "\n")
            with open(os.path.join(w, "nmcli"), "w") as f:
                f.write('#!/bin/sh\n[ %d = 0 ] || exit %d\ncase "$*" in\n'
                        '"-t -e no -f NAME,TYPE connection show") cat "%s/shown" ;;\n'
                        '"-e no -g 802-11-wireless.ssid connection show "*) shift 6; cat "%s/ssid of $*" ;;\n'
                        '*) echo "not expected: $*" >&2; exit 99 ;;\nesac\n' % (code, code, w, w))
            os.chmod(os.path.join(w, "nmcli"), 0o755)
            done = subprocess.run(["sh", "-eu", "-c", "SSID=TropoPi DESKTOP=%s\n%s\n"
                                   "printf '%%s|%%s|%%s' \"$HOME_WIFI\" \"$AUTO\" \"$PRIO\"" % (desktop, step)],
                                  env={"PATH": w + ":/usr/bin:/bin"}, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return tuple(done.stdout.split("|"))

    def test_which_network_is_home(self):
        self.assertEqual(self.home_step(), ("", "yes", "-10"))              # on Ethernet: the hotspot starts by itself
        self.assertEqual(self.home_step(("Orbi", "ORBI96")), ("Orbi", "no", "-10"))
        self.assertEqual(self.home_step(("Home: WiFi", "Home: WiFi")), ("Home: WiFi", "no", "-10"))
        # The hotspot itself, once picked for a USB Wi-Fi adapter by mistake: no home network, alone or with one
        self.assertEqual(self.home_step(("TropoPi", "TropoPi")), ("", "yes", "-10"))
        self.assertEqual(self.home_step(("TropoPi 1", "TropoPi"), ("Orbi", "ORBI96")), ("Orbi", "no", "-10"))
        self.assertEqual(self.home_step(("Orbi", "ORBI96"), code=8), ("", "yes", "-10"))    # NetworkManager is down
        self.assertEqual(self.home_step(("Orbi", "ORBI96"), desktop=""), ("", "yes", "0"))  # the kit: not asked

    def adapter_step(self, desktop, tools=("iw", "nmcli")):
        """The installer's step for a USB Wi-Fi adapter, run under sh with its /sys and /etc in a folder of ours and
        iw and nmcli as stand-ins: (how it ended, what those were asked, NetworkManager's file or None)"""
        a = self.sh.index("# A USB Wi-Fi adapter on the shack Pi")
        step = self.sh[a:self.sh.index("\n", self.sh.index("nmcli general reload conf", a)) + 1]
        with tempfile.TemporaryDirectory() as w:
            def radio(name, bus, wifi):
                d = os.path.join(w, "sys/class/net", name)
                os.makedirs(os.path.join(d, "device"))
                os.makedirs(os.path.join(w, "sys/bus", bus), exist_ok=True)
                os.symlink(os.path.join(w, "sys/bus", bus), os.path.join(d, "device", "subsystem"))
                if wifi:
                    os.mkdir(os.path.join(d, "phy80211"))
            radio("wlan0", "sdio", True)            # the Pi's own
            radio("wlan1", "usb", True)             # the adapter
            radio("eth0", "platform", False)
            radio("usb0", "usb", False)             # on USB, and no Wi-Fi: a phone's tether
            os.makedirs(os.path.join(w, "sys/class/net/lo"))
            os.mkdir(os.path.join(w, "bin"))
            for tool in tools:
                with open(os.path.join(w, "bin", tool), "w") as f:
                    f.write('#!/bin/sh\necho "%s $*" >> "%s/calls"\n' % (tool, w))
                os.chmod(os.path.join(w, "bin", tool), 0o755)
            conf = os.path.join(w, "etc/NetworkManager/conf.d/tropo-wifi-adapter.conf")
            if not desktop:                         # a kit that was a shack Pi once: the file is there
                os.makedirs(os.path.dirname(conf))
                open(conf, "w").close()
            step = step.replace("/sys/class/net", w + "/sys/class/net").replace("/etc/NetworkManager",
                                                                                w + "/etc/NetworkManager")
            env = {"PATH": os.path.join(w, "bin") + ":/usr/bin:/bin", "DESKTOP": "1" if desktop else ""}
            done = subprocess.run(["sh", "-eu", "-c", step], env=env, capture_output=True, text=True)
            calls = []
            if os.path.exists(os.path.join(w, "calls")):
                with open(os.path.join(w, "calls")) as f:
                    calls = f.read().splitlines()
            wrote = None
            if os.path.exists(conf):
                with open(conf) as f:
                    wrote = [line for line in f.read().splitlines() if not line.startswith("#")]
            return done.returncode, calls, wrote

    def test_a_usb_wifi_adapter_does_not_doze(self):
        # NetworkManager's words for it (its manual: a section named connection-..., match-device, wifi.powersave 2
        # is off): every Wi-Fi radio but the Pi's own, each time it joins a network. The one joined already is told
        # by iw, which the installer installs
        code, calls, wrote = self.adapter_step(True)
        self.assertEqual(code, 0)
        self.assertEqual(wrote, ["[connection-tropo-wifi-adapter]", "match-device=type:wifi,except:driver:brcmfmac",
                                 "wifi.powersave=2"])
        self.assertEqual(calls, ["iw dev wlan1 set power_save off", "nmcli general reload conf"])
        self.assertRegex(self.sh, r"apt-get install -y (?:[^\n]*\\\n)*[^\n]*\biw\b")
        # A Pi with no iw, or NetworkManager not answering: the installer goes on
        code, calls, wrote = self.adapter_step(True, tools=())
        self.assertEqual((code, calls, len(wrote)), (0, [], 3))

    def test_not_on_the_kit(self):
        code, calls, wrote = self.adapter_step(False)
        self.assertEqual((code, calls, wrote), (0, ["nmcli general reload conf"], None))     # and the file taken away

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
