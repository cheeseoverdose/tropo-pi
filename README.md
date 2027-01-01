# Tropo Pi

The Raspberry Pi side of **Tropo**, a ham radio and maps system for the
Baofeng DM-32UV and LilyGO's radios:

| Part | What it is |
|---|---|
| [Tropo](https://github.com/cheeseoverdose/tropo) | Firmware for the DM-32UV: SSTV, APRS, packet, DMR data, the 70 cm link, weather, navigation on a North Island map |
| **Tropo Pi** (this) | A Raspberry Pi beside the radio, run from your phone, iPad or computer over the Pi's own Wi-Fi: it sends files and messages through the radio, flashes its firmware over the programming cable, and updates itself from its own page |
| [Tropo Deck, Tropo Beam](https://github.com/cheeseoverdose/tropo-deck) | Firmware for the T-Deck (70 cm or 865 MHz, by the radio inside it), with the topographic maps, the T-Beam 1W (70 cm), the T-Beam Supreme (865 MHz) and the T3-S3, as a relay between those on 865 MHz. A T-Deck or a T-Beam Supreme can take the DM-32UV's place on the Pi's cable |

Ham radio and maps, and nothing else.

> **Disclaimer:** provided as is, without warranty, and used entirely at your
> own risk: the authors take no responsibility for how it's used. Use it only
> where, and in the way, it is legal in your country or jurisdiction and under
> your licence. See [DISCLAIMER.md](DISCLAIMER.md).

The code is MIT licensed ([LICENSE](LICENSE)). It grew from Kerchunk
(github.com/cheeseoverdose/kerchunk), also MIT. The map data in `pi/maps` keeps
its own licences (CC BY 4.0 and public domain: [pi/maps/README.md](pi/maps/README.md)).

- **SSTV both ways**: send a photo or a test pattern from your phone (the radio
  keys and sends it itself through the programming cable, or through a sound
  card and the APRS-K1 cable), and keep every picture the radio hears or
  sends, decoded in colour. Through the sound card it works with other radios
  with the 2-pin jack too, keyed by their VOX; FM voice memos as well. What
  only the DM-32UV can do greys while it isn't plugged in.
- **Files and messages from a phone, an iPad or a computer**, three ways:
  - **The 70 cm link**: with a Tropo Deck (T-Deck), a Tropo Beam (T-Beam 1W)
    or another Tropo Pi. Every transmission begins with a header saying how
    fast the sender's radio can go, so each pair uses the fastest speed both
    have: 1 kbit/s through the DM-32UV's FM audio, up to 15 kbit/s between
    two LilyGO radios. See [pi/README.md](pi/README.md#the-70-cm-link).
  - **DMR data**: between two Tropo Pis as DMR packet data through the
    radios, each piece acknowledged by the other radio and sent again if it
    wasn't. See [pi/README.md](pi/README.md#dmr-data).
  - **Packet radio**: a terminal for BBSs and nodes, your own mailbox, the
    channel's chat, and the radio as a KISS TNC for apps on the Wi-Fi.
- **Or a LilyGO radio in the DM-32UV's place**: a T-Beam Supreme, a T-Deck or a
  T-Display P4 on the USB cable runs the link by itself, at up to 15 kbit/s and
  more, with its GPS track, APRS, packet radio, mail and settings on the same
  pages. See
  [pi/README.md](pi/README.md#a-lilygo-radio-in-the-dm-32uvs-place).
- **APRS**: the stations the radio hears (positions, Mic-E, objects, weather
  stations, digipeaters, iGates) on the radio's own map with their trails,
  distance and bearing; APRS messages with delivery receipts; beacons.
- **Email over the air**: write and read email in the field, photos and small
  files included, through a second Tropo Pi at home that fetches and sends it
  with Gmail, and a third as a relay between them where they can't hear each
  other (off unless you set one up). By packet on FM or over DMR data; the
  format is published in [pi/README.md](pi/README.md#mail).
- **Tropo Chat**: a message board that every Tropo device on the same Wi-Fi
  shares (Pi, tablet, T-Display P4, T-Deck, T-Beam), with your name on what
  you write. It needs no radio, no internet and nothing in the middle. See
  [pi/README.md](pi/README.md#tropo-chat).
- **Weather**: a Kestrel DROP read over Bluetooth and passed to the radio,
  which shows it and, if you choose, sends it in your APRS beacons or as an
  APRS weather station.
- **The radio's firmware and codeplug**: each new Tropo build fetched from
  GitHub and installed from the Pi's page over the USB programming cable (no
  keys to hold); the codeplug backed up by itself and edited on the phone.
- **Maps**: the radio's GPS copy (tracks, waypoints, courses) on the radio's
  own topographic map of the North Island, offline, with the rest of the world
  round it in the colours of the satellites, as GPX files too; the
  T-Deck's sea-floor map and aerial photos over it, loaded from the T-Deck's
  card; the sea floor in 3D from Coromandel to White Island, and a plain map of the
  rest of the North Island round it, with you on the water where the radio's GPS says
  and how deep it is under you; NZART's repeater maps and
  2 m / 70 cm band plan kept for the field.
- **Voice memos**: a recording from your phone sent over the radio, as packet
  data for another Tropo Pi or on FM for anyone, with your callsign in Morse
  after it.
- **Satellites**: the amateur satellites with every mode's uplink, downlink,
  tone and notes (FM repeaters, linear transponders, digipeaters, the ones
  that send pictures), which of them operators have heard in the last three
  days by [AMSAT's status page](https://status.amsat.org), their passes over
  where you are with a sky plot and the Doppler-corrected frequencies, and
  their Keplerian elements, fetched while the Pi has the internet and kept
  for the field. Up to ten go to the radio with their frequencies, where
  Tools > Satellite tracks them; the page can tune the radio to one, with
  the radio correcting for Doppler by itself, or have it done as each rises.
  See [pi/README.md](pi/README.md#satellites).
- **Updates from its own page**: More > The Pi > Updates fetches the newest
  Tropo Pi from GitHub and installs it.

Nothing a message, a file or a check-in sends stays on the air more than its
limit (2 minutes for one message or file on the 70 cm link, 2.5 for DMR data
and a mail check-in), repeats included.

**Where it stands:** everything here passes its tests against stand-ins for
the radio (a T-Beam Supreme's, a T-Deck's, a T-Display P4's and a relay's are their
firmware's own code, run on a computer). The 70 cm link through the DM-32UV is new and has not been on
the air yet: treat its first contacts as a bench test.

| Folder | What it is |
| --- | --- |
| `pi/` | **The Raspberry Pi kit**: the panel (`panel.html`, served by `tropo_pi.py`), the cable's owner (`tropo_bridge.py`), the colour SSTV receiver, the installer. Start with [pi/README.md](pi/README.md) |
| `tests/` | The kit's tests: `python3 -m unittest discover -s tests` |
| the files at the top | The Kestrel DROP bridge on a Pi Pico W instead of a Pi, and PC test tools (below) |

## Install on the Pi from here

With the Pi on your router by Ethernet (step 2 of [pi/README.md](pi/README.md)):

```
curl -L https://github.com/cheeseoverdose/tropo-pi/archive/refs/heads/main.tar.gz | tar xz
sudo sh tropo-pi-main/pi/install.sh
```

Run the same two lines again to update it, or tap **Update the Pi** in the
panel (More > The Pi > Updates).

On a Pi that ran Kerchunk, the installer switches Kerchunk off (the two can't
share the radio's cable) and starts Tropo Pi with a copy of what Kerchunk
kept; nothing of Kerchunk is removed. See [pi/README.md](pi/README.md#2-install).

On a desktop Pi 5 in the shack instead (it keeps its desktop, gets Raspberry Pi
Connect and the station's programs, and leaves the other radios on USB alone),
add `--desktop`: see
[pi/README.md: The shack Pi](pi/README.md#the-shack-pi-a-pi-5-with-its-desktop).

The radio needs Tropo on it. Each build is a release on GitHub, and the Pi
fetches the newest by itself (More > Firmware on the Pi's page installs it).

---

# Kestrel DROP D3 to the DM-32UV

A Raspberry Pi Pico W reads your Kestrel DROP D3 over Bluetooth and passes the
temperature, humidity and pressure to the radio through its programming jack.
The radio needs the Tropo firmware (its weather input, `CONFIG_WEATHER`, is on
for the DM-32UV). The radio then uses it in:

- **Tools > Weather**: the reading (temperature, humidity, pressure, dew
  point), and where readings may come from: *Cable weather* (this bridge) and
  *APRS weather* (weather stations heard, when the cable has none).
- **Home**: Temperature, Humidity and Baro (sea level, once the radio knows
  its height; else the station pressure) above the GPS rows.
- **Tools > APRS > Weather**: *Comment* (the default) starts each beacon's
  comment with `22.6C 59% 1017hPa` (sea-level pressure; needs a height in your
  position). *WX station* also sends a proper weather report as `YOURCALL-13`
  once you've stood still for 3 minutes, at most every 5 minutes. *Off* sends
  no weather.

**Leave Tools > APRS > KISS on USB off** while anything is plugged into the
jack. With it off the radio never talks back on the line. Talking both ways at
once can hang the jack's line until the radio is switched off.

## Files

| File | What it does |
| --- | --- |
| `kestrel_bridge.py` | **The bridge.** Runs on the Pico W: DROP -> radio, every 15 s |
| `send_test_wx.py` | Runs on a PC: sends a test reading through an ordinary programming cable |
| `pi/` | **Raspberry Pi:** the weather bridge through an uncut programming cable, the radio's tracks, waypoints and courses copied whenever that cable is in (GPX files), SSTV sent from your photos and colour SSTV received off the radio, with its own Wi-Fi hotspot and a control panel for your phone. See `pi/README.md` |
| `wiring.svg` | The wiring, as a picture |
| `kestrel_drop.py` | Reads the DROP once and prints it (a quick Bluetooth check) |
| `kestrel_explorer.py`, `match_finder.py` | Only needed if a DROP firmware update moves its data around |
| `aprs_wx.py`, `station_demo.py` | The earlier stand-alone weather station idea. Not needed: the radio now does the APRS part itself |
| `kutil.py` | Helpers for the explorer and matcher |

## 1. Test the radio first (no soldering)

With the new firmware on the radio and your normal programming cable:

1. On the radio: Tools > APRS > KISS on USB **off**.
2. On the PC: `pip install pyserial`, then
   `python send_test_wx.py --port COM5` (your cable's port; on Linux `/dev/ttyUSB0`).
3. Open Tools > Weather. Within 10 seconds it should show the reading
   (22.6°, 59%, 1012 hPa). Try other values:
   `--temp -3.5 --rh 90 --press 985`.

`--press` is **station pressure**: what a barometer reads where you are, not
the sea-level figure from a forecast. That's what the DROP measures; the
radio works out the sea level figure from its height.

## 2. The Pico W

1. Hold BOOTSEL, plug the Pico W into the PC, and copy the **Pico W**
   MicroPython UF2 onto it.
2. In Thonny: Tools > Manage packages > install `aioble`.
3. Open `kestrel_bridge.py` and save it to the Pico **as `main.py`**, so it
   starts by itself on power-up.
4. Close Kestrel LiNK on your phone (the DROP talks to one thing at a time)
   and press Run. The console should show `Connected to D3 - 2196735` and a
   `$WIMDA,...` line every 15 seconds. The green LED blinks once per line.

Two LED blinks every 10 s: it can't find the DROP. Five fast blinks: the
Bluetooth link failed; it tries again by itself.

## 3. Wiring

See `wiring.svg`. Parts: one NPN transistor (2N3904 or BC547), a small
Schottky diode (BAT43, BAT85 or 1N5711), 4.7 kΩ, 10 kΩ and 100 kΩ resistors,
and a K1 plug (cut an old programming cable, or a pair of 2.5 mm and 3.5 mm
plugs).

| From | To |
| --- | --- |
| Pico GP0 (pin 1) | 10 kΩ, then the transistor's **base** |
| Transistor base | 100 kΩ to the **emitter** |
| Transistor emitter | Pico GND (pin 3), and the K1 plug's **2.5 mm sleeve** (radio ground) |
| Transistor collector | The K1 plug's **3.5 mm sleeve** (the radio's data-in / PTT line) |
| Pico 3V3 OUT (pin 36) | 4.7 kΩ, then the diode (its band towards the collector), then the **collector** |

Nothing else connects to the radio: no power, no other contacts. The Pico gets
its power from its own USB power bank (one that doesn't switch off at low
current) or 3 AA cells on VSYS (pin 39) and GND.

Legs, flat face towards you, legs down: **2N3904** E B C (left to right),
**BC547** C B E. Check yours: the two are mirror images.

**Check the plug before you trust it.** Most K1 cables put the data line into
the radio on the 3.5 mm sleeve and ground on the 2.5 mm sleeve (shorting the
two is PTT). With the uncut cable plugged into the PC only, the 3.5 mm sleeve
should read about 3 to 5 V against the 2.5 mm sleeve: that's the PC's data
line, idling high. After cutting, use the meter's continuity beep to find
which wire goes to each sleeve.

Why the transistor: it can only pull the line down, like the cable does for
each 0 bit. A Pico that is off, starting up or idle leaves the line alone, so
it can't key the radio. The bridge inverts its serial output and the
transistor inverts it back.

Why the 4.7 kΩ and the diode: they help the line back up between bits, so the
radio reads 115200 baud cleanly whatever its own pull-up is. The diode blocks
the other way: a Pico that is off can't drag the line down through its dead
3.3 V supply (that would look like PTT held).

## 4. First use

1. Radio on, KISS on USB off, **low power** set on the APRS page if you test
   beacons.
2. Power the Pico, then plug the K1 plug into the radio.
3. Watch the radio's TX LED for a minute: it must stay off. If it lights,
   unplug at once and check the wiring (most likely the transistor's legs).
4. Tools > Weather should show the DROP's reading.

## Notes

- **DROP battery:** a reading every 15 s over a held connection costs the
  DROP's battery more than its own logging. Set `READ_EVERY_S` higher for a
  long day; the radio uses a reading for up to 10 minutes.
- **Two DROPs nearby:** put yours in `TARGET_ADDR` in `kestrel_bridge.py`.
- **Never write to the DROP:** `85920200`, `2A24` and `12630101`-`12630104`
  are its command and settings channels. The bridge only reads.
- **The format:** a standard NMEA 0183 MDA sentence, so another weather
  instrument (or a different bridge) can feed the radio the same way.
