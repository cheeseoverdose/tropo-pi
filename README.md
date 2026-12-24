# Tropo Pi's 3D sea floor: the map

This branch holds only a map, no program. The 3D sea floor on Tropo Pi (`pi/sea3d/` on the main branch, `/3d` on the Pi)
draws it. It is 47 MB, too much to come with every update of the Pi, so the Pi fetches it from here once
(`pi/sea3d_store.py`) and checks every file against the list that came with its update (`pi/maps/sea3d.json`: this
branch's commit, and each file's length and SHA-256).

Not for navigation.

## mayor-island

Mayor Island (Tūhua) in the Bay of Plenty and the sea floor round it, out to where the ship's survey ends.

| File | What it is |
|---|---|
| `t/<level>_<column>_<row>.png` | The surface, in squares of 512 x 512 cells. Level 0 has cells of 1 m (the island and its shore), level 1 of 2 m (all of it, as the ship measured it), then 4, 8, 16 and 32 m for the view from further off |
| `tiles.json` | Each square: level, column, row (from the south-west), its lowest and highest, in metres |
| `names.json` | Names and rocks: name, second name, east, north, kind, how important |
| `pinnacles.json` | Tops that stand 6 m or more over the ground round them: name, 1 if it is a published name, east, north, depth, how far it stands, how important |
| `spots.json` | Spot depths, each the shallowest of its patch, rounded down to 0.1 m: east, north, depth, 0 for the widest patches to 4 for the closest |
| `reserve.json` | The corners of the Tūhua (Mayor Island) Marine Reserve |
| `shore.json`, `tracks.json` | The high-water line and the walking tracks |
| `tides.json` | Tauranga's tide as 35 waves, and its mean level: `pi/sea3d/geo.js` says how they go together |
| `sources.json` | Where the depths come from, in words for the page |
| `about.json` | What the map is called |

Positions are metres in UTM zone 60 south (WGS 84, EPSG:32760). Heights are metres above chart datum, about the lowest
tide: depths are below 0. Column 0, row 0 of every level starts at 425984 E, 5865472 N.

A square's PNG is grey, 525 x 1575: three pictures of 525 x 525 under each other, the square with 6 cells of its
neighbours round it. The first two are the high and low bytes of what is left of each height after guessing it from the
three cells beside it (left + above - above left), 2n for n and 2n - 1 for -n. A height is then n x 0.01 - 299 m at
levels 0 to 2 and n x 0.02 - 600 m at 3 to 5, and 65535 is nothing measured. The third picture says what each cell is:
1 ship, 2 laser over water, 3 land, 4 a gap closed from its edges, 5 a guess, 6 a coarser grid, 7 an islet with no
height, 8 lake, and from 16 up land with bush on it, a fifth of a metre a step. `pi/sea3d/reader.js` reads them.

## Where it comes from, and the licenses

| What | Source | License |
|---|---|---|
| Depths | Toitū Te Whenua Land Information New Zealand (LINZ): Bay of Plenty multibeam survey HS39, 2012, a depth every 2 m | CC BY 4.0 |
| The island's heights and bush | LINZ: its laser (LiDAR) survey's 1 m ground and surface models | CC BY 4.0 |
| Names, rocks, tracks, coastline, lakes, islets | LINZ: Topo50 map data and the New Zealand Gazetteer | CC BY 4.0 |
| The marine reserve | Department of Conservation Te Papa Atawhai | CC BY 4.0 |
| The tide | Worked out from LINZ's tide table for Tauranga, 2027 | CC BY 4.0 |
| The positions of a few reefs and dive sites | Wikivoyage: Mayor Island | CC BY-SA 4.0 |

Sourced from the LINZ Data Service and licensed by Toitū Te Whenua Land Information New Zealand for re-use under the
Creative Commons Attribution 4.0 International licence. Crown Copyright: Department of Conservation Te Papa Atawhai.

Changed from the originals: put on one grid and one datum (NZVD2016 heights and chart datum, 1.26 m apart here), joined
into one surface and packed in squares. In a strip along the shore, 0.48 km², nobody has measured: the surface there is
a guess between the ship's depths and the land, marked as one. Neither LINZ nor DOC endorses this map.

Only Tūhua Reef and Two Fathom Reef are published names among the pinnacles. The others are called after the nearest
named place.
