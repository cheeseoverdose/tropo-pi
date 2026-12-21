# dmr_link.py - messages and files between your two stations over DMR data, each one acknowledged. radio_dgram.py
# hands this the datagrams the radio hears and takes the ones to send; the radio (Tramper Nav Basic's data mode) sends
# each as confirmed data, so every datagram is acknowledged by the other radio or tried again, and says how it ended.
# On top of that the other Pi answers with a receipt once it has the whole message or file, checked: the radio's
# acknowledgment says the other radio has a piece, the receipt says the other station has all of it.
#
# Within the amateur licence: every datagram begins with our callsign in plain text (the radio sends no other),
# nothing is encrypted (the radio sends none on a channel with a privacy key; a photo travels as WebP, another file as
# it is or packed with deflate, published formats), the first line of every datagram says in plain text what it is,
# the format is written up where anyone can read it (pi/README.md, DMR data), and nothing of ours is on the air more
# than 2.5 minutes: a piece goes to the radio only if it still fits with every try it may take. A Pi answers on its
# own (a receipt) only to its own callsign's stations.
#
# The DM-32UV sends confirmed data at rate 1/2 (its DMR chip can't send rate 3/4 blocks a receiver decodes): 10 bytes
# of a datagram a block, 60 ms a block. The sizes here are for that; the radio says its rate and its tries (POLL).
#
# The format, version 1. A datagram is UDP to port 40380 from port 40380, to the computer behind the other radio
# (13.<its DMR ID>, as the radio addresses it). Its payload is a line of ASCII text, a line feed, then the body:
#
#   <CALL> TP1 M <num>                                   a message: the body is its text, UTF-8, 500 bytes at most
#   <CALL> TP1 F <num> <i> <n> <bytes> <crc> [<k> <name>]   piece i (from 0) of the n pieces of a file of <bytes>
#                                                        bytes as it travels, their CRC-32 in hex; the body is the
#                                                        piece: 480 bytes, the last one the rest. Piece 0 also names
#                                                        it: k is P (a photo, WebP), Z (a file packed with raw
#                                                        DEFLATE, RFC 1951) or B (a file as it is), then its name
#   <CALL> TP1 T <num> <i> <n>                           piece i of n of a link test: the body is filler text
#   <CALL> TP1 R <num> M                                 a receipt: message <num> is here
#   <CALL> TP1 R <num> F ok | bad | miss <count>         ... file <num> is here and its CRC-32 is right; or it isn't
#                                                        right; or the last piece came and <count> others didn't
#   <CALL> TP1 R <num> T <got>                           ... of test <num>, <got> pieces came
#   <CALL> TP1 E                                         a frame of a mail check-in (mail_link.py): the body is the
#                                                        frame as packet radio carries it, an AX.25 UI frame without
#                                                        its flags and checksum. Sent unconfirmed: the check-in's own
#                                                        reports say what didn't come, and it goes again
#
# <CALL> is the sender's callsign, as its radio has it (an SSID may follow: ZL1ABC-7). <num> is 1 to 65535, the
# sender's count of its messages, files and tests: with the sender's DMR ID it names one. A receipt has no body and
# goes only to a station of the receiver's own callsign.

import collections
import re
import time
import zlib

PORT = 40380
VERSION = b"TP1"
PAYLOAD_MAX = 568           # a datagram's payload at most (the radio's HOST_DGRAM_MAX)
TEXT_MAX = 500              # a message's text, bytes of UTF-8
PIECE = 480                 # a file's bytes in one datagram
FILE_MAX = 16 * 1024        # a file as it travels: about 2 minutes on the air at rate 1/2 when nothing is lost
NAME_MAX = 40               # its name, bytes of UTF-8
AIR_MAX_S = 150.0           # one file on the air, all told: 2.5 minutes, the most the owner allows
TRIES = 4                   # the radio's tries of one confirmed datagram, unless it says another number
BLOCK = 10                  # bytes of a confirmed datagram one block carries: rate 1/2, as the DM-32UV sends it
BLOCKS = (10, 16, 22)       # ... at rate 1/2, 3/4 and 1
AIR_SLACK_S = 3.0           # kept back of the 2.5 minutes for what the radio sends unasked meanwhile: its
                            # acknowledgments of what the other station sends us (0.18 s each)
WINDOW = 2                  # pieces with the radio at once: the second goes as soon as the first is acknowledged
RECEIPT_S = 30.0            # the other Pi's receipt comes within this of the radio's last acknowledgment, or it didn't
DUP_S = 600.0               # the same number from the same station within this: the same one again
RX_IDLE_S = 180.0           # a file whose pieces stopped coming this long ago: given up
RX_MAX = 4                  # files (and tests) coming in at once
SPEED_PIECES = 10           # the speed test: 10 full datagrams, 5680 bytes, about 45 s at rate 1/2
FILLER = b"KERCHUNK LINK TEST. "
CALL_RE = re.compile(r"^[A-Z0-9]{3,7}(-(\d|1[0-5]))?$")
KIND_PHOTO, KIND_PACKED, KIND_PLAIN = "P", "Z", "B"
MAIL = "E"                  # a datagram that carries a mail check-in's frame
DELIVERED, NOT_DELIVERED, DROPPED = 0, 1, 2     # how the radio says a datagram ended (radio_dgram.END_*)
NO_END = 99                 # the driver's own detail: the radio took it and never said how it ended
DROP_WHY = {2: "the radio's data service was busy too long", 3: "it waited too long in the radio",
            4: "the radio has no DMR ID", 5: "it is too long for the radio", 6: "data mode ended on the radio",
            NO_END: "the radio never said how it ended"}


def base(call):
    """A callsign without its SSID"""
    return str(call or "").upper().split("-")[0]


def clean_name(name):
    """A file's name as it travels: no folders, no control characters, at most NAME_MAX bytes of UTF-8"""
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", str(name or "").strip()).lstrip(".") or "file"
    while len(name.encode("utf-8")) > NAME_MAX:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:-1] + dot + ext) if dot and len(ext) < 10 and stem else name[:-1]
    return name


def crc(blob):
    return zlib.crc32(bytes(blob)) & 0xFFFFFFFF


def pieces(nbytes):
    return max(1, -(-int(nbytes) // PIECE))


def _line(call, kind, num, *rest):
    return (" ".join([call, VERSION.decode(), kind, str(int(num))] + [str(r) for r in rest])).encode("utf-8")


def text_dgram(call, num, text):
    return _line(call, "M", num) + b"\n" + text.encode("utf-8")


def file_dgram(call, num, i, n, size, crc32, data, kind=None, name=None):
    extra = [kind, name] if i == 0 else []
    return _line(call, "F", num, i, n, size, "%08x" % crc32, *extra) + b"\n" + bytes(data)


def test_dgram(call, num, i, n, size):
    """Piece i of a test, filled with plain text up to size bytes"""
    head = _line(call, "T", num, i, n) + b"\n"
    room = max(0, size - len(head))
    return head + (FILLER * (room // len(FILLER) + 1))[:room]


def receipt_dgram(call, num, *what):
    return _line(call, "R", num, *what)


def mail_dgram(call, frame):
    """A mail check-in's frame (mail_link.py) as a datagram"""
    return " ".join([call, VERSION.decode(), MAIL]).encode("utf-8") + b"\n" + bytes(frame)


def mail_air_s(frame_len):
    """A mail frame's time on the air as an unconfirmed datagram, at the most: rate 1/2 whatever the radio, 12 bytes
    a block (the whole UDP header, our line with the longest callsign, the frame, the CRC-32), no terminator, and the
    2 preambles and the data header of a transmission of its own. Two handed over together share the preambles"""
    return (2 + 1 + -(-(28 + 17 + int(frame_len) + 4) // 12)) * 0.06


def parse(payload):
    """A datagram of this format -> {"call", "kind", "num", "args": [...], "body"}; None if it isn't one"""
    b = bytes(payload)
    line, nl, body = b.partition(b"\n")
    if len(line) > 160:
        return None
    try:
        parts = line.decode("utf-8").split(" ")
    except UnicodeDecodeError:
        return None
    if len(parts) < 3 or parts[1] != VERSION.decode() or not CALL_RE.match(parts[0]) or len(parts[2]) != 1:
        return None
    if parts[2] == MAIL:            # a mail frame: no number of ours, the frame says whose check-in it is
        return {"call": parts[0], "kind": MAIL, "num": 0, "args": [], "body": body} if nl and len(parts) == 3 else None
    if len(parts) < 4 or not parts[3].isdigit() or not 1 <= int(parts[3]) <= 65535:
        return None
    return {"call": parts[0], "kind": parts[2], "num": int(parts[3]), "args": parts[4:], "body": body if nl else b""}


def pack_file(name, data, photo=False):
    """A file as it travels: (k, bytes). A photo is WebP already; another file goes packed when that is smaller"""
    data = bytes(data)
    if photo:
        return KIND_PHOTO, data
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = c.compress(data) + c.flush()
    return (KIND_PACKED, packed) if len(packed) < len(data) else (KIND_PLAIN, data)


def unpack_file(kind, data, limit=4 << 20):
    """What came, as the file it was; ValueError when it is damaged or too big unpacked"""
    if kind != KIND_PACKED:
        return bytes(data)
    d = zlib.decompressobj(-15)
    try:
        out = d.decompress(bytes(data), limit)
    except zlib.error as ex:
        raise ValueError("damaged: %s" % ex)
    if d.unconsumed_tail:
        raise ValueError("too big when unpacked")
    return out


def webp_size(data):
    """A WebP picture's (width, height) from its header, or None when it isn't one"""
    d = bytes(data[:30])
    if len(d) < 30 or d[:4] != b"RIFF" or d[8:12] != b"WEBP":
        return None
    kind = d[12:16]
    if kind == b"VP8 " and d[23:26] == b"\x9d\x01\x2a":          # lossy: 14 bits each after the start code
        w, h = int.from_bytes(d[26:28], "little") & 0x3FFF, int.from_bytes(d[28:30], "little") & 0x3FFF
    elif kind == b"VP8L" and d[20] == 0x2F:                         # lossless: each less one, 14 bits
        bits = int.from_bytes(d[21:25], "little")
        w, h = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    elif kind == b"VP8X":                                           # extended: the canvas, each less one, 24 bits
        w, h = int.from_bytes(d[24:27], "little") + 1, int.from_bytes(d[27:30], "little") + 1
    else:
        return None
    return (w, h) if w and h else None


def dgram_s(payload_len, header=9, block=BLOCK):
    """One try of a confirmed datagram on the air: 2 preambles, the data header, the blocks (the UDP header,
    compressed to 9 bytes or whole at 28, the payload and the packet's CRC-32, block bytes each), the terminator;
    60 ms a burst"""
    return (2 + 1 + -(-(header + payload_len + 4) // block) + 1) * 0.06


def air_s(nbytes, block=BLOCK):
    """About how long a file of nbytes as it travels is on the air when nothing is lost"""
    total, left = 0.0, int(nbytes)
    for i in range(pieces(nbytes)):
        size = min(PIECE, left)
        left -= size
        total += dgram_s(40 + size, block=block)    # our line, about 40 bytes, then the piece
    return total


class Item:
    """One of ours on its way: a message, a file or a test, as the datagrams it goes in"""
    serial = 0

    def __init__(self, kind, dst, num, dgrams, row=None):
        Item.serial += 1
        self.serial, self.kind, self.dst, self.num, self.dgrams, self.row = Item.serial, kind, dst, num, dgrams, row
        self.next = 0               # the next piece not handed to the radio yet
        self.out = set()            # pieces with the radio, not ended yet
        self.stale = set()          # pieces ended since the radio last said its air time: not in air_ms yet
        self.acked = 0
        self.t_first = None         # when the first went to the radio
        self.air_ms = 0


class Incoming:
    """A file or a test coming in pieces"""

    def __init__(self, n, size=0, crc32=0, row=None, call=""):
        self.n, self.size, self.crc, self.row, self.call = n, size, crc32, row, call
        self.got = {}
        self.kind = self.name = None
        self.last = 0.0
        self.again = False          # the same one a second time: only its receipt is wanted


class Link:
    """store: a dmr_store.Store. The driver calls set_radio, next_dgram, handed / unhand / refused, ended, receive,
    air and tick; the panel's requests come through the store"""

    def __init__(self, store, now=time.monotonic, wall=time.time, log=print):
        self.store, self.now, self.wall, self.log = store, now, wall, log
        self.call = None            # our callsign, from the radio
        self.own_id = 0
        self.tries, self.block = TRIES, BLOCK   # the radio's, once it has said them
        self.enabled = True         # DMR data is on for the owner: off, only mail's frames are taken (on_mail)
        self.on_mail = None         # (the sender's DMR ID, its callsign, the frame): a mail check-in's frame heard
        self.receipts = collections.deque()     # (dst, payload, serial): before anything else
        self.receipt_serial = 0
        self.side = {}              # serial -> [the most it can be on the air, ended]: receipts with the radio, and
                                    # the ones ended since it last said its air time
        self.active = None          # ours going now
        self.settling = None        # ours just acknowledged: the radio's next air time count is still its own
        self.waiting = {}           # (peer, num) -> {"row" or "test", "until"}: acknowledged, the receipt to come
        self.test_wanted = None
        self.test = None            # the test under way, as the panel shows it
        self.rx = {}                # (src, num) -> Incoming
        self.calls = dict(self.store.get("calls", {}))  # DMR ID (as text) -> the callsign last heard from it
        self.air_last = None
        self.poll_now = False       # the driver asks the radio how it is at once: the air time of what just ended
        self.next_look = 0.0
        self.queued = False         # the store has one of ours waiting
        last = self.store.get("test")
        if last and last.get("state") in ("queued", "running", "waiting"):
            self.store.put("test", dict(last, state="failed", error="The Pi's radio service restarted"), bump="test")

    # --- the radio, as the driver finds it ---
    def set_radio(self, call, own_id, tries=None, block=None):
        call = base(call) if call and CALL_RE.match(str(call).upper()) else None
        self.call, self.own_id = call, int(own_id or 0)
        self.tries = tries if tries and 1 <= tries <= 8 else TRIES
        self.block = block if block in BLOCKS else BLOCK

    def worst_s(self, payload_len):
        """The most one datagram can be on the air: every try the radio makes, each with the whole UDP header"""
        return self.tries * dgram_s(payload_len, 28, self.block)

    def _reserved_s(self, a):
        """The most that everything of ours the radio has, or has just had, can add to its count of air time: a's
        pieces and the receipts"""
        return sum(self.worst_s(len(a.dgrams[i])) for i in a.out | a.stale) + sum(w for w, _ in self.side.values())

    def busy(self):
        return bool(self.receipts) or self.active is not None or self.queued or self.test_wanted is not None

    def stop_all(self, why):
        """Nothing more can go (the radio gone, data mode off): what was going has failed"""
        self.receipts.clear()
        self.side.clear()
        if self.active is not None:
            self._fail(why)
        self.settling = None
        self.air_last = None

    # --- the panel's requests ---
    def command(self, kind, arg):
        if kind == "test":
            self._ask_test((arg or {}).get("kind", "link"))
        elif kind == "test_stop":
            if self.test_wanted is not None:
                self.test_wanted = None
                self._test(state="failed", error="Stopped")
            elif self.active is not None and self.active.kind == "test":
                self._fail("Stopped")

    def _ask_test(self, kind):
        st = self.store.settings()
        t = {"id": 0, "kind": "speed" if kind == "speed" else "link", "peer": st["peer_id"], "state": "queued",
             "t0": self.wall(), "acked": 0, "pieces": SPEED_PIECES if kind == "speed" else 1}
        if self.test and self.test.get("state") in ("queued", "running", "waiting"):
            return                  # one at a time: the one under way goes on
        if not st["peer_id"]:
            self.test = dict(t, state="failed", error="Set your other station's DMR ID first")
        elif not st["on"]:
            self.test = dict(t, state="failed", error="Turn DMR data on first")
        else:
            self.test, self.test_wanted = t, t["kind"]
        self.store.put("test", self.test, bump="test")

    def _test(self, **kw):
        if self.test is not None:
            self.test.update(kw)
            self.store.put("test", self.test, bump="test")

    # --- what goes to the radio next ---
    def next_dgram(self):
        """(dst, payload, ref) for the radio, or None. The driver answers with handed, unhand or refused"""
        if self.receipts:
            dst, payload, serial = self.receipts[0]
            return dst, payload, ("r", serial)
        if self.active is None and self.call and self.own_id:
            self._begin()
        a = self.active
        # One piece at a time until the other radio has acknowledged one: when it isn't there, only that first piece
        # is tried, not a second one behind it as well
        if a is None or a.next >= len(a.dgrams) or len(a.out) >= (WINDOW if a.acked else 1):
            return None
        # Never past 2.5 minutes on the air: a piece goes only if it fits with every try it may take, on top of the
        # radio's count so far and the most that everything of ours it has, or just had, can add to that count
        most = a.air_ms / 1000.0 + self._reserved_s(a) + AIR_SLACK_S
        if most + self.worst_s(len(a.dgrams[a.next])) > AIR_MAX_S:
            if a.stale or any(ended for _, ended in self.side.values()):
                self.poll_now = True    # the radio's count with what just ended in it: then there may be room
            elif not a.out and not self.side:
                why = "Stopped: the rest wouldn't fit in %.1f minutes on the air" % (AIR_MAX_S / 60)
                self._fail(why if a.kind == "test" else "%s. %d of its %d pieces were acknowledged" % (
                    why, a.acked, len(a.dgrams)))
            return None             # else what the radio has may take fewer tries than the worst: then there is room
        return a.dst, a.dgrams[a.next], ("p", a.serial, a.next)

    def _begin(self):
        if self.test_wanted is not None:
            kind, self.test_wanted = self.test_wanted, None
            peer, num = self.test["peer"], self.store.next_num()
            n = SPEED_PIECES if kind == "speed" else 1
            size = PAYLOAD_MAX if kind == "speed" else 64
            self.active = Item("test", peer, num, [test_dgram(self.call, num, i, n, size) for i in range(n)])
            self._test(id=num, state="running", bytes=sum(len(d) for d in self.active.dgrams), t0=self.wall())
            return
        m = self.store.next_out()
        self.queued = False
        if m is None:
            return
        num = self.store.next_num()
        try:
            if m["kind"] == "text":
                dgrams = [text_dgram(self.call, num, m["text"] or "")]
                if len(dgrams[0]) > PAYLOAD_MAX:
                    raise ValueError("The message is too long")
                extra = {}
            else:
                with open(self.store.path(m["file"]), "rb") as f:
                    blob = f.read()
                if not 0 < len(blob) <= FILE_MAX:
                    raise ValueError("The file is too big to go")
                n, c = pieces(len(blob)), crc(blob)
                name = clean_name(m["name"])
                dgrams = [file_dgram(self.call, num, i, n, len(blob), c, blob[i * PIECE:(i + 1) * PIECE],
                                     m["ftype"] or KIND_PLAIN, name) for i in range(n)]
                if max(len(d) for d in dgrams) > PAYLOAD_MAX:
                    raise ValueError("Its name is too long")
                extra = {"crc": c, "bytes": len(blob)}
        except (OSError, ValueError) as ex:
            self.store.set(m["id"], state="failed", error=str(ex) if isinstance(ex, ValueError) else
                           "Its file has gone")
            self.queued = True      # the next one, at the next look
            return
        self.active = Item(m["kind"], m["peer"], num, dgrams, row=m["id"])
        self.store.set(m["id"], num=num, pieces=len(dgrams), done=0, error=None, rcpt=None, air_ms=0, **extra)
        self.queued = True          # maybe more behind it

    def handed(self, ref):
        """The radio took it"""
        if ref[0] == "r":
            _, payload, serial = self.receipts.popleft()
            self.side[serial] = [self.worst_s(len(payload)), False]
            return
        a = self.active
        if a is None or ref[1] != a.serial:
            return
        a.out.add(ref[2])
        a.next = max(a.next, ref[2] + 1)
        if a.t_first is None:
            a.t_first = self.now()
            if a.row is not None:
                self.store.set(a.row, state="sending", t_sent=self.wall())

    def unhand(self, ref):
        """The radio had no room for it now: it goes again shortly"""

    def refused(self, ref, why):
        """The radio won't send it, and wouldn't the next time either"""
        if ref[0] == "r":
            self.receipts.popleft()
        elif self.active is not None and ref[1] == self.active.serial:
            self._fail(why)

    def ended(self, ref, end, detail=0):
        """The radio says how one it took ended"""
        if ref[0] == "r":
            if ref[1] in self.side:
                self.side[ref[1]][1] = True
            return
        a = self.active
        if a is None or ref[1] != a.serial or ref[2] not in a.out:
            return
        a.out.discard(ref[2])
        a.stale.add(ref[2])
        if end != DELIVERED:
            self._fail("The other radio (%d) didn't acknowledge it: 4 tries" % a.dst if end == NOT_DELIVERED else
                       "The radio didn't send it: %s" % DROP_WHY.get(detail, "dropped (%d)" % detail))
            return
        a.acked += 1
        if a.row is not None:
            self.store.set(a.row, done=a.acked)
        elif a.kind == "test":
            self._test(acked=a.acked)
        if a.acked == len(a.dgrams):
            self._acked()

    def _expect_receipt(self, peer):
        """The other Pi answers its own callsign's stations: ours, or one we haven't heard from yet"""
        known = self.calls.get(str(peer))
        return known is None or known == self.call

    def _acked(self):
        a, self.active = self.active, None
        took = self.now() - a.t_first if a.t_first is not None else 0.0
        self.settling, self.poll_now = a, True
        until = self.now() + RECEIPT_S
        if a.kind == "test":
            expect = self._expect_receipt(a.dst)
            self._test(state="waiting" if expect else "done", acked=a.acked, ack_s=round(took, 2), rcpt=None,
                       bps=round(self.test.get("bytes", 0) / took) if took > 0 else None)
            if expect:
                self.waiting[(a.dst, a.num)] = {"test": a.num, "until": until, "t": self.now()}
        elif self._expect_receipt(a.dst):
            self.store.set(a.row, state="acked", done=a.acked, t_ack=self.wall(), air_ms=a.air_ms)
            self.waiting[(a.dst, a.num)] = {"row": a.row, "until": until}
        else:
            self.store.set(a.row, state="acked", done=a.acked, t_ack=self.wall(), air_ms=a.air_ms, rcpt=0)

    def _fail(self, why):
        a, self.active = self.active, None
        self.poll_now = True
        if a.kind == "test":
            self._test(state="failed", error=why, acked=a.acked)
        else:
            self.store.set(a.row, state="failed", error=why, done=a.acked, air_ms=a.air_ms)

    # --- the radio's count of its own air time, at each POLL ---
    def air(self, total_ms):
        delta = 0 if self.air_last is None else max(0, int(total_ms) - self.air_last)
        self.air_last = int(total_ms)
        self.side = {k: v for k, v in self.side.items() if not v[1]}    # what ended is in the count now
        done, self.settling = self.settling, None
        if done is not None:        # the one just acknowledged: the driver asked at once, before the next began
            done.air_ms += delta
            if done.kind == "test":
                self._test(air_s=round(done.air_ms / 1000.0, 1))
            else:
                self.store.set(done.row, air_ms=done.air_ms)
            return
        a = self.active
        if a is None:
            return
        a.air_ms += delta
        a.stale.clear()             # what ended is in the count now
        if a.kind == "file" and delta:
            self.store.set(a.row, air_ms=a.air_ms)
        if a.air_ms >= AIR_MAX_S * 1000:    # next_dgram keeps it from this; the radio's own traffic could still
            self._fail("Stopped at %.1f minutes on the air: %d of its %d pieces were acknowledged" % (
                AIR_MAX_S / 60, a.acked, len(a.dgrams)))

    # --- what the radio heard ---
    def receive(self, src, sport, dport, flags, payload):
        if dport != PORT:
            return
        d = parse(payload)
        if d is None:
            return
        if d["kind"] == MAIL:
            if self.on_mail is not None:
                self.on_mail(src, d["call"], d["body"])
            return
        if not self.enabled:
            return                  # data mode is on for mail alone: messages and files are off on this Pi
        if self.calls.get(str(src)) != base(d["call"]):
            self.calls[str(src)] = base(d["call"])
            self.store.put("calls", dict(list(self.calls.items())[-50:]))
        mine = self.call is not None and base(d["call"]) == self.call
        try:
            if d["kind"] == "M":
                self._rx_text(src, d, mine)
            elif d["kind"] == "F":
                self._rx_file(src, d, mine)
            elif d["kind"] == "T":
                self._rx_test(src, d, mine)
            elif d["kind"] == "R":
                self._rx_receipt(src, d)
        except (ValueError, IndexError):
            pass                    # not as the format has it: not ours to guess at

    def _receipt(self, src, mine, num, *what):
        if mine and self.call:
            self.receipt_serial += 1
            self.receipts.append((src, receipt_dgram(self.call, num, *what), self.receipt_serial))

    def _rx_text(self, src, d, mine):
        text = d["body"][:TEXT_MAX].decode("utf-8", "replace")
        old = self.store.find_in(src, d["num"], self.wall() - DUP_S)
        if old is None or old["kind"] != "text" or old["text"] != text:
            self.store.add("in", src, "text", "received", call=d["call"], num=d["num"], text=text, bytes=len(d["body"]),
                           t=self.wall(), t_rcpt=self.wall())
        self._receipt(src, mine, d["num"], "M")

    def _rx_file(self, src, d, mine):
        a = d["args"]
        i, n, size, c = int(a[0]), int(a[1]), int(a[2]), int(a[3], 16)
        if not (0 <= i < n <= pieces(FILE_MAX) and 0 < size <= FILE_MAX and pieces(size) == n) or \
                len(d["body"]) != (PIECE if i < n - 1 else size - (n - 1) * PIECE):
            return
        key = (src, d["num"])
        inc = self.rx.get(key)
        if inc is not None and (inc.n, inc.size, inc.crc) != (n, size, c):
            self._rx_drop(key, "Another file came in its place")
            inc = None
        if inc is None:
            if len(self.rx) >= RX_MAX:
                return
            inc = self.rx[key] = Incoming(n, size, c, call=d["call"])
            old = self.store.find_in(src, d["num"], self.wall() - DUP_S)
            if old is not None and old["kind"] == "file" and old["state"] == "received" and old["crc"] == c:
                inc.again = True
            else:
                inc.row = self.store.add("in", src, "file", "receiving", call=d["call"], num=d["num"], bytes=size,
                                         pieces=n, crc=c, name="file", t=self.wall())
        inc.got[i] = d["body"]
        inc.last = self.now()
        if i == 0 and len(a) >= 6 and a[4] in (KIND_PHOTO, KIND_PACKED, KIND_PLAIN):
            inc.kind, inc.name = a[4], clean_name(" ".join(a[5:]))
            if inc.row is not None:
                self.store.set(inc.row, name=inc.name, ftype=inc.kind)
        if inc.row is not None:
            self.store.set(inc.row, done=len(inc.got))
        if len(inc.got) == n:
            del self.rx[key]
            self._rx_whole(src, d["num"], inc, mine)
        elif i == n - 1:
            self._receipt(src, mine, d["num"], "F", "miss", n - len(inc.got))

    def _rx_whole(self, src, num, inc, mine):
        blob = b"".join(inc.got[k] for k in range(inc.n))
        if inc.again:
            self._receipt(src, mine, num, "F", "ok")
            return
        try:
            if crc(blob) != inc.crc or inc.kind is None:
                raise ValueError("its check doesn't match")
            data = unpack_file(inc.kind, blob)
        except ValueError as ex:
            self.store.set(inc.row, state="failed", error="It came damaged: %s" % ex)
            self._receipt(src, mine, num, "F", "bad")
            return
        name = inc.name or "file"
        if inc.kind == KIND_PHOTO and not name.lower().endswith(".webp"):
            name += ".webp"
        w, h = (webp_size(data) if inc.kind == KIND_PHOTO else None) or (None, None)
        self.store.set(inc.row, state="received", file=self.store.save_file(name, data), name=name, orig=len(data),
                       w=w, h=h, done=inc.n, t_rcpt=self.wall())
        self._receipt(src, mine, num, "F", "ok")

    def _rx_drop(self, key, why):
        inc = self.rx.pop(key, None)
        if inc is not None and inc.row is not None:
            self.store.set(inc.row, state="failed", error="%s: %d of its %d pieces came" % (why, len(inc.got), inc.n))

    def _rx_test(self, src, d, mine):
        i, n = int(d["args"][0]), int(d["args"][1])
        if not 0 <= i < n <= 64:
            return
        key = (src, d["num"])
        inc = self.rx.get(key)
        if inc is None:
            if len(self.rx) >= RX_MAX and n > 1:
                return
            inc = self.rx[key] = Incoming(n)
        inc.got[i] = b""
        inc.last = self.now()
        if i == n - 1:
            del self.rx[key]
            self._receipt(src, mine, d["num"], "T", len(inc.got))

    def _rx_receipt(self, src, d):
        a = d["args"]
        w = self.waiting.get((src, d["num"]))
        if a[0] == "T":
            if w is not None and "test" in w and self.test and self.test.get("id") == d["num"]:
                del self.waiting[(src, d["num"])]
                self._test(state="done", rcpt=int(a[1]), rcpt_s=round(self.now() - w["t"], 2))
            return
        m = self.store.find_out(src, d["num"])
        if m is None or a[0] != ("M" if m["kind"] == "text" else "F"):
            return
        self.waiting.pop((src, d["num"]), None)
        if a[0] == "M" or a[1] == "ok":
            self.store.set(m["id"], state="received", rcpt=1, t_rcpt=self.wall())
        elif a[1] == "miss":
            self.store.set(m["id"], state="failed", rcpt=1, t_rcpt=self.wall(), error="The other Pi missed %d of its "
                           "%d pieces" % (int(a[2]), m["pieces"]))
        else:
            self.store.set(m["id"], state="failed", rcpt=1, t_rcpt=self.wall(),
                           error="It reached the other Pi damaged")

    # --- every loop ---
    def tick(self):
        now = self.now()
        if now >= self.next_look:
            self.next_look = now + 0.25
            if not self.queued and self.active is None:
                self.queued = self.store.next_out() is not None
            for key, w in list(self.waiting.items()):
                if now >= w["until"]:
                    del self.waiting[key]
                    if "test" in w:
                        if self.test and self.test.get("id") == w["test"] and self.test.get("state") == "waiting":
                            self._test(state="done", rcpt=None)
                    else:
                        m = self.store.msg(w["row"])
                        if m is not None and m["state"] == "acked":
                            self.store.set(w["row"], rcpt=0)
            for key, inc in list(self.rx.items()):
                if now - inc.last > RX_IDLE_S:
                    self._rx_drop(key, "It stopped coming")
