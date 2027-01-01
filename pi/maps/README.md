# The GPS page's map

The GPS page draws the radio's own map, from the same two files the radio uses, and round it the rest of the world, from
a third. The Pi serves them to the page, so the map works in the field with no internet.

| File | What it is | Size |
|---|---|---|
| `basemap.bin` | The radio's built-in basemap: the coast, lakes, rivers and streams, roads, DOC tracks, huts, peaks, spot heights and towns of the North Island. The bytes of `nav_basemap` in Tramper Nav Basic's `core/navigate/basemap_data.c` (format: `docs/spec/navigate.md` section 7) | 203 KB |
| `north-island.topo` | The height map the radio draws its contour lines from: a height every 160 m everywhere, every 32 m within about 2 km of a DOC track or hut. The same file the contour map loader puts in the radio (format: `docs/spec/navigate.md` section 9) | 6.5 MB |

| `world.map` | The world: the land in the colours satellites see it in, the coasts, lakes, rivers and countries' borders. No names and no roads. The colours are 2.4 km a dot at the equator, the lines those of a map of 1:10 million; New Zealand's coast and larger lakes are right to some 40 m. The page fetches only the pieces in sight (the comment over `World` in `map.js` says what is where in it) | 8.1 MB |

The first two are from Tramper Nav Basic at 357ffa1. `tests/test_map_js.py` checks that `map.js` reads them exactly as the
radio's readers do, and `tests/test_world_map.py` what is in the third.

## Sources and licenses

All of it is open data, free to copy, share and change with the credit below. The map shows a short credit in its
corner; tapping it shows the whole of this.

| Layer | Source | License |
|---|---|---|
| Heights, contour lines, the coast, peak and spot heights | Toitū Te Whenua Land Information New Zealand: the New Zealand Contour-Interpolated 8m DEM | CC BY 4.0 |
| Peak and town names | Toitū Te Whenua LINZ: the New Zealand Gazetteer | CC BY 4.0 |
| Lakes, streams near the tracks, wide rivers | Toitū Te Whenua LINZ: NZ Lake Polygons (Topo, 1:50k), NZ River Name Lines and Polygons (Pilot) | CC BY 4.0 |
| Huts and tracks | Department of Conservation Te Papa Atawhai: DOC Huts, DOC Walking Experiences | CC BY 4.0 |
| Rivers away from the tracks, roads, the larger towns | Natural Earth | public domain |
| The world's coasts, lakes, rivers and borders | Natural Earth, 1:10 million and coarser | public domain |
| New Zealand's coast and larger lakes in it | Toitū Te Whenua LINZ | CC BY 4.0 |
| The colour of its land | NASA's Blue Marble: Next Generation (Reto Stöckli, NASA Earth Observatory), the month of summer on either half | free to use, with the credit |

The credits, in the words the sources ask for:

- Sourced from the LINZ Data Service and licensed by Toitū Te Whenua Land Information New Zealand for re-use under
  the Creative Commons Attribution 4.0 International licence.
- Crown Copyright: Department of Conservation Te Papa Atawhai 2026. Huts and tracks as DOC listed them in December
  2026: they may now be out of date.
- Made with Natural Earth.

Changed from the originals: simplified, cut to the North Island, put on the NZTM2000 grid and packed in the radio's
map formats; the contour lines and spot heights are worked out from the heights. Neither LINZ nor DOC endorses this
map. The license: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). LINZ's own page on credits:
[Attributing LINZ data](https://www.linz.govt.nz/products-services/data/licensing-and-using-data/attributing-linz-data).

Borders are where Natural Earth has them, which is who holds the ground, not who claims it; those in dispute are dashed.
That is no opinion of ours.

The map is an overview, not a topographic map. The coast and the larger rivers away from the tracks can be a few
hundred meters out, and the contour lines are no better than the 1:50,000 map they were made from. Huts and tracks
are DOC's lists when the firmware was built, open or not: check with DOC before you count on one. Don't rely on a GPS
alone: carry a map and compass in the hills.

## The 3D sea floor's map

`sea3d.json` is only a list: which map the 3D sea floor page (`pi/sea3d/`) draws, the commit of this repository it is
in (on the `map-3d` branch, which holds nothing else), and every file's length and SHA-256. The map itself is 323 MB, so
the Pi fetches it once (`sea3d_store.py`), and of a newer one only what is new in it, keeps it in `/var/lib/tropo-pi/maps/3d` and
takes nothing that isn't on the list to the byte. What its files are, where they come from and their licenses are in that branch's own `README.md`:
surveyed depths, heights, names and tides from Toitū Te Whenua LINZ, the marine reserve from the Department of
Conservation, and further out what ships' sonar and the world's ocean grid have, from GMRT (all CC BY 4.0), the positions of a few reefs and dive sites from Wikivoyage (CC BY-SA 4.0), the names and places
of the Aldermen's reefs and dive spots off a hand-drawn dive map, and the sea between the surveys, as an estimate, from
NIWA's Bay of Plenty and Hauraki Gulf grids. Those are not CC BY: not for navigation, not for commercial use, and passed on
only under NIWA's own licence (BY-NN-NC-SA 1.0).

For a new map: commit its folder on that branch, then write the list from the folder and that commit, and check it:

```
python3 pi/sea3d_store.py manifest ../map-3d/coromandel-to-tauranga <the commit> > pi/maps/sea3d.json
python3 -m unittest tests.test_sea3d_store
```

Push the branch before the list: a Pi with a list whose commit isn't on GitHub keeps the map it has.

## Updating them

With a newer Tramper Nav Basic checkout beside this one:

```
python3 -c "import re,sys; s=open(sys.argv[1]).read(); s=s[s.index('nav_basemap['):]; s=s[s.index('{')+1:s.index('}')]; open(sys.argv[2],'wb').write(bytes(int(x,16) for x in re.findall(r'0x([0-9A-Fa-f]{2})',s)))" ../tramper-nav-basic/core/navigate/basemap_data.c pi/maps/basemap.bin
```

For the height map, copy the `north-island.topo` you load into the radio, or make one with the firmware's
`tools/gen_topo.py --out north-island.topo` (it fetches LINZ's public elevation data; no account needed). Then run
`python3 -m unittest discover -s tests -p test_map_js.py`: with new files the checks against the radio's readers are
skipped and the rest still run. Install again on the Pi to put them in `/opt/tramper-pi/maps`.
