#!/usr/bin/env python3
# fake_radio.py - a DM-32UV on a serial port, for the tests that drive the real RadioFoundry tools: a pseudo-terminal
# whose far end is RadioFoundry's cpsSim (tests/host/cpsSim in the firmware checkout: the codeplug and its fast protocol
# on a simulated flash), answering as a DM-32UV running Tropo. VERSION and INFO_CHIP are answered here
# (cpsSim calls itself "sim"), and PING as the firmware answers it (an echo: cpsSim has none, and the bridge finds the
# radio by it); every other byte goes to cpsSim and its answers come back.
#
#   with FakeRadio(cpssim) as r:  ...r.port...           (r.port: the device to open, at any baud rate)

import os
import struct
import subprocess
import threading
import tty

SOF = b"\xA5\x5A"
PING, VERSION, INFO_CHIP = 0x01, 0x02, 0x0B
UID = bytes(range(0x30, 0x3C))


def crc16(data, crc=0xFFFF):
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def frame(cmd, seq, payload):
    body = bytes([cmd, seq]) + struct.pack("<H", len(payload)) + payload
    return SOF + body + struct.pack("<H", crc16(body))


class FakeRadio:
    def __init__(self, cpssim, args=("--populate",), git="b0c7aef5", features="FM,DMR,CPS_FAST,HOSTLINK,DEBUGLINK"):
        self.version = ("proto=1\nboard=DM-32UV\ngit=%s\ncodec=dm32-049\nfeatures=%s\n" % (git, features)).encode()
        self.sim = subprocess.Popen([cpssim] + list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.master, slave = os.openpty()
        tty.setraw(slave)
        self.port = os.ttyname(slave)
        self.slave = slave
        self.lock = threading.Lock()
        self.stopped = False
        self.seen = []                      # the debug link commands that came
        threading.Thread(target=self._host, daemon=True).start()
        self.reader = threading.Thread(target=self._radio, daemon=True)
        self.reader.start()

    def _send(self, data):
        with self.lock:
            os.write(self.master, data)

    def _host(self):
        """What the computer sends: VERSION and INFO_CHIP answered here, the rest to cpsSim"""
        buf = bytearray()
        while not self.stopped:
            try:
                data = os.read(self.master, 4096)
            except OSError:
                return
            if not data:
                return
            buf += data
            while buf:
                i = buf.find(SOF)
                if i != 0:
                    n = len(buf) if i < 0 else i
                    if i < 0 and buf[-1:] == SOF[:1]:
                        n -= 1                      # maybe the start of a frame: wait for the next byte
                    if n <= 0:
                        break
                    self._to_sim(bytes(buf[:n]))
                    del buf[:n]
                    continue
                if len(buf) < 6:
                    break
                size = buf[4] | buf[5] << 8
                if len(buf) < 8 + size:
                    break
                f = bytes(buf[:8 + size])
                del buf[:8 + size]
                cmd, seq = f[2], f[3]
                self.seen.append(cmd)
                if cmd == VERSION:
                    self._send(frame(cmd | 0x80, seq, b"\x00" + self.version))
                elif cmd == PING:
                    self._send(frame(cmd | 0x80, seq, b"\x00" + f[6:6 + size]))
                elif cmd == INFO_CHIP:
                    self._send(frame(cmd | 0x80, seq, b"\x00" + struct.pack("<IH", 0x20, 1024) + UID))
                else:
                    self._to_sim(f)

    def _to_sim(self, data):
        try:
            self.sim.stdin.write(data)
            self.sim.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def _radio(self):
        while not self.stopped:
            try:
                data = os.read(self.sim.stdout.fileno(), 4096)
            except OSError:
                return
            if not data:
                return
            self._send(data)

    def close(self):
        self.stopped = True
        try:
            self.sim.stdin.close()
        except OSError:
            pass
        try:
            self.sim.wait(5)
        except subprocess.TimeoutExpired:
            self.sim.kill()
            self.sim.wait(5)
        self.reader.join(5)                 # cpsSim gone: its output ends, so does the reader
        self.sim.stdout.close()
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
