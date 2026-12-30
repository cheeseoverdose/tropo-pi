# packet.py - packet radio on the Pi, the radio its modem (radio_link.py moves the frames, packet_store.py keeps what the
# phone panel shows): AX.25 connected mode (a terminal to a BBS, a node or another station; a mailbox others connect
# to), unproto chat on the channel, the stations heard (with their APRS, aprs.py, for the APRS page's map) and the
# monitor. Pure logic on a clock it is given: the tests run two engines against each other through a simulated channel
# (tests/test_packet.py).
#
# Connected mode is AX.25 2.2's, modulo 8, without SREJ or XID: SABM / UA / DISC / DM to set up and take down a link,
# I frames for the data, RR / RNR / REJ to acknowledge, poll and ask again. Sized for the radio: its queue holds two
# frames, so two I frames go out at most before an acknowledgment (the window), each with at most 128 bytes of text.
# A timer (T1) runs while something waits for an answer; when it runs out the other end is asked where it is (an RR
# with the poll bit) and what it missed is sent again. An acknowledgment waits 1.5 s after the last I frame heard (T2),
# so a burst of them is acknowledged once, unless text of ours carries it first. An idle link is checked every 5
# minutes (T3). 10 tries, then the link is given up.

import random
import time

import aprs
import ax25
import mail_link
import voice_memo

PACLEN = 128                # text bytes in an I frame (N1)
WINDOW = 2                  # I frames out unacknowledged (k): the radio's queue holds two
T1_S = 10.0                 # waiting for an answer, plus 4 s a digipeater and a random 0-2 s
T1_DIGI_S = 4.0
T2_S = 1.5                  # an acknowledgment waits this long after the last I frame (the rest of a burst)
T3_S = 300.0                # an idle link is checked this often
N2 = 10                     # tries before a link is given up
UNPROTO_TO = ("CQ", 0)
CHAT_TO = {"CQ", "QST", "ALL"}  # unproto frames to these are the channel's chat (APRS and the rest: the monitor only)
BEACON_TO = ("BEACON", 0)
BEACON_FIRST_S = 60.0       # the first ID beacon a minute after it is set (or packet mode comes on), then each interval
APRS_DUP_S = 30.0           # an APRS packet heard again within this is a copy (through another digipeater)

DISCONNECTED, CONNECTING, CONNECTED, DISCONNECTING = "disconnected", "connecting", "connected", "disconnecting"


def path_text(f):
    """The digipeaters a frame came through, the last that repeated it marked: "ZL2DIG*,WIDE2-1" """
    last = max((i for i, d in enumerate(f.digis) if d[2]), default=-1)
    return ",".join(ax25.call_text(c, s) + ("*" if i == last else "") for i, (c, s, _) in enumerate(f.digis))


def _lines(buf):
    """Complete lines out of a text buffer (CR, LF or CR LF ending them), and what is left"""
    out = []
    while True:
        i = min([k for k in (buf.find("\r"), buf.find("\n")) if k >= 0], default=-1)
        if i < 0:
            return out, buf
        out.append(buf[:i])
        j = i + 1
        if buf[i] == "\r" and buf[j:j + 1] == "\n":
            j += 1
        buf = buf[j:]


class Link:
    """One connected-mode link between one of our calls (local) and a remote station, through digipeaters (via)"""

    def __init__(self, engine, local, remote, via=(), role="term"):
        self.e = engine
        self.local, self.remote = tuple(local), tuple(remote)
        self.via = [(c, s, False) for c, s, *_ in via]
        self.role = role
        self.state = DISCONNECTED
        self.vs = self.vr = self.va = 0
        self.unacked = {}           # N(S) -> its text, sent and not yet acknowledged
        self.queue = bytearray()    # text waiting to go
        self.t1 = self.t3 = None    # deadlines (the engine's clock)
        self.tries = 0
        self.peer_busy = False
        self.rej_sent = False
        self.recovery = False       # T1 ran out: asking the other end where it is
        self.ack_due = False        # an I frame came in: an acknowledgment is owed
        self.last_rx = 0.0          # when the last one came
        self.rx_text = ""           # received text not yet a whole line
        self.rx_open = False        # part of the line shown already (a prompt, a long wait): the rest continues it
        self.session = None         # the mailbox's state machine, for a mailbox link
        self.reason = ""
        self.disconnect_after_send = False  # the mailbox said goodbye: the link goes once that is acknowledged

    @property
    def name(self):
        return ax25.call_text(*self.remote)

    # --- timers ---
    def _t1_len(self):
        return T1_S + T1_DIGI_S * len(self.via) + 2.0 * self.e.rand()

    def _start_t1(self):
        self.t1 = self.e.now() + self._t1_len()

    def _stop_t1(self):
        self.t1 = None

    def _start_t3(self):
        self.t3 = self.e.now() + T3_S

    # --- frames out ---
    def _send(self, control, info=b"", command=True):
        f = ax25.Frame(self.remote, self.local, control, info, digis=self.via, command=command)
        self.e.send(f)
        if f.is_i() or f.is_s():
            self.ack_due = False    # the frame carries N(R)

    def _send_i(self, ns, text, p=False):
        self._send(ax25.i_control(ns, self.vr, p), text, True)

    def _send_s(self, kind, pf=False, command=False):
        self._send(ax25.s_control(kind, self.vr, pf), b"", command)

    def _set_state(self, state, why=""):
        if state == self.state:
            return
        old, self.state = self.state, state
        if state == DISCONNECTED:
            self.t1 = self.t3 = None
            self.reason = why
        self.e.link_state(self, old, why)

    def _reset(self):
        self.vs = self.vr = self.va = 0
        self.unacked.clear()
        self.peer_busy = self.rej_sent = self.recovery = self.ack_due = False
        self.tries = 0

    # --- what the user does ---
    def connect(self):
        self._reset()
        self._set_state(CONNECTING)
        self._send(ax25.u_control(ax25.SABM, True))
        self._start_t1()

    def disconnect(self):
        if self.state == CONNECTED:
            self.queue.clear()
            self._set_state(DISCONNECTING)
            self.tries = 0
            self._send(ax25.u_control(ax25.DISC, True))
            self._start_t1()
            self.t3 = None
        elif self.state == CONNECTING:
            self._set_state(DISCONNECTED, "cancelled")
        elif self.state == DISCONNECTING:
            self._set_state(DISCONNECTED, "")

    def send(self, data):
        if isinstance(data, str):
            data = data.encode("latin-1", "replace")
        self.queue += data
        self.push()

    def pending(self):
        return len(self.queue) + sum(len(v) for v in self.unacked.values())

    def push(self):
        """Send what the window, the other end and the queue allow"""
        while (self.state == CONNECTED and not self.recovery and not self.peer_busy and self.queue and
               len(self.unacked) < WINDOW):
            chunk, self.queue = bytes(self.queue[:PACLEN]), self.queue[PACLEN:]
            ns = self.vs
            self.unacked[ns] = chunk
            self.vs = (self.vs + 1) % ax25.MODULO
            self._send_i(ns, chunk)
            if self.t1 is None:
                self._start_t1()
            self.t3 = None

    def flush_ack(self, now):
        """An acknowledgment still owed goes on its own once the burst it was for is over"""
        if self.ack_due and self.state == CONNECTED and now - self.last_rx >= T2_S:
            self._send_s(ax25.RNR if self.e.busy() else ax25.RR)

    # --- frames in ---
    def _ack_to(self, nr):
        """N(R) acknowledges what we sent before it. False when it is out of the window (a confused other end)"""
        if (nr - self.va) % ax25.MODULO > (self.vs - self.va) % ax25.MODULO:
            return False
        acked = False
        while self.va != nr:
            self.unacked.pop(self.va, None)
            self.va = (self.va + 1) % ax25.MODULO
            acked = True
        if acked:
            self.tries = 0
            if not self.recovery:
                if self.unacked:
                    self._start_t1()
                else:
                    self._stop_t1()
                    self._start_t3()
        return True

    def _resend_from(self, nr):
        """Go back to N(R): everything after it sent again, in order"""
        ns = nr
        while ns != self.vs:
            if ns in self.unacked:
                self._send_i(ns, self.unacked[ns])
            ns = (ns + 1) % ax25.MODULO
        if self.unacked:
            self._start_t1()

    def handle(self, f):
        if f.is_u():
            self._handle_u(f)
            return
        if self.state != CONNECTED:
            if self.state == DISCONNECTED and f.command:
                self._send(ax25.u_control(ax25.DM, f.pf), b"", False)   # no link: say so
            return
        if f.is_i():
            self._handle_i(f)
        else:
            self._handle_s(f)
        self.push()

    def _handle_u(self, f):
        t = f.u_type()
        if t == ax25.SABM and f.command:
            new = self.state != CONNECTED
            self._reset()
            self._send(ax25.u_control(ax25.UA, f.pf), b"", False)
            self._stop_t1()
            self._start_t3()
            if new:
                self._set_state(CONNECTED)
            else:
                self.e.link_reset(self)
            self.push()
        elif t == ax25.UA and not f.command:
            if self.state == CONNECTING:
                self._reset()
                self._stop_t1()
                self._start_t3()
                self._set_state(CONNECTED)
                self.push()
            elif self.state == DISCONNECTING:
                self._set_state(DISCONNECTED, "")
        elif t == ax25.DISC and f.command:
            was = self.state
            self._send(ax25.u_control(ax25.UA if was != DISCONNECTED else ax25.DM, f.pf), b"", False)
            self._set_state(DISCONNECTED, "the other station disconnected" if was == CONNECTED else "")
        elif t == ax25.DM and not f.command:
            if self.state == CONNECTING:
                self._set_state(DISCONNECTED, "busy, or no one there to connect to")
            elif self.state in (CONNECTED, DISCONNECTING):
                self._set_state(DISCONNECTED, "" if self.state == DISCONNECTING else "the link was lost")
        elif t == ax25.FRMR:
            self._set_state(DISCONNECTED, "the other station couldn't follow (FRMR)")

    def _handle_i(self, f):
        if not self._ack_to(f.nr):
            return
        if f.ns == self.vr:
            self.vr = (self.vr + 1) % ax25.MODULO
            self.rej_sent = False
            self.ack_due = True
            self.last_rx = self.e.now()
            self.e.link_data(self, f.info)
            if f.pf:
                self._send_s(ax25.RR, True)     # asked: answered at once, with F
        elif not self.rej_sent:
            self.rej_sent = True
            self._send_s(ax25.REJ, f.pf)        # one missing: from there again, please
        elif f.pf:
            self._send_s(ax25.RR, True)

    def _handle_s(self, f):
        if not self._ack_to(f.nr):
            return
        t = f.s_type()
        self.peer_busy = t == ax25.RNR
        if self.peer_busy and (self.queue or self.unacked) and self.t1 is None:
            self._start_t1()                    # ask again in a while whether it can take more
        if f.command and f.pf:
            self._send_s(ax25.RR, True)         # an enquiry: where we are
        if self.recovery and not f.command and f.pf:
            self.recovery = False               # the answer to ours: carry on from where it is
            self.tries = 0
            self._stop_t1()
            if self.unacked:
                self._resend_from(f.nr)
            else:
                self._start_t3()
        elif t == ax25.REJ and not self.recovery:
            self._resend_from(f.nr)

    # --- time ---
    def tick(self, now):
        if self.t1 is not None and now >= self.t1:
            self.t1 = None
            self.tries += 1
            if self.tries > N2:
                if self.state == CONNECTED:
                    self._send(ax25.u_control(ax25.DM, False), b"", False)
                self._set_state(DISCONNECTED, "no answer" if self.state != DISCONNECTING else "")
                return
            if self.state == CONNECTING:
                self._send(ax25.u_control(ax25.SABM, True))
            elif self.state == DISCONNECTING:
                self._send(ax25.u_control(ax25.DISC, True))
            elif self.state == CONNECTED:
                self.recovery = True
                self._send_s(ax25.RR, True, True)    # where are you?
            self._start_t1()
        elif self.t3 is not None and now >= self.t3 and self.state == CONNECTED and self.t1 is None:
            self.t3 = None
            self.recovery = True
            self.tries = 0
            self._send_s(ax25.RR, True, True)
            self._start_t1()


class Mailbox:
    """The mailbox's side of one link: a prompt, H, L, R, S, K, B. Its messages are the store's (packet_store.Store,
    or a test's stand-in with add_mail, list_mail, get_mail, delete_mail). Another station sees what was left for it
    and what it left; the owner sees everything on the phone"""

    HELP = ("Commands:\r"
            "L        list your messages\r"
            "R n      read message n\r"
            "S CALL   leave a message for CALL\r"
            "K n      delete message n\r"
            "B        bye\r")

    def __init__(self, link, store, owner):
        self.link, self.store, self.owner = link, store, owner
        self.state = "cmd"
        self.draft = {}
        self.caller = ax25.call_text(*link.remote)
        n = len(self._mine())
        self._out("Tropo Pi mailbox of %s. %d message%s for you. H for help.\r" % (owner, n, "" if n == 1 else "s"))
        self._prompt()

    def _out(self, text):
        self.link.send(text)

    def _prompt(self):
        self._out("%s>\r" % ax25.call_text(*self.link.local))

    def _base(self, call):
        return call.split("-")[0].upper()

    def _mine(self):
        """The messages this caller may see: left for it, or left by it (any SSID of its callsign)"""
        me = self._base(self.caller)
        return [m for m in self.store.list_mail() if self._base(m["to"]) == me or self._base(m["from"]) == me]

    def _find(self, arg):
        try:
            n = int(arg)
        except ValueError:
            return None
        return next((m for m in self._mine() if m["id"] == n), None)

    def line(self, text):
        if self.state == "subject":
            self.draft["subject"] = text.strip()[:60]
            self.state = "body"
            self.draft["body"] = []
            self._out("Enter the message. End it with /EX on a line of its own.\r")
            return
        if self.state == "body":
            if text.strip().upper() in ("/EX", "\x1a") or text.endswith("\x1a"):
                if text.endswith("\x1a") and text.strip() != "\x1a":
                    self.draft["body"].append(text.rstrip("\x1a"))
                mid = self.store.add_mail(self.caller, self.draft["to"], self.draft["subject"],
                                          "\n".join(self.draft["body"]).strip("\n"))
                self.state = "cmd"
                self._out("Message %d saved for %s.\r" % (mid, self.draft["to"]))
                self._prompt()
            else:
                if sum(len(x) for x in self.draft["body"]) < 4000:
                    self.draft["body"].append(text)
            return
        words = text.strip().split()
        if not words:
            self._prompt()
            return
        cmd, arg = words[0].upper(), words[1] if len(words) > 1 else ""
        if cmd in ("H", "?", "HELP"):
            self._out(self.HELP)
        elif cmd in ("L", "LM", "LIST"):
            mine = self._mine()
            if not mine:
                self._out("No messages.\r")
            for m in mine:
                self._out("%-4d %s %-9s > %-9s %s\r" % (m["id"], time.strftime("%d/%m %H:%M", time.localtime(m["t"])),
                                                    m["from"], m["to"], m["subject"]))
        elif cmd in ("R", "READ"):
            m = self._find(arg)
            if m is None:
                self._out("No message %s for you. L lists them.\r" % arg)
            else:
                body = self.store.get_mail(m["id"])["body"].replace("\n", "\r")
                self._out("Msg %d from %s to %s, %s\rSubject: %s\r\r%s\r[End of message %d]\r" % (
                    m["id"], m["from"], m["to"], time.strftime("%d/%m/%Y %H:%M", time.localtime(m["t"])),
                    m["subject"], body, m["id"]))
                if self._base(m["to"]) == self._base(self.caller):
                    self.store.mark_mail(m["id"], True)
        elif cmd in ("S", "SP", "SEND"):
            try:
                to = ax25.call_text(*ax25.parse_call(arg)) if arg else self.owner
            except ax25.FrameError:
                self._out("S CALL: CALL is a callsign, like %s.\r" % self.owner)
                self._prompt()
                return
            self.draft = {"to": to}
            self.state = "subject"
            self._out("Subject:\r")
            return
        elif cmd in ("K", "KM", "KILL", "D"):
            m = self._find(arg)
            if m is None:
                self._out("No message %s of yours. L lists them.\r" % arg)
            else:
                self.store.delete_mail(m["id"])
                self._out("Message %d deleted.\r" % m["id"])
        elif cmd in ("B", "BYE", "Q", "QUIT"):
            self._out("73, goodbye.\r")
            self.link.disconnect_after_send = True
            return
        else:
            self._out("%s? H for help.\r" % cmd[:10])
        self._prompt()


class Engine:
    """Every link and what the radio hears. send(bytes) hands a frame to the radio; now() is the clock (seconds);
    events() gives what happened, for the store and the panel: ("frame", ...), ("heard", ...), ("term", ...),
    ("link", ...), ("mail", ...)"""

    def __init__(self, send, now=time.monotonic, rand=random.random, mail=None):
        self._send, self.now, self.rand = send, now, rand
        self.mail = mail
        self.mycall = None                # the radio's callsign, without the SSID
        self.mycall_ssid = None           # and with it: (call, ssid), the radio's own APRS station
        self._aprs_seen = {}              # (station, information field) -> when first heard: its copies are copies
        self.term_ssid = 0                # our terminal's SSID: we connect as it, others connect to it
        self.mailbox_ssid = 1
        self.mailbox_on = True
        self.unproto_to = UNPROTO_TO
        self.unproto_via = []
        self.beacon_text, self.beacon_every, self.next_beacon = "", 0.0, None
        self.beacon_on = True             # the driver: packet on for the owner (not only for mail)
        self.links = {}                   # (local, remote) -> Link
        self.term = None                  # the terminal's link: one at a time
        self.memo_rx = None               # voice memo frames heard go here (voice_memo.Service.receive), not to chat
        self.mail_rx = None               # mail frames heard go here (mail_link.Service.receive)
        self._events = []

    # --- setup ---
    def set_call(self, call):
        """Our callsign from the radio ("ZL1ABC-7" or "ZL1ABC"): links go on it with our own SSIDs"""
        base = full = None
        if call:
            try:
                full = ax25.parse_call(call)
                base = full[0]
            except ax25.FrameError:
                base = full = None
        self.mycall_ssid = full
        if base != self.mycall:
            self.drop_all("the radio's callsign changed" if self.mycall and base else "")
            self.mycall = base
            if self.beacon_every:
                self.next_beacon = self.now() + BEACON_FIRST_S

    def drop_all(self, why):
        """Every link ended at once, with no frames sent (the radio gone, packet mode turned off, the SSIDs changed)"""
        for link in list(self.links.values()):
            link._set_state(DISCONNECTED, why)
        self.links.clear()

    def set_beacon(self, text, every_s):
        """An ID beacon (a UI frame to BEACON, through the unproto path) every every_s seconds; empty text or 0: none"""
        every_s = float(every_s) if text else 0.0
        if (text, every_s) != (self.beacon_text, self.beacon_every):
            self.beacon_text, self.beacon_every = text, every_s
            self.next_beacon = self.now() + BEACON_FIRST_S if every_s else None

    def term_call(self):
        return (self.mycall, self.term_ssid) if self.mycall else None

    def busy(self):
        """Too much waiting on the radio side to take more text (the driver says): RNR instead of RR"""
        return False

    def mailbox_call(self):
        return (self.mycall, self.mailbox_ssid) if self.mycall and self.mailbox_on else None

    # --- events ---
    def _event(self, what, **kw):
        kw["t"] = time.time()
        self._events.append((what, kw))

    def events(self):
        ev, self._events = self._events, []
        return ev

    # --- frames ---
    def send(self, f):
        data = ax25.encode(f)
        self._send(data)
        self._event("frame", dir="tx", text=ax25.monitor(f), raw=data.hex())

    def receive(self, data):
        """A frame the radio heard"""
        try:
            f = ax25.decode(data)
        except ax25.FrameError:
            return
        memo = f.kind() == "UI" and f.pid == ax25.PID_NONE and voice_memo.is_memo(f.info)
        mail = f.kind() == "UI" and f.pid == ax25.PID_NONE and mail_link.is_mail(f.info)
        self._event("frame", dir="rx", text=voice_memo.describe(f) if memo else mail_link.describe(f) if mail else
                    ax25.monitor(f), raw=bytes(data).hex())
        if mail:
            # Mail between our own stations (the field's, the home's and the relay's SSIDs of one callsign): before
            # the check for our own frames, which goes by the callsign alone. mail_link.py decides, the relay's path
            # included
            if self.mail_rx is not None:
                self.mail_rx(f)
            return
        if f.kind() == "UI" and f.pid == ax25.PID_NONE and not memo:
            self._aprs(f)       # before the check for our own: another SSID of ours (the field's tracker) is a station
        src = ax25.call_text(*f.src)
        mine = self.mycall is not None and f.src[0] == self.mycall
        if mine:
            return      # our own, digipeated back
        last = f.digis[-1][2] if f.digis else True
        self._event("heard", call=src, kind=f.kind(), via=",".join(f.path), direct=not any(d[2] for d in f.digis),
                    text="(voice memo)" if memo else
                    ax25.text_of(f.info)[:80] if f.info and (f.is_i() or f.kind() == "UI") else "")
        if not last:
            return      # not yet through its digipeaters: the copy that is comes later
        dst = tuple(f.dst)
        if memo:
            if self.memo_rx is not None:
                self.memo_rx(f)
            return
        if f.kind() == "UI":
            self._unproto(f)
            return
        if self.mycall is None or dst[0] != self.mycall or dst[1] not in (self.term_ssid, self.mailbox_ssid):
            return      # not ours (another SSID of our callsign may be another station of ours: left alone)
        if dst == (self.mycall, self.mailbox_ssid) and not self.mailbox_on:
            if f.command and not (f.is_u() and f.u_type() == ax25.UI):
                self.send(ax25.Frame(tuple(f.src), dst, ax25.u_control(ax25.DM, f.pf), digis=ax25.reply_path(f),
                                     command=False))   # the mailbox is off: refused at once
            return
        remote = tuple(f.src)
        key = (dst, remote)
        link = self.links.get(key)
        if link is None:
            if not (f.is_u() and f.u_type() == ax25.SABM and f.command):
                if f.command:   # no link for it (a DISC too): say so
                    self.send(ax25.Frame(remote, dst, ax25.u_control(ax25.DM, f.pf), digis=ax25.reply_path(f),
                                         command=False))
                return
            role = "mailbox" if dst == self.mailbox_call() else "term"
            if role == "term" and self.term is not None and self.term.state != DISCONNECTED:
                self.send(ax25.Frame(remote, dst, ax25.u_control(ax25.DM, f.pf), digis=ax25.reply_path(f),
                                     command=False))    # the terminal is busy with another
                self._event("term", kind="sys", peer=ax25.call_text(*remote),
                            text="%s tried to connect while you were busy" % ax25.call_text(*remote))
                return
            if role == "mailbox" and sum(1 for l in self.links.values() if l.role == "mailbox") >= 2:
                self.send(ax25.Frame(remote, dst, ax25.u_control(ax25.DM, f.pf), digis=ax25.reply_path(f),
                                     command=False))
                return
            link = Link(self, dst, remote, ax25.reply_path(f), role)
            self.links[key] = link
            if role == "term":
                self.term = link
        link.handle(f)
        self._after(link)

    def _aprs(self, f):
        """APRS in a UI frame heard (not the channel's chat, nor a frame to us): a position, an object, a status, the
        weather, for the APRS page. Each packet once: a copy of it (through another digipeater, within 30 s) only says
        whether it was heard direct. Our own, repeated by a digipeater: which one got it out"""
        if f.dst[0] in CHAT_TO or (self.mycall is not None and f.dst[0] == self.mycall):
            return
        p = aprs.parse(ax25.call_text(*f.src), ax25.call_text(*f.dst), bytes(f.info))
        if p is None:
            return
        direct = not any(d[2] for d in f.digis)
        if self.mycall_ssid is not None and tuple(f.src) == self.mycall_ssid:
            got = [ax25.call_text(c, s) for c, s, h in f.digis if h]
            if got and not p.get("igate") and p.get("kind") == "station":
                self._event("aprs_echo", via=got[-1])
            return
        now = self.now()
        for k in [k for k, t0 in self._aprs_seen.items() if now - t0 > APRS_DUP_S]:
            del self._aprs_seen[k]
        key = (p["call"], p["kind"], bytes(f.info))
        dup = key in self._aprs_seen
        if not dup:
            self._aprs_seen[key] = now
        p.update(via=path_text(f), direct=direct and not p.get("igate"), dup=dup)
        self._event("aprs", **p)

    def _unproto(self, f):
        to = f.dst[0]
        if f.pid != ax25.PID_NONE:
            return
        if to in CHAT_TO or (self.mycall is not None and to == self.mycall):
            text = ax25.text_of(f.info).strip()
            if text:
                self._event("term", kind="ui", peer=ax25.call_text(*f.src),
                            text=text.replace("\r\n", "\n").replace("\r", "\n"))

    # --- what the user does (the panel, through the store's commands) ---
    def connect(self, call, via=""):
        if self.mycall is None:
            raise ValueError("The radio has no callsign: set it in its settings (a DM-32UV's Tools > APRS)")
        if self.term is not None and self.term.state != DISCONNECTED:
            raise ValueError("Already connected to %s: disconnect first" % self.term.name)
        remote = ax25.parse_call(call)
        path = ax25.parse_path(via) if via else []
        if remote == self.term_call():
            raise ValueError("That's your own callsign")
        local = self.term_call()
        for key in [k for k, l in self.links.items() if l.role == "term"]:
            del self.links[key]
        link = Link(self, local, remote, path, "term")
        self.links[(local, remote)] = link
        self.term = link
        self._event("term", kind="sys", peer=link.name, text="Connecting to %s%s…" % (
            link.name, " via " + ",".join(ax25.call_text(c, s) for c, s, _ in path) if path else ""))
        link.connect()

    def disconnect(self):
        if self.term is not None and self.term.state != DISCONNECTED:
            self.term.disconnect()
            self._after(self.term)

    def send_line(self, text):
        """A line typed on the phone: into the link when connected, else out to the channel (unproto)"""
        text = str(text).replace("\r\n", "\n").replace("\r", "\n")
        if self.term is not None and self.term.state == CONNECTED:
            self.term.send(text.replace("\n", "\r") + "\r")
            self._event("term", kind="tx", peer=self.term.name, text=text)
            return "link"
        if self.mycall is None:
            raise ValueError("The radio has no callsign: set it in its settings (a DM-32UV's Tools > APRS)")
        if not text.strip():
            raise ValueError("Nothing to send: not connected, an empty line goes nowhere")
        data = text.replace("\n", "\r").encode("latin-1", "replace")
        for i in range(0, max(1, len(data)), PACLEN):
            self.send(ax25.Frame(self.unproto_to, self.term_call(), ax25.u_control(ax25.UI), data[i:i + PACLEN],
                                 digis=self.unproto_via, command=True))
        self._event("term", kind="uitx", peer=ax25.call_text(*self.unproto_to), text=text)
        return "unproto"

    def term_state(self):
        t = self.term
        if t is None:
            return {"state": DISCONNECTED}
        return {"state": t.state, "peer": t.name, "via": ",".join(ax25.call_text(c, s) for c, s, _ in t.via),
                "pending": t.pending(), "reason": t.reason}

    # --- callbacks from links ---
    def link_state(self, link, old, why):
        if link.role == "term":
            if link.state == CONNECTED:
                self._event("term", kind="sys", peer=link.name, text="*** Connected to %s" % link.name)
            elif link.state == DISCONNECTED:
                text = "*** Disconnected from %s" % link.name if old in (CONNECTED, DISCONNECTING) else \
                    "*** No link to %s" % link.name
                if why:
                    text += ": " + why
                self._event("term", kind="sys", peer=link.name, text=text)
        else:
            if link.state == CONNECTED:
                link.session = Mailbox(link, self.mail, ax25.call_text(*self.term_call())) if self.mail else None
                self._event("link", role="mailbox", peer=link.name, state="connected")
            elif link.state == DISCONNECTED:
                self._event("link", role="mailbox", peer=link.name, state="disconnected")
        self._event("link", role=link.role, peer=link.name, state=link.state, why=why)

    def link_reset(self, link):
        if link.role == "term":
            self._event("term", kind="sys", peer=link.name, text="*** %s reset the link" % link.name)

    def link_data(self, link, data):
        text = ax25.text_of(data)
        if link.role == "term":
            link.rx_text += text
            lines, link.rx_text = _lines(link.rx_text)
            for line in lines:
                self._term_rx(link, line, False)
            if len(link.rx_text) > 200:
                self._term_rx(link, link.rx_text, True)     # a very long line: shown as it comes
                link.rx_text = ""
        elif link.session is not None:
            link.rx_text += text
            lines, link.rx_text = _lines(link.rx_text)
            for line in lines:
                link.session.line(line)

    def _term_rx(self, link, text, still_open):
        """Received text for the terminal: a whole line, or the start of one (still_open: the rest continues it)"""
        self._event("term", kind="rx", peer=link.name, text=text, cont=link.rx_open, open=still_open)
        link.rx_open = still_open

    def _after(self, link):
        """A link once it has done what it was told: a mailbox's goodbye sent, then the link taken down; an ended
        link forgotten"""
        if link.disconnect_after_send and link.state == CONNECTED and not link.pending():
            link.disconnect_after_send = False
            link.disconnect()
        if link.state == DISCONNECTED:
            key = (link.local, link.remote)
            if self.links.get(key) is link:
                del self.links[key]
            if link.role == "term" and self.term is link:
                pass    # kept for its state ("Disconnected"), replaced by the next connect

    # --- the term's last text, not yet a line, after a quiet second ---
    def tick(self):
        now = self.now()
        if self.next_beacon is not None and now >= self.next_beacon and self.mycall:
            self.next_beacon = now + self.beacon_every
            if self.beacon_on:
                self.send(ax25.Frame(BEACON_TO, self.term_call(), ax25.u_control(ax25.UI),
                                     self.beacon_text.encode("latin-1", "replace")[:PACLEN], digis=self.unproto_via,
                                     command=True))
        for link in list(self.links.values()):
            link.tick(now)
            link.push()
            link.flush_ack(now)
            self._after(link)
        # Text with no line end yet: a prompt ("ZL2BBS>", "Subject:") shows after a quiet second, anything else after
        # 20 s (the rest of a line may still be on its way)
        t = self.term
        if t is not None and t.rx_text and t.state == CONNECTED:
            quiet = now - t.last_rx
            if quiet >= 20.0 or (quiet >= 1.0 and t.rx_text.rstrip()[-1:] in (">", ":", "?", "#", "$", "]")):
                self._term_rx(t, t.rx_text, True)
                t.rx_text = ""
