# Kerchunk on a Raspberry Pi: the radio's companion, run from your phone

> Provided as is and used at your own risk; use it only where, and in the way,
> it is legal for you and your licence: see [DISCLAIMER.md](../DISCLAIMER.md).

Your Pi 2 sits beside the DM-32UV and makes its own Wi-Fi, so your iPhone joins
it directly (no router) and runs everything from Safari (or a desktop Pi 5 in
the shack does it all beside your station's other programs: see
[The shack Pi](#the-shack-pi-a-pi-5-with-its-desktop)):

- **Send:** take or pick a photo, see it as an SSTV picture with your callsign
  (and the DROP's weather) on it, and send it into the radio.
- **Received:** every SSTV picture the radio hears, decoded in colour on the
  Pi (Robot 36 and 72, Martin 1 and 2, Scottie 1, 2 and DX, PD 50, 90, 120 and
  180), shown live while it comes in. Save any of them to Photos, or send one on.
- **GPS:** the radio's track, waypoints and courses, copied to the Pi by
  itself each time the programming cable goes in (only what's new after the
  first time). Each day's walk on the radio's own topographic map of the
  North Island (contour lines, DOC tracks and huts, peaks, rivers, towns),
  with its height profile, and GPX files for any maps app. Days you delete
  go from the Pi and from the radio's own track log. The radio's GPS also
  sets the Pi's clock.
- **Weather:** the Kestrel DROP read over Bluetooth and sent to the radio
  through an ordinary, **uncut** programming cable.
- **Ballistics:** the Sight, your phone's camera with a reticle: aim at the
  target and send the angle up or down to it and its bearing to the radio's
  ballistic calculator. Its settings on your phone, in step with the radio; a
  radar chronograph's string and its average into the radio's Velocity. With
  the Kestrel DROP's weather, under one menu.
- **APRS:** the stations around you on the map (cars, walkers, digipeaters,
  iGates, weather stations, repeaters), each with its symbol, trail, distance
  and bearing, comment and weather, and the APRS messenger beside them.
- **Packet:** APRS text messages with other stations, and packet radio
  through the radio: a terminal for BBSs, nodes and other stations, your own
  mailbox others connect to, the channel's chat, the stations heard. The
  radio can also be a KISS TNC for APRS apps on the Pi's Wi-Fi.
- **Voice:** a recording from your phone sent over the radio: as packet data
  for another Kerchunk (which plays it back), or on FM for anyone listening,
  with your callsign in Morse after it.
- **Mail:** email by radio from the field, photos and small files included,
  through a second Kerchunk at home that fetches and sends it with Gmail,
  and if they can't hear each other, a third one between them as a relay.
  By packet on FM, or over DMR data.
- **DMR data:** messages, photos and small files between your two Kerchunks
  as DMR's own packet data. The other radio acknowledges every piece
  (what it missed goes again), and its Pi answers once it has the whole
  thing.
- **Radio:** NZART's repeater maps and its 2 m / 70 cm band plan, kept on the
  Pi for the field. The radio's firmware: each new Tramper Nav Basic build
  fetched from GitHub by itself, installed from your phone over the
  programming cable. Its codeplug: backed up by itself, written back, and
  edited on your phone in the Pi's own codeplug editor (or RadioFoundry's).
- **Pi:** clock, temperature, storage, restart and shut down.

The page has five tabs: **Summary** (the radio, the GPS, the weather and packet
at a glance, what's new, and **Check in now** for mail), **Messages** (APRS,
mail and voice memos), **Pictures** (sent and heard, and **Send a picture**), **GPS** and
**More** (repeater maps, band plans, APRS, packet radio, DMR data, ballistics
with the weather station, firmware, codeplug backups, your settings and the Pi).
A page under More or Pictures has a back button at the top.

On an iPad in landscape, the same page turns into a sidebar with the tabs, and
a list beside what it opens: conversations beside the one you read, More's
list beside its page. The screen's width decides (1,000 points and wider), so
there is nothing to set and turning the iPad switches it.

On a PC (a mouse, and a browser window 1,200 pixels wide or more) it turns
into a layout for that: every page in the sidebar, under More's headings;
controls sized for a mouse; the maps and the packet terminal as tall as the
window, the GPS page's map beside the days; the Summary as tiles; pages of
settings in columns side by side. Esc closes a picture or a map shown full
screen, or goes back. It picks itself too; **The Pi > This screen** can pick
Touch or PC instead, for that device only.

```
DROP ))) USB Bluetooth adapter --+
iPhone ))) USB Wi-Fi adapter ----+-- Pi 2 --- USB programming cable ---> radio's K1 jack: weather, GPS copy
                                 +---------- USB sound card + APRS-K1 cable ---> radio's K1 jack: SSTV out and in
```

The radio has one K1 jack. With Tramper Nav Basic's SSTV on the radio, the
**programming cable does everything**: weather, the GPS copy, and SSTV both
ways (the radio sends the picture itself and forwards what it hears; see
below). The APRS-K1 cable and the sound card are still there for SSTV through
the radio's microphone and speaker. Leave both plugged into the Pi and swap the
plug at the radio; the Pi notices which one is in.

## What you need

| Part | Notes |
|---|---|
| USB Wi-Fi adapter that can be an **access point** | Only on a Pi 2: a Pi 3 or newer has Wi-Fi and Bluetooth built in and needs neither adapter. One with a Ralink **RT5370** or **RT5372** chip works out of the box (about NZ$10–15). Check any other with `iw list`: under "Supported interface modes" it must list `AP` |
| USB sound card with a 4-pole headset jack | For SSTV. The APRS-K1's plug is a phone-style 4-pole one. A card with separate mic and headphone jacks needs a headset splitter |
| Your BTECH APRS-K1 cable | Sound card to the radio for SSTV |
| Your programming cable | Pi to the radio for the weather and the GPS copy |
| 5 V 2.5 A micro-USB supply | Four USB devices on a Pi 2 need a good one |

The GPS copy needs the radio's firmware with the copy command (Tramper Nav
Basic with "NAV" in its debug link: the build after the weather update).
Deleting days from the radio's own track needs a build that can (`NAV_FORGET`
in its features): the GPS tab says when the radio's can't yet.
Packet radio and the Packet tab's messages need the build with packet radio
(the one after the start-up update).

## 1. The SD card

1. In Raspberry Pi Imager pick your Pi (**Raspberry Pi 2** or **3**), then
   **Raspberry Pi OS Lite (32-bit)**.
2. In its settings: a user and password, **Enable SSH**, and your time zone.
3. Leave the card in the computer for step 2.

## 2. Install

The Pi has no screen, so this is the one time it needs a computer, or
**Termius** on your iPhone (a free SSH app).

1. With the card still in the computer, copy this whole `pi` folder onto the
   card's **bootfs** drive (the one that opens on Windows or a Mac). Or skip
   this and download it from GitHub in step 4.
2. Put the card in the Pi, plug in the Bluetooth and Wi-Fi adapters and an
   Ethernet cable to your router, and power it up. Give it two minutes.
3. Connect to it: `ssh user@raspberrypi.local` from a computer, or a new host
   `raspberrypi.local` in Termius, with the user and password from step 1.
4. Run:

```
sudo sh /boot/firmware/pi/install.sh
```

Or straight from GitHub (the Pi needs the Ethernet cable for this):

```
curl -L https://github.com/cheeseoverdose/kerchunk/archive/refs/heads/main.tar.gz | tar xz
sudo sh kerchunk-main/pi/install.sh
```

The first time, it asks for a password for the Pi's Wi-Fi (8 or more
characters); an update keeps the Wi-Fi's name and password. It installs
everything, and starts the bridge, the SSTV receiver, the hotspot and the
panel. While it still has the internet it then fetches the newest firmware
build and NZART's maps in the background (a few minutes). It also renames the Pi **tramper**: from now on it is `tramper.local`
(in Termius too: change the host from `raspberrypi.local`). Run it again any
time to update them: copy the new `pi` folder over the old one first
(`scp -r pi user@tramper.local:` puts it in your home folder; then
`sudo sh pi/install.sh`), or run the two GitHub lines again (as they are
above: the pair from when this was Tramper Pi would run last time's copy, in
`tramper-pi-main`, again). Add
`--wifi-password 'newpassword'` to change the Wi-Fi's password.

## 3. Your phone

1. Settings > Wi-Fi > **TramperPi**, with the password you chose. The panel
   **pops up by itself** (the Pi is a captive portal, like a hotel's Wi-Fi
   sign-in page).
2. When you're done with it, tap **Cancel**, then **Use Without Internet**: the
   phone stays on the Pi's Wi-Fi and keeps using its mobile data for the
   internet. (At home, with the Pi on Ethernet, it says **Done** instead, and
   the phone gets the internet through the Pi.)
3. Any time after that, in Safari: **tramper.local** (or http://10.42.0.1).
   Share > **Add to Home Screen** there gives it an icon that opens full screen.
   The pop-up window can't download files and may not let you pick photos:
   use Safari for those.
4. More > **Callsign and pictures**: your callsign.

At home with Ethernet plugged in, the phone gets the internet through the Pi
too, and the panel is also at tramper.local on your home Wi-Fi.

If the phone sees **TramperPi** but can't join, run the install again (step 2,
the two GitHub lines, with the Ethernet cable in), then on the phone tap the
(i) beside TramperPi, **Forget This Network**, and join it again.

**Another name for the Wi-Fi:** More > The Pi > **Wi-Fi**: type the new name
and **Rename**. The Pi's Wi-Fi starts again under it within a few seconds, so
the phone drops off: join the new name (the password stays the same), then open
tramper.local again. An update keeps the new name. On a card made read-only
(`--readonly`) it lasts only until the Pi restarts: the page says so.

**Updates from the phone:** More > The Pi > **Updates** shows the version
installed and the newest on GitHub, and **Update the Pi** does what the two
GitHub lines do, with the Pi on the internet by its Ethernet cable. It takes a
few minutes, mostly the system's packages. The panel goes away while it
restarts and the page comes back by itself; the Pi's Wi-Fi may restart too, so
join it again if the phone drops off. It keeps the Wi-Fi's name and password
and everything kept on the Pi, and the shack Pi updates as itself (its name,
`--desktop`). A card made read-only (`--readonly`) isn't updated from the
panel: what it installed would be gone at the next restart. After an install
by hand the version shows as not known until the panel's first update. What
the install said: `/var/lib/tramper-pi/update/log.txt` (the panel shows its end
when it fails), and `journalctl -u tramper-update`.

## The shack Pi: a Pi 5 with its desktop

The same programs can run on a desktop Pi in the shack, beside the station's
other software (wfview, WSJT-X and the rest), with Raspberry Pi Connect so you
can use its desktop from a PC, iPad or iPhone and never plug in a monitor. A
Pi 5 (or a Pi 4) with 8 GB or more, on a 64 GB or bigger card.

1. **The card.** In Raspberry Pi Imager: **Raspberry Pi 5**, then **Raspberry
   Pi OS (64-bit)**, the one with the desktop. In its settings: a name of its
   own (**shack**, say, not tramper: that's the kit's), a user and password,
   your Wi-Fi if it won't be on Ethernet, **Enable SSH**, and your time zone.
2. **Install.** Start it, connect (`ssh user@shack.local`, or a terminal on
   its desktop), and run:

```
curl -L https://github.com/cheeseoverdose/kerchunk/archive/refs/heads/main.tar.gz | tar xz
sudo sh kerchunk-main/pi/install.sh --desktop
```

3. **Pi Connect.** The installer turns it on; link it to your account once:
   `rpi-connect signin` (no sudo), open the link it shows on your phone, and
   sign in with a Raspberry Pi ID (free). From then on, at
   connect.raspberrypi.com: **Devices**, your Pi, **Connect via**, **Screen
   sharing**, in Safari on the iPad or iPhone or a browser on the PC. **Remote
   shell** is there too. With no monitor the Pi makes up a screen, sized to
   your browser's window.
4. **Restart once:** `sudo reboot`. The desktop then starts signed in by
   itself at every boot, which screen sharing needs.
5. **The DM-32UV's cable and sound card.** The kit takes the first USB serial
   port and the first USB sound card it finds. Here an IC-7300 or IC-9700 brings
   one of each too, and the bridge on an Icom's port would keep wfview off it,
   or the SSTV receiver on its sound card leave WSJT-X deaf. So the shack Pi
   takes none until you say which: plug in the programming cable and the SSTV
   sound card, run `sudo tramper-usb`, and when it asks, unplug each and plug
   it back in. `tramper-usb show` lists what it chose and what's plugged in;
   `sudo tramper-usb cable --add` adds another radio's cable.

Run the same two lines (with `--desktop`) again to update; what you chose with
tramper-usb stays. Where it differs from the kit:

- **The desktop stays** and nothing is trimmed: printing and the automatic
  updates stay. Only ModemManager goes, since it tries every new serial port
  (the radios' cables, a NanoVNA) as a modem.
- **Its own name:** the panel is at http://shack.local (whatever you called
  it), so the shack Pi and the kit never clash at home.
- **The hotspot:** with your home Wi-Fi set up on the Pi, the hotspot never
  starts by itself, since it would take the Pi's Wi-Fi off your home network
  and Pi Connect with it. Start it when you want it: `sudo nmcli connection up
  tramper-hotspot` (`down` to stop it). On Ethernet with no Wi-Fi set up, it
  starts at boot as on the kit. A USB Wi-Fi adapter for the hotspot gives you
  both at once.
- **Never `--readonly`:** the installer refuses it, since a desktop would lose
  everything at each restart (and the mail's home station has to keep its mail).
- **The station's programs:** wfview (the Icoms' front panel and waterfall,
  and its server for the 7300 on your network), Hamlib's rigctld, WSJT-X,
  fldigi and flrig, Gpredict (the IC-9700's satellites), NanoVNA-Saver and
  dfu-util, Thonny for the Pico W's bridge, and OrcaSlicer from Flathub (with
  the KE's profiles; a big first download). Any that didn't install are listed
  at the end: run the installer again later.
- **Sound:** the Icoms' sound cards are called USB Audio CODEC. Keep the
  desktop's own output (the speaker in the menu bar) off them, so a web page
  or an alert can't end up in a radio.

For a connection that never leaves your home network, VNC works as well:
`sudo raspi-config` > **Interface Options** > **VNC**, then a VNC viewer on the
PC (TigerVNC or RealVNC Viewer) or RealVNC Viewer on the iPad or iPhone.

### NanoVNA firmware from the Pi

`nanovna-flash` does on the shack Pi what the Windows flasher does:

1. Put the NanoVNA in DFU mode: switched off, hold the jog switch in and
   switch it on (the screen stays blank), then plug it into the Pi.
2. `nanovna-flash FIRMWARE.bin`: it saves what's on the NanoVNA first
   (nanovna-backup-date-time.bin, in the folder you're in), flashes the new
   one, then reads it back and checks it byte for byte.
3. Switch the NanoVNA off and on to start it.

`nanovna-flash --restore nanovna-backup-....bin` puts a saved one back, and
`nanovna-flash --backup` only saves. Use the .bin rather than the .dfu: only a
.bin can be read back and checked. The calibration slots are left as they were.

## Sending a picture

**Through the programming cable (the easy way):** on the radio, pick the FM
channel to send on and open **Tools > SSTV**. In Pictures > **Send a picture**, pick a photo or
a test pattern and a mode, then **Send picture**. The radio keys and sends it
by itself (no PTT to hold), and its screen shows **TX** and the picture going
out. If someone is talking on the channel it waits for it to clear. **Send
through** (More > Callsign and pictures) is **Auto** by default: the radio when its SSTV
screen is open with the programming cable in, the sound card otherwise. The
level is the radio's APRS level. The radio's own test patterns (press **#** on
its SSTV screen) work without the Pi at all.

**Through the sound card and the APRS-K1 cable:**

1. Radio: the FM channel to send on, the APRS-K1 cable in the K1 jack.
2. Pictures > **Send a picture**: **Add a photo**, pick the mode (Robot 36 is quickest), check
   the preview.
3. **Send picture**. When the countdown says **HOLD PTT**, press and hold the
   radio's PTT until it reaches 0. The DM-32UV's VOX can't be relied on, so PTT
   is by hand.
4. First time: set the audio level with a friend listening (More > Sound card,
   Send a test tone, holding PTT). Start at 40%.

**Any radio with the 2-pin Kenwood jack** (a KG-UV8D, a UV-5R) works this way
too. With **VOX** on in the radio and **The radio keys itself (VOX)** on in
More > Sound card, there's no countdown and no PTT to hold: a second of tone
goes first for VOX to key on, and the radio drops back to receive when the
sound stops.

**Test patterns** (under your photos in Send a picture): colour bars, gray
steps, a grid and a test card, each with your callsign, drawn at the size of
whichever mode you pick. The grid shows a slanted or squashed picture at a
glance; the bars and steps show the colours and the audio level.

Every picture you send is kept on the Pictures tab, marked **SENT**, beside
the ones heard. Pictures go out in Robot 36 (36 s), Scottie 1 (1 min 50 s),
Martin 1 (1 min 54 s) or PD 120 (2 min 7 s): all under 2.5 minutes on the air,
the most the Pi puts out for anything.

Keep the radio's transmit timeout longer than the picture: Robot 36 takes 39 s
with its lead-in, PD 120 a little over 2 minutes (the radio's default, 3
minutes, is fine).

## Receiving pictures

**Through the programming cable:** with **Tools > SSTV** open on the radio,
everything its SSTV screen hears comes to the Pi as the tone the radio measures
(not as sound: that came out grainy) and is decoded here in colour, while the
radio shows it in gray. Pictures the radio sends from its own menu come too,
marked **SENT**. The Pictures tab marks a picture going out **TX** and one
coming in **RX**.

**Through the APRS-K1 cable:** the Pi listens while **Listen for pictures** is
on (Pictures tab): set the radio's volume about halfway and leave it on the
channel. A picture shows up
on the Pictures tab as it comes in, line by line, marked **HEARD**, and stays
on the Pi (the newest 200). Tap one to see it full size, then touch and hold it to save it
to Photos. **Send it on** puts it with your photos, your callsign at the
bottom, to send back or on.

It finds each picture by its VIS header, straightens it by the sync pulses
(a sound card a little fast or slow doesn't slant it) and takes off a tuning
error, so SSB pictures on HF come out too. A picture that fades out partway is
kept as far as it came. While the Pi sends, it doesn't listen to itself.

## The GPS copy

Plug the programming cable into the radio and switch it on: the GPS tab's
**The radio** line says **Copying**, then **Up to date**. The first copy of a
full track log takes a minute or two; after that only the new points cross the
cable, every 10 seconds while it stays in. The radio only reads its memory for
this: nothing on it changes, and it carries on recording.

The tab shows a day at a time: the map, and under it the day's height profile
and numbers. **‹** and **›** step to the day before and the day after (the
arrow keys on a PC). **All days** opens the list: a line for each month, the
one you tap open to its days, and a line for each year before this one, so the
list stays short however many days there are. **The radio** opens to the
radio's position, its trip computer and what the Pi holds.

The Pi keeps a day until you delete it, also after the radio clears its track
or writes over its oldest points, so copy before you clear the radio. The
waypoints the radio no longer has stay on the Pi too. **Save as GPX** or
**Save every day as GPX** gives a GPX file: Safari puts it in Files, and Gaia GPS,
OsmAnd or Topo GPS open it.

### Deleting days

**Delete** under a day deletes that day. For several at once, **All days >
Select**: tick days, or the box on a month or a year for all of its days, then
**Delete**. The Pi asks before it does.

A deleted day goes from the Pi at once, and from the radio's own track log
too: off the radio's map, and not copied again. The Pi asks the radio to
delete it, which takes the radio a few seconds. With the radio away, the Pi
asks the next time it is on the cable, and the tab says how many days still
wait. Waypoints and courses stay. Nothing brings a deleted day back, so save
its GPX first if you might want it.

What goes is what the Pi had copied of the day. If the radio recorded more of
it after its last copy, that part shows as the day again at the next copy.

The radio needs firmware that can delete days. When its firmware can't yet,
the tab says so: update it in **More > Firmware**, and the days that wait go
by themselves at the next copy.

### The map

The GPS tab's map is the radio's own: the same basemap and height map, so it
shows what the radio shows, and it needs no internet. Drag to move it, pinch
or use **+** and **−** to zoom (or the scroll wheel on a laptop), and
double-tap to zoom in. **◎** goes close in to where the radio is (with no
position yet, to the day's walk); **⤢** fills the screen with the map, and
**✕** brings it back.

Contour lines come in as you zoom in: every 200 m, then 100, 50 and 20 m,
with every fifth line darker; the scale in the corner says which. Close in,
near the DOC tracks and huts, they are drawn from a height every 32 m, as close
as the 1:50,000 map's. The DOC tracks are white dashes; huts are orange, peaks
white triangles with their heights. Your walk is pink, the radio's waypoints
yellow and its position blue. Choosing a day in the list shows that day's walk.

The map is an overview, not a topographic map to navigate by: carry the
1:50,000 map and a compass. Tap the credit in its corner for where it comes
from; how to update it with a newer firmware's map is in
[maps/README.md](maps/README.md).

## APRS

More > **APRS**: every APRS station the radio hears, on the map and in a
list, with the APRS messenger on the same page (it's the one under Messages,
brought here).

- **Listen** at the top is packet mode: the radio hands the Pi everything it
  hears on its channel, while its own APRS carries on as before (beacons,
  messages, digipeating). Put the radio on **144.575 MHz**, New Zealand's APRS
  channel (432.575 MHz on 70 cm); the top line says when it's on another
  frequency, and when your own beacon last went out through a digipeater.
- **The map** is the GPS page's (the radio's own map and contour lines), with
  each station's symbol (a car, a walker, a house, a digipeater's star, an
  iGate's diamond), its callsign, a dashed trail of where it has been, and an
  arrow while it moves. The ring says how it was heard: green direct, blue
  through a digipeater, purple from the internet through an iGate. Faded:
  not heard for half an hour. Your radio's position is the blue dot. Tap a
  station for its details.
- **Stations** lists them, the newest first, with distance and bearing from
  your radio, for the last 1, 3, 12 or 24 hours. A station's details: when and
  how it was heard (the digipeaters), its position, speed and heading, height,
  comment and status, weather (temperature, humidity, pressure, wind, rain),
  its power and aerial (PHG), and **Message** to write to it. **Show them
  all** zooms the map to every station; **Clear the list** starts again.
- **Messages** is the APRS messenger (see Packet radio below).
- **Beacon** sends the radio's own APRS beacon now, as its Tools > APRS >
  **Send position now** does: on the radio's APRS frequency whatever channel
  it is on (it tunes there, waits for a clear channel, sends, then goes back
  to your channel exactly as it was), at its APRS power, with its symbol,
  comment and path. Pick the **callsign suffix** (the SSID: -7 handheld, -9
  car and so on) and the **weather in it** first: off, in the beacon (the
  DROP's temperature, humidity and pressure at the start of its comment), or
  as a weather station (also sent as your callsign -13 once you have stood
  still for 3 minutes). The radio keeps both, for its own beacons too. The Pi
  reads the radio's APRS frequency first and sends nothing unless it is New
  Zealand's 144.575 MHz (or 432.575 on 70 cm); **Set the radio to 144.575
  MHz** sets it. It says when the beacon went, and what went. Picking the
  weather from here needs Tramper Nav Basic from 17 December 2026 on.

It reads plain, compressed and Mic-E positions (Kenwood and Yaesu handhelds
and mobiles), objects and items (a repeater, an event), status reports,
weather stations, raw NMEA and what an iGate passes on from the internet. The
Pi keeps each station for 48 hours and its trail for 24.

## Packet radio

More > **Packet radio**, with the programming cable in (APRS messages are
under Messages). The radio is the Pi's
1200 baud modem on the FM channel it is on, and the Pi does the rest. Leave
Tools > APRS > **KISS on USB off** on the radio.

**Messages > APRS** are APRS text messages, through the radio's own APRS: its
callsign and APRS frequency (Tools > APRS), so they work with packet off too.
Tap **New message**, give the callsign with its SSID (ZL2XYZ-9), and send.
Each of yours says how it went: *sending* while the radio tries, *delivered*
when the other station's radio says so, *not delivered* when no answer came
(**Send again** queues it again), or *sent* with **Ask for delivery** off.
**Add my GPS position** puts where you are at the end (then 47 characters, not
67). Messages heard show up here with a badge on Messages until you read them,
and reading them here marks them read on the radio too. The radio keeps its
last 8; the Pi keeps them all. Deleting a conversation here deletes it from
the radio's list too.

**Packet on** (the button at the top, the switch on the Summary, or Listen on
the APRS page; off each time the Pi starts) makes the radio hand every frame it
hears on its channel to the Pi and send the Pi's: on the APRS frequency and on
any other FM channel. The status strip shows **PKT** while it is on, and
**TX PKT** while it sends. Sending needs an FM simplex channel in the amateur
band that the radio may transmit on; the page says when the channel can't.
Packet goes off by itself 30 seconds after the Pi stops asking (the cable
out, the Pi off).

| Page | What it does |
|---|---|
| Terminal | **Connect** to a BBS, a node or another station (ZL2BBS-1, through digipeaters with **via** if it's out of reach). Type and **Send**; Enter alone sends an empty line (*more*, on most BBSs). Not connected, what you type goes to everyone listening (to CQ: unproto), and what others send that way shows up here too. **Save as text** keeps the session |
| Mailbox | Your own little BBS: stations connect to your callsign with SSID 1 (ZL1ABC-1), list what's for them (L), read it (R 3), leave you or someone else a message (S ZL3KEA) and say bye (B). You see every message here, and can leave one for someone to collect |
| Heard | Every station the radio heard on the channel, when, how often and through which digipeaters, and the monitor: each frame as it went by |
| Setup | The terminal's and the mailbox's SSIDs, the mailbox on or off, where unproto lines go and through which digipeaters, an ID beacon (off unless you set one), and KISS over Wi-Fi |

**KISS over Wi-Fi** makes the radio a KISS TNC for apps on a phone or laptop
on the Pi's Wi-Fi (APRSdroid, Xastir, YAAC, PinPoint: KISS over TCP to
tramper.local or 10.42.0.1, port 8001). Packet stays on while an app is
connected. The radio sends only frames from your callsign, whatever an app
asks. Off by default: at home anyone on your network could reach it.

Connected mode is AX.25 2.2's (modulo 8, 128 bytes a frame, two frames out
at a time to fit the radio's queue), so it works with FBB, BPQ and JNOS BBSs
and nodes, and with other Kerchunks.

## Voice memos

Messages > **Voice**, with the programming cable in. Record in **Voice Memos** on
the phone, then on the recording tap **⋯ > Save to Files** and pick it in
**Add a recording** (or pick **Take Video** there: the Pi keeps only the
sound). The Pi trims the silence, evens out the level and keeps up to 60 s.
**Say your callsign in it.** Tap a recording to hear it, then send it one of
two ways:

- **As data** (for a Kerchunk): the recording in Codec2 (**Clear**, 1300
  bit/s, or **Short**, 700 bit/s), sent in packet frames through the radio's
  modem, to a callsign or (left empty) to anyone. Packet goes on for it, and off
  again after (unless you had it on). A 10 s
  memo takes about 30 s on the air in Clear, 20 s in Short. Another Kerchunk
  with packet on puts it back together and plays it under Messages > Voice,
  with a badge until you've heard it. When the memo was for that station, it asks once
  or twice for any pieces it missed; anyone else plays silence in their place.
- **On FM** (for anyone): the radio plays it on the FM channel it is on, at
  that channel's power, then sends your callsign in Morse. No PTT to hold:
  pick the channel first. The page says whether the radio's channel will take
  it (FM, in an amateur band, one it may transmit on, its time-out long
  enough). It waits up to 30 s for a busy channel to clear. **PTT on the
  radio** or **Stop the memo on FM** stops it. Needs Tramper Nav Basic with
  voice memos (More > Firmware updates it).
- **On FM through the sound card**: with no DM-32UV on the programming cable
  (or **Send through** set to the sound card), the sound card plays it into
  the radio on the APRS-K1 cable, any radio with the 2-pin jack (a KG-UV8D, a
  UV-5R), then your callsign in Morse from the Pi (put it in under Callsign
  and pictures). With **VOX** (More > Sound card) the radio keys itself, a
  half-second tone first for VOX to key on; without it, hold PTT when the
  countdown says. Pick a channel you may talk on: through the sound card the
  Pi can't see the radio's channel or tell whether it's busy.

Nothing goes on the air for more than 2.5 minutes: a 60 s memo is about 90 s
as Clear data, 50 s as Short and 65 s on FM, and pieces asked for again stop at
2.5 minutes. The radio refuses an FM memo over 2 minutes itself.

### The law (New Zealand)

The General User Radio Licence for Amateur Radio Operators (Notice 2025,
section 6) is what applies. How the memos stay inside it:

| Condition | How |
|---|---|
| 2: your callsign at least every 15 minutes | Say it in the memo. Every data frame carries it as the sender (the radio refuses any other), and an FM memo ends with it in Morse |
| 3: amateur purposes, nothing for money | Your own messages, nothing commercial |
| 4: nothing encoded to hide its meaning | Codec2 is open and published; nothing is encrypted; every memo starts with a plain-text line naming the format and this page, and the format is below |
| 7: no beacons, repeaters or fixed links | You send each memo; nothing is relayed or repeated. A receiving Pi only asks for missing pieces of a memo sent to it |

Use a band-plan data frequency for data memos, not the APRS one (144.575).

### The data format

Version 1, for anyone who wants to decode the memos. Each memo is AX.25 UI
frames (PID F0) from the sender to the station it is for, or to `VMEMO` for
anyone. The information field starts with `VMEM`, then (big endian) the
version (1), the kind (`H` header, `D` data, `E` end, `R` ask again), the memo
number (16 bits), the mode (0: Codec2 1300, 1: Codec2 700C) and the number of
chunks (16 bits). Then:

| Kind | What follows |
|---|---|
| H | the Codec2 bytes in all (32 bits), the length in ms (32 bits), a plain-text note: who, how long, the mode, and this page |
| D | the chunk's number (16 bits), then its Codec2 frames: 32 frames (1.28 s) of 7 bytes in 1300, 56 frames (2.24 s) of 4 bytes in 700C |
| E | the CRC-32 of all the chunks' bytes in order |
| R | sent by the station the memo was for, to its sender: a count (8 bits), then the missing chunks' numbers (16 bits each) |

The Codec2 frames are the codec's own (`c2enc` from codec2 1.2 makes them),
with nothing around them. A missing chunk plays as silence.

## Mail

Email over the radio, between two Kerchunks, each with its DM-32UV: one goes
tramping with you (the **field station**), the other stays at home on the
internet (the **home station**). In the field, Messages > **Mail** has your
inbox and outbox, and **Check in now** (there or on the Summary) has the radio
call home on the mail channel: what you wrote goes home and out through Gmail,
and what came for you comes back. At home the Pi reads the radio's Gmail every
few minutes and keeps what's for you until you check in.

### Setting it up

At home, with the Pi on the internet by Ethernet:

1. Make a Gmail address just for the radio (yourcall.radio@gmail.com, say).
   Turn on 2-Step Verification for it, then make an app password
   (Google Account > Security > App passwords) called Kerchunk.
2. More > Mail: **At home**. Put in the Gmail address, the app password and
   your name, then **Check the mailbox**. The password stays on this Pi
   (`secret.json` beside the mail, readable by root alone) and nowhere else.
3. Under **On the air**: your field station's callsign with its SSID
   (ZL1ABC-7 when left empty), this station's SSID (10) and the mail channel
   (144.650 MHz). Put the home radio on that channel, an FM simplex channel in
   the 2 m band it may transmit on, and leave it there: it listens with packet
   on, and answers only your field station.
4. **Approved senders**: the people whose mail may go on the air. Anyone you
   write to from the field joins the list by itself.

Don't make the home Pi's SD card read-only (`--readonly`): its mail would go
at each restart.

In the field: More > Mail, **In the field**, with your home station's callsign
and SSID (ZL1ABC-10), this station's SSID (7) and the mail channel. To check
in, put the radio on the mail channel with the programming cable in.

### Writing, and what comes

**Write**: to anyone (commas between addresses), a subject and up to 1,500
characters. **Add photo**: the Pi shrinks it to WebP, **Smaller**, **Medium**
or **Larger**, each with its time on the air. **Add file**: any file of up to
5 KB once packed. The meter shows the email's time on the air, 60 s at most.
**Send at next check-in** puts it in the outbox. Leave **Add them to approved**
ticked so their replies come.

What comes from home: the text (the web version turned into text when that's
all there is), without quoted earlier emails, signatures and footers, 1,500
characters at a time (**Get the rest next check-in** for the rest); photos
shrunk to fit the email's minute; other files up to 5 KB. The inbox also lists
what still waits at home: tap one to have it come first next time.

What stays at home and never goes on the air: mail from anyone not approved;
mail Gmail couldn't confirm came from its sender; newsletters and automatic
mail; anything that looks like a sign-in code, a password reset or a bank
notice; encrypted mail. The home Pi's Mail page lists it, and approving a
sender there lets their held mail through.

### A check-in

Each station is on the air 2.5 minutes at most in a check-in. The field
station calls with a list of what it sends, the home station answers with its
list, then they take turns of 20 s or less: pieces of the emails, then a report
of what came, so lost pieces go again. A minute on the air carries about
6.5 KB, so a check-in takes a few ordinary emails each way; what didn't fit
waits for the next one. **Stop the check-in** stops it at any time. When the
home station doesn't answer, the field station calls three more times, then
gives up.

### Through a relay

Where the field and home stations can't hear each other, a third Kerchunk
with its DM-32UV, on a hill between them, can pass the check-in on. On that
Pi: More > Mail, **Relay**, with your field and home stations' callsigns, its
own SSID (2) and the mail channel; leave its radio on that channel. All three
use your callsign, each with its own SSID: the relay's radio sends only frames
of its own callsign.

The relay transmits only inside a check-in your field station starts, and only
to pass on your field and home stations' mail frames: it waits for a turn to
end, then sends it on unchanged, with its callsign marked in the frames' path
(`ZL1ABC-7>ZL1ABC-10,ZL1ABC-2*`). Every frame then goes on the air twice, so
each end has half the 2.5 minutes (1 min 13 s) and the relay, which sends both,
stays within them too.

In the field, More > Mail, **Through a relay**:

- **Off** (the default): straight to the home station.
- **Auto**: the way that worked last time, at first directly. When the home
  station doesn't answer two calls, the check-in goes the other way. Through
  the relay, the field and home stations also hear the copies on their way to
  it when they're in range of each other; when each heard the other, the next
  check-in goes directly again, with the full 2.5 minutes.
- **Always**: every check-in through the relay.

The field and home stations act only on the relay's copies, so being in range
of each other as well does no harm: it just takes longer. The Mail page says
which way each check-in went; the relay's Mail page shows what it passed on.

### Over DMR data

A check-in can go over DMR data instead of FM packet: More > Mail, **Check-ins
go by**, **DMR data**, on the field station and on the home station both. The
check-in is the same one, turn by turn, with the same 2.5 minutes each. Its
frames travel as DMR datagrams to your other station's radio, so:

- Both radios are on the same DMR simplex channel in an amateur band, with
  privacy off, instead of on the FM mail channel. A radio listens on one
  channel at a time: the two stations use the same way, FM or DMR.
- Each Pi knows the other station's radio: its DMR ID, in the same card (it
  is the DMR data page's **Its radio's DMR ID**). The home station answers
  only that radio, under your callsign.
- The home station keeps its radio in data mode to answer, whether DMR data
  is on for you there or not (the DMR data page says **On for mail**). The
  field station's radio is in data mode for the check-in alone.
- Not through a relay: the relay passes packets on, on FM.
- While a check-in runs, DMR data's own messages and files wait.

A frame goes once, unacknowledged by the radios, as on FM: the check-in's own
reports say what didn't come, and it goes again. A piece of an email is 1.7 s
on the air this way against 2.1 s as a packet, so the same 2.5 minutes carry
about a fifth more. It hasn't been on the air yet; FM packet is the proven
way, and the one mail uses unless you change it.

### The law (New Zealand)

The General User Radio Licence for Amateur Radio Operators (Notice 2025,
section 6) is what applies. How mail stays inside it:

| Condition | How |
|---|---|
| 2: your callsign at least every 15 minutes | Every frame carries your callsign as its sender (the radio refuses any other); the first frames of a check-in and of its answer say in plain text what they are, from whom, and where this page is |
| 3: amateur purposes, nothing for money | Your own personal email only: nothing for business, no selling |
| 4: nothing encoded to hide its meaning | The packing (deflate, WebP) is published and described below; nothing is encrypted, and encrypted emails never go on the air |
| 7: no beacons, repeaters or fixed links | The home station transmits only to answer a check-in you start from the field, on the mail channel, and stops when it ends: your own station under your remote control. The relay, if you use one, transmits only to pass on your own field and home stations' frames inside a check-in you start, and stops when it ends. Neither passes on anyone else's traffic, and neither transmits on its own |

Mail goes on the air in the open: anyone listening can read it. Tell the
people who write to you, and use the band plan's packet channel (144.650, the
default) or another simplex data frequency it allows, not the APRS one
(144.575).

### The mail format

Version 1, for anyone who wants to read the mail. An email is one block of
bytes (`mail_format.py`): `M1`, a 16-bit length, then that many bytes of raw
DEFLATE (with `DICT` in `mail_format.py` as its preset dictionary) of the
header lines (`From:`, `To:`, `Subject:`, `Date:` in Unix seconds, `More:`
the characters still at home, `Approve: 1`, `Note:` an attachment that didn't
come), an empty line and the text; then the number of attachments (8 bits)
and each one: its kind (`P` a WebP photo, `F` a file, raw DEFLATE), its
name's length (8 bits) and name, its length (16 bits) and bytes. Numbers are
big endian.

A check-in (`mail_link.py`) is AX.25 UI frames (PID F0) between the two
stations only, directly or through your relay: then the relay is the frames'
one digipeater, and it sends each on unchanged but for its has-been-repeated
bit, once the sender's turn is over. The information field starts with
`MAIL`, then the version (1), the kind, the check-in's number (16 bits), the
turn (8 bits) and how many more frames of this turn follow (8 bits). Then:

| Kind | What follows |
|---|---|
| H | field station: a part's number and the number of parts (8 bits each), then that part of: a line of plain text, a zero byte and raw DEFLATE of JSON `{"out": [[number, bytes, crc32], ...], "want": [numbers], "rest": [numbers], "got": [[number, crc32], ...], "budget": seconds}` |
| L | home station: in parts as H, of JSON `{"send": [[number, bytes, crc32, from, subject], ...], "have": [numbers], "wait": [[number, from, subject, bytes, seconds, flags], ...], "held": count, "results": [[number, "mailed" or "failed", why], ...], "budget": seconds}`, and through a relay `"direct": true` when the home heard the field's hello directly as well |
| P | an email's number and the piece's (16 bits each), then up to 232 bytes of the email |
| O | the end of a turn: flags (8 bits: 1 nothing more to send, 2 no time left for pieces, 4 the last frame), then a report on the other side's emails: a count (8 bits), and for each its number (16 bits), its state (8 bits: 0 all here and its CRC-32 good, 1 these pieces missing, 2 nothing yet) and the count and numbers (16 bits each) of the missing pieces |
| B | field station, the end: raw DEFLATE of JSON `{"got": [numbers]}` |

## DMR data

Messages, photos and small files between your two Kerchunks, each with its
DM-32UV, as DMR's own packet data instead of 1200 baud packet on FM. The
other radio acknowledges every piece (and what it missed goes again), then
its Pi answers once it has the whole message or file. More > **DMR data**,
with the programming cable in.

It hasn't been on the air yet: it is tested against a stand-in for the radio,
and its speeds are worked out from DMR's timings. **Speed test** measures what
your two radios do. The DM-32UV sends this data at DMR's slower rate (rate
1/2: its DMR chip can't send the faster rate 3/4 blocks so that a receiver
decodes them), so a minute on the air carries about 8 KB, a quarter more than
packet's 6.5 KB.

### Setting it up

1. Each radio needs your callsign (Tools > APRS on the radio) and its own DMR
   ID. Put both on the same DMR channel: simplex (no repeater), in an amateur
   band, one the radio may transmit on, with no privacy key.
2. On each Pi, **Its radio's DMR ID** is the other station's radio's DMR ID,
   and **What you call it** a name for the page to use (Home, say).
3. **Turn on**, on both. The radio is then the Pi's DMR data modem on the
   channel it is on, and its status strip shows **DATA**. The page shows the
   frequency, and when the channel can't send data, why.

DMR data is off each time the Pi starts, as packet is. **Keep it on after a
restart** is for a station left on its own, like the one at home: after a
power cut its Pi turns DMR data on again by itself, once the radio is back on
the cable. The radio lets go of it by itself 30 seconds after the Pi stops
asking (the cable out, the Pi off).

**Test the link** sends one short piece and says how long the other radio
took to acknowledge it, and whether its Pi answered. **Speed test** sends
5.5 KB of plain text (about 40 seconds on the air) and says how many bytes a
second got through.

### Messages, photos and files

Type a message (500 bytes at most) and **Send**. **Send a photo** has the Pi
shrink it to WebP first, to the size picked: **Small** (4 KB, about 30 s on
the air), **Medium** (8 KB, about a minute) or **Large** (16 KB, about
2 minutes). **Send a file** takes any other file of up to 16 KB once packed.
They go one at a time, in the order you sent them.

Under each of yours the page says how far it got:

| It says | Which means |
|---|---|
| Waiting for the radio | it waits its turn on the Pi |
| 12 of 26 pieces acknowledged | a file on its way: the other radio has that many |
| ✓ The other radio has it | every piece was acknowledged by the other radio. Its Pi's answer comes within 30 seconds, or didn't |
| ✓✓ Received | the other Pi has the whole message. For a file, **and checked**: its CRC-32 is right there |
| ✓ The other radio has it. Its Pi didn't answer | the radio there took it, and no answer came: that Pi is off, its DMR data is off, or it is a station of another callsign (which sends none) |
| Not delivered | with why: the other radio didn't acknowledge it in 4 tries, the channel can't send, the rest wouldn't fit in its time on the air. **Send again** queues it again |

What comes shows up with its sender's callsign: a message, a photo (tap it to
see it whole) or a file with **Save**, and a file still coming with its
pieces. More gets a badge and the Summary a line under **New** until you have
seen it.

Nothing of yours is on the air more than 2.5 minutes, resends included. The
radio tries a piece up to 4 times, and the Pi hands it one only while every
one of those tries would still fit; when the next piece doesn't, the file
stops, *not delivered*, saying how many pieces were acknowledged. A clean
link carries about 130 bytes a second, so the largest file is about 2 minutes
on the air and 2.5 by the clock, with the other radio's acknowledgments
between the pieces. Mail check-ins go by packet radio on FM unless you set
them to DMR data ([Over DMR data](#over-dmr-data)).

### The law (New Zealand)

The General User Radio Licence for Amateur Radio Operators (Notice 2025,
section 6) is what applies. How DMR data stays inside it:

| Condition | How |
|---|---|
| 2: your callsign at least every 15 minutes | Every piece begins with your callsign in plain text: the radio sends none that doesn't begin with its own. One message or file is on the air 2.5 minutes at most |
| 3: amateur purposes, nothing for money | Your own messages and files between your own stations: nothing for business |
| 4: nothing encoded to hide its meaning | Nothing is encrypted: the radio sends no data on a channel with a privacy key. The first line of every piece says in plain text what it is; a photo is WebP, another file goes as it is or packed with DEFLATE, and the format is described below |
| 7: no beacons, repeaters or fixed links | A station sends only what you send from its page, and two kinds of answer: its radio's acknowledgment of a piece addressed to it (DMR's own, as for a text message), and its Pi's receipt, which goes only to a station of your own callsign. Nothing is passed on for anyone |

DMR data goes on the air in the open: anyone with a DMR receiver can read it.
Pick the frequency from NZART's band plan (More > **Band plans**): a simplex
one where digital modes belong, not a calling frequency or the APRS one.

### The DMR data format

Version 1, for anyone who wants to read it (`dmr_link.py`). Each piece is a
UDP datagram over DMR packet data's IP bearer (ETSI TS 102 361-3), sent as
confirmed data (at rate 1/2 by a DM-32UV): from port 40380 on the computer
behind the sending radio (13.*its DMR ID*, the ID's three bytes) to port
40380 on the one behind the other. Tramper Nav Basic's
`docs/spec/host-dgram.md` describes the radio's side. The datagram's payload,
568 bytes at most, is one line of ASCII text, a line feed, then the body:

| The line | The body |
|---|---|
| `<CALL> TP1 M <num>` | a message: its text, UTF-8, 500 bytes at most |
| `<CALL> TP1 F <num> <i> <n> <bytes> <crc> [<k> <name>]` | piece `i` (from 0) of the `n` pieces of a file that is `<bytes>` bytes as it travels, their CRC-32 in hex: 480 bytes, the last piece the rest. Piece 0 also says what it is: `k` is `P` (a photo, WebP), `Z` (a file packed with raw DEFLATE, RFC 1951) or `B` (a file as it is), then its name (40 bytes at most) |
| `<CALL> TP1 T <num> <i> <n>` | piece `i` of the `n` of a test: filler text |
| `<CALL> TP1 R <num> M` | a receipt, with no body: message `<num>` is here |
| `<CALL> TP1 R <num> F ok` | file `<num>` is here and its CRC-32 is right; `F bad` when it isn't; `F miss <count>` when its last piece came and `<count>` others didn't |
| `<CALL> TP1 R <num> T <got>` | of test `<num>`, `<got>` pieces came |
| `<CALL> TP1 E` | a frame of a mail check-in ([the mail format](#the-mail-format)): the AX.25 UI frame as packet radio carries it, without its flags and checksum. Sent unconfirmed: the check-in's own reports say what didn't come |

`<CALL>` is the sender's callsign as its radio has it; an SSID may follow
(ZL1ABC-7). `<num>` is 1 to 65535, the sender's count of its messages, files
and tests: with the sender's DMR ID it names one. Two pieces are with the
radio at a time; the same number again from the same station within 10
minutes is the same one again, kept once and answered again.

## Maps, band plans, firmware and codeplug (More)

**Repeater maps** shows NZART's ten repeater maps (VHF and UHF for each island,
data and digipeaters, Wellington and Wairarapa, the National System, the
AREC ZL TRBO DMR network and the beacons). Tap one to open it: **+** and **−**
zoom, **Open** gives it to Safari to zoom further or save to Photos. **Band
plans** shows NZART's 2 m and 70 cm band plan page by page, with the PDFs of
it and of the whole band plan. The Pi fetches them from nzart.org.nz while it
has the internet (at home on Ethernet), looks for newer ones once a day, and
finds next year's maps by itself. They are NZART's: they stay on the Pi, for
you.

**Firmware** says what the radio runs and what the Pi has. Each push to
Tramper Nav Basic that builds clean is a release on GitHub, and the Pi looks
for a new one every hour while it has the internet, checks every file against
the release's checksums, and keeps the newest five and the one on the radio.
**Install** writes it over the programming cable with the radio on and
running Tramper Nav Basic: no keys to hold, only the parts that changed are
written, and the codeplug, the settings and the codec stay. The Pi backs up
the codeplug first, and checks the radio runs the new build after its
restart.

If the radio won't start, or runs Baofeng's firmware, it can only go through
its update mode (**The radio won't start?**). That erases the codec too, so the
Pi needs your stock firmware file once (DM32.01.01.049 or DM32.00.01.046) to
make it again; the file stays on the Pi. Tap **Install the newest through
update mode**, switch the radio off, hold PTT and SK1, switch it on and let
go: the screen stays dark while it writes. This way hasn't been tried through
the Pi on a radio yet; the RadioFoundry web installer is the tried way back.

**Contour map** (on the Firmware page) loads the height map the radio draws
its contour lines from (Navigation settings > Contour lines): the North
Island, 6.5 MB, the same file as the phone's maps, so the Pi needs nothing
from the internet for it. **Load the map** writes it over the programming
cable with the radio on: about 20 minutes, a bar and the time left showing,
while the weather, the GPS copy and packet wait. Only the parts the radio
doesn't hold already are written and every one is checked after; if it stops
part way, **Go on loading** carries on from there. **Check** says what the
radio holds. The map takes the room of the DMR ID database beyond its first
256 KB: a database of about 17,000 callsigns or fewer stays beside it, and a
bigger one stops the load first (**Load it anyway** wipes it). **Remove it
from the radio** gives the room back. The loader comes with the builds the
Pi fetches (any newer than tnb-20261218-ca0be32), not with the radio's
firmware: with only older builds on the Pi, the page says to check for a new
one.

**Several radios** (on the Firmware page) are for a programming cable on each
radio: four in the Pi's USB sockets, more through a USB hub (the cables don't
power the radios, so a plain hub does). **Find the radios** asks each cable
who is there and lists them by the name and DMR ID in their codeplugs. Then
**Install the newest on N radios** puts the newest build on the ticked ones at once,
each backed up first, the way without keys, in the time one takes; **Load the
contour map on N radios** does the same with the map. Each radio shows its own
step, bar and outcome, and one that stops doesn't stop the others; a map load
a radio turns down for its DMR ID database offers **Load it anyway on those**.
A radio on Baofeng's firmware, or one that won't start, still goes through
update mode on its own. With several cables in, everything else (weather, the
GPS copy, packet, one-radio installs, backups, the editor, the Contour map
box) uses the first cable, which the page names.

**Codeplug backups** lists them. The bridge backs the codeplug up whenever the
radio comes onto the cable and checks it every 10 minutes (only the parts
that changed are read, so a check takes a moment); one the same as the last
isn't kept twice, and the newest 30 are kept. **Back up now**, **Download** (a
.bin that opens in the Codeplug Editor and RadioFoundry's tools), and **Write
it to the radio** (the Pi backs up what the radio has first, so you can go
back; only to the radio the backup is from).

**Codeplug** (More) is the Pi's own editor. It opens the radio's newest
backup, so it works with the radio off the cable too: **Channels**,
**Zones**, **Contacts** (talkgroups and people for DMR), **Groups** (RX group
lists: the talkgroups a DMR channel hears) and **Radio** (its name and DMR
ID). Tap one to change it, **Add** for a new one. A channel has its name, its
receive and transmit frequencies (**Simplex**, **−0.6**, **+0.6**, **−5** and
**+5** set the offset), power, time-out, and for FM its tones, bandwidth and
1750 Hz tone burst, for DMR its colour code, timeslot, contact and RX group
list; and Receive only, Skip in scans and VOX. A zone holds up to 80
channels in the order you give it; a group list up to 32 contacts. Deleting a
channel takes it out of its zones; deleting a contact or a group list, out of
the channels and lists that used it. Names are 16 letters (8 for the radio's):
a macron is written without it, as the radio can't show one. A channel
transmitting outside the 2 m and 70 cm amateur bands gets a warning.

Each change is kept on the Pi at once; the page counts them. **Write to the
radio** backs up what the radio has, then writes yours and compares, block by
block. If the radio's codeplug changed since you began (on its keypad, or in
another editor), the Pi stops and asks: **Write anyway**, or **Discard
changes** and start again from the radio's. Everything else the editor
doesn't show (APRS settings, locations, talker alias) stays as it was.

The radio's own settings that it keeps in its codeplug (its settings area:
the ballistics calculator's, the sound tones) are the radio's, not the
editor's. A write leaves them as the radio has them, so changing them while
your edits wait (on the radio, or on the Ballistics settings page) doesn't
stop the write, and nothing you set there is undone.

The format is RadioFoundry's open-firmware codeplug, as Tramper Nav Basic's
`docs/spec/open-firmware-cps.md` describes it.

**RadioFoundry's editor** opens RadioFoundry's Codeplug Editor from the newest
build, in a new tab, for what the Pi's doesn't do (CSV and CHIRP files, other
settings). It reads and writes the radio through the Pi's cable, so it works
in Safari on the phone (no Web Serial needed). While it reads or writes, the
cable is the editor's: weather, the GPS copy and packet pause, and carry on
a minute and a half after its last read or write, or when its tab closes
(**Give the cable back** does it at once).

The Pi runs the RadioFoundry tools that come with each build, as root: it
trusts the releases of github.com/cheeseoverdose/tramper-nav-basic as it
trusts the install from GitHub.

## Weather

As before: the radio needs Tools > APRS > **KISS on USB off**, and Kestrel LiNK
closed (or the bridge stopped in More > Ballistics > Weather station, to use
LiNK). The Pi's green LED blinks once per reading and flashes quickly while it
looks for the DROP. The weather sentences and the GPS copy share the cable: the
Pi takes turns.

## Ballistics

**More > Ballistics** has what the radio's ballistic calculator gets from the
Pi: the **Sight**, its **Settings**, the **Chronograph**, the **Weather
station** (the Kestrel DROP), and a Bluetooth **rangefinder**'s rangings (see
[The rangefinder](#the-rangefinder)).

### Settings

The radio's ballistic calculator on your phone, in step with the radio while
it is on the programming cable, in the radio's own pages: the shot (range and
incline) with the solution the radio works out for it, the firearm (calibre,
load, BC, velocity, zero and the rest: a rifle's and a pistol's calibres are
one list), the weather with what the sensor reads (**Kestrel** when it is the
DROP's reading the radio has), the wind, the turrets, Coriolis with its effect
at the range, and last the dope chart's settings with the big **Dope chart**
button under them: it shows the chart there, and tapped again hides it.

Change a setting on the phone and the radio takes it at once, as its own row
would (a load brings its BC, drag model, weight and velocity, a calibre its
first load), says "From the Pi: Zero range 200 m", and the page shows what
the radio made of it and the new solution, about half a second on. Change one
on the radio and the phone shows it within about a second. A write from the
Pi's codeplug editor leaves them as the radio has them.

**With the radio away** (off the cable, or switched off), the Pi works the
calculator out itself. It keeps a copy of the radio's profile and saved
profiles, taken each time it reads the radio (once a minute while the page is
closed), and runs the radio's own calculator on it: the firmware build carries
it built for the Pi (`ball-engine-armhf`, `ball-engine-aarch64` in its tools),
so the solutions, the chart and Coriolis's effect come out exactly as on the
radio, with the DROP's reading when the profile takes the sensor's. The page,
the profiles, the Sight, the rangefinder and the chronograph's **Put it in the
radio** all work as usual, and the page says **Away: the Pi works it out**
with how many changes wait for the radio.

When the radio answers again, the changes that waited go to it first, in
order, before anything else for its calculator. Where the phone and the radio
both changed a setting, the phone's wins; settings only the radio changed stay
as it has them. A saved profile's operation goes to the profile with the name
it had when you made it: one renamed or deleted on the radio meanwhile is left
alone, and the page says so ("Ruger 223 wasn't renamed: the radio has no
profile by that name now"). An aim waits as the range and angle it set. Then
the copy follows the radio again. The Pi needs to have read the radio once,
and a firmware build with the calculator (December 2026 or newer: More >
Firmware fetches it).

**Profiles**, at the top, are the radio's saved profiles: up to 8 named
copies of a gun's setup (the firearm, the scope or turrets, the dope chart's
ranges, the rifle's group; not the range, weather, wind or Coriolis). It shows
the one in use and whether a value it keeps has changed since it was saved;
tap one for **Load**, **Rename** and **Delete** (Delete asks first), and the
one in use once changed for **Save changes** too, or type a name and **Save
as new**. The radio keeps them
and does each one, as on its own Profile row, so the phone and the radio show
the same list: the bridge reads them again (a codeplug settings key each)
whenever the radio says they changed. It needs `BALL_BOOK` in the radio's
features.

The page's rows come from the radio's own tables: each firmware build carries
a description of them (`ballistics-profile.json` in its tools), so the page
matches the firmware; `ballistics_profile.json` here is a copy for a Pi with
no build yet. The radio needs Tramper Nav Basic with `BALL_SET` and
`BALL_LIVE` in its features (the page says when it hasn't), and Tools > APRS
> **KISS on USB off**. While the page is open the Pi asks the radio for its
calculator twice a second with the debug link (BALL: its values, the
solution, the effect, the sensor's reading, the chart's rows; only what
changed comes), and a change goes as a sentence:

```
$PTNBS,<sequence>,<index>,<value>*hh                              $PTNBS,41823,7,200*4E
```

the value's index in the profile and the value as stored (200: the zero range,
200 m), three times with one sequence number.

### Chronograph

A radar chronograph's shots, heard by the Pi over Bluetooth: FX's **Pocket
Chronograph Pro** (rifles too: 200 to 4,500 fps) and its **Pocket D1** and
**V2**. Tap **Listen** and fire: each shot shows as it comes, with the string's
average, SD (of a sample) and spread, in fps and m/s. **Drop** a wild one (Keep
brings it back); **New string** starts again. Listening stops by itself after
four hours, or with **Stop listening**.

**Put it in the radio** sends the string's average to the radio's Velocity,
with the temperature it was measured at (the weather station's, else the
radio's own; type another if the powder was warmer or colder), as a change on
the Settings page goes: the radio needs to be on the programming cable, with
Tools > APRS > **KISS on USB off**. A factory load becomes your own load,
keeping its BC; the Settings page shows the new velocity at once.

- **Pocket Chronograph Pro**: it connects, and pairs the first time. When the
  page asks, open **About** on the chronograph and type the 6 digits it shows,
  within about 25 seconds (the code can go in early: it waits for the next
  try). After that they know each other. Close the FX Radar app on your phone
  while the Pi listens: the Pro talks to one at a time.
- **Pocket D1 and V2**: nothing to pair. They broadcast each shot, and the Pi
  counts a shot when their shot counter moves on (a shot it missed shows as
  "missed before" on the next one). Broadcasts aren't one device's: the FX
  Radar app can listen at the same time, to compare.
- **An older Pocket Chronograph** (an air rifle's, 3 AAA batteries, an
  ON/OFF button and two lights) is read the same way when it broadcasts as the
  V2 does. If the page says it hears it but not its shots, fire a few, then on
  the Pi `journalctl -u tramper-chrono -n 40` shows what it sent: send that
  on, and the reader can be written. The radio's calculator takes 300 fps and
  up, so a slow air pistol's string won't go in.

The Pi's side is `chrono.py`, a service (`tramper-chrono`) that does nothing
until the page asks. It keeps every shot in
`/var/lib/tramper-pi/chrono/shots.jsonl` (the newest 2,000), so a string
survives the page closing. What the chronographs send is as the MIT-licensed
Chrono Lite client documents it (github.com/winedarksea/flutter-fx-pocket-chrono):
the Pro notifies each shot as text, `2787.4,1.5,0.000,0` (fps, its angle, the
BC it works out below 1,280 fps and the drag model); the D1 and V2 put the
shot counter and the last velocity in what they broadcast. It only reads the
chronograph (and pairs with the Pro). Logs: `journalctl -u tramper-chrono -f`.
To try it by hand: `sudo systemctl stop tramper-chrono`, then
`sudo python3 /opt/tramper-pi/chrono.py --now` (it asks for the Pro's code
there). If the Pro won't pair, `sudo bluetoothctl remove AA:BB:CC:DD:EE:FF` with
its address and try again.

### The Sight

Your phone's rear camera, full screen, with a reticle. Aim it at the target,
hold still and tap **Send**: it averages the phone's readings over a second and
a half and the radio takes the angle as its **Incline** and the bearing as its
typed bearing (Coriolis's), saying "From the phone: 88°, +12°" on whatever
screen it shows. Zoom (1× to 8×) helps put the reticle on a far target.

- **The angle** comes from the phone's tilt sensors: good to about half a
  degree. Calibrate takes the camera's own tilt in the phone out: sight one far
  mark with the phone upright, then upside down.
- **The bearing** comes from the phone's compass: a few degrees at best, and
  thrown by the rifle, a vehicle or other steel nearby. When the phone says its
  compass needs it, move the phone in a figure 8. The Pi turns it from magnetic
  to true north with the World Magnetic Model 2025 (NOAA's, `wmm.py`) where the
  radio is (its last GPS fix), or where the phone is when the radio has none.
  Calibrate can also take a bearing you know (a peak or a mast off the map) to
  correct the compass where you are.
- **A rangefinder** connected to the Pi gives the angle whenever there is one:
  the phone's is shown, not sent (see [The rangefinder](#the-rangefinder)).

The radio needs Tramper Nav Basic with `BALL_AIM` in its features (the page
says when its firmware is older), and Tools > APRS > **KISS on USB off**, as
for the weather.

### HTTPS, once per phone

A phone gives a page its camera and motion sensors only over HTTPS, so the
panel also answers on `https://` (port 443) with a certificate of the Pi's own
(`certs.py`): an authority made on this Pi, good for ten years, and the panel's
certificate it signs for every name and address the Pi answers on, made again
by itself when the Pi's addresses change. Install the authority on each phone
once (More > Ballistics shows how and has the button):

- **iPhone, iPad:** Get the Pi's certificate, Allow; Settings > Profile
  Downloaded > Install; then Settings > General > About > Certificate Trust
  Settings and turn it on.
- **Android:** Get the Pi's certificate (it downloads); Settings > Security >
  More security settings > Encryption & credentials > Install a certificate >
  CA certificate, and pick the file. The way there differs between phones:
  search Settings for "CA certificate".

The panel works either way; `http://tramper.local` stays its address.

### What goes to the radio

An aim goes through the programming cable as a sentence of the firmware's own
(its `docs/spec/ballistics.md` 7.3), three times with one sequence number:

```
$PTNBA,<sequence>,<P|R>,<bearing>,<T|M>,<incline>,<range>*hh     $PTNBA,41823,P,87.6,T,-12.4,*52
```

From the phone (`P`) or a rangefinder (`R`); a bearing from true (`T`) or
magnetic (`M`) north, degrees; the angle, degrees up (+) or down (−); the range
along the line of sight, meters. Any of them may be empty, not all.

### The rangefinder

Element Optics' **HELIX 1500** goes straight to the radio: switch it on near
the Pi and range a target, and the radio says "From the rangefinder: 63 m, +4°"
and takes both into its calculator. The Pi connects by itself a few seconds
after the rangefinder switches on (nothing to pair). More > Ballistics shows it
under **Rangefinder** on the Sight's card, with its last ranging. While it's
connected, its angle is the one the radio takes: the Sight sends only its
bearing.

While anything is connected to it, the HELIX never switches itself off. So the
Pi lets go of it 30 seconds after the last ranging, and it then switches off by
its own screen timeout (set in the Element Ballistics app), straight away if
that has passed. If its timeout is longer it stays on, and the Pi connects
again until the next 30 seconds without a ranging. A ranging in the few seconds
the Pi isn't connected doesn't reach the radio: range again.

Its display can show what you like: in LOS or HCD, metres or yards, it sends
the same, the straight-line distance in metres (to the tenth) and the angle
(to the whole degree). The radio's Range row takes 10 to 3,000 m.

While the Pi holds it, the Element Ballistics app and a HYPR-7 can't connect to
it. `sudo systemctl stop tramper-rangefinder` lets it go until the Pi restarts
(or `sudo systemctl start tramper-rangefinder`). If the rangefinder ever stays
on with the reader stopped, `bluetoothctl disconnect` with its address lets it
go.

The Pi's side is `rangefinder.py`, a service (`tramper-rangefinder`). What the
HELIX sends was found with the explorer below (its firmware 3.0): each ranging
is four bytes on its Nordic UART TX characteristic, `F5`, the range in 0.1 m (2
bytes, big endian) and the angle in degrees (signed): `f5 02 78 04` is 63.2 m,
+4°. It only reads the rangefinder. Logs: `journalctl -u tramper-rangefinder -f`.

### Testing a rangefinder

What a Bluetooth rangefinder sends is seldom published (the Element Optics
TITAN 3K's isn't: it sends its range and angle to Element's HYPR-7 scope; the
HELIX 1500's was found out this way). `rangefinder_explorer.py` finds out: it
connects to the rangefinder, lists what it offers, listens to everything it
sends while you range a few targets, and after each you type what the
rangefinder showed; it then says where in what came the range and the angle
are. It never writes to the rangefinder, only asks for its notifications.

1. On the rangefinder: **LOS** mode (the straight-line distance, not HCD or
   BAL.C), switched on, near the Pi. Close the Element Ballistics app on your
   phone (or turn the phone's Bluetooth off) and keep a HYPR-7 off: it may take
   one connection at a time.
2. On the Pi (`ssh pi@tramper.local` from PowerShell, then), the Pi's own
   reader stopped first, and started again when you're done:

   ```
   sudo systemctl stop tramper-rangefinder
   sudo python3 /opt/tramper-pi/rangefinder_explorer.py
   sudo systemctl start tramper-rangefinder
   ```

3. Meters or yards, as the rangefinder shows; then its number in the list (a
   likely name is marked "a rangefinder?"). If it asks for a code, type the six
   digits the rangefinder shows, within 30 seconds.
4. Range five or so targets at different distances, some uphill and some down.
   After each, type the range and the angle it showed, e.g. `412.5 -8`, and
   Enter. `q` and Enter to finish.
5. The FOUND lines say where they are. Send them on (the whole recording is
   kept in `/var/lib/tramper-pi/rangefinder`), and the reader can be written.

If nothing comes when you range, try once more with `--pair` (pairs first); the
recording still shows what the rangefinder offers, which says what to try next.
`--adverts` watches only what it advertises, without connecting. If pairing
fails, pair it by hand once, then run the explorer again:

```
sudo bluetoothctl
agent KeyboardDisplay
default-agent
scan on                       (wait for the rangefinder's address, then)
pair AA:BB:CC:DD:EE:FF        (type the code it shows)
trust AA:BB:CC:DD:EE:FF
quit
```

## Without the DM-32UV

Everything stays on the page with another radio, or none, on the Pi. What
needs the DM-32UV on the programming cable goes grey, with a line saying so:
packet and the APRS map's Listen, DMR data, mail check-ins, memos as data, the
firmware install, backing up and writing the codeplug, pictures through the radio.
What's on the Pi stays to read and use: messages, GPS tracks, codeplug
backups and the editor, the stations heard. APRS messages you write wait on
the Pi and go when the DM-32UV is back. Pictures and FM memos go through the
sound card instead (with VOX, or PTT held). Unplugging for a moment doesn't
grey anything: it takes 20 seconds without the radio.

## Good to know

- **Read-only card:** `sudo sh install.sh --readonly` lets you pull the power
  at any time, but photos, pictures heard and the GPS copy then only last until
  the next restart. Otherwise use the panel's **Shut down** first.
- **Hum in pictures heard or sent:** the Pi and the radio joined by two cables
  can make a ground loop. A USB isolator (an ADUM3160 board) between the Pi and
  the sound card breaks it.
- **Other USB serial devices or sound cards on the Pi** (a GPS, an Arduino, a
  second sound card): `sudo tramper-usb` names the radio's cable and the SSTV
  card, as on the shack Pi, so the Pi never opens the others.
- **Logs:** `journalctl -u tramper-pi -u kestrel-bridge -u sstv-rx -u tramper-fetch -u tramper-mail -f`.
- **Tests:** `python3 -m unittest discover -s tests` from the repository's top
  folder: packet radio and DMR data against stand-ins for the radio, two Pis
  talking, the firmware builds and NZART's maps against stand-ins for GitHub and
  nzart.org.nz, the codeplug backups, the codeplug editor and the panel's
  Firmware and Codeplug pages, the shack Pi's choice of cable and sound card
  (tramper-usb), and nanovna-flash against a stand-in for dfu-util.
  With node installed
  they also check the map reads the radio's map files as the radio does. With a Tramper Nav
  Basic checkout beside it (`RFOUNDRY_CHECKOUT=../tramper-nav-basic`, cpsSim
  built) they also drive RadioFoundry's tools against a simulated radio (and
  check the codeplug editor's reading and writing against the radio's own
  reader), and
  with `RFOUNDRY_EDITOR` (the site's build) the Codeplug Editor in a headless
  browser through the Pi.
- **Anyone on the Pi's Wi-Fi can use the panel,** so keep the password to yourself.
  A web page from anywhere else, open on your phone, can't: the Pi takes
  anything that sends, deletes or changes a setting only from its own page.
- **A laptop instead of the Pi** for the weather and the GPS copy:
  `pip install bleak pyserial`, then `python kestrel_serial_bridge.py`
  (Windows, macOS or Linux); `--no-drop` for the GPS copy alone. The copy goes
  into `tramper-gps.db` beside it, packet radio's store into
  `tramper-packet.db` (the panel isn't there, so only the messages list is
  copied: `--no-packet` leaves it out). Decode a recording with
  `python sstv_rx.py --file recording.wav`.
- The Pi draws too much for a day in the bush on a power bank; the Pico W is
  the field version of the weather bridge.
