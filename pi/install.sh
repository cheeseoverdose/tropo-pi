#!/bin/sh
# install.sh - turn a Raspberry Pi running Raspberry Pi OS Lite into Tropo Pi, the DM-32UV's companion: SSTV sending and
# colour SSTV receiving, APRS, packet radio, DMR data, messages and files over the 70 cm link the LilyGO radios share,
# email by radio (to and from a home station's Gmail), the radio's firmware updates and codeplug backups through the
# programming cable, the radio's GPS copy on a topographic map of the North Island, a Kestrel DROP's weather into the
# radio (and into its APRS beacons), NZART's repeater maps and band plans, with its own Wi-Fi hotspot and a control
# panel for your phone, iPad or computer, all started at power-up and nothing else. Ham radio and maps only. Run it
# once, with the Pi on the internet by Ethernet:
#
#     sudo sh install.sh                                   asks for a password for the Pi's Wi-Fi (the first time)
#     sudo sh install.sh --wifi-password 'longpassword'    the same without asking, or a new one
#     sudo sh install.sh --wifi-name MyPi                  another network name (default TropoPi, or the name the
#                                                          Pi's hotspot had; the panel can rename it too: More >
#                                                          The Pi)
#     sudo sh install.sh --name mypi                       the Pi's name: the panel at http://mypi.local (default
#                                                          tropo: http://tropo.local, and ssh user@tropo.local)
#     sudo sh install.sh --readonly                        also make the SD card read-only, so pulling the plug
#                                                          can't hurt it (photos and settings then last until a reboot)
#     sudo sh install.sh --desktop                         the shack Pi instead: a Pi 5 (or 4) with Raspberry Pi OS
#                                                          with desktop keeps its desktop and its own name, turns on
#                                                          Raspberry Pi Connect, never lets the hotspot take its Wi-Fi
#                                                          off your home network, leaves the shack's other radios on
#                                                          USB alone (tropo-usb names the DM-32UV's cable and sound
#                                                          card) and adds the station's programs (README.md: The shack
#                                                          Pi)
#
# Run it again to update the programs (or tap Update in the panel: More > The Pi > Updates): the Wi-Fi keeps its name
# and password unless given. Undo the read-only card with:
#     sudo raspi-config nonint disable_overlayfs && sudo reboot
#
# On a Pi that ran Kerchunk (the kit this grew from), Kerchunk's programs are stopped and switched off, since the two
# can't share the radio's cable, the sound card or the hotspot. Its programs and what it kept stay where they are
# (/opt/tramper-pi, /var/lib/tramper-pi); Tropo Pi starts with a copy of the GPS copy, mail, messages, pictures,
# codeplug backups and settings, and the Wi-Fi keeps its name and password.
set -e
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Run it with sudo: sudo sh install.sh"; exit 1; }

SSID=
NAME=
PASS=
READONLY=
DESKTOP=
while [ $# -gt 0 ]; do
	case "$1" in
	--wifi-name) SSID="$2"; shift 2 ;;
	--name) NAME="$2"; shift 2 ;;
	--wifi-password) PASS="$2"; shift 2 ;;
	--readonly) READONLY=1; shift ;;
	--desktop) DESKTOP=1; shift ;;
	*) echo "Unknown option: $1"; exit 1 ;;
	esac
done
if [ -n "$DESKTOP" ]; then
	[ -z "$READONLY" ] || { echo "--readonly is for the kit: a desktop Pi would lose everything at each restart."; exit 1; }
	[ -e /etc/init.d/lightdm ] || { echo "--desktop needs Raspberry Pi OS with desktop, and this has none (Lite?)."; exit 1; }
fi
# The kit is tropo.local; the shack Pi keeps the name it was given in Imager, so the two never clash at home
if [ -z "$NAME" ]; then
	if [ -n "$DESKTOP" ]; then NAME=$(hostname); else NAME=tropo; fi
fi
# An update keeps the hotspot's name and password (the panel may have renamed it), unless given above; so does a first
# install on a Pi that ran Kerchunk, whose hotspot this one replaces
for c in tropo-hotspot tramper-hotspot; do
	[ -n "$SSID" ] || SSID=$(nmcli -e no -g 802-11-wireless.ssid connection show "$c" 2>/dev/null || true)
	[ -n "$PASS" ] || PASS=$(nmcli -s -e no -g 802-11-wireless-security.psk connection show "$c" 2>/dev/null || true)
done
# And its band: on 5 GHz where the Pi page put it there (More > The Pi > Wi-Fi), else 2.4 GHz
FIVE=
[ "$(nmcli -e no -g 802-11-wireless.band connection show tropo-hotspot 2>/dev/null || true)" != a ] || FIVE=1
[ -n "$SSID" ] || SSID=TropoPi
while [ ${#PASS} -lt 8 ]; do
	[ -n "$PASS" ] && echo "At least 8 characters, please."
	printf "A password for the Pi's Wi-Fi \"%s\" (8 or more characters): " "$SSID"
	read -r PASS
done

echo "== Packages: Bluetooth LE (the Kestrel DROP), serial, the web panel, SSTV pictures and sound, the band plan's"
echo "   pages, the hotspot, voice memos (ffmpeg reads a phone's recordings, Codec2 squeezes them for packet)"
apt-get update
apt-get install -y python3-bleak python3-serial bluez rfkill \
	python3-flask python3-waitress python3-pil python3-numpy python3-venv python3-pip fonts-dejavu-core \
	alsa-utils dnsmasq-base iw poppler-utils ffmpeg codec2
command -v nmcli >/dev/null || { echo "This needs Raspberry Pi OS Bookworm or newer (NetworkManager)."; exit 1; }
# The Camera page's camera module is photographed by rpicam-still, which Raspberry Pi OS has but for some Lite cards;
# a USB webcam needs only ffmpeg, above. Never a reason to stop: a Pi without a camera has no use for it
command -v rpicam-still >/dev/null 2>&1 || command -v libcamera-still >/dev/null 2>&1 ||
	apt-get install -y rpicam-apps-lite >/dev/null 2>&1 || true

# A Pi that ran Kerchunk: its programs would fight these for the radio's cable, the sound card, port 80 and the
# hotspot, so they are stopped and switched off. Nothing of it is removed
WAS_KERCHUNK=
for u in kestrel-bridge.service sstv-rx.service tramper-pi.service tramper-mail.service tramper-fetch.timer \
	 tramper-fetch.service tramper-chrono.service tramper-rangefinder.service; do
	if [ -e "/etc/systemd/system/$u" ]; then
		WAS_KERCHUNK=1
		systemctl disable --now "$u" >/dev/null 2>&1 || true
	fi
done
if [ -n "$WAS_KERCHUNK" ]; then
	echo "== Kerchunk was on this Pi: its programs are stopped and switched off. They and what they kept stay in"
	echo "   /opt/tramper-pi and /var/lib/tramper-pi"
	if [ -d /var/lib/tramper-pi ] && [ ! -e /var/lib/tropo-pi ]; then
		echo "   Tropo Pi starts with a copy of the GPS copy, mail, messages, pictures, codeplug backups and settings"
		install -d /var/lib/tropo-pi
		for f in gps packet dmr mail memos photos received codeplug nzart settings.json icon.png; do
			[ -e "/var/lib/tramper-pi/$f" ] && cp -a "/var/lib/tramper-pi/$f" /var/lib/tropo-pi/ || true
		done
	fi
	# The shack Pi's choice of USB devices (tropo-usb): the same cable and sound card
	[ -e /etc/default/tramper-pi ] && [ ! -e /etc/default/tropo-pi ] &&
		sed 's/TRAMPER_/TROPO_/g; s/tramper-usb/tropo-usb/g; s/tramper-pi/tropo-pi/g' /etc/default/tramper-pi \
			> /etc/default/tropo-pi || true
	rm -f /etc/NetworkManager/dnsmasq-shared.d/tramper-portal.conf     # this install writes its own, the same
fi

echo "== The programs, started at boot: the cable's bridge (weather, GPS copy, packet, DMR data, the 70 cm link, email"
echo "   by radio, codeplug backups), the SSTV receiver, the panel, the home station's mailbox, and the hourly fetch"
echo "   (firmware builds, NZART's maps, the satellites, the 3D sea floor's map)"
install -d /opt/tropo-pi
install -m 755 tropo_bridge.py tropo_pi.py sstv_rx.py fw_store.py nzart_store.py radio_tools.py \
	mail_home.py pi_update.py sat_store.py sea3d_store.py /opt/tropo-pi/
install -m 644 radio_link.py radio_sstv.py radio_packet.py gps_store.py packet_store.py packet.py ax25.py panel.html \
	radio_panel.py codeplug_store.py pi_link.js voice_memo.py radio_voice.py mail_link.py mail_store.py \
	mail_format.py mail_filter.py map.js map_packs.py codeplug_edit.py aprs.py radio_aprs.py radio_dgram.py dmr_link.py \
	dmr_store.py radio_tlink.py tlink.py link_store.py usb_choice.py sat.js sat_catalog.json radio_sat.py \
	sat_calc.py places_store.py radio_power.py radio_lily.py wifi_adapter.py hotspot_awake.py camera.py chat.py /opt/tropo-pi/
install -m 755 tropo-usb.sh /usr/local/bin/tropo-usb    # names the radio's cable and sound card (usb_choice.py)
install -d /opt/tropo-pi/maps             # the GPS page's map: the radio's own basemap and height map
install -m 644 maps/basemap.bin maps/north-island.topo maps/world.map maps/sea3d.json /opt/tropo-pi/maps/
install -d /opt/tropo-pi/sea3d            # the 3D sea floor's page; its map, 128 MB, comes with the first fetch below
install -m 644 sea3d/*.html sea3d/*.js /opt/tropo-pi/sea3d/
[ -x /opt/tropo-pi/venv/bin/python ] || python3 -m venv --system-site-packages /opt/tropo-pi/venv
/opt/tropo-pi/venv/bin/pip install --quiet --disable-pip-version-check "pysstv==0.5.10"
install -m 644 tropo-bridge.service tropo-sstv.service tropo-pi.service tropo-fetch.service tropo-fetch.timer \
	tropo-mail.service /etc/systemd/system/

systemctl daemon-reload
systemctl enable bluetooth.service tropo-bridge.service tropo-sstv.service tropo-pi.service tropo-fetch.timer \
	tropo-mail.service

# Days in the GPS tab are New Zealand days, unless the Pi was given its own time zone
[ "$(timedatectl show -p Timezone --value 2>/dev/null)" = "Etc/UTC" ] && timedatectl set-timezone Pacific/Auckland

echo "== The Pi's name: $NAME.local (the panel at http://$NAME.local, SSH to $NAME.local)"
if [ "$(hostname)" != "$NAME" ]; then
	raspi-config nonint do_hostname "$NAME" 2>/dev/null || hostnamectl set-hostname "$NAME"
	grep -q "^127.0.1.1" /etc/hosts && sed -i "s/^127.0.1.1.*/127.0.1.1\t$NAME/" /etc/hosts \
		|| echo "127.0.1.1	$NAME" >> /etc/hosts
	systemctl restart avahi-daemon 2>/dev/null || true
fi

echo "== The captive portal: a phone joining \"$SSID\" opens the panel by itself"
# Phones ask one of these whether a Wi-Fi has internet; on the hotspot they get the Pi, which answers with the panel
# (tropo_pi.py). NetworkManager's DNS for the hotspot reads this directory
install -d /etc/NetworkManager/dnsmasq-shared.d
{
	echo "# Tropo Pi's captive portal (install.sh): the phones' internet checks come to the Pi"
	for h in captive.apple.com www.appleiphonecell.com www.itools.info www.ibook.info www.airport.us \
		 www.thinkdifferent.us connectivitycheck.gstatic.com connectivitycheck.android.com clients3.google.com \
		 www.msftconnecttest.com www.msftncsi.com detectportal.firefox.com; do
		echo "address=/$h/10.42.0.1"
	done
} > /etc/NetworkManager/dnsmasq-shared.d/tropo-portal.conf

echo "== The Wi-Fi hotspot \"$SSID\" on the Pi's own Wi-Fi or a USB adapter: the Pi is 10.42.0.1"
raspi-config nonint do_wifi_country NZ 2>/dev/null || true
rfkill unblock wifi 2>/dev/null || true
# The shack Pi on your home Wi-Fi (set in Imager, or joined from the desktop): there the hotspot never starts by
# itself, since starting it takes the Pi's Wi-Fi off the home network, and Pi Connect with it. Without one (the Pi on
# Ethernet) it starts at boot as on the kit, below any Wi-Fi network you add later. With a USB Wi-Fi adapter plugged
# in the shack Pi has both, by itself: the panel puts the hotspot on the Pi's own Wi-Fi and leaves the home network
# to the adapter, as soon as it starts again below, and puts this back when the adapter is taken out (wifi_adapter.py)
# (A network of the hotspot's own name is the hotspot itself, once picked for the adapter by mistake: no home network)
HOME_WIFI=
AUTO=yes
PRIO=0
if [ -n "$DESKTOP" ]; then
	HOME_WIFI=$(nmcli -t -e no -f NAME,TYPE connection show 2>/dev/null | sed -n 's/:802-11-wireless$//p' |
		grep -vx -e tropo-hotspot -e tramper-hotspot | while IFS= read -r c; do
			s=$(nmcli -e no -g 802-11-wireless.ssid connection show "$c" 2>/dev/null </dev/null || true)
			[ "$s" = "$SSID" ] || { printf '%s\n' "$c"; break; }
		done || true)
	PRIO=-10
	[ -z "$HOME_WIFI" ] || AUTO=no
fi
nmcli connection delete tropo-hotspot >/dev/null 2>&1 || true
nmcli connection delete tramper-hotspot >/dev/null 2>&1 || true        # Kerchunk's: this one takes its place
# WPA2 with AES and no protected management frames (pmf): the built-in Wi-Fi of a Pi 3 or newer offers them but can't
# keep them, so a phone that uses them sees the network and can't join
hotspot() {		# "$@": its band and channel
	nmcli connection add type wifi ifname '*' con-name tropo-hotspot autoconnect "$AUTO" ssid "$SSID" \
		connection.autoconnect-priority "$PRIO" \
		802-11-wireless.mode ap "$@" 802-11-wireless.powersave 2 \
		ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
		wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp wifi-sec.group ccmp wifi-sec.pmf disable \
		wifi-sec.psk "$PASS" >/dev/null
}
# On 2.4 GHz, channel 6: everything can join it. Or on 5 GHz where the Pi page put it there (tropo_pi.py): channel 36,
# 80 MHz wide where NetworkManager knows widths (1.50 on), 20 MHz where it doesn't
if [ -z "$FIVE" ] ||
	! { hotspot 802-11-wireless.band a 802-11-wireless.channel 36 802-11-wireless.channel-width 80 2>/dev/null ||
		hotspot 802-11-wireless.band a 802-11-wireless.channel 36 2>/dev/null; }; then
	hotspot 802-11-wireless.band bg 802-11-wireless.channel 6
fi
if [ -n "$HOME_WIFI" ]; then
	HOME_SSID=$(nmcli -e no -g 802-11-wireless.ssid connection show "$HOME_WIFI" 2>/dev/null || true)
	[ -n "$HOME_SSID" ] || HOME_SSID=$HOME_WIFI
	echo "The Pi is on your Wi-Fi \"$HOME_SSID\", so the hotspot starts only when you start it:"
	echo "sudo nmcli connection up tropo-hotspot (down to stop it). That takes the Pi's Wi-Fi off \"$HOME_SSID\"."
	echo "Plug in a USB Wi-Fi adapter and it has both by itself: the hotspot on the Pi's own Wi-Fi, always on, and"
	echo "the adapter on \"$HOME_SSID\" whenever it is in range (README.md: The shack Pi)."
elif nmcli connection up tropo-hotspot >/dev/null 2>&1; then
	echo "Hotspot up. A phone that joined it before the update: forget $SSID on it, then join again."
else
	echo "The hotspot starts when the Pi has Wi-Fi that can be an access point: its own (a Pi 3 or newer) or a USB"
	echo "adapter (see README.md)."
fi

# A USB Wi-Fi adapter on the shack Pi (the radio its home network goes to: wifi_adapter.py) doesn't doze. Linux lets a
# Wi-Fi radio sleep between the router's beacons while little goes through it, which is what makes SSH, the panel and
# Pi Connect drag, and this Pi is on the mains. NetworkManager turns that off each time such a radio joins a network:
# every Wi-Fi radio but the Pi's own, whose driver is brcmfmac. One that is joined already is told now. (How fast the
# adapter is otherwise, it and the router settle between them: nothing here picks a band or a rate)
if [ -n "$DESKTOP" ]; then
	echo "== A USB Wi-Fi adapter doesn't doze (Wi-Fi power saving off for it), so the Pi answers at once"
	install -d /etc/NetworkManager/conf.d
	printf '%s\n' "# Tropo Pi (install.sh): a USB Wi-Fi adapter doesn't doze, so the Pi answers at once. Every Wi-Fi" \
		"# radio but the Pi's own (brcmfmac) has Wi-Fi power saving off whenever it joins a network" \
		'[connection-tropo-wifi-adapter]' 'match-device=type:wifi,except:driver:brcmfmac' 'wifi.powersave=2' \
		> /etc/NetworkManager/conf.d/tropo-wifi-adapter.conf
	for d in /sys/class/net/*; do
		[ -e "$d/phy80211" ] || continue
		case "$(readlink -f "$d/device/subsystem" 2>/dev/null)" in
		*/usb) iw dev "${d##*/}" set power_save off >/dev/null 2>&1 || true ;;
		esac
	done
else
	rm -f /etc/NetworkManager/conf.d/tropo-wifi-adapter.conf
fi
nmcli general reload conf >/dev/null 2>&1 || true

if [ -n "$DESKTOP" ]; then
	echo "== The desktop stays: started at boot and signed in, so Pi Connect can share it with no screen plugged in"
	raspi-config nonint do_boot_behaviour B4 || systemctl set-default graphical.target
	# ModemManager tries every new serial port as a modem (the radios' cables, a NanoVNA, an Arduino): off here too
	systemctl disable --now ModemManager.service 2>/dev/null || true
	# The DM-32UV's cable and sound card are named (tropo-usb), so nothing here opens an Icom's port or sound card.
	# Until then, none: a first install chooses nothing, and an update keeps what was chosen
	[ -e /etc/default/tropo-pi ] || printf '%s\n' \
		"# /etc/default/tropo-pi - which USB devices are the DM-32UV's: sudo tropo-usb chooses them" \
		'TROPO_CABLE=""' 'TROPO_SOUND=""' > /etc/default/tropo-pi
else
	echo "== Nothing else: boot to the console, without what an appliance doesn't need"
	systemctl set-default multi-user.target
	for s in triggerhappy.service cups.service cups-browsed.service ModemManager.service \
		 apt-daily.timer apt-daily-upgrade.timer man-db.timer; do
		systemctl disable --now "$s" 2>/dev/null || true
	done
fi

systemctl restart tropo-bridge.service tropo-sstv.service tropo-pi.service tropo-mail.service
systemctl restart tropo-fetch.timer
# The first fetch now, while the Pi is on the internet: the newest firmware build (its tools back up the codeplug),
# NZART's maps and band plans, and the 3D sea floor's map. It goes on in the background: journalctl -u tropo-fetch -f
systemctl start --no-block tropo-fetch.service

MISSED=
CONNECT=
if [ -n "$DESKTOP" ]; then
	echo "== The station's programs: wfview (the Icoms' front panel and waterfall), Hamlib's rigctld, WSJT-X, fldigi and"
	echo "   flrig, Gpredict (the IC-9700's satellites), dfu-util and NanoVNA-Saver, Thonny (the Pico W's bridge)"
	STATION="wfview libhamlib-utils wsjtx fldigi flrig gpredict dfu-util nanovna-saver thonny flatpak"
	# All at once, else one at a time, so one that's missing can't stop the rest
	# shellcheck disable=SC2086  # one package a word
	apt-get install -y $STATION || for p in $STATION; do apt-get install -y "$p" || MISSED="$MISSED $p"; done
	install -m 755 nanovna-flash.sh /usr/local/bin/nanovna-flash
	# A NanoVNA in DFU mode (STM32's bootloader) for the user at the desktop, without sudo
	install -d /etc/udev/rules.d
	echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="df11", MODE="0664", GROUP="plugdev"' \
		> /etc/udev/rules.d/60-nanovna-dfu.rules
	udevadm control --reload-rules 2>/dev/null || true

	echo "== Raspberry Pi Connect: this desktop, and a shell, in a browser on your PC, iPad or iPhone"
	DESK_USER=${SUDO_USER:-$(logname 2>/dev/null || true)}
	if [ -z "$DESK_USER" ] || [ "$DESK_USER" = root ]; then
		echo "Run the installer with sudo from your own user, not as root, to turn Pi Connect on for you."
	else
		apt-get install -y rpi-connect >/dev/null 2>&1 || true
		# Connect runs as your user: lingering starts your user's services at boot, so its remote shell is there
		# even before the desktop is (the desktop signs in by itself for its screen sharing)
		loginctl enable-linger "$DESK_USER" 2>/dev/null || true
		uid=$(id -u "$DESK_USER")
		i=0
		while [ ! -S "/run/user/$uid/bus" ] && [ "$i" -lt 15 ]; do sleep 1; i=$((i + 1)); done
		if runuser -u "$DESK_USER" -- env XDG_RUNTIME_DIR="/run/user/$uid" \
			DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" rpi-connect on >/dev/null 2>&1; then
			CONNECT=on
			runuser -u "$DESK_USER" -- env XDG_RUNTIME_DIR="/run/user/$uid" \
				DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" rpi-connect status 2>/dev/null |
				grep -qi '^signed in: yes' && CONNECT=signedin
		fi
	fi

	echo "== OrcaSlicer (Creality Print grew out of it, and it has the KE's profiles), from Flathub: the first time is a"
	echo "   big download"
	if ! command -v flatpak >/dev/null 2>&1; then
		MISSED="$MISSED OrcaSlicer"
	elif flatpak info com.orcaslicer.OrcaSlicer >/dev/null 2>&1; then
		flatpak update -y --noninteractive com.orcaslicer.OrcaSlicer || true
	else
		flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
		if ! flatpak install -y --noninteractive flathub com.orcaslicer.OrcaSlicer; then
			# No ARM build of it on Flathub: the aarch64 bundle from OrcaSlicer's own release on GitHub instead
			url=$(curl -fsSL https://api.github.com/repos/OrcaSlicer/OrcaSlicer/releases/latest |
				grep -o '"browser_download_url": *"[^"]*aarch64[^"]*\.flatpak"' | head -n 1 |
				sed 's/.*"\(https[^"]*\)"$/\1/' || true)
			if [ -n "$url" ] && curl -fL -o /tmp/orcaslicer.flatpak "$url" &&
				flatpak install -y --noninteractive /tmp/orcaslicer.flatpak; then
				:
			else
				MISSED="$MISSED OrcaSlicer"
			fi
			rm -f /tmp/orcaslicer.flatpak
		fi
	fi
fi

echo
if [ -n "$DESKTOP" ]; then
	echo "== Done. The panel: http://$NAME.local from your phone or PC on your home network (in Safari, Share > Add to"
	echo "   Home Screen gives it an icon)."
	echo "   The DM-32UV's cable and SSTV sound card: plug them in, then  sudo tropo-usb  (unplug and plug in each"
	echo "   when it asks), so the Pi never takes an Icom's."
	case "$CONNECT" in
	signedin) echo "   Pi Connect: on. connect.raspberrypi.com > Devices > $NAME > Connect via > Screen sharing." ;;
	on) echo "   Pi Connect: on, not linked to your account yet. Run  rpi-connect signin  (no sudo) and open the link." ;;
	*) echo "   Pi Connect didn't turn on: run  rpi-connect on  then  rpi-connect signin  (no sudo)." ;;
	esac
	echo "   NanoVNA firmware: nanovna-flash FILE.bin, with the NanoVNA in DFU mode."
	[ -z "$MISSED" ] || echo "   These didn't install:$MISSED. Run the installer again later to try them again."
	echo "   Restart once so the desktop starts signed in by itself: sudo reboot"
else
	echo "== Done. On your phone: join the Wi-Fi \"$SSID\" and the panel pops up. In Safari it's http://$NAME.local"
	echo "   (Share > Add to Home Screen gives it an icon). SSH from now on: ssh $(logname 2>/dev/null || echo user)@$NAME.local"
fi
echo "   Logs: journalctl -u tropo-pi -u tropo-bridge -u tropo-sstv -u tropo-fetch -u tropo-mail -f"
[ -z "$WAS_KERCHUNK" ] || echo "   Kerchunk is switched off, not removed: what it kept is still in /var/lib/tramper-pi."

# What it was installed with, for the panel's updates (More > The Pi > Updates: pi_update.py) to do the same; and the
# version, known only when such an update runs this (TROPO_SHA: it writes version.json after), else not known
install -d /var/lib/tropo-pi
# (and who ran it: an update from the panel runs it as root, and the shack Pi's Pi Connect is that user's)
WHO=${SUDO_USER:-$(logname 2>/dev/null || true)}
printf '{"name": "%s", "desktop": %s, "readonly": %s, "user": "%s"}\n' "$NAME" \
	"$([ -n "$DESKTOP" ] && echo true || echo false)" "$([ -n "$READONLY" ] && echo true || echo false)" \
	"$WHO" > /var/lib/tropo-pi/install.json
[ -n "$TROPO_SHA" ] || rm -f /var/lib/tropo-pi/version.json

if [ -n "$READONLY" ]; then
	echo "== Read-only SD card (takes effect after the reboot)"
	raspi-config nonint enable_overlayfs
	echo "Reboot now: sudo reboot"
fi
