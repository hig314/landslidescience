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
