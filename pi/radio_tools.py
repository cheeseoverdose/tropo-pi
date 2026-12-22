#!/usr/bin/env python3
# radio_tools.py - the radio jobs the phone panel runs on the programming cable, with the RadioFoundry tools of a
# Tropo build (fw_store.py keeps them): run by tropo_pi.py as its own process while the bridge is
# stopped, one job at a time, telling the panel how it goes as JSON lines on stdout ({"log"}, {"progress"},
# {"state"}, then {"result"} or {"error"}).
#
#   radio_tools.py --tools DIR --port DEV probe
#   radio_tools.py --tools DIR --port DEV backup --out FILE [--cache FILE]
#   radio_tools.py --tools DIR --port DEV restore --image FILE [--keep-settings]
#   radio_tools.py --tools DIR --port DEV update --image BIN --manifest JSON [--route auto|bootloader]
#                                                [--stock FILE] [--wait 120]
#   radio_tools.py --tools DIR stock --stock FILE
#   radio_tools.py --tools DIR --port DEV topo --map FILE [--check | --erase] [--anyway]
#   radio_tools.py --tools DIR --port DEV who
#
# probe     the running firmware: board, commit, codec, chip ID, whether it offers stub entry
# backup    the codeplug (codeplug_store.REGIONS) over the fast codeplug protocol, into a flat image; with a cache (an
#           earlier backup) only the blocks that changed are read
# restore   the codeplug back: only the 4 KB blocks that differ, then compared with the radio's again; with
#           --keep-settings not the codeplug settings area (the Pi's codeplug editor: the radio's own settings, as
#           its weather sources and sound tones, stay as the radio has them)
# update    the firmware, as rfoundry flash does on the serial route (RadioFoundry's tools/rfoundry/rfoundry/
#           serialflash.py): auto through stub entry, with the radio running RadioFoundry (no keys to hold, the codec and
#           the codeplug stay), and nothing else; bootloader through Baofeng's update mode (PTT and SK1 at power-on),
#           which erases the codec slot, so it needs the codec made from the stock firmware file. Then the radio's
#           VERSION after its restart
# stock     check a stock firmware file holds the codec the update mode route needs
# who       the radio on a cable, to tell it from the others on the Pi's other cables: what probe says, and its name and
#           DMR ID from its codeplug (its first 4 KB block over the fast codeplug protocol)
# topo      the contour map (the height grids the radio draws its contour lines from, docs/spec/navigate.md 9.5) with
#           the build's topo_write.py: what the radio holds (--check), taken off (--erase), or loaded: only the 4 KB
#           blocks the radio doesn't hold already, all compared after; a load stopped part way goes on from there. The
#           map takes the DMR ID database's room past its first 256 KB: a database that needs more is refused first
#           (code "database") unless --anyway
# sat       the radio's satellite inventory (RadioFoundry's satellite tracking, docs/spec/satellite.md) with the
#           build's satellite_tle.py: read, or with --bundle first replaced by the bundle's satellites, each with its
#           Keplerian elements and its frequency profile (sat_store.py's bundle()). The installer checks every set,
#           the radio's bands and what the radio holds afterwards; a transfer that stops leaves the radio as it was

import argparse
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codeplug_store  # noqa: E402

BOARD = "dm32"


class JobError(Exception):
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code        # for the panel: what it can offer ("database": Load anyway)


class Out:
    """The job's lines to the panel"""

    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.last = 0.0

    def send(self, **kw):
        self.stream.write(json.dumps(kw) + "\n")
        self.stream.flush()

    def log(self, *a):
        text = " ".join(str(x) for x in a).strip()
        if text:
            self.send(log=text)

    def progress(self, done, total, what=""):
        now = time.monotonic()
        if done >= total or now - self.last >= 0.25:
            self.last = now
            self.send(progress={"done": done, "total": total, "what": what})

    def state(self, text):
        self.send(state=text)


def use_tools(tools):
    """The build's tools on the path: tools/ (cps_fast, cps_client, serial_loader, hrc7000_codec), stub/ (stubtool),
    tools/rfoundry (the rfoundry package)"""
    for sub in ("stub", "tools", os.path.join("tools", "rfoundry")):
        path = os.path.join(tools, sub)
        if not os.path.isdir(path):
            raise JobError("the build's tools are incomplete (%s is missing): check for a new build" % sub)
        sys.path.insert(0, path)


def probe(dev, stub=True):
    from rfoundry import serialflash as sf
    p = sf.probe(dev)
    if not p:
        return None
    p = dict(p)
    if stub:
        p["stub"] = sf.stub_offered(dev)
    return p


def need_rfoundry(dev):
    p = probe(dev, stub=False)
    if not p:
        raise JobError("The radio doesn't answer on the programming cable: is it switched on, running Tropo, with "
                       "the cable in?")
    from rfoundry import boards
    b = boards.from_debuglink_name(p.get("board") or "")
    if b is None or b.id != BOARD:
        raise JobError("The radio on the cable reports board %r, not a DM-32UV" % p.get("board"))
    if "CPS_FAST" not in str(p.get("features", "")).split(","):
        raise JobError("This firmware has no fast codeplug protocol: update the radio first")
    return p


def fast_link(dev):
    import cps_client
    import cps_fast
    return cps_fast.FastLink(cps_client.SerialTransport(dev), timeout=2.0)


def cmd_probe(a, out):
    p = probe(a.port)
    return {"answer": bool(p), **(p or {})}


def cmd_who(a, out):
    p = probe(a.port)
    if not p:
        return {"answer": False}
    from rfoundry import boards
    b = boards.from_debuglink_name(p.get("board") or "")
    res = {"answer": True, **p, "dm32": b is not None and b.id == BOARD}
    if "CPS_FAST" in str(p.get("features", "")).split(","):
        import cps_fast
        try:
            link = fast_link(a.port)
            try:
                block = bytes(link.read_block(0))
            finally:
                link.close()
            s = codeplug_store.summary(block)
            res.update({k: s[k] for k in ("name", "dmr_id") if k in s})
        except (cps_fast.FastError, OSError) as e:
            out.log("No name read from its codeplug (%s)" % e)
    return res


def cmd_backup(a, out):
    p = need_rfoundry(a.port)
    cache = None
    if a.cache:
        with open(a.cache, "rb") as f:
            cache = f.read()
    link = fast_link(a.port)
    t0 = time.monotonic()
    try:
        out.state("Reading the codeplug")
        img = link.read_image(codeplug_store.REGIONS, cache=cache,
                              progress=lambda n, t: out.progress(n, t, "blocks read"))
    finally:
        link.close()
    with open(a.out, "wb") as f:
        f.write(img)
    return {"uid": p.get("uid") or "radio", "git": p.get("git"), "board": p.get("board"), "moved": link.moved,
            "seconds": round(time.monotonic() - t0, 1), "bytes": len(img)}


def cmd_restore(a, out):
    with open(a.image, "rb") as f:
        img = bytearray(f.read())
    if len(img) < codeplug_store.IMAGE_SIZE:
        img += b"\xff" * (codeplug_store.IMAGE_SIZE - len(img))
    regions = codeplug_store.REGIONS_NOT_SETTINGS if a.keep_settings else codeplug_store.REGIONS
    p = need_rfoundry(a.port)
    link = fast_link(a.port)
    t0 = time.monotonic()
    try:
        info = link.info()
        if not info.get("writable"):
            raise JobError("The radio's codeplug storage can't be written now (storage not ready)")
        out.state("Writing the codeplug")
        n, sent = link.write_image(img, regions, progress=lambda d, t: out.progress(d, t, "blocks written"))
        out.state("Comparing")
        bad = link.verify(img, regions)
    finally:
        link.close()
    if bad:
        raise JobError("After the write, %d block(s) differ from the backup (the first at 0x%X)" % (len(bad), bad[0]))
    return {"uid": p.get("uid") or "radio", "written": n, "stream_bytes": sent,
            "seconds": round(time.monotonic() - t0, 1)}


def cmd_stock(a, out):
    from rfoundry import boards
    from rfoundry import serialflash as sf
    board = boards.get(BOARD)
    with open(a.stock, "rb") as f:
        data = f.read()
    dc = sf.tool("hrc7000_codec")
    try:
        prof, code, tables = dc.extract(data, board=board.id)
    except dc.ExtractError as e:
        raise JobError("Not a stock DM-32UV firmware file this build knows: %s" % e)
    return {"name": prof.get("name"), "bytes": len(data)}


def cmd_update(a, out):
    from rfoundry import boards, manifest as mf
    from rfoundry import serialflash as sf
    board = boards.get(BOARD)
    with open(a.image, "rb") as f:
        image = f.read()
    try:
        m = mf.load(a.manifest)
        mf.verify(m, image, board.id)
    except mf.ManifestError as e:
        raise JobError("The build doesn't check out: %s" % e)
    app, slot = sf.split_slot(board, image)
    stock = None
    if a.stock:
        with open(a.stock, "rb") as f:
            stock = f.read()
    dev = a.port
    found = None
    offered = False
    if a.route != sf.BOOTLOADER:
        found = sf.probe(dev)
        if found:
            pb = boards.from_debuglink_name(found.get("board") or "")
            if pb is None or pb.id != board.id:
                raise JobError("The radio on the cable reports board %r, the build is for the DM-32UV: refused"
                               % found.get("board"))
            offered = sf.stub_offered(dev)
            out.log("The radio runs RadioFoundry %s (codec %s), stub entry %s"
                    % (found.get("git"), found.get("codec"), "offered" if offered else "not offered"))
    try:
        route, why = sf.choose_route(a.route, found, offered)
        out.log("Route: %s: %s" % (route, why))
        if a.route == "auto" and route != sf.STUB:
            # Install means the way without keys; update mode is asked for by its own button
            if not found:
                raise JobError("The radio doesn't answer on the programming cable: switch it on, with the cable in. If "
                               "it won't start, or runs Baofeng's firmware, install through update mode instead")
            raise JobError("The firmware on the radio can't take an update without keys (it has no stub entry): "
                           "install through update mode instead")
        # the radio's own codec stays on the stub route; the update mode route needs one made from the stock file
        asked = "keep" if route == sf.STUB and board.codec_present((found or {}).get("codec")) else "auto"
        mode, cwhy, risk, expect_codec, source = sf.decide_codec(board, route, asked, slot is not None,
                                                                 stock is not None, found)
        if mode == "merge" and source == "file":
            slot, name = sf.slot_from_file(board, app, stock)
            out.log("Codec made from your stock file (%s)" % name)
        out.log("Codec: %s: %s" % (mode, cwhy))
        if risk:
            out.log("Note: " + risk)
        raw = sf.contiguous(board, app, slot if mode == "merge" else None)
        for line in sf.describe(board, route, raw, mode):
            out.log(line)
        if route == sf.STUB:
            out.state("Writing the firmware")
            written, same = sf.flash_stub(dev, raw, log=out.log,
                                          progress=lambda d, t: out.progress(d, t, "changed sectors"))
            out.log("%d sector(s) written, %d unchanged, each checked by CRC" % (written, same))
        else:
            for line in sf.update_mode_steps(board):
                out.log(line)
            out.state("Waiting for the radio in update mode (PTT and SK1 at power-on)")
            sf.flash_bootloader(dev, raw, board, log=out.log, wait_s=a.wait, name=os.path.basename(a.image),
                                progress=lambda d, t: out.progress(d, t, "blocks written"))
    except sf.SerialError as e:
        raise JobError(str(e))
    out.state("Waiting for the radio to start")
    after = sf.wait_for_rfoundry(dev, 30)
    want = m.get("git")
    result = {"route": route, "codec_mode": mode, "expected_git": want, "git": (after or {}).get("git"),
              "codec": (after or {}).get("codec")}
    if after is None:
        result["note"] = ("The radio didn't answer after the restart. If its screen shows the start-up, all is well; if "
                          "it stays dark, install again through update mode")
    elif want and not str(after.get("git") or "").startswith(want):
        raise JobError("The radio restarted with %s, not the build's %s" % (after.get("git"), want))
    elif not board.codec_present(after.get("codec")):
        result["note"] = "The radio has no codec (codec=%s): FM works, DMR voice is off" % after.get("codec")
    return result


def database(link, iddb_read):
    """The radio's DMR ID database beside the map: {"format", "count" (as written), "fits" (within its first 256 KB,
    the room the map leaves it), "shown" (the radio's own count: none while one that needs the map's room is beside
    the map; None where its firmware can't say)}, or None for none"""
    import cps_fast
    info = link.info()
    cache = {}

    def get(addr, n):
        out = b""
        while n > 0:
            base = addr - addr % 4096
            if base not in cache:
                cache[base] = bytes(link.read_block(base))
            part = cache[base][addr - base:addr - base + n]
            out += part
            addr, n = addr + len(part), n - len(part)
        return out
    db = iddb_read.Database(get, flash_start=info["flash_start"])
    if db.format is None:
        return None
    fits = db.count <= db.per_area1 if db.format == "N" else db.size <= iddb_read.AREA1_SIZE
    try:
        shown = link.iddb().get("records")
    except (cps_fast.FastError, KeyError, IndexError, struct.error):
        shown = None
    return {"format": db.format, "count": db.count, "fits": bool(fits), "shown": shown}


def cmd_topo(a, out):
    try:
        import iddb_read
        import topo_write
    except ImportError:
        raise JobError("This build's tools can't load the contour map yet: check for a new build (Check now, above)")
    data = None
    if not a.erase:
        with open(a.map, "rb") as f:
            data = f.read()
        try:
            topo_write.check_file(data)
        except topo_write.TopoError as e:
            raise JobError("The Pi's map file: %s" % e)
    p = need_rfoundry(a.port)
    link = fast_link(a.port)
    t0 = time.monotonic()
    try:
        start, room = topo_write.place(link)
        db = database(link, iddb_read)
        res = {"uid": p.get("uid") or "radio", "git": p.get("git"), "database": db}
        if a.erase:
            out.state("Removing the contour map")
            res.update(erased=topo_write.erase(link, start), state="none", have=0)
            return res
        if len(data) > room:
            raise JobError("The map is %d bytes, and this radio has room for %d" % (len(data), room))
        blocks = topo_write.blocks_of(data, start)
        out.state("Comparing with the radio's")
        bad = topo_write.differ(link, blocks)
        res.update(blocks=len(blocks), have=len(blocks) - len(bad))
        if a.check or not bad:
            if not a.check:
                res["written"] = 0          # the radio held it already
            res["state"] = "loaded" if not bad else \
                "other" if bytes(link.read_block(start))[:4] == topo_write.MAGIC else "part" if len(bad) < len(blocks) \
                else "none"
            return res
        if db and not db["fits"] and not a.anyway:
            raise JobError("The radio's DMR ID database (%d callsigns) needs the room the map takes: loading the map "
                           "wipes it. A database that fits its first 256 KB (about 17,000 callsigns) can go beside the "
                           "map" % db["count"], code="database")
        if not link.info().get("writable"):
            raise JobError("The radio's storage can't be written now (storage not ready)")
        out.state("Loading the contour map")
        n = topo_write.put(link, blocks, start, progress=lambda d, t: out.progress(d, t, "blocks written"))
        out.state("Comparing")
        bad = topo_write.differ(link, blocks)
        if bad:
            raise JobError("After the load %d block(s) differ on the radio: Load the map again" % len(bad))
        res.update(state="loaded", written=n, have=len(blocks), seconds=round(time.monotonic() - t0, 1),
                   database=database(link, iddb_read))
        return res
    except topo_write.TopoError as e:
        raise JobError(str(e))
    finally:
        link.close()


def cmd_sat(a, out):
    try:
        import rfoundry_debug
        import satellite_tle as tle
    except ImportError:
        raise JobError("This build's tools can't load satellites yet: check for a new build (More > Firmware)",
                       code="tools")
    data = None
    if a.bundle:
        with open(a.bundle, encoding="utf-8") as f:
            data = json.load(f)
        if not data.get("records"):
            raise JobError("No satellite to load: choose some first")
    p = need_rfoundry(a.port)
    if "SATELLITE_TLE" not in str(p.get("features", "")).split(","):
        raise JobError("The radio's firmware has no satellite tracking: install the newest build (More > Firmware)",
                       code="firmware")
    out.state("Reading the radio's satellites" if data is None else
              "Loading %d satellite%s" % (len(data["records"]), "" if len(data["records"]) == 1 else "s"))
    link = rfoundry_debug.DebugLink(port=a.port, timeout=2.0)
    try:
        loaded = None
        if data is not None:
            loaded = tle.install_records(link, data["records"], profiles=data["profiles"])["count"]
        capacity, entries = tle.radio_inventory(link)
        try:
            profiles = tle.radio_frequency_profiles(link) if entries else []
        except (tle.SatelliteTleError, rfoundry_debug.DebugLinkError):
            profiles = []           # an inventory without profiles (elements only): nothing to show for them
    except tle.SatelliteTleError as e:
        text = str(e)
        raise JobError(text[:1].upper() + text[1:])
    finally:
        link.close()
    return {"uid": p.get("uid") or "radio", "git": p.get("git"), "capacity": capacity, "loaded": loaded,
            "inventory": [[int(i), int(e)] for i, e in entries], "profiles": profiles}


COMMANDS = {"probe": cmd_probe, "backup": cmd_backup, "restore": cmd_restore, "update": cmd_update,
            "stock": cmd_stock, "topo": cmd_topo, "who": cmd_who, "sat": cmd_sat}


def main(argv=None, stream=None):
    ap = argparse.ArgumentParser(description="The panel's radio jobs on the programming cable")
    ap.add_argument("--tools", required=True, help="a build's tools (fw_store.tools_dir())")
    ap.add_argument("--port", help="the programming cable's serial port")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    b = sub.add_parser("backup")
    b.add_argument("--out", required=True)
    b.add_argument("--cache")
    r = sub.add_parser("restore")
    r.add_argument("--image", required=True)
    r.add_argument("--keep-settings", action="store_true", help="leave the radio's codeplug settings area as it is")
    u = sub.add_parser("update")
    u.add_argument("--image", required=True)
    u.add_argument("--manifest", required=True)
    u.add_argument("--route", choices=("auto", "bootloader"), default="auto")
    u.add_argument("--stock")
    u.add_argument("--wait", type=int, default=120)
    s = sub.add_parser("stock")
    s.add_argument("--stock", required=True)
    sub.add_parser("who")
    t = sub.add_parser("topo")
    t.add_argument("--map", help="the height grid file (the Pi's maps/north-island.topo)")
    t.add_argument("--check", action="store_true", help="what the radio holds: write nothing")
    t.add_argument("--erase", action="store_true", help="take the map off the radio")
    t.add_argument("--anyway", action="store_true", help="load it over a DMR ID database that needs the room")
    st = sub.add_parser("sat")
    st.add_argument("--bundle", help="the satellites to give the radio (sat_store.bundle() as JSON); none: read")
    a = ap.parse_args(argv)
    if a.cmd == "topo" and (a.check and a.erase or not a.erase and not a.map):
        ap.error("topo: --map FILE to load or --check, or --erase")
    out = Out(stream)
    try:
        use_tools(a.tools)
        if a.cmd != "stock" and not a.port:
            raise JobError("No programming cable found")
        out.send(result=COMMANDS[a.cmd](a, out))
        return 0
    except JobError as e:
        out.send(error=str(e), **({"code": e.code} if e.code else {}))
    except Exception as e:      # the tools' own errors (a cable pulled out, a radio that stopped answering)
        out.send(error="%s: %s" % (type(e).__name__, e))
    return 1


if __name__ == "__main__":
    sys.exit(main())
