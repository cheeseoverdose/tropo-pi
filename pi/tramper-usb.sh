#!/bin/sh
# tramper-usb.sh - tell the Pi which USB devices are the DM-32UV's: its programming cable and the SSTV sound card
# (install.sh puts it in /usr/local/bin as tramper-usb). The kit takes the first USB serial port and the first USB
# sound card it finds. A Pi with the shack's other radios on USB too (an IC-7300 or IC-9700 brings a serial port and a
# sound card of its own, a NanoVNA and an FT-817's CAT lead bring serial ports) names the radio's instead, so the
# bridge and the SSTV receiver never open anything else. The choice goes in /etc/default/tramper-pi (usb_choice.py
# reads it), and the bridge and the receiver start again to use it.
#
#   sudo tramper-usb                  both, by plugging each in again: unplug, Enter, plug it in
#   sudo tramper-usb cable [--add]    the programming cable alone (--add: one more radio's, keeping the first)
#   sudo tramper-usb sound            the sound card alone
#   sudo tramper-usb cable DEVICE...  name the cable(s) yourself (a /dev/serial/by-id or by-path name)
#   sudo tramper-usb sound CARD...    name the card yourself (ALSA's name for it, the one in [ ] in /proc/asound/cards)
#   tramper-usb show                  what is chosen, and what is plugged in now
#   sudo tramper-usb none             nothing: the bridge and the receiver leave every port and card alone
#   sudo tramper-usb any              the kit's way again: the first USB serial port and the first USB sound card

CONF=${TRAMPER_USB_CONF:-/etc/default/tramper-pi}
DEV=${TRAMPER_DEV:-/dev}
ASOUND=${TRAMPER_ASOUND:-/proc/asound/cards}
WAIT=${TRAMPER_USB_WAIT:-60}

die() { echo "tramper-usb: $*" >&2; exit 1; }

ttys() {        # the USB serial ports there now
	for d in "$DEV"/ttyUSB* "$DEV"/ttyACM*; do [ -e "$d" ] && echo "$d"; done
}

cards() {       # the sound cards there now, by ALSA's name for each
	[ -r "$ASOUND" ] && sed -n 's/^ *[0-9][0-9]* \[\([^]]*\)\].*/\1/p' "$ASOUND" | sed 's/ *$//'
}

newcomer() {    # newcomer LIST BEFORE: what LIST (ttys or cards) shows within $WAIT s that BEFORE didn't
	i=0
	while [ "$i" -lt "$WAIT" ]; do
		for x in $($1); do
			printf '%s\n' "$2" | grep -qxF "$x" || { echo "$x"; return 0; }
		done
		sleep 1
		i=$((i + 1))
	done
	return 1
}

same() { [ "$(readlink -f "$1")" = "$(readlink -f "$2")" ]; }

stable() {      # the name that stays with a port: by-id where the adapter has a serial number of its own (it follows
	# the cable to any socket), else by-path (the socket it is in: two adapters without one look alike by-id)
	if command -v udevadm >/dev/null 2>&1 && udevadm info -q property -n "$1" 2>/dev/null | grep -q '^ID_SERIAL_SHORT=.'
	then
		for l in "$DEV"/serial/by-id/*; do [ -e "$l" ] && same "$l" "$1" && { echo "$l"; return; }; done
	fi
	for l in "$DEV"/serial/by-path/* "$DEV"/serial/by-id/*; do [ -e "$l" ] && same "$l" "$1" && { echo "$l"; return; }; done
	echo "$1"
}

get() {         # get KEY: its value in the file; fails where the file doesn't name it
	[ -r "$CONF" ] || return 1
	line=$(grep "^$1=" "$CONF" | tail -n 1) || return 1
	v=${line#*=}
	v=${v#\"}
	printf '%s' "${v%\"}"
}

put() {         # put KEY VALUE: KEY set, the other one kept as it was (left out stays left out)
	tmp="$CONF.new.$$"
	{
		echo "# /etc/default/tramper-pi - which USB devices are the DM-32UV's (tramper-usb writes this, usb_choice.py reads"
		echo "# it). A name left out: the kit's way, the first one plugged in. Empty: none at all."
		for k in TRAMPER_CABLE TRAMPER_SOUND; do
			if [ "$k" = "$1" ]; then
				echo "$k=\"$2\""
			elif v=$(get "$k"); then
				echo "$k=\"$v\""
			fi
		done
	} > "$tmp" || { rm -f "$tmp"; die "couldn't write $CONF"; }
	if ! { chmod 644 "$tmp" && mv "$tmp" "$CONF"; }; then
		rm -f "$tmp"
		die "couldn't write $CONF"
	fi
}

restart() {     # the bridge or the receiver started again, to take up the new choice (if it's running)
	command -v systemctl >/dev/null 2>&1 && systemctl try-restart "$@" >/dev/null 2>&1
	return 0
}

writable() {
	[ -w "$CONF" ] || { [ ! -e "$CONF" ] && [ -w "$(dirname "$CONF")" ]; } || die "run it with sudo: sudo tramper-usb $*"
}

ask() {         # ask WHAT: unplug, Enter (or s to skip); fails on a skip
	echo
	echo "$1: unplug it from the Pi now if it's in, then press Enter (or s and Enter to skip it)."
	read -r answer
	[ "$answer" != s ] && [ "$answer" != S ]
}

pick_cable() {  # pick_cable [add]
	ask "The DM-32UV's programming cable" || { echo "Cable left as it was."; return 0; }
	before=$(ttys)
	echo "Now plug it into the Pi (waiting up to $WAIT s)..."
	dev=$(newcomer ttys "$before") || { echo "No new serial port showed up, so the cable is left as it was."; return 1; }
	command -v udevadm >/dev/null 2>&1 && udevadm settle -t 5 2>/dev/null
	name=$(stable "$dev")
	if [ "$1" = add ] && old=$(get TRAMPER_CABLE) && [ -n "$old" ]; then
		# shellcheck disable=SC2086  # the cables chosen before, one a line
		printf '%s\n' $old | grep -qxF "$name" || name="$old $name"
	fi
	put TRAMPER_CABLE "$name"
	echo "The radio's cable: $name"
	case "$name" in
	*/by-path/*) echo "(Keep it in that USB socket: the adapter has no serial number of its own, so the Pi knows it by the socket.)" ;;
	esac
	restart kestrel-bridge.service
}

pick_sound() {
	ask "The SSTV sound card (the one with the APRS-K1 cable)" || { echo "Sound card left as it was."; return 0; }
	before=$(cards)
	echo "Now plug it into the Pi (waiting up to $WAIT s)..."
	card=$(newcomer cards "$before") || { echo "No new sound card showed up, so it is left as it was."; return 1; }
	put TRAMPER_SOUND "$card"
	echo "The SSTV sound card: $card"
	restart sstv-rx.service
}

show() {
	if [ ! -e "$CONF" ]; then
		echo "Nothing chosen: the kit's way, the first USB serial port and the first USB sound card."
	else
		for k in TRAMPER_CABLE TRAMPER_SOUND; do
			if [ "$k" = TRAMPER_CABLE ]; then what="Programming cable"; else what="SSTV sound card"; fi
			if v=$(get "$k"); then
				echo "$what: ${v:-none}"
			else
				echo "$what: the kit's way (the first one plugged in)"
			fi
		done
	fi
	echo "Plugged in now:"
	for d in $(ttys); do echo "  serial port $(stable "$d")"; done
	for c in $(cards); do echo "  sound card $c"; done
}

case "$1" in
"")
	writable
	pick_cable
	pick_sound
	echo
	show
	;;
cable)
	writable "$@"
	shift
	if [ "$1" = --add ]; then
		pick_cable add
	elif [ $# -gt 0 ]; then
		put TRAMPER_CABLE "$*"
		echo "The radio's cable: $*"
		restart kestrel-bridge.service
	else
		pick_cable
	fi
	;;
sound)
	writable "$@"
	shift
	if [ $# -gt 0 ]; then
		put TRAMPER_SOUND "$*"
		echo "The SSTV sound card: $*"
		restart sstv-rx.service
	else
		pick_sound
	fi
	;;
show)
	show
	;;
none)
	writable "$@"
	put TRAMPER_CABLE ""
	put TRAMPER_SOUND ""
	echo "Nothing chosen: the bridge and the SSTV receiver leave every port and card alone."
	restart kestrel-bridge.service sstv-rx.service
	;;
any)
	writable "$@"
	rm -f "$CONF"
	echo "The kit's way: the first USB serial port and the first USB sound card."
	restart kestrel-bridge.service sstv-rx.service
	;;
-h|--help)
	sed -n '2,/^$/s/^# \{0,1\}//p' "$0"
	;;
*)
	die "unknown: $1 (tramper-usb --help)"
	;;
esac
