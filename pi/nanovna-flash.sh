#!/bin/sh
# nanovna-flash.sh - firmware onto a NanoVNA-H (or an H4) from the Pi, or any Linux computer, with dfu-util: what is
# on it saved first, then the new firmware, then read back and checked byte for byte. The Linux twin of the Windows
# flasher (install.sh --desktop puts it in /usr/local/bin as nanovna-flash).
#
#   nanovna-flash FIRMWARE.bin       save what's on it, flash, check (the usual)
#   nanovna-flash FIRMWARE.dfu       the same from a .dfu file; dfu-util checks the file then, not the NanoVNA (the
#                                    .bin of the same build gets the read-back check)
#   nanovna-flash --backup [FILE]    only save what's on it (default: nanovna-backup-DATE-TIME.bin, here)
#   nanovna-flash --restore FILE     a saved copy back on, checked the same way
#
# First put the NanoVNA in DFU mode: switch it off, hold the jog switch pressed in and switch it on (the screen stays
# blank: that's right), or use DFU in its menu where it has one. Then plug it into the Pi. When it's done, switch the
# NanoVNA off and on to start the new firmware. The calibration slots are left alone: a .bin only rewrites the pages it
# covers (a full backup put back brings the calibration it had).

VIDPID=0483:df11                # STM32's own DFU bootloader
BASE=0x08000000                 # where the flash starts
DFU=${DFU_UTIL:-dfu-util}

die() { echo "nanovna-flash: $*" >&2; exit 1; }

usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; exit "${1:-0}"; }

find_dfu() {    # the NanoVNA in DFU mode, and the size of its flash from the bootloader's own description of it
	command -v "$DFU" >/dev/null 2>&1 || die "dfu-util isn't installed (sudo apt install dfu-util)"
	list=$("$DFU" -l 2>/dev/null)
	line=$(printf '%s\n' "$list" | grep "\[$VIDPID\]" | grep "alt=0" | head -n 1)
	[ -n "$line" ] || die "no NanoVNA in DFU mode on USB. Switch it off, hold the jog switch in, switch it on, plug it in, and run this again."
	# name="@Internal Flash  /0x08000000/064*0002Kg": 64 pages of 2 KB (an H's 128 KB; an H4's is 256 KB)
	pages=$(printf '%s\n' "$line" | sed -n 's|.*/0x08000000/0*\([1-9][0-9]*\)\*0*\([1-9][0-9]*\)K.*|\1 \2|p')
	if [ -n "$pages" ]; then
		# shellcheck disable=SC2086  # the two numbers
		set -- $pages
		SIZE=$(($1 * $2 * 1024))
	else
		SIZE=131072
	fi
}

firmware_like() {       # an STM32 image: its first word a stack in RAM (0x2000....), its second a reset address in flash
	# shellcheck disable=SC2046  # the two words
	set -- $(od -An -tx4 -N8 "$1")
	case "$1" in 2000????) ;; *) return 1 ;; esac
	case "$2" in 080?????) ;; *) return 1 ;; esac
}

dfu() {         # dfu-util, quiet unless it fails
	"$DFU" "$@" >"$TMPD/dfu.log" 2>&1 || { cat "$TMPD/dfu.log" >&2; return 1; }
}

backup() {      # backup FILE
	[ -e "$1" ] && die "$1 is there already: give the backup another name"
	echo "Saving what's on the NanoVNA ($SIZE bytes) to $1..."
	dfu -d "$VIDPID" -a 0 -s "$BASE:$SIZE" -U "$1" || die "the backup didn't work, so nothing was changed"
	[ "$(wc -c < "$1")" -eq "$SIZE" ] || die "the backup came out the wrong size, so nothing was changed"
}

check_bin() {   # check_bin FILE: it fits and looks like firmware, before anything is touched
	n=$(wc -c < "$1")
	[ "$n" -gt 0 ] && [ "$n" -le "$SIZE" ] || die "$1 is $n bytes, which doesn't fit the NanoVNA's $SIZE"
	firmware_like "$1" || die "$1 doesn't look like NanoVNA firmware (an STM32 .bin), so nothing was changed"
}

flash_bin() {   # flash_bin FILE: on, then read back and compared
	n=$(wc -c < "$1")
	echo "Flashing $1..."
	dfu -d "$VIDPID" -a 0 -s "$BASE" -D "$1" ||
		die "flashing didn't finish. It's still in DFU mode: run this again, or --restore your backup"
	echo "Reading it back to check..."
	dfu -d "$VIDPID" -a 0 -s "$BASE:$n" -U "$TMPD/readback.bin" ||
		die "it flashed, but reading it back didn't work: run this again to be sure"
	cmp -s "$1" "$TMPD/readback.bin" ||
		die "what's on the NanoVNA isn't what was sent. It's still in DFU mode: run this again, or --restore your backup"
	echo "Checked: the NanoVNA has exactly $1 on it."
}

flash_dfu() {   # flash_dfu FILE: a DfuSe file carries its own address and checksum
	echo "Flashing $1..."
	dfu -d "$VIDPID" -a 0 -D "$1" ||
		die "flashing didn't finish. It's still in DFU mode: run this again, or --restore your backup"
}

finished() {    # finished [BACKUP]
	echo "Done. Switch the NanoVNA off and on to start it."
	[ -z "$1" ] || echo "What was on it before is in $1 (nanovna-flash --restore $1 puts it back)."
}

stamp() { echo "nanovna-backup-$(date +%Y%m%d-%H%M%S).bin"; }

TMPD=$(mktemp -d) || die "no room for a temporary folder"
trap 'rm -rf "$TMPD"' EXIT

case "$1" in
""|-h|--help)
	usage
	;;
--backup)
	find_dfu
	f=${2:-$(stamp)}
	backup "$f"
	echo "Saved: $f"
	;;
--restore)
	[ -n "$2" ] && [ -r "$2" ] || die "which backup? nanovna-flash --restore FILE"
	find_dfu
	check_bin "$2"
	flash_bin "$2"
	finished
	;;
-*)
	usage 1
	;;
*.dfu|*.DFU)
	[ -r "$1" ] || die "$1: no such file"
	find_dfu
	f=$(stamp)
	backup "$f"
	flash_dfu "$1"
	finished "$f"
	;;
*)
	[ -r "$1" ] || die "$1: no such file"
	find_dfu
	check_bin "$1"
	f=$(stamp)
	backup "$f"
	flash_bin "$1"
	finished "$f"
	;;
esac
