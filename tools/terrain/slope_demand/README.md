# Slope demand: required strength from the geometry of slopes

State as of 2026-12-28. **Exploratory, uncommitted, dev only.** Reframes the SCOOPS work (../scoops/README.md)
as a geometric property of hillslopes, so it can run worldwide. Read `methods/index.html` (open the file in a
browser) for the idea, the mathematics and the interactive figures; this file is the plan and the housekeeping.

**The standing hold applies: no comparison with landslide mapping** until Hig lifts it. Test patches were chosen
from terrain alone (`find_forms.py`), from the earlier envelope windows, or by name as known spires.

## What was found (2026-12-28)

- The size at which strength is lowest relative to driving stress exists because mean slope falls with scale while
  thickness grows. The demand is `c = gamma h sin(b - phi) / cos(phi)`, maximised over scale.
- Exact identity: the thickness-weighted mean gradient of any failure surface equals that of the ground above it.
  So the slope to use is a weighted mean over a footprint, and ground beyond the crest is included automatically.
- Slope-only estimate, no fitting to SCOOPS maps, against SCOOPS at phi 20, V >= 1.07e7 m3, 16 patches of 20 km:
  median ratio 1.02 to 1.16, r 0.91 to 0.97, patch maximum a median 1.04 of SCOOPS's.
  Holds at phi 15, 25, 30 (four patches) and against the fine-lattice search (three patches).
- One fixed scale of slope does much worse (median r about 0.5 to 0.6): the choice of scale is what matters.
- **Local curvature adds nothing overall** (r 0.94 with or without). It matters for isolated forms: slope alone is 13 to
  15 % low on cones and 12 to 18 % high inside bowls. The quadratic correction fixes bowls and overshoots cones.
- Spires and mesas show no separate bias in real terrain (flat tops 1.05 to 1.10, spires 1.04 to 1.05).
- **Cost.** Geometry: 7 s on one core for a 38 km square at 50 m, about 8 core-days for all land at that rate.
  SCOOPS (vlevels.py from 50 m): about 180 to 580 CPU s per 20 km block (the higher figures while sharing the
  machine), about 4 CPU-years for all land with nothing skipped. So at this volume floor
  SCOOPS itself is affordable for a large global sample, and for every steep mountain range if wanted.

### Second round, after Hig's comments (2026-12-28)

- **Friction:** the kPa depend strongly on phi (x1.8 at 15, x0.5 at 25), the pattern weakly (rank r 0.98, 0.96; `friction.py`).
  Hig wants the result not to hinge on phi and leans low. Low is also safer for gentle mountains.
- **Cones and bowls:** one gross number, across-slope curvature over the footprint x its radius, gain 0.20 convex and 0.48 hollow
  (`shape2.py`; fitted on ideal forms only): cones 0.91 -> 1.00, bowls 1.34 -> 1.02. Real patches barely move (r 0.937 -> 0.941).
- **Existing fixed-scale slopes** (steepest chord) as the input: r 0.86, 34 % high, spread doubled. Fine as axes, not as the input.
- **Ice bed:** surface minus IceBoost thickness works (`bed.py`; needs data/iceboost/derived/thickness).
- **Fjords:** the wall-slope rule is no better than one typical depth (`fjord.py`, Kachemak). Depth moves near-shore demand 6 to 14 % beside
  Lynn Canal (`fjord_deep.py`), 4 % in Kachemak. Use a regional typical depth and stop there.
- **Debauch Mountain** (64.5175, -159.8781, from TopoZone; Hig's message repeated the St. Elias coordinates): weakest patch, ratio 1.20, r 0.82,
  IoU 0.47; demand there is at most 101 kPa. Hig's St. Elias point is inside `spire_stelias`.

## The statewide run, results (2026-12-29)

- Finished in 76 minutes for the grids (877 blocks, none failed; 28 are open sea), then overlays, axes and landslide values (1,540 of 1,601 records
  have a value). 43% of land cells demand cohesion at 15 degrees; among those the median is 250 kPa, the 99th percentile 1,890 kPa, the highest 4,980 kPa.
- **SCOOPS audit**, twelve random 20 km squares (`tables/audit.json`): median ratio 1.07 to 1.13 (1.10 overall), r 0.91 to 0.98, 82 to 94% of cells
  within 30%, critical size off by 0.06 to 0.17 dex. Overlap of "needs cohesion" 0.62 and 0.69 in the two gentlest squares (under 15% of ground),
  0.93 or more in eight. So: a steady 10% overstatement (not corrected; no fudge factor), and the known weakness near zero demand.
- **Ice** (`tables/bed.json`, true placement): bed ratio 1.06 to 1.07, r 0.89 to 0.96; SCOOPS mean demand on the bed is 1.02, 1.10 and 1.66 times
  that on the ice surface (St. Elias spire, Fairweather, broad glaciers west of St. Elias).
- **Seams**: cell-to-cell jumps folded by position within the 50 km blocks show nothing at block edges (1.12 to 1.16 times the median line, against
  1.25 for the worst interior lines; the scatter comes from the 200 m and 400 m grids used for wide footprints).
- Not yet done: looking at the overlay rows and axes in a browser.

## The same at phi 20 (2026-12-29, Hig's request)

- `PHI=20 zsh run.sh start` (state.py reads `SD_PHI`, bake.py `SD_PREFIX`): grids in `slope_demand/phi20_v1`, overlays `sd20_demand`, `sd20_size`,
  axes of the same names, audit in `tables/audit_phi20.json`. Gains are the phi 20 ones from ideal landforms. Mean slope and kappa not baked for 20.
- 30% of land asks for cohesion (38% at 15, same 400 m averaging); median 200 kPa where it does, 99th percentile 1,420; median 0.48 of the phi 15 value;
  nowhere higher than at 15. Landslides with a value: 1,585 demand (the same at 15), 1,438 size (1,540 at 15).
- Audit on the same twelve squares: ratio 1.05 to 1.12 (median 1.09), r 0.90 to 0.96, overlap 0.81 to 1.00, 77 to 88% within 30%, size 0.09 to 0.18 dex.
- Editing state.py for this changed its fingerprint, so `phi15_v2/method.json` no longer matches; that run is complete and was not touched.

## Decided by Hig
All sizes over 1e7 m3. Demand is the headline, size second. Curvature not critical, but intermediates should be available in the analysis
panes. Ice bed and bathymetry rather than rock, without a side track. Testing within Alaska is enough if the terrain is varied.

## Terrain placement bug (found and fixed 2026-12-29)

`statewide.block_dem` (scoops/, scoops_dev/, scoops_frozen/) put all terrain 0.0293 deg of longitude, about 1.5 km, too far EAST: it took 30 E for a
z12 tile edge. Found because the sea mask did not fit the shore. Fixed in scoops/ and scoops_dev/ (`legacy=True` rereads old terrain; scoops_frozen/
left as it was). `state.py` now checks Denali's summit before every run.
- **Unaffected:** geometry against SCOOPS (both read the same terrain). The patches lie 1.5 km west of their stated coordinates.
- **Redone:** the fjord and ice tests, and the statewide run (v1 kept as `phi15_v1_MISPLACED`, never sampled at a landslide).
- **Still misplaced, not yet rebuilt:** the landform statistics (`lf_*` overlays, LIVE on production, and their analysis axes and landslide samples),
  `sp_creq_phi20_200m`, and every earlier Scoops map. Crests stand 21 to 50 m proud on the old placement and 1 to 2 m on the true one.

## The statewide run (v2, started 2026-12-29): start, pause, status

phi 15, 1.07e7 to 1e11 m3, 50 m grid, 877 blocks of 50 km. Output: Nunatak `terrain_build/slope_demand/phi15_v2/`. Log: `logs/slope_demand_phi15_v2.log`.

    zsh tools/terrain/slope_demand/run.sh status | pause | start

`pause` is safe at any moment (tested 2026-12-28) and lists what else holds files on Nunatak. `start` carries on. Everything after the blocks
(mosaic, overlays, axes, SCOOPS audit) is part of the same script. **Do not edit state.py, lib.py, bed.py or the tables mid-run:** the run checks
their fingerprints (`method.json`) and refuses to mix methods. The dev site also mounts Nunatak, so stop its container before unplugging, and
start it only with the drive back. The `sd-*` overlay rows are dev only until their archives are published.

## Every friction angle on the Figure 4 squares (2026-12-29)

`refs_phi.py` ran SCOOPS at each whole degree from 15 to 30 on the six squares of the methods page's Figure 4 (96 runs, 40 to 100 s each,
`multi_pilot/phi_<site>/`), on correctly placed ground, so the figure's SCOOPS map now follows its friction slider and the figure no longer
sits on the misplaced terrain. `scoops_ref` on the old ground at 20 degrees reproduces the `vlevels.py` reference (ratio 1.00, r 0.999, Chugach).
`score_phi.py` (`tables/phi_sweep.json`), slope only, where SCOOPS demands over 50 kPa: median ratio 1.06 to 1.14 at 15, 1.04 to 1.17 at 20,
1.04 to 1.12 at 25, 1.02 to 1.11 at 30; r 0.89 to 0.98 except the Chena uplands at 25 (0.52, on 0.2 % of the square) and 30 (nothing to compare).
Agreement on which land needs any cohesion falls with phi (0.88 to 1.00 at 15; 0.76 to 0.83 at 30 on the five mountain squares), and the peak on
the Kichatna spires is 0.72 of SCOOPS's at 30 (0.94 at 20). `data.js` grew to 7.3 MB.

## The global run (started 2026-12-29 21:13 HST)

`zsh tools/terrain/slope_demand/globe.sh start | pause | status` (run `start` in the background; it resumes from `done.txt`).
`globe.py` holds the design in its header: state.py's method unchanged, phi 15, on the planet terrain extract; 72,281 blocks of 50 km
(60 UTM grids to 60 degrees, EPSG:3413 and EPSG:3031 beyond, polar grids last); output
`/Volumes/Nunatak/terrain_build/slope_demand/globe_phi15_v1/blocks/<grid>/<i>_<j>.tif` (int16, only blocks with demand); log
`logs/slope_demand_globe_phi15_v1.log`. About 2.3 s a block on 7 workers: near 45 hours.

Checked before launch (`globe.py --check`, `tables/globe_check.json`): the reader against the Alaska reader at Denali (z11: r 1.000, median
difference 0.06 m; z10: 0.65 m; summit in the same cell); eight whole blocks against the statewide map, on UTM and polar grids and from z10
terrain north of 60 (ratio 0.994 to 1.002, r 0.999, overlap 0.95 to 1.00); the flat rule skipped no block that had demand (90 blocks).
One block each in the Alps, Himalaya, Kansas, the Dead Sea, Fiji (antimeridian), the Antarctic Peninsula, east Greenland, the Andes ran sensibly.

Known limits of this first pass:
- **Ice is rock outside RGI regions 01 and 02 in the first pass.** Those blocks are marked `rock` in `done.txt`. **Second pass, queued**
  (`zsh globe_ice.sh start | pause | status`; it waits for the first pass, then runs `globe_ice.py`): every such block on which ice falls is done
  again into `globe_phi15_v1/ice/`, superseding the first file. Thickness: IceBoost v2.0 complexes for all 19 RGI regions (`fetch_ice.sh`,
  Zenodo 21220985, 1.3 GB in `terrain_src/iceboost_v2/`; 192,869 files indexed in `tables/ice_index_world.npz`) and, under the two ice sheets,
  ETOPO 2022 surface minus bedrock (478 MB beside the surface grid). Tried on the Alps, Everest, Patagonia, east Greenland, the Antarctic
  Peninsula (peak demand moves by under 2 %) and the Greenland interior (flat).
- **No terrain south of 85.05 S** (web-mercator tiles end there): no value there or within 14 km (`nosource`).
- Most of the world is Copernicus GLO-30, a surface model with trees and buildings; not tested, since Mapterhorn serves 3DEP in Alaska.
- Lakes are their water surface. The near-shore sea-floor rule has only been looked at in Alaska.
- After it: mosaic per grid, tiles, a SCOOPS audit on random squares drawn before looking at the map.

## Also running (2026-12-29)

- Landform rebuild finished 02:28 (877 blocks, no failures; values at 1,584 / 1,583 / 1,256 of 1,601 landslides). Check: the old 160 m maps match
  the new best when moved 9, 10 and 8 cells west at 62N 161W, 60N 146W and 66N 154W, against 9.4, 10.0 and 8.3 expected from the bug (r 0.92 to 0.97).
- **Landform statistics rebuild** on true placement: `zsh tools/terrain/landform/rebuild.sh start | pause | status`; it waits for this run, then
  writes `terrain_build/landform/state_v2`, rebakes `lf_*` into dev, and refills their axes and landslide values. Old archives are kept in
  `permafrost_build/pmtiles/misplaced_20261229/`. Production is untouched.
- **Global terrain** for the tests beyond Alaska: `python3 tools/terrain/fetch_planet.py start | pause | status` (82 GB into
  `terrain_src/mapterhorn_planet/`; resumes after a pause, unlike `pmtiles extract`). **Keep that file** (see KEEP_THIS.md beside it).

## Plan
1. Hig reviews the methods page. Phi is settled: 15.
2. Build the statewide map: ice removed, typical fjord depths, the shape correction. Bands: demand; critical size; mean slope at that size; kappa.
3. Put the bands on the inventory map as overlays and analysis axes (dev). **The analysis panel plots landslides against its axes, so this needs
   the standing hold lifted, or the landslide plot kept off for these axes.**
4. Reduce the overstated area where demand is near zero (Debauch).
5. Coarser terrain sources, then the global run with a SCOOPS audit on a random sample.

## Files

| File | What |
|---|---|
| `lib.py` | the method (`footprint_first`), a fixed-volume variant, SCOOPS on any height map, scoring |
| `ideal.py`, `plane_tables.py` | the best cap on ideal ground, from the solver -> `tables/phi*.npz` |
| `run_refs.sh` | SCOOPS references -> Nunatak `scoops_state/multi_pilot/vlev_<site>_g7/` |
| `real.py`, `landforms.py`, `challenge.py` | the comparisons -> `tables/*.json` |
| `shape.py`, `shape2.py`, `noses.py` | the gross curvature correction |
| `friction.py`, `bed.py`, `fjord.py`, `fjord_deep.py` | what the answer depends on |
| `find_forms.py` | spire-like and mesa-like ground from terrain alone |
| `export_page.py` | baselines, and `methods/data.js` (3.6 MB) |

Depends on `../scoops_dev/` (do not delete it) and on Nunatak. Traps: `fftconvolve` treats ground outside the array as
zero height, so pad by 3.5 km (`landforms.py` edge-pads); 127.97 W is the edge of the Alaska tiles and looks like a cliff.

## Companion layers of the global run (queued 2026-12-31, built 2027-01-01)

**State 2027-01-01: everything below has run.** First pass 72,281 blocks, no failures (332 Antarctic blocks south of 85°S have no terrain source: the tiles are Web Mercator). Ice pass 70,410 looked at, 9,468 recomputed. Rock pass 947 blocks (807 recomputed). Contact 10,277 glacierised blocks, 4,109 with a signal. `elev30` check against ETOPO in six ranges: median within 2 m, r ≥ 0.9999 (`permafrost_build/global/elev30_check.json`). GPEX: 1,475,465 land cells (`climate_build/gpex_global/gpex_global.json`). Not built: the per-block reader, mosaics/tiles, a SCOOPS audit of the global map. Nothing outside the five Alaska contact examples has been looked at.

`zsh companions.sh start | pause | status` waits for both passes (`globe.sh`, `globe_ice.sh`) and then runs three things, each resumable. Pause it with the other two before Nunatak is unplugged. Log: `logs/slope_demand_globe_phi15_v1_companions.log`.

1. **Glacier contact** = demand with the ice taken off minus demand with the ice counted as rock, kPa (Hig approved the measure on five Alaska examples, `contact.py`, pictures in `contact_examples/`). `globe_rock.py` redoes, with ice as rock, the blocks whose ice the first pass took off (IceBoost regions 01 and 02); `globe_contact.py` differences every glacierised block into `<run>/contact/blocks/`. A block with no file has zero contact. Where the only ice is the coarse ETOPO sheet grid (Greenland and Antarctic interiors) the value is set to zero. Checked before queueing: the differencing reproduces the example (Matanuska block, −366 to 1297 kPa) and `globe_rock.py` writes a file identical to the example's rock run.
2. **Permafrost** (Gruber 2012 only; Obu dropped from the global analysis): `tools/permafrost/global_fit.py` (done: lapse rate on his 30 arc-second grid, r 0.98 with the Alaska fit) and `tools/permafrost/global_elev30.py` (queued: the fine terrain averaged to his cells). Fine value = MAAT_30s + b (elev_fine − elev_30s); PZI from `kfit/pzi_curve.json`. Nothing is stored at 50 m.
3. **Precipitation**: `tools/climate/gpex_global.py` writes GPEX 10-day levels at 0.1° (10, 50, 100 years as published with the GEV fit; 500 years with a pooled tail; 500 years as published for reference) and, apart from them, an optional 30 arc-second factor from the square root of WorldClim mean annual precipitation. Its Alaska part matches the dev layers (median ratio 1.00, r 0.997).

Not built yet: the reader that evaluates the three on a block of the demand grid, mosaics and tiles, and any SCOOPS audit of the global map.

## Names, public rows and publishing (2027-01-02)

- **Shown names** (Hig): slope demand is "Minimum required strength", glacier contact is "Glacier buttressing (upper bound)". Code, ids, axis keys and
  addresses keep the old words; the methods pages say so once.
- **Buttressing is an upper bound.** Ice counted as rock overstates static support. A 2D slip-circle test (ordinary slices, phi 15, rock 26 and ice
  9 kN/m3, ice as a static fluid with its horizontal push) gave true / mapped of 0.09 to 0.91 over wall slopes of 30 to 70 degrees and ice filling
  15 to 70% of the relief (median 0.40; the density ratio is 0.35). No constant factor corrects it. A truer layer needs a third pass with ice as a
  weight-only load.
- **Ice sheets**: `globe_contact.py` zeroes only the bulk (`BULK_KM = 10` from steep surface ground, ice-free ground or an IceBoost glacier;
  `CONTACT_SHEETS=bulk|all|none`). `contact_redo.sh` reruns it and the tiles. Run dir: `contact` (bulk), `contact_masked` (all), `contact_raw` (none).
- **Zoom 0**: `globe_tiles.py` builds from zoom 0 (`ZMIN`); `add_low_zooms.py` added zooms 0 to 2 to archives baked from 3 (set `TMPDIR` to
  Nunatak: the writer's temp file is as big as the archive). `lowzoom_small.sh` rebaked the small permafrost and precipitation archives.
- **Publishing**: `zsh r2_push.sh` copies the 19 archives the rows read to R2 by name (log `logs/r2_push_global.log`); the cube goes by rsync of
  `data/quantities/`. `tables/ice_index_world.npz` and `contact_examples/*.png` are not in git (size); `globe_ice.py --index` and `contact.py fig` rebuild them.
