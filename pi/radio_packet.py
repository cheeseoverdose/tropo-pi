# radio_packet.py - packet radio through the programming cable, for radio_link.py (the cable's one owner): the
# firmware's PKT command (Tropo, docs/spec/debuglink.md 3.33 and docs/spec/packet.md), and the driver that
# runs packet.py's engine on it.
#
# While the panel has packet on, packet mode is kept on with a POLL every 2 s (the radio ends it 30 s after the last),
# the frames the radio hears are read every quarter second and handed to the engine, and the engine's go out a piece
# at a time (PUT, then SEND). With packet off the radio is only asked how it is every 4 s. Either way the radio's APRS
# messages list is copied whenever its serial moves (packet_store.py keeps the history), and ours, queued on the panel,
# go to the radio one at a time (MSG_SEND), each once it has finished with the one before. Optionally the radio is also
# a KISS TNC for apps on the Pi's networks (TCP port 8001): they get every frame heard, and theirs go out like ours.

import collections
import os
import selectors
import socket
import struct
import threading
import time

import mail_link
import packet
import radio_aprs
import radio_lily
import voice_memo

PKT = 0x2B
OP_POLL, OP_READ, OP_PUT, OP_SEND, OP_MSGS, OP_MSG_SEND, OP_MSG_READ, OP_MSG_DEL = range(8)
ASK_OFF, ASK_ON, ASK_STATUS = range(3)
F_ON, F_KISS, F_RX, F_NARROW, F_SENDING, F_MSG_PENDING, F_CAN_SEND = 1, 2, 4, 8, 16, 32, 64
PUT_MAX = 61                # a request's 64 bytes, less the operation and the offset
FRAME_MIN, FRAME_MAX = 15, 328   # two addresses and a control byte; the radio's staging buffer
SEND_FULL = 6
SEND_RESULT = {1: "packet mode is off on the radio", 2: "it isn't an AX.25 frame", 3: "it isn't from our callsign",
               4: "the radio has no callsign (Tools > APRS)", 5: "this channel can't send packet: pick an FM simplex "
               "channel in the amateur band that the radio may transmit on"}
MSG_STATE = {0: "in", 1: "sending", 2: "delivered", 3: "sent", 4: "failed", 5: "rejected"}
MSG_ACK, MSG_POSITION = 1, 2
KISS_PORT = 8001

POLL_ON_S = 2.0             # packet mode on: its keep-alive, and the panel's status
POLL_OFF_S = 4.0            # off: the status alone, for the APRS messages list's serial
READ_S = 0.25               # frames heard, while packet mode is on (the radio keeps 512 bytes of them)
CMDS_S = 0.25               # the panel's commands and settings
FULL_RETRY_S = 0.5          # the radio's queue full: the frame again after this
REFUSED_SAY_S = 60.0        # a refusal said on the terminal at most this often
MAIL_START_S = 12.0         # a check-in asked for: packet mode on within this, or it doesn't start
MAIL_HZ = 2500              # the radio on the mail channel: its frequency within this


class Unsupported(Exception):
    pass


def decode_poll(d):
    (version, flags, rx_hz, tx_hz, ring, queued, tokens, rx, tx, dropped, lost, serial, n) = \
        struct.unpack_from("<BBIIHBBIIIIIB", d, 0)
    return {"version": version, "on": bool(flags & F_ON), "kiss": bool(flags & F_KISS), "rx": bool(flags & F_RX),
            "narrow": bool(flags & F_NARROW), "sending": bool(flags & F_SENDING),
            "msg_pending": bool(flags & F_MSG_PENDING), "can_send": bool(flags & F_CAN_SEND), "rx_hz": rx_hz,
            "tx_hz": tx_hz, "ring": ring, "queued": queued, "tokens": tokens, "heard": rx, "sent": tx,
            "dropped": dropped, "lost": lost, "serial": serial, "call": d[35:35 + n].decode("ascii", "replace")}


def decode_read(d):
    frames, at = [], 1
    for _ in range(d[0]):
        n = d[at] | d[at + 1] << 8
        frames.append(bytes(d[at + 2:at + 2 + n]))
        at += 2 + n
    return frames


def decode_msgs(d):
    """The radio's messages list, newest first: index (its place, for MSG_READ and MSG_DEL), state, read, all (it is to
    everyone), ms (the radio's clock: with the index, which entry), age (s), station, msgno, text"""
    out, at = [], 1
    for i in range(d[0]):
        state, marks, ms, age = struct.unpack_from("<BBII", d, at)
        at += 10
        fields = []
        for _ in range(3):
            n = d[at]
            fields.append(d[at + 1:at + 1 + n].decode("latin-1"))
            at += 1 + n
        out.append({"index": i, "state": state, "state_name": MSG_STATE.get(state, "unknown"), "read": marks & 1, "all": bool(marks & 2), "ms": ms,
                    "age": age, "station": fields[0], "msgno": fields[1], "text": fields[2]})
    return out


def kiss_encode(frame):
    body = bytes(frame).replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0\x00" + body + b"\xc0"


def kiss_frames(buf):
    """Data frames out of a KISS byte stream: (frames, what is left of buf)"""
    frames = []
    while True:
        start = buf.find(b"\xc0")
        if start < 0:
            return frames, b""
        end = buf.find(b"\xc0", start + 1)
        if end < 0:
            return frames, buf[start:]
        body = buf[start + 1:end].replace(b"\xdb\xdc", b"\xc0").replace(b"\xdb\xdd", b"\xdb")
        buf = buf[end:]
        if len(body) > 1 and body[0] & 0x0F == 0:      # port 0 (or any), command 0: a data frame
            frames.append(body[1:])


class KissServer(threading.Thread):
    """The radio as a KISS TNC on TCP for apps on the Pi's networks: each gets every frame heard, and its frames go
    out through the radio like the engine's (the radio sends only frames from our callsign)"""

    def __init__(self, out, log, port=KISS_PORT, host=""):
        super().__init__(daemon=True, name="kiss")
        self.out, self.log = out, log
        self.sel = selectors.DefaultSelector()
        self.srv = socket.create_server((host, port), reuse_port=False)
        self.srv.setblocking(False)
        self.sel.register(self.srv, selectors.EVENT_READ)
        self.clients = {}           # socket -> what came in, not yet a whole frame
        self.lock = threading.Lock()
        self.running = True

    def run(self):
        while self.running:
            for key, _ in self.sel.select(0.25):
                s = key.fileobj
                if s is self.srv:
                    try:
                        c, addr = self.srv.accept()
                    except OSError:
                        continue
                    c.setblocking(False)
                    c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    with self.lock:
                        self.clients[c] = b""
                    self.sel.register(c, selectors.EVENT_READ)
                    self.log("KISS: %s:%d connected" % addr[:2])
                    continue
                try:
                    data = s.recv(4096)
                except (BlockingIOError, InterruptedError):
                    continue
                except OSError:
                    data = b""
                if not data:
                    self._drop(s)
                    continue
                with self.lock:
                    frames, self.clients[s] = kiss_frames(self.clients.get(s, b"") + data)
                for f in frames:
                    if FRAME_MIN <= len(f) <= FRAME_MAX:
                        self.out.append(f)
        for c in list(self.clients):
            self._drop(c)
        self.sel.unregister(self.srv)
        self.srv.close()

    def _drop(self, s):
        with self.lock:
            self.clients.pop(s, None)
        try:
            self.sel.unregister(s)
        except (KeyError, ValueError):
            pass
        s.close()
        self.log("KISS: an app disconnected")

    def count(self):
        with self.lock:
            return len(self.clients)

    def broadcast(self, frame):
        data = kiss_encode(frame)
        with self.lock:
            clients = list(self.clients)
        for c in clients:
            try:
                if c.send(data) != len(data):
                    raise OSError("behind")
            except OSError:     # an app that doesn't read what it's sent: its thread drops it
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def stop(self):
        """Closes the port within a quarter second (its own thread)"""
        self.running = False


class Driver:
    """Packet radio on the radio that answers on the cable. request(cmd, payload) is radio_link's one request and
    answer (raising its LinkError and NoAnswer); store a packet_store.Store; status(**kw) the bridge's status file"""

    def __init__(self, request, store, status, log, now=time.monotonic, link_error=Exception, no_answer=None,
                 kiss_port=KISS_PORT, wall=time.time, memo_dir=None, mail_dir=None):
        self.request, self.store, self.status, self.log, self.now, self.wall = request, store, status, log, now, wall
        self.link_error, self.no_answer, self.kiss_port = link_error, no_answer, kiss_port
        self.out = collections.deque()      # frames for the air, oldest first: the engine's, a KISS app's, memos'
        self.engine = packet.Engine(self.out.append, now=now, mail=store)
        # Voice memos as packet data (voice_memo.py): the recordings, and the memos heard, kept in memo_dir
        self.memo_dir = memo_dir or os.path.join(os.environ.get("TROPO_DATA", "/var/lib/tropo-pi"), "memos")
        self.memos = voice_memo.Service(self.out.append, store, self.memo_dir, now=now, wall=wall, log=log)
        self.engine.memo_rx = self.memos.receive
        # Mail between the field station and the home station (mail_link.py), kept in mail_dir (mail_store.py) once
        # the panel has set mail up there
        self.mail = mail_link.Service(self.out.append, mail_dir or os.path.join(
            os.path.dirname(os.path.abspath(self.memo_dir)), "mail"), now=now, wall=wall, log=log)
        self.engine.mail_rx = self.mail.receive
        # The radio's own APRS beacon, asked for on the APRS page (radio_aprs.py): its APRS state read for the page
        self.aprs_ctl = radio_aprs.Control(request, status, log, now=now, wall=wall, link_error=link_error,
                                           no_answer=no_answer)
        self.mail_pending = None            # a check-in asked for: packet mode coming on, the channel to check
        self.mail_wants = False             # mail has packet mode on (a check-in, a home station or a relay answering)
        self.power_wait = lambda way: False     # radio_power's: mail's power isn't on the radio yet (frames wait)
        self.user_want = False              # packet on for the owner (the setting, a KISS app), not only for mail
        self.kiss = None
        self.settings = None
        self.revs = {}
        self.want = False
        self.radio = None
        self.supported = None
        self.st = None
        self.listen = False                 # the radio's frames come over its own link, whenever it is on: always heard
        self.msgs = None
        self.serial = None
        self.call = None
        self.refused = None                 # (why, when): the radio's last refusal of a frame
        self.said = {}
        self.aprs_work = False
        self.other_cmd = None               # radio_link's taker for the panel's commands that aren't packet's (sat_*)
        self.next_poll = self.next_read = self.next_send = self.next_cmds = 0.0
        self.msgs_due = False

    # --- the radio found, or gone ---
    def reset(self, radio, features=None):
        """radio_link found the radio (its id, and the features its firmware names) or lost it (None)"""
        if self.radio is not None and radio is None:
            self.engine.drop_all("the radio stopped answering on the cable")
            self.memos.failed("the radio stopped answering on the cable")
            self.mail.failed("The radio stopped answering on the cable")
            self._mail_refuse(None)
        self.radio = radio
        self.listen = radio is not None and radio_lily.FEATURE_LINK in (features or [])
        if self.settings is not None:
            self._apply(self.settings)
        self.aprs_ctl.reset(radio)
        self.supported = self.st = self.msgs = self.serial = None
        self.out.clear()
        self.next_poll = self.next_read = self.next_send = 0.0
        self.msgs_due = radio is not None
        self.aprs_work = radio is not None
        self._report()

    def busy(self):
        """Packet mode on, or something to do: radio_link loops faster"""
        return self.radio is not None and self.supported is not False and (
            bool(self.st and self.st["on"]) or bool(self.out) or self.msgs_due or self.want)

    # --- every loop: the panel's commands and settings, the engine's timers ---
    def tick(self):
        now = self.now()
        if now >= self.next_cmds:
            self.next_cmds = now + CMDS_S
            revs = self.store.revs()
            if revs.get("settings") != self.revs.get("settings") or self.settings is None:
                self._apply(self.store.settings())
            if revs.get("aprs") != self.revs.get("aprs"):
                self.aprs_work = True
            self.revs = revs
            for kind, arg in self.store.take_cmds():
                self._command(kind, arg)
            for kind, arg in self.mail.take_cmds():
                self._mail_command(kind, arg)
            self._want()
        self.engine.tick()
        self.memos.tick()
        self.mail.tick()
        self._drop_mail()
        ev = self.engine.events() + self.memos.events() + self.mail.events()
        if ev:
            self.store.add_events(ev)
            if any(k in ("term", "link") for k, _ in ev):
                self._report()

    def _apply(self, s):
        e = self.engine
        old = self.settings or {}
        self.settings = s
        if (s["term_ssid"], s["mailbox_ssid"]) != (e.term_ssid, e.mailbox_ssid):
            e.drop_all("the SSIDs changed")
            e.term_ssid, e.mailbox_ssid = s["term_ssid"], s["mailbox_ssid"]
        e.mailbox_on = s["mailbox"] and bool(s["on"] or not self.listen)     # (not for listening alone)
        if not s["mailbox"]:
            for link in [l for l in e.links.values() if l.role == "mailbox"]:
                link.disconnect()
        e.unproto_to = packet.ax25.parse_call(s["unproto_to"])
        e.unproto_via = packet.ax25.parse_path(s["unproto_via"])
        e.set_beacon(s["beacon"], s["beacon_min"] * 60)
        if s["kiss_tcp"] and self.kiss is None:
            try:
                self.kiss = KissServer(self.out, self.log, self.kiss_port)
                self.kiss.start()
                self.log("KISS over TCP on port %d" % self.kiss_port)
            except OSError as ex:
                self.log("KISS over TCP:", ex)
        elif not s["kiss_tcp"] and self.kiss is not None:
            self.kiss.stop()
            self.kiss = None
        self._want()
        if old.get("on") and not s["on"]:
            e.drop_all("packet was turned off")
            self.memos.failed("packet was turned off")
            keep = self.mail.queued()       # a check-in under way goes on: packet stays on for it
            self.out.clear()
            self.out.extend(keep)
        self._report()

    def _want(self):
        self.user_want = bool(self.settings and (self.settings["on"] or (self.kiss is not None and self.kiss.count())))
        self.engine.beacon_on = self.user_want      # no ID beacon when packet is on only for mail
        self.mail_wants = self.mail.wants_packet()
        self.want = self.user_want or self.mail_pending is not None or self.mail_wants or \
            self.memos.wants_packet() or self.listen

    def mail_has_radio(self):
        """Mail has the radio now (radio_power.py asks: its power for mail belongs on the radio): packet mode is on,
        on the mail channel, for a check-in under way or its last frames, or for a home station or a relay to answer"""
        return bool(self.st and self.st["on"]) and self.mail.on_channel and (self.mail.busy() or self.mail_wants)

    # --- mail: a check-in asked for on the panel ---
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
                raise ValueError("The radio's firmware has no packet radio: update Tropo")
            if self.mail.busy() or self.mail_pending is not None:
                raise ValueError("A check-in is under way")
            if self.mail.settings()["role"] != "field":
                raise ValueError("Only the field station checks in (More > Mail)")
            self.mail.calls()
            self.mail_pending = self.now()
            self.next_poll = 0.0
            self.mail.store.put("checkin", {"role": "field", "state": "starting", "step": "Turning packet on",
                                            "t0": self.wall(), "at": self.wall(), "tx_s": 0,
                                            "budget": self.mail.settings()["checkin_s"]}, bump="checkin")
        except (ValueError, packet.ax25.FrameError) as ex:
            self._mail_refuse(str(ex))

    def _mail_refuse(self, why):
        self.mail_pending = None
        if why and self.mail.store is not None:
            self.mail.store.put("checkin", {"role": "field", "state": "failed", "step": why, "error": why,
                                            "t": self.wall(), "t0": self.wall()}, bump="checkin")
            self.mail.store.put("last_checkin", {"role": "field", "state": "failed", "error": why, "t": self.wall()})

    def _mail_go(self, st):
        """Packet mode is on: the radio has to be on the mail channel, and able to send there"""
        want = round(float(self.mail.settings()["mhz"]) * 1e6)
        if abs(st["rx_hz"] - want) > MAIL_HZ:
            return self._mail_refuse("The radio is on %.4f MHz: put it on your mail channel, %.3f MHz" % (
                st["rx_hz"] / 1e6, want / 1e6))
        if not st["can_send"]:
            return self._mail_refuse("This channel can't send packet: it needs FM simplex in the amateur band, "
                                     "with transmit allowed")
        self.mail_pending = None
        try:
            self.mail.start()
        except (ValueError, packet.ax25.FrameError) as ex:
            if not self.mail.busy():
                self._mail_refuse(str(ex))

    def _drop_mail(self):
        """Mail frames still queued for a check-in that ended: out of the queue (in place: it's shared)"""
        d = self.mail.dropped()
        if d:
            keep = [f for f in self.out if f not in d]
            self.out.clear()
            self.out.extend(keep)

    def _say(self, text):
        self.store.add_events([("term", {"kind": "sys", "peer": None, "text": "*** " + text, "t": time.time()})])

    def _command(self, kind, arg):
        e = self.engine
        if kind.startswith(("sat_", "board_")):     # the Satellites page's and a LilyGO radio's settings': radio_link's
            if self.other_cmd is not None:
                self.other_cmd(kind, arg)
            return
        if kind in ("aprs_beacon", "aprs_region"):     # the radio's own APRS: packet mode or not
            if self.radio is None:
                self.aprs_ctl._result("refused", error="The radio isn't answering on the programming cable")
            else:
                self.aprs_ctl.command(kind, arg)
            return
        try:
            if kind == "disconnect":
                e.disconnect()
                return
            if self.radio is None:
                raise ValueError("The radio isn't answering on the programming cable")
            if self.supported is False:
                raise ValueError("The radio's firmware has no packet radio: update Tropo")
            if kind == "memo":
                self._memo(arg)         # packet mode on for it (and its station's asking again), off after
                self._want()
                return
            if not self.user_want:
                raise ValueError("Packet is off: turn it on first")
            if kind == "connect":
                e.connect(arg["call"], arg.get("via", ""))
            elif kind == "line":
                e.send_line(arg["text"])
        except ValueError as ex:
            if kind == "memo":
                self.store.memo_set(arg.get("id"), state="failed", error=str(ex))
            else:
                self._say(str(ex))

    def _memo(self, arg):
        """A voice memo the panel asked to send as packet data: its Codec2 bits, made when it was asked"""
        row = self.store.memo_get(arg.get("id"))
        if row is None:
            return
        path = os.path.join(self.memo_dir, "rec", os.path.basename(row["rec"] or ""), "memo-%s.c2" % row["mode"])
        try:
            with open(path, "rb") as f:
                bits = f.read()
        except OSError:
            raise ValueError("The recording has gone")
        via = packet.ax25.parse_path(arg.get("via", "")) if arg.get("via") else ()
        self.memos.start(row, bits, via)

    # --- the radio, one thing at a time (radio_link's loop asks due(), then step()) ---
    def due(self, now):
        if self.radio is None or self.supported is False:
            return False
        if now >= self.next_poll or self.msgs_due:
            return True
        if self.st and self.st["on"]:
            if now >= self.next_read or (self.out and now >= self.next_send and not self.power_wait("fm")):
                return True
        return self.aprs_work or self.aprs_ctl.due(now)

    def step(self, now):
        """One exchange with the radio (a few requests at most): the most urgent due"""
        try:
            if now >= self.next_poll:
                self._poll(now)
            elif self.msgs_due:
                self._msgs()
            elif self.aprs_ctl.ask is not None:
                self.aprs_ctl.step(now)     # a beacon asked for on the page: before the routine
            elif self.st and self.st["on"] and now >= self.next_read:
                self._read(now)
            elif self.st and self.st["on"] and self.out and now >= self.next_send and not self.power_wait("fm"):
                self._send(now)             # (not before mail's power is on the radio, when one is picked)
            elif self.aprs_work:
                self._aprs(now)
            elif self.aprs_ctl.due(now):
                self.aprs_ctl.step(now)
        except Unsupported:
            self.supported = False
            self.engine.drop_all("the radio's firmware has no packet radio")
            self.out.clear()
            self._report()
        except self.link_error as ex:
            if self.no_answer is not None and isinstance(ex, self.no_answer):
                raise           # radio_link counts it: three and the radio is gone
            self.log("Packet:", ex)
            self.next_poll = max(self.next_poll, now + 1.0)
            self.next_read = max(self.next_read, now + 1.0)
            self.next_send = max(self.next_send, now + 1.0)
            self.msgs_due = False
            self.aprs_work = False

    def _req(self, payload):
        try:
            return self.request(PKT, payload)
        except self.link_error as ex:
            if str(ex) in ("unknown command", "unavailable") and self.supported is None:
                raise Unsupported() from ex
            raise

    def _poll(self, now):
        self._want()
        on = bool(self.st and self.st["on"])
        ask = ASK_ON if self.want else ASK_OFF if on else ASK_STATUS
        st = decode_poll(self._req(bytes([OP_POLL, ask])))
        prev, self.st = self.st, st
        self.supported = True
        self.next_poll = now + (POLL_ON_S if self.want else POLL_OFF_S)
        if st["serial"] != self.serial:
            self.serial = st["serial"]
            self.msgs_due = True
        if prev is not None and prev["msg_pending"] and not st["msg_pending"]:
            self.aprs_work = True       # the radio done with ours: the next may go
        if st["call"] != self.call:
            self.call = st["call"]
            self.engine.set_call(st["call"] or None)
            self.memos.set_call(st["call"] or None)
            self.mail.set_call(st["call"] or None)
            base = (st["call"] or "").split("-")[0] or None
            if self.store.get("mycall") != base:
                self.store.put("mycall", base)
        if st["on"] and not on:
            self.next_read = now
        if not st["on"] and self.out:
            self.memos.failed("packet mode ended on the radio")
            self.mail.failed("Packet mode ended on the radio")
            self.mail.dropped()
            self.out.clear()            # packet mode ended (the KISS setting, the radio's choice): nothing can go
        if st["on"]:
            # Mail goes only on the mail channel: a check-in stops if the radio leaves it, the home answers only there
            self.mail.channel(abs(st["rx_hz"] - round(float(self.mail.settings()["mhz"]) * 1e6)) <= MAIL_HZ)
            self._drop_mail()
            if not st["queued"] and not st["sending"]:
                self.mail.radio_idle()
        else:
            self.mail.radio_idle()      # nothing more goes: a check-in's last frames went, or never will
        if self.mail_pending is not None:
            if st["on"]:
                self._mail_go(st)
            elif now - self.mail_pending > MAIL_START_S:
                self._mail_refuse("Packet mode didn't start on the radio" + (
                    ": turn off KISS on USB (Tools > APRS)" if st["kiss"] else ""))
        self._report()

    def _read(self, now):
        frames = decode_read(self._req(bytes([OP_READ])))
        for f in frames:
            self.engine.receive(f)
            if self.kiss is not None:
                self.kiss.broadcast(f)
        self.next_read = now + (0.05 if frames else READ_S)

    def _send(self, now):
        data = self.out[0]
        if not FRAME_MIN <= len(data) <= FRAME_MAX:
            self.out.popleft()
            return
        for at in range(0, len(data), PUT_MAX):
            self._req(struct.pack("<BH", OP_PUT, at) + data[at:at + PUT_MAX])
        result = self._req(struct.pack("<BH", OP_SEND, len(data)))[0]
        if result == SEND_FULL:
            self.next_send = now + FULL_RETRY_S
            return
        self.out.popleft()
        self.next_send = now
        if not result:
            self.memos.sent(data)
            self.mail.sent(data)
        elif self.mail.refused(data, SEND_RESULT.get(result, "refused (%d)" % result)):
            self._drop_mail()
        elif self.memos.refused(data, SEND_RESULT.get(result, "refused (%d)" % result)):
            dropped = self.memos.dropped()      # the memo's other frames: out of the queue (in place: it's shared)
            keep = [f for f in self.out if f not in dropped]
            self.out.clear()
            self.out.extend(keep)
        if result:
            why = SEND_RESULT.get(result, "refused (%d)" % result)
            self.refused = (why, time.time())
            if time.monotonic() - self.said.get(why, -1e9) > REFUSED_SAY_S:
                self.said[why] = time.monotonic()
                self._say("The radio didn't send it: " + why)
            self._report()

    def _msgs(self):
        self.msgs = decode_msgs(self._req(bytes([OP_MSGS])))
        self.msgs_due = False
        self.store.aprs_import(self.radio, self.msgs, bool(self.st and self.st["msg_pending"]), self.wall())
        self.aprs_work = True

    def _aprs(self, now):
        """Marks read and deletes asked on the phone, then ours waiting: one request at most"""
        for job in self.store.aprs_radio_jobs(self.radio):
            entry = next((m for m in (self.msgs or []) if m["ms"] == job["radio_ms"] and m["text"] == job["text"] and
                          m["station"].upper() == job["station"] and (m["state"] == 0) == (job["dir"] == "in")), None)
            if entry is None:
                self.store.aprs_radio_done(job["id"], deleted=bool(job["want_del"]))
                continue        # not on the radio's list (any more): nothing to do there
            if not job["want_del"] and entry["read"]:
                self.store.aprs_radio_done(job["id"])
                continue
            op = OP_MSG_DEL if job["want_del"] else OP_MSG_READ
            try:
                self._req(struct.pack("<BBI", op, entry["index"], entry["ms"]))
            except self.link_error as ex:
                if str(ex) != "bad argument":
                    raise
            else:
                self.store.aprs_radio_done(job["id"], deleted=bool(job["want_del"]))
            self.msgs_due = True        # the list moved (or had moved): read again before the next
            return
        nxt = self.store.aprs_next()
        self.aprs_work = False
        if nxt is None or (self.st and self.st["msg_pending"]):
            return      # nothing of ours waits, or the radio is busy with one: POLL says when it's done
        line = (nxt["station"] + " " + nxt["text"]).encode("ascii", "replace")
        for at in range(0, len(line), PUT_MAX):
            self._req(struct.pack("<BH", OP_PUT, at) + line[at:at + PUT_MAX])
        opts = (MSG_ACK if nxt["ack"] else 0) | (MSG_POSITION if nxt["pos"] else 0)
        try:
            self._req(struct.pack("<BBH", OP_MSG_SEND, opts, len(line)))
        except self.link_error as ex:
            why = {"refused": "The radio couldn't send it. It needs its newest firmware to send to everyone, your callsign, and its radio turned on"
                   if self.listen and nxt["grp"] else
                   "The radio couldn't send it. It needs your callsign, and its radio turned on" if self.listen else
                   "The radio couldn't send it: it needs its callsign and APRS frequency (Tools > APRS)" +
                   (", and a GPS position to add" if nxt["pos"] else ""),
                   "bad argument": "The radio didn't take it"}.get(str(ex))
            if why is None:
                raise
            self.store.aprs_set(nxt["id"], state="failed", error=why)
            return
        self.store.aprs_set(nxt["id"], state="handed", handed_t=time.time())
        self.next_poll = now            # the serial moves: the list read again at once

    # --- for the panel ---
    def _report(self):
        st = self.st or {}
        e = self.engine
        self.status(packet={
            "radio": self.radio is not None, "supported": self.supported, "want": self.want,
            "on": st.get("on", False), "listen": self.listen, "kiss": st.get("kiss", False), "rx": st.get("rx", False),
            "narrow": st.get("narrow", False), "can_send": st.get("can_send", False),
            "sending": st.get("sending", False), "rx_hz": st.get("rx_hz", 0), "tx_hz": st.get("tx_hz", 0),
            "queued": st.get("queued", 0), "heard": st.get("heard", 0), "sent": st.get("sent", 0),
            "dropped": st.get("dropped", 0), "lost": st.get("lost", 0), "call": st.get("call") or None,
            "msg_pending": st.get("msg_pending", False), "waiting": len(self.out),
            "refused": self.refused[0] if self.refused and time.time() - self.refused[1] < 120 else None,
            "term": e.term_state(), "term_call": packet.ax25.call_text(*e.term_call()) if e.term_call() else None,
            "mailbox_call": packet.ax25.call_text(*e.mailbox_call()) if e.mailbox_call() else None,
            "mailbox_users": sorted(l.name for l in e.links.values() if l.role == "mailbox" and
                                    l.state == packet.CONNECTED),
            "kiss_apps": self.kiss.count() if self.kiss is not None else None, "updated": time.time()})
