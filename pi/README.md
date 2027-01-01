# Tropo Pi on a Raspberry Pi: the radio's companion, run from your phone, iPad or computer

> Provided as is and used at your own risk; use it only where, and in the way,
> it is legal for you and your licence: see [DISCLAIMER.md](../DISCLAIMER.md).

A Raspberry Pi sits beside the DM-32UV and makes its own Wi-Fi, so your phone
joins it directly (no router) and runs everything from its browser (or a desktop Pi 5 in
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
  sets the Pi's clock. The sea-floor map and the aerial photos made for the
  T-Deck go over the same map, once they're loaded from the T-Deck's card.
  And the sea floor in 3D from Coromandel to White Island (Mayor Island, the
  Aldermen, the Tauranga coast, off Coromandel Harbour, and an estimate of
  the sea between them), on a page of its own, with a plain map of the rest
  of the North Island round it, you on the water, and how far down the bottom
  is with the tide now.
- **Weather:** the Kestrel DROP read over Bluetooth and sent to the radio
  through an ordinary, **uncut** programming cable. The radio shows it on
  Home and in Tools > Weather and, if you choose, sends it in your APRS
  beacons or as an APRS weather station.
- **APRS:** the stations around you on the map (cars, walkers, digipeaters,
  iGates, weather stations, repeaters), each with its symbol, trail, distance
  and bearing, comment and weather, and the APRS messenger beside them.
- **Packet:** APRS text messages with other stations, and packet radio
  through the radio: a terminal for BBSs, nodes and other stations, your own
  mailbox others connect to, the channel's chat, the stations heard. The
  radio can also be a KISS TNC for APRS apps on the Pi's Wi-Fi.
- **Voice:** a recording from your phone sent over the radio: as packet data
  for another Tropo Pi (which plays it back), or on FM for anyone listening,
  with your callsign in Morse after it.
- **Mail:** email by radio from the field, photos and small files included,
  through a second Tropo Pi at home that fetches and sends it with Gmail,
  and if they can't hear each other, a third one between them as a relay.
  By packet on FM, over DMR data, or over the 70 cm link.
- **Tropo Chat:** one message board for all the Tropo devices on the same
  Wi-Fi, with your name on what you write, radio or no radio (see
  [below](#tropo-chat)).
- **DMR data:** messages, photos and small files between your two Tropo Pis
  as DMR's own packet data. The other radio acknowledges every piece
  (what it missed goes again), and its Pi answers once it has the whole
  thing.
- **70 cm link:** messages, photos and small files with the stations on the
  link's channel: a Tropo Deck (T-Deck), a Tropo Beam (T-Beam 1W) or another
  Tropo Pi with its radio. Every transmission begins with a header that says
  how fast the sender's radio can go, so each pair uses the fastest speed
  both have: through the DM-32UV that is 1 kbit/s, between two LilyGO
  radios up to 15.
- **Radio:** NZART's repeater maps and its 2 m / 70 cm band plan, kept on the
  Pi for the field. The radio's firmware: each new Tropo build
  fetched from GitHub by itself, installed from your phone over the
  programming cable. Its codeplug: backed up by itself, written back, and
  edited on your phone in the Pi's own codeplug editor (or RadioFoundry's).
- **Pi:** clock, temperature, storage, restart and shut down.

The page has five tabs: **Summary** (the radio, the GPS, the weather and packet
at a glance, what's new, and **Check in now** for mail), **Messages** (APRS,
mail and voice memos), **Pictures** (sent and heard, and **Send a picture**), **GPS** and
**More** (repeater maps, band plans, APRS, packet radio, DMR data, the 70 cm
link, the weather station, firmware, codeplug backups, your settings and the Pi).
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
phone  ))) USB Wi-Fi adapter ----+-- Pi   --- USB programming cable ---> radio's K1 jack: everything but sound
                                 +---------- USB sound card + APRS-K1 cable ---> radio's K1 jack: SSTV out and in
```

The radio has one K1 jack. With Tropo's SSTV on the radio, the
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

The GPS copy needs the radio's firmware with the copy command (Tropo with "NAV" in its debug link: the build after the weather update).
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
curl -L https://github.com/cheeseoverdose/tropo-pi/archive/refs/heads/main.tar.gz | tar xz
sudo sh tropo-pi-main/pi/install.sh
```

The first time, it asks for a password for the Pi's Wi-Fi (8 or more
characters); an update keeps the Wi-Fi's name and password. It installs
everything, and starts the bridge, the SSTV receiver, the hotspot and the
panel. While it still has the internet it then fetches the newest firmware
build and NZART's maps in the background (a few minutes). It also names the
Pi **tropo**: from now on it is `tropo.local` (in an SSH app too: change the
host from `raspberrypi.local`). Run it again any time to update them: copy the
new `pi` folder over the old one first (`scp -r pi user@tropo.local:` puts it
in your home folder; then `sudo sh pi/install.sh`), run the two GitHub lines
again, or tap **Update the Pi** in the panel (More > The Pi > Updates). Add
`--wifi-password 'newpassword'` to change the Wi-Fi's password.

**On a Pi that ran Kerchunk** (the kit Tropo Pi grew from): the installer
stops Kerchunk's programs and switches them off, because the two can't share
the radio's cable, the sound card or the hotspot. Nothing of Kerchunk is
removed: its programs stay in `/opt/tramper-pi` and what it kept in
`/var/lib/tramper-pi`. Tropo Pi starts with a copy of the GPS copy, mail,
messages, pictures, codeplug backups and settings, the Wi-Fi keeps its name
and password, and the Pi becomes `tropo.local`.

## 3. Your phone

1. Settings > Wi-Fi > **TropoPi**, with the password you chose. The panel
   **pops up by itself** (the Pi is a captive portal, like a hotel's Wi-Fi
   sign-in page).
2. When you're done with it, tap **Cancel**, then **Use Without Internet**: the
   phone stays on the Pi's Wi-Fi and keeps using its mobile data for the
   internet. (At home, with the Pi on Ethernet, it says **Done** instead, and
   the phone gets the internet through the Pi.)
3. Any time after that, in Safari: **tropo.local** (or http://10.42.0.1).
   Share > **Add to Home Screen** there gives it an icon that opens full screen.
   The pop-up window can't download files and may not let you pick photos:
   use Safari for those.
4. More > **Callsign and pictures**: your callsign.

At home with Ethernet plugged in, the phone gets the internet through the Pi
too, and the panel is also at tropo.local on your home Wi-Fi.

If the phone sees **TropoPi** but can't join, run the install again (step 2,
the two GitHub lines, with the Ethernet cable in), then on the phone tap the
(i) beside TropoPi, **Forget This Network**, and join it again.

**If the phone leaves TropoPi by itself:**

- An iPhone doesn't stay on a Wi-Fi with no internet unless you tell it to.
  **Cancel** alone, in the panel's pop-up, takes it off: tap **Cancel**, then
  **Use Without Internet**. With the Pi on the internet (Ethernet at home, or a
  USB Wi-Fi adapter on your home Wi-Fi) tap **Done**, and it stays.
- At home it may go back to your own Wi-Fi, which it knows too. While you want
  it on the Pi's: Settings > Wi-Fi, the (i) beside your own, **Auto-Join** off.
- A locked phone stays on, as a rule. A hotspot takes a phone it has heard
  nothing from for five minutes for gone, so the Pi asks a quiet phone every so
  often whether it is still there. One fast asleep may be slow to answer and
  still drop off now and then; it joins again when you wake it.
- To see when phones came and went: `journalctl -u wpa_supplicant --since today
  | grep AP-STA`.

**Another name for the Wi-Fi:** More > The Pi > **Wi-Fi**: type the new name
and **Rename**. The Pi's Wi-Fi starts again under it within a few seconds, so
the phone drops off: join the new name (the password stays the same), then open
tropo.local again. An update keeps the new name. On a card made read-only
(`--readonly`) it lasts only until the Pi restarts: the page says so.

**A faster Wi-Fi, on 5 GHz:** the Pi's Wi-Fi is on 2.4 GHz, which every phone
and gadget can join and which reaches furthest, and is as slow as a Pi's
Wi-Fi goes: one aerial and a narrow channel, 72 Mbit/s at the very best and in
practice a good deal less. A Pi whose own Wi-Fi has 5 GHz (a 3 B+, a 4, a 5)
can have it there instead: More > The Pi > **Wi-Fi** > **5 GHz**. It is then
several times faster up close (an 80 MHz channel: 433 Mbit/s at best) and
doesn't reach as far or through as many walls. Good to know:

- Only what has 5 GHz can join it: phones, tablets and computers do; a Tropo
  Deck or a Pico W has 2.4 GHz alone.
- Changing it starts the Wi-Fi again, so the phone drops off and joins again
  by itself: the name and the password stay.
- 5 GHz is kept once something has joined it. If nothing has within 5 minutes
  of it starting there, or it doesn't start at all, the Pi goes back to
  2.4 GHz by itself and the page says why: a Wi-Fi nothing can join never
  shuts you out of a Pi in the field.
- It is on channel 36, which needs no watch for radar and which New Zealand
  allows indoors and out (the general licence for short range devices: 5150
  to 5350 MHz for wireless LANs). An update keeps the band.
- By hand (SSH), with another way into the Pi, such as Ethernet, in case
  nothing can join it there:

  ```
  sudo nmcli connection modify tropo-hotspot wifi.band a wifi.channel 36 wifi.channel-width 80
  sudo nmcli connection up tropo-hotspot
  ```

  Set that way it stays on 5 GHz whether or not anything joins it.
  `sudo iw dev` shows the channel and the width it is really on.
- On Raspberry Pi OS Bookworm the 5 GHz channel is a narrow one (its
  NetworkManager sets no widths, and won't take the `wifi.channel-width` part):
  a clearer band than 2.4 GHz, and little faster.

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
the install said: `/var/lib/tropo-pi/update/log.txt` (the panel shows its end
when it fails), and `journalctl -u tropo-update`.

## The shack Pi: a Pi 5 with its desktop

The same programs can run on a desktop Pi in the shack, beside the station's
other software (wfview, WSJT-X and the rest), with Raspberry Pi Connect so you
can use its desktop from a PC, iPad or iPhone and never plug in a monitor. A
Pi 5 (or a Pi 4) with 8 GB or more, on a 64 GB or bigger card.

1. **The card.** In Raspberry Pi Imager: **Raspberry Pi 5**, then **Raspberry
   Pi OS (64-bit)**, the one with the desktop. In its settings: a name of its
   own (**shack**, say, not tropo: that's the kit's), a user and password,
   your Wi-Fi if it won't be on Ethernet, **Enable SSH**, and your time zone.
2. **Install.** Start it, connect (`ssh user@shack.local`, or a terminal on
   its desktop), and run:

```
curl -L https://github.com/cheeseoverdose/tropo-pi/archive/refs/heads/main.tar.gz | tar xz
sudo sh tropo-pi-main/pi/install.sh --desktop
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
   sound card, run `sudo tropo-usb`, and when it asks, unplug each and plug
   it back in. `tropo-usb show` lists what it chose and what's plugged in;
   `sudo tropo-usb cable --add` adds another radio's cable.

Run the same two lines (with `--desktop`) again to update; what you chose with
tropo-usb stays. Where it differs from the kit:

- **The desktop stays** and nothing is trimmed: printing and the automatic
  updates stay. Only ModemManager goes, since it tries every new serial port
  (the radios' cables, a NanoVNA) as a modem.
- **Its own name:** the panel is at http://shack.local (whatever you called
  it), so the shack Pi and the kit never clash at home.
- **The hotspot:** with your home Wi-Fi set up on the Pi, the hotspot never
  starts by itself, since it would take the Pi's Wi-Fi off your home network
  and Pi Connect with it. Start it when you want it: `sudo nmcli connection up
  tropo-hotspot` (`down` to stop it). On Ethernet with no Wi-Fi set up, it
  starts at boot as on the kit.
- **Both at once, with a USB Wi-Fi adapter:** plug one in and the Pi has two
  Wi-Fi radios, so it gives each a job by itself, within a few seconds. The
  hotspot goes on the Pi's own Wi-Fi and stays on, now and at every boot; the
  adapter joins your home Wi-Fi whenever it is in range. At home the Pi is on
  both; take it out with you and the hotspot is simply there, and back home it
  is on your network again, with nothing to switch. Take the adapter out and,
  half a minute on, it is as before: the Pi's own Wi-Fi on your home network,
  the hotspot started by hand. More > The Pi > **Wi-Fi** says when an adapter
  is in. Good to know:
  - The adapter has to work on Raspberry Pi OS without a driver of your own.
    If it can't join the network the Pi's own Wi-Fi was on, everything is put
    back as it was and the Pi page says so; take the adapter out and plug it
    in again to try once more.
  - As it takes over, the Pi drops off your network for some seconds and comes
    back with another address: open http://shack.local again (SSH too).
  - A network joined from the desktop's Wi-Fi menu, raspi-config or nmcli is
    kept to the radio it was joined on. The Pi takes those ties off, so either
    radio can use every network you have set up.
  - A Pi that has only been on Ethernet has no home Wi-Fi set up yet. Join it
    with the adapter: click the network icon at the top of the desktop, pick
    your network under the adapter's name (Realtek 802.11ax, say) and type its
    password. The other name there, Broadcom Wi-Fi, is the Pi's own, ticked
    with the hotspot on it. Once the adapter has joined, the menu puts the
    hotspot's tower icon beside your network too and lists no others: that is
    only how it draws a Pi with a hotspot on.
  - The adapter hears the hotspot as well, so that menu lists it (TropoPi)
    under the adapter too. Being listed isn't being joined: that has a tick.
    Don't pick it there: the Pi would be joined to itself. If it ever is, the
    adapter is taken off it within seconds and the Pi page says so.
  - A phone that knows both networks may pick the hotspot at home. It gets the
    internet through the Pi there, a little slower.
  - How fast the adapter goes, it and your router settle each time it joins:
    the best band, Wi-Fi generation and channel width they both have. There
    is nothing to pick. The Pi page says what that came to: the network, the
    band, the generation, the width and the rate it last sent at. On 2.4 GHz
    it is slower, and shares the band with the hotspot. A router with one
    name for both bands leaves the choice to the Pi, which as a rule takes
    5 GHz unless its signal is weak; with a name for each, join the 5 GHz one
    (the desktop's Wi-Fi menu).
  - The hotspot can be on 5 GHz as well (More > The Pi > **Wi-Fi**). A phone on
    it that uses the internet through the Pi then has both radios busy in one
    band, an inch apart, so that is slower than either alone. At home the
    quickest way to the Pi is your own Wi-Fi: http://shack.local.
  - The adapter doesn't doze. Linux lets a Wi-Fi radio sleep between the
    router's beacons while little goes through it, which is what makes SSH,
    the panel and Pi Connect drag, so the installer turns that off for a USB
    adapter (`/etc/NetworkManager/conf.d/tropo-wifi-adapter.conf`). The Pi's
    own Wi-Fi is left as it was.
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

## The camera

Pictures > **Camera** is the Pi's own camera: a Raspberry Pi camera module on
its ribbon cable, or with none of those a USB webcam (any that Linux takes for
a webcam with no driver of its own; a keychain camera in its webcam mode
counts). **Take a photo** takes one now. It stays on the Pi (the newest 100)
and can be sent on:

- **By SSTV:** it joins Send a picture's photos, where you pick the mode and
  see it as it will go, with your callsign on it.
- **Over DMR data** or **over the 70 cm link:** as a photo to your other
  station, shrunk to the size picked on the page, as from those pages.
- **In an email:** it goes into the email you are writing (Messages > Mail).

**Live view** shows what the camera sees, about ten pictures a second, to aim
it by. It is framed as a photo is, and turned as new photos are: **Turn new
photos** turns it as you watch. It stands still for a few seconds while a photo
is taken, one asked for over the air too, and then goes on. The camera is on
only while somebody has the picture on their screen: with the phone locked, the
picture scrolled away or another page open, it is off a few seconds later.
Whoever can open the panel can watch, as they can take a photo: anybody on your
home network, or on the Pi's hotspot.

The page says how big each photo is on the Pi, its pixels and its kilobytes, by
the photo and in the list, and how big each way sends it: the pixels of an SSTV
picture, and as data the kilobytes and the time on the air at most, in the size
picked at the bottom of the page. How many pixels that makes goes by the photo:
the plainer it is, the more. Over DMR data in medium an ordinary one is about
440 by 330. A photo that is all fine detail (leaves, gravel) goes small at the
smallest sizes, but it goes.

A camera module: a Pi 5 and a Pi Zero take the narrow 22-pin cable, the other
models the 15-pin one, and the Pi finds the camera when it next starts. A NoIR
module has no infrared filter, so its colours in daylight are off.

**Turning a photo.** A camera may sit on its side, or upside down. The **90°**
button by the photo turns it a quarter to the right a tap, and the fourth tap
has it as it was. Nothing is lost by it: the Pi keeps the photo as the camera
took it, and turns it whenever it is shown or sent.

- **The newest photo** takes new photos with it. Turn it until it stands
  right, and from then on they all come out that way, those asked for over the
  air too. When the camera is moved again, do the same with the next photo.
- **An older photo** turned changes only itself.
- **Turn new photos**, under Take a photo, changes only the new ones, and says
  how they are turned now.

An upright photo goes out upright, and all of it. An SSTV picture is always
wider than it is high, so there the photo goes at the right, with your
callsign, the caption and the weather in the strip beside it instead of over
it.

**The list.** Every photo has a number, counted up from 1 and never used
twice, so a number keeps meaning the same photo for as long as the Pi has it.
The page lists the photos by it, the newest first.

**Asked for over the air:** with **Answer a request for a photo** on, another
station of your own callsign can ask this one for a photo, for the list, or
for a photo off the list. Send one of these from it as a DMR data message or
as a 70 cm link message, whichever this Pi's radio has turned on (More > DMR
data, More > 70 cm link): the radio is in one mode at a time and hears only
that one, and the answer comes back the same way.

| Send | It does |
|---|---|
| `PHOTO` | The camera takes a photo now, and it is sent |
| `LIST` | A sheet of the photos kept on the Pi is sent: small ones, the newest first, each with its number. `LIST 2` is the next sheet. The sheet's bottom line says which photos it has and how many sheets there are |
| `PHOTO 17` | Photo 17 off the list is sent again, in the most detail the way it comes can carry: the large size as data, PD 120 as an SSTV picture |

How many small pictures a sheet holds goes by what the way carries, each kept
big enough to tell what it is (80 by 60 pixels at the least, an upright one 60
by 80):

| The sheet goes | It holds |
|---|---|
| Over DMR data | 4, 6 or 12: the page's size small, medium or large (about 30 s, 1 minute and 2 minutes on the air) |
| Over the 70 cm link | 2, 4 or 9, by the same sizes: about as long on the air, which carries fewer bytes there |
| As an SSTV picture | 9, or 16 in PD 120 (8, or 15, when most of the photos are upright) |

When most of the photos kept are upright, so are the places on the sheet. A
photo that stands the other way is all there too, only smaller.

As data a sheet is made to the size's bytes: as wide as fits, then at a lower
picture quality, and for photos of nothing but fine detail (grass, gravel)
with the small pictures blurred a little. Its numbers stay sharp. The page
says how many a sheet holds as things are set, and shows the first sheet as
it would go each way.

**By APRS and SSTV.** An APRS message to this radio's callsign asks too, and
since it can't carry a photo its answer is an SSTV picture, on the channel
the radio is on, in the mode picked on the page (or the one at the end of the
message: `PHOTO PD120`, `LIST ROBOT36`, `SCOTTIE1`, `MARTIN1`). A DM-32UV
can't do that by itself: it hears APRS only while Tools > SSTV is closed, and
sends a picture only while it is open. So it hears the request and answers
with one line saying the picture can't go. With a second radio on the sound
card that keys itself (VOX on, in More > Sound card) the DM-32UV hears the
request and the picture goes out through the other. (`SSTV`, `DMR` or `LINK`
at the end asks for the answer that way whatever way the request came: for a
station that can hear one way and send another, which one DM-32UV can't.)

- When it can't be done (no camera, no such photo or sheet, DMR data off),
  one line saying why goes back the way the request came. Otherwise the
  picture is the answer.
- Only a message that is just the request counts: "Photo of the hut came out
  well" is talk, and nothing is sent. Nothing that came before this was
  switched on is answered, nothing more than 5 minutes old, and one thing at a
  time: one request, one picture.
- The page lists what was asked for and what came of it, and says which way a
  request can reach this station right now.

### The law (New Zealand)

As for mail's home station: this one transmits a picture only when a station of
your own callsign asks it to (over DMR data, your other station's radio), one
picture for one request, and stops: your own station under your remote control
(condition 7). A request from anyone else is ignored, and nothing is sent. An
SSTV picture has your callsign on it and as its FSK ID, and a photo as data
goes as everything else does over DMR data and the 70 cm link, each piece
under your callsign (condition 2).

## Tropo Chat

**Messages > Tropo Chat** is a message board that every Tropo device on the
same Wi-Fi shares: a Pi, a tablet, a T-Display P4, a T-Deck, a T-Beam. What you
write shows on all of them within a second, the newest at the top, with your
name (each phone keeps its own) and what it was written on. It is there
whether a radio is plugged in or not. Nothing goes on the air, and it needs no
internet: at home the devices are on the house's Wi-Fi, and away from it on
the Pi's own.

- **Photos:** the camera button beside the message takes one of your phone's,
  and a photo of the Pi's own camera goes there from its page (**On Tropo
  Chat**). It is made small enough (1280 dots and 256 KB at most), and what a
  camera writes into a photo, such as where it was taken, is left out.

- **No device in the middle.** Each has a copy of the board, the newest 100
  messages. One that was off, or somewhere else, gets what it missed from any
  of the others within a minute of coming back. A Pi that is on two networks
  at once (its hotspot, and the house's by a USB adapter) passes the messages
  from one to the other.
- **Take down**, under a message written on this Pi, takes it off the board
  everywhere.
- **Anyone with a Tropo device on that Wi-Fi can read it**, and write on it:
  there is no password but the Wi-Fi's own.
- **Some networks keep their devices apart** (a guest Wi-Fi, "AP isolation" in
  a router's settings). Then the page says that no other Tropo device is there.

How it works is at the top of `chat.py`: small UDP packets on port 48767.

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

### GPS status

**GPS status**, under the map, says how the radio's GPS is doing, each second
while it is open: whether it has a fix, how far off that may be, and what it
waits for while it has none. With a LilyGO radio (its firmware from 2 January
2027 or later) it has the satellites as well: where each is in the sky, how
strong it is, and which of them your position comes from. Tap one to see
which it is. A DM-32UV shows its satellites on its own screen: on its map,
Menu > Satellites. With no radio there, or one that has no GPS, the line
isn't there.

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
**✕** brings it back. The button at the top left says which layer is showing:
tap it to pick **Topo map**, **Sea floor** or **Aerial photos** (below). The
APRS map has the same button and shows the same layer, and each phone or
computer keeps its own.

Contour lines come in as you zoom in: every 200 m, then 100, 50 and 20 m,
with every fifth line darker; the scale in the corner says which. Close in,
near the DOC tracks and huts, they are drawn from a height every 32 m, as close
as the 1:50,000 map's. The DOC tracks are white dashes; huts are orange, peaks
white triangles with their heights. Your walk is pink, the radio's waypoints
yellow and its position blue. Choosing a day in the list shows that day's walk.

Zoom out and the rest of the world is there: every country's land in the
colours satellites see it in, its coast, lakes, great rivers and borders
(dashed where they are in dispute), with no names and no roads, out to the
whole globe. It has no more in it than a school atlas, and is on the Pi too, so
it needs no internet.

The map is an overview, not a topographic map to navigate by: carry the
1:50,000 map and a compass. Tap the credit in its corner for where it comes
from; how to update it with a newer firmware's map is in
[maps/README.md](maps/README.md).

### The sea floor

The sea-floor map that [Tropo Deck](https://github.com/cheeseoverdose/tropo-deck)'s
map builder puts on the T-Deck's card (depth contours, spot depths, reefs,
bays and the areas closed to fishing) works here too, on the GPS and APRS
maps. It's the same files, so there's nothing to build again:

1. On a computer with the T-Deck's card in it, on the same network as the Pi
   (or on the Pi's own Wi-Fi), open the panel's **GPS** page.
2. Open **Sea floor map** and press **Load**. On the card, open **maps** and
   pick the **sea** folder. The browser asks if you want to upload its files:
   they only go to the Pi. (Picking **maps** itself works too: only the sea
   floor's files are sent, not the topo maps or the photos.)
3. The map goes to it when it's done. From then on it's the **Sea floor** layer
   of the button at the map's top left, on every phone and computer that opens
   the panel. (Picked before there's one on the Pi, it opens this card.)

If the Wi-Fi drops, the load waits and goes on. If the page is closed halfway,
pick the same folder again: only the files that are missing are sent. The same
goes for a newer map, whose files take the old one's place. **Remove** takes it
off the Pi, not off the card. An update of the Pi leaves it alone.

A map from Tropo Deck's builder of 24 December 2026 (the afternoon) or later
has a second set of colours (`colours.txt`, among its files), and then the
button has a third layer, **Sea floor: dark**: black water, bright blue
contours, the shallows blue, the land dark and the names white, as on a
plotter. It is the same map, and nothing more is loaded for it. With an older
map on the Pi the button still lists **Sea floor: dark**, marked as not in this
map, and the **Sea floor map** card says what the map lacks and what to do:
build it again with the newest builder, then **Load newer**. Zoomed right in
(a metre a pixel) the map has tiles only where a survey is that fine, and shows
the zoom before it, magnified, everywhere else.

While the sea floor is on, in either set of colours, there is no topo on the map
at any zoom: no contour lines, bush, hill shading or spot heights. The land in
its tiles is a bare map (the coast, rivers, roads, tracks, buildings and names),
and where it has no tiles the Pi's own map goes on the same way. It is worked
out from the tiles as they are, so the map needs no building or loading again.

Depths are in metres below chart datum. It is **not for navigation**: carry the
chart. Tap the credit in the map's corner for whose depths they are and which
closed areas are drawn.

The names, LINZ's own and the local ones, are written over the map by the panel
itself, the same size and as sharp at every zoom: water in blue, areas closed to
fishing in red, a cross on each rock, the best known first where there isn't
room for all. They come in the map's `names.txt`. A map built before 24 December
2026 has its names in its pictures instead, and they blur as you zoom in: build
it again with Tropo Deck's newer builder and load it again.

The files are kept in `/var/lib/tropo-pi/maps/sea`, laid out as on the card
(`map_packs.py` has the format), so copying the card's `maps/sea` folder there
by hand does the same.

### The aerial photos

The aerial photos the T-Deck's map builder puts on its card (LINZ's imagery,
the card's `maps/aerial` folder) work here too, as the **Aerial photos** layer
of both maps. They are the same files, loaded the same way:

1. On a computer with the T-Deck's card in it, on the same network as the Pi
   (or on the Pi's own Wi-Fi), open the panel's **GPS** page.
2. Open **Aerial photos** and press **Load**. On the card, open **maps** and
   pick the **aerial** folder (or **maps** itself: only the photos are sent).
3. Wait. The North Island to zoom 15 is 3 to 5 GB, which is half an hour or
   more over the Pi's Wi-Fi: leave the page open and the computer awake. The
   card says how far it has got and about how long is left.

The Pi's card needs that much room, and 300 MB left over: the load says so
before it starts if there isn't. If the Wi-Fi drops, the load waits and goes
on; if the page is closed or the computer sleeps, pick the same folder again
and only the files that are missing are sent. When the builder has made more
(a closer zoom, or the photos again without the open sea), **Load newer** sends
the files that changed. A zoom the builder hasn't finished (a folder named
like `16.part`) is left on the card until it is whole. **Remove** takes the
photos off the Pi, not off the card, and an update of the Pi leaves them alone.

With the photos on, your walk, the radio's waypoints and position, your points
of interest and the APRS stations are drawn over them as on the topo map, with
the names of the towns, peaks and huts; the contour lines, the tracks' own
lines and the spot heights are not. Where there is no photo (the open sea, the
South Island) the Pi's own map shows. Close in, the photos are enlarged past
their last zoom. They were flown in different years: a track, a slip or a
building may have changed since. Tap the credit in the map's corner for whose
they are (sourced from LINZ, CC BY 4.0).

The files are kept in `/var/lib/tropo-pi/maps/aerial`, laid out as on the card,
so copying the card's `maps/aerial` folder there by hand (a USB card reader in
the Pi is much the fastest) does the same.

### Points of interest

Your own marks on the map: a fishing spot, a dive site, a rock, an anchorage, a
camp, a hazard, or just a spot. They show on the GPS map and the APRS map, over
the topo map, both sea floors and the aerial photos, each with its name beside
it.

- **Add one:** hold a finger still on the spot for a moment (on a computer,
  click it with the other mouse button). Give it a name, pick what it is, add
  a note if you like, and press **Add**. With no name it is Spot 1, Spot 2…
- **Add one exactly:** a finger is wider than a rock. Press the **pin button**
  on the map: a cross stays in the map's middle while you drag and zoom the map
  under it. Press **Add here** when the cross is on the spot.
- **Change one:** tap its pin. **Save** keeps a new name, kind or note;
  **Move** brings the cross back, starting on the pin; **Delete** asks first.
- **Where the radio is:** with the radio on its cable and a position, the GPS
  page's **Points of interest** card has **Add where the radio is**.

That card lists them all, by name. Tap a line to see that one on the map, or its
**Edit**. Open, each says where it is and, with a position from the radio, how
far from the radio and which way (true).

**Save as GPX** gives a file of them all that maps apps and chartplotters
open. **Add from a GPX file** takes the waypoints of a file from one of those:
ones that are here already (the same name, within 10 m) are passed over, so the
same file twice adds nothing twice.

They are kept on the Pi (`/var/lib/tropo-pi/places/places.db`), so every phone
and computer that opens the panel has the same ones, and an update of the Pi or
a new map leaves them alone. The Pi keeps 2,000. They are the Pi's own: nothing
copies them to the radio or the T-Deck, whose own waypoints are separate.

### The 3D sea floor

Under the GPS page's map, **3D sea floor** opens a page of its own (it is also
at the bottom of the map's layer list). It is one map of the North Island. What
it is for lies from the Hauraki Gulf to White Island and well out to sea, and
these parts of that are surveyed:

- **Mayor Island (Tūhua)** and the sea floor round it, out to where LINZ's 2012
  ship survey ends: a depth every 2 m, and the island itself by laser.
- **The Aldermen** and the sea between them and the coast: LINZ's Coromandel
  survey of 2020, a depth every 2 m, 9 to 142 m deep, in three pieces (a wedge
  between the coast and the islands, a block east of them, a small square among
  them).
- **Off Coromandel Harbour:** the fourth piece of that survey, on the other
  side of the peninsula.
- **The islands themselves:** the Aldermen, Great Mercury, Red Mercury and the
  smaller Mercury Islands, Cuvier, Slipper, Shoe and Castle Islands and a strip
  of coast by Opoutere (LINZ's laser survey of 2021), and White Island, Motiti
  and Motunau (Plate Island; its survey of 2019 to 2022), as they are. The files
  have no tree heights, so no bush is drawn on them but White Island: its bare
  ash, its crater's floor and lake, and its bush were traced from photos taken
  from the air (the height of that bush is a guess).
- **The Bay of Plenty coast** from Waihi Beach past Tauranga to Maketū: LINZ's
  survey of 2024-25, a depth every 2 m, 2 to 63 m deep.
- **Motiti, Schooner Rocks and Motunau:** the rest of the 2012 survey, a depth
  every 2 m, down to 93 m: right round Motiti up to the rocks, Okaparu Reef and
  Brewis Shoal, and the reef on each side of Motunau. Astrolabe Reef isn't in it.
- **The shipping lane:** LINZ's surveys of 1999 to 2004, a depth every 20 m,
  2,379 square km from off Colville and the Mercury Islands down both sides of
  Mayor Island to Tauranga, 13 to 805 m deep, with the field of cones east of
  Mayor Island. Good to about 1.7 m, so its cards say whole metres.
- **The sea floor north-east of Great Mercury Island (Ahuahu):** LINZ's laser
  depth trial of May 2013, flown from a plane, a height every 2.5 m: out to
  about 1.5 km and 49 m deep, with the shore that dries, round Green Island and
  Atiu (Middle Island) too. Good to about 0.5 m; a laser can miss the very top
  of a rock.
- **North-east of the Mercury Islands:** LINZ's Auckland Explosives Dumping
  Ground survey of 2008, 60 to 1413 m deep, at 32 m here.

**The rest of the North Island is a plain map**, to stand in until there is
something better: LINZ's 1:50,000 coast, to within 40 m, the lakes of 1 km² and
more, the lie of the land from its height model (a height every 160 m; the far
north's is rougher), and one colour for the sea. The top of the South Island is
there too, flat. A tap on that sea says where it is and nothing else, and on the
land about how high it is. A better survey of any part of it can go in on top.

Round the surveys the land is a rough shape only, with the coast and the towns, so
you can see where you are. **The sea between the surveys is an estimate**, from
NIWA's Bay of Plenty and Hauraki Gulf grids (a depth every 25 m and 20 m, made
from older soundings): its depth lines are fewer and paler, and its cards say
"About" and "an estimate, not a survey". Where the surveys of 2012, 2020 and 2024
went it had been within 2 m half the time and within 7 m nine times in ten, and at
worst 59 m out: it misses rocks and pinnacles nobody sounded. With the radio's
GPS over it, your card warns that the depth under you is an estimate. **Go to**
and **Wrecks**, at the top of **Layers**, fly to each place and each wreck, and
the button that shows the whole view comes back to the one picked.

How many depth lines there are goes by how far off you look: every metre close in,
then every 5, 10 and 50, and none over a view of the whole bay or the island. With
the seabed's colours and shading off, the main ones stay a good way further out.

**Further out**, north-east of the Mercury Islands and east of Great Barrier,
neither grid has depths. There the map has what research ships' sonar has seen
on its way through (a depth every 60 to 120 m), and between the ships' tracks
the world's ocean grid, a depth every 450 m: a rough estimate, in which a
seamount can be hundreds of metres out. North of 35°54′ S it is no more than a
smooth guess between the tracks. A tap says which it is.

**Slipper Island and the Aldermen**: LINZ's laser survey of 2025 has the coast from
Tairua to Whangamatā, both harbours, and the sea out to 770 m from Slipper Island.
Round the islands themselves nobody has surveyed. There the depths, down to about
23 m, are worked out from the colour of the water in 146 clear days of satellite
photos, and their finer detail from LINZ's aerial photos: within about 1 m by Slipper
Island and 2 m by the Aldermen, nine times in ten, going by LINZ's laser and NASA's.
They are told in whole metres, and a tap says where they are from. **A narrow rock can
come up much higher than the map shows.** The islands, their stacks and what dries at
low tide are from LINZ's land laser. Past 23 m it is the estimate again.

**The Aldermen's reefs and dive spots** (McGregor's Reef, Jim's Pin, Stingray
Rock and 42 more) are names read off a hand-drawn dive map: good to 30 m or so,
60 m at worst, and rougher close round the islands. Ten of the reefs and rocks,
McGregor's Reef among them, have since been moved to where photos show the rock
itself, eight of them to within about 3 m. Jim's Pin, Nudibranch Reef, Ironsides and
Gray's Pin don't show in any. A depth beside a name that says "dive map" is that
map's. Len's Reef (9.3 m) is in the 2020 survey.

**Round Motiti**, Tokoroa Shoal, Motunau Patch (Muatai) and Keel Rock have their
names where the 2012 survey found their tops. (Keel Rock is on the only rock there
within a metre of the surface: very likely right, but not proven.)

Four **wrecks** are marked. The survey shows the Taioma on the bottom off Motiti,
17.8 m down at her top. The Rena on Astrolabe Reef and HMS Buffalo off Whitianga
are at published positions, and the Manaia at Slipper Island is only about where
she lies: no survey here shows any of the three.

NIWA's grids are free to use but not open the way LINZ's data is: not for
navigation, not for commercial use, and passed on only under NIWA's own licence
(the map branch's `README.md` has the terms).

Not in it yet: the high protection areas of 2025 round the Aldermen and Slipper
Island, and the Motiti Protection Area, where nothing may be taken (Astrolabe
Reef, Schooner Rocks, Motunau and the reefs by them). Only Mayor Island's marine
reserve is drawn: check DOC's and the regional council's maps before you fish.
Nor has the Coromandel coast a tide of its own: it is Tauranga's everywhere,
which is an hour and more out off Coromandel Harbour.

The map is 323 MB, so it doesn't come with an update of the Pi: the Pi fetches
it by itself the first time it has the internet after one (Ethernet at home),
and keeps it. Of a newer map it fetches only what is new. After that the page needs no internet. Until then it says how far
the fetch has got, and **Get it now** starts it. `journalctl -u tropo-fetch`
says what went wrong if it doesn't come.

- **Moving it:** one finger moves the map, two pinch, turn and slide it, and two
  up or down together tilt it. Double-tap goes closer. On a computer: drag,
  the scroll wheel, the other mouse button to turn and tilt, or the arrow keys,
  **+** and **−**, **[** and **]**, Page Up and Page Down. The buttons on the
  right zoom, show the whole of the place picked again, put north at the top,
  look straight down (**2D**) and go to where you are.
- **A tap** says how deep it is there: on the chart, and now, with the tide.
  **Save as a point** keeps the spot as one of your points of interest.
- **You:** with the radio on its cable and a position out on the water, the map
  goes to it and follows it, about once a second, and says how far down the sea
  floor is under you, your speed and heading. Ashore, as at home, it opens where
  you left it: the button at the bottom right takes it to you. Drag the map, or
  tap the button at the bottom right a second time, and it stops following and
  stays where it is; **Centre** or that button goes back. The button is lit
  while the map follows you. Turned by hand, or with north put at the top, it
  stays that way up; otherwise it turns with your course. When the radio loses
  its position you turn grey and it says since when. Off the map it says how far
  off you are. A **practice trip** shows it all without a radio.
- **Your height** is the water's: chart datum and the tide now, or the ground as
  the laser measured it when you're ashore. The radio's own height isn't used: a
  GPS's is often out by more than the depth of a bay.
- **My points** are the points of interest above: the same ones, on the sea
  floor. Add, change, move and delete them on either map.
- **My track** is where you've been, as a line on the water's surface (and on
  the ground where you were ashore). It is the radio's own track, the one the
  Pi copies over the cable, a day at a time: the same days as on the GPS page,
  those of them that come onto this map. Behind you the line is carried on from
  where the radio says you are, until the Pi has copied that stretch. In
  **Layers**, the **My track** switch shows and hides it, and the line under the
  switch unfolds to the days, each with how far and from when to when.
  **Delete** takes a day off the Pi and asks the radio to delete it too, as on
  the GPS page, after asking; **Delete all days** does that for every day on
  this map and leaves the days that are somewhere else. Waypoints and courses
  stay. A practice trip leaves a line only while it lasts.
- **Layers** turns each part on and off: the seabed's colours and its shading
  (the shading alone is the sea floor's shape in one dark tone between the
  lines; with both off the depth lines, spot depths and names stay, on black),
  the depth lines, spot depths, names, your points, your track, the marine
  reserve where no fishing is allowed, the island's real colours and the
  water's surface.
  **Depth stretch** makes the sea floor look steeper than it is; every number
  stays true. On a phone held upright **Layers** and **My points** open along
  the bottom, and what you were looking at moves up clear of them.
- **Colours**, under the switches: **Dark** (black water and bright lines, as
  the sea-floor map's dark colours), and two for reading it in full sun:
  **Bright** (pale water and dark lines, as a paper chart) and **High contrast**
  (white shallows, black lines a little bolder, black names). The phone keeps
  the one you pick.

The tide is worked out on the phone for any day, from LINZ's tides for
Tauranga, moved to the open coast at Moturiki, the nearest place LINZ gives a
correction for: within 3 minutes and 9 cm of LINZ's own table. Swell and
weather aren't in it. On a slower phone the picture is a little softer while it
moves and sharpens when it stops.

It is **not for navigation**. The ship's depths are good to about 0.2 m, but a
strip along the shore (0.48 km²) was never measured: the map draws a guess there,
with broken lines, and says so. Among the pinnacles only Tūhua Reef, Two Fathom
Reef, Len's Reef and those round Motiti have published names; round Mayor Island
the others are called after the nearest named place, and elsewhere they have only
their depths.
Where it all comes from is in [maps/README.md](maps/README.md).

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
  weather from here needs Tropo from 17 December 2026 on.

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

**Send to everyone** is there while the radio on the cable is one of LilyGO's
(a T-Beam, a T-Deck or a T-Display P4). What you write goes to every one of
those in range, not to one callsign: to `ALL`, three times within a minute, as
nobody's radio answers a message like that. It shows once, under **Everyone**,
with who it is from. Those that others send to `QST` or `CQ`, and APRS
bulletins, are under Everyone as well. The DM-32UV's firmware doesn't have
this yet: it shows only what is for its own callsign.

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
tropo.local or 10.42.0.1, port 8001). Packet stays on while an app is
connected. The radio sends only frames from your callsign, whatever an app
asks. Off by default: at home anyone on your network could reach it.

Connected mode is AX.25 2.2's (modulo 8, 128 bytes a frame, two frames out
at a time to fit the radio's queue), so it works with FBB, BPQ and JNOS BBSs
and nodes, and with other Tropo Pis.

## Voice memos

Messages > **Voice**, with the programming cable in. Record in **Voice Memos** on
the phone, then on the recording tap **⋯ > Save to Files** and pick it in
**Add a recording** (or pick **Take Video** there: the Pi keeps only the
sound). The Pi trims the silence, evens out the level and keeps up to 60 s.
**Say your callsign in it.** Tap a recording to hear it, then send it one of
two ways:

- **As data** (for a Tropo Pi): the recording in Codec2 (**Clear**, 1300
  bit/s, or **Short**, 700 bit/s), sent in packet frames through the radio's
  modem, to a callsign or (left empty) to anyone. Packet goes on for it, and off
  again after (unless you had it on). A 10 s
  memo takes about 30 s on the air in Clear, 20 s in Short. Another Tropo Pi
  with packet on puts it back together and plays it under Messages > Voice,
  with a badge until you've heard it. When the memo was for that station, it asks once
  or twice for any pieces it missed; anyone else plays silence in their place.
- **On FM** (for anyone): the radio plays it on the FM channel it is on, at
  that channel's power, then sends your callsign in Morse. No PTT to hold:
  pick the channel first. The page says whether the radio's channel will take
  it (FM, in an amateur band, one it may transmit on, its time-out long
  enough). It waits up to 30 s for a busy channel to clear. **PTT on the
  radio** or **Stop the memo on FM** stops it. Needs Tropo with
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
2.5 minutes. The radio refuses an FM memo over 2.5 minutes itself.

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

Email over the radio, between two Tropo Pis, each with its DM-32UV: one goes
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
   (Google Account > Security > App passwords) called Tropo Pi.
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

### Power

Each station's Mail page has **Power**, and More > Mail has it again: the
power its radio sends mail at. **The radio's setting** leaves the radio
alone: FM packet and the 70 cm link go at the radio's own Tools > APRS > Power
("As channel" unless you changed it there), DMR data at the power of the
channel the radio is on, and the page says what that comes to now. Or pick a
level: 0.5, 1, 2.5 or 5 W, or full power (8 W on 70 cm, 9 W on 2 m). The Pi
then puts that level on the radio, and takes it off again:

- In the field, as a check-in starts, before its first frame goes. A few
  seconds after its last frame the radio has its own setting back.
- At a home station or a relay, for as long as it answers on its channel.
  Take the radio off the channel or turn **Answer check-ins** off, and its
  own setting comes back.

By FM packet and over the 70 cm link the level goes into the radio's Tools >
APRS > Power, so the radio's own APRS beacons go at it too meanwhile. Over DMR
data it is the power of the channel the radio is on, as the radio's own power
key changes it, so anything else sent on that channel goes at it meanwhile.
The Pi writes down what the radio had before it changes anything: a Pi that
loses power in the middle puts it back when it runs again, and a radio whose
cable came out in the middle gets it back when the cable is in again. And if
you change the power on the radio yourself while mail has it, yours is what
comes back.

Pick the lowest level that gets a check-in through: it is kinder to the
battery and to everyone else on the band. A radio whose Tropo is too old to
take the level keeps its own power, the check-in goes on, and the page says
to update.

### Through a relay

Where the field and home stations can't hear each other, a third Tropo Pi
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

### Over the 70 cm link

A check-in can also go over the 70 cm link ([The 70 cm link](#the-70-cm-link)):
More > Mail, **Check-ins go by**, **70 cm link**, on the field station and on
the home station both. It is the same check-in, turn by turn. Its frames
travel as messages of the link to your other station's radio, so:

- Both radios are on the link's channel (432.650 MHz unless you changed it on
  the radio in Tools > APRS), FM, 25 kHz, instead of on the mail channel.
- The radios find each other by callsign on the link. Each station's SSID
  for mail has to be its radio's own (Tools > APRS > SSID on the radio): the
  field's `ZL1ABC-7` is a radio that calls itself ZL1ABC-7. Where they
  differ, the Mail page and the 70 cm link page say so, and a check-in
  doesn't start.
- The home station keeps its radio in the link's data mode to answer,
  whether the link is on for you there or not (the 70 cm link page says so).
  The field station's radio is in data mode for the check-in alone.
- Not through a relay.
- While a check-in runs, the link's own messages and files wait.

Every frame is acknowledged by the other station's radio, and a burst that
isn't goes again, as every message of the link does; the check-in's own
reports are a second net under that. The price is speed: a piece of an email
is about 3.7 s on the air this way, against 2.1 s as a packet, so a check-in
carries a little under 60% of what it does by packet. The time on the air is kept to
the second whatever has to go again: a frame is given no more of it than the
check-in has left, and a check-in that runs out stops and says so. It hasn't
been on the air yet; FM packet is the proven way.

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

Messages, photos and small files between your two Tropo Pis, each with its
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
40380 on the one behind the other. Tropo's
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

## The 70 cm link

Messages, photos and small files with the stations on the link's channel:
a Tropo Deck (LilyGO T-Deck), a Tropo Beam (T-Beam 1W) or another Tropo Pi
with its DM-32UV. More > **70 cm link**, with the programming cable in.

It hasn't been on the air yet: it is tested against a stand-in for the radio
and, in the firmware's tests, against a stand-in for an FM radio's audio
path. The times below are worked out from the link's timings.

### Which speed

Nobody sets a speed. Every transmission on the link opens with a short
**header** at the link's slowest speed, which every radio on the channel can
hear. The header says who is sending, who it is for, how fast the blocks
after it are, and the **fastest speed the sender's radio has**. The receiver's
acknowledgement names the speed it wants next. So:

| Between | Speed |
|---|---|
| A DM-32UV and anything | 1 kbit/s: FSK through the radio's FM audio path, the one speed an FM radio has. Its headers say so, and nobody sends it anything faster |
| Two LilyGO radios (T-Deck, T-Beam 1W) | LoRa at 0.3 to 2.6 kbit/s when signals are weak, FSK at 4.8, 9.6 or 15 kbit/s when they are strong: they step up and down by themselves. Their owner can add slower weak-signal levels and wider, faster ones (up to 300 kbit/s); a LilyGO radio set to call on one of those isn't heard by a DM-32UV at all |

**Stations heard** lists each station whose header the radio heard, with the
fastest speed it has and when. Tap one to send to it.

### Setting it up

1. On the radio, pick a channel at the link's frequency: **432.650 MHz, FM,
   25 kHz** (a LilyGO radio's first channel). The radio hears the link only
   while it sits on that channel: the page says when it doesn't, and nothing
   is sent until it does.

   432.650 MHz is what New Zealand's band plan keeps for packet and data,
   and it is the default everywhere in Tropo. To use another frequency,
   **The link's channel** on the page shows where the radio has it and
   changes it: **−** and **+** tune 12.5 kHz at a time, the band plan's own
   frequencies are one press each (432.650, 432.575 for APRS and simplex
   data, 432.550 for narrow digital modes), and any other in the 70 cm band
   can be typed. It is the same setting as the radio's Tools > APRS
   Frequency row with Tropo link on, where the knob tunes it. Every radio on
   the link has to be on the same frequency, and the DM-32UV still has to
   sit on a channel there: the page says when the channel isn't the default.
2. Its callsign is the one in Tools > APRS on the radio: every header carries
   it, and the page shows it.
3. **Turn on**. The radio's screen shows DATA: it now takes what is sent to
   its callsign, acknowledges each burst at once, and hands it to the Pi.
   Off again each time the Pi starts, unless **Keep it on after a restart**
   is set.

### Messages, photos and files

Pick **To one callsign** and type it (with its SSID when it has one, like
ZL1ABC-7), or **To everyone**; then a message (600 bytes at most) and **Send**,
which says **Send to everyone** when that is who gets it. **Send a
photo** has the Pi shrink it to WebP first, to the size picked: **Small**
(2.4 KB, about half a minute on the air), **Medium** (5 KB, about a minute)
or **Large** (10 KB, about two minutes). **Send a file** takes any
other file of up to 10 KB. A file goes to one station; a message to everyone
goes once and nobody acknowledges it.

A message travels in **blocks** of 100 bytes, up to 4 to a **burst** (under
5 seconds on the air). After each burst the other radio answers with the
blocks it got, and the ones it didn't go again in the next burst. A station
not heard from yet gets a short first burst.

| It says | Which means |
|---|---|
| Waiting for the radio | it waits its turn on the Pi |
| 40% acknowledged | on its way: the other radio has that much |
| ✓✓ ZL1ABC-7 has it | every block was acknowledged. For a file, **checked**: the other end checks its CRC-32 when it puts it together |
| ✓ Sent to everyone | it went out once |
| Not delivered | with why: nobody acknowledged 6 bursts in a row, the channel stayed busy, the rest wouldn't fit in its time on the air, or you stopped it. **Send again** queues it again |

What comes shows up with its sender's callsign: a message, a picture (tap it
to see it whole) or a file with **Save**. More gets a badge and the Summary a
line under **New** until you have seen it. A file that came is only ever
shown as a picture when its bytes are one's (JPEG, PNG, WebP, GIF);
anything else, whatever its name, is only saved.

**One message or file is never on the air more than 2.5 minutes**, repeats
included: one that couldn't fit even with nothing lost isn't taken, and one
that runs out through repeats stops by itself, *not delivered*. That is why
a file through the DM-32UV is 10 KB at most. Each burst is under 5 seconds,
then the radio listens.

### The law (New Zealand)

The General User Radio Licence for Amateur Radio Operators is what applies,
and how you use the link is yours to answer for. What the link does:

| Condition | How |
|---|---|
| Your callsign | Every burst's header carries the sender's callsign and the one it is for, unencrypted, as the link's published format packs them (six 6-bit characters and the SSID). Whether that identifies your station as your licence asks is for you to judge: a text message with your callsign in it, or APRS on the same channel, says it in plain characters |
| Amateur purposes, nothing for money | Your own messages and files, between amateur stations |
| Nothing encoded to hide its meaning | Nothing is encrypted. The format is published (below, and the firmware's `docs/spec/link-data.md`); a photo is WebP, another file goes as it is |
| No beacons, repeaters or fixed links | A station sends only what you send from its page, and its radio's acknowledgement of a burst addressed to its callsign. Nothing is passed on for anyone |

The link is in the open: anyone with a Tropo radio on the channel can read
it. Pick the frequency from NZART's band plan (More > **Band plans**): one
where digital modes belong.

### The format

The air protocol (the header, the blocks, the speeds, the acknowledgement) is
the same one Kerchunk Deck uses, described in Tropo Deck's `docs/air-link.md`;
what the DM-32UV does with it, and the radio's `LINK` command the Pi drives it
with, are in the Tropo firmware's `docs/spec/link-data.md`. The Pi's side is
`tlink.py` (messages into bursts and back), `radio_tlink.py` (the radio's
command) and `link_store.py` (what the page shows). A message's bytes, by the
type its blocks carry:

| Type | Bytes |
|---|---|
| 5, text | UTF-8 |
| 4, file | `01` (the version), the name's length (1 byte), the name (UTF-8, 60 bytes at most), the content's CRC-32 (4 bytes, little endian), the content |

## A LilyGO radio in the DM-32UV's place

A **T-Beam Supreme** with [Tropo Beam](https://github.com/cheeseoverdose/tropo-deck/blob/main/docs/tbeam-supreme.md)
on it, a **T-Deck** with [Tropo Deck](https://github.com/cheeseoverdose/tropo-deck/blob/main/docs/t-deck.md),
or a **T-Display P4** with [Tropo P4](https://github.com/cheeseoverdose/tropo-deck/blob/t-display-p4/docs/t-display-p4.md),
can be on the Pi's USB instead of the DM-32UV's programming cable: an ordinary
USB cable, one that carries data. The Pi finds it by itself, and the pages speak
of it. None has been tried with a real one yet: they pass the tests with the
radio's own firmware run on a computer (`tests/test_radio_lily_sim.py`).

LilyGO sells the T-Deck with one of two radios inside, for 433 MHz or for 868 and
915 MHz, and nothing on it tells which. It asks once, on its own screen; if nobody
has answered there, its page here has the question at the top.

The T-Beam Supreme and a T-Deck for 868/915 MHz are on another band (865 MHz to
start with, both), so they talk to each other and to nothing else: no DM-32UV and
no 433 MHz board can hear them. The P4 and a T-Deck for 433 MHz are on 70 cm,
where the T-Beam 1W and the DM-32UV are.

**Through a relay:** two radios for 868/915 MHz that can't hear each other reach each other
through a LilyGO T3-S3 that hears both ([Tropo Relay](https://github.com/cheeseoverdose/tropo-deck/blob/main/docs/t3-s3-relay.md)):
positions, messages, texts, files, photos, mail and packets. Nothing is set for it here; it
takes twice as long. The T3-S3 itself can be on the Pi's cable too, for its settings, or as
a radio like the others. It has no GPS.

The P4 has two USB-C sockets. The Pi's cable goes into the one farther from its
headphone socket, which is the one it is flashed by. It charges from there. The P4
starts again once each time the Pi's service opens that port, as Linux puts both of
a port's control lines on for a moment and one of them is the P4's reset; Tropo Tab
on a tablet doesn't do that. A program that holds them on (most serial monitors do)
keeps the P4 from starting at all until it lets go.

| | With one of them |
|---|---|
| GPS | its track, waypoints and courses copied, as the DM-32UV's are; and its satellites, under **GPS > GPS status** |
| The link | run by the radio itself, always on, at the speed each station takes: 15 kbit/s and more. Photos go bigger (6, 20 or 60 KB), files up to what gets there in 2 min 30 s, some 200 KB with a good signal. The page says how much for the station picked. What came while it was off the cable (up to 40 messages) comes when it is plugged in |
| APRS | over the link, on the link's channel: the stations are the LilyGO radios on it |
| Packet radio | over the link too, between stations that each have such a radio |
| Mail | over the link: set More > Mail to it at both stations |
| Weather | the Kestrel's readings go to the radio, and in its beacons if you like |
| Its settings | More > **T-Beam Supreme**, **T-Deck**, **T-Display P4** or **T3-S3 relay**: callsign, frequency, power, levels, beacon, track, and what each has of its own (the T-Beam's replies; which radio is in a T-Deck; the T-Deck's and the P4's screen and sounds; the P4's battery saver; where a relay stands, and its Wi-Fi). The radio checks each one and says what it refused |
| Not | DMR data, SSTV through the cable, voice memos, tuning to satellites, firmware and codeplug: those are a DM-32UV's, and grey with this one |

How the two talk is in the firmware's `docs/cable.md`. The Pi's side is
`radio_lily.py`. Which radio is inside, its name, where its channel may be and the
settings that only it has all come from the radio, so another LilyGO board whose
firmware answers the same way needs nothing here.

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
Tropo that builds clean is a release on GitHub, and the Pi looks
for a new one every hour while it has the internet, checks every file against
the release's checksums, and keeps the newest five and the one on the radio.
**Install** writes it over the programming cable with the radio on and
running Tropo: no keys to hold, only the parts that changed are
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
Pi fetches, not with the radio's firmware: with no build on the Pi yet, the
page says to check for a new one.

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
its weather sources, the sound tones) are the radio's, not the editor's. A
write leaves them as the radio has them, so changing them on the radio while
your edits wait doesn't stop the write, and nothing you set there is undone.

The format is RadioFoundry's open-firmware codeplug, as Tropo's
`docs/spec/open-firmware-cps.md` describes it.

**RadioFoundry's editor** opens RadioFoundry's Codeplug Editor from the newest
build, in a new tab, for what the Pi's doesn't do (CSV and CHIRP files, other
settings). It reads and writes the radio through the Pi's cable, so it works
in Safari on the phone (no Web Serial needed). While it reads or writes, the
cable is the editor's: weather, the GPS copy and packet pause, and carry on
a minute and a half after its last read or write, or when its tab closes
(**Give the cable back** does it at once).

The Pi runs the RadioFoundry tools that come with each build, as root: it
trusts the releases of github.com/cheeseoverdose/tropo as it
trusts the install from GitHub.

## Satellites

**More > Satellites** is the amateur satellites, for the field: what there is to
work, whether it is working, when it passes, and what to set.

- **The list.** About 70 satellites with every mode they have: FM repeaters
  (uplink, downlink, the tone, SO-50's arming tone), linear transponders (both
  passbands, inverting or not, the beacons), digipeaters (the frequency, the
  speed, the alias to go via), and the ones that send pictures, with what
  AMSAT says of each. It is `sat_catalog.json`, written from AMSAT's live
  satellite pages on the date the page shows; an update of the Pi brings a
  newer one. **FM**, **Linear**, **Packet**, **Pictures** and **All** choose
  what is listed. A satellite whose frequencies or tone have changed, or that
  has none here yet, takes **Your own frequencies**.
- **Working?** Each mode carries what [AMSAT's status
  page](https://status.amsat.org) has for the last three days: Working (heard
  since anyone last reported it silent), Mixed reports, Telemetry only, Not
  heard or No reports, with the counts and when it was last heard.
  **Working ones only** hides the rest. A satellite the status page knows that
  the list doesn't is shown too, with its reports. The Pi asks AMSAT's API for
  the counts alone, about once an hour while it has the internet and never
  more often than every 5 minutes, and keeps no operator's callsign or place.
  Satellite status data: AMSAT, https://status.amsat.org (CC BY 4.0).
- **Passes.** For each satellite, its next pass over where you are; open one
  for the next two days' passes, each with its rise, top and set, a sky plot
  (north up, east to the right), whether the satellite is in sunlight, and
  what Doppler does to the frequencies from rise to set. While a satellite is
  up, the page shows where it is and the frequencies to use that moment. The
  place is the radio's GPS fix while it has one, or what you type (a latitude
  and longitude, or a grid locator). The sums are done on the phone
  (`sat.js`: SGP4, the model the elements are made for) with the phone's own
  clock, so they hold in the field with no internet. Geostationary satellites
  aren't worked out.
- **Keplerian elements.** **Update now** fetches AMSAT's daily bulletin
  (`https://www.amsat.org/tle/daily-bulletin.txt`), ARISS's elements for the
  ISS when they are newer, CelesTrak's for a listed satellite the bulletin
  lacks, and the status. The Pi also does it by itself, twice a day, while it
  has the internet. Elements are good for a week or two: the page says how
  old each satellite's are and warns at 14 days. **Elements by hand** takes
  two-line elements pasted from anywhere else.
- **The radio's ten.** The DM-32UV tracks up to ten satellites (the firmware's
  Tools > Satellite: their passes from its own GPS, then the one you pick
  with its downlink, uplink and tone set and both corrected for Doppler as it
  goes). Open a satellite and tap **Add to the radio's ten** on the mode to
  use; **Load into the radio** sends their elements and frequencies through
  the programming cable, replacing what the radio held, and reads them back.
  Only FM modes with both frequencies in the radio's 2 m and 70 cm bands and
  elements under 30 days old can go; the list says why one can't. Load again
  after an update to give the radio the newer elements.
- **Tune the radio to it.** Open a satellite the radio holds and tap **Tune
  the radio to it**. The radio goes to its downlink and uplink with the tone
  set, shows the satellite on its screen, and corrects both frequencies for
  Doppler by itself through the pass, exactly as when you pick the pass on
  its Tools > Satellite. The page shows what the radio is on, as Doppler
  moves it, and whether the satellite is in view. **Stop**, or Back on the
  radio, puts the radio's channel back as it was. A pass picked on the radio
  itself shows on the page the same way. The radio works from its own GPS
  position and clock: until it has a fix it sits on the listed frequencies,
  uncorrected, and the page says so. The Pi doesn't take the radio off its
  channel while a mail check-in, a packet connection, a voice memo, a message
  on the 70 cm link or DMR data is going through it. It needs a Tropo build
  with tracking from the cable (the page says when the radio's is older:
  More > Firmware installs the newest).
- **Tune by itself.** With this on, the Pi watches for the satellites in the
  radio: when one rises on a pass that tops out at or above the **Lowest pass
  to list** (10° unless you change it, under Change the place), the radio
  goes to it, and when it sets, back to the channel it was on. It goes on
  with the page closed. It goes by where and when the radio's GPS says it is
  (no fix, and nothing happens), follows one satellite at a time (the higher
  pass when two are up), waits while something of yours is going through the
  radio, and leaves alone a pass you stopped. A satellite you tuned by hand
  before its pass stays tuned; once it is in view, this ends it when it sets.
  The Pi does these sums itself (`sat_calc.py`: the page's model again) from
  its own copy of the elements. Off unless you turn it on.

What leaves the Pi for this: requests to amsat.org, status.amsat.org,
live.ariss.org and celestrak.org, each saying it comes from Tropo Pi. Nothing
about you or your station is sent. Nothing here transmits: tuning the radio
keys nothing, and the PTT stays yours.

## Weather

More > **Weather station** shows the Kestrel DROP's reading and the bridge.
The radio needs Tools > APRS > **KISS on USB off**, and Kestrel LiNK closed
on your phone (or the bridge stopped on that page, to use LiNK: the DROP talks
to one thing at a time). The Pi's green LED blinks once per reading and
flashes quickly while it looks for the DROP. The weather sentences and
everything else on the cable share it: the Pi takes turns.

What the radio does with the reading is set on the radio:

- **Tools > Weather**: the reading, and where readings may come from. *Cable
  weather* On takes the Pi's (the DROP's); *APRS weather* takes weather
  stations heard on APRS when the cable has none: All, your own callsign's
  only, or Off.
- **Home**: temperature, humidity and pressure above the GPS rows.
- **Tools > APRS > Weather**: what goes out with your beacons. *Comment*
  starts each beacon's comment with the reading (`22.6C 59% 1017hPa`, sea
  level pressure once the radio knows its height). *WX station* also sends a
  proper APRS weather report as your callsign with -13 once you've stood
  still for 3 minutes, at most every 5 minutes. *Off* sends no weather.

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
  second sound card): `sudo tropo-usb` names the radio's cable and the SSTV
  card, as on the shack Pi, so the Pi never opens the others.
- **Logs:** `journalctl -u tropo-pi -u tropo-bridge -u tropo-sstv -u tropo-fetch -u tropo-mail -f`.
- **Tests:** `python3 -m unittest discover -s tests` from the repository's top
  folder: packet radio and DMR data against stand-ins for the radio, two Pis
  talking, the firmware builds and NZART's maps against stand-ins for GitHub and
  nzart.org.nz, the codeplug backups, the codeplug editor and the panel's
  Firmware and Codeplug pages, the shack Pi's choice of cable and sound card
  (tropo-usb), and nanovna-flash against a stand-in for dfu-util.
  With node installed
  they also check the map reads the radio's map files as the radio does. With a Tropo
  firmware checkout beside it (`RFOUNDRY_CHECKOUT=../tropo`, cpsSim
  built) they also drive RadioFoundry's tools against a simulated radio (and
  check the codeplug editor's reading and writing against the radio's own
  reader), and
  with `RFOUNDRY_EDITOR` (the site's build) the Codeplug Editor in a headless
  browser through the Pi.
- **Anyone on the Pi's Wi-Fi can use the panel,** so keep the password to yourself.
  A web page from anywhere else, open on your phone, can't: the Pi takes
  anything that sends, deletes or changes a setting only from its own page.
- **A laptop instead of the Pi** for the weather and the GPS copy:
  `pip install bleak pyserial`, then `python tropo_bridge.py`
  (Windows, macOS or Linux); `--no-drop` for the GPS copy alone. The copy goes
  into `tropo-gps.db` beside it, packet radio's store into
  `tropo-packet.db` (the panel isn't there, so only the messages list is
  copied: `--no-packet` leaves it out). Decode a recording with
  `python sstv_rx.py --file recording.wav`.
- The Pi draws too much for a day in the bush on a power bank; the Pico W is
  the field version of the weather bridge.
