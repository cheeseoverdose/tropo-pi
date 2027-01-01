# Tropo Pi's 3D sea floor: the map

This branch holds only a map, no program. The 3D sea floor on Tropo Pi (`pi/sea3d/` on the main branch, `/3d` on the Pi)
draws it. It is 323 MB, too much to come with every update of the Pi, so the Pi fetches it from here once
(`pi/sea3d_store.py`) and checks every file against the list that came with its update (`pi/maps/sea3d.json`: this
branch's commit, and each file's length and SHA-256).

`ground/` is beside it since 1 January 2027: the ground by laser, and the buildings and trees on it, for places on land, finer than anything in the map. Only
[Tropo Tab](https://github.com/cheeseoverdose/tropo-tab), the tablet, draws it so far, and fetches it by a list of its own; the Pi's map is as it was.

Not for navigation.

## coromandel-to-tauranga

One map of the North Island, a square of 1,048 km. What there is to see in it lies from the Hauraki Gulf to White Island and
Cape Runaway and some 200 km out from the Coromandel coast; the rest of the island is a plain map round that, to stand in until
there is better. (The folder keeps the name it had when the map ended at Tauranga.) Ships and aircraft have surveyed these parts
of it; round them the land is a rough shape, and the sea between them is an estimate, marked as one:

- **Mayor Island (Tūhua)**: the island by laser at 1 m and the sea floor round it by ship's sonar at 2 m (the map this
  branch began with, every number in it unchanged).
- **The Aldermen and the sea between them and the coast**: LINZ's Coromandel survey of 2020 (HS71), a depth every 2 m,
  in three pieces: a wedge between the coast and the islands, a block east of them, and a small square among them.
- **Off Coromandel Harbour**: the fourth piece of the same survey, on the other side of the peninsula.
- **The islands' land by laser, 2021**: LINZ's 1 m heights, flown from January to March 2021, here every 2 m: Great Mercury,
  Red Mercury, Stanley, Double, Korapuki, Atiu (Middle) and Green Islands, Cuvier, Castle, Slipper and Shoe Islands, the
  Aldermen, and a strip of the coast between Opoutere and Pauanui. Good to about 0.2 m up and down and 1 m sideways.
- **The coast from Tairua to Whangamatā, and the sea west of Slipper Island, by laser, 2025**: LINZ's 3D Coastal Mapping survey
  (Tairua to Whangamatā, flown from February 2025 to February 2026), 141 km² of sea floor, beach and
  harbour, down to 36 m and to within 770 m of Slipper Island: a height every 2 m, and on rough ground, where LINZ's 1 m heights show
  more than that, every 1 m (91 squares of level 0). A rock's top is kept as high as the 1 m heights have it. Kind 2 in the squares; its small
  holes, 0.9 km² in all, are closed from their edges (kind 4). Lifted 1.2 m to chart datum, as the islands' land is: on low land the two agree within 2 cm.
- **Round Slipper Island and the Aldermen, down to about 23 m, from satellite and aerial photos**: where no ship or laser has been, 13 km²,
  kind 10. How that was done, and how good it is, is told under *Depths from photos*, below.
- **The islands themselves**: LINZ's land laser (Waikato 2021, 1 m), flown at low tide, so the stacks and what dries are in it (kinds 3 and 2,
  every 2 m). Small rocks standing on their own, which it had smoothed away, are drawn from the aerial photos: their outlines are real, their
  heights a guess (kind 7, or 5 where they don't stand above high water).
- **White Island (Whakaari), Motiti and Motunau (Plate Island) by laser, 2019 to 2022**: the same heights, from LINZ's Bay of
  Plenty survey. What covers White Island was traced from photos taken from the air, laid over those heights: kinds 12 (bare
  ash and rock), 13 (the crater's floor), 14 (pale sand and crusts) and 15 (the crater's lake), grass, and bush whose height is
  a guess. None of the photos is in the map.
- **The Bay of Plenty coast from Waihi Beach past Tauranga to Maketū**: LINZ's survey of 2024-25 (HS79), a depth every
  2 m, 2 to 63 m down.
- **Motiti, Schooner Rocks (Motuhaku) and Motunau**: the rest of LINZ's survey of 2012 (HS39, whose other part is Mayor
  Island's), a depth every 2 m, 89.5 km², down to 93 m: right round Motiti up to the rocks, Okaparu Reef and Brewis Shoal
  north-west of it, the reef on each side of Motunau, and a rock 9 km south-east of there. Astrolabe Reef is not in it.
- **The shipping lane**: LINZ's Shipping Lane 1 surveys (HS6 and HS15, October 1999 to September 2004), a depth every 20 m,
  2,379 km², 13 to 805 m down, from off Colville and the Mercury Islands down both sides of Mayor Island to Tauranga. Kind 254
  in the squares, in at 16 m and in the finer squares others have. Good to about 1.7 m up and down and 5 m sideways; kept to
  0.1 m, and to 0.2 m past 150 m down. Beside a finer survey it is bent over 200 m to meet it (0.15 m on average); its one-cell
  gaps are closed from their edges.
- **Great Mercury Island (Ahuahu), the sea floor on its north-east side**: LINZ's laser depth trial of May 2013, flown from a
  plane, a height every 2.5 m: out to about 1.5 km and 49 m down, with the shore that dries, Green Island and Atiu (Middle
  Island). It is put on the 2 m grid: a height where the model's own cell has one, run straight between the cells round it,
  and each top of the model's own kept as it is, so no rock comes out lower than the laser found it. Kind 2 in the squares;
  the gaps between the laser's spots are closed from their edges (kind 4). The land is the 2021 survey's, but for rocks that
  one had smoothed into the sea. Good to about 0.5 m up and down and 4 m sideways; LINZ's own review found a laser can miss
  the very top of a rock.
- **North-east of the Mercury Islands**: LINZ's Auckland Explosives Dumping Ground survey of 2008, a depth every 5 m, 60
  to 1413 m down, with the strip the ship sounded on her way out past Cuvier Island. It is in at 32 m only (the finer
  squares count no deeper than 600 m).
- **The sea between them: an estimate.** NIWA's Bay of Plenty grid (a height every 25 m) and Hauraki Gulf grid (every
  20 m), 31,379 km² together, made from older soundings and run in between them. It is kind 6 in the squares, the page draws
  its depth lines paler and fewer, and a depth's card says it is an estimate. Within 2 km of a survey it is bent to meet the
  survey at its edge. Where the surveys of 2012, 2020 and 2024 went, the Bay of Plenty grid had been within 1.8 m of them
  half the time and within 6.5 m nine times in ten; at worst 59 m out: it misses rocks and pinnacles between soundings.
  Between Slipper Island, the Aldermen and the coast it is moved to meet the laser of 2025 and the photos' depths as well, and
  shoals it had where the photos show no bottom have been taken out.
  Close in round White Island it ran land and sea together, up to 200 m out; there it slopes from the shore to where the grid
  is 10 m deep.
- **Further out, where neither grid reaches** (north-east of the Mercury Islands, east of Great Barrier): what research ships'
  sonar has seen on its way through, from GMRT, a depth every 60 to 120 m, 6575 km², down to 3365 m (kind 10); between the
  ships' tracks the world's ocean grid (GEBCO, a depth every 450 m), 13,642 km², an estimate (kind 11); and north of 35°54′ S,
  where that wasn't in the files, no more than a smooth guess between the tracks, 12,493 km², at most 53 km from one (kind 11
  too: a box in `about.json` says so).
- **Islands none of that has**: the Mokohinau Islands, some of the Poor Knights and small ones, 148 in all, by the topo map's
  outlines, as high as the topo map says or a guess (kind 7).
- **The rest of the North Island, and the top of the South Island: a plain map.** The coast is LINZ's 1:50,000 one, within 40 m as
  a line (`shore.json`); the colours change on a 128 m grid, within 19 m of it half the time and 60 m nine times in ten. Lakes of
  1 km² and more. The land's shape is from LINZ's 8 m height model, a height every 160 m, in steps of 5 m (kind 9); in the far
  north, where that isn't in the file it was taken from, only a shape from the spot heights of LINZ's maps, and flat in the South
  Island (kind 251: the page tells no height there). The sea has one colour and no depths (kind 252: the page says where a place
  is and no more). Nothing that was surveyed changed for it: only cells that had nothing were filled.

| File | What it is |
|---|---|
| `t/<level>_<column>_<row>.png` | The surface, in squares of 512 x 512 cells. Level 0 has cells of 1 m (Mayor Island and its shore, and the rough ground of 2025's laser), level 1 of 2 m (the sonar, as the ships measured it, and the lasers' sea floor), then 4, 8 and 16 m; level 5, of 32 m, is there wherever something is known finer than every 60 m or so, and the six coarser ones (64 to 2048 m) have everything. Columns and rows count from where the map's corner was before it grew to the west and the south, so they can be under nought: `t/7_-5_-3.png` |
| `tiles.json` | Each square: level, column, row (as in its name), its lowest and highest, in metres; and a 1 where all of it is the plain map's |
| `about.json` | What the map is called; `world`: its south-west corner, its side, how many levels, the middle that positions on the page are counted from, each level's step and offset, its highest ground, how far in from its corner the squares' names count from (`from`), how far the view's middle may go (`ring`: a middle, how far to the east and west, 1, and how far to the north and south) and how far off it may be looked at from (`far`); `places`: where to go to (name, second name, east, north, how far off, facing, tilt, and for one to be seen whole how wide and how tall it is); `surveys`: which survey's depths lie where (west, south, east, north, what to say of them) |
| `names.json` | Names, rocks, heights: name, second name (or a few words on it, as a dive map's depth), east, north, kind, how important, and for a name of the rough map how far off it still shows |
| `pinnacles.json` | Tops that stand 6 m or more over the ground round them: name (none for most of the Coromandel survey's), 1 if it is a published name, east, north, depth, how far it stands, how important |
| `spots.json` | Spot depths, each the shallowest of its patch, rounded down to 0.1 m: east, north, depth, 0 for the widest patches to 4 for the closest; in that order. By the shores of 2025's laser and of the satellite photos it is the top of a rock or a bank, or else the place farthest from the shore. One with a 1 after that is from satellite photos, and in whole metres |
| `reserve.json` | The corners of the Tūhua (Mayor Island) Marine Reserve |
| `shore.json`, `tracks.json` | The high-water line (each goes on from its last place to its first, but for those that start with a 0: they are open) and Mayor Island's walking tracks |
| `tides.json` | Tauranga's tide as 35 waves, and its mean level: `pi/sea3d/geo.js` says how they go together |
| `sources.json` | Where the depths come from, in words for the page |

Positions are metres in UTM zone 60 south (WGS 84, EPSG:32760). Heights are metres above chart datum, about the lowest
tide: depths are below 0. Column 0, row 0 of levels 0 to 10 starts at 278528 E, 5767168 N; the map's own corner, where level 11's one
square starts, is 524,288 m west and south of that: 245760 W, 5242880 N. Mayor Island's own map was the
square from 425984 E, 5865472 N, 16,384 m a side: column 9, row 6 of level 5.

A square's PNG is grey, 525 x 1575: three pictures of 525 x 525 under each other, the square with 6 cells of its
neighbours round it. The first two are the high and low bytes of what is left of each height after guessing it from the
three cells beside it (left + above - above left), 2n for n and 2n - 1 for -n. A height is then n x 0.01 - 299 m at
levels 0 to 2, n x 0.02 - 600 m at 3 and 4 and n x 0.1 - 4000.05 m at 5 to 11 (`about.json` has these as `world.step` and
`world.offset`: the coarse squares reach down to the 3400 m of the deep water in the north-east, and count from
half a step off the whole metre so that flat ground never lies exactly on a depth line), and 65535 is nothing measured. A square
of levels 0 to 4 whose lowest or highest (in `tiles.json`) is more than its level's numbers reach counts as level 5 does: four do,
two by White Island and two on a hill behind the Coromandel coast. The third
picture says what each cell is: 1 ship, 2 laser over water, 3 land, 4 a gap closed from its edges, 5 a guess, 6 an
estimate from a coarse grid (NIWA's), 7 an islet with no height, 8 lake, 9 land as a rough shape, and from 16 up land with bush on it, a fifth
of a metre a step; 10 is ships' sonar as GMRT has it, or (by Slipper Island and the Aldermen) a depth from satellite photos, 11 the world's ocean grid or a guess between ships' tracks; 251 is land whose height isn't
known and 252 sea whose depth isn't: what they have for one is for the picture alone. `pi/sea3d/reader.js` reads them.

What isn't in it: the high protection areas of 2025 round the
Aldermen and Slipper Island (only Mayor Island's marine reserve is drawn), and a tide table of its own for the
Coromandel coast (the tide is Tauranga's everywhere, which is wrong off Coromandel Harbour by an hour and more; where the sea is
the plain map's the page says nothing of the tide).

## ground

LINZ's LiDAR as more squares of the map, down to 1 m: heights of the ground itself, and in files beside them how high what stands on it is. The tablet puts them into the map as it shows it,
in the place of the map's own where both have one, and lays the aerial photos that are on the tablet over them. No photo is in here.

- **Hamilton, from Ngāruawāhia to Tamahere and the airport**: all of Hamilton City Council's survey of 22 to 29 November 2025, 428.4 km², a height every 1 m, good to
  about 0.2 m up and down and 1 m sideways. 2,365 squares: levels 0 to 4, and those of levels 5 to 8 that it lies in, made over with it. (Until noon on 1 January
  2027 it was the 124 km² from Te Rapa to Rototuna.) Its buildings and trees, on 98 km² of that: 2,355 squares of levels 0 to 4, 114 MB.

| File | What it is |
|---|---|
| `<column>_<row>.sq` | All squares of levels 0 to 3 that lie in this one of level 3 (4 km). `TROPOSQ1`, how many squares (u32), then for each its level, column, row and a 0 (i16 each), its lowest and highest (f32), where in the file it starts and how long it is (u32); then the squares, each a PNG like the ones in `t/`. Little endian |
| `top.sq` | The same, of levels 4 to 8 |
| `<column>_<row>.up`, `top.up` | What stands on the ground of the same squares, of levels 0 to 4, where there is anything: `TROPOUP1` and the same list (its highest is how tall the tallest is), then for each square its 525 rows of 525 cells as they would be in a PNG (the filter's number, then a byte to a cell; zlib) |
| `<column>_<row>.is`, `top.is` | What that is, of the same squares and laid out in the same way: `TROPOIS1`. A byte to a cell: 0 a tree, 1 a building, and from 2 on a roof that a tree hangs over: how high that roof is, as a byte of `.up` says it. What is neither, a car, a fence, a bridge, is a 1 |
| `ground.json` | `areas`: what each is called, where it is looked at from (`place`: east, north, how far off, facing, tilt, height), what is said of its heights, whose they are, its names, its box, and the colours of its heights; `over`: the SHA-256 of each of the map's own squares that one here was made from |

Its cells are kind 253, ground, and 255, water. Heights are kept to 2 cm. A byte of what stands on it, *b*, is *b* x 5 cm up to 120, 6 m and (*b* - 120) x 12.5 cm up to 200, and 16 m and
(*b* - 200) x 1 m beyond.

Changed from the original: put on the map's own whole metres (LINZ's files are on NZTM2000, two degrees round from UTM 60 south here; each height is read off them by a
cubic spline), lifted 1.1 m from NZVD2016 to the map's chart datum, and evened for the coarser squares. Where the water is was found from LINZ's outlines of rivers and lakes (Topo50) and the heights themselves:
what is as low as the middle of the water, inside an outline or up to 40 m beside it. Beyond the edge, over 400 m, the map's rough land is bent to meet it. What
stands on it is LINZ's surface model of the same flights less that ground: what is under 40 cm is left out, and what is smaller than 6 m², the wires with it; where the surface is rough all over, as a tree's
is, it is kept to 0.25 m. The program that does it is Tropo Tab's `tools/ground/make.py`.

Which of it is a building and which a tree is from the laser's own points, which say what each of them lay on. The newest there are of Hamilton are two years older than the heights (10 November 2023, 24 to a square
metre: Hamilton, Waikato, New Zealand 2023, flown by Woolpert NZ Ltd for Hamilton City Council, distributed by [OpenTopography](https://opentopography.org) and Toitū Te Whenua Land Information New Zealand,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). What was built since is told by its even roof. The programs are Tropo Tab's `tools/ground/points.py` and `tools/ground/finer.py`.

## closer

Hamilton's ground, and what stands on it, every half metre: a level before the map's first, -1, whose squares are 256 m wide. It is the town as Stats NZ draws it (urban areas 2026, CC BY 4.0), 128 km²: 1,956 squares in
packs like those of `ground/`, `.sq`, `.up` and `.is`, one for each square of level 3. Only Tropo Tab fetches it, when it is asked to (**GPS > Hamilton close up**), with the town's aerial photos, which are in
[a release](https://github.com/cheeseoverdose/tropo-tab/releases/tag/hamilton-photos) of that repository.

It is made from the same points and the same heights as `ground/`, and under the same licences. The ground is as high as the heights of November 2025 have it, and what the points of 2023 have that is finer than a metre, a
kerb's edge, a drain, is added to that where the two agree. Buildings and trees are as the points have them where the same still stands there; what has been built, pulled down or has grown since is from the heights.

## Depths from photos

Clear shallow water shows how deep it is by its colour: red light goes in the first metres, green and blue go further. For the sea
round Slipper Island and the Aldermen, which nobody has surveyed, the depths were worked out from that (31 December 2026):

- **The photos**: Sentinel-2's, 10 m a dot, 2017 to 2026. Of 927 usable days the 146 clearest were laid over each other. In each the
  sun's glitter was taken off by the near infrared, and so was what deep water sends back; the rest was averaged, each day by how
  clearly it shows the bottom.
- **What they were learnt from**: a small neural network was shown the colours where LINZ's laser of 2025 has the depth, and by
  the Mercury Islands where the laser of 2013 has it. The water by the Aldermen is clearer than by the coast: how much, was found from
  NASA's laser satellite, ICESat-2, which passes over them eight times a year.
- **How good they are.** Beside Slipper Island 14 km² of LINZ's laser was hidden and the depths there worked out without it: from 5 to
  20 m down, two in three came within 0.6 m of the laser and nine in ten within 1.1 m (NIWA's grid: 3.4 and 4.9 m); down to 25 m, nine in ten within 1.4 m. Between the laser and the island NASA's
  laser has 113 readings on 5 days, none of them used: nine in ten within 0.8 m (one, 14 m off, is taken for a false one). By the Aldermen, on passes left out of the learning, two in
  three come within 1.1 m and nine in ten within 2.3 m. On rough reef deeper than 14 m they are worse, by 3 m and more.
- **Where they lie**: the satellite's picture lay 2 m too far east and 4.3 m too far north, going by the patterns of the sea floor in LINZ's
  laser and aerial photos, and was moved by that.
- **Finer than the satellite's 10 m dots: LINZ's aerial photos.** Five surveys, 2012 to 2026, 20 to 50 cm a dot, evened to 2 m. The red, which
  sees only the surface, was taken off the blue and the green, and each survey was measured in its own contrast and weighed by how well it agrees with the
  others: waves and glitter differ from one to the next, the bottom does not. How that goes with relief of 3 to 40 m across was learnt from
  LINZ's laser. Learnt by the coast and tried at Slipper Island, where it hadn't been, it took off about a quarter of the satellite's error in reefs
  12 to 40 m across down to 10 m deep (0.68 > 0.53 m from 4 to 7 m), a tenth down to 14 m, and nothing deeper. It fades out from 17 to 22 m. Relief of 3 to 12 m across it
  has only in part: its likeness to the laser's is 0.5 down to 10 m, 0.3 to 14 m.
- **Close under the shores**, where a satellite dot always holds some land, the aerial photos' own colours say how deep it is, learnt against the satellite's depths 14
  to 250 m off the same shore. Tried against LINZ's laser on the rocky coast by Pauanui: two in three within 0.8 to 1.1 m, nine in ten within 1.4 to 1.8 m.
- **What they can't see**: a rock narrower than a dot or two comes out too deep. Len's Reef, 9.3 m at its top, looks like 18 m. So
  rocks near the surface were looked for in another way: foam and bare rock are bright in the near infrared, and water is black. What
  is bright below a certain tide and dark above it dries at that tide; what is bright on some low-tide days only is a rock close
  under the surface, whose height is a guess (kind 5). McGregor's Reef is one of those: in two of the aerial surveys its rock shows brown at the surface, and there is a second head 23 m south-west of it.
- Four rocks of the dive map that the photos don't show, or hardly, are put in as one narrow peak each, as deep as it or the dive guides say
  (kind 5): Jim's Pin 12 m, Stingray Rock 8 m, Nudibranch Reef 18 m, Ironsides 24 m.
- **What was evened out**: only the photos' own grain, on flat ground.
- Past 23 m or so the photos see nothing, and it is NIWA's estimate again (kind 6).

## Where it comes from, and the licenses

| What | Source | License |
|---|---|---|
| Surveyed depths | Toitū Te Whenua Land Information New Zealand (LINZ): Bay of Plenty multibeam survey HS39, 2012, Coromandel multibeam survey HS71, 2020, and Bay of Plenty multibeam survey HS79, 2024-25, a depth every 2 m each; Auckland Explosives Dumping Ground multibeam survey, 2008, a depth every 5 m; Shipping Lane 1 multibeam surveys HS6 and HS15, 1999 to 2004, a depth every 20 m | CC BY 4.0 |
| The sea between the surveys (kind 6), and the land where the 8 m model has no sheet here (Auckland, Great Barrier, Whakatāne) | NIWA: the Bay of Plenty 25 m bathymetry model (Lamarche, G., Guntz, M., Mackay, K., Pallentin, A., and Mackay, E., 2018. Bay of Plenty. NIWA Miscellaneous Chart Series 109) and the Hauraki Gulf 20 m grid (the file `Hauraki_topobathy_DEM`) | **Not CC BY**: see below |
| The coast from Tairua to Whangamatā and west of Slipper Island (kind 2 there) | LINZ: Waikato - Tairua to Whangamatā Coastal LiDAR 2m DEM (2025-2026) | CC BY 4.0 |
| Round Slipper Island and the Aldermen (kind 10 there) | Worked out from Copernicus Sentinel-2 photos, level 2A, as cloud-optimised files from Element 84's open data on AWS. Contains modified Copernicus Sentinel data 2017 to 2026 | The Copernicus licence: free to use and pass on, with that line |
| The finer detail there, and the rocks standing out of the water | Waikato rural aerial photos: 0.5 m 2012-2013, 0.3 m 2016-2019 and 2021-2024 (Waikato Regional Aerial Photography Service), 0.3 m 2023-2024 (NIWA) and 0.2 m 2025-2026 (CoLAB; Slipper Island only), from LINZ's open data on AWS | CC BY 4.0 |
| The islands there | Waikato LiDAR 1m DEM (2021) (Waikato Regional Council), from LINZ's open data on AWS | CC BY 4.0 |
| … and checked against | NASA: ICESat-2's sea floor readings (ATL24), from OpenAltimetry | No restrictions |
| Great Mercury's sea floor and shore (kind 2 there) | LINZ: Great Mercury Island Bathymetric LiDAR 2.5m Depth Model (2013) | CC BY 4.0 |
| The islands' heights (the Mercury Islands, Cuvier, Slipper, Shoe, Castle, the Aldermen; White Island, Motiti, Motunau) and the strip of coast by Opoutere | LINZ: New Zealand LiDAR 1m DEM (its Waikato survey of 2021 and its Bay of Plenty survey of 2019 to 2022) | CC BY 4.0 |
| Ships' sonar further out (kind 10), and the ocean grid between the ships (kind 11) | GMRT, the Global Multi-Resolution Topography synthesis, version 4.5.1 (Ryan, W. B. F., et al., 2009. Global Multi-Resolution Topography synthesis. Geochemistry, Geophysics, Geosystems 10, Q03014); GEBCO's grid is in it | CC BY 4.0 |
| Hamilton's ground, buildings and trees (`ground/`) | LINZ Data Service: Waikato - Hamilton LiDAR 1m DEM (2025) and 1m DSM (2025). Sourced from the LINZ Data Service and licensed by Hamilton City Council for reuse under CC BY 4.0. Its waters' outlines and its names: LINZ, Topo50 and the New Zealand Gazetteer | CC BY 4.0 |
| Mayor Island's heights and bush | LINZ: its laser (LiDAR) survey's 1 m ground and surface models | CC BY 4.0 |
| The rest of the land | LINZ: the New Zealand Contour-Interpolated 8 m DEM | CC BY 4.0 |
| Names, rocks, tracks, coastline, lakes, islets | LINZ: Topo50 map data (NZ Coastlines and Islands Polygons, NZ Lake Polygons and spot heights, 1:50k, among it) and the New Zealand Gazetteer | CC BY 4.0 |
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
islands' laser heights are lifted 1.2 m to chart datum, and the flat sheet the laser files have for the sea is left out. GMRT's
depths are lifted 1.14 m like NIWA's; the ships' are bent over a kilometre, and GEBCO's over 8 km, to meet what they touch.

The 2020 and 2024 surveys' depths are as LINZ gives them, to the centimetre; 1.1 km² of small holes and notches in them, and beside the lasers' land, are
closed from their edges and marked, and 1.1 km² between them and a shore is a guess, marked as one. The rough land is the 8 m model lifted 1.2 m to chart datum, never under high water.

Only Tūhua Reef, Two Fathom Reef, Len's Reef, Tokoroa Shoal, Motunau Patch, Keel Rock and the wreck of the Taioma are published names among the pinnacles. Round Mayor Island the others are called after the
nearest named place; the other 291 tops of the 2020 and 2024 surveys have no names here, only their depths. The highest top
of each piece of the 2020 survey was missing before 25 December 2026: a top was put on the list where the ground joins it to a
higher one, and nothing is higher than those. They are Len's Reef (9.3 m), one of 17.4 m among the Aldermen and one of
27.4 m, 6.6 km east of Slipper Island.

**The Aldermen's reefs and dive spots** (45 names) come from a hand-drawn dive sites map, "not to scale", laid over LINZ's
outlines of the islands and rocks by 18 places that are on both. Left out of the sum one at a time, those 18 come within 20 m
of where they are half the time, and 59 m at worst. Close round the islands only a name marks the spot on the dive map, so
those are rougher. Four are put on LINZ's own rock (Pretty Point, The Sieve, Crucifix, The Seahorse), and two are second names
of places LINZ has (Piglet is Little Hump, Mooring Bay is Severn Cove). No ship has surveyed any of these spots but Len's Reef:
a depth that says "dive map" is that map's.

On 31 December 2026 ten of them were moved to where photos show the rock itself. Eight show in LINZ's aerial photos, good to about 3 m: McGregor's
Reef (40 m to the west), Dromedary (95 m to the west), Nell's Rock (44 m to the south), Cogs Rock (47 m), Sternleg Rock (35 m), Breaker Rocks (17 m), Mado Rock
(4 m) and Camel (1 m). Two show only in the satellite's: Rogers Reef (45 m) and Stingray Rock (9 m). Jim's Pin, Nudibranch Reef, Ironsides and Gray's
Pin don't show in either and are where the dive map has them.

Round Motiti, names people use there are put on the 2012 survey's own tops that fit what is said of them. Tokoroa Shoal (4.2 m) is the round
reef about 1 km across west of Motunau (Plate Island), and Motunau Patch, or Muatai (9.7 m), the one south of it: both from the Bay of Plenty
Regional Council's report on Motiti's reefs (document A3549809), whose sizes and least depths they match, and from the Mount Maunganui
Underwater Club's dive sites. Keel Rock (0.7 m) is the one north of Schooner Rocks that breaks in a heavy swell. The club calls Matatapu Rocks
Black Rocks.

Four wrecks: the tug Taioma, sunk for divers in March 2000, is in the 2012 survey itself, 33 m by 8 m on a flat floor 26 m down off Motiti's
south end, its top at 17.8 m. The Rena (2011) is at the position of Astrolabe Reef in the plan for visiting its wreck, 37°32.439′S
176°25.692′E; its parts lie on the reef and down its south and east sides. HMS Buffalo (1840) is at 36°49.588′S 175°42.297′E, as the cairn on
Buffalo Beach has it. The Manaia (1926) is only about where it was lost. No survey in this map covers those three.
