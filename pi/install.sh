#!/bin/sh
# install.sh - turn a Raspberry Pi running Raspberry Pi OS Lite into the radio's companion: the Kestrel DROP to radio
# bridge, the radio's GPS copy on a topographic map of the North Island, SSTV sending and colour SSTV receiving, packet
# radio, email by radio (to and from a home station's Gmail), the radio's firmware updates and codeplug backups, NZART's
# repeater maps and band plans, with its own Wi-Fi hotspot and a control panel for your phone, all started at power-up
# and nothing else. Run it once, with the Pi on the internet by Ethernet:
#
#     sudo sh install.sh                                   asks for a password for the Pi's Wi-Fi (the first time)
#     sudo sh install.sh --wifi-password 'longpassword'    the same without asking, or a new one
#     sudo sh install.sh --wifi-name MyPi                  another network name (default TramperPi; the panel can
#                                                          rename it too: More > The Pi)
#     sudo sh install.sh --name mypi                       the Pi's name: the panel at http://mypi.local (default
#                                                          tramper: http://tramper.local, and ssh user@tramper.local)
#     sudo sh install.sh --readonly                        also make the SD card read-only, so pulling the plug
#                                                          can't hurt it (photos and settings then last until a reboot)
#     sudo sh install.sh --desktop                         the shack Pi instead: a Pi 5 (or 4) with Raspberry Pi OS
#                                                          with desktop keeps its desktop and its own name, turns on
#                                                          Raspberry Pi Connect, never lets the hotspot take its Wi-Fi
#                                                          off your home network, leaves the shack's other radios on
#                                                          USB alone (tramper-usb names the DM-32UV's cable and sound
#                                                          card) and adds the station's programs (README.md: The shack
#                                                          Pi)
#
# Run it again to update the programs (or tap Update in the panel: More > The Pi > Updates): the Wi-Fi keeps its name
# and password unless given. Undo the read-only card with:
#     sudo raspi-config nonint disable_overlayfs && sudo reboot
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
# The kit is tramper.local; the shack Pi keeps the name it was given in Imager, so the two never clash at home
if [ -z "$NAME" ]; then
	if [ -n "$DESKTOP" ]; then NAME=$(hostname); else NAME=tramper; fi
fi
# An update keeps the hotspot's name and password (the panel may have renamed it), unless given above
[ -n "$SSID" ] || SSID=$(nmcli -e no -g 802-11-wireless.ssid connection show tramper-hotspot 2>/dev/null || true)
[ -n "$SSID" ] || SSID=TramperPi
[ -n "$PASS" ] || PASS=$(nmcli -s -e no -g 802-11-wireless-security.psk connection show tramper-hotspot 2>/dev/null || true)
while [ ${#PASS} -lt 8 ]; do
	[ -n "$PASS" ] && echo "At least 8 characters, please."
	printf "A password for the Pi's Wi-Fi \"%s\" (8 or more characters): " "$SSID"
	read -r PASS
done

echo "== Packages: Bluetooth LE, serial, the web panel, SSTV pictures and sound, the band plan's pages, the hotspot,"
echo "   voice memos (ffmpeg reads a phone's recordings, Codec2 squeezes them for packet), the panel's own certificate"
echo "   for HTTPS (openssl: the Sight's camera)"
apt-get update
apt-get install -y python3-bleak python3-serial bluez rfkill \
	python3-flask python3-waitress python3-pil python3-numpy python3-venv python3-pip fonts-dejavu-core \
	alsa-utils dnsmasq-base iw poppler-utils ffmpeg codec2 openssl
command -v nmcli >/dev/null || { echo "This needs Raspberry Pi OS Bookworm or newer (NetworkManager)."; exit 1; }

echo "== The programs, started at boot: the cable's bridge (weather, GPS copy, packet, DMR data, email by radio,"
echo "   codeplug backups), the SSTV receiver, the panel, the home station's mailbox, the chronograph's listener (it"
echo "   listens only when the panel asks), the rangefinder's reader, and the hourly fetch (firmware builds, NZART's"
echo "   maps)"
install -d /opt/tramper-pi
install -m 755 kestrel_serial_bridge.py tramper_pi.py sstv_rx.py fw_store.py nzart_store.py radio_tools.py \
	mail_home.py rangefinder_explorer.py chrono.py rangefinder.py pi_update.py /opt/tramper-pi/
install -m 644 radio_link.py radio_sstv.py radio_packet.py gps_store.py packet_store.py packet.py ax25.py panel.html \
	radio_panel.py codeplug_store.py pi_link.js voice_memo.py radio_voice.py mail_link.py mail_store.py \
	mail_format.py mail_filter.py map.js codeplug_edit.py aprs.py radio_aprs.py radio_dgram.py dmr_link.py \
	dmr_store.py aim.py certs.py wmm.py sight.html sight.js ball_profile.py ballistics_profile.json ble_agent.py \
	usb_choice.py ball_copy.py /opt/tramper-pi/
install -m 755 tramper-usb.sh /usr/local/bin/tramper-usb    # names the radio's cable and sound card (usb_choice.py)
install -d /opt/tramper-pi/maps             # the GPS page's map: the radio's own basemap and height map
install -m 644 maps/basemap.bin maps/north-island.topo /opt/tramper-pi/maps/
rm -rf /opt/kestrel-bridge                  # where an earlier install put the bridge
[ -x /opt/tramper-pi/venv/bin/python ] || python3 -m venv --system-site-packages /opt/tramper-pi/venv
/opt/tramper-pi/venv/bin/pip install --quiet --disable-pip-version-check "pysstv==0.5.10"
install -m 644 kestrel-bridge.service sstv-rx.service tramper-pi.service tramper-fetch.service tramper-fetch.timer \
	tramper-mail.service tramper-chrono.service tramper-rangefinder.service /etc/systemd/system/

systemctl daemon-reload
systemctl enable bluetooth.service kestrel-bridge.service sstv-rx.service tramper-pi.service tramper-fetch.timer \
	tramper-mail.service tramper-chrono.service tramper-rangefinder.service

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
# (tramper_pi.py). NetworkManager's DNS for the hotspot reads this directory
install -d /etc/NetworkManager/dnsmasq-shared.d
{
	echo "# Kerchunk's captive portal (install.sh): the phones' internet checks come to the Pi"
	for h in captive.apple.com www.appleiphonecell.com www.itools.info www.ibook.info www.airport.us \
		 www.thinkdifferent.us connectivitycheck.gstatic.com connectivitycheck.android.com clients3.google.com \
		 www.msftconnecttest.com www.msftncsi.com detectportal.firefox.com; do
		echo "address=/$h/10.42.0.1"
	done
} > /etc/NetworkManager/dnsmasq-shared.d/tramper-portal.conf

echo "== The Wi-Fi hotspot \"$SSID\" on the Pi's own Wi-Fi or a USB adapter: the Pi is 10.42.0.1"
raspi-config nonint do_wifi_country NZ 2>/dev/null || true
rfkill unblock wifi 2>/dev/null || true
# The shack Pi on your home Wi-Fi (set in Imager, or joined from the desktop): there the hotspot never starts by
# itself, since starting it takes the Pi's Wi-Fi off the home network, and Pi Connect with it. Without one (the Pi on
# Ethernet) it starts at boot as on the kit, below any Wi-Fi network you add later
HOME_WIFI=
AUTO=yes
PRIO=0
if [ -n "$DESKTOP" ]; then
	HOME_WIFI=$(nmcli -t -f NAME,TYPE connection show 2>/dev/null | sed -n 's/:802-11-wireless$//p' |
		grep -vx tramper-hotspot | head -n 1 || true)
	PRIO=-10
	[ -z "$HOME_WIFI" ] || AUTO=no
fi
nmcli connection delete tramper-hotspot >/dev/null 2>&1 || true
# WPA2 with AES and no protected management frames (pmf): the built-in Wi-Fi of a Pi 3 or newer offers them but can't
# keep them, so a phone that uses them sees the network and can't join
nmcli connection add type wifi ifname '*' con-name tramper-hotspot autoconnect "$AUTO" ssid "$SSID" \
	connection.autoconnect-priority "$PRIO" \
	802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 802-11-wireless.powersave 2 \
	ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
	wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp wifi-sec.group ccmp wifi-sec.pmf disable \
	wifi-sec.psk "$PASS" >/dev/null
if [ -n "$HOME_WIFI" ]; then
	HOME_SSID=$(nmcli -e no -g 802-11-wireless.ssid connection show "$HOME_WIFI" 2>/dev/null || true)
	[ -n "$HOME_SSID" ] || HOME_SSID=$HOME_WIFI
	echo "The Pi is on your Wi-Fi \"$HOME_SSID\", so the hotspot starts only when you start it:"
	echo "sudo nmcli connection up tramper-hotspot (down to stop it). That takes the Pi's Wi-Fi off \"$HOME_SSID\";"
	echo "on Ethernet, or with a USB Wi-Fi adapter for the hotspot, it can have both."
elif nmcli connection up tramper-hotspot >/dev/null 2>&1; then
	echo "Hotspot up. A phone that joined it before the update: forget $SSID on it, then join again."
else
	echo "The hotspot starts when the Pi has Wi-Fi that can be an access point: its own (a Pi 3 or newer) or a USB"
	echo "adapter (see README.md)."
fi

if [ -n "$DESKTOP" ]; then
	echo "== The desktop stays: started at boot and signed in, so Pi Connect can share it with no screen plugged in"
	raspi-config nonint do_boot_behaviour B4 || systemctl set-default graphical.target
	# ModemManager tries every new serial port as a modem (the radios' cables, a NanoVNA, an Arduino): off here too
	systemctl disable --now ModemManager.service 2>/dev/null || true
	# The DM-32UV's cable and sound card are named (tramper-usb), so nothing here opens an Icom's port or sound card.
	# Until then, none: a first install chooses nothing, and an update keeps what was chosen
	[ -e /etc/default/tramper-pi ] || printf '%s\n' \
		"# /etc/default/tramper-pi - which USB devices are the DM-32UV's: sudo tramper-usb chooses them" \
		'TRAMPER_CABLE=""' 'TRAMPER_SOUND=""' > /etc/default/tramper-pi
else
	echo "== Nothing else: boot to the console, without what an appliance doesn't need"
	systemctl set-default multi-user.target
	for s in triggerhappy.service cups.service cups-browsed.service ModemManager.service \
		 apt-daily.timer apt-daily-upgrade.timer man-db.timer; do
		systemctl disable --now "$s" 2>/dev/null || true
	done
fi

systemctl restart kestrel-bridge.service sstv-rx.service tramper-pi.service tramper-mail.service tramper-chrono.service \
	tramper-rangefinder.service
systemctl restart tramper-fetch.timer
# The first fetch now, while the Pi is on the internet: the newest firmware build (its tools back up the codeplug), and
# NZART's maps and band plans. It goes on in the background: journalctl -u tramper-fetch -f
systemctl start --no-block tramper-fetch.service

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
	echo "   The DM-32UV's cable and SSTV sound card: plug them in, then  sudo tramper-usb  (unplug and plug in each"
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
echo "   Logs: journalctl -u tramper-pi -u kestrel-bridge -u sstv-rx -u tramper-fetch -u tramper-mail -u tramper-chrono"
echo "   -u tramper-rangefinder -f"

# What it was installed with, for the panel's updates (More > The Pi > Updates: pi_update.py) to do the same; and the
# version, known only when such an update runs this (KERCHUNK_SHA: it writes version.json after), else not known
install -d /var/lib/tramper-pi
# (and who ran it: an update from the panel runs it as root, and the shack Pi's Pi Connect is that user's)
WHO=${SUDO_USER:-$(logname 2>/dev/null || true)}
printf '{"name": "%s", "desktop": %s, "readonly": %s, "user": "%s"}\n' "$NAME" \
	"$([ -n "$DESKTOP" ] && echo true || echo false)" "$([ -n "$READONLY" ] && echo true || echo false)" \
	"$WHO" > /var/lib/tramper-pi/install.json
[ -n "$KERCHUNK_SHA" ] || rm -f /var/lib/tramper-pi/version.json

if [ -n "$READONLY" ]; then
	echo "== Read-only SD card (takes effect after the reboot)"
	raspi-config nonint enable_overlayfs
	echo "Reboot now: sudo reboot"
fi
