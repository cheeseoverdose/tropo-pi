# Tropo Pi's 3D sea floor: the map

This branch holds only a map, no program. The 3D sea floor on Tropo Pi (`pi/sea3d/` on the main branch, `/3d` on the Pi)
draws it. It is 236 MB, too much to come with every update of the Pi, so the Pi fetches it from here once
(`pi/sea3d_store.py`) and checks every file against the list that came with its update (`pi/maps/sea3d.json`: this
branch's commit, and each file's length and SHA-256).

Not for navigation.

## coromandel-to-tauranga

One map of 262 km a side, from the Hauraki Gulf to the Bay of Plenty. Ships and aircraft have surveyed these parts of it;
round them the land is a rough shape, and the sea between them is an estimate from NIWA's grids, marked as one:

- **Mayor Island (Tūhua)**: the island by laser at 1 m and the sea floor round it by ship's sonar at 2 m (the map this
  branch began with, its squares unchanged to the byte).
- **The Aldermen and the sea between them and the coast**: LINZ's Coromandel survey of 2020 (HS71), a depth every 2 m,
  in three pieces: a wedge between the coast and the islands, a block east of them, and a small square among them.
- **Off Coromandel Harbour**: the fourth piece of the same survey, on the other side of the peninsula.
- **The Aldermen themselves**: the islands and the rocks round them by laser (LINZ's 1 m model, here every 2 m).
- **The Bay of Plenty coast from Waihi Beach past Tauranga to Maketū**: LINZ's survey of 2024-25 (HS79), a depth every
  2 m, 2 to 63 m down.
- **Great Mercury Island (Ahuahu), its north-east side**: LINZ's laser depth trial of May 2013, flown from a plane, a
  height every 2.5 m: the sea floor out to about 1.5 km and 49 m down, the shore that dries, the north-east half of the
  island, and Green Island and Atiu (Middle Island). It is put on the 2 m grid: a height where the model's own cell has
  one, run straight between the cells round it, and each top of the model's own kept as it is, so no rock comes out lower
  than the laser found it. Kind 2 in the squares where it is under high water and 3 where it is land; the gaps between
  the laser's spots are closed from their edges (kind 4). It ends in a straight line across the island: beyond that the
  island is the rough shape still, bent over 200 m to meet the laser's land so there is no step. Good to about 0.5 m up
  and down and 4 m sideways; LINZ's own review found a laser can miss the very top of a rock.
- **North-east of the Mercury Islands**: LINZ's Auckland Explosives Dumping Ground survey of 2008, a depth every 5 m, 60
  to 1413 m down, with the strip the ship sounded on her way out past Cuvier Island. It is in at 32 m only (the finer
  squares count no deeper than 600 m).
- **The sea between them: an estimate.** NIWA's Bay of Plenty grid (a height every 25 m) and Hauraki Gulf grid (every
  20 m), 25774 km² together, made from older soundings and run in between them. It is kind 6 in the squares, the page draws
  its depth lines broken, and a depth's card says it is an estimate. Within 2 km of a survey it is bent to meet the
  survey at its edge. Where the surveys of 2020 and 2024 later went, the Bay of Plenty grid had been within 1.6 m of them
  half the time and within 6.1 m nine times in ten; at worst 51 m out: it misses rocks and pinnacles between soundings.

| File | What it is |
|---|---|
| `t/<level>_<column>_<row>.png` | The surface, in squares of 512 x 512 cells. Level 0 has cells of 1 m (Mayor Island and its shore), level 1 of 2 m (the sonar, as the ships measured it, and Great Mercury's laser), then 4, 8 and 16 m; level 5, of 32 m, and the four coarser ones (64 to 512 m) have everything, the rough land too |
| `tiles.json` | Each square: level, column, row (from the south-west), its lowest and highest, in metres |
| `about.json` | What the map is called; `world`: its south-west corner, its side, how many levels, the middle that positions on the page are counted from, and each level's step and offset; `places`: where to go to (name, second name, east, north, how far off, facing, tilt); `surveys`: which survey's depths lie where (west, south, east, north, what to say of them) |
| `names.json` | Names, rocks, heights: name, second name (or a few words on it, as a dive map's depth), east, north, kind, how important, and for a name of the rough map how far off it still shows |
| `pinnacles.json` | Tops that stand 6 m or more over the ground round them: name (none for most of the Coromandel survey's), 1 if it is a published name, east, north, depth, how far it stands, how important |
| `spots.json` | Spot depths, each the shallowest of its patch, rounded down to 0.1 m: east, north, depth, 0 for the widest patches to 4 for the closest; in that order |
| `reserve.json` | The corners of the Tūhua (Mayor Island) Marine Reserve |
| `shore.json`, `tracks.json` | The high-water line (the pieces of the mainland's that are in the map run out and back along themselves, so every line closes) and Mayor Island's walking tracks |
| `tides.json` | Tauranga's tide as 35 waves, and its mean level: `pi/sea3d/geo.js` says how they go together |
| `sources.json` | Where the depths come from, in words for the page |

Positions are metres in UTM zone 60 south (WGS 84, EPSG:32760). Heights are metres above chart datum, about the lowest
tide: depths are below 0. Column 0, row 0 of every level starts at 278528 E, 5767168 N. Mayor Island's own map was the
square from 425984 E, 5865472 N, 16,384 m a side: column 9, row 6 of level 5.

A square's PNG is grey, 525 x 1575: three pictures of 525 x 525 under each other, the square with 6 cells of its
neighbours round it. The first two are the high and low bytes of what is left of each height after guessing it from the
three cells beside it (left + above - above left), 2n for n and 2n - 1 for -n. A height is then n x 0.01 - 299 m at
levels 0 to 2, n x 0.02 - 600 m at 3 and 4 and n x 0.1 - 2700.05 m at 5 to 9 (`about.json` has these as `world.step` and
`world.offset`: the coarse squares reach down to the 2200 m of the deep water north of the Bay of Plenty, and count from
half a step off the whole metre so that flat ground never lies exactly on a depth line), and 65535 is nothing measured. The third
picture says what each cell is: 1 ship, 2 laser over water, 3 land, 4 a gap closed from its edges, 5 a guess, 6 an
estimate from a coarse grid (NIWA's), 7 an islet with no height, 8 lake, 9 land as a rough shape, and from 16 up land with bush on it, a fifth
of a metre a step. `pi/sea3d/reader.js` reads them.

What isn't in it: depths north-east of the Mercury Islands past the 2008 survey, where neither of NIWA's grids reaches (the
sea there is empty), the high protection areas of 2025 round the
Aldermen and Slipper Island (only Mayor Island's marine reserve is drawn), and a tide table of its own for the
Coromandel coast (the tide is Tauranga's everywhere, which is wrong off Coromandel Harbour by an hour and more).

## Where it comes from, and the licenses

| What | Source | License |
|---|---|---|
| Surveyed depths | Toitū Te Whenua Land Information New Zealand (LINZ): Bay of Plenty multibeam survey HS39, 2012, Coromandel multibeam survey HS71, 2020, and Bay of Plenty multibeam survey HS79, 2024-25, a depth every 2 m each; Auckland Explosives Dumping Ground multibeam survey, 2008, a depth every 5 m | CC BY 4.0 |
| The sea between the surveys (kind 6), and the land where the 8 m model has no sheet here (Auckland, Great Barrier, Whakatāne) | NIWA: the Bay of Plenty 25 m bathymetry model (Lamarche, G., Guntz, M., Mackay, K., Pallentin, A., and Mackay, E., 2018. Bay of Plenty. NIWA Miscellaneous Chart Series 109) and the Hauraki Gulf 20 m grid (the file `Hauraki_topobathy_DEM`) | **Not CC BY**: see below |
| Great Mercury's sea floor, shore and land (kinds 2 and 3 there) | LINZ: Great Mercury Island Bathymetric LiDAR 2.5m Depth Model (2013) | CC BY 4.0 |
| The Aldermen's heights | LINZ: New Zealand LiDAR 1m DEM | CC BY 4.0 |
| Mayor Island's heights and bush | LINZ: its laser (LiDAR) survey's 1 m ground and surface models | CC BY 4.0 |
| The rest of the land | LINZ: the New Zealand Contour-Interpolated 8 m DEM | CC BY 4.0 |
| Names, rocks, tracks, coastline, lakes, islets | LINZ: Topo50 map data and the New Zealand Gazetteer | CC BY 4.0 |
| The marine reserve | Department of Conservation Te Papa Atawhai | CC BY 4.0 |
| The tide | Worked out from LINZ's tide table for Tauranga, 2027 | CC BY 4.0 |
| The positions of a few reefs and dive sites | Wikivoyage: Mayor Island | CC BY-SA 4.0 |
| The Aldermen's reefs and dive spots | Names, places and a few depths read by hand off a hand-drawn dive sites map; Stingray Rock's depth from dive guides | Facts only: the map itself isn't here |

Sourced from the LINZ Data Service and licensed by Toitū Te Whenua Land Information New Zealand for re-use under the
Creative Commons Attribution 4.0 International licence. Crown Copyright: Department of Conservation Te Papa Atawhai.

**NIWA's grids are under NIWA's own terms, not CC BY.** Content, datasets and imagery provided by NIWA. NIWA marks both
grids "not to be used for navigation". Its catalogue says of the Hauraki Gulf grid that, if distributed, it must be under
the NIWA Open Data Licence BY-NN-NC-SA 1.0: credit NIWA, no commercial use, and pass it on under the same licence. Where
the Bay of Plenty grid is served no licence is stated beyond the navigation warning; it is treated the same here. So the
cells of kind 6 in the squares, and the rough land outside LINZ's 8 m sheets, are for your own use and not for sale, and
whoever passes this map on passes those terms on with it. Everything else in the map stays CC BY 4.0 (the dive sites'
positions CC BY-SA 4.0).

Changed from the originals: put on one grid and one datum (NZVD2016 heights and chart datum, 1.26 m apart here), joined
into one surface and packed in squares. In a strip along the shore, 0.48 km², nobody has measured: the surface there is
a guess between the ship's depths and the land, marked as one. Neither LINZ, DOC nor NIWA endorses this map.

NIWA's Bay of Plenty grid counts from mean sea level and is lifted 1.14 m to chart datum here (where Mayor Island's 2012
sonar and the grid both lie flat and deep, the grid is 1.1 m lower); the Hauraki Gulf grid's depths are taken as they are
(off Coromandel Harbour it lies within 2 cm of the 2020 sonar on the median). Both are put on the map's 32 m lattice,
joined over a kilometre where they overlap, and bent to meet the surveys within 2 km of them. In the finer squares the
estimate is that same surface run in smoothly, never a finer measurement. The 2008 survey is averaged to 32 m. The
Aldermen's laser heights are lifted 1.2 m to chart datum, and the flat sheet the laser file has for the sea is left out.

The 2020 and 2024 surveys' depths are as LINZ gives them, to the centimetre; 0.84 km² of small holes and notches in them are closed
from their edges and marked, and 0.65 km² between them and a shore is a guess, marked as one. The rough land is the 8 m model lifted 1.2 m to chart datum, never under high water.

Only Tūhua Reef, Two Fathom Reef and Len's Reef are published names among the pinnacles. Round Mayor Island the others are called after the
nearest named place; the other 291 tops of the 2020 and 2024 surveys have no names here, only their depths. The highest top
of each piece of the 2020 survey was missing before 25 December 2026: a top was put on the list where the ground joins it to a
higher one, and nothing is higher than those. They are Len's Reef (9.3 m), one of 17.4 m among the Aldermen and one of
27.4 m, 6.6 km east of Slipper Island.

**The Aldermen's reefs and dive spots** (45 names) come from a hand-drawn dive sites map, "not to scale", laid over LINZ's
outlines of the islands and rocks by 18 places that are on both. Left out of the sum one at a time, those 18 come within 20 m
of where they are half the time, and 59 m at worst. Close round the islands only a name marks the spot on the dive map, so
those are rougher. Four are put on LINZ's own rock (Pretty Point, The Sieve, Crucifix, The Seahorse), and two are second names
of places LINZ has (Piglet is Little Hump, Mooring Bay is Severn Cove). No ship has surveyed any of these spots but Len's Reef:
a depth that says "dive map" is that map's, and the squares' own depths under it are NIWA's estimate, which can be far from it
(Rogers Reef: 18 m on the dive map, 3 m in the estimate).
