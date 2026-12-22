# radio_sat.py - the radio tuned to a satellite from the Pi, for radio_link.py (the cable's one owner): Tropo's debug
# link (SATELLITE 0x26: its TRACK operation, docs/spec/satellite.md 6.1 in the firmware, and the inventory and the
# frequency profiles it lists; the radio's state in GET_VIEW's core section).
#
# The radio does the work. Asked to follow a satellite it holds, it sets the downlink, the uplink and the uplink's
# tone from the frequency profile loaded with it (More > Satellites > Load into the radio), opens the satellite's
# screen, and corrects both frequencies for Doppler by itself through the pass, from its own GPS position and clock:
# exactly what picking the pass on its Tools > Satellite does, with every rule of the radio's still in force (it
# changes nothing under a transmission, Back on the radio ends it and puts the channel back). The Pi starts it, stops
# it, and reads how it goes for the page: the satellite followed, the frequencies as Doppler moves them, whether it
# is up. A pass picked on the radio itself shows on the page the same way.
#
# Auto (the page's "Tune by itself"): with no page open, when one of the satellites in the radio rises on a pass that
# gets high enough, the Pi has the radio follow it, and when it sets, has the radio go back to the channel it was on.
# The Pi works the passes out itself (sat_calc.py) from its own copy of the elements, for where and when the radio's
# GPS says it is: no fix, no Auto (the radio couldn't correct for Doppler without one either). It starts nothing
# while something of ours is going through the radio (a mail check-in, a message on the link), follows one satellite
# at a time (the one that tops out highest when two are up), and leaves alone a pass its owner stopped. A satellite
# picked by hand that isn't up yet stays picked: Auto only takes over one that is in view, to end it when it sets.

import struct
import time

import radio_aprs
import sat_calc
import sat_store

GET_VIEW, SATELLITE = 0x09, 0x26
SEC_CORE = 0
OP_INFO, OP_LIST, OP_PROFILE_VALUES, OP_TRACK = 0, 1, 11, 0x40
FEATURE, FEATURE_TRACK = "SATELLITE_TLE", "SATELLITE_HOST_TRACK"
STATUS = {0: "off", 1: "unavailable", 2: "below", 3: "visible"}   # the radio's own word on the satellite it follows
VIEW_IDLE_S = 10.0          # the radio's tracking read this often for the page: a pass picked on the radio shows too
VIEW_TRACK_S = 2.0          # ... and this often while it follows one: its frequencies as Doppler moves them
FOLLOW_S = 0.5              # a start or a stop asked for: how it went, looked at this often
WATCH_S = 6.0               # ... for this long: then the radio didn't do it
AUTO_S = 5.0                # Auto looks at the sky this often
AUTO_RETRY_S = 60.0         # a satellite the radio wouldn't follow for Auto: tried again after this
ASK_MAX_S = 20.0            # the page's ask is carried out within this of the tap, or not at all
SET_DEG = -1.0              # Auto ends a pass once the satellite is this far under the horizon: a few seconds' margin
ELEMENTS_MAX_S = sat_store.RADIO_MAX_DAYS * 86400   # Auto goes by no elements older than the radio would take
NO_RADIO = "The radio isn't answering on the programming cable"
NO_SAT = "The radio's firmware has no satellite tracking: install the newest build (More > Firmware)"
NO_TRACK = "The radio's firmware can't be tuned from the Pi yet: install the newest build (More > Firmware)"


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class Control:
    """request(cmd, payload) is radio_link's request (raising link_error, and no_answer when the radio is gone);
    status(**kw) the bridge's status file: sat_radio (the radio's satellites and its tracking, as the page shows them)
    and sat_track (how the last start or stop went). fix(): where and when the radio's GPS says it is now ({"lat",
    "lon", "alt", "t"}, or None without a fix); busy(): what of ours is going through the radio (text), or None;
    store: sat_store (the page's settings, the Pi's elements, what the radio holds)"""

    def __init__(self, request, status, log, now=time.monotonic, wall=time.time, link_error=Exception, no_answer=None,
                 fix=None, busy=None, store=sat_store):
        self.request, self.status, self.log, self.now, self.wall = request, status, log, now, wall
        self.link_error, self.no_answer = link_error, no_answer
        self.fix, self.busy_with, self.store = fix or (lambda: None), busy or (lambda: None), store
        self.radio, self.built, self.can = None, False, False
        self.inv = []               # the radio's satellites, in its order: [(catalog number, the elements' epoch)]
        self.profiles = {}          # catalog number -> {"rx_hz", "tx_hz", "tone"}: what it tunes for each
        self.capacity = 0
        self.inv_due = False
        self.inv_asked = None       # the place in the radio's list that this list was read again for
        self.inv_t = 0.0            # when the inventory last changed, as read here
        self.view, self.view_t = None, 0.0
        self.next_view = 0.0
        self.ask = None             # what the page asked: ("sat_track", {"norad", "name"}) or ("sat_stop", {})
        self.watch = None           # a start or a stop on its way: {"kind", "norad", "name", "by", "until", "next"}
        self.result = None
        self.auto_on = False
        self.next_auto = 0.0
        self.owned = None           # the satellite Auto has the radio follow (it started it, or took it over in view)
        self.skip = {}              # catalog number -> True: this pass was stopped by its owner; Auto leaves it
        self.retry = {}             # catalog number -> when Auto may ask the radio for it again
        self.passes = {}            # catalog number -> sat_calc.pass_now's answer, kept until that pass is over
        self.recs = {}              # (l1, l2) -> sat_calc's record
        self.auto = {"on": False, "state": "off"}

    # --- the radio found, or gone ---
    def reset(self, radio, features=None):
        """radio_link found the radio (its id, its VERSION features) or lost it (None)"""
        self.radio = radio
        features = features or []
        self.built = radio is not None and FEATURE in features
        self.can = self.built and FEATURE_TRACK in features
        self.inv, self.profiles, self.view, self.watch = [], {}, None, None
        self.inv_due, self.inv_asked = self.built, None
        self.next_view = self.next_auto = 0.0
        self.owned = None
        if self.ask is not None and radio is None:
            self._result("refused", error=NO_RADIO, **self._who(self.ask[1]))
            self.ask = None
        self._report()

    def busy(self):
        """A start or a stop is on its way: radio_link loops faster"""
        return self.radio is not None and (self.ask is not None or self.watch is not None)

    def command(self, kind, arg):
        """The page's: sat_track {"norad", "name"} or sat_stop {}. The newest wins"""
        arg = dict(arg or {})
        if kind not in ("sat_track", "sat_stop"):
            return
        t = arg.get("t")
        if isinstance(t, (int, float)) and abs(self.wall() - t) > ASK_MAX_S:
            self.log("Satellites: an ask from %d s ago wasn't carried out" % (self.wall() - t))
            return                      # it waited while the bridge was away (a job had the cable): not now
        if self.radio is None:
            self._result("refused", error=NO_RADIO, **self._who(arg))
            return
        self.ask = (kind, arg)

    def due(self, now):
        if self.radio is None or not self.built:
            return self.ask is not None
        return self.ask is not None or self.inv_due or self._view_due(now) or \
            (self.watch is not None and now >= self.watch["next"]) or now >= self.next_auto

    def _view_due(self, now):
        """The radio's view is read when its time comes: once for a radio that holds no satellite (it follows none)"""
        return now >= self.next_view and (bool(self.inv) or self.view is None)

    def step(self, now):
        """One exchange with the radio (a few requests at most): the most urgent due"""
        try:
            if self.ask is not None:
                kind, arg = self.ask
                self.ask = None
                try:
                    if kind == "sat_track":
                        self._start(arg, now, "page")
                    else:
                        self._stop(arg, now, "page")
                except ValueError as e:
                    self.watch = None
                    self._result("refused", error=str(e), **self._who(arg))
            elif self.inv_due:
                self._inventory()
            elif (self.watch is not None and now >= self.watch["next"]) or self._view_due(now):
                self._read(now)
                if self.watch is not None:
                    self._follow(now)
            elif now >= self.next_auto:
                self._auto(now)
        except self.link_error as e:
            if self.no_answer is not None and isinstance(e, self.no_answer):
                raise                   # radio_link counts it: three and the radio is gone
            self.log("Satellites:", e)
            self.inv_due = False
            self.next_view = max(self.next_view, now + 2.0)
            self.next_auto = max(self.next_auto, now + AUTO_S)
            if self.watch is not None:
                self.watch["next"] = now + 1.0

    # --- what the radio holds, and what it is doing ---
    def _inventory(self):
        """The radio's satellites and their frequency profiles (three small requests): for the page, and so that a
        satellite's place in the radio's list says which one it follows"""
        self.inv_due = False
        d = self.request(SATELLITE, bytes([OP_INFO]))
        if len(d) < 5:
            raise self.link_error("a satellite answer too short to read")
        _version, capacity, count = struct.unpack_from("<BHH", d, 0)
        inv = []
        while len(inv) < min(count, 64):
            d = self.request(SATELLITE, struct.pack("<BH", OP_LIST, len(inv)))
            n = d[0] if d else 0
            if n == 0 or len(d) < 1 + n * 8:
                break
            inv += [struct.unpack_from("<II", d, 1 + i * 8) for i in range(n)]
        profiles = {}
        if inv:
            try:
                d = self.request(SATELLITE, bytes([OP_PROFILE_VALUES]))
                for i in range(d[0] if d and len(d) >= 1 + d[0] * 14 else 0):
                    cid, rx, tx, tone = struct.unpack_from("<IIIH", d, 1 + i * 14)
                    profiles[cid] = {"rx_hz": rx, "tx_hz": tx, "tone": tone}
            except self.link_error as e:
                if self.no_answer is not None and isinstance(e, self.no_answer):
                    raise
                # An inventory without profiles (elements only, or an older build): nothing to tune to
        if (inv, profiles, capacity) != (self.inv, self.profiles, self.capacity) or not self.inv_t:
            self.inv, self.profiles, self.capacity, self.inv_t = inv, profiles, capacity, self.wall()
            self.passes.clear()
            try:                        # for the page's list of what the radio holds (as a read from there leaves it)
                self.store.radio_seen({"uid": self.radio, "capacity": capacity, "inventory": [list(x) for x in inv],
                                       "profiles": [dict(catalog_id=c, rx_hz=p["rx_hz"], tx_hz=p["tx_hz"],
                                                         tx_tone_tenths=p["tone"]) for c, p in profiles.items()]},
                                      now=self.wall())
            except OSError as e:
                self.log("Satellites: what the radio holds wasn't kept:", e)
        self._report()

    def _read(self, now):
        v = radio_aprs.parse_view(self.request(GET_VIEW, bytes([SEC_CORE])))[1]
        was = self.tracking()
        self.view, self.view_t = v, self.wall()
        t = self.tracking()
        if t is not None and t["norad"] is None and self.inv_asked != t["index"]:
            self.inv_due, self.inv_asked = True, t["index"]     # one this list doesn't have: loaded since. Read once
        elif t is None or t["norad"] is not None:
            self.inv_asked = None
        self.next_view = now + (FOLLOW_S if self.watch is not None else VIEW_TRACK_S if t is not None else VIEW_IDLE_S)
        if (was is None) != (t is None) or (was and t and was["norad"] != t["norad"]):
            self.next_auto = now        # Auto sees it at once: a pass stopped on the radio isn't started again
            if self.watch is None:      # not ours: picked, changed or stopped on the radio itself
                if t is None:
                    self._result("stopped", note="Stopped on the radio", norad=was["norad"], by="radio")
                elif t["norad"] is not None:
                    self._result("tracking", norad=t["norad"], by="radio")
        self._report()

    def tracking(self):
        """The satellite the radio follows now, as its view says: {"norad" (None: not one in the list read), "index",
        "status", "rx_hz", "tx_hz"}, or None"""
        v = self.view
        if not v or v.get("satellite.tracking") != "1":
            return None
        i = _int(v.get("satellite.index"), -1)
        return {"norad": self.inv[i][0] if 0 <= i < len(self.inv) else None, "index": i,
                "status": STATUS.get(_int(v.get("satellite.status")), "off"),
                "rx_hz": _int(v.get("rx_hz")), "tx_hz": _int(v.get("tx_hz"))}

    def _report(self):
        t = self.tracking() if self.radio is not None else None
        out = {"radio": self.radio is not None, "built": self.built, "can_track": self.can, "tracking": t is not None,
               "inventory": [list(x) for x in self.inv], "capacity": self.capacity, "inv_t": self.inv_t,
               "auto": dict(self.auto), "updated": self.wall()}
        if t is not None:
            p = self.profiles.get(t["norad"]) or {}
            out.update(norad=t["norad"], status=t["status"], rx_hz=t["rx_hz"], tx_hz=t["tx_hz"],
                       nominal_rx_hz=p.get("rx_hz"), nominal_tx_hz=p.get("tx_hz"), tone=p.get("tone"),
                       state=(self.view or {}).get("state"), owned=self.owned is not None and self.owned == t["norad"])
        self.status(sat_radio=out)

    def _result(self, state, error=None, note=None, norad=None, name=None, by="page"):
        self.result = {"state": state, "error": error, "note": note, "norad": norad, "name": name, "by": by,
                       "t": self.wall()}
        self.status(sat_track=self.result)

    @staticmethod
    def _who(arg):
        return {"norad": arg.get("norad"), "name": arg.get("name")}

    # --- a start, a stop ---
    def _track(self, enable, norad=0):
        self.request(SATELLITE, struct.pack("<BBI", OP_TRACK, 1 if enable else 0, norad))

    def _check(self):
        if not self.built:
            raise ValueError(NO_SAT)
        if not self.can:
            raise ValueError(NO_TRACK)

    def _start(self, arg, now, by):
        norad, name = _int(arg.get("norad")), arg.get("name") or "#%s" % arg.get("norad")
        self._check()
        doing = self.busy_with()
        if doing:
            raise ValueError("%s is going through the radio: wait for it, or stop it first" % doing)
        self._inventory()               # what it holds now, not when the cable went in
        if norad not in [c for c, _ in self.inv]:
            raise ValueError("%s isn't in the radio yet: add it to the radio's ten and tap Load into the radio" % name)
        if norad not in self.profiles:
            raise ValueError("The radio has no frequencies for %s: tap Load into the radio" % name)
        try:
            self._track(True, norad)
        except self.link_error as e:
            if self.no_answer is not None and isinstance(e, self.no_answer):
                raise
            raise ValueError({"unavailable": "%s isn't in the radio: tap Load into the radio" % name,
                              "refused": "The radio has no frequencies for %s: tap Load into the radio" % name,
                              "bad argument": NO_TRACK, "unknown command": NO_SAT}.get(str(e),
                                                                                      "The radio said: %s" % e))
        self.watch = {"kind": "start", "norad": norad, "name": name, "by": by, "until": now + WATCH_S,
                      "next": now + FOLLOW_S}
        if by == "page":
            self.owned = None           # picked by hand: Auto takes it over only once it is in view
            self.skip.pop(norad, None)
        self.log("Satellites: the radio asked to follow %s%s" % (name, " (Auto)" if by == "auto" else ""))
        self._result("starting", norad=norad, name=name, by=by)

    def _stop(self, arg, now, by):
        self._check()
        t = self.tracking()
        try:
            self._track(False)
        except self.link_error as e:
            if self.no_answer is not None and isinstance(e, self.no_answer):
                raise
            raise ValueError(NO_TRACK if str(e) == "bad argument" else "The radio said: %s" % e)
        norad = t["norad"] if t else None
        self.watch = {"kind": "stop", "norad": norad, "name": arg.get("name"), "by": by, "until": now + WATCH_S,
                      "next": now + FOLLOW_S}
        if by == "page" and norad is not None and self.auto_on:
            self.skip[norad] = True     # its owner stopped this pass: Auto doesn't start it again
        self.owned = None
        self.log("Satellites: the radio asked to stop following" + (" (Auto: it has set)" if by == "auto" else ""))
        self._result("stopping", norad=norad, name=arg.get("name"), by=by)

    def _follow(self, now):
        """The start or the stop asked for: done, or not within its time, by the radio's own view"""
        w, t = self.watch, self.tracking()
        w["next"] = now + FOLLOW_S
        who = {"norad": w["norad"], "name": w["name"], "by": w["by"]}
        if w["kind"] == "start":
            if t is not None and t["norad"] == w["norad"]:
                self.watch = None
                if w["by"] == "auto":
                    self.owned = w["norad"]
                self._result("tracking", **who)
            elif now >= w["until"]:
                self.watch = None
                if w["by"] == "auto":
                    self.retry[w["norad"]] = now + AUTO_RETRY_S
                self._result("failed", error="The radio didn't start following it. It can't while it scans or works "
                             "as a hotspot: look at the radio", **who)
        elif t is None:
            self.watch = None
            self._result("stopped", **who)
        elif now >= w["until"]:
            self.watch = None
            self._result("failed", error="The radio is still following it: press Back on the radio", **who)
        if self.watch is None:
            self.next_view = now + (VIEW_TRACK_S if t is not None else VIEW_IDLE_S)
            self.next_auto = now + AUTO_S
            self._report()

    # --- Auto ---
    def _rec(self, records, norad, t):
        """The Pi's elements for a satellite, read: sat_calc's record, or None (none here, too old, a high orbit)"""
        r = records.get(str(norad))
        if not r or abs(t - _int(r.get("epoch"))) > ELEMENTS_MAX_S:
            return None
        key = (r.get("l1"), r.get("l2"))
        if key not in self.recs:
            if len(self.recs) > 64:
                self.recs.clear()
            try:
                self.recs[key] = sat_calc.tle(*key)
            except ValueError:
                self.recs[key] = None
        rec = self.recs[key]
        return None if rec is None or rec.get("deep") else rec

    @staticmethod
    def _name(records, norad):
        return (records.get(str(norad)) or {}).get("name") or "#%s" % norad

    def _set_auto(self, **kw):
        if kw != self.auto:
            self.auto = kw
            self._report()

    def _auto(self, now):
        self.next_auto = now + AUTO_S
        cfg = self.store.settings()
        self.auto_on = bool(cfg.get("auto"))
        if not self.auto_on:
            self.owned, self.skip, self.retry = None, {}, {}
            return self._set_auto(on=False, state="off")
        if not self.can:
            return self._set_auto(on=True, state="firmware")
        if self.watch is not None:
            return None
        fix = self.fix()
        if fix is None:
            return self._set_auto(on=True, state="nofix")
        obs = sat_calc.observer(fix["lat"], fix["lon"], fix.get("alt") or 0)
        t, min_el = fix["t"], cfg.get("min_el", 0)
        records = self.store.keps().get("records") or {}
        up, down = {}, set()                            # catalog number -> its pass under way; the ones that have set
        for norad, _epoch in self.inv:
            rec = self._rec(records, norad, t) if norad in self.profiles else None
            k = sat_calc.look(rec, obs, t) if rec is not None else None
            if k is None or k["el"] < 0:
                self.passes.pop(norad, None)
                if k is None or k["el"] < SET_DEG:
                    self.skip.pop(norad, None)          # it has set: its next pass is a new one
                    if k is not None:
                        down.add(norad)
                continue
            p = self.passes.get(norad)
            if p is None or t > p["los"] + 60:
                p = self.passes[norad] = sat_calc.pass_now(rec, obs, t) or {"top": k["el"], "tca": t, "los": t}
            up[norad] = dict(p, el=k["el"])
        n = sum(1 for c, _ in self.inv if c in self.profiles)
        tr = self.tracking()
        if tr is not None:
            norad = tr["norad"]
            if self.owned is not None and self.owned != norad:
                self.owned = None                       # another one picked on the radio
            if self.owned is None and norad in up:
                self.owned = norad                      # in view: Auto ends it when it sets
            if self.owned is not None and norad in down:
                self._read(now)                         # as the radio is this moment: its owner may have moved it
                tr = self.tracking()
                if tr is None or tr["norad"] != norad:
                    return None                         # stopped or changed on the radio meanwhile: next time round
                try:
                    self._stop({"name": self._name(records, norad)}, now, "auto")
                except ValueError as e:
                    self.log("Satellites: Auto couldn't stop the radio:", e)
                    self.next_auto = now + AUTO_RETRY_S
                return self._set_auto(on=True, state="watching", n=n)
            if self.owned is not None:
                return self._set_auto(on=True, state="following", norad=norad, n=n,
                                      los=round(up[norad]["los"]) if norad in up else None)
            return self._set_auto(on=True, state="manual", norad=norad, n=n)
        if self.owned is not None:                      # ours, and stopped by its owner (Back on the radio)
            if self.owned in up:
                self.skip[self.owned] = True
            self.owned = None
        ready = [c for c in up if up[c]["top"] >= min_el and not self.skip.get(c) and now >= self.retry.get(c, 0)]
        if not ready:
            left = [c for c in up if self.skip.get(c)]
            if left:
                return self._set_auto(on=True, state="stopped", norad=left[0], n=n)
            return self._set_auto(on=True, state="watching", n=n)
        best = max(ready, key=lambda c: up[c]["top"])
        doing = self.busy_with()
        if doing:
            return self._set_auto(on=True, state="waiting", norad=best, busy=doing, n=n)
        self._read(now)                                 # as the radio is this moment, not up to ten seconds ago
        if self.tracking() is not None:
            self.next_auto = now                        # a pass was just picked on the radio: that one stands
            return None
        try:
            self._start({"norad": best, "name": self._name(records, best)}, now, "auto")
        except ValueError as e:
            self.retry[best] = now + AUTO_RETRY_S
            self._result("refused", error=str(e), norad=best, name=self._name(records, best), by="auto")
            return self._set_auto(on=True, state="watching", n=n)
        return self._set_auto(on=True, state="starting", norad=best, n=n)
