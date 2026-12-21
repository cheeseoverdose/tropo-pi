# station_demo.py - read the Kestrel DROP every few minutes and print the
# APRS weather packet the station would send.
#
# Until the SA818 and GPS are wired in, position and altitude come from the
# settings below. Later the GPS fills them in, and the packet goes to the
# radio instead of the screen.

import asyncio
import kestrel_drop
from aprs_wx import wx_info, wx_packet

CALL = "ZL1XXX-13"      # your callsign with the weather SSID
LAT = -39.1297          # decimal degrees, south is negative (an example: Mount Tongariro's summit)
LON = 175.6358          # east is positive
ALT_M = 1978.0          # station height in metres
EVERY_S = 300           # 5 minutes - normal for an APRS weather station
COMMENT = "Pico W + Kestrel DROP"


async def main():
    while True:
        try:
            r = await kestrel_drop.read_once()
            info = wx_info(LAT, LON, ALT_M, temp_c=r["temp_c"], rh=r["rh"],
                           station_hpa=r["station_hpa"], comment=COMMENT)
            print(r)
            print(wx_packet(CALL, info))
        except Exception as e:
            print("read failed:", repr(e))
        await asyncio.sleep(EVERY_S)


asyncio.run(main())
