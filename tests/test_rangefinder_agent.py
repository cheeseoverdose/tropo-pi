#!/usr/bin/env python3
# test_rangefinder_agent.py - the rangefinder explorer's pairing agent (pi/rangefinder_explorer.py) against dbus-fast,
# without a system bus: its methods carry BlueZ's Agent1 signatures, it registers as the default agent with keyboard
# and display, a passkey or PIN typed comes back as BlueZ wants it, and it unregisters. Skipped without dbus-fast
# (bleak's on Linux: on the Pi it's there).
#
#   python3 -m unittest discover -s tests

import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import rangefinder_explorer as rx  # noqa: E402

try:
    import dbus_fast.aio
    from dbus_fast.service import ServiceInterface
except ImportError:
    dbus_fast = None


class Console:
    def __init__(self, answers):
        self.answers, self.asked = list(answers), []

    def ask(self, prompt, timeout=None):
        self.asked.append(prompt)
        return self.answers.pop(0)


@unittest.skipUnless(dbus_fast, "needs dbus-fast")
class TestAgent(unittest.TestCase):
    def test_agent(self):
        calls = []

        class Mgr:
            async def call_register_agent(self, path, cap):
                calls.append(("register", path, cap))

            async def call_request_default_agent(self, path):
                calls.append(("default", path))

            async def call_unregister_agent(self, path):
                calls.append(("unregister", path))

        class Bus:
            def __init__(self, bus_type=None):
                self.exported = {}

            async def connect(self):
                return self

            def export(self, path, iface):
                self.exported[path] = iface

            async def introspect(self, dest, path):
                return None

            def get_proxy_object(self, dest, path, intro):
                return mock.Mock(get_interface=lambda name: Mgr())

            def disconnect(self):
                calls.append(("disconnect",))

        logs = []
        console = Console(["123 456", "0000"])

        async def go():
            with mock.patch.object(dbus_fast.aio, "MessageBus", Bus):
                agent = await rx.agent_start(console, lambda *a: logs.append(a))
            iface = agent[0].exported[rx.AGENT_PATH]
            ms = {m.name: m for m in ServiceInterface._get_methods(iface)}
            self.assertEqual({k: (m.in_signature, m.out_signature) for k, m in ms.items()}, {
                "Release": ("", ""), "RequestPinCode": ("o", "s"), "RequestPasskey": ("o", "u"),
                "DisplayPasskey": ("ouq", ""), "DisplayPinCode": ("os", ""), "RequestConfirmation": ("ou", ""),
                "RequestAuthorization": ("o", ""), "AuthorizeService": ("os", ""), "Cancel": ("", "")})
            self.assertEqual(ms["RequestPasskey"].fn(iface, "/org/bluez/hci0/dev_C3"), 123456)    # as the bus calls
            self.assertEqual(ms["RequestPinCode"].fn(iface, "/org/bluez/hci0/dev_C3"), "0000")
            ms["DisplayPasskey"].fn(iface, "/org/bluez/hci0/dev_C3", 42, 0)
            await rx.agent_stop(agent)
        asyncio.run(go())
        self.assertEqual(calls[:2], [("register", rx.AGENT_PATH, "KeyboardDisplay"), ("default", rx.AGENT_PATH)])
        self.assertEqual(calls[-2:], [("unregister", rx.AGENT_PATH), ("disconnect",)])
        self.assertIn(("PAIR", "type 000042 on the rangefinder"), logs)
        self.assertEqual(len(console.asked), 2)


if __name__ == "__main__":
    unittest.main()
