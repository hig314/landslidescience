# Kodiak 2009: re-classifying the point cloud

Hig, 2026-12-21: get the detail the points hold (the delivered DTM is 2 m), and in
doing so match or better the vendor on keeping structures out of the ground.
Tool: `reclass.py` (its docstring lists the stages). Work directory:
`/Volumes/Nunatak/lidar_build/kodiak_2009/reclass/`. Source: `points/kodiak_2009/r0`
(`lidar_src/kodiak_2009/points/`), 136 M returns, vendor classes 1, 2, 7, 9 only:
**there is no building class**, so the vendor's whole effort on structures is that
roofs are not class 2.

## Where the structures question stood before this

- KBay 2023 reclass: solved by leaning on the vendor's classes 6 and 17
  (`kbay_reclass/README.md`, v2). Not available here or for Kenai 2008.
- Kenai 2008 r1 (same contractor, a year earlier): progressive TIN densification
  chosen for crests; structures were never marked, and a structures class was put
  on hold on 2026-11-14.

## State (2026-12-21, first pass; nothing published)

Reference for roofs: 1,798 OpenStreetMap building outlines (`lidar_src/kodiak_2009/osm/`),
of which 951 hold a building standing in 2009 by the lidar's own first returns.
"Roof returns as ground" counts ground more than 1.5 m over the ground beside the
outline; on sloping lots it counts real ground too, which is the vendor's 6,450.

| classification | ground returns | 1 m cells with ground | roof returns as ground |
|---|---|---|---|
| vendor | 40.8 M | 28.5 M | 6,450 |
| PTD, Kenai settings (`s10`) | 65.7 M | 33.4 M | 338,131 |
| PTD seed 30 / 50 m (`s30`, `s50`) | 65.4 / 65.3 M | 33.3 / 33.2 M | 141,595 / 57,692 |
| PTD + outlier detection + structures (`s10o+b`) | 64.8 M | 32.9 M | 12,774 |

- A larger seed cell does not cure roofs (seed 50 m still leaves 57,692) and is
  three times slower. The structure stage does.
- **Structures stage** (`structures_one`): base = the vendor's ground at 1 m; a roof
  is a patch of the last-return surface over the base that is planar (5x5 median
  test), drops at 60 % of its outline (heights relative to the base, so a hillside
  is not a drop; this is what spares a crest the vendor cut off) and has under 30 %
  multi-return pulses (canopy: median 48 %, roofs 7 %). Those returns become class 6.
  A second rule takes ground off patches that stand over the base and end in a drop
  to the ground beside them.
- Of the 12,774 left, the largest lots were checked: the vendor has ground there too
  and ours lies within about 0.3 m of the vendor's surface, so it is the measure,
  not roofs.
- **Class 6 is not good enough to publish as a building class**: 5,339 patches,
  87 % of roof returns on the 951 known buildings, 750 found, 107 missed (mostly
  houses under trees); precision off the OSM outlines is unmeasured.
- **It depends on the vendor's ground** as the base: a roof the vendor called
  ground stays ground.
- Outlier detection must stay on for this cloud (`classify_one`).
- **Gridding** (`grid_one`): 1 m TIN, empty over water, beyond 30 m of ground and
  under facets longer than 150 m (the hull bridged a notch in the outline 85 m
  under the nearby points before that rule). Against the delivered DTM at 2 m:
  median +0.011 m, NMAD 0.066 m; 1.13 % of cells more than 1 m higher, 0.16 % more
  than 1 m lower. 45.4 km2 against the delivered 53.6 (the rest is water it fills).
- Dev viewer (`/lidar/?catalog=dev`): `kodiak_2009_reclass_s10ob`.

## Open

1. **Docks, piers and harbour floats are ground** in ours (3 to 5 m over the vendor's
   surface around the harbour, the largest "ours higher" patches: 532699 6404018,
   535791 6405307). The vendor left them out. Needs a rule (a deck over water).
2. No test of the extra ground itself: 60 % more ground returns than the vendor, and
   no second survey here to say how much is low vegetation. Hig's eye in the viewer,
   or a hand-scored patch as at Woodard.
3. Bridges (26 OSM ways) not looked at.
4. If it is published: a new points revision r1 (classes 1, 2, 6, 7, 9; the vendor's
   class kept in UserData) and a new survey id for the 1 m DTM, gridded from r1.

## Second pass, 2026-12-21 (after Hig's review of s10ob on dev)

Hig saw two faults in `kodiak_2009_reclass_s10ob`: TIN facets across water, and
brush or objects gridded as ground (example 57.75973, -152.50990).

- **Water.** The first grid left a cell empty only if it held a vendor water
  return and no ground was beside it. Smooth water returns nothing, and anything
  under 60 m wide was within `REACH` of both banks. `grid` now leaves a cell
  empty where it is more than 3 m from ground and the returns in a 15 m window
  are mostly water, or no return of any class lies within 3 m; gaps under 100 m2
  are spanned. The TIN spans only under canopy and buildings. 0.906 km2 of the
  first surface became empty (83 % of it in patches over 1000 m2; 59 % where the
  delivered DTM is under 3 m). Not checked: how much of the rest is land with no
  returns.
- **`clean` stage** (`s10o+b` -> `s10o+b+c`). Brush: an added ground return within
  5 m of a vendor ground return that stands over the vendor's ground surface by
  more than 0.4 m + (steepest slope within 5 m) x (distance + 1 m) goes back to
  class 1: 147,406 returns. At Hig's site, added returns over 1 m above the
  delivered DTM went from 87 to 1. Water: an added return among mostly-water
  returns, within 0.5 m of the local water level, goes to class 9: 52,873.
  Not checked: that a crest the vendor cut still passes the brush rule.
- Dev layers: `kodiak_2009_reclass_s10obc` (with the banded difference overlay
  from `diff_layer.py`), and `kodiak_2009` (the delivered DTM) for the viewer's
  Difference control. Against the delivered DTM: 90.4 % within 0.25 m; over 1 m
  higher 0.65 % (was 1.1 %).

## Third pass, 2026-12-22: docks, boats, water surface (`s10o+b+d`)

Hig: boats at docks (57.77884, -152.41258) and the docks themselves are ground
in s10obc; worth fixing only if nothing else is degraded. Kachemak Bay had no
dock rule to borrow: `kbay_reclass/model/water.py` removes floating strays and
leaves "boats, docks, rafts" by design.

`clean` gained the over-water rules (`KODIAK_CLEAN_SUFFIX=+d reclass.py clean s10o+b`;
`+c` is the second pass, kept for comparison). A ground return goes when it has
no vendor ground return within 8 m, water returns within 20 m, is under 6 m
above their level, and stands under open sky (multi-return share of the 15 m
window under `MULTI_MAX`). Under 0.3 m above the level it becomes water (68,101
returns beyond the second pass's 52,873: e.g. a lake at 537237, 6408058 that was
half "ground" at +-0.03 m); above, an object (internal code 64, class 1 in a
published revision; 71,660 returns), whose cells are gaps in the grid like water.

- All 34 object patches over 150 m2 (3.1 ha) lie where the delivered DTM is at
  sea level and ours stood 0.3 to 4 m over it: town harbours, Womens Bay piers.
- Against s10obc: 0.163 km2 more is empty; 0.030 km2 changed by over 0.1 m. Four
  open-sea edge units (99 % water returns, no vendor ground) lost their few
  hundred returns and have no tile.
- Not ruled out: an open low rock or spit beside water that the vendor left
  unclassified is removed too. The 34 patches were judged by numbers, not by eye.
- Dev layer `kodiak_2009_reclass_s10obd` (+ banded overlay). Against the
  delivered DTM: 90.6 % within 0.25 m, over 1 m higher 0.58 %.

## Fourth pass, 2026-12-22: `s10o+b+e`

Hig's leftovers in s10obd, and what each turned out to be:

- 57.78027 -152.41081: 8 returns failed the open-sky test (rigging: multi-return
  share 0.3 to 0.4) with vendor ground 60 m away. The sky test is now not asked
  beyond `OVER_OPEN` = 25 m from vendor ground.
- 57.77682 -152.41282 and 57.78653 -152.41110: no vendor water return within 20 m
  (packed boats), so no water level. The rule now repeats (`OVER_ROUNDS` = 4),
  each round taking its level from the water found so far.
- 57.78641 -152.40872, beside the raised dock: NOT fixed. The vendor has ground
  on that dock (183 returns in a 30 m box; delivered DTM to 5.75 m), so our
  returns are within 8 m of vendor ground and the rule cannot act.
- The high bridge at 57.78809 -152.39661: the deck is out (class 6 by the
  structures stage), but the benches each side are VENDOR ground (delivered DTM
  to 16.8 m there). Abutment fill or pier footings; not separable from the
  points alone. Left.
- The rock Hig wants kept (near 57.77543 -152.42157; the nearest ground is 40 to
  80 m from that point, 1,174 vendor ground returns to 6.4 m) is vendor ground,
  which none of the over-water rules can touch.

Totals: 147,406 brush, 122,313 to water, 76,193 objects. Dev: `kodiak_2009_reclass_s10obe`.

### Imagery as a guide to man-made and transient things (quick look, 2026-12-22)

Hig's idea: boats come and go between images, docks and ground do not. A light
look only; files in `$W/imagery_look/` (`wb.py`, `sheet_z17.png`).

- Esri World Imagery "Wayback" serves every dated release of the basemap
  (config: `s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json`,
  200 releases 2014-02 to 2026-12; tile URL per release in `itemURL`). One z17
  tile over St Paul harbour differs in 10 releases; by eye about seven are
  separate acquisitions (2014, 2016, 2017, 2020, 2021 = 2022 = 2023 = 2024
  reprocessed, 2025, 2026). Release date is not acquisition date.
- What it shows: floats and piers are in the same place in every image; the
  boats differ in every one. So "bright in every image" = fixed structure,
  "water in at least one image" = not ground. The second is the useful rule for
  us: no image is from 2009, so the boats the lidar saw are in none of them,
  but the water they sat on shows as water whenever the slip is empty.
- What stands in the way: (1) the images are offset from one another by several
  metres (floats visibly shift between 2014, 2016 and 2025), so they need
  co-registering to the lidar first, e.g. on the float outlines; (2) telling
  water from shadow, dark roofs and wet tarmac in RGB; (3) the terms of use of
  the imagery for deriving a classification have not been read; Google's are
  stricter still; (4) it only helps where we already do well. The cases still
  wrong (a dock the vendor called ground, bridge abutments) are fixed structures
  that look the same in every image, so change between images says nothing
  about them; a per-image "this is a deck over water" judgement would be needed.
- Cheaper first step if this is picked up: OpenStreetMap `man_made=pier` and
  `bridge=*` ways (we already hold the buildings and 26 bridges in
  `lidar_src/kodiak_2009/osm/`), used as the buildings were, to score and to
  flag, before any imagery work.

## Fifth pass, 2026-12-22: `s10o+b+f` (low brush on gentle ground)

Hig's example, 57.75996 -152.51150 (UTM 529067.7, 6402091.1): bushes 0.2 to
0.5 m over the vendor's ground on nearly flat ground, under the 0.4 m
allowance (`VEG_TOL`) of the brush rule, so the fourth pass kept them.

How far the allowance can drop was read from a symmetry: relief the vendor
missed and noise put added returns both above and below the vendor surface;
brush only above. Added returns within 5 m of vendor ground, beyond
0.2 m + slope allowance, above / below:

| | gentle (steepest slope within 5 m < 15%) | steeper |
|---|---|---|
| `u_529000_6402000` | 1,818 / 176 | 2,202 / 1,329 |
| `u_535000_6405000` (town) | 2,888 / 180 | 2,403 / 1,967 |

So `VEG_TOL_FLAT = 0.2` applies under `VEG_FLAT = 0.15`, and 0.4 m stays
elsewhere. Clean: 239,021 returns off ground as brush (147,406 before).
Against the fourth pass: valid area the same (44.186 km2), 0.220 km2 lower by
more than 0.05 m, 0.074 km2 changed by more than 0.2 m. At the site (40 m
box) cells more than 0.25 m over the delivered DTM 566 -> 224; mean
|cell - 4 neighbours| 0.033 -> 0.027 m, against 0.005 m in the delivered DTM
(a 2 m product, so smoother by construction). Not fixed: bumps of 0.15 to
0.25 m remain, and nothing changes on ground steeper than 15%.

## Sixth pass, 2026-12-23: flight lines aligned (`a10o+b+f`, `align.py`)

Hig saw stripes in ours minus the delivered DTM. Two things, not one:

- Thin +-0.1 m bands along contours in the viewer's Difference control are the
  0.1 m height step of the terrain-RGB tiles (ours sits ~1 cm over the
  delivered DTM on flat ground). Not in the data.
- Broad straight bands along the flight direction are real. The vendor's
  ground comes from ONE line per place (no 2 m cell of vendor ground holds two
  lines; lines 14 and 50 have no vendor ground at all in an airport test box),
  so the delivered DTM never mixes lines. Ours takes every line, and the lines
  disagree.

A first check missed the second (per-line residuals of vendor ground against
the delivered DTM are zero by construction: that DTM was made from them).

The disagreement is not a rigid shift per line: every neighbouring pair of
parallel lines is offset about 0.15 m W, 0.45 m N whichever way each was
flown, and the crossing lines (29, 50) are within 0.1 to 0.2 m of all of them.
It is a displacement growing with scan angle (about 1.8 m per unit tan, 0.4 m
at the swath edge), the same in the aircraft's frame on every line, so most
likely a scan-angle scale error; with it a height bow of about 5 cm at the
edge. `align.py` fits, per line, s + m tan(angle) in east, north, up, and one
b tan^2 in height (model and method in its docstring; model in
`$W/align/model.json`). `reclass.fields` applies it when `$KODIAK_ALIGN` names
the file, so every stage reads aligned points; `classify` records the model
in its `params.json`.

Disagreement between overlapping lines, median |dz| over 2 m cells
(`align.py check`, measured on the points after applying the model):

| | before | after |
|---|---|---|
| flat (< 5%) | 0.037 | 0.025 |
| slopes 20-60% | 0.126 | 0.057 |

Without the b term the flat figure is 0.033, so the bow is supported.

Run: `KODIAK_ALIGN=$W/align/model.json`, then classify `a10o` (same PTD
arguments as `s10o`), structures, clean (`+f`), grid. 5,277 buildings;
243,466 returns off ground as brush, 123,097 to water, 74,535 objects over
water. Against `s10o+b+f`: valid area 44.181 km2 (44.186); mean
|cell - 4 neighbours| 0.051 m (0.056); within 0.25 m of the delivered DTM
90.74% (90.79%); whole-surface offset from the delivered DTM 0.00 m E,
-0.04 m N, +0.01 m up.

The difference against the delivered DTM still shows bands along the flight
direction, and must: that DTM is built from single unaligned lines, so the
bands are now its own line-to-line seams (up to ~0.4 m in position, ~5 cm in
height), not ours. The test of the alignment is the line-to-line agreement
above, not that picture.

Not done: no check against independent control (none found for 2009); the
model is constant along each line (per-unit pair fits vary by ~0.05 m, so
drift is small but not zero); residual pair offsets up to ~0.1 m remain.

## Seventh pass, 2026-12-23: low strays (`a10o+b+h`)

Hig: isolated pits from single bad points, e.g. 57.81932 -152.38655 and
57.81832 -152.39812, which the vendor's classes exclude.

- The first is a return 20 m under the ground (vendor class 1, last of two),
  taken as ground by PTD despite its outlier detection; a dozen more low
  returns from two lines lie around it, unclassified by us and by the vendor.
- The second is a pit in `s10o+b+f` only; the aligned run (`a10o+b+f`) did not
  have it.

`clean` gained the low-stray rule: an added ground return more than `LOW_T`
(1 m) under the 4th-lowest ground cell of the ring 2 to 6 m around it becomes
class 7. The ring leaves out the return's own 3 x 3 m (a small cluster cannot
vouch for itself); a slope, gully or cliff foot has lower ground in the ring
and passes; at least 12 ground cells must be in the ring (a first try with a
2 to 4 m ring and 20 cells did not fire under canopy, where ground is sparse).
Vendor ground is never touched: 111 vendor ground returns sit more than 1 m
under all ground 2 to 4 m away and stay.

1,023 returns to noise. Against `a10o+b+f`: 224 pits filled by more than
0.5 m (32 by more than 2 m; 106 of the 224 at shore level, under 4 m
elevation, not looked at one by one); 6,259 cells raised and 3,224 lowered by
more than 0.1 m (the lowered ones not explained; 0.003 km2); 393 cells newly
empty. First site: deepest cell against its 9 m median -7.8 -> -1.0 m.

The 1,023 counts returns in the 30 m margins twice; in the published tiles it
is 698 returns.

## Published 2026-12-24: `kodiak_2009_reclass` and point cloud r1

Hig, after review on dev: publish the DEM and the corrected point cloud with
its metadata. `a10o+b+h` is what was published.

- **DTM**: survey `kodiak_2009_reclass` in `datasets.json`, archive translated
  from `kodiak_2009_reclass_a10obh_1m.tif` (cell-for-cell identical, 44.18 km2
  valid), pyramids z8-16. The delivered `kodiak_2009` stays, retitled
  "(2 m, as delivered)". `points_survey` in its manifest entry gives it the
  *Point cloud* link of `kodiak_2009`.
- **Points**: `reclass.py export 'a10o+b+h'` (needs `$KODIAK_ALIGN`) writes
  revision r1 to `lidar_build/kodiak_2009/points_r1/`: 92 tiles of 1 km, cut by
  each point's r0 coordinates so every r0 point is in exactly one tile
  (136,151,754, the same count as r0); aligned coordinates; classes 1, 2, 6,
  7, 9 (the internal 64 becomes 1); the surveyor's class in the user-data byte
  (a constant 32 in r0); everything else byte-identical. Checked on one tile
  read back from the LAZ: coordinates within 0.005 m of the aligned ones,
  classes equal, other bytes equal.
- Surveyor class -> new class: 1>1 49,169,676; 1>2 26,705,977; 1>6 2,291,489;
  1>9 104,787; 1>7 698; 2>2 38,935,604; 2>1 1,831,866 (ground the classifier
  did not accept; no rule removes it); 9>9 17,111,653; 7>7 4.
- `points.json` r1 carries the account a reader sees; `alignment_model.json`
  and `parameters.json` (in `points_r1_meta/`) are uploaded beside the tiles
  through the registry's new `extras` field (`points_publish.py`).

