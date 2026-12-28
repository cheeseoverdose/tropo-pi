# radio_tlink.py - the 70 cm link's data through the programming cable, for radio_link.py (the cable's one owner): the
# firmware's LINK command (docs/spec/debuglink.md 3.36 and docs/spec/link-data.md) and the driver that runs tlink.py
# on it.
#
# With the link's data mode on, the radio on the cable takes the DATA bursts sent to its callsign on the link's
# channel, acknowledges each at once, and keeps for the Pi every header it hears and those bursts' blocks. While the
# panel has the link on, data mode is kept on with a POLL every 2 s (the radio ends it 30 s after the last), what the
# radio has for us is read every quarter second (faster while a message is going), and tlink's bursts go to it one at
# a time: the blocks PUT into its staging area in pieces, then SEND. The radio says how each burst ended (on the air,
# or not: the channel stayed busy) by moving a counter in its POLL; the other station's acknowledgement comes back as
# a header among the records. With the link off the radio is only asked how it is, every 5 s.
#
# The radio hears what is sent to it only while it sits on the link's channel (FM, 25 kHz): the status says when it
# doesn't, and nothing is sent until it does.
#
# Mail (mail_link.py) goes this way too when the mail settings say "70cm": its check-in's frames travel as messages
# of the link (their kind MAIL), one at a time, each acknowledged by the other station's radio. Data mode is then on
# for mail as well: for a check-in the field asked for, and at a home station that answers. The owner's messages and
# files wait while a check-in is under way.
#
# A LilyGO radio on the cable (radio_lily.py) runs the link itself, on its own channel, whenever it is on: there is no
# data mode to turn on, messages go to it whole and come from it whole, and what it can carry is its own affair.

import collections
import os
import struct
import time

import ax25
import mail_link
import radio_lily
import tlink

LINK = 0x2F
APRS, APRS_OP_SET, APRS_F_LINK_HZ = 0x11, 5, 29   # the radio's APRS settings command: the link's channel, Hz
VERSION = 1                 # POLL's first byte: the answers as they are read here
OP_POLL, OP_READ, OP_PUT, OP_SEND, OP_CANCEL = range(5)
ASK_OFF, ASK_ON, ASK_STATUS = range(3)
F_ON, F_RX, F_ON_CHANNEL, F_QUEUED, F_ACK_DUE = 1, 2, 4, 8, 16
SEND_QUEUED, SEND_OFF, SEND_BAD, SEND_NO_CALL, SEND_BUSY = range(5)
LAST_NONE, LAST_SENT, LAST_FAILED = range(3)
PUT_MAX = 61                # a request's 64 bytes, less the operation and the offset
SLOT = 112                  # a block's place in the radio's staging area
FEATURE = "LINK_DATA"

POLL_ON_S = 2.0             # data mode on: its keep-alive, and the panel's status
POLL_AIR_S = 0.3            # ... while the radio has a burst of ours: how it ended
POLL_OFF_S = 5.0            # off: the status alone
POLL_WHOLE_S = 1.0          # a radio that runs the link itself: whether something came
READ_S = 0.25               # what the radio heard, while data mode is on
READ_BUSY_S = 0.1           # ... while a message is going or coming
CMDS_S = 0.25               # the panel's commands and settings
START_S = 10.0              # the link turned on: data mode on within this, or it is said why not
PEERS_S = 5.0               # the stations heard, kept for the panel this often
MAIL_START_S = 10.0         # a check-in asked for: data mode on within this, or it is refused


class Unsupported(Exception):
    pass


def decode_poll(d):
    """POLL's reply after the status byte"""
    version, flags, hz, ring, last, serial, blocks, cap = struct.unpack_from("<BBIHBBBB", d, 0)
    headers, nblocks, bad, sent, taken, acks, lost = struct.unpack_from("<7I", d, 12)
    top, n = d[40], d[43]
    return {"version": version, "on": bool(flags & F_ON), "rx": bool(flags & F_RX),
            "on_channel": bool(flags & F_ON_CHANNEL), "queued": bool(flags & F_QUEUED),
            "ack_due": bool(flags & F_ACK_DUE), "hz": hz, "ring": ring, "last": last, "serial": serial,
            "blocks": blocks, "cap": cap, "headers": headers, "heard_blocks": nblocks, "bad": bad, "sent": sent,
            "taken": taken, "acks": acks, "lost": lost, "top": top,
            "call": bytes(d[44:44 + n]).decode("ascii", "replace")}


def encode_put(at, data):
    return struct.pack("<BH", OP_PUT, at) + bytes(data)


def encode_send(kind, burst, flags, nblk, blen, dst):
    return bytes([OP_SEND, kind, burst, flags, nblk, blen]) + dst.encode("ascii")


class Driver:
    """The link's data mode on the radio that answers on the cable. request(cmd, payload) is radio_link's one request
    and answer (raising its LinkError and NoAnswer); store a link_store.Store; status(**kw) the bridge's status
    file"""

    def __init__(self, request, store, status, log, now=time.monotonic, wall=time.time, link_error=Exception,
                 no_answer=None, mail_dir=None):
        self.request, self.store, self.status, self.log, self.now, self.wall = request, store, status, log, now, wall
        self.link_error, self.no_answer = link_error, no_answer
        self.engine = tlink.Engine(now=now)
        self.whole = False          # the radio runs the link itself (a LilyGO one): the engine is radio_lily's then
        # Mail over the link: mail_link's Service for this way, on the same mail store as packet radio's (beside the
        # link's store, unless mail_dir says where)
        self.mail_out = collections.deque()     # its frames for the air, oldest first
        self.mail_handles = {}                  # the engine's handle -> (the frame, the air time it was counted as)
        self.mail_pending = None                # a check-in asked for: data mode coming on, the channel to check
        self.mail = mail_link.Service(self.mail_out.append, mail_dir or os.path.join(
            os.path.dirname(os.path.abspath(store.folder)), "mail"), now=now, wall=wall, log=log, link="70cm",
            frame_air=tlink.mail_air_s, frame_s=tlink.MAIL_FRAME_S)
        self.mail_wants = False     # mail has data mode on (a check-in, a home station answering)
        self.power_wait = lambda way: False     # radio_power's: mail's power isn't on the radio yet (frames wait)
        self.user_on = False        # the link is on for the owner (the setting), not only for mail
        self.hz_ask = None          # the link's channel to set on the radio, asked for on the panel
        self.radio = None
        self.supported = None       # None: not asked yet; False: the radio's firmware has no link data
        self.st = None              # the radio's last POLL
        self.want = False           # data mode has to be on: for the owner (the setting), or for mail
        self.settings = None
        self.revs = {}
        self.mids = {}              # the engine's handle -> the store's message id
        self.pending = None         # a burst of the engine's the radio hasn't taken yet
        self.air_serial = None      # the radio's burst counter when it took ours: it moves when the burst has ended
        self.asked_on = None        # when the link was turned on, until data mode is
        self.note = None            # why nothing goes just now, for the panel
        self.rx = None              # a message coming in: {"from", "done", "total"}
        self.last_poll = 0.0
        self.next_poll = self.next_read = self.next_cmds = self.next_peers = 0.0
        self.peers_seen = None
        store.fail_live("The Pi's radio service restarted")
        if not store.settings()["on"] and not store.get("whole"):
            store.fail_queued("The link was off")

    # --- the radio found, or gone ---
    def reset(self, radio, features=None):
        """radio_link found the radio (its id, and the features its firmware names) or lost it (None)"""
        if self.radio is not None and radio is None:
            self._lost("The radio stopped answering on the cable")
        self.radio = radio
        whole = radio is not None and radio_lily.FEATURE_LINK in (features or [])
        if whole or self.whole:
            self.engine = radio_lily.Engine(self.now, self.link_error, self.no_answer) if whole else tlink.Engine(now=self.now)
        self.whole = whole
        if radio is not None and bool(self.store.get("whole")) != whole:
            self.store.put("whole", whole)      # (what is written while that radio is away waits for it)
            if not whole and not self.store.settings()["on"]:
                self.store.fail_queued("The link was off")
        self.supported = None if radio is None or features is None or FEATURE in features or whole else False
        self.st = None
        if self.settings is not None:
            self._on(self.settings)
        self.next_poll = self.next_read = 0.0
        self._report()

    def _lost(self, why):
        self.pending = None
        self.air_serial = None
        self.rx = None
        self.mail_handles.clear()       # (the engine's stop below says nothing more of them)
        self.mail.failed(why)
        self.mail.dropped()
        self.mail_out.clear()
        if self.mail_pending is not None:
            self._mail_refuse(why)
        self.engine.stop_all(why)
        self._events()

    def busy(self):
        """Something is going or coming: radio_link loops faster"""
        return self.radio is not None and bool(self.st and self.st["on"]) and (
            self.engine.busy() or self.rx is not None or self.mail.busy() or bool(self.mail_out) or
            (self.whole and self.engine.held > 0))

    # --- every loop: the panel's commands and settings, the link's timers, the next message ---
    def tick(self):
        now = self.now()
        if now >= self.next_cmds:
            self.next_cmds = now + CMDS_S
            revs = self.store.revs()
            if revs.get("settings") != self.revs.get("settings") or self.settings is None:
                self._apply(self.store.settings())
            self.revs = revs
            for kind, arg in self.store.take_cmds():
                if kind == "stop":
                    for handle, mid in list(self.mids.items()):
                        if mid == arg:
                            self.engine.cancel(handle, "Stopped")
                elif kind == "hz":
                    self.hz_ask = int(arg)      # the radio is told at its next turn (step)
                elif kind == "seen" and self.whole:
                    self.engine.seen = True     # what came has been looked at: the radio needn't say so any more
            for kind, arg in self.mail.take_cmds():
                self._mail_command(kind, arg)
            self._want()
            self._next_message()
        self.engine.tick()
        self.mail.tick()
        self._drop_mail()
        self.mail.events()          # its frames' log is packet radio's monitor's: not kept here
        self._events()

    def _on(self, s):
        """The link is on for the owner: as set, or because the radio on the cable is always on it"""
        self.user_on = bool(s["on"]) or self.whole
        self._want()

    def _apply(self, s):
        was = self.settings or {}
        self.settings = s
        self._on(s)
        if self.whole:
            self._report()
            return
        if s["on"] and not was.get("on"):
            self.asked_on = self.now()
            self.next_poll = 0.0
        if was.get("on") and not s["on"]:
            # The owner's messages and files end; a mail check-in under way goes on, and data mode with it
            for handle in list(self.mids):
                self.engine.cancel(handle, "The link was turned off")
            self.rx = None
            self._events()
            self.store.fail_queued("The link was turned off")
            self.next_poll = 0.0
        self._report()

    def _want(self):
        """Data mode has to be on: for the owner's link, or for mail (a check-in, or a home station that answers)"""
        self.mail_wants = self.mail.wants_packet()
        self.want = self.user_on or self.mail_pending is not None or self.mail_wants

    def mail_has_radio(self):
        """Mail has the radio now (radio_power.py asks: its power for mail belongs on the radio): the link's data mode
        is on, on the link's channel, for a check-in under way or its last frames, or for a home station to answer"""
        return bool(self.st and self.st["on"]) and self.mail.on_channel and (self.mail.busy() or self.mail_wants)

    # --- mail over the link: a check-in asked for on the panel, its frames out and in ---
    def _mail_command(self, kind, arg):
        if kind == "cancel":
            self.mail_pending = None
            self.mail.cancel()
            self._drop_mail()
            return
        if kind != "checkin":
            return
        try:
            if self.radio is None:
                raise ValueError("The radio isn't answering on the programming cable")
            if self.supported is False:
                raise ValueError("The radio's firmware has no data over the 70 cm link: update Tropo")
            if self.mail.busy() or self.mail_pending is not None:
                raise ValueError("A check-in is under way")
            if self.mail.settings()["role"] != "field":
                raise ValueError("Only the field station checks in (More > Mail)")
            if self.mids or self.rx is not None:
                raise ValueError("A message or a file is going over the link: check in when it is done")
            self.mail.calls()
            self.mail_pending = self.now()
            self.next_poll = 0.0
            self.mail.store.put("checkin", {"role": "field", "state": "starting", "step": "Turning the link on",
                                            "t0": self.wall(), "at": self.wall(), "tx_s": 0,
                                            "budget": self.mail.settings()["checkin_s"]}, bump="checkin")
        except (ValueError, ax25.FrameError) as ex:
            self._mail_refuse(str(ex))

    def _mail_refuse(self, why):
        self.mail_pending = None
        if why and self.mail.store is not None:
            self.mail.store.put("checkin", {"role": "field", "state": "failed", "step": why, "error": why,
                                            "t": self.wall(), "t0": self.wall()}, bump="checkin")
            self.mail.store.put("last_checkin", {"role": "field", "state": "failed", "error": why, "t": self.wall()})

    def _mail_mismatch(self, st):
        """The radios find each other by callsign on the link: what is wrong when this station's callsign for mail
        isn't its radio's own, in words; None when it is, or when mail doesn't go this way"""
        try:
            if not st["call"] or not self.mail.active():
                return None
            me, _them = self.mail.calls()
        except (ValueError, ax25.FrameError):
            return None
        mine = ax25.call_text(*me)
        if tlink.norm_call(mine) == tlink.norm_call(st["call"]):
            return None
        return ("Mail over the 70 cm link: this station's SSID for mail makes it %s, but its radio is %s. Give "
                "them the same SSID (More > Mail, or the radio's Tools > APRS > SSID)" % (mine, st["call"]))

    def _mail_go(self, st):
        """Data mode is on: the radio has to have its callsign, the one mail uses, and be on the link's channel"""
        why = self._why(st, self.now()) or self._mail_mismatch(st)
        if why:
            return self._mail_refuse(why)
        self.mail_pending = None
        try:
            self.mail.start()
        except (ValueError, ax25.FrameError) as ex:
            if not self.mail.busy():
                self._mail_refuse(str(ex))

    def _drop_mail(self):
        """Mail frames still waiting here for a check-in that ended: out of the queue"""
        d = self.mail.dropped()
        if d:
            keep = [f for f in self.mail_out if f not in d]
            self.mail_out.clear()
            self.mail_out.extend(keep)
            for handle, (frame, _air) in list(self.mail_handles.items()):
                if frame in d:
                    del self.mail_handles[handle]
                    self.engine.cancel(handle, "The check-in ended")

    def _next_mail(self):
        """The oldest mail frame into the engine, as a message of the link to the station it is addressed to"""
        frame = self.mail_out.popleft()
        counted = tlink.mail_air_s(len(frame))
        try:
            dst = ax25.call_text(*ax25.decode(frame).dst[:2])
            # On the air no longer than it was counted for and the check-in still has: a burst sent again and again
            # can't take the check-in past its time
            handle = self.engine.send(dst, tlink.PT_MAIL, frame, air_max=counted + self.mail.air_left())
        except (ValueError, ax25.FrameError) as ex:
            if self.mail.refused(frame, str(ex)[:1].lower() + str(ex)[1:]):
                self._drop_mail()
            return
        self.mail_handles[handle] = (frame, counted)

    def _mail_ended(self, handle, state, error, air):
        """A mail frame's message of the link ended: acknowledged by the other radio, or not"""
        frame, counted = self.mail_handles.pop(handle)
        self.mail.air_extra(air - counted)      # a burst sent again: on the air longer than the frame was counted
        if state == tlink.FAILED:
            self.mail.failed("The check-in's time on the air ran out: bursts had to be sent again"
                             if error == tlink.OUT_OF_AIR else
                             "The other station's radio didn't acknowledge on the 70 cm link" +
                             (": " + error if error else ""))
            self._drop_mail()
            return
        self.mail.sent(frame)
        if not self.mail_out and not self.mail_handles:
            self.mail.radio_idle()              # this turn's frames are all there

    def _mail_heard(self, frame):
        """A mail frame came over the link: only while mail goes this way, and not while a message or a file of ours
        is going (the service checks whose check-in it is)"""
        if not self.mail.active() or (self.mids and not self.mail.busy()):
            return
        try:
            self.mail.receive(ax25.decode(frame))
        except ax25.FrameError:
            pass

    def _next_message(self):
        """The oldest waiting into the engine, one at a time: a mail frame first, then the store's messages"""
        if self.engine.busy() or not (self.st and self.st["on"]):
            return
        if self.mail_out:
            if self.power_wait("70cm"):
                return              # mail's power isn't on the radio yet: its frames wait (asked again next look)
            return self._next_mail()
        if not self.user_on or self.mail.busy() or self.mail_pending is not None:
            return                  # a check-in under way: messages and files wait for it
        m = self.store.next_out()
        if m is None:
            return
        try:
            if m["kind"] == "file":
                with open(self.store.path(m["file"]), "rb") as f:
                    data, ptype = tlink.pack_file(m["name"], f.read()), tlink.PT_FILE
            else:
                data, ptype = (m["text"] or "").encode("utf-8"), tlink.PT_TEXT
            handle = self.engine.send(m["peer"], ptype, data)
        except (OSError, ValueError) as ex:
            self.store.set(m["id"], state="failed", error=str(ex), t_done=self.wall())
            return
        self.mids[handle] = m["id"]
        self.store.set(m["id"], state="sending", done=0, total=len(data), air_ms=0)

    def _events(self):
        for ev in self.engine.events():
            if ev[0] == "progress":
                _, handle, state, done, total, error, air = ev
                if handle in self.mail_handles:
                    if state in (tlink.DELIVERED, tlink.SENT, tlink.FAILED):
                        self._mail_ended(handle, state, error, air)
                    continue
                mid = self.mids.get(handle)
                if mid is None:
                    continue
                if state in (tlink.DELIVERED, tlink.SENT, tlink.FAILED):
                    del self.mids[handle]
                    self.store.set(mid, state=state, done=done, error=error, t_done=self.wall(), air_ms=round(air * 1000))
                    self.log("Link:", "message %d" % mid, state + (": " + error if error else ""))
                else:
                    self.store.set(mid, state="sending", done=done, air_ms=round(air * 1000))
            elif ev[0] == "receiving":
                _, src, _msg, done, total, _ptype = ev
                self.rx = {"from": src, "done": done, "total": total, "t": self.wall()}
            elif ev[0] == "deliver":
                _, src, dst, ptype, data = ev[:5]
                self.rx = None
                self._deliver(src, dst, ptype, data, ev[6] if len(ev) > 6 else 0)

    def _deliver(self, src, dst, ptype, data, age=0):
        """age: how long ago it came, for one that waited on the radio"""
        to_all = dst == tlink.CALL_ALL
        came = {"t": self.wall() - age} if age else {}
        if ptype == tlink.PT_TEXT:
            text = data.decode("utf-8", "replace")
            self.store.add("in", src, "text", "received", text=("To everyone: " if to_all else "") + text,
                           bytes=len(data), t_done=self.wall(), **came)
            self.log("Link: a message from", src)
        elif ptype == tlink.PT_FILE:
            try:
                name, content = tlink.unpack_file(data)
            except ValueError as ex:
                self.store.add("in", src, "file", "failed", name="A file", error=str(ex), t_done=self.wall())
                return
            stem = self.store.save_file(name, content)
            self.store.add("in", src, "file", "received", name=name, bytes=len(content), file=stem, t_done=self.wall(),
                           img=1 if tlink.image_type(content) else 0, **came)
            self.log("Link: a file from", src + ":", name, "(%d bytes)" % len(content))
        elif ptype == tlink.PT_MAIL:
            self._mail_heard(data)
        # the link's other kinds (APRS frames, waypoints) aren't the Pi's here

    # --- radio_link's turn-taking ---
    def due(self, now):
        if self.radio is None or self.supported is False:
            return False
        if now >= self.next_poll or self.hz_ask is not None:
            return True
        if self.whole:
            return self.st is not None and self.engine.due(now)
        if self.st and self.st["on"]:
            return now >= self.next_read or self._can_send()
        return False

    def _can_send(self):
        return bool(self.st and self.st["on"] and self.st["on_channel"] and not self.st["queued"]) and \
            self.air_serial is None and (self.pending is not None or self.engine.busy())

    def step(self, now):
        """One exchange with the radio (a few requests at most): the most urgent due"""
        try:
            if self.hz_ask is not None:
                self._set_hz(now)
            elif now >= self.next_poll:
                self._poll(now)
            elif self.whole:
                self.engine.step(now, self._req)
                self._events()
                if self.rx is not None and self.wall() - self.rx["t"] > 30:
                    self.rx = None          # it stopped coming
                self._report()
            elif self.st and self.st["on"] and now >= self.next_read:
                self._read(now)
            elif self._can_send():
                self._send(now)
        except Unsupported:
            self.supported = False
            self._lost("The radio's firmware has no data over the link")
            self._report()
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise           # radio_link counts it: three and the radio is gone
            self.log("Link:", ex)
            self.next_poll = max(self.next_poll, now + 1.0)
            self.next_read = max(self.next_read, now + 1.0)

    def _set_hz(self, now):
        """The link's channel set on the radio (its Tools > APRS Frequency row with Tropo link on), as the panel
        asked: not while something is going. The next POLL says where it is"""
        hz, self.hz_ask = self.hz_ask, None
        if self.engine.busy() or self.mail.busy() or self.rx is not None:
            self.log("Link: the channel stays while something is going")
            return
        try:
            self.request(APRS, struct.pack("<BBI", APRS_OP_SET, APRS_F_LINK_HZ, hz))
            self.log("Link: the channel is %.4f MHz" % (hz / 1e6))
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise
            self.log("Link: the radio didn't take the channel:", ex)
        self.next_poll = now

    def _req(self, payload):
        try:
            return self.request(LINK, payload)
        except self.link_error as ex:
            if str(ex) in ("unknown command", "unavailable") and self.supported is None:
                raise Unsupported() from ex
            raise

    def _poll(self, now):
        on = bool(self.st and self.st["on"])
        ask = ASK_ON if self.want else ASK_OFF if on else ASK_STATUS
        try:
            d = self._req(bytes([OP_POLL, ask]))
            st = decode_poll(d)
            if self.whole:
                held, _going, coming = d[44 + d[43]:47 + d[43]]
                self.engine.polled(held, coming)
        except (struct.error, IndexError, ValueError) as ex:
            raise Unsupported() from ex     # not the answer this was written for: another firmware's
        if st["version"] != VERSION:
            raise Unsupported()
        self.st, self.supported = st, True
        self.engine.set_call(st["call"])
        self.mail.set_call(st["call"] or None)
        self.engine.blocks = max(1, min(st["blocks"], tlink.BURST_BLOCKS))
        if st["on"]:
            self.asked_on = None
            if not on:
                self.next_read = now
            if self.whole:
                pass                                # it says how each message went itself
            elif self.air_serial is not None and st["serial"] != self.air_serial and not st["queued"]:
                self.air_serial = None              # our burst has ended: on the air, or not
                self.engine.burst_result(st["last"] == LAST_SENT)
            # Mail goes only on the link's channel: a check-in stops if the radio leaves it, the home answers only there
            self.mail.channel(bool(st["on_channel"]))
            self._drop_mail()
        else:
            if on or self.air_serial is not None:
                self._lost("The radio was turned off" if self.whole else
                           "The link's data mode ended on the radio")     # its own 30 s, or we turned it off
            self.mail.radio_idle()          # nothing more goes: a check-in's last frames went, or never will
        if self.mail_pending is not None:
            if st["on"]:
                self._mail_go(st)
            elif now - self.mail_pending > MAIL_START_S:
                self._mail_refuse("The link's data mode didn't start on the radio")
        self.note = self._why(st, now) or self._mail_mismatch(st)
        self.next_poll = now + (POLL_WHOLE_S if self.whole else POLL_AIR_S if self.air_serial is not None else
                                POLL_ON_S if self.want else POLL_OFF_S)
        self.last_poll = now
        if now >= self.next_peers:
            self.next_peers = now + (1.0 if self.whole else PEERS_S)    # (the engine there asks the radio, every so often)
            peers = self.engine.peer_list()
            seen = [(p["call"], p["top"], p["age"] // 30) for p in peers]
            if seen != self.peers_seen:
                self.peers_seen = seen
                self.store.set_peers(peers)
        self._report()

    def _why(self, st, now):
        """What keeps messages from going just now, in words for the panel (None: nothing does)"""
        if not self.want:
            return None
        if self.whole:
            return "The radio has no callsign: set it in its settings" if not st["call"] else \
                "The radio is turned off, or in CW: turn it on in its settings" if not st["on"] else None
        if not st["on"]:
            return "The radio hasn't turned the link on" if self.asked_on is not None and \
                now - self.asked_on > START_S else None
        if not st["call"]:
            return "The radio has no callsign: set it on the radio in Tools > APRS"
        if not st["on_channel"]:
            return "Put the radio on the link's channel: %.3f MHz, FM, 25 kHz" % (st["hz"] / 1e6)
        return None

    def _read(self, now):
        d = self._req(bytes([OP_READ]))
        try:
            recs = tlink.parse_records(d)
        except IndexError as ex:
            raise Unsupported() from ex
        self.engine.records(recs)
        self._events()
        self.next_read = now + (READ_BUSY_S if recs or self.engine.busy() or self.rx is not None else READ_S)
        if self.rx is not None and self.wall() - self.rx["t"] > 30:
            self.rx = None          # it stopped coming

    def _send(self, now):
        b = self.pending or self.engine.next_burst()
        if b is None:
            return
        self.pending = b
        for i, slot in enumerate(b["slots"]):
            for at in range(0, len(slot), PUT_MAX):
                self._req(encode_put(i * SLOT + at, slot[at:at + PUT_MAX]))
        r = self._req(encode_send(b["kind"], b["no"], b["flags"], len(b["slots"]), b["blen"], b["dst"]))
        result = r[0] if r else SEND_BAD
        if result == SEND_QUEUED:
            self.pending = None
            self.air_serial = self.st["serial"]
            self.engine.burst_taken()
            self.next_poll = now + POLL_AIR_S
            self.next_read = now + READ_BUSY_S
        elif result == SEND_BUSY:
            self.next_poll = now        # its last burst is still there: ask how it stands, then again
        elif result == SEND_OFF:
            self.pending = None
            self._lost("The link's data mode ended on the radio")
            self.next_poll = now
        else:
            self.pending = None
            self.engine.burst_refused("The radio has no callsign: set it on the radio in Tools > APRS"
                                      if result == SEND_NO_CALL else "The radio didn't take the burst")
            self._events()

    def _report(self):
        st = self.st
        self.status(link={
            "radio": self.radio is not None, "supported": self.supported, "on": bool(st and st["on"]),
            "want": self.want,
            "mail": bool(self.want and not self.user_on),       # data mode is on for mail alone
            "rx": bool(st and st["rx"]), "on_channel": bool(st and st["on_channel"]),
            "hz": st["hz"] if st else None, "call": st["call"] if st else None,
            "top": tlink.level_name(st["top"]) if st else None, "note": self.note,
            # it runs the link itself, always; and then how big a file each station would take from it now
            "whole": self.whole, "fits": dict(self.engine.fits, **{"": self.engine.fits_new}) if self.whole else None,
            "going": self.engine.busy(), "coming": self.rx,
            "counts": {k: st[k] for k in ("headers", "heard_blocks", "bad", "sent", "taken", "acks", "lost")} if st else None,
            "updated": self.wall()})
