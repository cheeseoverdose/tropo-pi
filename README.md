# Kerchunk

The companion software for a Baofeng DM-32UV running
[Tramper Nav Basic](https://github.com/cheeseoverdose/tramper-nav-basic): a
Raspberry Pi beside the radio, run from your phone over the Pi's own Wi-Fi.

A kerchunk is the sound of keying up a repeater just to hear it answer. Until
December 2026 this was Tramper Pi. The old links still lead here, and nothing
on the Pi itself is renamed (`tramper.local`, the TramperPi Wi-Fi, the
`tramper-*` services and `tramper-usb` are as they were). To update a Pi set
up before the change, use the two lines under
[Install on the Pi from here](#install-on-the-pi-from-here) as they are now:
the old pair would run last time's copy, in `tramper-pi-main`, again.

> **Disclaimer:** provided as is, without warranty, and used entirely at your
> own risk: the authors take no responsibility for how it's used. Use it only
> where, and in the way, it is legal in your country or jurisdiction and under
> your licence. See [DISCLAIMER.md](DISCLAIMER.md).

The code is MIT licensed ([LICENSE](LICENSE)). The map data in `pi/maps` keeps
its own licences (CC BY 4.0 and public domain: [pi/maps/README.md](pi/maps/README.md)).

- **SSTV both ways**: send a photo or a test pattern from your phone (the radio
  keys and sends it itself through the programming cable, or through a sound
  card and the APRS-K1 cable), and keep every picture the radio hears or
  sends, decoded in colour. Through the sound card it works with other radios
  with the 2-pin jack too (a KG-UV8D, a UV-5R), keyed by their VOX; FM voice
  memos as well. What only the DM-32UV can do greys while it isn't plugged in.
- **The radio's GPS copy**: its tracks, waypoints and courses, copied to the
  Pi whenever the programming cable is in, as GPX files and each day on the
  radio's own topographic map (contours, DOC tracks and huts), offline. A day
  deleted there goes from the radio's track log too.
- **Kestrel DROP weather** into the radio (ballistics, Home, APRS beacons).
- **The ballistic calculator on the phone**: the radio's calculator, its
  settings and saved profiles, in step with the radio on the cable; with the
  radio away, the Pi runs the radio's own calculator on a copy and sends your
  changes when it's back. See [pi/README.md](pi/README.md#ballistics).
- **The Sight**: your phone's camera with a reticle, aimed at a target, sends
  the angle up or down to it and its bearing to the radio's ballistic
  calculator (a rangefinder's angle instead, once one is connected).
- **A Bluetooth rangefinder** (Element Optics HELIX 1500): each ranging's
  distance and angle straight into the radio's calculator.
- **A radar chronograph** (FX Pocket Chronograph Pro, D1, V2) heard over
  Bluetooth: the string's shots, average, SD and spread on the phone, and its
  average into the radio's Velocity with one tap.
- **APRS on the map**: the stations the radio hears (positions, Mic-E,
  objects, weather stations, digipeaters, iGates) on the radio's own map with
  their trails, distance and bearing, and the APRS messenger beside them.
- **Packet radio and APRS messages**: text messages with delivery receipts,
  a terminal for BBSs and nodes, your own mailbox, the channel's chat, the
  stations heard, and the radio as a KISS TNC for apps on the Wi-Fi.
- **Voice memos**: a recording from your phone sent over the radio, as packet
  data for another Kerchunk or on FM for anyone, with your callsign in
  Morse after it. The data format is published in
  [pi/README.md](pi/README.md#voice-memos).
- **Email by radio**: write and read email in the field, photos and small
  files included, through a second Kerchunk at home that fetches and sends it
  with Gmail, and a third as a relay between them where they can't hear each
  other (off unless you set one up). Each check-in stays under 2.5 minutes on
  the air each way; the format is published in [pi/README.md](pi/README.md#mail).
- **DMR data**: messages, photos and small files between your two Kerchunks
  as DMR packet data through the radios, each piece acknowledged by the
  other radio and sent again if it wasn't; nothing stays on the air more than
  2.5 minutes, and the format is published in
  [pi/README.md](pi/README.md#dmr-data).
- **The radio itself**: NZART's repeater maps and 2 m / 70 cm band plan kept
  for the field; each new firmware build fetched from GitHub and installed
  from your phone; the codeplug backed up by itself and edited on the phone.
- **The phone panel** (`pi/panel.html`, served by `pi/tramper_pi.py`): a web
  app that pops up when your phone joins the Pi's Wi-Fi.

| Folder | What it is |
| --- | --- |
| `pi/` | **The Raspberry Pi kit**: the panel, the cable owner (weather, GPS copy, SSTV and packet radio through the radio), the colour SSTV receiver, the installer. Start with [pi/README.md](pi/README.md) |
| `tests/` | The Pi kit's tests: `python3 -m unittest discover -s tests` |
| the files at the top | The Kestrel DROP bridge on a Pi Pico W instead of a Pi, and PC test tools (below) |

## Install on the Pi from here

With the Pi on your router by Ethernet (step 2 of [pi/README.md](pi/README.md)):

```
curl -L https://github.com/cheeseoverdose/kerchunk/archive/refs/heads/main.tar.gz | tar xz
sudo sh kerchunk-main/pi/install.sh
```

Run the same two lines again to update it, or tap **Update the Pi** in the
panel (More > The Pi > Updates).

On a desktop Pi 5 in the shack instead (it keeps its desktop, gets Raspberry Pi
Connect and the station's programs, and leaves the other radios on USB alone),
add `--desktop`: see
[pi/README.md: The shack Pi](pi/README.md#the-shack-pi-a-pi-5-with-its-desktop).

The radio needs Tramper Nav Basic: the `tramper-nav` branch's build has the
weather, the GPS copy, SSTV, packet radio and voice memos on FM through the
programming cable.
Each build is a release on GitHub, and the Pi fetches the newest by itself
(More > Firmware on the Pi's page installs it).

---

# Kestrel DROP D3 to the DM-32UV

A Raspberry Pi Pico W reads your Kestrel DROP D3 over Bluetooth and passes the
temperature, humidity and pressure to the radio through its programming jack.
The radio needs the Tramper Nav Basic firmware with the weather input
(`CONFIG_WEATHER`, on for the DM-32UV). The radio then uses it in:

- **Ballistics > Weather**: *Weather from* Sensor (the default) uses the
  DROP's reading in place of what you typed. The row under it shows the
  reading, e.g. `22.6° 59% 1012hPa`, or `No reading`.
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
3. Open Ballistics > Weather. Within 10 seconds the row under *Weather from*
   should read `22.6° 59% 1012hPa`. Try other values:
   `--temp -3.5 --rh 90 --press 985`.

`--press` is **station pressure**: what a barometer reads where you are, not
the sea-level figure from a forecast. That's what the DROP measures and what
the calculator needs.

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
4. Ballistics > Weather should show the DROP's reading.

## Notes

- **DROP battery:** a reading every 15 s over a held connection costs the
  DROP's battery more than its own logging. Set `READ_EVERY_S` higher for a
  long day; the radio uses a reading for up to 10 minutes.
- **Two DROPs nearby:** put yours in `TARGET_ADDR` in `kestrel_bridge.py`.
- **Never write to the DROP:** `85920200`, `2A24` and `12630101`-`12630104`
  are its command and settings channels. The bridge only reads.
- **The format:** a standard NMEA 0183 MDA sentence, so another weather
  instrument (or a different bridge) can feed the radio the same way.
