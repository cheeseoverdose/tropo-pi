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

import struct
import time

import tlink

LINK = 0x2F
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
READ_S = 0.25               # what the radio heard, while data mode is on
READ_BUSY_S = 0.1           # ... while a message is going or coming
CMDS_S = 0.25               # the panel's commands and settings
START_S = 10.0              # the link turned on: data mode on within this, or it is said why not
PEERS_S = 5.0               # the stations heard, kept for the panel this often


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
                 no_answer=None):
        self.request, self.store, self.status, self.log, self.now, self.wall = request, store, status, log, now, wall
        self.link_error, self.no_answer = link_error, no_answer
        self.engine = tlink.Engine(now=now)
        self.radio = None
        self.supported = None       # None: not asked yet; False: the radio's firmware has no link data
        self.st = None              # the radio's last POLL
        self.want = False           # the link is on for the owner (the setting)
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
        if not store.settings()["on"]:
            store.fail_queued("The link was off")

    # --- the radio found, or gone ---
    def reset(self, radio, features=None):
        """radio_link found the radio (its id, and the features its firmware names) or lost it (None)"""
        if self.radio is not None and radio is None:
            self._lost("The radio stopped answering on the cable")
        self.radio = radio
        self.supported = None if radio is None or features is None or FEATURE in features else False
        self.st = None
        self.next_poll = self.next_read = 0.0
        self._report()

    def _lost(self, why):
        self.pending = None
        self.air_serial = None
        self.rx = None
        self.engine.stop_all(why)
        self._events()

    def busy(self):
        """Something is going or coming: radio_link loops faster"""
        return self.radio is not None and bool(self.st and self.st["on"]) and (self.engine.busy() or self.rx is not None)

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
            self._next_message()
        self.engine.tick()
        self._events()

    def _apply(self, s):
        was = self.settings or {}
        self.settings = s
        self.want = bool(s["on"])
        if s["on"] and not was.get("on"):
            self.asked_on = self.now()
            self.next_poll = 0.0
        if was.get("on") and not s["on"]:
            self._lost("The link was turned off")
            self.store.fail_queued("The link was turned off")
            self.next_poll = 0.0
        self._report()

    def _next_message(self):
        """The store's oldest waiting message into the engine, one at a time"""
        if not self.want or self.engine.busy() or not (self.st and self.st["on"]):
            return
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
                _, src, dst, ptype, data, _msg = ev
                self.rx = None
                self._deliver(src, dst, ptype, data)

    def _deliver(self, src, dst, ptype, data):
        to_all = dst == tlink.CALL_ALL
        if ptype == tlink.PT_TEXT:
            text = data.decode("utf-8", "replace")
            self.store.add("in", src, "text", "received", text=("To everyone: " if to_all else "") + text,
                           bytes=len(data), t_done=self.wall())
            self.log("Link: a message from", src)
        elif ptype == tlink.PT_FILE:
            try:
                name, content = tlink.unpack_file(data)
            except ValueError as ex:
                self.store.add("in", src, "file", "failed", name="A file", error=str(ex), t_done=self.wall())
                return
            stem = self.store.save_file(name, content)
            self.store.add("in", src, "file", "received", name=name, bytes=len(content), file=stem, t_done=self.wall(),
                           img=1 if tlink.image_type(content) else 0)
            self.log("Link: a file from", src + ":", name, "(%d bytes)" % len(content))
        # the link's other kinds (APRS frames, mail, waypoints) aren't the Pi's here

    # --- radio_link's turn-taking ---
    def due(self, now):
        if self.radio is None or self.supported is False:
            return False
        if now >= self.next_poll:
            return True
        if self.st and self.st["on"]:
            return now >= self.next_read or self._can_send()
        return False

    def _can_send(self):
        return bool(self.st and self.st["on"] and self.st["on_channel"] and not self.st["queued"]) and \
            self.air_serial is None and (self.pending is not None or self.engine.busy())

    def step(self, now):
        """One exchange with the radio (a few requests at most): the most urgent due"""
        try:
            if now >= self.next_poll:
                self._poll(now)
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
            st = decode_poll(self._req(bytes([OP_POLL, ask])))
        except (struct.error, IndexError) as ex:
            raise Unsupported() from ex     # not the answer this was written for: another firmware's
        if st["version"] != VERSION:
            raise Unsupported()
        self.st, self.supported = st, True
        self.engine.set_call(st["call"])
        self.engine.blocks = max(1, min(st["blocks"], tlink.BURST_BLOCKS))
        if st["on"]:
            self.asked_on = None
            if not on:
                self.next_read = now
            if self.air_serial is not None and st["serial"] != self.air_serial and not st["queued"]:
                self.air_serial = None              # our burst has ended: on the air, or not
                self.engine.burst_result(st["last"] == LAST_SENT)
        elif on or self.air_serial is not None:
            self._lost("The link's data mode ended on the radio")     # its own 30 s, or we turned it off
        self.note = self._why(st, now)
        self.next_poll = now + (POLL_AIR_S if self.air_serial is not None else POLL_ON_S if self.want else POLL_OFF_S)
        self.last_poll = now
        if now >= self.next_peers:
            self.next_peers = now + PEERS_S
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
            "rx": bool(st and st["rx"]), "on_channel": bool(st and st["on_channel"]),
            "hz": st["hz"] if st else None, "call": st["call"] if st else None,
            "top": tlink.level_name(st["top"]) if st else None, "note": self.note,
            "going": self.engine.busy(), "coming": self.rx,
            "counts": {k: st[k] for k in ("headers", "heard_blocks", "bad", "sent", "taken", "acks", "lost")} if st else None,
            "updated": self.wall()})
