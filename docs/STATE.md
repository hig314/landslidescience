# State of play

*Last revised 2026-12-29 (the block just below; glaciers entries 2026-12-26; restart block 2026-12-24; the 2026-12-21 block below it; inventory lines 2026-12-17; terrain comparison lines 2026-12-15; the rest 2026-11-21).* The one dated snapshot in the project notes: what
is waiting to be confirmed on production, what is open, and a short log of
what shipped. **It rots**; correct or delete an entry rather than working
around it. For lidar publishing state do not trust any number written down
anywhere: read `/lidar/audit/`.

How this file is kept: a feature's design lives in its `docs/` file, not
here. When something ships it gets one line in the log and, if part of it has
not been exercised on production, one line in the checklist. Log lines older
than about two months can go; git has them.

## Restart here (2026-12-24)

- **Global layers made public 2027-01-02, deployed as eac443b (Hig: "commit push & deploy everything we have lined up").** Checked on production by request only (pages 200, 19 archives 206 through the redirect, cube axes answer); not drawn in a browser there. What changed from the entries below, which are history:
  - *Names*: slope demand is shown as **Minimum required strength** and glacier contact as **Glacier buttressing (upper bound)** (Hig, 2027-01-02). Ids, axis keys, file names and the `/methods/slope-demand/` address keep the old words. The buttressing row sits in the Glaciers group (it is a property of the glacier). A 2D slip-circle test (ice as a static fluid against a 1,000 m wall) put real static support at about 0.1 to 0.9 of the layer's value depending on wall slope and ice depth (median 0.40, density ratio 0.35), so the layer is not scaled.
  - *One row per layer*: the map rows draw the GLOBAL archives (`sdg_*`, `pfg_*`, `clg_*`), all from zoom 0 (a raster source shows nothing below its minzoom, and the globe's zoom falls towards a pole; `add_low_zooms.py` added zooms 0 to 2 to the big ones). The analysis axes still read the Alaska grids. No row draws the Alaska archives `sd_*`, `cl_gpex_10d_*`, `cl_pxr_10d_*`, `pf_gruber_*` any more (the last four are still on R2).
  - *Ice sheets*: buttressing is zero only in the bulk of an ice sheet, more than 10 km (my choice, untested against Hig's eye) from steep surface ground, ice-free ground or an IceBoost glacier (`globe_contact.py` `bulk()`, `CONTACT_SHEETS`). 4,758 blocks carry a signal. Earlier builds kept on Nunatak: `contact_masked` (all sheet ice zero), `contact_raw` (none), `sdg_contact_masked.pmtiles`.
  - *Precipitation*: GPEX for all land but Antarctica and PXR-2 (ERA5) for all land are separate rows, not combined; which to use where is undecided (Hig: hold off). Two known disagreements are written up in `tools/climate/pxr_eval/README.md` (East Africa: isolated PXR nodes 4 to 9 times their neighbours; Hindu Kush: GPEX 10-year 10-day 641 mm where PXR has about 100).
  - *Permafrost*: Gruber's published files stop at 60°S, so there is no Antarctica; an Antarctic air temperature source has been proposed, not fetched.
  - *Shipped with it*: the landform statistics rebuilt on true terrain placement (`lf_*` replaced in place on R2, axes and landslide values refilled), the `block_dem` fix, the basemap switch (picking a basemap while off switches it on).
  - *Publishing*: `tools/terrain/slope_demand/r2_push.sh` (19 archives, 26 GB), then rsync of `data/quantities/`. Not in git: `tables/ice_index_world.npz` (82 MB, rebuilt by `globe_ice.py --index`) and `contact_examples/*.png`.
  - *Open*: Antarctic temperature; precipitation choices; negative buttressing values; per-block reader for the companions; SCOOPS audit of the global map; terrain south of 85°S; none of the new rows has been drawn in a browser on production.

- **Global companion layers, exploratory (built 2027-01-01, nothing committed, not on the site).** Companions of the global slope demand run (`tools/terrain/slope_demand/README.md`, "Companion layers"), all on Nunatak. *Run*: `terrain_build/slope_demand/globe_phi15_v1/` first pass `blocks/` (72,281 blocks; 332 Antarctic blocks south of 85°S have no terrain source, the tiles being Web Mercator), ice taken off `ice/`, ice as rock for Alaska and western Canada `rock/`. *Glacier contact*: `contact/blocks/` (demand with ice off minus demand with ice as rock, kPa; 4,109 blocks with a signal, ice-sheet interiors zero; Hig approved the measure on five Alaska examples, `contact_examples/`). *Permafrost*: Gruber only (Obu dropped, Hig); lapse fit and fine terrain on his 30″ cells in `permafrost_build/global/` (`tools/permafrost/global_fit.py`, `global_elev30.py`). *Precipitation extremes*: GPEX v4 10-day levels, `climate_build/gpex_global/gpex_10d.tif` (10, 50, 100 yr GEV; 500 yr pooled tail, which Hig accepted; 500 yr as published) and an optional WorldClim fine factor (`tools/climate/gpex_global.py`); Alaska axes `gpex_t10`, `gpex_t500`, `gpex_t500g` and overlays `cl-gpex-10d-*` are dev only. **Not built**: the reader that evaluates the three on a demand block, mosaics/tiles, a SCOOPS audit of the global map. Hig will set out a dedicated analysis; the cross tool stays Alaska-only. **Later on 2027-01-01 (dev only, uncommitted):** tiles of the global layers by `tools/terrain/slope_demand/globe_tiles.py` and `tiles.sh start|pause|status` (Nunatak `terrain_build/pmtiles/sdg_*`, `pfg_*`, `permafrost_build/pmtiles/clg_*`; dev reads them through symlinks in `data/overlays/`); the map's slope demand, critical size and glacier contact rows now read the GLOBAL archives (Hig: one layer), axes still the Alaska grids (`sd_contact` new, from `contact_alaska.py`). Methods reorganised to follow the interface (section 8 = Layers tab by group, 9 = Analysis tab; outside sources as citation-first entries; folds open on anchors) and a new page `/inventory/methods/global-layers/` (`methods_global.html`); group `methods` links in `ls_overlays.js`. GPEX: land-mask offset found, empty land filled by one rule (`gpex_global.py` `fill`, bands 6–7 = distance and class). PXR-2 (ERA5) downloaded to Nunatak `climate_src/pxr/` and evaluated, report `tools/climate/pxr_eval/README.md`: GPEX is far too high in the Arctic; **open for Hig: which product poleward of about 60°, and PXR for Antarctica.** Alaska axes/overlays `pxr_t10`, `pxr_t500` beside the GPEX ones. *Hig, 2027-01-01 afternoon: keep both products bare so either can be reported alone before any mixing*: PXR global land grid `climate_build/pxr/pxr_10d.tif` (`tools/climate/pxr_global.py`; 0.1°, bands 10/100/500 yr + land class, Antarctica included, no fill or floor), tiles `clg_pxr_t10`, `clg_pxr_t500` (rows `clg-pxr-*` in the global companions set; `tiles.sh` steps), methods `#precipitation-pxr` on the global page. Slope and kappa rows now read `sdg_slope`, `sdg_kappa` (sd2 bake ended 13:38, 0 failed). Outside-source method summaries on the methods page were written from memory and want a read before they ship.
**In progress 2026-12-29, dev only, nothing committed: slope demand, and a
terrain placement bug that reaches production.**
- **Global slope demand run started 2026-12-29 21:13 HST** (about 45 hours,
  Nunatak must stay mounted): `zsh tools/terrain/slope_demand/globe.sh
  status | pause | start`. Design, pre-launch checks and known limits (ice as
  rock outside RGI 01/02, nothing south of 85 S) in
  `tools/terrain/slope_demand/README.md`, "The global run". Figure 4 of the
  slope demand methods page now has SCOOPS at every friction angle.
- **Bug:** `statewide.block_dem` (tools/terrain/scoops*, used by the landform
  statistics too) placed terrain 0.0293° of longitude (about 1.5 km) too far
  east. Fixed in `scoops/` and `scoops_dev/` (uncommitted). **The three
  landform overlays live on production (`lf_*`), their analysis axes and
  their landslide values are shifted by that much** until the rebuild below is
  reviewed and deployed. Also shifted: `sp_creq_phi20_200m` (dev only) and
  every earlier Scoops map. The glaciers worktree holds unfixed copies of
  `statewide.py`.
- **Done 2026-12-29 02:28:** slope demand v2 (audit: ratio 1.07 to 1.13, r 0.91 to
  0.98 on twelve random squares) and the landform rebuild (old and new maps
  differ by the expected shift, 8 to 10 cells of 160 m east, at three places).
  The DEM download was still running (`fetch_planet.py status`).
- **Three jobs, started overnight**, each pausable (`start | pause | status`):
  `tools/terrain/slope_demand/run.sh` (statewide slope demand v2, then
  overlays, axes, SCOOPS audit), `tools/terrain/landform/rebuild.sh` (landform
  statistics on true placement, into `landform/state_v2`; starts when the
  first ends), `tools/terrain/fetch_planet.py` (global DEM, 82 GB, slow line).
- Added 09:08 the same day: the same map at φ 20° (`sd20_demand`, `sd20_size`;
  `PHI=20 zsh run.sh start`), and all slope demand rows moved to their own set
  under Landslide susceptibility.
- **To review in dev before any deploy:** four `sd-*` and two `sd20-*` overlay rows and axes
  (rows are dev-only by hostname), the rebuilt `lf_*` archives in
  `data/overlays/` (old ones in Nunatak `permafrost_build/pmtiles/misplaced_20261229/`),
  `ls_quantities.json` and `data/quantities/` (both rewritten for those
  keys), the Methods paragraph on slope demand. A deploy would need: R2 push
  of the seven archives (the three `lf_*` replace objects in place), rsync of
  `data/quantities/`, and the `sd-*` hostname filter in `map.js` lifted.
- Detail: tools/terrain/slope_demand/README.md.

**Shipped 2026-12-26: Landsat fetch and "Bracket in time".** A panel in the
map (Traced imagery, or *refine this bracketing* on a dated landslide) that
finds the latest image without a feature and the earliest with it across
Landsat (1972 on) and Sentinel-2: clear scenes first, a five-step certainty
scale, a timeline, an in-place toggle, and the dates pasted or saved into the
record. Hig tested it in dev through the day. Design, numbers and what the
automatic part can and cannot do: docs/TRACE_RASTERS.md, last section.
- Not exercised on production: the panel itself, the chip and survey
  threads under two gunicorn workers, *Save these dates to #id*.
- `data/bracket_chips/` on the droplet grows to about 1,500 chips plus one
  small folder per surveyed place; nothing prunes the survey folders yet.
- No Methods-page text: it is an editor's tool and changes no data rule.
- Deployed as df7117d. The two supraglacial landslides Hig mapped in dev
  with it went to production the same evening: Buckskin Glacier (#1722,
  1994-09-09 to 1995-08-04) and Jarvis Glacier (#1723, 2007-09-07 to
  2008-04-18). Recipe: docs/RECORDS.md, "Copying records mapped on dev".
  Two more the same way a few hours later: Suicide Basin upper (#1725,
  2009-09-14 to 2010-02-22) and Ferebee Glacier (#1726, 2014-05-15 to
  2014-06-15).
- Sentinel-1 radar scenes, Shadow rendering and zoom to 24 km deployed the
  same night (237e9e5, 686bb05).

**Shipped 2026-12-26: a sea mask for Mapterhorn, so land below sea level is
drawn.** Hig asked how Death Valley and the Netherlands fared: blanked, by
"height <= 0 is water", in the shader and in the global slope bake.
- `mt_sea_mask.pmtiles` (77 MB, on R2): zero height connected to deep water
  (ETOPO 2022 deeper than 100 m) through passages at least about 400 m wide;
  `tools/terrain/water_mask_global.py`. The shading package reads it as
  `seaMask` (set once in `dem_shade_bridge.js` for Mapterhorn's tiles; falls
  back to the old rule if unreadable), so hillshade and bands follow it on
  all three pages.
- Slope rebaked with it: `sp_slope_60_global_v2.pmtiles` (14.6 GB, on R2);
  the first archive is still on R2 and can be deleted once nothing reads it.
- Known limits, accepted by Hig: enclosed or narrowly connected water at 0 m
  draws flat (IJsselmeer, Pamlico Sound, tidal creeks); marsh stored as 0 m
  and open to the sea is blank; lidar-resolved water (waves off Helgoland)
  draws as ground. Detail and numbers: docs/OVERLAYS.md, the "Sea mask"
  paragraphs.
- The package change (`seaMask`) is committed locally in
  `~/Claude_projects/maplibre-gl-demshade` and pushed (public repo since
  2026-12-26, <https://github.com/hig314/maplibre-gl-demshade>).
- Same deploy: a saved comparison's short link opens with the controls
  hidden (`hc=1` added by `pages.views.compare_short` unless framed).
- Not checked by eye: the mask on `/inventory/` relief rows in production.
- Nunatak cleanup open (Hig's call): `terrain_build/slope_global/` (v1 loose
  tiles, 23 GB), `slope_global_v2/` loose tiles, `water_mask/tiles`. **Not the
  82 GB Mapterhorn extract: keep it** (Hig, 2026-12-29; it was deleted once and
  had to be fetched again within days; `KEEP_THIS.md` beside it).

**Shipped 2026-12-25 on Hig's go-ahead after his dev review: the landscape
preset and the panel work around it.** In one commit:
- **Landscape shading** (100 m bands, 60 m slope, hillshade): `/inventory/`
  rows `relief-mt-land` / `relief-adem-land`, and "Landscape scale" in the
  `/lidar/` layer stack (key `land`). Slope is the global bake
  `sp_slope_60_global.pmtiles` (14.6 GB, z0 to z10, on R2); a survey in
  `/lidar/` uses its own pyramid's slope so it carries under water.
- **No green on flat ground where bands are drawn**, in the 5 m Preset too
  (the package's `slopeClearBelow`, vendored build; the package change is
  committed in `~/Claude_projects/maplibre-gl-demshade`; pushed 2026-12-26).
- **Full resolution switch** (`ls_hires.js`), both pages, per browser.
- **Surface picker** in the `/inventory/` overlay list (source / kind / type).
- **Basemap on/off switch** in the Base maps header (Blank White card gone),
  both pages.
- **`/lidar/` panel rebuilt**: tabs, folding sections, pinned actions, basemap
  cards; survey and outside-the-survey shading are one, with a fade box
  (`ctxfade`).
- **Later the same day, second deploy:** terrain levels in `/lidar/`
  (Survey over Compilation over Base, key `un`); the comparison page gets
  Landscape (`sh=landscape`, carried over from `/lidar/`), Full resolution,
  a regrouped bar in `/lidar/`'s words, a link back to the viewer and a Split
  button per pane, and a pasted link to a survey it lacks no longer fails.
  Not tested before shipping: levels in 3D by eye and with the water,
  difference and trace tools over a compilation; a comparison export in
  Landscape; an embedded reader's view; Together mode.
Detail: docs/OVERLAYS.md ("Landscape preset", "Global slope", "Surface
picker"), docs/LIDAR.md (the 2026-12-25 paragraphs), docs/MAP_UI.md. Not
tested before shipping: the wiper's right-pane picker and basemap switch, the
`/lidar/` trace and sounding tools against the new panel. Deletable on Nunatak
once Hig agrees (**the 82 GB source extract `terrain_src/mapterhorn_planet/` is
no longer on this list: keep it**, Hig 2026-12-29):
23 GB of loose tiles (`terrain_build/slope_global/`) and
`terrain_build/slope_global_pilot/`. Known and left alone: switching the
`/inventory/` basemap twice within a couple of seconds can throw at
`map.getSource('polygons').setData` when the polygon fetch lands after the
style was replaced.

**Inventory + hosting stream: everything shipped; nothing in flight, no job of
this stream running.**

- **Kodiak 2009, reclassified** (6180589, 2026-12-24, on Hig's go-ahead after
  review on dev): survey `kodiak_2009_reclass` (1 m, flight lines aligned,
  ground re-classified) beside the delivered `kodiak_2009`, and point cloud
  revision `points/kodiak_2009/r1/` with the alignment model and parameters
  beside its tiles. 54 public surveys. What was done and checked: last entry
  of `tools/lidar/RESUME.md`; the work's log: `tools/lidar/kodiak_2009/README.md`.
- Left open there, none asked for: structures the surveyor classed as ground
  (a raised dock, the benches by the high bridge); independent control for the
  alignment; the 106 shore-level pits the low-stray rule filled, not reviewed
  one by one; about 3,200 cells that got lower in that pass, unexplained.
- Housekeeping Hig may want, not done: the dev viewer still lists the trial
  layer `kodiak_2009_reclass_a10obh` (the published survey duplicates it; too
  many stacked 1 m layers make that viewer crawl); trial outputs under
  Nunatak `lidar_build/kodiak_2009/reclass/` (`s10*`, `a10o+b+f`, `a10o+b+g`
  and their COGs) can go, `a10o+b+h`, `align/`, `las/` and
  `../points_r1{,_meta}/` are what was published.

**Machine state to know about (before a restart of the Mac):**

- Other streams had work running on 2026-12-24 (a topobathy run under
  `lidar_build/composite/rock_test/`, Tethys ERA5 pulls); a restart stops them.
- **Dev still runs without its Nunatak mount** (see the block below): after a
  restart, with Nunatak attached, plain `docker compose up -d` restores it;
  with it detached, use the `docker-compose.nonunatak.tmp.yml` line below.
  The lidar tools need Nunatak for anything under `lidar_build/`.
- The session scratchpad under `/private/tmp` is cleared at boot; nothing of
  the Kodiak work depends on it.
- **Droplet disk:** 6.0 GB free after the 2026-12-24 deploy.
- Uncommitted and not this stream's to commit: `CLAUDE.md`,
  `docker-compose.override.yml`, `docs/OPERATIONS.md`.

## Restart here (2026-12-21), superseded where the block above differs

**Inventory stream: everything shipped; nothing in flight.** main =
origin/main = droplet = a9d97e9, plus a docs-only correction to this block
that is local until the next push. Three deploys since the block below, each on
Hig's go-ahead:

- **Sentinel-2 fetch fix** (af13e36, 2026-12-17): Earth Search lists many L1C
  scenes in the wrong bucket; `inventory/sentinel.py` reads them from
  `sentinel-s2-l1c`. Hig's retry of the failed 2021-09-24 row on prod
  worked.
- **ArcticDEM − 3DEP difference, statewide** (b8edbe5, deployed 2026-12-18):
  row `dem-diff-adem-3dep`, 22 GB archive on R2. Detail and numbers:
  docs/OVERLAYS.md. The bake's scratch was deleted at Hig's word (a refit is
  a fresh 3 h 40 run); the archive is also on Nunatak
  `terrain_build/pmtiles/`. The straight-edged band in the northern Brooks
  Range foothills is accepted as it is (Hig, 2026-12-21). Not asked for:
  first/last-date layers, an analysis axis.
- **OPERA tiles follow ASF's 2026-11-05 mosaic** (31fa152, 2026-12-21): cache
  purged, `OPERA_TILE_V` 2. Descending is now absent around Katmai, the upper
  Alaska Peninsula and Kodiak. Old tiles kept in
  `data/opera_tiles_old_mosaic_backup_2026-12-21/` (dev machine, ~520 MB;
  meant for Nunatak). The daily probe has a check for the next
  replacement (`opera_freshness`, "Daily: ..." rows on `/traffic/services/`):
  deployed 2026-12-21 (a9d97e9), both rows green on production's first run.

**Machine state to know about:**

- **Dev runs without its Nunatak mount.** The drive was detached on
  2026-12-21 and the container would not restart, so it was brought up with
  `docker compose -f docker-compose.yml -f docker-compose.nonunatak.tmp.yml
  up -d` (the override minus its two Nunatak lines; untracked, delete it
  later). With Nunatak attached, plain `docker compose up -d` restores the
  mount. Until then the slope and difference archives come from R2: use
  `localhost:8001`, not `127.0.0.1`, if a layer is blank.
- **Droplet disk:** 6.2 GB free after `docker builder prune -f` on
  2026-12-21 (2.9 GB of build cache; images untouched). Each deploy's build
  eats into it again.
- Uncommitted and not this stream's to commit: `CLAUDE.md`,
  `docker-compose.override.yml`, `docs/OPERATIONS.md`, three files under
  `landslidescience/decks_rt/lib/`.

## Restart here (2026-12-17), superseded where the block above differs

**Inventory stream: everything shipped; nothing in flight.** main =
origin/main = droplet = f8155f2. Three deploys on 2026-12-15/17, each on
Hig's go-ahead:

- **Outside inventories + folding sidebar** (56b3f37, 2026-12-15): new source
  `usgs_belair2026` (fetched on dev and prod: 206 outlines + study area);
  outside inventories drawn by symbol kind in our colours; shown at any zoom
  (`overview/` endpoint); the middle tab is *Layers*, in folding sections
  built by one per-pane builder (`_paneSections`). Detail:
  docs/EXTERNAL_INVENTORIES.md, docs/MAP_UI.md (Folding sections).
- **Review queue ends on the map** (fcc1426, 2026-12-17): saving the last
  pending record returns to `/inventory/`, not the records list. Never run end
  to end by Claude; the first finished queue on prod is the test.
- **Promotion stored with the staged polygon; wiper button; warnings**
  (f8155f2, 2026-12-17): `provisional_polygons.promote` (migration run on dev
  and prod) and a server-side apply at commit; the draw queue's overlap
  warning names the record and the shared area; a linked outside record reads
  *In our inventory*, not *Unreviewed*; *Add wiper* is a button under Base
  maps. Detail: docs/RECORDS.md (Draw new on the main map),
  docs/EXTERNAL_INVENTORIES.md. Why: Hig promoted Schaefer record 2 (the same
  landslide as our Humpy Creek, 1068), renamed it, and the commit carried no
  link, because the promotion lived only in the page.

Open, for Hig:

- The Canada and DGGS **symbol-kind rules are a first proposal**, not yet
  confirmed.
- The Inventory-tab explorer still colours outside inventories by process
  family, not by symbol kind.
- Seen and left alone: with the wiper on, the console reports "text-field
  requires a style glyphs property" for `survey-circles-label` and
  `insar-click-label` on the swipe map.
- In dev the container can read a just-rewritten source file as truncated or
  missing for a few seconds (twice on 2026-12-17, `views.py`); wait and
  re-run before believing a syntax error.

**Before that: terrain comparison work, all shipped.** Four deploys on 2026-12-14/15, each
tested by Hig in dev or sent to prod for Hig to try (detail at the end of
LIDAR_COMPARE_PLAN.md):

- **Hillshade as its own layer** (c8916c9): *DEM visualization* (Preset /
  Slope / None) with a *Shade overlay* above it, each with its own opacity;
  `hs=<pct>`; `sh=hillshade&op=N` reads as `sh=none&hs=N`. Hig saw it in dev.
- **Profile alignment + modal slope** (178a4ca): `pf=` fields 4–6. Hig saw it
  in dev ("seems pretty good") and meant to try it on existing comparisons on
  prod; no word back yet. Open question left with Hig: the default height
  rule stayed *mid-heights matched*, not the *true elevation* Hig named,
  because that is how every existing link draws.
- **SVG export** (af721ef, Illustrator fixes c53b9ae): Hig's first export
  raised font errors and A / A′ as white outlines in Illustrator; fixed
  (Helvetica / Arial only, halo as a second text object). **The re-export
  after c53b9ae has not been reported on**: that is the next thing to hear.
  Inkscape untried.

Around it:

- **Uncommitted in the tree, none of it from this work**: `CLAUDE.md`,
  `docker-compose.override.yml`, `docs/OPERATIONS.md`,
  `landslidescience/decks_rt/lib/{deck,mapsw,offline}.js`. Left alone;
  whoever owns the decks changes commits them.
- **git has no author identity on this Mac** since the hostname changed
  (`Author identity unknown`); nothing is set in git config. The four commits
  above passed the earlier identity (`Bretwood Higman
  <Hig@Higs-Macbook-Pro-2.local>`) in `GIT_AUTHOR_*` / `GIT_COMMITTER_*` for
  the one command. Hig has not chosen a permanent setting.
- **Droplet disk**: 5.0 GB free (94 %) after clearing build cache older than
  a day (0.7 GB). No unused images exist; another 1.6 GB of cache could go at
  the cost of one slow build. The backup log's last lines are undated, so the
  gap from the 2026-12-14 power-off is still unchecked.
- Probe log at the start of this session: only the usual NOAA chart and GeoBC
  timeouts, last on 2026-12-12.

## Restart here (2026-11-25)

**Main stream (inventory + hosting): nothing in flight.** Code on prod is
60e668c (main = origin/main = droplet as of the last deploy). Hig has a new
topic for after the restart.

- **Outside inventories, finished 2026-11-24/25** (detail:
  docs/EXTERNAL_INVENTORIES.md, "Promotion" and the sources table):
  - Third source `usgs_schaefer2026` (Schaefer and others 2026, USGS data
    release doi:10.5066/P1B64SZT; 239 PSInSAR outlines, CC0) fetched on prod;
    hard yellow outline style. Not the older `insar_schaefer` work.
  - Promotion text = their id + their comment / citation / confidence /
    rate; several sources per record (`landslide_external_links`,
    `migrate_external_links` run on prod, 21 links); unlink; noted_by from
    their citation's first author; promotion starts from their outline;
    Link offers strong overlap first; Schaefer sets `insar_other` + cascade.
  - `backfill_promotion_text --apply` was run on prod 2026-11-24 (21
    records); a re-run is a no-op.
  - Untried on prod (browser side): see "To confirm on production".
  - Not done, Hig's call: an Inventory-tab explorer for Schaefer ("not
    yet"); Canada's `deformation_insar_data` → `insar_other` (offered, not
    asked); the InSAR categorisation rethink (Open threads).
- **Dev trap met twice this session:** dev serves static JS under fixed
  names and Chrome reuses a stale copy after collectstatic, so a fixed
  feature looks unfixed. Hard reload (Cmd+Shift+R). A middleware cannot fix
  it (runserver serves /static/ before middleware); `runserver --nostatic`
  + WhiteNoise would, not done.
- Uncommitted on purpose: the `docker-compose.override.yml` Nunatak pmtiles
  mount (local-only), `logs/`, the two `_scoops_core.so` builds.

- **Pre-failure topography (exploratory, 2026-12-01 to 12-26): handed on,
  nothing owed.** `tools/terrain/prefailure/`, committed 2026-12-26
  (ad852cf), not on the site; outputs in
  `data/prefailure/<slug>/results/`, rough ground truth for a colleague's
  runout model. Five Holocene slides run with a terrain-found scar and three
  matched-volume scenarios; Hig called the result workable and has a zip to
  send (`data/prefailure/prefailure_surfaces_2026-12-26.zip`). Restart at
  that folder's `README.md`, "State (2026-12-26)".

- **Ice below (exploratory, 2026-12-09): prototype done, waiting on Hig's
  answers before a statewide run.** Glacier behaviour (ITS_LIVE speed,
  bend position, turning rate, pull, divergence, position class) carried up
  the slopes that drain onto the ice, as future axes for the cross tool.
  `tools/analysis/ice_below/`, untracked and uncommitted; figures and
  inputs in `data/ice_below/`. Restart at that folder's `README.md`,
  "State (2026-12-09): resume here".

Carried from 2026-11-21, **not re-checked** this session:

- **Scoops3D reference pilots: paused.** Resume commands in
  `tools/terrain/scoops/README.md`, "Paused 2026-11-20". The
  no-comparison hold still applies to Scoops.
- **Topobathy `run_1118.sh`** belongs to the topobathy session; its state is
  atop `tools/lidar/TOPOBATHY_PLAN.md` (topobathy worktree) and in
  `$W/run_1118.log`.
- **Hand-placed sounding points: data copy to prod was pending** (export
  and `hp_import.py` in `data/soundings_handoff/`; run command in its
  header). Do not place points on prod before it runs.
- Before relaunching any long run: `pmset -g batt` on AC, Nunatak mounted,
  runs under `caffeinate -i -s`.

## To confirm on production

Each of these was deployed after Hig tested it in dev, but the part named has
not knowingly been used on prod. Most get confirmed by ordinary use and
nobody writes it down, so **from time to time Claude reads this list back to
Hig and strikes what he has used**; only what is still untried needs a
deliberate look. Add a line at deploy time whenever a path was checked only
by curl, by API or not at all.

- [ ] **Imagery review history** (0ec6b75, 2026-10-26): signed-in use on prod; the one-time notice has not been seen there.
- [ ] **ArcticDEM in the ∿ profile and Alt-click probe** (bd1a6a9, 2026-10-30): nobody has drawn a profile on prod.
- [ ] **Shaded relief overlays** (30dd97f, 2026-10-30): page loads and served JS only.
- [ ] **Overlay regrouping + fixed-scale slope rows** (dfe53d2, 2026-11-01): not drawn in a browser on prod.
- [ ] **NOAA chart basemap, NASA global susceptibility overlay** (9585f3d, 2026-11-05): neither drawn in a browser on prod.
- [ ] **NASA susceptibility and the five fixed-scale slopes as analysis axes** (df9247b, c0ce02a): checked by API only.
- [ ] **Edit-form checks** (069905e, 2026-11-11): nobody has saved through the banner / date-bracket / year-text checks on prod. Records 1166, 1174 and 1504 will trip them on their next edit (see *Edit-form follow-ups* below).
- [ ] **Hand-placed sounding points on /lidar/** (251acb6, deployed 2026-11-21): never tested in dev or prod; read endpoints answer 200, nobody has placed or edited a point.
- [ ] **Landform statistics as analysis axes** (7d208a9, 2026-11-21): density API checked on prod; not drawn in a browser there.
- [ ] **Terrain comparison** (2026-11-12/13): profiles, shared QMS bases, `hc=1`, JPEG export not browser-tested on prod.
- [ ] **Terrain comparison, 2026-12-14/15** (c8916c9, 178a4ca, af721ef, c53b9ae): shade overlay, profile alignment, modal slope and SVG export never drawn in a browser by Claude on dev or prod; Hig has used the first three, and the SVG re-export in Illustrator is unreported.
- [ ] **Saved comparisons** (6c8dc13, 2026-11-13): nothing saved on prod yet; the first signed-in *Submit* is the first real test.
- [ ] **`/traffic/services/`** (2026-11-14): not opened signed in on prod.
- [ ] **Faster trace-raster bake** (3e8ec3b, 2026-11-14): one 8-bit RGB re-bake on prod (row 9, 3,308 tiles, minutes) and a 16-bit one on dev; a false-colour (4-band) bake and an upload through the browser have not run on the new code.
- [ ] **map.js split rounds 3–4** (3e8ec3b, eeb5f31): Hig used the map after each and found nothing; not knowingly exercised: committing a drawn polygon, promotion through to a saved record, saving an outline edit, tracing a scarp, the signed-out page.
- [ ] **Autosave error logging; `/manage/new/` redirect** (15186a4): nothing has failed on prod since, so the log line is unseen.
- [ ] **Restore from backup** (2026-11-14): the first backup uploaded 2.6 GB; nobody has restored anything from it.
- [ ] **Inventory-tab explorer** (2026-11-16): tested by Hig in dev; on prod not yet loaded (first load builds and caches each source's payload, ~1–2 s), the wiper pane and a review saved from the explorer's popup untested anywhere.
- [ ] **External-record review** (2026-11-16): tested by Hig in dev; on prod the first category made with `+` and the first saved review are the real test.
- [ ] **`/lidar/` Save image** (a43bf5c, 2026-10-19): the export engine's polling-for-done change was not re-tested on `/inventory/`'s own PNG export.
- [ ] **S1 auto faces: reject / restore** (ead84b5, 2026-11-24): exercised in dev in-process and by Hig in dev; on prod only the anonymous 403 was checked. The first admin reject on prod (card, popup or plot) is the real test; the tiles should reload under the new stamp.
- [ ] **Frame months while a video plays, Earth Engine videos** (ead84b5): checked on prod by API (107/107 placed videos carry months), not watched playing there; videos 113 (South Sawyer) and 114 (Sitkagi) not yet opened on prod.
- [ ] **Outside inventories by symbol kind, any zoom, Belair 2026; folding *Layers* sections** (56b3f37, 2026-12-15): on prod checked by curl and API only; never tried anywhere: the analysis left-pane panel and embed mode with the new sections.
- [ ] **Review queue ends on the map** (fcc1426, 2026-12-17): untested end to end on dev or prod.
- [ ] **Promotion stored with the staged polygon** (f8155f2, 2026-12-17): server path tested in dev (stage, rename, commit, link present); the queue's "promoting from …" line, the failed-link alert, the *In our inventory* status and the wiper button's placement not seen in a browser on prod.
- Promotion *Link to an existing record* and *Unlink* (2026-11-24/25): tested on dev through the API only; the popup's overlap list, Unlink, the Promoted-from cards' Remove link, and promoting from a Schaefer outline (their outline in the name box) not yet used on prod.

## Shipped log

One line each, newest first; detail is in the `docs/` file named.

- 2026-12-26 · Landsat windows as imagery layers and the Bracket-in-time panel (Landsat + Sentinel-2, 1972 on); a date bracket pasted into either date field fills both · TRACE_RASTERS.md, RECORDS.md
- 2026-12-21 · Daily probe checks whether ASF has replaced an OPERA mosaic since we cached it (a9d97e9) · `tools/ops/probe_services.py`, OVERLAYS.md
- 2026-12-21 · OPERA velocity tiles follow ASF's mosaic of 2026-11-05: proxy cache purged, `OPERA_TILE_V` 2 (31fa152) · OVERLAYS.md
- 2026-12-17 · Sentinel-2 fetch reads L1C scenes the catalogue lists in the wrong bucket (af13e36) · `inventory/sentinel.py`
- 2026-12-17 · ArcticDEM − 3DEP elevation difference, statewide, horizontal misfit removed: baked value tiles on R2 (`overlays/dem_diff_adem_3dep.pmtiles`, 22 GB), row `dem-diff-adem-3dep`, coloured in the page by `dem_diff.js`; the two live prototype rows stay on dev · OVERLAYS.md, methods page
- 2026-12-17 · Promotion travels with the staged polygon (`provisional_polygons.promote`, applied server-side at commit); draw-queue overlap warning names the record; linked outside records read *In our inventory*; *Add wiper* is a button under Base maps (f8155f2) · RECORDS.md, EXTERNAL_INVENTORIES.md, MAP_UI.md
- 2026-12-17 · Saving the last record in the review queue returns to the map (fcc1426) · RECORDS.md
- 2026-12-15 · Outside inventories: USGS Belair 2026 (Prince William Sound), one colour language by symbol kind, visible at any zoom; *Layers* tab in folding sections from one per-pane builder (56b3f37) · EXTERNAL_INVENTORIES.md, MAP_UI.md
- 2026-12-15 · Terrain comparison: SVG export (`svg`, `svgj`; af721ef); no export yet run in a browser or opened in Illustrator / Inkscape · LIDAR_COMPARE_PLAN.md, end
- 2026-12-15 · Terrain comparison profiles: alignment (`pf=` fields 4–5: A / middle / A′; mid-heights / true elevation / meet at the point) and modal slope (field 6) (178a4ca); deployed for Hig to try on existing comparisons, not yet browser-tested · LIDAR_COMPARE_PLAN.md, end
- 2026-12-14 · Terrain comparison: hillshade is its own layer (*Shade overlay*, `hs=<pct>`) over the *DEM visualization* (`sh` preset | slope | none); `sh=hillshade&op=N` reads as `sh=none&hs=N` (c8916c9) · LIDAR_COMPARE_PLAN.md, end
- 2026-12-07 · Homepage at `/` (`pages/home.html`: logo, tagline, one link and a sentence each for inventory, glaciers, lidar, monitoring) and `/contact/`; Contact link in the shared header, the `pages` footer, the `/lidar/` sidebar, the comparison toolbar (control id `contact`, hidden when embedded) and the audit page. Not linked from decks, `/models/<name>/`, the `/probability/<site>/` viewer or Django admin · CLAUDE.md URL map
- 2026-11-29 · `/models/buttressed-failure-style/`: a full-width Reset to defaults directly above the controls, desktop and phone (geomorph_sandbox a3f7298; 9d2d4d7). Hig tried it in dev · geomorph_sandbox docs/buttress.md
- 2026-11-28 · `/models/buttressed-failure-style/`: opens with the ice at the crest (equalized state); QR code of any view (`ui/qr.js`); phone layout keeps the small-multiple grid with controls below and ice/water fixed at the foot; Deglaciate removed (geomorph_sandbox 44f8c91; cf5e093, 624f8bb, a2d0028). Hig tried it in dev · geomorph_sandbox docs/buttress.md
- 2026-11-28 · `/models/` (new app `modelpages`): interactive sandbox models served as frozen folders published from geomorph_sandbox commits (`publish/to_site.py`); first `/models/buttressed-failure-style/` (geomorph_sandbox 4fc3bce), embeddable in decks with `?embed=1` (CSP frame-ancestors, the only framable pages); invariant 6d checks registry vs folders (d34d8ad, cf5e093). Hig tried it in dev · docs/MODELS.md
- 2026-11-27 · Drawing: a polygon or trace finishes on a quick double-click or Enter, not on a slow click near its first/last vertex; a newly drawn polygon keeps its selection between vertex drags; midpoint handles drag directly (`td_tweaks.js`, d267632). Tested with synthetic events against the library; Hig tried it in dev; the signed-in prod forms were not checked · docs/RECORDS.md
- 2026-11-25 · `/probability/` (new app): hosts hazard analyses built in the ProbHaz repository; first project `/probability/homer/`, unpublished (sign-in, data proxied from the private bucket) · docs/PROBABILITY.md
- 2026-11-25 · Susceptibility overlays purple (InSAR arm) instead of yellow-red, from recoloured `susc_*_purple` archives on R2 (50de5ee); DGGS row has a colour key; dark glow under every landslide dot, always on (975313d) · docs/OVERLAYS.md *Susceptibility*, docs/MAP_UI.md
- 2026-11-25 · Schaefer 2026 overlay restyled: hard yellow outline, no fill, dark casing (registry `style`) (60e668c) · docs/EXTERNAL_INVENTORIES.md
- 2026-11-25 · External inventory `usgs_schaefer2026` (Schaefer and others 2026, 239 PSInSAR outlines, zipped-shapefile fetch); several sources per record (`landslide_external_links`, `migrate_external_links` run on prod: 21 links), unlink, noted_by from their citation's first author, promotion starts from their outline, Link offers strong overlap first, Schaefer sets `insar_other` + cascade (cbc064e..a4dc4cc) · docs/EXTERNAL_INVENTORIES.md
- 2026-11-24 · Promotion text carries their id (+ DGGS OBJECTID) and their comment/citation, merged into ongoing_work; *Link to an existing record* in the mirrored-record popup; `backfill_promotion_text` applied on prod (21 records: 4 unstamped stamped by nearest point, 3 DGGS OBJECTID stamps corrected) (aca5194) · docs/EXTERNAL_INVENTORIES.md "Promotion"
- 2026-11-24 · /glaciers/: one video shown per framing (similar frames hidden, other look direction kept when mostly complete; 6ccedc8); Tyndall timelapse built (video 115) with 68 auto faces, after Hig moved its flow line onto the front · docs/GLACIERS.md "Similar frames", "Tyndall: the flow line has to cross the face"
- 2026-11-24 · /glaciers/: S1 auto faces live (source `s1auto`, 234 faces on Endicott, South Sawyer, Sitkagi), admin reject/restore, *Ice faces* switches, frame months for the Earth Engine videos, our South Sawyer + Sitkagi timelapses (videos 113, 114), year bar to the current year (ead84b5) · docs/GLACIERS.md "Ice faces from our S1 timelapses" › Start here
- 2026-11-23 · /glaciers/: S1 timelapses built from the archive (build.py, Endicott = video 112), month shown live, products, Left/Right frame stepping that loops (bd6618f, e40bfbc, 016e764) · docs/GLACIERS.md "Building S1 timelapses ourselves"
- 2026-11-21 · Ridge radius, ridge n, valley fall F as Cross-two-overlays axes, landslide-comparison hold lifted by Hig (7d208a9); hand-placed sounding points (251acb6, untested, data copy pending) · docs/ANALYSIS.md
- 2026-11-19 · Daymet precipitation + air temperature, overlays and analysis axes (76febe2); exploratory landform statistics, overlays only (6764ed9) · docs/PERMAFROST.md. Open: multi-size required-strength run stopped when Nunatak was unplugged, next steps atop tools/terrain/scoops/README.md
- 2026-11-16 · Inventory-tab explorer for the outside inventories ("Showing" switch; families, ring/size/fade, presets, their fields, review filter, spelling fold) · docs/EXTERNAL_INVENTORIES.md
- 2026-11-16 · Review of mirrored external records: shared categories (`+`), note, promoted read live; editors only; `migrate_external_review` per environment · docs/EXTERNAL_INVENTORIES.md
- 2026-11-14 · map.js split, round 4: `draw_ui.js`, `lidar_ui.js`, `scarp_ui.js`, `revise_ui.js`, `charts.js`; map.js is 333 KB. Start-up and opening each tool checked in Chrome on dev and prod; Hig tested after the deploy ("looks good", 2026-11-15) (eeb5f31) · docs/MAP_UI.md
- 2026-11-14 · map.js split, round 3: `trace_rasters.js`, `dist.js` (3e8ec3b; deployed on Hig's approval of the description, used by him on prod afterwards: "all looks good so far") · docs/MAP_UI.md
- 2026-11-14 · Trace-raster bake builds coarse zooms from child tiles (minutes, not hours, for a large upload); `deploy_ready` guard in the deploy line after a deploy killed a bake · docs/TRACE_RASTERS.md
- 2026-11-14 · map.js split, round 2: `photos.js`, `external_inv.js` (tested in dev by Hig); their state is now private behind `_photoShow` / `_photoOpenAt` / `_extEnsureRegistry` / `_extApplyOrDefer` · docs/MAP_UI.md
- 2026-11-14 · map.js split, round 1: `measure.js`, `opera_hist.js`, `export_ui.js`, `insar_ts.js` (tested in dev by Hig); InSAR tool no longer blanks when one pass has no coverage (ASF's 400 "no data" read as no coverage) · docs/MAP_UI.md, tools/jscheck/
- 2026-11-14 · Baked overlays (susceptibility, coherence, IceBoost, ITS_LIVE, Hugonnet) read from PMTiles on R2 (fad9b74); the five tile folders deleted from the droplet · docs/OVERLAYS.md
- 2026-11-14 · `check_invariants`, service probe + `/traffic/services/`, nightly `site_backup` to R2, local-only lidar manifest, autosave error logging, `/manage/new/` retired, Scoops tools committed with the row off (15186a4) · docs/OPERATIONS.md, docs/LIDAR.md
- 2026-11-14 · CLAUDE.md split into an index plus `docs/` (725b3c8)
- 2026-11-13 · Terrain comparison later rounds: re-order panes (09fcec9), QMS bases in the link (0af7cb2), `hc=1` (e4f502f), equal panes + JPEG (f2b7e33), saved comparisons (6c8dc13) · docs/LIDAR.md
- 2026-11-12 · Terrain comparison `/lidar/compare/` with profiles (7c93ea1, bf27a7c); `/lidar/` *Point cloud* link · docs/LIDAR.md, LIDAR_COMPARE_PLAN.md
- 2026-11-11 · Edit-form checks; Explore opens the record's view (069905e) · docs/RECORDS.md, docs/EXPLORER.md
- 2026-11-11 · Stereonet equal-area cells + aspect effect · docs/ANALYSIS.md
- 2026-11-10 · Slope-aspect stereonet (b3d1906) · docs/ANALYSIS.md
- 2026-11-08 · Fixed-scale slopes as analysis axes (c0ce02a) · docs/ANALYSIS.md
- 2026-11-07 · NASA susceptibility as an analysis axis (df9247b); stale-values-file fix (`DATA_V`) · docs/ANALYSIS.md
- 2026-11-06 · Homer 2019 + 2021 NCMP published (8a7a653); Kenai 2008 point cloud on R2 · tools/lidar/RESUME.md
- 2026-11-05 · NOAA chart basemap + NASA global susceptibility (9585f3d); erosion-rate overlays built and switched off · docs/OVERLAYS.md
- 2026-11-05 · Grand Plateau preliminary DSM, gated (64d2006); gated `_slope` pyramids closed to anonymous requests (c309b1c) · tools/lidar/RESUME.md
- 2026-11-01 · Overlay regrouping + slope at fixed scales (dfe53d2) · docs/PERMAFROST.md
- 2026-10-31 · Analysis panel: reviewed area + subsets (df4d19c..e0d93cb); drops resume mid-file (a400820) · docs/ANALYSIS.md, docs/FILES_DROPS_PHOTOS.md
- 2026-10-30 · Default views with restricted layers (806b024); shaded relief (30dd97f); ArcticDEM in profile/probe (bd1a6a9) · docs/MAP_UI.md, docs/OVERLAYS.md
- 2026-10-29 · Canadian layers: US / Canada Topo, BC Orthophoto, NRCan InSAR (4f4c5af, 9c504c2, 5a24b7d); emailed game cams · docs/OVERLAYS.md, docs/FILES_DROPS_PHOTOS.md
- 2026-10-26 · Edit-form fixes (c3232c0); imagery review history (0ec6b75) · docs/RECORDS.md, docs/MAP_UI.md
- 2026-10-19 · `/lidar/` links (`ce=`) and PNG export (9534b42, a43bf5c) · docs/LIDAR.md
- 2026-10-12 · Lake soundings · docs/TRACES.md
- 2026-10-11 · Landform traces (kinds, groups, group profile); the brush paints the map · docs/TRACES.md, docs/ANALYSIS.md
- 2026-10-10 · The analysis panel · docs/ANALYSIS.md
- 2026-10-09 · Permafrost overlays + Surface properties · docs/PERMAFROST.md
- 2026-10-05 · Photo drops · docs/FILES_DROPS_PHOTOS.md
- 2026-09-24 · External inventories; pointer policy (`ls_tools.js`) · docs/EXTERNAL_INVENTORIES.md, docs/MAP_UI.md

## Open threads

In no particular order.

- **Glaciers, 2026-12-26: *Create timelapse* from the map, Amalia Glacier
  (Chile).** The branch merged into `main` with everything below.
  Production plays two chosen builds, Amalia and the one west of Cook Inlet,
  from R2 `glaciers/s1_tiles_pub/` (`publish.py` adds more, no deploy); no
  Create button there (`GLACIER_BUILD_ON`, dev only: production has no worker).
  Still off, each on Hig's approval: the anchored Earth Engine videos as tiles
  (`/Volumes/Nunatak/glacier_s1_tiles/out_anchor`) and NISAR
  (`glacier_nisar/tiles/nisar/` to R2 `glaciers/nisar_tiles/`).
  docs/GLACIERS.md "Create timelapse".
- **Glaciers, 2026-11-30 (shutdown): NISAR layer + one playback tool,
  code merged 2026-12-26, tiles dev only.** NISAR L-band monthly timelapse as its own map layer
  (Malaspina lower lobe + Icy Bay track A164, Kachemak Bay A78; nine months
  each, Nov 2025-Nov 2026, Feb-May not yet on ASF; tiles on Nunatak
  `glacier_nisar/tiles/nisar/` and the main checkout's
  `data/glaciers/nisar_tiles/`, not on R2). Sensor select, skip missing
  scenes, exact pass dates, centrelines + outline switches in the URL
  (`cl`, `go`), and the single S1 videos replaced by the map timelapse
  (products kept via the footprint). Convergence not yet tried by Hig;
  open: S1 at 4 fps? Prod path (four approvals) and resume list:
  docs/GLACIERS.md "NISAR monthly timelapse" › Resume here. Sitkagi offset
  accepted for now.
- **Glaciers, 2026-11-29: Earth Engine exports anchored on the S1 archive,
  DEV ONLY, awaiting Hig's review.** anchor.py placed all 104 exports
  (99 shifts applied in the tiles, median 32 m, largest 425 m); recut tiles
  in `/Volumes/Nunatak/glacier_s1_tiles/out_anchor` and the main checkout's
  `data/glaciers/s1_tiles/` (dev :8004 serves it ahead of R2). Not on R2;
  prod placements (footprints, products, faces) untouched. Gates and
  numbers: docs/GLACIERS.md "Anchoring the Earth Engine exports on the archive".
  Then (2026-11-29): Sitkagi measured against Sentinel-2 and NISAR
  (GLACIERS.md "Where the radar puts the lagoon"): the PC RTC uses PlanetDEM
  (SRTM, 2000); scenes within a relative orbit agree to 1-8 m (per-scene
  registration not needed); ascending orbits 50 and 123 differ ~55 m, so
  mixed-orbit months (anchor.py's) blur; prod's Sitkagi faces sit ~110 m
  west of the shore, and a per-vertex height correction (SRTM h / tan 36
  deg + ~20 m) brings them to ~0. Correction not built: Hig may move to
  single-view builds. Alt look direction now switches (dev).
- **After the 2026-12-14 outage** (droplet off at the provider, back
  2026-12-15 01:29 UTC; docs/OPERATIONS.md "When the whole site is
  unreachable"). Three things not done: the droplet's root disk stood at 96%
  (3.2 GB free of 78 GB) after the boot, below the ~5 GB the notes assume, and
  nobody has looked at what grew; whether a nightly R2 backup was skipped is
  unknown (the backup log carries no timestamps); and there is no uptime
  check from outside the droplet, which is the only kind that would have
  reported this.

- **InSAR categorisation needs restructuring (Hig, 2026-11-24).** The
  per-study InSAR columns (`insar_schaefer` = Schaefer's earlier Prince
  William Sound work, `insar_kim`, `insar_opera`, `insar_other`, OR-merged
  into `insar_creep` by derived.py) were built for a few studies; InSAR
  inventories are multiplying (Schaefer 2026 southern Alaska PSInSAR, NRCan
  via Canada's `deformation_insar_data`, our OPERA/NRCan overlays). For now a
  record promoted from or linked to Schaefer 2026 gets `insar_other = True`
  (registry `set` rule, docs/EXTERNAL_INVENTORIES.md). To design: a structure
  that scales with sources (e.g. a per-source InSAR observation table with
  study, sensor, period, rate, confidence) feeding `insar_creep`, plus what
  happens to the existing columns, the class rule's dependants and the
  methods page.
- **Glaciers work stream, 2026-11-24: S1 timelapses and auto faces LIVE,
  nothing in flight.** Worktree `landslidescience-glaciers` (branch
  `glaciers`, dev :8004) = main = prod at ead84b5 plus docs. Start at
  docs/GLACIERS.md, "Ice faces from our S1 timelapses" › *Start here*
  (recipe for a new glacier, the rules, what is open), then GLACIERS_PLAN.md
  §3. Work dirs: `/Volumes/Nunatak/glacier_s1_build/NAME/` (stacks, faces,
  review images), staging in the main checkout's `data/glaciers/s1_build/`.
  Dev-only data: prod's Dawes lines 2164–2203 copied into dev (same ids) for
  testing; dev's video ids differ from prod's. Next, by Hig's lead: run more
  glaciers; Endicott's three misses; maybe a placement nudge for videos.
- **Where the 2026-11-14 session stopped (nothing in flight).** main =
  origin/main = droplet at eeb5f31, apart from docs-only commits after it;
  the only uncommitted file is the local-only Nunatak mount line in
  `docker-compose.override.yml`, which stays uncommitted. Hig's stated next
  topic: back to the **terrain comparison** (`/lidar/compare/`; decisions and
  measurements in LIDAR_COMPARE_PLAN.md §10–11; not built: server-side
  sheets, publish/branch, the `lidar_scene.js` extraction, a shading worker
  pool; on prod, profiles / shared QMS bases / `hc=1` / JPEG export and the
  first *Submit* of a saved comparison are still untried, see the checklist).
- **S1 videos placed from their content — LIVE 2026-11-22** (22be63d;
  docs/GLACIERS.md, "Placing S1 timelapses from their content"). 71 of the
  76 site videos have a footprint box + five products on prod
  (`glacier_videos.georef`, `migrate_glaciers` run, 355 WebPs / 142 MB in
  `data/glacier_videos/georef/`, droplet 5.4 GB free after). Placed videos
  no longer show their path dot. Not placed: Grand Pacific "Ferris", Knik
  3b7679, both Agassiz, Bering East (Hig to give centres with the locator).
  Work dir `/Volumes/Nunatak/glacier_s1_georef/` (accepted.txt = the
  eye-checked list; review_skip_v2.txt the five). Strong candidates
  (`cand_batch.py cand/strong.json`): 11 of 18 placed and LIVE the same
  day, placed BEFORE import, so they went in without Drive: the local mp4s
  (sha1(drive id)[:16] names) + WebPs rsynced, rows inserted from
  `data/glaciers/s1_georef/cand_dev_rows.json` (added_by 's1 georef
  candidate'), then `s1_videos georef cand_georef.json`. Prod: 87 s1
  videos, 82 placed, 4.9 GB free. Open: 34 videos need a centre from Hig
  (review page's "Needs a centre" view saves `center` [lat, lon] +
  `center_text`, `loc_note` in its `decisions` docs; 5 site, 7 missed, 22
  not searched): rerun match2 + fine with that as the anchor.
  Same day, later: 28 placed from Hig's centres (`cand_batch.py --tag _c
  --centre`; work in `cand/centres*.json`, `cand/rows_c.json`, products in
  `cand/web_c/`): 24 on PROD (105 s1 videos, 100 placed, 4.7 GB free), the
  last 4 (McCarthy, Oily Lake, Lowell, Lituya Deltas) in dev only
  (`cand/rows_4.json` + `georef_4.json`), waiting for Hig. Alsek Lake needed
  `match2 --flat-water` (3DEP holds the lake at 24 m); Lowell (Yukon) needed
  fine.py's Mapterhorn zoom fallback. Not placed: both Caetani (Agassiz) and
  12 not yet given a centre.
- **S1 timelapse import — first batch LIVE 2026-11-21** (docs/GLACIERS.md,
  last section). Drive's quota had reset; the page's decisions were
  re-exported (20: 16 approved, 3 assigned, 1 rejected) and all 19 imported
  on prod, 0 failed (log `data/glaciers/s1_review/import_20261121.log` on the
  droplet; the 2026-11-20 manifest/decisions kept beside it as
  `*.2026-11-20.json`). Second batch the same evening: 44 more, 0 failed
  (`import_20261121b.log`; inputs before it kept as `*.2026-11-21a.json`);
  prod now has 76 `s1` videos and 5.6 GB free on the droplet, so the next
  batches need a look at disk first. Columbia3 sits on Columbia's lowest leg
  (Hig to say whether it moves up the east arm). Picking a leg on the page:
  paste a /glaciers/ URL centred on the leg (`map=z/lat/lon`); the import does
  not read it yet, so such videos are moved by hand after the run. Hig's placements after
  the run: Land lobe moved one leg up Columbia's east arm (line 416, 0.58–0.70;
  retreat), Baird Middle one leg up the Baird trunk (455, 0.64–0.81); Alsek and
  both Brady videos stay where the import put them. The review page now sorts
  groups by how sure the match is (strong / one thing to check / guessed / not
  placed; `tierOf` in its index.html, kept in the main checkout's
  `data/glaciers/s1_review/page/`). The rest of the folder (~125 videos) is unreviewed; the same
  steps bring in the next batch (reruns skip what is already in). The 93
  videos without a gap read keep the interim rule (40+ missing months = gap);
  do not re-run `gap` over the folder (it spends the quota).
- *(Superseded by the 2026-11-24 glaciers entry above; kept for the
  history of how prod was loaded.)* **`/glaciers/` — DEPLOYED 2026-11-18, then SET ASIDE by Hig the same
  day** (3ad1851, e65bb2b, 0a35193, 654a8bf; prod is at 654a8bf). Nothing
  of this work is uncommitted or undeployed. **To resume, start here:**
  (1) **prod is the working copy** (Hig, 2026-11-20: 352 flow lines, 9
  faces there that day). **Dev refreshed from prod 2026-11-20** (Hig's
  permission): `glacier_lines`, `glacier_videos`, `glacier_video_anchors`
  COPYed from prod in one transaction, sequences set, counts and row md5s
  matched before commit; the mirror tables already agreed (same counts and
  fetch times); `data/glacier_videos/` rsynced. Dev's pre-refresh tables
  are kept in the main checkout's `data/glaciers/dev_backup_20261120/`. The
  ordered next-work list is now GLACIERS_PLAN.md §3, which supersedes items
  2–3 here; first on it is plotting GLIMS outline crossings, which is why
  Portage (17 GLIMS outlines, no terminus-line source) plots one face;
  (2) the unbuilt list: pin-a-face control, consensus face series,
  elevation as the plot axis, cross-glacier joins, split-line and
  simplify-line buttons, loading network lines by map view, byte ranges
  for Planet mp4s, a retry for a failed Drive fetch; (3) `GLACIERS_PLAN.md`
  still describes the pre-network plan and wants rewriting round the
  network, with two questions open for Hig: which DEMs to trust before
  2000, and what "consensus" means for faces; (4) unlinked glaciers Hig was
  told about and did not ask for: RGI 01-13322 beside Guyot, three small
  ones by Tyndall; (5) the 60 Grotto-labelled faces that project onto
  Moraine/Apron (Hig has since made it a distributary, line 113).
  654a8bf: a video still being copied becomes playable without a reload
  (tested in dev with a stand-in row, not with a real fetch on prod). Reference maps tab, face tracing, shared date reader,
  metric along-line positions, distributaries, one-line face projection,
  videos on segments (Planet, uploaded or Drive-linked Sentinel-1): the
  dated sections at the end of docs/GLACIERS.md. **How prod was loaded:**
  not by the fetch commands. The tables were created from
  `migrate_glaciers --dry-run` and every glacier table was streamed from
  dev with COPY (glaciers, glacier_obs, glacier_centerlines,
  glacier_sources, glacier_lines, glacier_videos, glacier_video_anchors);
  counts and content checksums matched, id sequences were advanced,
  `rebuild` on prod left the network unchanged. So prod holds exactly what
  dev held that night, including Hig's Icy Bay network (89 flow lines, 8
  faces, 2 videos). `data/glaciers/sources/`, `data/glacier_videos/` and the
  Planet mp4 were rsynced; `glac_cover_mask` / `glac_debris_mask` are on R2.
  **From here dev and prod diverge:** edits made on one are not on the
  other. A refetch on prod (`fetch_glacier_source`) is still possible and
  untested there. **Not tried on prod:** adopting a glacier, tracing a
  face, uploading a video (gunicorn's 30 s window against a large file),
  archiving a new Planet story from this page. Planet mp4s
  (`/inventory/planet/`) still have no byte-range support; uploaded videos
  do. Dev-only leftovers: one extra vertex on Grotto's line at 60 % from a
  fork test (copied to prod with the line; shape unchanged).
- **`/glaciers/` generalised; retreat histories, phases 0–2 — built in dev
  2026-11-16, tried by Hig in dev, committed and pushed 2026-11-17, NOT
  deployed (prod needs the data steps below first).** Plan and
  decisions: `GLACIERS_PLAN.md`; plumbing: docs/GLACIERS.md. The page is now
  a glacier browser (Retreat / Flow / Layers tabs); the tracer engine moved
  to `gl_tracers.js` and loads on first use. Dev PostGIS holds RGI 7.0
  (27,509 glaciers) and four mirrored extent sources (79,372 rows, about
  1 GB). To ship: push; on prod `migrate_glaciers`, `fetch_glacier_source
  rgi7`, then `--all` (rsync `data/glaciers/sources/` first; the GLIMS fetch
  takes about 15 minutes and reads glims.org from the droplet); push
  `glac_cover_mask.pmtiles` and `glac_debris_mask.pmtiles` to R2 overlays.
  Also on prod for the network: `fetch_glacier_source centerlines` (needs
  `rgi7_centerlines.geojsonl` in the rsync). **Same day, Hig refocused**
  (GLACIERS_PLAN.md §1): calving-face position, then surface elevation, along a
  river-like flow network; area is low priority. Built in dev: the network
  editor, adopt / draft / import, and the distance-time plot. Dev holds the
  four Icy Bay glaciers adopted (80 lines) plus four drafted former-bed lines
  (ids 12, 25, 38, 84); Icy Bay / Taan Fiord is Hig's first exploration, to
  be extended by hand to the historic faces. After Hig's first try: joins
  are shared coordinates with snapping, end-to-end lines fuse, drawing is
  explicit (＋ buttons), Delete removes the active vertex (shared scarps.js,
  so `/lidar/` and the inventory pencil gain it), drafts are binned and
  smoothed. Dev now: 81 flow lines, outlets = Guyot 11, Tyndall 24, Tsaa 37,
  Yahtse 83 (Hig's edited draft, fused), and stray manual line 85 (Hig's,
  left alone). Not built: the control to pin a
  face, joining across glaciers by ITS_LIVE, elevation as the y axis.
  **2026-11-17 (deployed 2026-11-18, see above):** Reference maps tab (basemap cards,
  lidar, uploads / Sentinel via the inventory's modules) and the
  face-tracing block (docs/GLACIERS.md, last section). Not checked by
  hand: an uploaded or Sentinel image switched on in `/glaciers/`, a
  basemap switch with lidar on, `/inventory/` after the shared basemap
  card and `floorLayer` edits.
  Still `noindex`. Superseded next step: phase 3 (length and area series; G10040 carries an
  RGI 6 id and a per-year area) and phase 4, the consensus layer admins
  improve (Hig's D1). Loose: only 661 glaciers are named; 82 Glacier Bay
  lines and 5,202 GLIMS outlines match no glacier; `cascade` and
  `moraine_apron` NSIDC-0634 files want a look.
- **Embeds and control subsets** (`/lidar/compare/` deployed 2026-11-22,
  c49ada0; **`/inventory/` built 2026-11-22, dev only, uncommitted**): `ui=`
  control ids + *Reader's controls* picker, `?embed=1` (framable, signed
  out), deck protocol. Comparison design in docs/LIDAR.md (end of the
  terrain comparison section); the inventory's in docs/MAP_UI.md (*Embeds
  and control subsets*), which lists what the first pass leaves out. The
  deck's brief is `inventory/DECK_EMBED.md` (committed 2026-11-28). Test page:
  `~/Claude_projects/Presentation/tools/serve.py` then
  `http://127.0.0.1:8792/tools/embed_test.html?src=http://localhost:8001/inventory/?embed=1`.
  Checked in a browser on dev: embed page, a pared-down `ui=`, deck steps
  there and back in a same-origin test frame, the picker. Not checked: the
  Presentation tool itself, a cross-site frame, a hidden frame, a projector.
- **Terrain comparison: landslides + baked overlays** (tested by Hig in dev,
  deployed 2026-11-16): `ls=1` / `ov=` on `/lidar/compare/`, `/inventory/`
  links in the paste box; the shared overlay rows and landslide layers moved
  out of `map.js` (LIDAR_COMPARE_PLAN.md round 10). Not done: OPERA / NRCan /
  DIST / geology / relief / contours on compare, clicking a landslide,
  `/inventory/<slug>/` links, inventory filters.
- **map.js split, paused after round 4** (609 KB → 333 KB, 13 files out).
  Next is the overlay framework (registry and source defs first, sidebar UI
  second), then stop: the wiper, basemaps, URL-state table, filters, detail
  panel and click handling stay. Method, tools and the three rules the last
  round added: docs/MAP_UI.md and `tools/jscheck/README.md`. Before any
  deploy that touches these files: `verify.sh`, `order.py`, `check_invariants`.
- **Deploys and bakes.** The deploy line runs `deploy_ready --wait 30`
  (CLAUDE.md). Known blind spot: for 30 min after a restart that killed a
  bake it still reports that bake as running (it cannot tell a dead thread
  from a live one); `rebuild_trace_rasters --stalled` clears it. A scratch
  log `data/rebake-9.log` on the droplet can be deleted.

- **Edit-form follow-ups (2026-11-11).** Prod records the year-text check
  will catch on their next edit (read-only survey of 256 dated records: 212
  already agree, 42 will show the "dates do not constrain" warning):
  *Caribou Divide 2001* (1166: "Modern" with both dates in 2001) is refused
  on its next full save until year text reads 2001, and the banner says so;
  *Chitna Creek A Holocene* (1174: "Holocene", `date_min` 1979) gets the
  amber Holocene warning but saves; *Jan Mayan 2024* (1504: blank) is filled
  with 2024 on its next save. An autosave on dev 1490 returned 500 at 03:13
  that day from the catch-all in `manage_edit_field`, which logs nothing, so
  the field and cause are unknown (the catch-all now logs the traceback, field and user: 2026-11-14, in dev).
  Dev 1490's `updated_at` and audit row were stamped by a diagnostic POST
  (dates written then cleared, both NULL again). Unanswered offers: a
  "Saved" notice after the edit page's own reload; grid-north aspect in the
  x-y panel and aspect overlay; the analysis panel `draw()` canvas ordering;
  `docker builder prune` on the droplet. Pre-existing on prod: console
  "Style is not done loading" from `ensurePendingLayers`.

- **Homer 2019 + 2021 NCMP green lidar, and point clouds on R2**
  (2026-11-06). `homer_2019_ncmp` and `homer_2021_ncmp` are **published**
  (8a7a653; 50 public surveys). Point clouds have a registry
  (`tools/lidar/points.json`), a tool (`points_publish.py`) and a bucket
  layout (`points/<survey>/<rev>/`); Kenai 2008 r1 (our ground
  classification, 67 GiB, 3,110 tiles) is the one test upload — **done and
  verified 2026-11-06 23:22**, public at
  `lidar.landslidescience.org/points/kenai_2008/`. The `/lidar/` *Point
  cloud* link and its Methods paragraph **shipped 2026-11-12** with the
  terrain comparison (Hig approved); the prod catalogue is rebuilt with
  `points_url` per the recipe in `tools/lidar/RESUME.md`. Hig's rule: link a cloud an agency already
  serves well, do not copy it; nothing beyond Kenai 2008 until the layout is
  judged; Grewingk waits on the reclassification work. State and commands:
  the last entry of `tools/lidar/RESUME.md`.

- **NOAA's chart server fails about 1 request in 20** (measured 2026-11-05:
  4 of 72 tiles at 6 in flight came back as an HTML "ArcGIS Web Adaptor:
  Could not access any server machines" page with status 200 and no CORS
  header, which the browser reports as a failed fetch). MapLibre does not
  retry, so the chart shows an occasional missing tile until the map moves.
  Not fixed: a retrying `addProtocol` loader in `basemaps.js` (like `reproj`)
  is the obvious route; a proxy would cost droplet disk and gunicorn time.
- **Overlay regrouping + fixed-scale slope shipped** (2026-11-01, dfe53d2; R2
  synced, not yet drawn in a browser on prod). The old `sp_slope` archive stays
  on R2 until Hig says to remove it. Coverage stops at the Alaska border, so the
  Canadian side of St. Elias is blank until coverage grows.
- **Required strength from topography (Scoops3D rebuild), exploratory,
  committed 2026-11-14 with its overlay row switched off (`CREQ_ACTIVE` in
  `map.js`; Hig: fine for it to be public, harmonise when work resumes)** (2026-11-01..05): `tools/terrain/scoops/` plus a dev-only
  overlay row `sp-creq-20-200`. State, results and held decisions:
  [tools/terrain/scoops/README.md](../tools/terrain/scoops/README.md). **No
  comparison with landslide mapping until Hig lifts that.**
- **Grand Plateau 2026 preliminary DSM is on prod, gated** (2026-11-05,
  64d2006): `grand_plateau_sfm_2026_prelim` from the drop `z2udka3Z6dGU`,
  z9-17, pyramids on the droplet only, no COG there (dead download link,
  accepted). Hig looked at it after the deploy: "this looks good"
  (2026-11-05). Nothing further is owed on it. The final
  NPS release (winter 2026-27) is to be a new public entry, with this one
  retired and its 1 GB removed from the droplet. Same day (c309b1c): the
  `_slope` pyramids of gated surveys had been open to anonymous requests;
  now gated. Details: the last entry of `tools/lidar/RESUME.md`.
- **Droplet disk**: 12 GB free of 78 (85%) on 2026-11-14, after a Docker
  build-cache prune (3.5 GB) and moving five tile trees to R2 (2.3 GB).
  What is left: the monitoring stack's Timescale database 29 GB (the other
  repo), Docker images 18.5 GB, `/var/log/journal` 2.9 GB (a vacuum to
  500 MB freed nothing: the files are active, not archived), and this site's
  `data/` ~10 GB: gated lidar 4.8, field photos 1.5, planet_stories 0.7,
  quantities 0.5, glaciers 0.5, trace_tiles 0.4, opera cache 0.3,
  permafrost 0.25.
- **Leftovers of the tile move**: the `/tiles/susc|coherence|iceboost|itslive|hugonnet/`
  routes and views in `landslidescience/urls.py` serve nothing now and can
  go; so can the `CREATE` branches in `terra_draw.js` / `_polygon_map.html`
  (the retired `/manage/new/` page). The dev trees under `data/*_tiles/`
  are the only tile-tree copies left (the archives on R2 hold the same bytes).
- **Shaded relief / ArcticDEM follow-ons, deferred** (not to start
  unprompted): bake the 2 m ArcticDEM ourselves; deeper Mapterhorn zooms
  outside Alaska; ArcticDEM through the tile Worker. The PGC service gives
  flat grey, blocky shading at low zoom (z5): that is display quality, not
  speed. Hig accepted it.

- **Tatonduk River C (prod id 1575) is hidden from the map** because its
  class is a bare `Catastrophic`: full size, 2018, creep not evaluated.
  That label is not in map.js `CLASS_ORDER`. The fix for this record is
  to tick *creep evaluated* in prod by hand. **Tatonduk River B 2024**
  has a `body` polygon on a catastrophic record and should be `source`.
  Still undecided (Hig deferred it): whether the rule should return
  NULL/magenta instead of bare `Catastrophic` (and `Slow Cryptic`), or
  map.js should get a fallback for unknown labels.
- **Review history loose ends**: floating panels covering the map are
  ignored; reviewer and since are not in the URL; there is no pause
  switch. ~40 of Hig's dev review rows were deleted by a test cleanup on
  2026-10-26 (no backup); dev history restarts from then.

- **`/lidar/` loose ends from 2026-10-19.** (1) Switching surveys
  mid-session can still drop the camera: every terrain rebuild resets the
  centre elevation and only a link's camera is held. (2) The DemShade
  package's `trackTerrainCenter` `relativeThreshold` reads
  `getFreeCameraOptions`, absent in MapLibre 5.24, so it is stuck at its
  0.5 m fallback. (3) The package's URL-keyed tile cache hands a second map
  a buffer already transferred to the first map's worker — worked around in
  the export with `&export=1`; worth raising with the package owner (shared
  with trailgeek). (4) Export: no legend, HTML markers (A/A′, go-to ring)
  missing, scale bar off by default when pitched; the export engine's
  polling-for-done change was not re-tested on `/inventory/`'s export.

- **A corrected online copy of the Portage drop.** The time-corrected,
  stamped frames exist only on Nunatak. Hig's call (2026-10-06): a second
  drop holding them (pushed with rclone, rows via `drops_reconcile`) is the
  right shape, and it is **on hold**. Viewing stays login-gated, decided the
  same day.

- **The generalised analysis tool, phase 3 — parked 2026-10-11 to move to
  another topic.** Phases 1–2 of [ANALYSIS_TOOL_PLAN.md](../ANALYSIS_TOOL_PLAN.md)
  were built, reviewed in four passes and deployed 2026-10-10; the painting
  brush (phase 3's first piece) deployed 2026-10-11. **The agreed next
  step is the sample shapes**: a landslide's own polygon as the sample
  first ("what does this slide's ground look like in these axes?" — the
  cheapest and most useful), then the current view (which folds the OPERA
  panel in as "sample = view"), then a drawn polygon; it means generalising
  `LSSample` from a circle to a shape, a polygon form of
  `api/analysis/sample/` (shapely is in the container), the 60 m reader
  testing inside-polygon, and a URL form per shape. After that: value
  archives for coherence / ITS_LIVE (which would let them paint), dh/dt +
  IceBoost warped onto one grid, and two findings parked on the way — the
  MAAT/MAGT ramp is white at 0 °C (invisible over the Blank White basemap;
  RdYlBu would need four archives re-baked) and aspect below 1° of slope
  piles up at 45° multiples (HAZARDS §Raster sources).
- **Rule-based derivation from mirrored inventories.** Promotion today seeds
  provenance and two fields, then the editor types the rest. `external.py`'s
  docstring anticipates a `derive` step with per-field rules (how to read
  their movement category, their size class, their timing). Bulk adoption is
  deliberately absent and should stay a decision, not a default.
- **Induction Phase 2–3** (supersede/merge UI for `block`/`review`
  collisions) — see *Induction safety & collision detection*.
- **Transient-overlay Escape stack.** The photo lightbox and the draw-choice
  menu still keep their own Escape listeners outside `ls_tools.js`; they are
  modal overlays rather than tools, and want a small stack of their own.
- **`/lidar/` now loads `ls_tools.js`** (2026-10-11, for the landform trace
  tool — its first pointer tool; tool group top-right). The profile and the
  Alt-click probe are the obvious next tools there; they register with the
  same dispatcher rather than growing a policy of their own.
- **Landform traces, deployed 2026-10-11** (with the group profile and the
  shared profile chart; first group on prod: Moosehorn-Seldovia moraines,
  15 traces copied from dev): the
  scarp table generalised to every traced line (`kind`: scarp, moraine
  crest, trimline, strandline, lineament; `traced_on`; named groups, one
  per trace, with a GeoJSON download each), traced on `/lidar/`.
  First use: Pleistocene moraines. See *Landform traces* below. Open: a
  profile along a trace; `/glaciers/` reading the traces as a reference
  layer; whether tracing other kinds on `/inventory/` is wanted.
- **Self-host the NRCan InSAR mosaics — deferred (Hig, 2026-10-29).**
  The NRCan overlay shows only the ascending mosaic, pre-coloured, from
  their WMS. Hig wants the data hosted here eventually; the plan is in
  *NRCan InSAR velocity overlay* below. Not started.
- **trailgeek.org** is a sister site that copies four of this repo's files
  by a pinned sync and reads the lidar catalogue; its own trace editor and
  3D are richer than ours. Its open ask of this repo: adopt `dem_stack.js`
  in `/lidar/`. Relationship and rules: WORKSTREAMS.md *Sister sites*.

## Known bugs left alone

**Two pre-existing bugs found 2026-09-24 and deliberately left alone**, so
nobody rediscovers them as regressions:

- The wiper's second map adds `survey-circles-label` and `insar-click-label`
  without a style `glyphs` property, logging two console errors whenever the
  wiper is enabled.
- Double-clicking a landslide emits `landslide_open` three times (the
  default-view path re-renders the panel). Analytics counts are inflated for
  double-clicked records.
