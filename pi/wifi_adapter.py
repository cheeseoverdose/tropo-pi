# wifi_adapter.py - a USB Wi-Fi adapter beside the Pi's own Wi-Fi, on the shack Pi (install.sh --desktop). One Wi-Fi
# radio is on your home network or it is the hotspot, never both, so on the shack Pi the hotspot waits to be started
# by hand. With a USB Wi-Fi adapter plugged in there are two radios, and the panel (tropo_pi.py) gives each its job,
# with nothing to set up:
#
#   adapter in     the hotspot on the Pi's own Wi-Fi, started now and at every boot (that radio is known to work as
#                  an access point; an adapter's may not), and your home Wi-Fi left to the adapter, which joins it
#                  whenever it is in range: at home the Pi is on both, away it is the hotspot alone
#   adapter out    as install.sh left it: the Pi's own Wi-Fi on your home network, the hotspot started by hand
#
# NetworkManager does the work. With the adapter in, the hotspot's profile (tropo-hotspot) is tied to the Pi's own
# Wi-Fi, set to start by itself and put ahead of every other network, so that radio is the hotspot from boot and the
# home network's profile, free, goes to the adapter. The network the Pi's own Wi-Fi was on is started on the adapter
# there and then; if the adapter can't join it, everything is put back and left alone until the adapter is taken out
# and plugged in again, so a deaf adapter never takes the Pi off your network. With the adapter out, the profile is
# put back as install.sh made it and the hotspot stopped, so the Pi's own Wi-Fi joins the home network again.
#
# A network joined from the desktop's Wi-Fi menu, raspi-config or nmcli is tied to the radio it was joined on, and
# the other radio couldn't use it: those ties are taken off whenever the radios change jobs.
#
# The panel looks every few seconds for an adapter coming or going and acts once on each. One that is out for fewer
# than GONE_AFTER looks (a knocked plug, an adapter slow to start at boot) changes nothing, and a hotspot that didn't
# start is tried again, less and less often. A Pi that never had an adapter in is never touched: nothing here changes
# a thing until one is seen.
#
# The adapter hears the Pi's own hotspot too, from an inch away, so the desktop's Wi-Fi menu lists it among the
# adapter's networks. Picked there, the Pi would be joined to itself: that leads nowhere, keeps the adapter off your
# home Wi-Fi, and would pass for a home network. So an adapter found joined to the Pi's own hotspot is taken off it
# and that network isn't joined by itself again (off_own()), and a network of the hotspot's own name never counts as
# a home network (home_network(), and install.sh's test).
#
# How fast the adapter is: nothing here picks that. The adapter and your router settle on the best they have in
# common each time it joins (the band, the Wi-Fi generation, the channel's width), and link() reads what that came to
# for the Pi page. The one thing Linux holds back by itself, a radio dozing between beacons while little goes through
# it, install.sh turns off for a USB adapter (NetworkManager's /etc/NetworkManager/conf.d/tropo-wifi-adapter.conf).

import json
import os
import re
import threading
import time

HOTSPOT = "tropo-hotspot"
HOTSPOTS = (HOTSPOT, "tramper-hotspot")
SYS_NET = "/sys/class/net"
AHEAD = 100             # the hotspot's place among the networks with an adapter in: ahead of them all (theirs is 0)
BEHIND = -10            # and with none: install.sh's for the shack Pi, behind any network
POLL_S = 5.0
GONE_AFTER = 6          # looks in a row with no adapter before it counts as out: half a minute
RETRY_S = (15, 30, 60, 120, 300)
UP_S = 45               # how long a network or the hotspot gets to come up
ID, AUTO, PRIO, IFNAME = ("connection.id", "connection.autoconnect", "connection.autoconnect-priority",
                          "connection.interface-name")
ADDRESS, MODE, SSID = "802-11-wireless.mac-address", "802-11-wireless.mode", "802-11-wireless.ssid"
MAC = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")
# iw's line for the rate a radio last sent or received at: "tx bitrate: 1201.0 MBit/s 80MHz HE-MCS 11 HE-NSS 2 ..."
BITRATE = re.compile(r"^\s*([tr]x) bitrate:\s*([0-9]+(?:\.[0-9]+)?) MBit/s(.*)$", re.M)
WIFI_BY = (("EHT-MCS", 7), ("HE-MCS", 6), ("VHT-MCS", 5), (" MCS ", 4))     # the generation, by how iw names its rates


def radios(sys_net=SYS_NET):
    """The Wi-Fi radios by name, the first made first: ([the Pi's own], [those on USB])"""
    found = []
    try:
        names = os.listdir(sys_net)
    except OSError:
        names = []
    for name in names:
        d = os.path.join(sys_net, name)
        if not (os.path.exists(os.path.join(d, "phy80211")) or os.path.exists(os.path.join(d, "wireless"))):
            continue
        try:
            with open(os.path.join(d, "ifindex")) as f:
                index = int(f.read())
        except (OSError, ValueError):
            index = 1 << 30
        bus = os.path.basename(os.path.realpath(os.path.join(d, "device", "subsystem")))
        found.append((index, name, bus == "usb"))
    found.sort()
    return [n for _, n, usb in found if not usb], [n for _, n, usb in found if usb]


def address(name, run):
    """The address a radio was made with, or None when it can't be told. NetworkManager gives a radio a made-up one
    while it looks for networks, and ip then says the real one as permaddr; a made-up one alone is no use here"""
    code, out = run("ip", "-j", "link", "show", "dev", name)
    try:
        link = json.loads(out)[0] if code == 0 else {}
    except (ValueError, IndexError, KeyError, TypeError):
        link = {}
    if not isinstance(link, dict):
        return None
    mac = str(link.get("permaddr") or link.get("address") or "").upper()
    return mac if MAC.match(mac) and not int(mac[:2], 16) & 2 else None


def address_now(name, sys_net=SYS_NET):
    """The address a radio goes by at the moment, which is its access point's when it is one; None when not told"""
    try:
        with open(os.path.join(sys_net, name, "address")) as f:
            mac = f.read().strip().upper()
    except OSError:
        return None
    return mac if MAC.match(mac) else None


def joined_to(name, run):
    """The address of the access point a radio is joined to, or None: it isn't joined, or iw can't say"""
    code, out = run("iw", "dev", name, "link")
    m = re.search(r"^Connected to ((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\b", out, re.M | re.I) if code == 0 else None
    return m.group(1).upper() if m else None


def link(name, run):
    """How a radio is joined to its network, as iw tells it: {"ssid", "mhz" and "band" ("2.4 GHz", "5 GHz" or
    "6 GHz"), "signal" (dBm), "rate" (the Mbit/s it last sent at; received at, when that isn't told), "wide" (the
    channel's width in MHz) and "wifi" (the generation, 4 to 7; None for an older one)}, each only where iw tells
    it. {} when the radio isn't joined to a network, None when iw can't say (no iw, no such radio)"""
    code, out = run("iw", "dev", name, "link")
    if code != 0:
        return None
    if not re.search(r"^Connected to ", out, re.M):
        return {}
    got = {}
    m = re.search(r"^\s*SSID: (.*)$", out, re.M)
    if m and m.group(1).strip():
        got["ssid"] = m.group(1).strip()
    m = re.search(r"^\s*freq: ([0-9]+)", out, re.M)
    if m:
        got["mhz"] = mhz = int(m.group(1))
        band = "2.4 GHz" if 2400 <= mhz < 2500 else "5 GHz" if 4900 <= mhz < 5925 else \
            "6 GHz" if 5925 <= mhz <= 7125 else None
        if band:
            got["band"] = band
    m = re.search(r"^\s*signal: (-?[0-9]+)", out, re.M)
    if m:
        got["signal"] = int(m.group(1))
    rates = {way: (float(rate), how + " ") for way, rate, how in BITRATE.findall(out)}
    if rates:
        rate, how = rates.get("tx") or rates["rx"]
        wide = re.search(r" ([0-9]+)(P80)?MHz ", how)
        got.update(rate=rate, wide=(160 if wide.group(2) else int(wide.group(1))) if wide else 20,
                   wifi=next((n for mark, n in WIFI_BY if mark in how), None))
    return got


def _settings(run, which, *names):
    """A profile's settings as NetworkManager has them ({setting: value}), or None"""
    code, out = run("nmcli", "-t", "-e", "no", "-f", ",".join(names), "connection", "show", which)
    if code != 0:
        return None
    return dict(line.split(":", 1) for line in out.splitlines() if ":" in line)


def profile(run):
    """The hotspot's profile ({setting: value}), or None: no hotspot, or NetworkManager isn't answering"""
    got = _settings(run, HOTSPOT, AUTO, PRIO, IFNAME, ADDRESS)
    return got if got and AUTO in got and PRIO in got else None


def running(run):
    """What is up, {radio: network}, or None when NetworkManager isn't answering"""
    code, out = run("nmcli", "-t", "-e", "no", "-f", "NAME,DEVICE", "connection", "show", "--active")
    if code != 0:
        return None
    up = {}
    for line in out.splitlines():
        name, _, device = line.rpartition(":")
        if name and device:
            up[device] = name
    return up


def networks(run):
    """The Wi-Fi networks set up on the Pi, hotspots apart: [(uuid, name, tied, ssid)], tied when it is kept to one
    radio, by the radio's name or its address. None when NetworkManager isn't answering"""
    code, out = run("nmcli", "-t", "-e", "no", "-f", "UUID,TYPE", "connection", "show")
    if code != 0:
        return None
    found = []
    for line in out.splitlines():
        uuid, _, kind = line.partition(":")
        if kind != "802-11-wireless":
            continue
        got = _settings(run, uuid, ID, IFNAME, MODE, ADDRESS, SSID)
        if got is None:
            return None
        if got.get(ID) in HOTSPOTS or got.get(MODE, "") not in ("", "infrastructure"):
            continue
        found.append((uuid, got.get(ID, ""), bool(got.get(IFNAME) or got.get(ADDRESS)), got.get(SSID, "")))
    return found


def home_network(run):
    """A Wi-Fi network set up on the Pi besides the hotspot (install.sh's own test for the shack Pi): its name, ""
    for none, or None when NetworkManager isn't answering. One of the hotspot's own name isn't one: that is the
    hotspot itself, picked by mistake for the adapter (off_own())"""
    mine, found = _settings(run, HOTSPOT, SSID), networks(run)
    if mine is None or found is None:
        return None
    return next((name for _, name, _, ssid in found if not ssid or ssid != mine.get(SSID)), "")


class Watch:
    """The panel's look-out for a USB Wi-Fi adapter: start() looks every POLL_S, look() is one look"""

    def __init__(self, run, sys_net=SYS_NET, say=None, clock=time.monotonic):
        self.run, self.sys_net, self.clock = run, sys_net, clock
        self.say = say or (lambda *a: print(*a, flush=True))
        self.done = None            # what the radios were last given: "both", "alone", or "left": the adapter
        self.why = None             # couldn't join the network (why), and nothing more is tried until it goes
        self.own = False            # the adapter was on the Pi's own hotspot and was taken off, and on nothing since
        self.want = None
        self.gone = 0               # looks in a row with no adapter
        self.fails, self.again = 0, 0.0

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.look()
            except Exception as e:      # a look that went wrong must not be the last
                self.say("Wi-Fi adapter look-out:", repr(e))
            time.sleep(POLL_S)

    def look(self):
        """One look: "both", "alone" or "left" when the radios were given their jobs just now (or were found to have
        them), False when that didn't work and is to be tried again, None when there was nothing to do"""
        own, usb = radios(self.sys_net)
        if not own:
            return None                         # no Wi-Fi of its own (a Pi 2): its adapter is all it has
        if usb:
            self.gone, want = 0, "both"
        else:
            self.gone += 1
            if self.gone < GONE_AFTER:
                return None
            want = "alone"
        if want != self.want:                   # it came or went: whatever was being tried again is over
            self.want, self.fails, self.again, self.own = want, 0, 0.0, False
        if want == self.done == "both":
            self.off_own(own[0], usb)
        if want == self.done or (want == "both" and self.done == "left") or self.clock() < self.again:
            return None
        self.done = None                        # not known while it is being changed: half done is done again
        did = self.both(own[0], usb[0]) if want == "both" else self.alone()
        if did:
            self.done, self.fails = did, 0
            if did != "left":
                self.why = None
        else:
            self.again = self.clock() + RETRY_S[min(self.fails, len(RETRY_S) - 1)]
            self.fails += 1
        return did

    def untie(self):
        """Every Wi-Fi network set up on the Pi free to use either radio. False when one wouldn't be freed"""
        found = networks(self.run)
        if found is None:
            return False
        for uuid, name, tied, _ in found:
            if tied:
                code, out = self.run("nmcli", "connection", "modify", uuid, IFNAME, "", ADDRESS, "")
                if code != 0:
                    self.say("The Wi-Fi network \"%s\" is kept to one radio and wouldn't be freed: %s" % (name, out))
                    return False
        return True

    def both(self, own, usb):
        """An adapter is in: the hotspot tied to the Pi's own Wi-Fi and started there, for now and for every boot,
        and the network that radio was on moved to the adapter. "both" when it is so, "left" when the adapter couldn't
        join that network and all was put back (back()), False to try again"""
        p, up = profile(self.run), running(self.run)
        if p is None or up is None or not self.untie():
            return False
        mac = address(own, self.run)
        ties = ([(mac, "")] if mac else []) + [("", own)]       # by the radio's address (wlan0 and wlan1 can swap
        before = up.get(own)                                    # between boots), else by its name
        for n, tie in enumerate(ties):
            tied = (p.get(ADDRESS, "").upper(), p.get(IFNAME, ""))
            if (p[AUTO], p[PRIO]) != ("yes", str(AHEAD)) or tied not in ties[n:]:
                code, out = self.run("nmcli", "connection", "modify", HOTSPOT, ADDRESS, tie[0], IFNAME, tie[1],
                                     AUTO, "yes", PRIO, str(AHEAD))
                if code != 0:
                    self.say("A USB Wi-Fi adapter is in, but the hotspot's profile wouldn't change:", out)
                    return False
                p = dict(p, **{AUTO: "yes", PRIO: str(AHEAD), ADDRESS: tie[0], IFNAME: tie[1]})
            if before == HOTSPOT:
                break
            code, out = self.run("nmcli", "-w", str(UP_S), "connection", "up", HOTSPOT, "ifname", own,
                                 timeout=UP_S + 15)
            if code == 0:
                break
            self.say("A USB Wi-Fi adapter is in, but the hotspot didn't start on the Pi's own Wi-Fi (%s): %s"
                     % (own, out))
            if n == len(ties) - 1:
                return False
        if before not in (None, HOTSPOT) and up.get(usb) in (None, HOTSPOT):
            # What the Pi's own Wi-Fi was on, now on the adapter (unless that has a network of its own already), at
            # once rather than at its next look around
            code, out = self.run("nmcli", "-w", str(UP_S), "connection", "up", before, "ifname", usb,
                                 timeout=UP_S + 15)
            if code != 0:
                return self.back(own, usb, before, out)
        self.say("A USB Wi-Fi adapter (%s) is in: the hotspot is on the Pi's own Wi-Fi (%s), now and at every boot, "
                 "and the adapter joins your home Wi-Fi" % (usb, own))
        return "both"

    def off_own(self, own, usb):
        """An adapter joined to the Pi's own hotspot, told by the access point's address: taken off it, and that
        network kept from being joined by itself again, so the adapter is free for your home Wi-Fi"""
        mine = address_now(own, self.sys_net)
        for name in usb:
            at = joined_to(name, self.run)
            if at is None:
                continue
            if at != mine:
                self.own = False
                continue
            code, uuid = self.run("nmcli", "-g", "GENERAL.CON-UUID", "device", "show", name)
            uuid = uuid.strip()
            if code != 0 or not uuid:
                continue
            self.run("nmcli", "connection", "modify", uuid, AUTO, "no")
            code, out = self.run("nmcli", "connection", "down", uuid)
            if code != 0:
                self.say("The USB Wi-Fi adapter (%s) is joined to the Pi's own hotspot and wouldn't leave it: %s"
                         % (name, out))
                continue
            self.own = True
            self.say("The USB Wi-Fi adapter (%s) was joined to the Pi's own hotspot, which leads nowhere: taken off "
                     "it, for your home Wi-Fi" % name)

    def back(self, own, usb, before, why):
        """The adapter couldn't join the network the Pi's own Wi-Fi was on: that radio back on it, the hotspot's
        profile as install.sh made it, and no more tried until the adapter is taken out and plugged in again"""
        self.say("The USB Wi-Fi adapter (%s) couldn't join \"%s\" (%s): the Pi's own Wi-Fi goes back to it and the "
                 "hotspot stays off. Take the adapter out and plug it in again to try once more" % (usb, before, why))
        self.run("nmcli", "connection", "modify", HOTSPOT, ADDRESS, "", IFNAME, "", AUTO, "no", PRIO, str(BEHIND))
        code, out = self.run("nmcli", "-w", str(UP_S), "connection", "up", before, "ifname", own, timeout=UP_S + 15)
        if code != 0:                           # the hotspot off at least, so that radio joins what it finds
            self.run("nmcli", "connection", "down", HOTSPOT)
        self.why = "The USB Wi-Fi adapter couldn't join \"%s\"" % before
        return "left"

    def alone(self):
        """No adapter: the hotspot's profile as install.sh made it, and the hotspot stopped where there is a home
        network for the Pi's own Wi-Fi to go back to. Nothing at all where it never was changed. "alone" when it is
        so, False to try again"""
        p = profile(self.run)
        if p is None:
            return False
        if p[PRIO] != str(AHEAD):
            return "alone"                      # as install.sh left it: nothing to undo
        home = home_network(self.run)
        if home is None or not self.untie():    # (a network joined with the adapter is tied to it: freed first)
            return False
        code, out = self.run("nmcli", "connection", "modify", HOTSPOT, ADDRESS, "", IFNAME, "",
                             AUTO, "no" if home else "yes", PRIO, str(BEHIND))
        if code != 0:
            self.say("The USB Wi-Fi adapter is out, but the hotspot's profile wouldn't change back:", out)
            return False
        if home:
            self.run("nmcli", "connection", "down", HOTSPOT)
            self.say("The USB Wi-Fi adapter is out: the hotspot is stopped, and the Pi's own Wi-Fi goes back to "
                     "your home Wi-Fi. Start the hotspot by hand as before: sudo nmcli connection up %s" % HOTSPOT)
        else:
            self.say("The USB Wi-Fi adapter is out: the hotspot stays on the Pi's own Wi-Fi, as before")
        return "alone"
