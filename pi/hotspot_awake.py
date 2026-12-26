# hotspot_awake.py - keeps a quiet phone on the Pi's own Wi-Fi (the hotspot), for the panel (tropo_pi.py).
#
# A phone that sends nothing for five minutes, locked in a pocket or using only its mobile data, is thrown off the
# hotspot. wpa_supplicant, which runs the hotspot for NetworkManager, means to ask such a phone first whether it is
# still there, with an empty data frame, and to keep it if it answers. On the Pi's own Wi-Fi that question never goes
# out: its driver sends no such frame for a program (brcmfmac: "Driver only allows MGMT packet type"). So nothing can
# answer it, and three seconds later the phone is gone. NetworkManager has no setting for the five minutes.
#
# So the Pi asks as well, in a way that does go out. A phone that has been quiet for ASK_AFTER_S is asked for its
# address (ARP), every LOOK_S until it says something. A phone's Wi-Fi answers that by itself, as a rule while the
# phone sleeps too, and with any answer its five minutes begin anew. A phone that has gone doesn't answer, and is
# taken off as before. One that is busy is never asked.

import re
import socket
import struct

import wifi_adapter

ASK_AFTER_S = 60
LOOK_S = 10
# Which phone has which address: what the hotspot's DHCP server (NetworkManager's dnsmasq) keeps, a line a phone:
# when its lease ends, its Wi-Fi address, its IP address, its name, an id
LEASES = "/var/lib/NetworkManager/dnsmasq-%s.leases"
MAC = r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}"


def hotspots(run):
    """The radios that are an access point right now, by name"""
    code, out = run("iw", "dev")
    found, name = [], None
    for line in out.splitlines() if code == 0 else []:
        m = re.match(r"\s*(?:Interface (\S+)|Unnamed)", line)
        if m:
            name = m.group(1)
        elif name and line.strip() == "type AP":
            found.append(name)
    return found


def quiet(dev, run, after=ASK_AFTER_S):
    """The phones on that hotspot that have sent nothing for so many seconds, by their Wi-Fi addresses"""
    code, out = run("iw", "dev", dev, "station", "dump")
    found, who = [], None
    for line in out.splitlines() if code == 0 else []:
        m = re.match(r"Station (%s) " % MAC, line, re.I)
        if m:
            who = m.group(1).lower()
            continue
        m = re.match(r"\s+inactive time:\s*(\d+) ms", line)
        if m and who and int(m.group(1)) >= after * 1000:
            found.append(who)
    return found


def addresses(dev, run, leases=LEASES):
    """{a phone's Wi-Fi address: {its IP addresses on the hotspot}}: as they were handed out, and as the Pi has seen
    them itself (one that picked its own)"""
    found = {}
    try:
        with open(leases % dev) as f:
            pairs = [(w[1], w[2]) for w in (line.split() for line in f) if len(w) > 2]
    except OSError:
        pairs = []
    code, out = run("ip", "-4", "neigh", "show", "dev", dev)
    pairs += [(mac, ip) for ip, mac in re.findall(r"^(\S+) .*?\blladdr (\S+)", out, re.M)] if code == 0 else []
    for mac, ip in pairs:
        if re.fullmatch(MAC, mac, re.I) and re.fullmatch(r"\d+(\.\d+){3}", ip):
            found.setdefault(mac.lower(), set()).add(ip)
    return found


def question(mac, ip, own_mac, own_ip):
    """The question itself, as it goes on the air: to that phone alone, who has this IP address? Tell the Pi (ARP)"""
    to, own = (bytes.fromhex(m.replace(":", "")) for m in (mac, own_mac))
    return to + own + struct.pack("!HHHBBH", 0x0806, 1, 0x0800, 6, 4, 1) + own + socket.inet_aton(own_ip) + \
        bytes(6) + socket.inet_aton(ip)


def send(dev, frames):
    """Those frames out through that radio (as root: the panel is)"""
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW) as s:
        s.bind((dev, 0))
        for frame in frames:
            s.send(frame)


def look(own_ip, run, sys_net=wifi_adapter.SYS_NET, leases=LEASES, out=send):
    """One look at every hotspot up on this Pi: each quiet phone asked once. How many were"""
    asked = 0
    for dev in hotspots(run):
        who = quiet(dev, run)
        own = wifi_adapter.address_now(dev, sys_net) if who else None
        if own is None:
            continue
        known = addresses(dev, run, leases)
        frames = [question(mac, ip, own, own_ip) for mac in who for ip in sorted(known.get(mac, ()))]
        if frames:
            out(dev, frames)
        asked += len(frames)
    return asked
