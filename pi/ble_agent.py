# ble_agent.py - a BlueZ pairing agent with a keyboard and a display, for one run of the Pi's Bluetooth tools: the
# rangefinder explorer (rangefinder_explorer.py: the code typed at its console) and the chronograph listener
# (chrono.py: the code typed on the panel's Chronograph page). What a device shows is asked for through
# ask(kind, prompt), kind "passkey" or "pin", which gives back the text typed, or None when nothing came.
#
#   agent = await start(path, ask, log, who)   BlueZ's default agent from now; None where there is no BlueZ
#   await make_default(agent)                  the default again, before a pairing
#   await stop(agent)
#
# log(kind, text) gets "PAIR" lines (what the device asks, what to type on it) and an "INFO" line when there is no
# agent. Its methods are plain, not async: an answer holds everything up until it comes, which is what pairing wants.

import re


async def start(path, ask, log, who="device"):
    """Register as BlueZ's pairing agent (keyboard and display) at this object path: (bus, manager, path), or None
    where there is no BlueZ or no D-Bus library"""
    try:
        from dbus_fast import BusType
        from dbus_fast.aio import MessageBus
        from dbus_fast.service import ServiceInterface, method
    except ImportError:
        try:
            from dbus_next import BusType
            from dbus_next.aio import MessageBus
            from dbus_next.service import ServiceInterface, method
        except ImportError:
            return None

    class Agent(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.Agent1")

        @method()
        def Release(self):
            pass

        @method()
        def RequestPinCode(self, device: "o") -> "s":
            log("PAIR", "the %s asks for a PIN code" % who)
            return ask("pin", "Type the PIN code the %s shows (or its manual gives), then Enter: " % who) or ""

        @method()
        def RequestPasskey(self, device: "o") -> "u":
            log("PAIR", "the %s asks for a passkey" % who)
            got = ask("passkey", "Type the 6 digits the %s shows, then Enter (30 s): " % who) or "0"
            return int(re.sub(r"\D", "", got) or "0")

        @method()
        def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
            log("PAIR", "type %06d on the %s" % (passkey, who))

        @method()
        def DisplayPinCode(self, device: "o", pincode: "s"):
            log("PAIR", "type %s on the %s" % (pincode, who))

        @method()
        def RequestConfirmation(self, device: "o", passkey: "u"):
            log("PAIR", "the codes are %06d: accepted (if the %s shows another, say so)" % (passkey, who))

        @method()
        def RequestAuthorization(self, device: "o"):
            pass

        @method()
        def AuthorizeService(self, device: "o", uuid: "s"):
            pass

        @method()
        def Cancel(self):
            log("PAIR", "pairing cancelled")

    try:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        bus.export(path, Agent())
        obj = bus.get_proxy_object("org.bluez", "/org/bluez", await bus.introspect("org.bluez", "/org/bluez"))
        mgr = obj.get_interface("org.bluez.AgentManager1")
        await mgr.call_register_agent(path, "KeyboardDisplay")
        await mgr.call_request_default_agent(path)
        return bus, mgr, path
    except Exception as e:
        log("INFO", "no pairing agent (%s): if pairing fails, pair with bluetoothctl first (see the README)" % e)
        return None


async def make_default(agent):
    """BlueZ's default agent again (another tool's run may have taken it and left none): before a pairing"""
    if agent:
        bus, mgr, path = agent
        try:
            await mgr.call_request_default_agent(path)
        except Exception:
            pass


async def stop(agent):
    if agent:
        bus, mgr, path = agent
        try:
            await mgr.call_unregister_agent(path)
        except Exception:
            pass
        bus.disconnect()
