#!/usr/bin/env python3
# send_test_wx.py - test the radio's weather input from a PC, before any Pico or
# cable surgery: sends the same NMEA MDA sentence kestrel_bridge.py sends,
# through an ordinary (uncut) programming cable.
#
#   pip install pyserial
#   python send_test_wx.py --port COM5                      (Windows)
#   python send_test_wx.py --port /dev/ttyUSB0 --temp -3.5 --rh 90 --press 985.0
#   python send_test_wx.py --port COM5 --print-only         (just show the sentence)
#
# On the radio (Tramper Nav Basic with the weather input): Tools > APRS > KISS on
# USB off, then Ballistics > Weather shows the reading within a few seconds.
# Stop with Ctrl+C; the radio drops the reading 10 minutes after the last one.

import argparse
import time


def fixed(v, places):
    """A number as text with exactly this many decimals ('-3.45')."""
    return "" if v is None else "%.*f" % (places, v)


def mda(temp_c=None, rh=None, dew_c=None, station_hpa=None, talker="WI"):
    f = [""] * 20
    if station_hpa is not None:
        f[0] = fixed(station_hpa * 0.0295299830714, 3)     # inches of mercury
        f[2] = fixed(station_hpa / 1000.0, 4)              # bars
    f[1], f[3] = "I", "B"
    f[4], f[5] = fixed(temp_c, 2), "C"
    f[7] = "C"
    f[8] = fixed(rh, 2)
    f[10], f[11] = fixed(dew_c, 2), "C"
    f[13], f[15], f[17], f[19] = "T", "M", "N", "M"
    body = talker + "MDA," + ",".join(f)
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return "$%s*%02X\r\n" % (body, cs)


def dew_point(t, rh):
    """Magnus formula (Sonntag 1990 constants), good to about 0.1 C."""
    import math
    if t is None or not rh:
        return None
    g = math.log(rh / 100.0) + 17.62 * t / (243.12 + t)
    return 243.12 * g / (17.62 - g)


def main():
    ap = argparse.ArgumentParser(description="Send test weather to the radio's programming port")
    ap.add_argument("--port", help="the programming cable's serial port (COM5, /dev/ttyUSB0)")
    ap.add_argument("--temp", type=float, default=22.57, help="air temperature, C (default 22.57)")
    ap.add_argument("--rh", type=float, default=59.39, help="relative humidity, %% (default 59.39)")
    ap.add_argument("--press", type=float, default=1012.1,
                    help="STATION pressure, hPa: what a barometer reads where you are (default 1012.1)")
    ap.add_argument("--dew", type=float, help="dew point, C (default: worked out from --temp and --rh)")
    ap.add_argument("--every", type=float, default=10.0, help="seconds between sentences (default 10)")
    ap.add_argument("--count", type=int, default=0, help="stop after this many (default: until Ctrl+C)")
    ap.add_argument("--print-only", action="store_true", help="print the sentence and stop")
    a = ap.parse_args()

    dew = a.dew if a.dew is not None else dew_point(a.temp, a.rh)
    line = mda(a.temp, a.rh, dew, a.press)
    if a.print_only or not a.port:
        print(line, end="")
        if not a.port and not a.print_only:
            print("(give --port to send it)")
        return

    import serial    # pyserial
    with serial.Serial(a.port, 115200, timeout=0) as port:
        n = 0
        try:
            while a.count == 0 or n < a.count:
                port.write(line.encode())
                port.flush()
                n += 1
                print(time.strftime("%H:%M:%S"), line, end="")
                time.sleep(a.every)
        except KeyboardInterrupt:
            pass
        # Whatever the radio said back (it shouldn't say anything with KISS off)
        back = port.read(4096)
        if back:
            print("The radio sent %d bytes back: is KISS on USB on?" % len(back))


if __name__ == "__main__":
    main()
