# Lidar hosting — state of play (2026-09-20)

> Hosting is one of two streams under `tools/lidar/`. The other, topobathy
> compositing (`topobathy/`, `composite.py`, `grid_bathy.py`, `mask_tool/`,
> `composites/`, `TOPOBATHY_PLAN.md`), lives on branch
> `topobathy-compositing` in its own worktree. See `../../WORKSTREAMS.md`
> for the split and the boundary rules.

**50 public surveys on production**, 7 gated, all archive COGs in Cloudflare R2
behind `lidar.landslidescience.org/cog/<id>.tif`. `/lidar/audit/` is the live
answer to "where is everything" — it checks the four seams (built / on R2 / in
the catalogue / what the gate does) and is the thing to read first, not this
file.

**Bathymetry is now part of the collection**, which is what the 2026-09-08
version of this file said to design for. Three multibeam surveys and two sonar
sets are in: Lituya Bay 2025 (NOAA H14228), Resurrection Bay 2016 (F00683) and
2024 (E01001), Kachemak 2008-09, and Grewingk Lake 2023 (gated).

## Reading a BAG: use MODE=INTERPOLATED

Variable-resolution BAGs extracted with the obvious `MODE=RESAMPLED_GRID` come
back **full of holes**. That mode samples refinement NODES, so wherever a
supergrid's refinement is coarser than the cell you asked for, the cells
between nodes are empty. It cost **92% of Resurrection Bay 2024** (4.3 km2
recovered instead of 33.7) and **38% of Lituya 2025** (29.0 instead of 46.7) —
the latter already published, and visible only at native zoom, because
overviews average the lattice away. Compare the extraction's valid fraction
against the BAG's own low-resolution supergrid view before trusting it.

Fixed-resolution BAG deliveries (F00683 ships 1/2/4/8/16 m bands) stack
finest-on-top in one VRT with `-resolution highest`, and the VRT must read
**bilinear**: 63% of that survey's sounded area is genuinely 16 m, and nearest
replicates each cell into 256 identical metre cells — 61.5% of cells in a test
window had exactly zero gradient. Bilinear drops that to 0.3% and cannot
overshoot into pits the soundings do not contain, which cubic can.

## MLLW -> NAVD88, when nothing published will tell you

Every BAG is MLLW; the collection is NAVD88. Routes, in order of preference:

1. **The tide station's own bench mark.** A mark's height above MLLW is on the
   CO-OPS bench mark sheet; the same mark's NAVD88 height is on its NGS
   datasheet. Same disk, two datums, subtract. This is how Seward was settled
   (-0.118 m) after everything else failed. CO-OPS only prints a NAVD88 row
   when **two or more** marks have NGS elevations, so the tie often exists
   while the summary says nothing.
2. **A topobathy (green lidar) survey.** Spans land and shallow seabed, so it
   overlaps multibeam by millions of cells — how Kachemak got -1.38 m.
   Topographic lidar does NOT work: it stops at the waterline, above the
   sonar's shallowest return, so they share no surface (checked at Seward).
3. **BlueTopo.** Carries the same soundings already in NAVD88, so differencing
   it against the BAG gives the separation — how Lituya got -0.513 m. Only
   works in Southeast: BlueTopo's Alaska coverage stops at -138 deg, and so
   does VDatum's (three regions, all Southeast). That is not a coincidence —
   BlueTopo can only publish NAVD88 where a tidal grid exists.
4. VDatum's web API **cannot** do it in Alaska (circular frame requirements),
   and PROJ offers only a no-shift "ballpark" operation that would silently
   assert MLLW = NAVD88.

Watch the units: CO-OPS datums are in **feet** at these stations.

## Changing a datum on a built dataset

`vertical_shift_m` is stamped into the archive COG, and `build_archive` stops
if the manifest disagrees with the stamp. Before that guard, editing the shift
regenerated every tile from the **stale archive** and reported success — caught
only because a second survey covered the same seabed.

## State

| Thing | Where | Status |
|---|---|---|
| Code | `main` | GitHub, droplet, local in sync |
| Public surveys | R2 `pmtiles/`; a local copy in `data/lidar/pmtiles/` is optional | `/lidar/audit/` has the count |
| Gated surveys | droplet `data/lidar/{pmtiles,cog}/` only — **never** R2 | 6 (Corax x4, Lituya 2023, Grewingk sonar) |
| Catalogue | `data/lidar/catalog.geojson` | build with `--verify-r2` for anything going to prod |
| Archive COGs | R2 `cog/` + `/Volumes/Nunatak/lidar_build/cog/` | a local copy is optional for `make_catalog.py` |
| Built, NOT published | (none as of 2026-09-27) | — |
| Paused InSAR kinematics | branch `insar-kinematics` | dev-only |

Tag `archive/main-2026-09-06-kinematics-plus-lidar` marks what `main` looked
like before it was rebuilt from `origin/main` (kinematics + a duplicate lidar
commit). The rebased `insar-kinematics` tree differs from it only by the
IceBridge guard, the manifest additions, and docs.

## Datasets added 2026-09-06

- **matanuska_2011** — Mat-Su Borough 2011, 9 ft posts, State Plane zone 4 in
  US survey feet, elevations in feet → metres on ingest. Checked against
  `matsu_2019` at Palmer airport / Sutton / Chickaloon: 70.78/137.04/414.87 m
  vs 70.94/137.17/415.10 m. Tiles decode to within 0.25 m of the COG at z15.
- **seward_2023** — compound CRS NAD83(2011)/UTM 6N + NAVD88, 0.5 m, arrives as
  a COG so the archive stage copies. Tiles decode to within 0.1 m of the COG at
  z17, ~1 m at z14 (average-resampled 9.5 m cells, expected).

## Known gaps

- **Archives on R2.** Public URL `https://lidar.landslidescience.org/cog/<id>.tif`
  (bucket custom domain, Cloudflare CDN, CORS on the bucket). `/lidar/cog/` in
  Django 302s there unless a local copy is mounted. No login gate: the droplet
  never touches the bytes. Credentials in `~/.r2.env`, never in the repo.
  **Cloudflare edge, >512 MB objects:** without a cache rule, the first ranged
  request at an edge triggers a cache-fill attempt that fails and returns a
  **200 full body** (a `/vsicurl` open would pull the whole file); later
  requests get 206. Hig's Cache Rule (host `lidar.landslidescience.org`, path
  `/cog/` → Bypass cache, 2026-09-08; `/pmtiles/` added 2026-09-11,
  `/permafrost_build/` 2026-10-31) fixes it — verified against a fresh
  700 MB object, first request 206 / `cf-cache-status: DYNAMIC`. Re-verify the
  same way if the rule changes; an already-requested object will not reproduce
  the fault.
- **Droplet disk: 9.3 GB free before the PMTiles move (2026-09-11)**; deleting the
  droplet copies frees 7.3 GB. Uploads run from the Mac with rclone reading
  `~/.r2.env` through `RCLONE_CONFIG_R2_*` env vars (no config file;
  `RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true` because the token cannot create
  buckets) at ~1.5 MB/s. The next big survey (one rclone
  command plus a catalog URL change) or a bigger droplet.
- Automation cannot see a rendered MapLibre page (hidden tab pauses
  `requestAnimationFrame`; headless Chrome hangs on WebGL — see the note in
  `dem_shade.js`), so every visual check is Hig's. Hig confirmed the wiper
  right pane and the 3D context on 2026-09-07.

## Re-deploying data

The upload is resumable — rerun it and rsync skips finished files and continues
partial ones. Run it detached so a laptop restart doesn't kill it:

```bash
cd ~/Claude_projects/landslidescience
nohup rsync -av --partial --exclude 'cog/' \
  data/lidar/ root@143.198.140.54:/opt/landslidescience/data/lidar/ \
  > /tmp/lidar_rsync.log 2>&1 &
```

Code deploys the usual way (`git push`, then on the droplet `git pull` +
compose `build` + `up -d --force-recreate`). Verify:

```bash
curl -sI https://landslidescience.org/lidar/catalog.geojson
curl -sI -H 'Range: bytes=0-999' \
  https://landslidescience.org/lidar/pmtiles/homer_2019.pmtiles   # expect 206
```

## Rebuilding

```bash
# needs Homebrew GDAL >= 3.11 and pmtiles; NOT the QGIS-LTR bundle (3.3)
brew install gdal pmtiles
env -u PROJ_LIB -u PROJ_DATA python tools/lidar/build_lidar.py --list
env -u PROJ_LIB -u PROJ_DATA python tools/lidar/build_lidar.py <id> --stage all
env -u PROJ_LIB -u PROJ_DATA python tools/lidar/make_catalog.py

# For anything going to PRODUCTION, verify the bytes are actually on the
# bucket -- this is what stops a catalogue advertising a pmtiles_url that
# 404s (shipped once, 2026-09-19, caught on the post-deploy check):
env -u PROJ_LIB -u PROJ_DATA python tools/lidar/make_catalog.py \
    --verify-r2 --out /tmp/catalog_prod.geojson

# For DEV, point at the local routes so unpublished surveys resolve:
env -u PROJ_LIB -u PROJ_DATA \
  LIDAR_PMTILES_PUBLIC_BASE=/lidar/pmtiles LIDAR_COG_PUBLIC_BASE=/lidar/cog \
  python tools/lidar/make_catalog.py

# Gated companion catalogue (droplet routes; gated bytes never reach R2):
env -u PROJ_LIB -u PROJ_DATA \
  LIDAR_PMTILES_PUBLIC_BASE=/lidar/pmtiles LIDAR_COG_PUBLIC_BASE=/lidar/cog \
  python tools/lidar/make_catalog.py --gated-only \
    --out data/lidar/catalog-gated.geojson
```

Always strip `PROJ_LIB`: a QGIS-bundled PROJ leaking into another GDAL makes it
write an `ENGCRS` with an empty datum, which then fails much later with an
unrelated-looking "cannot find coordinate operations" error.

`build_lidar.py` reads `datasets.json` once at startup, but only when the
dataset is looked up — do not `git checkout`/`reset` the manifest out from
under a queued build (that is how the first Seward attempt died with
"unknown dataset").

## Tiled deliveries (USGS 3DEP style)

A survey that arrives as hundreds of 1 km tiles is built from the ORIGINAL
tiles, never from a hand-merged copy: `gdalbuildvrt` them into a VRT under
`/Volumes/Nunatak/lidar_build/vrt/` (with `-srcnodata/-vrtnodata` set to the
tiles' nodata and an absolute `-input_file_list` beside it) and point the
manifest `src` at the VRT with `archive_mode: translate`. Glacier Bay 2019–20 (the full USGS delivery: 6,728 tiles in four work units,
two at 0.5 m and two at 1 m, 5,490 km² inside a 185 × 145 km box) built in
~40 min that way. It is published at **1 m** (`-resolution user -tr 1 1
-r average`): the 0.5 m mosaic came to a 48 GB archive and 6.4 GB of tiles,
the 1 m one to 13 GB and 2.3 GB, and Hig judged 1 m enough for the purpose.
The full tile set is kept in `/Volumes/Nunatak/lidar_src/glacier_bay_2019/`;
the download was `scratchpad/gb_download.py`-style (pooled, size-checked,
resumable) from rockyweb.usgs.gov's OPR staging index.


## Slope pyramids (2026-09-12)

Every survey now gets a third product, `<id>_slope.pmtiles`: slope in degrees
computed ONCE from the float32 archive in its UTM zone (`gdaldem slope`, true
metres), resampled per zoom with `average`, quantised to 0.5° as 8-bit
greyscale PNG (255 = nodata). Why: terrain-RGB tiles hold elevation in 0.1 m
steps, so a slope taken from them in the browser staircases on gentle ground
(false ~10° lines at z17 on the Anchorage flats). Hillshade stays client-side
(the sun is a slider); the mod-5 banding keeps reading the raw tile values.
Build with `build_lidar.py <id> --stage slope` (needs the archive; `all` now
includes it). `make_catalog.py` writes `slope_url` / `slope_bytes` /
`slope_step` when the file exists; the package reads it when present and
falls back to the in-browser gradient otherwise. Full rationale in the
`build_lidar.py` docstring ("WHY SLOPE IS PRE-BAKED").

## Kenai 2008 from the point cloud

See `KENAI_2008_PLAN.md`: no public DTM exists; the EPT point cloud (14 B
points) and the USGS boundary/tile index are the raw form; PDAL SMRF/PMF
re-classification vs vendor class 2, gridded at 4 ft, density raster
alongside. Disk budget fits on Nunatak as is.

## 2026-10-08 (later): anchorage_2015's ARCHIVE carries the geoid (+6.5..+10.9 m)

Second finding the same evening, from Hig looking at the corrected profile:
Anchorage 2015 sits a clean constant above every neighbour on gentle ground
(check_vertical_consistency.py, MAD 0.2-0.4 m): +8.59 vs glen_alps_2024,
+9.26 vs eagle_river_2024, +9.56 vs matsu_core_2011, +9.75 vs matsu_2019,
+10.9 vs portage_2020. Against its own SOURCE at four points the archive is
+6.54..+10.93 m high, varying smoothly across the city -- the geoid
separation. Cause: the archive warp handed PROJ the compound source CRS
(State Plane ftUS + NAVD88 ftUS) and a 2-D target, and PROJ converted the
unit AND added the NAVD88 -> ellipsoid shift. The 2026-09-12 "fix" that
dropped vertical_scale left exactly this in. Fix in build_lidar.py:
`horizontal_crs()` -- the archive warp now gets the horizontal CRS alone and
-novshift, heights pass through in the source unit, and the unit factor read
from the VERTCRS is applied explicitly (verified on a 400 m window: old warp
614.34 m, new 1988.83 ftUS -> 606.19 m, source 606.04 m). Rebuild chain
`logs/anchorage_datum_fix.sh` (all stages + checks, NO publish) started
22:26; the geoid-shifted products are kept as superseded/*.ellipsoidal.*.
Rebuild done 23:14: source vs archive -0.03/-0.03/+0.27/+0.58 m at the four
points (the two larger on steep ground), pyramid vs archive +0.00 m, and
against neighbours on gentle ground -0.27 (glen_alps_2024), -0.02
(eagle_river_2024), +0.02 (matsu_core_2011), +0.06 m (matsu_2019).
PUBLISHED 2026-10-09 02:41 (Hig's OK): `logs/anchorage_datum_publish.sh`
pushed the COG (7.0 GB) and both pyramids to R2 (byte counts verified),
regenerated the catalogue with --verify-r2 (z_min -121.4, z_max 2129.1)
and installed it on the droplet (backup catalog.geojson.pre-anchorage-datum)
and in dev. A live tile off R2 reads NAVD88 metres. Anyone who downloaded
the Anchorage COG before 2026-10-09 has ellipsoidal heights.

`check_vertical_consistency.py` over every overlapping pair (41 pairs, 150
points each, slope < 5 deg): 21 agree within 0.5 m; the large-MAD flags are
real ground change (bathy vs topo, SfM surface vs bare earth, Pedersen and
Taan glaciers, Lituya); two TIGHT offsets besides Anchorage deserve a look:
juneau_thane_2019 vs juneau_2012 +2.99 m (MAD 0.61, n=150) and seward_2023
vs kenai_2008 +15.5 m (MAD 1.2, but only n=18 gentle shared points).

## 2026-10-08: anchorage_2015's PUBLISHED pyramid is the first build (heights x0.3048)

Found by the new profile tool: Anchorage 2015 plotted at 0.31x the Portage
surveys. The archive COG is right (367.7 m beside portage_2020's 361.8 m at
-148.8131, 60.7486). The web pyramid is not: it is the 2026-09-12 overnight
build's tiles, heights x0.3048 too small, kept by `gdal raster tile --resume`
when the datum-fix chain rebuilt the archive that evening -- the stale-tile
trap `drop_stale_tiles` was written for on 2026-09-14, two days AFTER that
rebuild. Dev and R2 serve the same bytes (1664512283). The slope pyramid in
data/lidar/pmtiles is 3.7 MB against the 2.9 GB the chain log reports, so it
is suspect too.

`tools/lidar/check_web_heights.py` now reads N random points from every
published pyramid AND its archive and reports the median offset and ratio;
run over all 46 on 2026-10-08, every other survey agrees to a few cm (ratio
1.000) and anchorage_2015 alone reads ratio 0.305. Run it after any rebuild
and before any publish -- nothing upstream of the tiles can show this.

RESOLVED the same evening (Hig's OK 19:40): `logs/anchorage_pyramid_fix.sh`
rebuilt web + slope from the archive (the guard started the tiles afresh),
check_web_heights read 60 points at median -0.00 m / ratio 1.000, and
r2_sync pushed both (2.6 GB + 2.9 GB, 67 min at ~1.4 MiB/s; done 21:32).
R2 and data/lidar/pmtiles hold the same bytes; a live tile read off R2 at
-148.8131, 60.7486 gives the archive's 367.7 m. The wrong files are kept
as superseded/anchorage_2015*.x0.3048.pmtiles.

## 2026-09-12 (evening): datum shift in eight archives, rebuild queued

- **Bug found**: sources tagged generic NAD83 (EPSG:4269 / datum 6269) were
  NADCON5-shifted 0.5-1 m by the archive warp to NAD83(2011). Proven at Homer:
  archive sits 0.67 m E / 0.58 m N of its own source; USGS 2008 EPT and USACE
  2018 NCMP both agree with the *source* (~0.35 m) and not the archive.
  Affected: homer_2019, anchorage_2015, matanuska_2011 + 5 siblings. Fix in
  build_lidar.py (`retag_generic_nad83`, docstring section) re-tags via VRT.
- **Running**: `logs/datum_fix_chain.sh` (local only: rebuild the 8, then slope
  pyramids for all; log `datum_fix_chain.log`, superseded products in
  `lidar_build/superseded/*.nadcon5-shifted.*`). Publishing is
  `logs/datum_fix_publish.sh` (R2 push + catalog install) -- needs Hig's OK.
- **Testing trap**: interactive `gdalwarp` is QGIS-LTR GDAL 3.3 (no NADCON5,
  no compound vertical conversion); use /opt/homebrew/bin explicitly and
  /opt/anaconda3/bin/python3 for rasterio. Co-registration scripts in
  `lidar_build/kenai_coreg/` (Nuth & Kaab fit: `shift_field.py`,
  `src_vs_archive.py`, `override_test/`).
- **Kenai 2008 teacher work**: Woodard patch done (`kenai_test_woodard/`,
  `crest*.py`); after co-registration SMRF-steep keeps sharp crests best
  (median -0.04 m, 2.3% >1 m low) vs vendor (-0.12 m, 9.7%), CSF worst.
  Teacher sites (`kenai_teacher/`) must be regenerated after the homer_2019
  rebuild with per-block co-registration (2008 still ~0.35 m off 2019).

## 2026-09-12 late: rebuilds done, four new surveys built, publish pending

- `datum_fix_chain` finished 22:29: the 8 generic-NAD83 archives rebuilt (all
  `retagged=1`), slope pyramids now exist for all 25 original surveys.
- `online_next_chain` finished 22:46: homer_2018 (NCMP, 0.54 m), juneau_thane_2019
  (translate), juneau_2012 and hoonah_2015 (re-tagged) built locally; units of all
  four confirmed metres against 3DEP (`lidar_build/unit_check/check3dep.py`).
  **hoonah_2015 is `gated: true`**: make_catalog skips it (use `--include-gated`
  for an admin catalog), r2_sync excludes it. Admin-only serving path still to build.
- **Publish step** (`logs/datum_fix_publish.sh`: r2_sync cog + pmtiles, make_catalog,
  scp catalog to prod) waits for Hig's OK. Catalog would then list 28 surveys.
- Kenai 2008 taught filter: Homer 2019 point cloud (DGGS RDF 2021-2, portal dataset
  1354, 11.6 GB) cannot be pulled from elevation.alaska.gov (30 KB/s, truncated
  zips) -> Hig to ask DGGS for a direct link. NOAA 2018 Homer topobathy points
  (ID 8686, 2.5 GB, COPC) mirroring to `lidar_src/homer_2018_ncmp/` for the
  merged-cloud prototype (2008 + 2018). Full-footprint 2008 tiles/features in
  `kenai_taught/full/` (fetch verifies each LAZ now). Review map artifact:
  https://claude.ai/code/artifact/47d62994-1f5a-4fbe-ba63-16a304624e8f (db
  collection `sites`, docs {sid,state}).

## 2026-09-13 17:15: cordova_2023 built; publish pending (Hig runs it)

- cordova_2023 (DGGS RDF 2024-6, translate) built locally: cog 2.8 G, pmtiles 477 M,
  slope 573 M, 1.3-1683 m. Manifest now 30 datasets (hoonah_2015 gated).
- Site code deployed 0a60dba/9a5312f (li= view state, QMS scope toggle, public-safe
  default views, pool fixes). Prod catalog simplified in place to 40 m footprints.
- **Publish still to run**: `logs/datum_fix_publish.sh` (R2 cog+pmtiles, catalog,
  prod install) -- the auto-mode classifier blocks Claude from launching it; Hig runs
  it with `! nohup ... &` from the terminal. Covers the 8 datum-corrected archives,
  homer_2018, juneau_2012, juneau_thane_2019, cordova_2023 and all slope pyramids.
- Homer 2019 point cloud: 79 complete / 72 unfinalised (DGGS-side) / coverage pass
  fetching the last ~13 (`homer_2019_pc/download_pass2c.log`, `tile_status2.json`).
  Kenai 2008 metadata unpacked (`homer_2019_pc/kenai2008_meta/`): Optech ALTM Gemini,
  1.4 m spacing, NAD83(CORS96)/GEOID06, flown 2008-05-21..23, 06-05/06, 09-22.
  Skyhub (AGO catalog, services1.arcgis.com/7HDiw78fcUiM2BWn/.../Alaska_Skyhub_Database)
  has Homer 2019 DTM/DSM on geoportal.alaska.gov/public_data/elevation/ but no LAZ.

## 2026-09-21: pedersen_sfm_2024 ungated; two gate leaks found in the publish path

- **pedersen_sfm_2024 is public.** Hig established that the NPS publishes this
  same survey openly, which settles the "cannot be further distributed in its
  original form" stamp on the copy delivered to us: IRMA DataStore reference
  2310424, doi:10.57830/2310424, issued 21 May 2025, `licenseType: Public
  Domain`, visibility and fileAccess both Public, carrying the four DSM tiles
  and fourteen orthomosaic tiles this survey was built from. Checked against
  `irmaservices.nps.gov/datastore/v7/rest/Profile/2310424`, which is where to
  re-check if the terms are ever questioned; the web profile page is
  JavaScript-rendered and tells you nothing. Manifest: `gated` removed,
  `source_url` set to the DOI, note rewritten (and a factual slip fixed -- the
  flight was two days after the tsunami, not a year). COG + DEM + slope + ortho
  (1.79 GB) pushed to R2 and verified publicly readable. The first ranged
  request against the fresh 1.03 GB COG returned **206 / DYNAMIC**, so the
  zone's over-512 MB bypass-cache rule is still doing its job -- an object that
  has already been requested cannot re-test that, so this was the chance.
- **`r2_sync.sh` never once excluded a gated dataset.** rclone discards the
  entire `--exclude` list whenever any `--include` is present. It is not an
  ordering problem, so the 2026-09-08 "caller flags go first" change fixed
  nothing; measured both orders against rclone 1.75. Now expressed as ordered
  `--filter` rules (`- id.*`, then `+ pattern`, then `- *`) and re-verified by
  dry run. That also covers `_ortho.pmtiles`, which was never in the list at
  all -- the next `--pmtiles` run would have published three gated Corax
  orthomosaics. `r2_put.sh` was already written around this ambiguity and is
  the safer per-dataset publish path; prefer it.
- **`hoonah_2015`'s bytes are on public R2** -- archive COG and both pyramids,
  fetchable anonymously at a guessable URL. Pushed 2026-09-12, gated about a
  week later, and `rclone copy` only ever adds, so gating afterwards did
  nothing and the droplet's gate does not cover the bucket. `publish_audit.py`
  now says **GATED BUT ON PUBLIC R2 (...)** where it used to say "gated, served
  from the droplet", which is why this sat unnoticed. **Resolved 2026-11-05:** Hig made
  hoonah public; the bytes stay on R2.

### Shipped 2026-09-21. The recipe, for the next ungating

Hig validated the data and approved production; `git push` 9a60686, droplet
`git pull` + prod `build` + `up -d --force-recreate`, then both catalogues
installed. Verified after: public catalogue **39 surveys** with
pedersen_sfm_2024 listed, all four advertised URLs answering 206, the gated
catalogue still 403 to anonymous, the six other restricted surveys still 403
on the droplet routes, and the audit reading `public PsoC PsoC yes yes ok`.
Prior catalogues on the droplet are backed up as
`catalog{,-gated}.geojson.bak.20260922-021631`.

```bash
# 1. code: the manifest change (and here, the sync/audit fixes)
git push origin main
ssh root@143.198.140.54 'cd /opt/landslidescience && git pull && \
  docker compose -f docker-compose.yml -f docker-compose.prod.yml build && \
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate'

# 2. catalogues (NOT in git -- data/ is gitignored). The public one must be
#    built with --verify-r2 so a survey whose bytes are absent cannot be
#    listed; that is what keeps pow_2018 and both Resurrection surveys out.
#    LIDAR_TILES_PUBLIC_BASE puts the tile Worker's edge-cached per-tile URLs
#    (tiles_url / slope_tiles_url, versioned by each archive's R2 ETag) into
#    the catalogue. Without it every client reads the archives by range
#    request instead. It was missing from this recipe from 2026-09-21 to
#    2026-09-28, so every catalogue installed in that window shipped without
#    tile URLs; the Worker itself stayed deployed and answering.
env -u PROJ_LIB -u PROJ_DATA LIDAR_TILES_PUBLIC_BASE=https://tiles.landslidescience.org/t \
  python tools/lidar/make_catalog.py \
    --verify-r2 --out /tmp/catalog_prod.geojson
env -u PROJ_LIB -u PROJ_DATA \
  LIDAR_PMTILES_PUBLIC_BASE=/lidar/pmtiles LIDAR_COG_PUBLIC_BASE=/lidar/cog \
  python tools/lidar/make_catalog.py --gated-only --out /tmp/catalog_gated.geojson
scp /tmp/catalog_prod.geojson  root@143.198.140.54:/opt/landslidescience/data/lidar/catalog.geojson
scp /tmp/catalog_gated.geojson root@143.198.140.54:/opt/landslidescience/data/lidar/catalog-gated.geojson

# 3. confirm: survey count up by one, it is listed, gated still refuses anon
env -u PROJ_LIB -u PROJ_DATA python tools/lidar/publish_audit.py
```

Local `data/lidar/catalog.geojson` is the **dev** build (droplet-relative
URLs) and must not be rsynced to prod as-is; prod's copy is the `--verify-r2`
build with `lidar.landslidescience.org` URLs.

**Back up the droplet's catalogues before scp'ing over them** (`cp -p` with a
timestamp suffix). They are the only copy of what prod is actually serving:
the local `catalog.geojson` is a dev build, so a bad install cannot be undone
from the working tree. Note also that no pyramid rsync is needed for a survey
published this way — the prod catalogue points at R2, so the droplet's own
`/lidar/pmtiles/` copy is only a fallback and never enters the path.

`hoonah_2015`'s bytes on public R2 stayed there by Hig's choice on 2026-09-21; it
went public on 2026-11-05.

## 2026-09-21 18:21: Resurrection Bay published; pow_2018 in flight

Hig approved publishing all three of the built-but-unpushed surveys.

- **resurrection_2016 and resurrection_2024 are live** (41 surveys). Both are
  small, 0.20 and 0.13 GB, so they were queued FIRST and verified within six
  minutes; the catalogue was installed for them immediately rather than waiting
  on pow_2018. Both NOAA Office of Coast Survey, public domain, F00683 and
  E01001. Byte integrity checked on the bucket: PMTiles v3 magic on all four
  pyramids, BigTIFF magic on both archives.
- **pow_2018 is UPLOADING and is NOT yet published.** 58.5 GB in three files
  (archive 31.5, terrain pyramid 11.3, slope pyramid 15.7) at about 1.1 MB/s,
  so roughly 12 hours from 18:27. Run via
  `tools/lidar/r2_publish_overnight.sh`, which holds sleep off and verifies
  each file by byte count. **When it finishes, the catalogue must be rebuilt
  and installed again** with the recipe above; `--verify-r2` deliberately
  refuses to list it until its pyramid is on the bucket, so until then prod is
  correct at 41 and simply does not mention it.
- Progress and outcome without reading a transcript:
  `/Volumes/Nunatak/lidar_build/logs/r2_overnight.{log,status}`. Re-running the
  script is cheap and idempotent, so a died-overnight run just gets run again.

## 2026-09-21 21:43: pow_2018 FAILED -- Nunatak dropped off the bus

**pow_2018 is NOT published and nothing of it reached the bucket.** Production
is correct at 41 surveys; `--verify-r2` never listed it, so nothing advertises
bytes that 404. Verified: no `pow_2018` object under `cog/` or `pmtiles/`, and
`rclone backend list-multipart-uploads` returns empty, so no half-finished
upload is accruing storage.

**The volume is gone, not merely unmounted.** `diskutil list` shows disk0
(internal), disk3 (synthesized) and disk5 (Powder) only -- the disk4 that
carried Nunatak is absent from the device tree, so this wants a physical
reconnect, not a `diskutil mount`. It disappeared about three hours into the
31.5 GiB archive upload, which had been running fine.

**What survived:** both pow_2018 pyramids are on the INTERNAL disk
(`data/lidar/pmtiles/`, 12.1 GB and 16.9 GB) and are intact. Only the archive
COG lives on Nunatak. Nunatak also holds every other survey's archive, so if
the drive is actually failing that matters far beyond this upload -- though R2
already holds a copy of all but the gated ones, which is the backup that was
never called that.

**Then the uplink degraded.** With the drive back, the 31.5 GiB archive and
the 11.3 GiB pyramid went up fine (verified byte-exact on the bucket), and the
16.9 GiB slope pyramid then spent **31 hours** failing on `broken pipe` write
errors. Cause was the transfer shape, not the file: `r2_put.sh` used 64 MB
parts four at a time, and at the ~1.1 MB/s this machine gets that holds each
connection open about four minutes, which a NAT or edge reset kills. Defaults
are now **16 MB parts, 2 concurrent**, with `--low-level-retries 20`; a fast
link can raise them with `R2_CHUNK=64M R2_CONC=4`. If a large upload starts
failing this way, look at the part size before the file.

**`--verify-r2` only ever checked the MAIN pyramid**, so a survey whose slope
or ortho had not reached the bucket was published advertising a URL that 404s
-- the exact thing that check exists to prevent, applied to one product of
three. It now checks all three and drops just the missing URL, because both
companions degrade cleanly: no `slope_url` means the client uses its
in-browser gradient, no `ortho_url` means the viewer offers no ortho option.

**To resume once the drive is back:**

```bash
env -u PROJ_LIB -u PROJ_DATA sh tools/lidar/r2_publish_overnight.sh pow_2018
# then rebuild + install the catalogue per the recipe above; it should go to 42
```

**Two bugs this earned, both now fixed in the script.** They are why the
failure was quiet rather than loud:

- `expected()` lists a file only when it exists locally, so an unreachable
  volume DROPS it from the work list instead of failing. The archive was
  therefore never retried and never reported missing. The dangerous version is
  worse than what happened: had every product of a survey been on that volume,
  `expected()` would return nothing, `missing_for()` would be empty, and the run
  would log "all files verified on the bucket" and write `ok` to the status
  file having uploaded nothing at all.
- `>> "$LOG"` pointing into the missing volume makes the redirect itself fail,
  so `r2_put.sh` never ran and all six retries burned in thirty seconds.

Now a `preflight()` checks every directory the run reads from or writes to,
both before starting AND before each attempt, since the whole point is that it
vanishes mid-run; it aborts with exit 2 naming the directory. `say()` also
suppresses tee's own error, which otherwise printed a "No such file" line per
message and buried the abort.

## 2026-09-23 22:57: pow_2018 published; wrangell_2023 uploading

**pow_2018 is live** -- 42 public surveys. The slope pyramid that had failed
for 31 hours on 64 MB parts went up in **3h50m** on 16 MB parts with **zero**
broken pipes, which settles that the transfer shape was the fault and not the
file or the link. All three products verified byte-exact on the bucket, and
the companion check added the same day is what let the catalogue carry
`slope_url` only once the slope was actually there.

**wrangell_2023 is live too** (2026-09-24 00:39) -- 43 public surveys, 569.1
km2. It started by itself the moment pow_2018's run ended, took 1h41m for 7.8
GB and threw zero broken pipes. All three products byte-exact on the bucket.

The queue worked exactly as intended: three consecutive surveys (the pow_2018
slope, then all of wrangell) moved without a single failed part once the parts
were 16 MB, against seven failures and 31 wasted hours before.

**Queueing rather than parallelising is deliberate.** Two large transfers
sharing a ~1.1 MB/s uplink halves each and lengthens every connection, which
is precisely the condition that produced the broken pipes. The chain script
waits on `pgrep -f 'r2_publish_overnight.sh pow_2018'` and then starts the
next survey.

## 2026-09-26 22:39: Taan Fiord 2016 published (three surveys) -- 46 public

Hig approved the three Taan datasets and the upload ran queued through
`r2_publish_overnight.sh taan_2016 taan_bathy_2016 taan_sfm_2016` (started
20:05, finished 22:39; 9.8 GB in all, 16 MB parts, zero broken pipes). Every
product verified byte-exact on the bucket: lidar (pyramid, slope, COG),
bathymetry (same), SfM (pyramid, slope, ORTHO, COG -- the ortho is the third
render option in /inventory/). Catalogues rebuilt with `--verify-r2` and
`--gated-only`, the droplet's copies backed up as
`catalog{,-gated}.geojson.bak.20260927-064430`, installed, and the audit reads
`ok` on every seam for all three: **46 public, 7 gated**. All ten advertised
URLs answer 206 to a ranged request.

The manifest entries and the two tools behind them (`geoid_to_navd88.py`,
`build_ortho.py --direct`) went to GitHub in 92583dd earlier the same
evening; no site code changed for this publish, so no image rebuild was
needed for it.

hoonah_2015's bytes on public R2 unchanged at this point (public since 2026-11-05).

## 2026-09-28 23:13: KBay reclassification published -- 47 public

`kbay_2023_reclass` (the full reclassified mosaic, tools/lidar/kbay_reclass) is live beside
`kbay_2023`, which stays published and is now titled "(NOAA vendor ground classification)".
Archive = the verified mosaic COG itself (3.2 GB, hard-linked into lidar_build/cog/); pyramids built
by model/viewer_build_mosaic.py with build_lidar's own functions (hard-linked from data/lidar_dev/
into data/lidar/pmtiles/). Uploaded 21:14-23:07 (~0.9 MB/s), all three files verified; catalogues
rebuilt with LIDAR_TILES_PUBLIC_BASE, backups `catalog{,-gated}.geojson.bak.20260929-071327`;
audit `ok` for all 47. Its notes carry two KNOWN ISSUES (structures as ground; returns above
water) -- fixes in tools/lidar/kbay_reclass/README.md.

## 2026-10-13 16:20: KBay reclassification v2 published, v1 retired -- still 47 public

`kbay_2023_reclass_v2` (structures out of ground, returns floating over water rejected; 70 holes /
5.0 km2 filled) replaces `kbay_2023_reclass`, approved by Hig the same day. A NEW id rather than an
in-place replacement: v1's bytes are hard-linked (full/mosaic_v1/dtm_final.tif = cog/kbay_2023_reclass.tif)
and edge caches would serve stale ranges. v1 now carries `"retired"` in datasets.json, so make_catalog
skips it; **its bytes stay on R2**, unlisted, and the audit reads it `retired`. v2's COG is hard-linked
from full/mosaic/dtm_final.tif, its pyramids from data/lidar_dev/. Uploaded 14:37-16:17 by
`r2_publish_overnight.sh kbay_2023_reclass_v2`, all files verified. Pushed d94ef01 (manifest only),
image rebuilt, catalogues rebuilt (`--verify-r2` + `LIDAR_TILES_PUBLIC_BASE`; `--gated-only`), backups
`catalog{,-gated}.geojson.bak.20261014-001739`, installed; audit `ok`; pmtiles and COG 206; Worker
tiles 200. Four prod default views (ids 1151, 1028, 29, 1027) still name the old id in `li=`, all far
from Kachemak Bay; an unknown id is ignored, so they were left alone.

hoonah_2015's bytes on public R2 unchanged at this point (public since 2026-11-05).

## 2026-10-13 19:10: grewingk_sonar_2023 replaced by its pass-levelled re-grid (gated, same id)

Katie Hughes' multibeam passes disagreed by whole-pass vertical shifts (0.15 m median, 0.77 m p90, 2.0 m max
where they overlap); tools/lidar/grewingk_sonar/level_passes.py fits one offset per pass (sum zero, so the mean
level is unchanged) and re-grids the raw .las on the delivered lattice. Hig reviewed it in the dev viewer and
approved it for production the same day. `src` in datasets.json now points at
lidar_build/grewingk_sonar_level/levelled_1m.tif and the notes carry the method. Rebuilt with build_lidar.py after
moving the old archive to grewingk_sonar_level/delivered_archive_20260919/ and deleting the tile and slope caches
(build_archive skips an existing archive, and the first run silently re-tiled the OLD surface). Gated, so no R2:
pmtiles + COG scp'd to the droplet (md5 checked), droplet copies of those and catalog-gated.geojson backed up in
/root/backup_grewingk_sonar_20261013-levelled/, gated catalogue rebuilt and installed. Same id on purpose: links,
profiles and default views keep working; the gated route's private max-age is an hour.

## 2026-11-05: hoonah_2015 public; local bakes optional

Hig made `hoonah_2015` public: `gated` is off in the manifest, and it is credited to
Alaska DGGS, though it is unclear the data is available there, so no link. Its bytes were already on R2. The droplet
held no copy, so nothing there needs removing.

`make_catalog.py` no longer needs local files for a published survey: with no local
pyramid or COG it asks R2 for the size, and reads the COG's overview for the
footprint over `/vsicurl/` (the same footprint as the local read, tested on seldovia_2019).
Gated and dev_only surveys still need theirs locally.

**A dev catalogue reads R2 directly.** With a local base (`/lidar/pmtiles`), a survey
whose local copy is absent or the same size as R2's gets the R2 URL. A local copy of
a different size is a rebuild not yet uploaded, and keeps the route. So
`data/lidar/pmtiles/` can be emptied of everything except gated surveys.
**Open dev at `http://localhost:8001`:** R2's CORS allows it and refuses
`127.0.0.1:8001`, which fails silently in the browser.


## 2026-11-05 (evening): grand_plateau_sfm_2026_prelim published, gated -- 48 public, 7 gated

Hig asked for the DEM in the photo drop `z2udka3Z6dGU` (NPS Glacier Bay, preliminary
0.45 m SfM surface of Grand Plateau Glacier, ellipsoidal heights) as a gated survey,
so signed-in accounts get it in the profile tool. Provenance, the preliminary-data
wording and every number are in the manifest notes; what is not there:

- **Where the bytes are.** Raw mirror: Nunatak `landslidescience/drops/z2udka3Z6dGU/`
  (never edit). Converted source: `lidar_build/grand_plateau_sfm/…_navd88.tif` (2.3 GB).
  COG: `lidar_build/cog/` (3.0 GB), **Nunatak only**. Pyramids in `data/lidar/pmtiles/`:
  elevation 518 MB, slope 518 MB (z9-17).
- **The droplet gets the two pyramids and no COG** (it has ~6.5 GB free), so the
  `/lidar/` download link for this survey is dead. Hig accepted that. z17, not the
  native z18, for the same reason (z18 would have been ~5 GB).
- **`geoid_to_navd88.py` gained `--void-water WIN,FRAC` and `--drop-islands HA`** for a
  photogrammetric surface delivered with its water unmasked; both off by default, both
  explained in its header. Used here as `--void-water 65,0.25 --drop-islands 20`.
  Checked against the hydro-flattened 2019 lidar before trusting either.
- **No `fill_mode`**, unlike the other SfM flights: the voids are a lake.
- **Gate leak found and closed on the way: `<id>_slope.pmtiles` of every gated survey
  was served to anonymous requests** (dev and prod; `gated_ids()` listed the survey and
  its `_ortho`, not its `_slope`). None was ever on R2. Fixed in `lidar_serve.py`;
  on prod it closes with the deploy of that change.
- Final release (expected winter 2026-27): a NEW public entry; retire this one and
  remove its bytes from the droplet.

**Shipped 2026-11-05 21:40 AKST** on Hig's go-ahead (c309b1c the gate fix, 64d2006 the
survey). Order used, and the reason for it: deploy the code (closes `_slope`); upload the
two pyramids to a staging folder OUTSIDE `pmtiles/` (`data/lidar/.staging_gp/`, md5
checked); install the gated catalogue (old one kept as
`catalog-gated.geojson.bak.20261106-053917`); only then `mv` the pyramids into
`pmtiles/`. **The pmtiles route serves any local file whose id is not in the gated
catalogue**, so bytes that arrive before the catalogue names them are public for as long
as that takes: 17 minutes here at ~1 MB/s. Checked on prod: anonymous 403 on the pyramid,
the slope pyramid and the gated catalogue (both workers); superuser and a `data_users`
member 206 with `private` cache headers; nothing on R2; `publish_audit.py` reports
nothing broken. `/lidar/` needed no change: it merges the gated catalogue for signed-in
accounts. All 8 prod accounts can view it. Droplet 5.5 GB free (93%) after.

## 2026-11-06: Homer 2019 + 2021 NCMP built (dev_only); point clouds begin to go online

**Two more green-lidar surveys of Homer Spit**, both USACE NCMP (JALBTCX, CZMIL), found on
NOAA's public bucket `noaa-nos-coastal-lidar-pds` beside the 2018 pilot we already host:
`homer_2019_ncmp` (block `Blk_532_Homer` of OCM 8837 / DEM 9055, flown 2019-07-17, 43.5 km2,
-19 to 265 m) and `homer_2021_ncmp` (block `blk_21221_homer` of OCM 9702 / DEM 10207, flown
2021-05-30, 13.9 km2, -7 to 146 m). Built from the vendor BareEarth 1 m tiles as OCM
distributes them (md5-checked, in `lidar_src/homer_20{19,21}_ncmp/dem/`, VRTs in
`lidar_build/vrt/`), like homer_2018 and seldovia_2019. The points (COPC, 1.4 + 1.5 GB) are
in `lidar_src/homer_20{19,21}_ncmp/` for the topobathy stream.

- **No vertical shift on either.** Against the DGGS `homer_2019` on land above 8 m (5 m
  lattice): 2019 NCMP +0.11 m (NMAD 0.18), 2021 NCMP +0.01 m (NMAD 0.08). OCM's copy of the
  2019 Homer block does not carry the 1.42 m xGEOID17B offset of the vendor's Seldovia
  delivery, so that offset is a property of that delivery, not of the season.
- Checked: 2021 archive bit-identical to its tiles (translate); 2019 within resampling
  (warp from geographic; p95 0.12 m at 400 points); both pyramids agree with their archives
  (`check_web_heights.py`, 200 points each).
- The OCM points agree with the grids: class 2 (and class 29 seabed in 2021) in two tiles
  of each block, decimated, median within 0.01 m (NMAD 0.02-0.06). Both COPC sets are in
  Alaska Albers (EPSG:6393) + NAVD88, all 104 tiles size- or md5-checked.
- **Published 2026-11-06 11:10 AKST** on Hig's "the DEMs look good on dev - go ahead and
  publish": `dev_only` dropped, four pyramids + two COGs on R2 (sizes checked by ranged
  GET), 8a7a653 pushed and deployed, prod catalogue `--verify-r2` installed (50 public, the
  two added, nothing else changed; backups `catalog*.geojson.bak.20261106-110953` on the
  droplet), gated catalogue reinstalled unchanged (7). Checked: pages 200, gated 403 to
  anonymous, tile Worker serving both at z12, `publish_audit.py` clean. **50 public, 7 gated.**
- **Beluga Lake has no returns in any of the three clouds** (Hig asked, 2026-11-06). Inside
  the lake's 0.60 km2 interior (the 2018 hole eroded 10 m): 2018 none; 2019 919 and 2021
  8,614 points, every one within 41 m of the 2018 shore and at or above the lake level
  (5.7 m in 2019/2021, 6.0 m in 2018; the 2021 ones at 8-9 m are a structure), so shore,
  dock and vegetation, no bed. The deliveries carry **no water-surface returns at all**:
  tiles that are entirely seabed hold only class 29, every point first-of-one, so the
  surface returns that the refraction correction needs are used in JALBTCX's processing
  and stripped before delivery, and the delivered classes are 1, 2, 23 (submerged
  vegetation) and 29 (bed). So the lake is not a crop of surface returns we could have
  used; whether any bed candidates were rejected there is only knowable from JALBTCX's
  internal (HydroFusion) data. Lake levels by date are the one thing these give it.
  Scratch: the lake polygon is in the session scratchpad only.
- NCMP 2022 (OCM id 9567 reserved, nothing on the bucket) and 2023 are listed "In Progress"
  over the spit in USACE's `JALBTCX_Acquisition_Status` service. Ask JALBTCX for them.

**Point clouds.** Registry `tools/lidar/points.json` (its header is the layout and the
definition of a revision), tool `points_publish.py` (`index`, `upload`, `verify`, `survey`),
bucket prefix `points/<survey>/<rev>/`, index files in `lidar_build/points/`. Hig's rule
(2026-11-06): a cloud an agency already serves well is linked, not copied; start with
Kenai 2008 to test the layout, nothing else yet; the Grewingk clouds wait until the
reclassification and the use of overlaps are worked out.

- **Kenai 2008 r1** (our PTD ground classification, Powder `lidar_build/kenai_2008/classified`):
  3,110 tiles, 67.13 GiB, 14,054,222,606 points; 20 empty tile squares left out. r0 is
  USGS's EPT, linked. **Published 2026-11-06**: upload 09:40–23:22 AKST (~13.7 h at
  ~1.2 MiB/s), `verify` 3,110 of 3,110 tiles with size and md5 matching, index files
  present, `chain exit 0`; logs `lidar_build/points/publish_kenai_2008_r1.log` and rclone's
  `upload_kenai_2008_r1.log`. Public at
  `https://lidar.landslidescience.org/points/kenai_2008/index.html` (checked: the five
  index files 200, a mid-list tile's Content-Length equal to the index's bytes). To
  re-run after a change: the three commands (upload, verify, survey --upload); rclone
  skips what is there.
- `make_catalog.py` writes `points_url` for a survey in the registry once its `index.json`
  is on the bucket; `/lidar/` shows a *Point cloud* link on that survey's row; Methods §1
  explains it. The dev catalogue was rebuilt 2026-11-06 23:30 and carries `points_url` for
  kenai_2008 (the only one). The two templates are in dev, uncommitted, until Hig approves;
  then commit, push, deploy, and rebuild + scp the prod catalogue (recipe above), which
  will then carry the link too.
- Not built: the `recipe` kind of revision; a points entry for any other survey.
- What we hold, for the next decision (2026-11-06): KBay 2023 163 GB (Powder; NOAA 10418
  serves it), Kenai raw EPT 72 GB, Grewingk 2021 21 GB, Homer 2019 DGGS 11 GB (72 of 157
  tiles unreadable), Seldovia 2019 vendor LAS 6 GB, Homer 2018 NCMP 2.5 GB, Grewingk 2019
  2.2 GB. R2 held 322 GiB before this (cog 168, pmtiles 89, permafrost_build 42, overlays 23).

## 2026-11-24 09:40: KBay Topobathy v01 published (`kbay_topobathy_v1`) -- 52 public, 7 gated

The topobathy stream's first bay composite (run_1118, 2 m, 8,885 km2, -276 to 1,752 m), published FROM THE TOPOBATHY
SESSION at Hig's direction ("prioritize publishing the existing version"; he had believed it already out: nothing of it
was on `main`, R2 or the prod catalogue). Title "KBay Topobathy v01" (Hig); the id stays `kbay_topobathy_v1`.

- **No tile build.** The dev pyramids of the layer Hig reviewed (`data/lidar_dev/pmtiles/kbay_joint_s3{,_slope}.pmtiles`,
  built 2026-11-23 20:13 from the same crops) were copied to `data/lidar/pmtiles/kbay_topobathy_v1*` and their metadata
  relabelled with `pmtiles edit`; 150 random points against the archive: median 0.004 m. Archive = the COG copied from
  Powder (`cmp` identical).
- **Smaller download copies, new** (manifest `"downloads"`, `make_downloads.py`, docs/LIDAR.md): `cog/kbay_topobathy_v1_8m.tif`,
  413 MB, the exact mean of the sixteen 2 m cells. `r2_put.sh` / `r2_publish_overnight.sh` carry `cog/<id>_<N>m.tif`.
- Upload 01:40-03:21 (~1.4 MB/s), all four files verified. 730b0d4 + 4817085 + 67b6ffe pushed and deployed 09:38.
- **`make_catalog.py` now retries a dropped R2 request** (4817085). Before it, a `--verify-r2` build beside the upload
  dropped goodwin_2023 and haines_2022 and barry_arm_2023's slope, and a second on an idle link dropped one `tiles_url`:
  ALWAYS diff a built catalogue against what prod serves before installing (ids gone, fields changed), as done here.
- Catalogue installed 09:39 (52 surveys, the one added, no other field changed; the Bradley Lake sentence was set in the
  built file's notes from the manifest); droplet backups `catalog{,-gated}.geojson.bak.20261124-093901`; the gated
  catalogue was left as it was (same 7 ids). Kept copies: `lidar_build/catalog_20261124/`.
- Checked: pages 200, the four files 206, Worker tile 200, gated 403 to anonymous, `publish_audit.py` "nothing a reader
  would see as broken". **The droplet has 2.3 GB free (98 %).**
- Known issues ride in its notes (Petrof shore ridge, Homer Harbor, the Grewingk face ramp, the outer reef's old
  soundings, **Bradley Lake's bed 391 m below its surface**). Version 2 is the topobathy stream's.
- Not done: `kbay_soundings` points entry; `grewingk_sonar_2023` ungating; the inland water surface
  (`kbay_topobathy_v1_water.tif`, built, not published -- waits for Hig's look).

## 2026-11-24 11:40: the topobathy's water surface published, as a download and in the viewer

- **Download** `cog/kbay_topobathy_v1_water.tif` (53 MB, DEFLATE): the inland water surface on the bed's grid, built by the topobathy
  stream's `topobathy/water_product.py`; a NAMED download (`"downloads": [{"name": "water", "label": ..., "about": ...}]`). 2bcfa4d, 10:55.
- **Viewer** (the sea-level slider and see-through water of 35189ad, inert until now): manifest `"surfaces"` + `"tide_levels"` ->
  `pmtiles/<id>_wsurf.pmtiles` (terrarium) and `pmtiles/<id>_sea.pmtiles` (mapbox), built by `topobathy/water_viewer_layers.py` and
  baked by `lidar_build/logs/kbay_water_pyramids.py` with build_lidar's functions. `make_catalog.py` lists them all-or-none and only
  when on the bucket; `r2_put.sh` / `r2_publish_overnight.sh` upload them; `lidar_serve.gated_ids` gates `<id>_wsurf` / `<id>_sea`
  with their survey. fc30d95; catalogue installed 11:38 (only `surfaces` and `tide_levels` of the one survey changed; backups
  `catalog.geojson.bak.20261124-{105540,113854}`). Tidal datums: Homer gauge 9455558 heights above MLLW, MLLW at our measured
  -1.38 m NAVD88 (the gauge's own NAVD88 tie is -1.553, 0.17 m lower: Hig to choose). Hig's look at the picture on prod is owed.
- **QGIS 4.0.1 (Mac) has no ZSTD.** Its GDAL 3.12 refuses our ZSTD COGs ("missing codec ZSTD"); build_lidar's archives are ZSTD
  (homer_2019 is; kbay_2023_reclass_v2 is DEFLATE), so *Download DTM* fails there for most surveys, including the topobathy's 2 m and
  8 m files. Not fixed: re-encoding as DEFLATE is Hig's call (most local COGs were deleted after upload).

## 2026-12-21: kodiak_2009 published -- 53 public, 7 gated

Hig asked for the 2009 Kodiak lidar that DGGS distributes. It is project "Kodiak 2009" (id 22) on
elevation.alaska.gov: DTM dataset 737 (one 2 m GeoTIFF, 47 MB), DSM 736, points 72 (122 files, 531 MB),
metadata 190. Flown October 2009 by Aero-Metric; USDA NRCS bought a public-domain licence. The DTM and
metadata zips came down whole in seconds through `download?geojson=…&ids=737` (no throttle this time);
they are in `/Volumes/Nunatak/lidar_src/kodiak_2009/{download,dtm,metadata}/`.

- Source NAD83 / UTM 5N tagged generic NAD83, so re-tagged (no NADCON5 shift); GEOID99 heights per the
  eleven-line metadata, left as they are. The metadata says "5 meter bare earth DEM"; the file is 2 m and
  has detail at that spacing. Metres against 3DEP (ratio 0.995, median -0.11 m).
- Built: COG 45 MB (Nunatak), pyramid 7.4 MB and slope 7.0 MB (z8-15), 53.5 km2, 1 to 451 m.
  `check_web_heights.py`: 200 points, median +0.01 m, ratio 1.000.
- Dev catalogue rebuilt with `--include-dev` and installed (53 surveys; backup
  `data/lidar/catalog.geojson.bak.20261221-pre-kodiak`). A new region, "Kodiak", is in the `/lidar/`
  list order (`lidar_preview.html` `REGION_ORDER`).
- **Published 2026-12-21 15:40 AKST** on Hig's "looks good on dev": `dev_only` dropped, `r2_put.sh kodiak_2009`
  (three files, sizes checked by ranged GET, 206 / DYNAMIC), 9793313 pushed and deployed, prod catalogue
  `--verify-r2` + `LIDAR_TILES_PUBLIC_BASE` diffed against the live one (one id added, no other field
  changed) and installed (droplet backup `catalog.geojson.bak.20261221-pre-kodiak`); gated catalogue untouched.
  Checked: pages 200, gated 403 to anonymous, Worker tiles 200 for both pyramids, `publish_audit.py` clean.
- Points: only the DGGS portal has them (dataset 72); no Kodiak project on USGS's `usgs-lidar-public`
  bucket, and NOAA's Data Access Viewer search returned no lidar over the footprint.
- Not done: the points (linked or copied), the DSM, a GEOID99 -> GEOID12B conversion.

### kodiak_2009 point cloud: r0 hosted (2026-12-21), and what it could support

Hig: worth hosting ourselves. `points/kodiak_2009/r0/` is the portal's 122 LAZ tiles unchanged (dataset 72;
800 m tiles, LAS 1.2 format 1, TerraScan, NAD83 / UTM 5N, 531 MB, 136,151,754 points); a HOSTED r0, since the
portal only streams zips. `points_publish.py` index / upload / verify (122 of 122, size and md5) / survey
--upload; prod catalogue rebuilt and installed with only `points_url` of this survey changed (droplet backup
`catalog.geojson.bak.20261221-pre-kodiak-points`); dev catalogue rebuilt too. Source tiles:
`lidar_src/kodiak_2009/points/`.

Density, over the DTM's 53.6 km2 (`lidar_build/kodiak_2009/pc_density/`, PDAL count rasters and stats):
all returns 2.5 /m2 (82 % first returns); classes 1 unclassified 78.3 M, 2 ground 40.8 M (30 %), 9 water
17.1 M, 7 noise 4; 12 flight lines. Ground 0.76 /m2 on average; by 20 m block the median is about 0.9 /m2 and
a tenth of the area exceeds 1.3 /m2. Cells holding at least one ground point: 1 m 48 to 63 % (the two
brackets of a circle-count; exact binning was not run), 2 m 70 to 73 %, 4 m about 79 %. So a fifth of the
DTM's area has no ground return within 4 m (water and closed canopy; the delivered DTM is interpolated
there). Reading: a 1 m grid is supportable on open ground and would be interpolation under forest; 0.5 m is
not. Not built; if it is, it is a new revision/product, gridded from r0 (or from our own classification, r1).

## 2026-12-24: kodiak_2009_reclass published, and kodiak_2009 point cloud r1 -- 54 public, 7 gated

Hig, after reviewing `a10o+b+h` on dev: "publish the updated DEM and associated point cloud (with detailed
metadata describing our approach to improving it), and commit and deploy". The work's log is
`tools/lidar/kodiak_2009/README.md` (seven passes; the flight-line alignment is the sixth).

- **DTM** `kodiak_2009_reclass`: 1 m, 16000 x 14000, 44.2 km2 valid, archive translated from
  `lidar_build/kodiak_2009/reclass/kodiak_2009_reclass_a10obh_1m.tif` (cell-for-cell identical), pyramids z8-16
  (21 + 24 MB). `kodiak_2009` stays, retitled "(2 m, as delivered)". `r2_put.sh`, three files 206.
- **Points** `points/kodiak_2009/r1/`: 92 tiles of 1 km, 543 MB, 136,151,754 points (r0's count exactly), written
  by `reclass.py export`; `points_publish.py` index / upload / verify (92 of 92, size and md5) / survey --upload.
  The page now lists r0 and r1; r1's entry in `points.json` is the reader's account of the alignment and the
  classification, and `alignment_model.json` + `parameters.json` sit beside the tiles (registry key `extras`,
  new in `points_publish.py`; sources in `lidar_build/kodiak_2009/points_r1_meta/`).
- New manifest key `points_survey`: a DEM gridded from another survey's points gets that survey's
  *Point cloud* link (`make_catalog.py`).
- 6180589 pushed and deployed. Prod catalogue (`--verify-r2` + `LIDAR_TILES_PUBLIC_BASE`) diffed against the live
  one: one id added, `kodiak_2009` title changed, nothing else; installed (droplet backup
  `catalog.geojson.bak.20261224-pre-kodiak-reclass`); gated catalogue untouched. Checked: pages 200, gated 403 to
  anonymous, Worker tiles 200 for both pyramids (z14), Methods paragraph live, `publish_audit.py` clean.
  Dev catalogue rebuilt with `--include-dev` (same diff; backup of the same name in `data/lidar/`).
- Dev viewer (`?catalog=dev`): the six superseded trial layers were taken out of `data/lidar_dev/catalog.geojson`
  (eight stacked 1 m surfaces made the browser crawl); `kodiak_2009_reclass_a10obh` and its difference overlay remain.
  Trial outputs remain under `lidar_build/kodiak_2009/reclass/` (`s10*`, `a10o+b+f`, `a10o+b+g`, their COGs).
- Not done: structures the surveyor classed as ground; a check of the alignment against independent control;
  the 106 shore-level pits the low-stray rule filled were not reviewed one by one; GEOID99 kept.
