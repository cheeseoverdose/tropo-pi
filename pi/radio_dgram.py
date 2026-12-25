# radio_dgram.py - DMR data through the programming cable, for radio_link.py (the cable's one owner): the firmware's
# DGRAM command (Tropo's data mode: docs/spec/debuglink.md 3.35 and docs/spec/host-dgram.md) and the driver
# that runs dmr_link.py on it.
#
# In data mode the radio is the Pi's DMR data modem on the DMR channel it is on: a datagram handed to it goes to the
# other station's radio as confirmed data (the other radio acknowledges it, or it is tried again, 4 times in all), and
# the radio says how each one ended. It also says how fast it sends them (10 bytes a block at rate 1/2, as the DM-32UV
# does, or 16 at rate 3/4) and how many tries it makes: what dmr_link's air time rests on. While the panel has DMR
# data on, data mode is kept on with a POLL every 2 s (the
# radio ends it 30 s after the last), what the radio has for us is read every quarter second (how ours ended, then the
# datagrams heard), and dmr_link's datagrams go to it, two with it at most (PUT in pieces, then SEND). With DMR data
# off the radio is only asked how it is, every 5 s.

# Mail (mail_link.py) goes this way too when the mail settings say "dmr": its check-in's frames travel as unconfirmed
# datagrams to the other station's radio, two with the radio at a time, and the frames heard go to its Service. While
# a check-in is under way, messages and files wait. A home station that answers check-ins keeps data mode on for
# them, whether DMR data is on for its owner or not.

import collections
import os
import struct
import time

import ax25
import dmr_link
import mail_link

DGRAM = 0x2D
VERSION = 1                 # POLL's first byte: the answers as they are read here
OP_POLL, OP_READ, OP_PUT, OP_SEND = range(4)
ASK_OFF, ASK_ON, ASK_STATUS = range(3)
F_ON, F_CAN_SEND, F_AIR_LEFT = 1, 2, 4
PUT_MAX = 61                # a request's 64 bytes, less the operation and the offset
PAYLOAD_MAX = 568           # the radio's staging buffer: a datagram's payload at most
UNCONFIRMED, LONG_PREAMBLE = 1, 2       # SEND's flags
SEND_QUEUED, SEND_OFF, SEND_BAD, SEND_NOT_OURS, SEND_NO_CALL, SEND_CHANNEL, SEND_FULL, SEND_NO_AIR = range(8)
END_DELIVERED, END_NOT_DELIVERED, END_DROPPED = range(3)
RX_CONFIRMED = 1
CH_OK, CH_NOT_DMR, CH_NOT_SIMPLEX, CH_NOT_AMATEUR, CH_TX_DENIED, CH_PRIVACY = range(6)
CH_WHY = {
    CH_NOT_DMR: "The radio isn't on a DMR channel",
    CH_NOT_SIMPLEX: "This DMR channel goes through a repeater: data goes direct, on one frequency",
    CH_NOT_AMATEUR: "This channel isn't in an amateur band",
    CH_TX_DENIED: "The radio won't transmit on this channel now (receive only, out of band, or the battery)",
    CH_PRIVACY: "This channel has a privacy key, and data is never sent encrypted: use a channel without one",
}
SEND_WHY = {
    SEND_BAD: "the radio didn't take it (too long, or not a radio's DMR ID)",
    SEND_NOT_OURS: "it doesn't begin with the radio's callsign",
    SEND_NO_CALL: "the radio has no callsign: set it in Tools > APRS",
}

POLL_ON_S = 2.0             # data mode on: its keep-alive, and the panel's status
POLL_OFF_S = 5.0            # off: the status alone
READ_S = 0.25               # what the radio has for us, while data mode is on (it keeps two datagrams and 8 ends)
CMDS_S = 0.25               # the panel's commands and settings
FULL_RETRY_S = 0.5          # the radio's queue full: again after this
NO_AIR_RETRY_S = 4.0        # its air time used up: a second of it is back after this
END_WAIT_S = 120.0          # a datagram the radio took and never said the end of: given up
ORPHAN_S = 1.5              # the radio has nothing queued and no end waiting, twice this far apart: ours are gone
CANCELED = 6                # the air queue's reason for one dropped when data mode ended (airqResult_t)
START_S = 10.0              # DMR data turned on: data mode on within this, or it is said why not
MAIL_START_S = 10.0         # a check-in asked for: data mode on within this, or it didn't start
POWER_WAIT_S = 0.05         # mail's frames wait for its power on the radio (radio_power.py): looked at this often


class Unsupported(Exception):
    pass


def decode_poll(d):
    """POLL's reply after the status byte"""
    (version, flags, deny, tx_deny, own_id, rx_hz, tx_hz, ring, queued, ends, longest, heard, lost, taken, delivered,
     failed, air_ms, budget_ms, refill, tries, block, n) = struct.unpack_from("<BBBBIIIHBBHIIIIIIiBBBB", d, 0)
    return {"version": version, "on": bool(flags & F_ON), "can_send": bool(flags & F_CAN_SEND),
            "air_left": bool(flags & F_AIR_LEFT), "deny": deny, "tx_deny": tx_deny, "own_id": own_id, "rx_hz": rx_hz,
            "tx_hz": tx_hz, "ring": ring, "queued": queued, "ends": ends, "max": longest, "heard": heard, "lost": lost,
            "taken": taken, "delivered": delivered, "failed": failed, "air_ms": air_ms, "budget_ms": budget_ms,
            "refill": refill, "tries": tries, "block": block,
            "call": bytes(d[54:54 + n]).decode("ascii", "replace")}


def decode_read(d):
    """READ's reply after the status byte: (ends, datagrams). An end is (tag, how, detail); a datagram is (the
    sender's DMR ID, its port, ours, flags, payload)"""
    ends, dgrams, at = [], [], 2
    for _ in range(d[0]):
        tag, how, detail = struct.unpack_from("<HBB", d, at)
        ends.append((tag, how, detail))
        at += 4
    for _ in range(d[1]):
        src, sport, dport, flags, n = struct.unpack_from("<IHHBH", d, at)
        at += 11
        dgrams.append((src, sport, dport, flags, bytes(d[at:at + n])))
        at += n
    return ends, dgrams


def encode_put(at, data):
    return struct.pack("<BH", OP_PUT, at) + bytes(data)


def encode_send(dst, sport, dport, flags, tag, length):
    return struct.pack("<BIHHBHH", OP_SEND, dst, sport, dport, flags, tag, length)


class Driver:
    """DMR data on the radio that answers on the cable. request(cmd, payload) is radio_link's one request and answer
    (raising its LinkError and NoAnswer); store a dmr_store.Store; status(**kw) the bridge's status file"""

    def __init__(self, request, store, status, log, now=time.monotonic, wall=time.time, link_error=Exception,
                 no_answer=None, mail_dir=None):
        self.request, self.store, self.status, self.log, self.now, self.wall = request, store, status, log, now, wall
        self.link_error, self.no_answer = link_error, no_answer
        self.link = dmr_link.Link(store, now=now, wall=wall, log=log)
        # Mail over DMR data: mail_link's Service for this way, on the same mail store as packet radio's (beside
        # the DMR store, unless mail_dir says where)
        self.mail_out = collections.deque()     # its frames for the air, oldest first
        self.mail_pending = None                # a check-in asked for: data mode coming on, the channel to check
        self.mail = mail_link.Service(self.mail_out.append, mail_dir or os.path.join(
            os.path.dirname(os.path.abspath(store.folder)), "mail"), now=now, wall=wall, log=log, link="dmr",
            frame_air=dmr_link.mail_air_s)
        self.link.on_mail = self._mail_heard
        self.mail_wants = False     # mail has data mode on (a check-in, a home station answering)
        self.power_wait = lambda way: False     # radio_power's: mail's power isn't on the radio yet (frames wait)
        self.user_on = False        # DMR data is on for the owner (the setting), not only for mail
        self.radio = None
        self.supported = None       # None: not asked yet; False: the radio's firmware has no data mode
        self.st = None              # the radio's last POLL
        self.want = False
        self.settings = None
        self.revs = {}
        self.tags = {}              # tag -> (the link's ref, when the radio took it)
        self.tag = 0
        self.refused = None         # (why, when): the radio's last refusal
        self.asked_on = None        # when DMR data was turned on, until data mode is
        self.orphan_since = None    # when the radio first said it has nothing of ours while we wait for ends
        self.last_poll = 0.0
        self.next_poll = self.next_read = self.next_send = self.next_cmds = 0.0
        store.fail_live("The Pi's radio service restarted")
        if not store.settings()["on"]:
            store.fail_queued("DMR data was off")

    # --- the radio found, or gone ---
    def reset(self, radio, features=None):
        """radio_link found the radio (its id, and the features its firmware names) or lost it (None)"""
        if self.radio is not None and radio is None:
            self._lost("The radio stopped answering on the cable")
        self.radio = radio
        self.supported = None if radio is None or features is None or "HOST_DGRAM" in features else False
        self.st = None
        self.next_poll = self.next_read = self.next_send = 0.0
        self._report()

    def _lost(self, why):
        self.tags.clear()
        self.link.stop_all(why)
        self.mail.failed(why)
        self.mail.dropped()
        self.mail_out.clear()
        if self.mail_pending is not None:
            self._mail_refuse(why)

    def busy(self):
        """Something is going or about to: radio_link loops faster"""
        return self.radio is not None and bool(self.st and self.st["on"]) and (
            bool(self.tags) or self.link.busy() or self.mail.busy() or bool(self.mail_out))

    # --- every loop: the panel's commands and settings, the link's timers ---
    def tick(self):
        now = self.now()
        if now >= self.next_cmds:
            self.next_cmds = now + CMDS_S
            revs = self.store.revs()
            if revs.get("settings") != self.revs.get("settings") or self.settings is None:
                self._apply(self.store.settings())
            self.revs = revs
            for kind, arg in self.store.take_cmds():
                self.link.command(kind, arg)
            for kind, arg in self.mail.take_cmds():
                self._mail_command(kind, arg)
            self._want()
        self.link.tick()
        self.mail.tick()
        self._drop_mail()
        self.mail.events()          # its frames' log is packet radio's monitor's: not kept here
        for tag, (ref, t) in list(self.tags.items()):
            if now - t > END_WAIT_S:
                del self.tags[tag]
                self._ended(ref, END_DROPPED, dmr_link.NO_END)

    def _apply(self, s):
        was = self.settings or {}
        self.settings = s
        self.user_on = self.link.enabled = bool(s["on"])
        self._want()
        if s["on"] and not was.get("on"):
            self.asked_on = self.now()
            self.next_poll = 0.0
        if was.get("on") and not s["on"]:
            # The owner's messages and files end; a mail check-in under way goes on, and data mode with it
            self.tags = {tag: v for tag, v in self.tags.items() if v[0][0] == "m"}
            self.link.stop_all("DMR data was turned off")
            self.store.fail_queued("DMR data was turned off")
            self.link.command("test_stop", None)
            self.next_poll = 0.0
        self._report()

    def _want(self):
        """Data mode has to be on: for the owner's DMR data, or for mail (a check-in, or a home station that answers)"""
        self.mail_wants = self.mail.wants_packet()
        self.want = self.user_on or self.mail_pending is not None or self.mail_wants

    def mail_has_radio(self):
        """Mail has the radio now (radio_power.py asks: its power for mail belongs on the radio): data mode is on, on
        a channel that takes data, for a check-in under way or its last frames, or for a home station to answer"""
        return bool(self.st and self.st["on"]) and self.mail.on_channel and (self.mail.busy() or self.mail_wants)

    def _ended(self, ref, how, detail=0):
        """How one the radio took ended: a mail frame's, or one of the link's"""
        if ref[0] != "m":
            self.link.ended(ref, how, detail)
        elif how != END_DELIVERED:
            self.mail.failed("The radio didn't send a frame: " + (
                "the channel stayed busy" if how == END_NOT_DELIVERED else
                dmr_link.DROP_WHY.get(detail, "dropped (%d)" % detail)))
            self._drop_mail()

    # --- mail over DMR data: a check-in asked for on the panel, its frames out and in ---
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
                raise ValueError("The radio's firmware has no DMR data: update Tropo")
            if self.mail.busy() or self.mail_pending is not None:
                raise ValueError("A check-in is under way")
            if self.mail.settings()["role"] != "field":
                raise ValueError("Only the field station checks in (More > Mail)")
            if not (self.settings or {}).get("peer_id"):
                raise ValueError("Set your home station's DMR ID first (More > DMR data, Your other station)")
            if self.link.active is not None or self.tags:
                raise ValueError("A message or a file is going over DMR data: check in when it is done")
            self.mail.calls()
            self.mail_pending = self.now()
            self.next_poll = 0.0
            self.mail.store.put("checkin", {"role": "field", "state": "starting", "step": "Turning DMR data on",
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

    def _mail_go(self, st):
        """Data mode is on: the radio's channel has to take data"""
        if not st["can_send"]:
            return self._mail_refuse(CH_WHY.get(st["deny"], "This channel can't send data") +
                                     ": mail over DMR data needs a DMR simplex channel in the amateur band")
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

    def _mail_heard(self, src, call, frame):
        """A mail frame came: only from our other station's radio, under our own callsign, and not while a message
        or a file of ours is going"""
        if src != (self.settings or {}).get("peer_id") or dmr_link.base(call) != self.link.call:
            return
        if self.link.active is not None and not self.mail.busy():
            return
        try:
            self.mail.receive(ax25.decode(frame))
        except ax25.FrameError:
            pass

    # --- the radio, one thing at a time (radio_link's loop asks due(), then step()) ---
    def due(self, now):
        if self.radio is None or self.supported is False:
            return False
        if now >= self.next_poll or self.link.poll_now:
            return True
        if self.st and self.st["on"]:
            return now >= self.next_read or (now >= self.next_send and self._can_send() and (
                self.link.busy() or bool(self.mail_out)))
        return False

    def _can_send(self):
        return bool(self.st and self.st["on"] and self.st["can_send"]) and len(self.tags) < dmr_link.WINDOW

    def step(self, now):
        """One exchange with the radio (a few requests at most): the most urgent due"""
        try:
            if now >= self.next_poll or self.link.poll_now:
                self._poll(now)
            elif self.st and self.st["on"] and now >= self.next_read:
                self._read(now)
            elif now >= self.next_send and self._can_send():
                self._send(now)
        except Unsupported:
            self.supported = False
            self._lost("The radio's firmware has no DMR data")
            self._report()
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise           # radio_link counts it: three and the radio is gone
            self.log("DMR data:", ex)
            self.next_poll = max(self.next_poll, now + 1.0)
            self.next_read = max(self.next_read, now + 1.0)
            self.next_send = max(self.next_send, now + 1.0)

    def _req(self, payload):
        try:
            return self.request(DGRAM, payload)
        except self.link_error as ex:
            if str(ex) in ("unknown command", "unavailable") and self.supported is None:
                raise Unsupported() from ex
            raise

    def _poll(self, now):
        self.link.poll_now = False
        on = bool(self.st and self.st["on"])
        self._want()
        ask = ASK_ON if self.want else ASK_OFF if on else ASK_STATUS
        try:
            st = decode_poll(self._req(bytes([OP_POLL, ask])))
        except (struct.error, IndexError) as ex:
            raise Unsupported() from ex     # not the answer this was written for: another firmware's
        if st["version"] != VERSION:
            raise Unsupported()
        self.st, self.supported = st, True
        self.next_poll = now + (POLL_ON_S if self.want else POLL_OFF_S)
        self.link.set_radio(st["call"], st["own_id"], st["tries"], st["block"])
        self.mail.set_call(st["call"] or None)
        self.link.air(st["air_ms"])
        if st["on"]:
            self.asked_on = None
            if not on:
                self.next_read = now
            self._orphans(st, now)
            # Mail goes only where data can: a check-in stops if the channel no longer takes it, the home answers
            # only there
            self.mail.channel(st["deny"] == CH_OK)
            self._drop_mail()
            if not st["queued"] and not self.mail_out and not any(v[0][0] == "m" for v in self.tags.values()):
                self.mail.radio_idle()
        else:
            if on or self.tags:
                self._lost("Data mode ended on the radio")      # its own 30 s, or we turned it off
            self.mail.radio_idle()          # nothing more goes: a check-in's last frames went, or never will
        if self.mail_pending is not None:
            if st["on"]:
                self._mail_go(st)
            elif now - self.mail_pending > MAIL_START_S:
                self._mail_refuse("Data mode didn't start on the radio")
        self.last_poll = now
        self._report()

    def _orphans(self, st, now):
        """Ours the radio took before the last POLL, when it has nothing queued and no end waiting: it let data mode
        go meanwhile (its 30 s without a POLL, during a long job on the cable) and dropped them. Said twice, some
        time apart: an end is on its way from the queue to the list for an instant"""
        old = [tag for tag, (_, t) in self.tags.items() if t < self.last_poll]
        if not old or st["queued"] or st["ends"]:
            self.orphan_since = None
        elif self.orphan_since is None:
            self.orphan_since = now
            self.next_poll = min(self.next_poll, now + ORPHAN_S)
        elif now - self.orphan_since >= ORPHAN_S:
            self.orphan_since = None
            for tag in old:
                self._ended(self.tags.pop(tag)[0], END_DROPPED, CANCELED)

    def _read(self, now):
        try:
            ends, dgrams = decode_read(self._req(bytes([OP_READ])))
        except (struct.error, IndexError) as ex:
            raise self.link_error("the radio's answer to READ was cut short") from ex
        for tag, how, detail in ends:
            if tag not in self.tags:
                continue
            # The radio sends them in the order it took them and says their ends in that order: one taken before
            # this and not ended yet never will be (data mode ended on the radio and began again in between)
            for older in list(self.tags):
                if older == tag:
                    break
                self._ended(self.tags.pop(older)[0], END_DROPPED, CANCELED)
            self._ended(self.tags.pop(tag)[0], how, detail)
        for src, sport, dport, flags, payload in dgrams:
            self.link.receive(src, sport, dport, flags, payload)
        self.next_read = now + (0.05 if ends or dgrams else READ_S)
        if ends:
            self.next_send = now

    def _put_send(self, dst, payload, flags):
        """A datagram to the radio, in its pieces: SEND's (result, why), and its tag in self.tag"""
        for at in range(0, len(payload), PUT_MAX):
            self._req(encode_put(at, payload[at:at + PUT_MAX]))
        self.tag = self.tag % 0xFFFF + 1
        while self.tag in self.tags:
            self.tag = self.tag % 0xFFFF + 1
        return tuple(self._req(encode_send(dst, dmr_link.PORT, dmr_link.PORT, flags, self.tag, len(payload)))[:2])

    def _send_mail(self, now):
        """The oldest mail frame, as an unconfirmed datagram to our other station's radio"""
        frame = self.mail_out[0]
        payload = dmr_link.mail_dgram(self.link.call or "", frame)
        dst = (self.settings or {}).get("peer_id") or 0
        if not self.link.call or not dst or len(payload) > PAYLOAD_MAX:
            result, why = SEND_NO_CALL if not self.link.call else SEND_BAD, 0
        else:
            result, why = self._put_send(dst, payload, UNCONFIRMED)
        if result == SEND_QUEUED:
            self.mail_out.popleft()
            self.tags[self.tag] = (("m", frame), now)
            self.mail.sent(frame)
            self.next_send = now
            self.next_read = min(self.next_read, now + 0.1)
        elif result in (SEND_FULL, SEND_NO_AIR):
            self.next_send = now + (FULL_RETRY_S if result == SEND_FULL else NO_AIR_RETRY_S)
        elif result == SEND_OFF:
            self._lost("Data mode ended on the radio")
            self.next_poll = now
        else:
            self.mail_out.popleft()
            text = CH_WHY.get(why, "the channel can't take it") if result == SEND_CHANNEL else \
                SEND_WHY.get(result, "refused (%d)" % result)
            if self.mail.refused(frame, text[0].lower() + text[1:]):
                self._drop_mail()
            self.next_poll = now

    def _send(self, now):
        if self.mail_out:
            if self.power_wait("dmr"):
                self.next_send = now + POWER_WAIT_S     # mail's power isn't on the radio yet: its frames wait
                return
            return self._send_mail(now)
        if self.mail.busy() or self.mail_pending is not None:
            self.next_send = now + READ_S       # a check-in under way: messages and files wait for it
            return
        nxt = self.link.next_dgram()
        if nxt is None:
            self.next_send = now + READ_S
            return
        dst, payload, ref = nxt
        if not 0 < len(payload) <= PAYLOAD_MAX:
            self.link.refused(ref, "it is too long for one datagram")
            return
        result, why = self._put_send(dst, payload, 0)
        if result == SEND_QUEUED:
            self.tags[self.tag] = (ref, now)
            self.link.handed(ref)
            self.next_send = now
            self.next_read = min(self.next_read, now + 0.1)
        elif result in (SEND_FULL, SEND_NO_AIR):
            self.link.unhand(ref)
            self.next_send = now + (FULL_RETRY_S if result == SEND_FULL else NO_AIR_RETRY_S)
            if result == SEND_NO_AIR:
                self._refuse("The radio's air time for data is used up for now: it goes on in a few seconds")
        elif result == SEND_OFF:
            # The radio let data mode go (its 30 s without a POLL, during a long job on the cable): what it had of
            # ours went with it, and it is asked for again at once
            self._lost("Data mode ended on the radio")
            self.next_poll = now
        else:
            text = CH_WHY.get(why, "the channel can't take it") if result == SEND_CHANNEL else \
                SEND_WHY.get(result, "refused (%d)" % result)
            self.link.refused(ref, "The radio didn't send it: " + text[0].lower() + text[1:])
            self._refuse(text)
            self.next_poll = now        # the channel changed, or data mode ended: ask how the radio is

    def _refuse(self, why):
        self.refused = (why, self.wall())
        self._report()

    # --- for the panel ---
    def _report(self):
        st = self.st or {}
        late = self.asked_on is not None and self.now() - self.asked_on > START_S
        self.status(dmr={
            "radio": self.radio is not None, "supported": self.supported, "want": self.want,
            "on": st.get("on", False), "can_send": st.get("can_send", False), "deny": st.get("deny", 0),
            "why": CH_WHY.get(st.get("deny", 0)) if st.get("deny") else None, "tx_deny": st.get("tx_deny", 0),
            "own_id": st.get("own_id", 0), "call": st.get("call") or None, "rx_hz": st.get("rx_hz", 0),
            "tx_hz": st.get("tx_hz", 0), "heard": st.get("heard", 0), "lost": st.get("lost", 0),
            "taken": st.get("taken", 0), "delivered": st.get("delivered", 0), "failed": st.get("failed", 0),
            "air_s": round(st.get("air_ms", 0) / 1000.0, 1), "air_left_s": round(st.get("budget_ms", 0) / 1000.0),
            "tries": self.link.tries, "block": self.link.block, "going": len(self.tags), "late": late,
            "mail": bool(self.want and not self.user_on),   # data mode is on for mail alone
            "refused": self.refused[0] if self.refused and self.wall() - self.refused[1] < 120 else None,
            "updated": self.wall()})
