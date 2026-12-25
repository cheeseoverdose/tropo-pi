# radio_power.py - the transmit power mail goes at, picked on the Pi's Mail page, for radio_link.py (the cable's one
# owner): Tropo's debug link (docs/spec/debuglink.md in the firmware: APRS SET 3.16, RADIO 3.8, and GET_VIEW's core
# and aprs_set sections, 3.7).
#
# The radio keys each transmission at one of its own power levels, and which one is the radio's business: packet and
# the 70 cm link's bursts go at its APRS power (Tools > APRS > Power: "As channel", or a level of its own), DMR data at
# the power of the channel it is on. Mail's setting "power" (mail_store.py) is None, the radio's own, and then nothing
# here changes anything on the radio; or one of the radio's levels, and then the Pi puts that level on the radio while
# mail has the radio, and puts back what was there when it no longer has:
#
#   FM packet, the 70 cm link   the radio's APRS power: APRS SET, field 24 (0 the radio's current level, n its level
#                               n - 1), read in aprs_set as set.aprs_power. The radio saves it like a change on its
#                               own screen, and whatever else it sends as APRS or packet goes at it meanwhile
#   DMR data                    the radio's power where it is: RADIO operation 7, by as many steps as it takes, as the
#                               radio's own power key does it (on a channel a change for now, which the radio drops
#                               when the channel changes; in the VFO the VFO's own), read in core as power
#
# Mail has the radio (each driver's mail_has_radio): in the field from a check-in's first frame until its last has
# gone; at a home station or a relay for as long as it answers, on its channel. The drivers hold mail's frames back
# until the level is on the radio (waiting(): a read and a write, a moment), and never for long: a radio that won't
# take the level keeps its own power, the check-in goes on, and the page says so.
#
# What was on the radio is written to the mail store ("power_hold") before the radio is touched, so a Pi that stops
# in the middle still puts it back when it runs again. And it is put back only where the radio is still as the Pi
# left it: an owner who changed the power on the radio meanwhile keeps their change.

import sqlite3
import struct
import time

import radio_aprs

GET_VIEW, RADIO, APRS = 0x09, 0x0A, 0x11
SEC_CORE, SEC_APRS_SET = 0, 14
RADIO_OP_POWER = 7
APRS_OP_SET, APRS_F_POWER = 5, 24
NAMES = ("0.5 W", "1 W", "2.5 W", "5 W", "8 W")     # the DM-32UV's levels, lowest first, as the codeplug editor names
TOP_2M = "9 W"                                      # them: on 2 m its top level is 9 W
TICK_S = 0.25               # mail's settings looked at this often
CHECK_S = 20.0              # the level is on the radio: still there? asked this often
VIEW_S = 30.0               # with mail set up and nothing to do: what the radio is at, for the page
LINGER_S = 4.0              # mail let go of the radio: its own power back after this (a gap isn't the end)
START_S = 8.0               # the radio found: nothing is put back before the drivers have asked it how it is
VERIFY_S = 0.1              # a power step asked of the radio (it queues it): looked at after this
VERIFY_TRIES = 4            # ... this often
RETRY_S = 0.5               # an exchange that failed: again after this
BUSY_S = 0.05               # the radio said "busy" (a request under 20 ms after another): again after this
BUSY_MAX = 20               # ... this often in a row at most
TRIES = 3                   # failures in a row, then the radio keeps its own power
WAIT_MAX_S = 3.0            # mail's frames wait for the level this long at most
OLD = "This radio's firmware can't have its power set from here: update Tropo (More > Firmware)"
SLOW = "The radio didn't take mail's power in time: it sends at its own"


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def way_of(st):
    """How a check-in travels by these mail settings: "fm", "dmr" or "70cm" (a relay passes packets on: FM)"""
    return "fm" if st.get("role") == "relay" else st.get("link") or "fm"


def page(st, seen):
    """What the Mail page's power picker shows: the level names for the way mail goes, the level set (None: the
    radio's own), and how the radio stands by the bridge's status (seen: its mail_power, or None)"""
    seen = seen if isinstance(seen, dict) and seen.get("radio") else {}
    way = way_of(st)
    names = list(NAMES)
    hz = float(st.get("mhz") or 0) * 1e6 if way == "fm" else 432e6 if way == "70cm" else seen.get("tx_hz") or 0
    if way == "dmr" and not hz:
        names[-1] = "%s or %s" % (names[-1].split()[0], TOP_2M)     # the channel isn't known here: either band's
    elif hz < 300e6:
        names[-1] = TOP_2M
    level = st.get("power")
    own = seen.get("own")
    return {"way": way, "names": names, "level": level if isinstance(level, int) and 0 <= level < len(names) else None,
            "own": own if isinstance(own, int) and 0 <= own < len(names) else None,
            "held": bool(seen.get("held")), "note": seen.get("note")}


class Control:
    """request(cmd, payload) is radio_link's request (raising link_error, and no_answer when the radio is gone);
    status(**kw) the bridge's status file: mail_power, what the Mail page shows of the radio. use(): the way mail has
    the radio now ("fm", "dmr" or "70cm"), or None; mail(): a mail_link.Service, for mail's settings and its store"""

    def __init__(self, request, status, log, use, mail, now=time.monotonic, wall=time.time, link_error=Exception,
                 no_answer=None):
        self.request, self.status, self.log, self.use, self.mail = request, status, log, use, mail
        self.now, self.wall, self.link_error, self.no_answer = now, wall, link_error, no_answer
        self.radio = None           # the radio's id
        self.level = None           # mail's setting: None the radio's own, else one of its levels
        self.role, self.way = "off", "fm"
        self.hold = None            # what the Pi put on the radio: {"radio", "how", "level", "set", "was", "where"}
        self.kept = None            # ... as the mail store has it
        self.sure = False           # ... and the radio is known to have it (it took it, or was read since)
        self.verify = None          # a power step asked of the radio: (looks left, when to look)
        self.count = None           # how many levels the radio has
        self.seen = {}              # the radio as last read: "level" (where it is), "aprs" (its APRS power), "tx_hz"
        self.gave_up = None         # (how, level) the radio wouldn't take: it keeps its own power, mail goes on
        self.note = None            # ... and why, for the page
        self.tries = self.busy_n = 0
        self.idle_since = None      # when mail let go of the radio
        self.wait_since = None      # since when mail's frames wait
        self.quiet_until = 0.0
        self.next_tick = self.next_try = self.next_check = self.next_view = 0.0
        self.said = None
        self.logged = None
        self.broken = False         # a fault of its own stopped it: off until the radio is found again

    # --- the radio found, or gone ---
    def reset(self, radio):
        """radio_link found the radio (its id) or lost it (None)"""
        self.radio, self.broken = radio, False
        self.verify, self.gave_up, self.note, self.count, self.seen = None, None, None, None, {}
        self.tries = self.busy_n = 0
        self.idle_since = self.wait_since = None
        self.next_tick = self.next_try = self.next_check = self.next_view = 0.0
        self.hold, self.kept, self.sure = None, None, False
        if radio is not None:
            self.quiet_until = self.now() + START_S
            rec = self._stored()
            self.kept = rec
            if rec is not None and rec["radio"] == radio:
                self.hold = rec     # ours from before (the cable out and in, the Pi stopped): held, or to put back
        self._report()

    def fail(self, e):
        """radio_link's, when anything here went wrong that isn't the cable's: said once, and mail's power is left
        alone until the radio is found again. The radio's other work on the cable goes on"""
        if not self.broken:
            self.broken = True
            self.verify, self.wait_since = None, None
            self.log("Mail power: stopped by a fault of its own (%r): the radio keeps the power it has" % (e,))

    def busy(self):
        """Something for the radio at once: radio_link loops faster"""
        if self.radio is None or self.level is None or self.broken:
            return False
        t = self._target(self.use())
        return t is not None and not self._settled(t)

    # --- mail's store: the settings, and what the radio had before ---
    def _store(self):
        svc = self.mail()
        return svc.store if svc is not None else None

    def _stored(self):
        try:
            db = self._store()
            rec = db.get("power_hold") if db is not None else None
        except (sqlite3.Error, ValueError) as e:
            self._say("mail's store couldn't be read (%s)" % e)
            return None
        if not isinstance(rec, dict) or rec.get("how") not in ("aprs", "radio") or \
                not all(isinstance(rec.get(k), int) for k in ("level", "set", "was")):
            return None
        return {"radio": rec.get("radio"), "how": rec["how"], "level": rec["level"], "set": rec["set"],
                "was": rec["was"], "where": rec.get("where")}

    def _keep(self, rec):
        """What the Pi put on the radio and what was there, kept in mail's store (None: nothing of ours is there)"""
        if rec == self.kept or (rec is None and self.kept is not None and self.kept["radio"] != self.radio):
            return                          # (another radio's stays until this one has something of its own)
        try:
            db = self._store()
            if db is not None:
                db.put("power_hold", rec)
        except sqlite3.Error as e:          # not kept: the radio's own still goes back, unless the Pi stops meanwhile
            self._say("what the radio had couldn't be written down (%s)" % e)
        self.kept = rec

    def _refresh(self, now):
        if now < self.next_tick:
            return
        self.next_tick = now + TICK_S
        try:
            svc = self.mail()
            st = svc.settings() if svc is not None else {}
        except (sqlite3.Error, ValueError):
            return                          # mail's store can't be read just now: as it was
        level = st.get("power")
        was = (self.level, self.role, self.way)
        self.level = level if isinstance(level, int) and not isinstance(level, bool) and level >= 0 else None
        self.role, self.way = st.get("role", "off"), way_of(st)
        if (self.level, self.role, self.way) != was:
            if self.level is None:
                self.note = None            # the radio's own power: nothing of ours to say
            self.next_view = 0.0            # the page's other way, or its first look: the radio asked soon
            self._report()

    # --- what mail wants on the radio ---
    def _target(self, way):
        """(how, level) for the way mail has the radio; None: the radio's own"""
        if way is None or self.level is None:
            return None
        return ("radio" if way == "dmr" else "aprs"), self.level

    def _settled(self, t):
        """Nothing more to do for it now: it is on the radio, or the radio wouldn't take it"""
        h = self.hold
        return self.gave_up == t or (h is not None and self.sure and (h["how"], h["level"]) == t)

    def waiting(self, way):
        """A driver's, before it hands the radio a frame of mail: True while mail's power isn't on the radio yet"""
        if self.radio is None or self.broken:
            return False
        try:
            now = self.now()
            self._refresh(now)
            t = self._target(way if self.use() == way else None)
            if t is None or self._settled(t):
                self.wait_since = None
                return False
            if self.wait_since is None:
                self.wait_since = now
            elif now - self.wait_since > WAIT_MAX_S:
                self._give_up(t, SLOW)
                self._report()
                return False
            return True
        except Exception as e:      # never the reason a frame doesn't go
            self.fail(e)
            return False

    # --- radio_link's turn-taking ---
    def due(self, now):
        if self.radio is None or self.broken:
            return False
        self._refresh(now)
        t = self._target(self.use())
        if t is None:
            if self.idle_since is None:
                self.idle_since = now
            self.gave_up, self.wait_since = None, None
            if self.hold is not None:       # ours is on the radio and mail has let go: back to the radio's own
                return now >= max(self.next_try, self.quiet_until, self.idle_since + LINGER_S)
            return self.role != "off" and now >= self.next_view
        self.idle_since = None
        self.quiet_until = 0.0              # mail has the radio: its driver has asked it how it is
        if self.gave_up == t:
            return now >= self.next_view
        if self.verify is not None:
            return now >= self.verify[1]
        if self._settled(t):
            return now >= self.next_check
        return now >= self.next_try

    def step(self, now):
        """One exchange with the radio (a few requests at most)"""
        t = self._target(self.use())
        try:
            if t is None:
                if self.hold is not None:
                    self._restore(now)
                else:
                    self._look(now)
            elif self.gave_up == t:
                self._look(now)
            elif self.hold is not None and self.hold["how"] != t[0]:
                self._restore(now)          # the other way's back first: this way's at the next turn
            elif self.verify is not None:
                self._verify(now, t)
            else:
                self._apply(now, t)
            self.busy_n = 0
        except self.link_error as e:
            if self.no_answer is not None and isinstance(e, self.no_answer):
                raise                       # radio_link counts it: three and the radio is gone
            self._trouble(now, t, e)
        self._report()

    # --- the radio, read ---
    def _view(self, section):
        return radio_aprs.parse_view(self.request(GET_VIEW, bytes([section])))[1]

    def _core(self):
        """Where the radio is: its power level there, how many it has, the frequency it sends on"""
        v = self._view(SEC_CORE)
        self.count = _int(v.get("power_count"), 0)
        self.seen.update(level=_int(v.get("power")), tx_hz=_int(v.get("tx_hz"), 0))
        return v

    @staticmethod
    def _where(v):
        """The place whose power the radio's power key changes: the VFO (its own, whatever it is tuned to), or the
        channel it is on (the same one whatever moves its frequencies for now: a split, a satellite's Doppler)"""
        if v.get("vfo") == "1":
            return ["vfo", v.get("vfo_index")]
        return ["ch", v.get("zone_index"), v.get("zone_pos"), v.get("channel_number")]

    def _read(self, how):
        """(the value mail's level would replace, where it is): the radio's APRS power, or its level where it is"""
        if how == "aprs":
            if self.count is None:
                self._core()                # how many levels the radio has: asked once
            v = self._view(SEC_APRS_SET)
            cur = _int(v.get("set.aprs_power"))
            self.seen["aprs"] = cur
            return cur, None
        v = self._core()
        return self.seen["level"], self._where(v)

    def _look(self, now):
        """Nothing to change: what the radio is at, for the page"""
        self.next_view = now + VIEW_S       # first: a failure waits too
        self._core()
        if self.way != "dmr":
            self.seen["aprs"] = _int(self._view(SEC_APRS_SET).get("set.aprs_power"))

    # --- the radio, changed ---
    def _send(self, how, value, cur):
        if how == "aprs":
            self.request(APRS, struct.pack("<BBI", APRS_OP_SET, APRS_F_POWER, value))
        else:
            self.request(RADIO, struct.pack("<Bb", RADIO_OP_POWER, value - cur))

    def _name(self, how, value):
        """A level in words, for the log (the top one by what it is: 8 W on 70 cm, 9 W on 2 m)"""
        level = value - 1 if how == "aprs" else value
        if how == "aprs" and value == 0:
            return '"As channel"'
        if self.count and level == self.count - 1:
            return "full power"
        return NAMES[level] if 0 <= level < len(NAMES) else "level %d" % level

    def _apply(self, now, t):
        """Mail's level onto the radio, if it isn't there; what was there kept first"""
        how, level = t
        cur, where = self._read(how)
        if cur is None:
            return self._give_up(t, OLD if how == "aprs" else "The radio didn't say what power it is at")
        if not self.count:
            return self._give_up(t, "This radio has no power levels to pick from")
        if not 0 <= cur <= (255 if how == "aprs" else self.count - 1):
            return self._give_up(t, "The radio says its power is one it doesn't have")
        want = min(level, self.count - 1) + (1 if how == "aprs" else 0)
        h = self.hold
        ours = h is not None and h["how"] == how and h["set"] == cur and h.get("where") == where
        rec = {"radio": self.radio, "how": how, "level": level, "set": want, "was": h["was"] if ours else cur,
               "where": where}
        if cur != want:
            self._keep(rec)                 # before the radio is touched: a Pi that stops here still puts it back
            self.hold, self.sure, self.verify = rec, False, None
            self._send(how, want, cur)
            if how == "radio":
                self.verify = (VERIFY_TRIES, now + VERIFY_S)    # the radio queues it: looked at in a moment
            else:
                self.sure = True            # the radio answers once it is in force
            self.log("Mail power: %s on the radio for mail; %s was %s" % (
                self._name(how, want), "its APRS power" if how == "aprs" else "its power where it is",
                self._name(how, rec["was"])))
        else:
            self._keep(rec if rec["was"] != want else None)     # there already: the radio's own, or ours from before
            self.hold, self.sure, self.verify = rec, True, None
        self.tries, self.note = 0, None
        self.next_check = now + CHECK_S

    def _verify(self, now, t):
        """The power step asked of the radio: there now?"""
        left, _ = self.verify
        cur, where = self._read("radio")
        if cur == self.hold["set"] and where == self.hold["where"]:
            self.verify, self.sure = None, True
            self.next_check = now + CHECK_S
        elif left > 1:
            self.verify = (left - 1, now + VERIFY_S)
        else:
            self._give_up(t, "The radio didn't change its power: it sends at its own")

    def _restore(self, now):
        """The radio's own back, where the radio is still as the Pi left it"""
        h, self.verify = self.hold, None
        cur, where = self._read(h["how"])
        if cur is not None and cur == h["set"] and where == h.get("where") and h["was"] != h["set"] and \
                0 <= h["was"] <= 255 and abs(h["was"] - cur) <= 127:
            self._send(h["how"], h["was"], cur)
            self.log("Mail power: the radio's own %s is back, %s" % (
                "APRS power" if h["how"] == "aprs" else "power where it is", self._name(h["how"], h["was"])))
            if h["how"] == "aprs":
                self.seen["aprs"] = h["was"]
            else:
                self.seen["level"] = h["was"]
        self.hold, self.sure = None, False
        self._keep(None)
        self.tries = 0
        self.next_view = now + VIEW_S

    # --- when it doesn't go ---
    def _give_up(self, t, why):
        self.gave_up, self.note, self.verify, self.wait_since = t, why, None, None
        self.tries = 0
        self.next_view = self.now() + VIEW_S
        self._say(why)

    def _say(self, text):
        if text != self.logged:
            self.logged = text
            self.log("Mail power:", text)

    def _trouble(self, now, t, e):
        text = str(e)
        if text == "busy" and self.busy_n < BUSY_MAX:
            self.busy_n += 1
            self.next_try = now + BUSY_S
            if self.verify is not None:
                self.verify = (self.verify[0], now + BUSY_S)
            return
        self.busy_n = 0
        self.tries += 1
        self.next_try = now + RETRY_S
        if self.verify is not None:
            self.verify = (self.verify[0], now + RETRY_S)
        old = text in ("unknown command", "unavailable", "bad argument")
        if t is not None and self.gave_up != t and not self._settled(t):
            if old or self.tries >= TRIES:
                self._give_up(t, OLD if old else "The radio didn't take mail's power (%s): it sends at its own" % text)
        elif t is None and self.hold is not None:
            if old or self.tries >= TRIES:  # it can't be put back: said, and let be
                self._say("The radio's own power couldn't be put back (%s): look at Tools > APRS > Power on the radio"
                          % text if self.hold["how"] == "aprs" else
                          "The radio's own power couldn't be put back (%s)" % text)
                self.hold, self.sure, self.tries = None, False, 0
                self._keep(None)
        else:
            self.tries = 0
            self.next_view = self.next_check = now + VIEW_S     # a look that failed: no hurry
            self._say("the radio didn't say what it is at (%s)" % text)

    # --- for the page ---
    def _own(self):
        """The level the radio sends mail at by its own setting, the way mail goes; None when it isn't known"""
        h = self.hold
        level = self.seen.get("level")
        if self.way == "dmr":
            return h["was"] if h is not None and h["how"] == "radio" else level
        a = h["was"] if h is not None and h["how"] == "aprs" else self.seen.get("aprs")
        if a is None:
            return None
        if a == 0:                          # "As channel": the level where the radio is (ours, while ours is there)
            return h["was"] if h is not None and h["how"] == "radio" else level
        return min(a, self.count or a) - 1

    def _report(self):
        h = self.hold
        st = {"radio": self.radio is not None, "count": self.count, "own": self._own() if self.radio else None,
              "tx_hz": self.seen.get("tx_hz"),
              "held": {"how": h["how"], "level": h["level"]} if h is not None and self.sure else None,
              "note": self.note}
        if st != self.said:
            self.said = st
            self.status(mail_power=dict(st, updated=self.wall()))
