# radio_panel.py - the phone panel's Radio tab (tropo_pi.py registers it): the radio's firmware and its codeplug.
#
#   Firmware  the builds the Pi keeps (fw_store.py: fetched from GitHub by themselves whenever the Pi has the internet),
#             the one on the radio, Check now, and Install: through stub entry while the radio runs Tropo
#             (no keys to hold; the codeplug, the settings and the codec stay), or through the radio's update mode
#             (PTT and SK1 at power-on) with the codec made from your stock firmware file, which stays on the Pi
#   Codeplug  the backups (codeplug_store.py; the bridge makes them by itself, radio_link.py), Back up now, Download and
#             Restore
#   Editing   the Pi's own codeplug editor (codeplug_edit.py, /api/cpedit): a working copy of the newest backup,
#             edited record by record, then written to the radio after a backup, all but the codeplug settings area
#             (the radio's own settings, as its weather sources and sound tones, stay as the radio has them)
#   Editor    RadioFoundry's Codeplug Editor from the newest build, at /editor/codeplug/, with pi_link.js: its link to
#             the radio is the Pi's programming cable (/api/link/*), so it runs in Safari on a phone
#   Repeaters NZART's repeater maps, and Band plans its 2 m / 70 cm band plan (nzart_store.py keeps them on the Pi)
#   Satellites  the amateur satellites (sat_store.py: their frequencies, tones and modes, which are working by
#             AMSAT's status page, their Keplerian elements; the phone works out the passes with sat.js), Update
#             now, and the radio's ten: Load into the radio (their elements and frequency profiles, through the
#             build's satellite_tle.py) and Read the radio. Tune the radio to it and Tune by itself are the
#             bridge's (radio_sat.py): tropo_pi.py's /api/sat/track hands it the ask
#   Several radios  a programming cable for each (four in the Pi, more through a USB hub): Find the radios asks each
#             cable who is there (radio_tools.py who: its name and DMR ID from its codeplug), then a build installs on
#             the ticked ones at once (each backed up first, the way without keys), or the contour map loads onto them;
#             each radio's step, bar and outcome on its own. Everything else takes the first cable, as with one
#   Contour map  the height map the radio draws its contour lines from (the Pi's maps/north-island.topo, the phone's
#             maps' own), loaded through the programming cable with the build's topo_write.py: Check, Load (about 20
#             minutes; a load stopped part way goes on from there), Remove
#
# One thing has the programming cable at a time: the bridge (tropo-bridge.service: weather, the GPS copy, packet and
# SSTV through the radio), a job here (radio_tools.py, its own process), or the editor. A job or the editor stops the
# bridge and starts it again when done. The editor lets the cable go after LINK_IDLE_S without a request, or when its
# page closes.

import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import zlib

from flask import Blueprint, Response, abort, jsonify, redirect, request, send_file

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codeplug_edit   # noqa: E402
import codeplug_store  # noqa: E402
import fw_store        # noqa: E402
import nzart_store     # noqa: E402
import radio_link      # noqa: E402
import sat_store       # noqa: E402

BRIDGE_UNIT = "tropo-bridge.service"
BRIDGE_STATUS = os.environ.get("KESTREL_STATUS", "/run/tropo-bridge/status.json")
STOCK_DIR = os.path.join(fw_store.ROOT, "stock")
STOCK_FILE = os.path.join(STOCK_DIR, "stock.bin")
STOCK_INFO = os.path.join(STOCK_DIR, "stock.json")
JOB_TIMEOUT_S = 900                 # the longest a radio job may take (update mode: 2 min waiting, then the writing)
TOPO_TIMEOUT_S = 3600               # ... but the contour map's load: about 20 minutes, an hour at most
MAPS = os.environ.get("TROPO_MAPS", os.path.join(HERE, "maps"))
TOPO_FILE = os.path.join(MAPS, "north-island.topo")
TOPO_STATE = os.path.join(fw_store.ROOT, "topo.json")
LINK_IDLE_S = 90.0                  # the editor's cable back to the bridge after this long without a request
LINK_KEEP = 1 << 20                 # bytes from the radio kept for the editor's next poll
LINK_WAIT_MAX = 25.0

bp = Blueprint("radio", __name__)


@bp.before_request
def from_the_panel_only():
    """An install, a restore or the editor's cable only from the Pi's own pages: they send X-Tropo, which a page from
    anywhere else can only send after asking the Pi (CORS), and the Pi never agrees. The page closing (a beacon, which
    can't carry it) only gives the cable back"""
    if request.method in ("POST", "DELETE") and request.path != "/api/link/close" and \
            request.headers.get("X-Tropo") != "1":
        return jsonify(ok=False, error="Only from the Tropo Pi panel"), 403
    return None


class Busy(Exception):
    pass


class JobError(Exception):
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code        # for the page: what it can offer ("changed": Write anyway)


def ok(**kw):
    return jsonify(ok=True, **kw)


def _run(*cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def bridge_active():
    code, out = _run("systemctl", "is-active", BRIDGE_UNIT)
    return out.splitlines()[0].strip() == "active" if out else False


def bridge_ctl(action):
    code, out = _run("systemctl", action, BRIDGE_UNIT, timeout=40)
    if code != 0:
        raise JobError("systemctl %s %s: %s" % (action, BRIDGE_UNIT, out or "failed"))


def bridge_status():
    try:
        with open(BRIDGE_STATUS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def radio_seen():
    """The radio as the bridge last saw it: {"id", "board", "firmware"}, or None"""
    return (bridge_status().get("gps") or {}).get("radio")


# --- The cable --------------------------------------------------------------------------------------------------------

class Cable:
    """Who has the programming cable besides the bridge: None, "job" or "editor" """

    def __init__(self):
        self.lock = threading.Lock()
        self.owner = None
        self.bridge_was = False

    def take(self, owner):
        """Stop the bridge (if it runs) and return the cable's port; raises Busy or JobError"""
        with self.lock:
            if self.owner is not None:
                raise Busy({"job": "A radio job has the programming cable", "editor":
                            "The Codeplug Editor has the programming cable"}.get(self.owner, "The cable is in use"))
            self.owner = owner
        try:
            self.bridge_was = bridge_active()
            if self.bridge_was:
                bridge_ctl("stop")
            port = radio_link.find_port()
            if port is None:
                raise JobError("No programming cable found: plug it into the Pi")
            return port
        except BaseException:
            self.give_back()
            raise

    def take_all(self, owner):
        """As take, but every cable: [{"device", "label"}] (none: JobError)"""
        first = self.take(owner)
        ports = radio_link.find_ports() or [{"device": first, "label": first}]
        return ports

    def give_back(self):
        with self.lock:
            was, self.bridge_was, self.owner = self.bridge_was, False, None
        if was:
            try:
                bridge_ctl("start")
            except JobError as e:
                print("Radio tab:", e, flush=True)


cable = Cable()


# --- Jobs: radio_tools.py on the cable ------------------------------------------------------------------------------

class Job:
    def __init__(self, kind, title):
        self.id = secrets.token_hex(4)
        self.kind, self.title = kind, title
        self.step = "Starting"
        self.lines = []
        self.progress = None
        self.result = None
        self.error = None
        self.code = None
        self.started = time.time()
        self.finished = None

    def log(self, text):
        print("Radio tab:", text, flush=True)
        self.lines.append(text)
        del self.lines[:-150]

    def as_dict(self):
        return {"id": self.id, "kind": self.kind, "title": self.title, "step": self.step, "log": self.lines[-40:],
                "progress": self.progress, "result": self.result, "error": self.error, "code": self.code,
                "started": self.started, "parts": [p.as_dict() for p in getattr(self, "parts", [])],
                "finished": self.finished, "running": self.finished is None}


class Part:
    """One radio's share of a job over several cables: what tool() writes into a job (its step, bar, log lines: the
    job's log, with the radio's name before them), and how it ended"""

    def __init__(self, job, port, label, uid=None, name=None):
        self.job, self.port, self.label, self.uid, self.name = job, port, label, uid, name
        self.step = "Waiting"
        self.progress = None
        self.result = self.error = self.code = None
        self.done = False

    def log(self, text):
        self.job.log("%s: %s" % (self.name or self.label, text))

    def as_dict(self):
        return {"port": self.port, "label": self.label, "uid": self.uid, "name": self.name, "step": self.step,
                "progress": self.progress, "result": self.result, "error": self.error, "code": self.code,
                "done": self.done}


def run_parts(parts, fn):
    """fn(part) for every part at once, each on its own thread: its result, or its error and code; back when all are"""
    def one(part):
        try:
            part.result = fn(part)
            part.step = "Done"
        except (JobError, Busy, OSError) as e:
            part.error, part.code = str(e), getattr(e, "code", None)
            part.step = "Stopped"
            part.log("Error: %s" % e)
        except Exception as e:        # a bug here: shown, not hidden
            part.error = "%s: %s" % (type(e).__name__, e)
            part.step = "Stopped"
            part.log("Error: %s" % part.error)
        finally:
            part.done = True
    threads = [threading.Thread(target=one, args=(p,), daemon=True, name="radio-part") for p in parts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.job = None

    def running(self):
        return self.job is not None and self.job.finished is None

    def start(self, kind, title, work):
        with self.lock:
            if self.running():
                raise Busy("Busy: " + self.job.title)
            if link.session is not None:
                raise Busy("The Codeplug Editor has the programming cable: close it first")
            job = self.job = Job(kind, title)
        threading.Thread(target=self._run, args=(job, work), daemon=True, name="radio-job").start()
        return job

    def _run(self, job, work):
        try:
            job.result = work(job)
            job.step = "Done"
        except (JobError, Busy, OSError) as e:
            job.error = str(e)
            job.code = getattr(e, "code", None)
            job.step = "Stopped"
            job.log("Error: %s" % e)
        except Exception as e:        # a bug here: shown, not hidden
            job.error = "%s: %s" % (type(e).__name__, e)
            job.step = "Stopped"
            job.log("Error: %s" % job.error)
        finally:
            job.finished = time.time()

    def status(self):
        return self.job.as_dict() if self.job else None


jobs = Jobs()


def tool(job, *args, timeout=JOB_TIMEOUT_S):
    """radio_tools.py with the newest build's tools; its lines into the job. Returns its result"""
    tools = fw_store.tools_dir()
    if tools is None:
        raise JobError("The Pi has no Tropo build yet: connect it to the internet and tap Check now")
    cmd = [sys.executable, "-I", os.path.join(HERE, "radio_tools.py"), "--tools", tools] + [str(a) for a in args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    result = error = code = None
    try:
        for line in p.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                if line.strip():
                    job.log(line.rstrip())
                continue
            if not isinstance(msg, dict):
                continue
            if "log" in msg:
                job.log(msg["log"])
            if "progress" in msg:
                job.progress = msg["progress"]
            if "state" in msg:
                job.step = msg["state"]
                job.progress = None
            if "result" in msg:
                result = msg["result"]
            if "error" in msg:
                error, code = msg["error"], msg.get("code")
        p.wait(30)
    finally:
        timer.cancel()
        if p.poll() is None:
            p.kill()
    if error:
        raise JobError(error, code=code)
    if result is None:
        raise JobError("The radio tool stopped (exit %s)" % p.returncode)
    return result


def backup(job, port, reason, uid=None):
    """The codeplug into codeplug_store: (meta, new). The newest backup of the radio (uid, else the one the bridge saw
    last) is the cache, so only the blocks that changed are read"""
    uid = uid or (radio_seen() or {}).get("id")
    cache = codeplug_store.newest_image(uid) if uid else None
    with tempfile.TemporaryDirectory(prefix="tropo-cp-") as tmp:
        args = ["--port", port, "backup", "--out", os.path.join(tmp, "now.bin")]
        if cache is not None:
            with open(os.path.join(tmp, "cache.bin"), "wb") as f:
                f.write(cache)
            args += ["--cache", os.path.join(tmp, "cache.bin")]
        r = tool(job, *args)
        with open(os.path.join(tmp, "now.bin"), "rb") as f:
            img = f.read()
    meta, new = codeplug_store.add(r["uid"], img, reason, firmware=r.get("git"), board=r.get("board"))
    job.log("Codeplug %s (%d block(s) read, %.1f s)" % ("backed up" if new else "unchanged since the last backup",
                                                          r.get("moved", 0), r.get("seconds", 0)))
    return meta, new


def job_backup(job):
    port = cable.take("job")
    try:
        job.step = "Backing up the codeplug"
        meta, new = backup(job, port, "by hand")
        return {"backup": meta, "new": new}
    finally:
        cable.give_back()


def job_restore(uid, bid):
    def work(job):
        meta, img = codeplug_store.read(uid, bid)
        port = cable.take("job")
        try:
            job.step = "Backing up the codeplug first"
            before, _ = backup(job, port, "before a restore")
            if before["uid"] != uid:
                raise JobError("The radio on the cable isn't the one this backup is from")
            with tempfile.TemporaryDirectory(prefix="tropo-cp-") as tmp:
                path = os.path.join(tmp, "restore.bin")
                with open(path, "wb") as f:
                    f.write(img)
                r = tool(job, "--port", port, "restore", "--image", path)
            job.log("Restored the backup of %s: %d block(s) written" % (time.strftime(
                "%d %b %H:%M", time.localtime(meta["time"])), r.get("written", 0)))
            return {"restored": meta["id"], "written": r.get("written", 0), "undo": before["id"]}
        finally:
            cable.give_back()
    return work


def job_update(tag, route):
    def work(job):
        r = fw_store.get(tag)
        if r is None:
            raise JobError("The Pi no longer has %s" % tag)
        image, manifest = fw_store.image_paths(r)
        stock = STOCK_FILE if os.path.exists(STOCK_FILE) else None
        if route == "bootloader" and stock is None:
            raise JobError("Update mode needs your stock firmware file on the Pi first (the codec comes from it)")
        port = cable.take("job")
        try:
            if route != "bootloader":
                job.step = "Backing up the codeplug first"
                try:
                    backup(job, port, "before a firmware update")
                except JobError as e:
                    job.log("No codeplug backup first (%s)" % e)
            args = ["--port", port, "update", "--image", image, "--manifest", manifest, "--route", route]
            if stock:
                args += ["--stock", stock]
            res = tool(job, *args)
            fw_store._update_state(installed={"tag": tag, "git": r["git"], "time": time.time()},
                                   radio_git=res.get("git") or r["git"])
            return dict(res, tag=tag)
        finally:
            cable.give_back()
    return work


# --- The contour map: the radio's height grids, from the Pi's own file ---------------------------------------------------

_topo_crc = {"key": None, "crc": None}


def topo_file():
    """The Pi's map: {"label", "bytes", "blocks", "crc"} (the CRC-32 read again only when the file changes), or None"""
    try:
        st = os.stat(TOPO_FILE)
    except OSError:
        return None
    key = (st.st_size, st.st_mtime)
    if _topo_crc["key"] != key:
        crc = 0
        with open(TOPO_FILE, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                crc = zlib.crc32(chunk, crc)
        _topo_crc.update(key=key, crc=crc & 0xFFFFFFFF)
    return {"label": "North Island", "bytes": st.st_size, "blocks": (st.st_size + 4095) // 4096, "crc": _topo_crc["crc"]}


def topo_states():
    try:
        with open(TOPO_STATE) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


_topo_lock = threading.Lock()


def topo_save(uid, **kw):
    """What a job found on a radio, kept by its UID: the state, the blocks it holds, its DMR ID database, when"""
    with _topo_lock:
        allv = topo_states()
        allv[uid] = dict(allv.get(uid) or {}, **kw, checked=time.time())
        os.makedirs(os.path.dirname(TOPO_STATE), exist_ok=True)
        tmp = TOPO_STATE + ".part"
        with open(tmp, "w") as f:
            json.dump(allv, f)
        os.replace(tmp, TOPO_STATE)


def topo_view():
    """The Firmware page's Contour map card: the Pi's map, and what the radio holds as last checked (the radio on the
    cable's, else the one checked last). A map loaded before the Pi's file changed is an older one"""
    fil = topo_file()
    allv = topo_states()
    seen = radio_seen()
    uid = seen["id"] if seen and seen.get("id") in allv else \
        max(allv, key=lambda u: allv[u].get("checked", 0)) if allv else None
    radio = dict(allv[uid], uid=uid) if uid else None
    if radio and fil and radio.get("state") == "loaded" and radio.get("crc") != fil["crc"]:
        radio["state"] = "older"
    return {"file": fil and {k: fil[k] for k in ("label", "bytes", "blocks")}, "radio": radio}


TOPO_NOTES = {"loaded": "The radio holds the contour map: Navigation settings > Contour lines draws them.",
              "none": "The radio has no contour map.",
              "part": "The radio holds part of the map: Load the map goes on from there.",
              "other": "The radio holds another contour map: Load the map puts this one in its place."}


def job_topo(op, anyway):
    def work(job):
        fil = topo_file()
        if op != "erase" and fil is None:
            raise JobError("The Pi has no map file: update the Pi (More > The Pi)")
        port = cable.take("job")
        try:
            args = ["--port", port, "topo"] + (["--erase"] if op == "erase" else ["--map", TOPO_FILE]) + \
                (["--check"] if op == "check" else []) + (["--anyway"] if anyway else [])
            try:
                r = tool(job, *args, timeout=TOPO_TIMEOUT_S if op == "load" else JOB_TIMEOUT_S)
            except JobError as e:
                if e.code == "database":
                    job.log("Not loaded: the radio's DMR ID database needs the room")
                raise
            topo_save(r.get("uid") or "radio", state=r.get("state"), have=r.get("have"), blocks=r.get("blocks"),
                      database=r.get("database"), crc=fil["crc"] if fil and r.get("state") == "loaded" else None)
            note = TOPO_NOTES.get(r.get("state"), "")
            db = r.get("database")
            if op == "erase":
                note = "Removed: the radio has no contour map now." if r.get("erased") else \
                    "The radio had no contour map: nothing to remove."
                if r.get("erased") and db and not db["fits"]:
                    note += " Its DMR ID database needs writing again: the map had its room."
            elif op == "load" and not r.get("written"):
                note = "The radio held the map already: nothing written. " + note
            elif op == "load":
                job.log("Loaded the contour map: %d block(s) in %.0f s" % (r["written"], r.get("seconds", 0)))
                if anyway:
                    note += " Its DMR ID database was wiped: one of about 17,000 callsigns or fewer fits beside the map."
            elif r.get("state") == "part":
                note = "The radio holds %d of the map's %d blocks: Load the map goes on from there." % (
                    r.get("have", 0), r.get("blocks", 0))
            return dict(r, note=note)
        finally:
            cable.give_back()
    return work


@bp.route("/api/firmware/map", methods=["POST"])
def api_firmware_map():
    j = request.get_json(force=True) or {}
    op = j.get("op")
    if op not in ("load", "check", "erase"):
        raise ValueError("op: load, check or erase")
    title = {"load": "Loading the contour map", "check": "Checking the contour map",
             "erase": "Removing the contour map"}[op]
    try:
        job = jobs.start("topo", title, job_topo(op, bool(j.get("anyway"))))
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


# --- Several radios: a cable each ----------------------------------------------------------------------------------------

_radios = {"time": None, "radios": []}      # the last Find the radios: what answered on each cable


def radio_entry(port, label, r):
    """One cable's radio as the page lists it: who it is (its name and DMR ID from its codeplug, its UID), its firmware
    (and the build's tag the Pi has for it), and whether it can take a build the way without keys ("ok"; else "why")"""
    from_tag = fw_store.by_git(r.get("git"))
    e = {"port": port, "label": label, "uid": r.get("uid"), "name": r.get("name"), "dmr_id": r.get("dmr_id"),
         "git": r.get("git"), "tag": from_tag["tag"] if from_tag else None, "board": r.get("board")}
    if not r.get("answer"):
        why = "Nothing answers: switched on, with its cable in? A radio on Baofeng's firmware installs on its own " \
              "(update mode)"
    elif not r.get("dm32"):
        why = "Not a DM-32UV (it says %s)" % r.get("board")
    elif not r.get("stub"):
        why = "Its firmware can't take an update without keys: install it on its own (update mode)"
    elif "CPS_FAST" not in str(r.get("features", "")).split(","):
        why = "Its firmware is too old for this: install it on its own first"
    else:
        why = None
    e.update(ok=why is None, why=why)
    return e


def radios_view():
    """The last look at the cables, each radio with what the Pi knows of its contour map"""
    maps = topo_states()
    out = []
    for e in _radios["radios"]:
        m = maps.get(e.get("uid") or "") or {}
        out.append(dict(e, map=m.get("state")))
    return {"time": _radios["time"], "radios": out}


def job_find(job):
    ports = cable.take_all("job")
    try:
        job.step = "Asking each cable who is there"
        job.parts = [Part(job, p["device"], p["label"]) for p in ports]

        def ask(part):
            part.step = "Asking"
            return tool(part, "--port", part.port, "who")
        run_parts(job.parts, ask)
        found = []
        for part in job.parts:
            e = radio_entry(part.port, part.label, part.result or {})
            part.uid, part.name = e["uid"], e["name"] or (e["uid"] and "Radio " + e["uid"][-4:])
            found.append(e)
        _radios.update(time=time.time(), radios=found)
        n = sum(1 for e in found if e["ok"])
        return {"note": "%d cable(s): %d radio(s) ready." % (len(found), n) if found else "No cables."}
    finally:
        cable.give_back()


def chosen(radios):
    """The page's ticked radios against the last look: [entry], each still ready; ValueError otherwise"""
    if not isinstance(radios, list) or not radios:
        raise ValueError("Tick a radio first")
    by_port = {e["port"]: e for e in _radios["radios"]}
    out = []
    for r in radios:
        e = by_port.get((r or {}).get("port"))
        if e is None or e.get("uid") != r.get("uid") or not e.get("ok"):
            raise ValueError("The radios changed since the Pi looked: Find the radios again")
        out.append(e)
    return out


def radios_n(radios):
    return "1 radio" if len(radios) == 1 else "%d radios" % len(radios)


def several(job, radios, fn):
    """fn(part) for each of the radios at once, each on its own cable (it must still have the same radio); the job's
    error says how many didn't"""
    ports = {p["device"] for p in cable.take_all("job")}
    try:
        job.parts = [Part(job, e["port"], e["label"], uid=e["uid"], name=e["name"] or "Radio " + e["uid"][-4:])
                     for e in radios]
        job.step = "On %s at once" % radios_n(radios)

        def one(part):
            if part.port not in ports:
                raise JobError("Its cable has gone from the Pi")
            part.step = "Asking who is there"
            r = tool(part, "--port", part.port, "probe")
            if not r.get("answer"):
                raise JobError("Doesn't answer: switched on, with its cable in?")
            if r.get("uid") != part.uid:
                raise JobError("Another radio is on this cable now: Find the radios again")
            return fn(part)
        run_parts(job.parts, one)
        bad = [p for p in job.parts if p.error]
        if bad:
            raise JobError("%d of %d radio(s) didn't: each says why below" % (len(bad), len(job.parts)),
                           code=bad[0].code if all(p.code == bad[0].code for p in bad) else None)
    finally:
        cable.give_back()


def job_update_several(tag, radios):
    def work(job):
        r = fw_store.get(tag)
        if r is None:
            raise JobError("The Pi no longer has %s" % tag)
        image, manifest = fw_store.image_paths(r)
        stock = STOCK_FILE if os.path.exists(STOCK_FILE) else None

        def install(part):
            part.step = "Backing up the codeplug first"
            try:
                backup(part, part.port, "before a firmware update", uid=part.uid)
            except JobError as e:
                part.log("No codeplug backup first (%s)" % e)
            args = ["--port", part.port, "update", "--image", image, "--manifest", manifest, "--route", "auto"]
            res = tool(part, *(args + (["--stock", stock] if stock else [])))
            for e in _radios["radios"]:
                if e["port"] == part.port:
                    e.update(git=res.get("git") or r["git"], tag=tag)
            return dict(res, tag=tag)
        try:
            several(job, radios, install)
        finally:
            if any(p.result for p in getattr(job, "parts", [])):
                fw_store._update_state(installed={"tag": tag, "git": r["git"], "time": time.time()},
                                       radio_git=r["git"])
        return {"tag": tag, "note": ("It runs %s." if len(radios) == 1 else "All %d radios run %%s." % len(radios))
                % tag}
    return work


def job_topo_several(radios, anyway):
    def work(job):
        fil = topo_file()
        if fil is None:
            raise JobError("The Pi has no map file: update the Pi (More > The Pi)")

        def load(part):
            r = tool(part, "--port", part.port, "topo", "--map", TOPO_FILE, *(["--anyway"] if anyway else []),
                     timeout=TOPO_TIMEOUT_S)
            topo_save(r.get("uid") or part.uid, state=r.get("state"), have=r.get("have"), blocks=r.get("blocks"),
                      database=r.get("database"), crc=fil["crc"] if r.get("state") == "loaded" else None)
            return dict(r, note="Held the map already: nothing written." if not r.get("written") else
                        "Loaded: %d block(s) in %.0f s." % (r["written"], r.get("seconds", 0)))
        several(job, radios, load)
        return {"note": "It holds the contour map." if len(radios) == 1 else
                "All %d radios hold the contour map." % len(radios)}
    return work


@bp.route("/api/firmware/radios", methods=["POST"])
def api_firmware_radios():
    j = request.get_json(force=True) or {}
    op = j.get("op")
    if op == "find":
        kind, title, work = "find", "Finding the radios", job_find
    elif op == "install":
        tag = str(j.get("tag", ""))
        if fw_store.get(tag) is None:
            raise ValueError("No such build on the Pi")
        radios = chosen(j.get("radios"))
        kind, title, work = "update", "Installing %s on %s" % (tag, radios_n(radios)), \
            job_update_several(tag, radios)
    elif op == "map":
        radios = chosen(j.get("radios"))
        kind, title, work = "topo", "Loading the contour map on %s" % radios_n(radios), \
            job_topo_several(radios, bool(j.get("anyway")))
    else:
        raise ValueError("op: find, install or map")
    try:
        job = jobs.start(kind, title, work)
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


# --- The editor's link: the cable as a byte stream over HTTP ----------------------------------------------------------

class LinkSession:
    """The programming cable open for the Codeplug Editor: what the radio sends is kept (with its offset in the stream)
    until the page's next poll takes it"""

    def __init__(self, port):
        import serial
        self.ser = serial.serial_for_url(port, 115200, timeout=0.05, write_timeout=5)
        try:
            self.ser.set_low_latency_mode(True)
        except (AttributeError, NotImplementedError, OSError, ValueError):
            pass
        radio_link.low_latency(port)
        self.id = secrets.token_hex(8)
        self.buf = bytearray()
        self.base = 0                   # the stream offset of buf[0]
        self.cond = threading.Condition()
        self.closed = False
        self.error = None
        self.opened = self.last = time.monotonic()
        self.reader = threading.Thread(target=self._read, daemon=True, name="link-rx")
        self.reader.start()

    def _read(self):
        while not self.closed:
            try:
                n = self.ser.in_waiting
                b = self.ser.read(n if n else 1)
            except Exception as e:      # the cable pulled out
                self.error = str(e)
                break
            if b:
                with self.cond:
                    self.buf += b
                    if len(self.buf) > LINK_KEEP:
                        drop = len(self.buf) - LINK_KEEP
                        del self.buf[:drop]
                        self.base += drop
                    self.cond.notify_all()
        with self.cond:
            self.closed = True
            self.cond.notify_all()

    def rx(self, at, wait):
        """(bytes from stream offset at, the offset after them, closed): waits up to wait s for some, then a moment
        more while more keeps coming, so one answer travels in one poll"""
        end_wait = time.monotonic() + wait
        with self.cond:
            while not self.closed and self.base + len(self.buf) <= at:
                left = end_wait - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            if self.base + len(self.buf) > at:
                settle = time.monotonic() + 0.05
                while not self.closed and time.monotonic() < settle:
                    have = len(self.buf)
                    self.cond.wait(0.004)
                    if len(self.buf) == have:
                        break
            start = max(at, self.base)
            top = self.base + len(self.buf)
            return bytes(self.buf[start - self.base:]) if top > start else b"", top, self.closed

    def tx(self, data):
        if self.closed:
            raise Busy("closed")
        self.last = time.monotonic()
        self.ser.write(data)
        self.ser.flush()

    def close(self):
        self.closed = True
        self.reader.join(1.0)
        try:
            self.ser.close()
        except Exception:
            pass
        with self.cond:
            self.cond.notify_all()


class Link:
    def __init__(self):
        self.lock = threading.Lock()
        self.session = None
        self.watch = None

    def open(self):
        with self.lock:
            if self.session is not None:          # another page (or this one again): it takes over
                self._close_locked()
            if jobs.running():
                raise Busy("Busy: " + jobs.job.title)
            port = cable.take("editor")
            try:
                job = Job("editor", "Codeplug Editor")
                try:
                    backup(job, port, "before the editor")
                except (JobError, OSError) as e:
                    print("Radio tab: no backup before the editor:", e, flush=True)
                self.session = LinkSession(port)
            except BaseException:
                cable.give_back()
                raise
            if self.watch is None or not self.watch.is_alive():
                self.watch = threading.Thread(target=self._watch, daemon=True, name="link-idle")
                self.watch.start()
            return self.session

    def get(self, sid):
        s = self.session
        return s if s is not None and s.id == sid else None

    def close(self, sid=None):
        with self.lock:
            if self.session is not None and (sid is None or self.session.id == sid):
                self._close_locked()

    def _close_locked(self):
        s, self.session = self.session, None
        s.close()
        cable.give_back()

    def _watch(self):
        while True:
            time.sleep(2.0)
            with self.lock:
                s = self.session
                if s is None:
                    return
                if s.closed or time.monotonic() - s.last > LINK_IDLE_S:
                    print("Radio tab: the editor's cable back to the bridge (%s)" %
                          ("the cable went" if s.closed else "idle"), flush=True)
                    self._close_locked()
                    return


link = Link()


# --- Routes --------------------------------------------------------------------------------------------------------

def stock_info():
    try:
        with open(STOCK_INFO) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def build_view(r):
    return {k: r.get(k) for k in ("tag", "git", "subject", "committed", "published", "bytes", "url", "file")}


_check = {"running": False, "result": None, "log": []}


@bp.route("/api/firmware")
def api_firmware():
    seen = radio_seen()
    git = (seen or {}).get("firmware") or fw_store.radio_git()
    on_radio = fw_store.by_git(git)
    st = fw_store.state()
    return jsonify(builds=[build_view(r) for r in fw_store.releases()], state={
        k: st.get(k) for k in ("checked", "ok", "error", "latest", "installed")},
        radio={"git": git, "connected": seen is not None, "tag": on_radio["tag"] if on_radio else None},
        tools=fw_store.tools_dir() is not None, editor=fw_store.editor_dir() is not None, stock=stock_info(),
        check=_check, job=jobs.status(), cable=cable.owner, map=topo_view(), radios=radios_view())


@bp.route("/api/firmware/check", methods=["POST"])
def api_firmware_check():
    if _check["running"]:
        return ok(running=True)

    def go():
        _check.update(running=True, log=[])
        try:
            _check["result"] = fw_store.fetch(log=lambda *a: _check["log"].append(" ".join(str(x) for x in a)))
        finally:
            _check["running"] = False
    _check["running"] = True
    threading.Thread(target=go, daemon=True, name="fw-check").start()
    return ok(running=True)


@bp.route("/api/firmware/install", methods=["POST"])
def api_firmware_install():
    j = request.get_json(force=True) or {}
    tag, route = str(j.get("tag", "")), j.get("route", "auto")
    if route not in ("auto", "bootloader"):
        raise ValueError("Route: auto or bootloader")
    r = fw_store.get(tag)
    if r is None:
        raise ValueError("No such build on the Pi")
    title = "Installing %s" % tag + (" through update mode" if route == "bootloader" else "")
    try:
        job = jobs.start("update", title, job_update(tag, route))
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


@bp.route("/firmware/<tag>/<name>")
def firmware_file(tag, name):
    r = fw_store.get(tag)
    if r is None or name not in (r["file"], r["manifest"]):
        abort(404)
    return send_file(os.path.join(r["path"], name), as_attachment=True, download_name=name, max_age=0)


@bp.route("/api/firmware/stock", methods=["POST"])
def api_stock_add():
    f = request.files.get("stock")
    if f is None:
        raise ValueError("No file came")
    data = f.read(16 << 20)
    os.makedirs(STOCK_DIR, mode=0o700, exist_ok=True)
    tmp = STOCK_FILE + ".new"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
        out.write(data)
    job = Job("stock", "Checking the stock file")
    try:
        r = tool(job, "stock", "--stock", tmp)
    except JobError as e:
        os.remove(tmp)
        raise ValueError(str(e))
    os.replace(tmp, STOCK_FILE)
    info = {"name": r.get("name"), "bytes": len(data), "file": os.path.basename(f.filename or "stock.bin"),
            "added": time.time()}
    with open(STOCK_INFO, "w") as out:
        json.dump(info, out)
    return ok(stock=info)


@bp.route("/api/firmware/stock", methods=["DELETE"])
def api_stock_delete():
    for p in (STOCK_FILE, STOCK_INFO):
        try:
            os.remove(p)
        except OSError:
            pass
    return ok()


@bp.route("/api/codeplug")
def api_codeplug():
    seen = radio_seen()
    uid = (seen or {}).get("id") or request.args.get("radio")
    radios = codeplug_store.radios()
    if not uid and len(radios) == 1:
        uid = radios[0]
    return jsonify(radio=uid, connected=seen is not None, radios=radios,
                   backups=codeplug_store.backups(uid) if uid else [], bridge=bridge_status().get("codeplug"),
                   job=jobs.status(), cable=cable.owner, editor=fw_store.editor_dir() is not None)


@bp.route("/api/codeplug/backup", methods=["POST"])
def api_codeplug_backup():
    try:
        job = jobs.start("backup", "Backing up the codeplug", job_backup)
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


@bp.route("/api/codeplug/<uid>/<bid>/restore", methods=["POST"])
def api_codeplug_restore(uid, bid):
    try:
        meta, _ = codeplug_store.read(uid, bid)
    except codeplug_store.StoreError as e:
        raise ValueError(str(e))
    try:
        job = jobs.start("restore", "Restoring the codeplug of %s" % time.strftime(
            "%d %b %H:%M", time.localtime(meta["time"])), job_restore(uid, bid))
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


@bp.route("/codeplug/<uid>/<bid>.bin")
def codeplug_file(uid, bid):
    try:
        meta, img = codeplug_store.read(uid, bid)
    except codeplug_store.StoreError:
        abort(404)
    name = "codeplug-%s-%s.bin" % ("".join(c for c in (meta.get("name") or "radio") if c.isalnum()) or "radio",
                                   time.strftime("%Y%m%d-%H%M", time.localtime(meta["time"])))
    import io
    return send_file(io.BytesIO(img), mimetype="application/octet-stream", as_attachment=True, download_name=name,
                     max_age=0)


@bp.route("/api/codeplug/<uid>/<bid>", methods=["DELETE"])
def api_codeplug_delete(uid, bid):
    try:
        codeplug_store.delete(uid, bid)
    except codeplug_store.StoreError as e:
        raise ValueError(str(e))
    return ok()


# --- The Pi's own codeplug editor (codeplug_edit.py) ---------------------------------------------------------------
# A working copy of the radio's newest backup, changed record by record from the panel, then written to the radio as
# a restore is, after a backup: unless asked to, not over a codeplug that changed on the radio since the edits began.
# The codeplug settings area is the radio's: the editor never edits it, and the radio changes it whenever one of its
# own settings changes (from its keys, often). So a write
# leaves the area as the radio has it, and a change there since the edits began doesn't stop the write
cpedit_lock = threading.Lock()


def cpedit_radio():
    """The radio being edited: the one on the cable, else one with edits waiting, else the newest backup's"""
    seen = radio_seen() or {}
    if seen.get("id"):
        return seen["id"]
    radios = codeplug_store.radios()
    for u in radios:
        if codeplug_edit.working(u)[0] is not None:
            return u
    newest = codeplug_store.backups()
    return newest[0]["uid"] if newest else None


def cpedit_load(uid):
    """(working copy's meta or None, its image, the base backup's meta, the base's image)"""
    meta, img = codeplug_edit.working(uid)
    if meta is not None:
        try:
            base_meta, base_img = codeplug_store.read(uid, meta["base"])
        except codeplug_store.StoreError:
            base_meta, base_img = None, None        # the backup it began from is gone: compared with nothing
        return meta, img, base_meta, base_img
    for b in codeplug_store.backups(uid):
        try:
            base_meta, base_img = codeplug_store.read(uid, b["id"])
        except codeplug_store.StoreError:
            continue
        return None, base_img, base_meta, base_img
    return None, None, None, None


def cpedit_state(uid):
    out = {"radio": uid, "connected": radio_seen() is not None, "job": jobs.status(), "cable": cable.owner,
           "editing": False, "base": None, "model": None, "changes": None}
    if uid is None:
        return out
    meta, img, base_meta, base_img = cpedit_load(uid)
    if img is None:
        return out
    model = codeplug_edit.decode(img)
    out.update(editing=meta is not None, edited=meta and meta["time"], base=base_meta, model=model,
               changes=codeplug_edit.changes(codeplug_edit.decode(base_img), model) if meta and base_img else None)
    return out


@bp.route("/api/cpedit")
def api_cpedit_state():
    with cpedit_lock:
        return jsonify(cpedit_state(cpedit_radio()))


def cpedit_change(work):
    """An edit on the working copy (begun from the newest backup if there's none yet): work(editor) -> a number"""
    if jobs.running() and jobs.job.kind == "cpwrite":
        raise ValueError("Your edits are being written to the radio: wait till it's done")
    with cpedit_lock:
        uid = cpedit_radio()
        meta, img, base_meta, _ = cpedit_load(uid) if uid else (None, None, None, None)
        if img is None:
            raise ValueError("No codeplug to edit yet: plug the radio in with the programming cable, and the Pi backs "
                             "it up by itself (or Back up now)")
        ed = codeplug_edit.Editor(img)
        at = work(ed)
        codeplug_edit.save(uid, ed.img, meta["base"] if meta else base_meta["id"])
        return ok(at=at, **cpedit_state(uid))


@bp.route("/api/cpedit/<kind>", methods=["POST"])
def api_cpedit_set(kind):
    j = request.get_json(force=True) or {}
    ops = {"general": lambda ed: ed.general(j), "channel": lambda ed: ed.channel(j), "zone": lambda ed: ed.zone(j),
           "contact": lambda ed: ed.contact(j), "list": lambda ed: ed.group_list(j),
           "zone-move": lambda ed: ed.move_zone(int(j.get("slot", -1)), int(j.get("by") or 0))}
    if kind not in ops:
        abort(404)
    return cpedit_change(ops[kind])


@bp.route("/api/cpedit/<kind>/<int:n>", methods=["DELETE"])
def api_cpedit_delete(kind, n):
    ops = {"channel": "delete_channel", "zone": "delete_zone", "contact": "delete_contact", "list": "delete_list"}
    if kind not in ops:
        abort(404)
    return cpedit_change(lambda ed: getattr(ed, ops[kind])(n))


@bp.route("/api/cpedit/discard", methods=["POST"])
def api_cpedit_discard():
    with cpedit_lock:
        uid = cpedit_radio()
        if uid:
            codeplug_edit.discard(uid)
        return ok(**cpedit_state(uid))


def job_cpwrite(uid, force):
    def work(job):
        meta, img = codeplug_edit.working(uid)
        if meta is None:
            raise JobError("No edits to write")
        try:
            _, base_img = codeplug_store.read(uid, meta["base"])
        except codeplug_store.StoreError:
            base_img = None
        port = cable.take("job")
        try:
            job.step = "Backing up the codeplug first"
            before, _ = backup(job, port, "before the editor's write")
            if before["uid"] != uid:
                raise JobError("The radio on the cable isn't the one these edits are for")
            _, now_img = codeplug_store.read(uid, before["id"])
            # The radio's own settings as it has them now, in what is compared and in what is written
            s, e = codeplug_store.SETTINGS
            kept = bytes(img[s:e]) != bytes(now_img[s:e])
            img = codeplug_store.with_settings(img, now_img)
            if base_img is not None:
                base_img = codeplug_store.with_settings(base_img, now_img)
            if not force and (base_img is None or not codeplug_store.same(now_img, base_img)):
                raise JobError("The codeplug on the radio changed since your edits began (on the radio itself, or in "
                               "another editor). Write anyway to put yours on it, or discard your edits and start "
                               "again from the radio's", code="changed")
            if kept:
                job.log("The radio's own settings (its weather sources, sound tones and the like) changed since your edits "
                        "began: they stay as the radio has them")
            job.step = "Writing your edits"
            with tempfile.TemporaryDirectory(prefix="tropo-cp-") as tmp:
                path = os.path.join(tmp, "edited.bin")
                with open(path, "wb") as f:
                    f.write(img)
                r = tool(job, "--port", port, "restore", "--image", path, "--keep-settings")
            # The radio has it now, compared block by block: a backup of it, and the edits are done with
            codeplug_store.add(uid, img, "written by the editor", firmware=before.get("firmware"),
                               board=before.get("board"))
            with cpedit_lock:
                codeplug_edit.discard(uid)
            job.log("Wrote your edits: %d block(s)" % r.get("written", 0))
            return {"written": r.get("written", 0), "undo": before["id"],
                    "note": "Written: the radio has your edits. What it had before is the backup before this one, "
                            "if you want it back."}
        finally:
            cable.give_back()
    return work


@bp.route("/api/cpedit/write", methods=["POST"])
def api_cpedit_write():
    j = request.get_json(force=True) or {}
    with cpedit_lock:
        uid = cpedit_radio()
        if uid is None or codeplug_edit.working(uid)[0] is None:
            raise ValueError("No edits to write")
    if radio_seen() is None:
        raise ValueError("The radio isn't on the cable: plug it in and switch it on")
    try:
        job = jobs.start("cpwrite", "Writing your codeplug edits", job_cpwrite(uid, bool(j.get("force"))))
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


@bp.route("/api/radio/job")
def api_radio_job():
    return jsonify(job=jobs.status(), cable=cable.owner)


# The editor's link (pi_link.js)

@bp.route("/api/link/open", methods=["POST"])
def api_link_open():
    try:
        s = link.open()
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    except JobError as e:
        return jsonify(ok=False, error=str(e)), 503
    return ok(session=s.id)


@bp.route("/api/link/rx")
def api_link_rx():
    s = link.get(request.args.get("s", ""))
    if s is None:
        return Response(b"", status=410)
    at = max(0, int(request.args.get("at", 0)))
    wait = min(LINK_WAIT_MAX, max(0.0, float(request.args.get("wait", 20))))
    data, top, closed = s.rx(at, wait)
    if closed and not data:
        return Response(b"", status=410)
    return Response(data, mimetype="application/octet-stream", headers={"X-Link-At": str(top),
                                                                        "Cache-Control": "no-store"})


@bp.route("/api/link/tx", methods=["POST"])
def api_link_tx():
    s = link.get(request.args.get("s", ""))
    data = request.get_data(cache=False)
    if s is None or s.closed:
        return Response(b"", status=410)
    if len(data) > 65536:
        raise ValueError("Too much at once")
    try:
        s.tx(data)
    except Exception:
        return Response(b"", status=410)
    return ok()


@bp.route("/api/link/close", methods=["POST"])
def api_link_close():
    """The editor's page closing (its session), or the panel's "Give the cable back" (any=1)"""
    link.close(None if request.args.get("any") else request.args.get("s", ""))
    return ok()


# The Codeplug Editor itself

NO_EDITOR = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Codeplug Editor</title></head><body style="font:17px -apple-system,sans-serif;background:#101418;color:#e6eee9;
padding:24px"><h2>No Codeplug Editor on the Pi yet</h2><p>It comes with the firmware builds. Connect the Pi to the
internet (Ethernet), then in the panel's More &gt; Firmware tap <b>Check now</b>.</p><p><a style="color:#66bb6a" href="/">Back to
the panel</a></p></body></html>"""


def editor_path(sub):
    """A file of the newest build's editor, or None: nothing outside its folder"""
    root = fw_store.editor_dir()
    if root is None:
        return None
    root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root, *[p for p in sub.split("/") if p not in ("", ".")]))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return None
    return full


@bp.route("/editor")
@bp.route("/editor/")
@bp.route("/editor/codeplug")
def editor_root():
    return redirect("/editor/codeplug/")


@bp.route("/editor/codeplug/")
@bp.route("/editor/codeplug/index.html")
def editor_page():
    path = editor_path("codeplug/index.html")
    if path is None:
        return Response(NO_EDITOR, status=404, mimetype="text/html")
    with open(path, encoding="utf-8") as f:
        html = f.read()
    tag = '<script src="/pi-link.js"></script>'
    html = html.replace("</head>", tag + "\n</head>", 1) if "</head>" in html else tag + html
    return Response(html, mimetype="text/html", headers={"Cache-Control": "no-store"})


@bp.route("/editor/<path:sub>")
def editor_file(sub):
    path = editor_path(sub)
    if path is None:
        if sub.endswith((".html", "/")):
            return redirect("/")        # the web site's other pages aren't on the Pi: the panel instead
        abort(404)
    return send_file(path, max_age=0)     # asked again each time (a 304 when unchanged): a new build's modules together


@bp.route("/pi-link.js")
def pi_link_js():
    return send_file(os.path.join(HERE, "pi_link.js"), mimetype="text/javascript", max_age=0)


# NZART's repeater maps and band plans

_nz_check = {"running": False}


@bp.route("/api/nzart")
def api_nzart():
    ix = nzart_store.index()
    return jsonify(maps=ix.get("maps") or [], maps_pdf=ix.get("maps_pdf"), maps_updated=ix.get("maps_updated"),
                   plans=ix.get("plans") or [], checked=ix.get("checked"), fetched=ix.get("fetched"),
                   fetch_ok=ix.get("ok"), error=ix.get("error"), maps_page=nzart_store.MAPS_PAGE,
                   plans_page=nzart_store.PLANS_PAGE, checking=_nz_check["running"])


@bp.route("/api/nzart/check", methods=["POST"])
def api_nzart_check():
    if not _nz_check["running"]:
        _nz_check["running"] = True

        def go():
            try:
                nzart_store.fetch(force=True)
            finally:
                _nz_check["running"] = False
        threading.Thread(target=go, daemon=True, name="nzart-check").start()
    return ok(running=True)


@bp.route("/nzart/<name>")
def nzart_file(name):
    path = nzart_store.file_path(name)
    if path is None:
        abort(404)
    return send_file(path, max_age=0)     # next year's map keeps this year's name: asked again (a 304 when unchanged)


# --- Satellites (sat_store.py) ----------------------------------------------------------------------------------------

def _gps_fix():
    """The radio's GPS position while it has a fix, as the bridge reads it, for the passes' place"""
    info = (bridge_status().get("gps") or {}).get("info") or {}
    fix = info.get("fix")
    if not isinstance(fix, dict) or "fix" not in (info.get("flags") or []):
        return None
    return {"lat": fix.get("lat"), "lon": fix.get("lon"), "alt": fix.get("alt")}


@bp.route("/api/sat")
def api_sat():
    v = sat_store.view(fix=_gps_fix())
    v["radio_now"] = bool(radio_seen())
    return jsonify(v)


@bp.route("/api/sat/update", methods=["POST"])
def api_sat_update():
    """Update now: the status page and the Keplerian elements, in the background; /api/sat says how it went"""
    j = request.get_json(silent=True) or {}
    what = tuple(w for w in ("keps", "status") if j.get("what") in (None, "all", w))
    return ok(started=sat_store.fetch_in_background(what or ("keps", "status")))


@bp.route("/api/sat/settings", methods=["POST"])
def api_sat_settings():
    sat_store.save_settings(request.get_json(force=True) or {})
    return ok()


@bp.route("/api/sat/paste", methods=["POST"])
def api_sat_paste():
    j = request.get_json(force=True) or {}
    return ok(**sat_store.paste(str(j.get("text") or "")))


def sat_to_track(sid):
    """The listed satellite the radio is asked to follow: {"id", "norad"}. ValueError: why it can't be"""
    s = next((x for x in sat_store.view(fix=_gps_fix())["sats"] if x["id"] == sid), None)
    if s is None:
        raise ValueError("No such satellite in the list")
    if not s.get("norad") or not 0 < s["norad"] <= 99999:
        raise ValueError("%s has no catalog number yet: the radio can't hold it" % s["id"])
    return {"id": s["id"], "norad": s["norad"]}


def job_sat(load):
    def work(job):
        b = sat_store.bundle() if load else None
        if load and not b["records"]:
            raise JobError("None of the chosen satellites can go to the radio: " +
                           "; ".join("%s: %s" % (x["id"], x["why"].lower()) for x in b["left"][:4]) if b["left"] else
                           "Choose the satellites for the radio first")
        port = cable.take("job")
        path = None
        try:
            args = ["--port", port, "sat"]
            if load:
                fd, path = tempfile.mkstemp(prefix="tropo-sat-", suffix=".json")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"records": b["records"], "profiles": b["profiles"]}, f)
                args += ["--bundle", path]
            r = tool(job, *args)
            sat_store.radio_seen(r)
            n = len(r.get("inventory") or [])
            if load:
                note = "The radio has %d satellite%s now: %s. Tools > Satellite on the radio lists their passes." % (
                    n, "" if n == 1 else "s", ", ".join(b["names"]))
                if b["left"]:
                    note += " Left out: " + "; ".join("%s (%s)" % (x["id"], x["why"].lower()) for x in b["left"]) + "."
                job.log("Loaded %d satellite(s): %s" % (n, ", ".join(b["names"])))
            else:
                note = "The radio holds %d satellite%s." % (n, "" if n == 1 else "s") if n else \
                    "The radio holds no satellites yet."
            return dict(r, note=note)
        finally:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            cable.give_back()
    return work


@bp.route("/api/sat/radio", methods=["POST"])
def api_sat_radio():
    op = (request.get_json(force=True) or {}).get("op")
    if op not in ("read", "load"):
        raise ValueError("op: read or load")
    try:
        job = jobs.start("sat", "Loading the satellites" if op == "load" else "Reading the radio's satellites",
                         job_sat(op == "load"))
    except Busy as e:
        return jsonify(ok=False, error=str(e)), 409
    return ok(job=job.id)


def status():
    """For the panel's every-second status: what has the cable, the job"""
    return {"cable": cable.owner, "job": jobs.status()}
