# Raster overlays and basemaps

The overlay framework; InSAR (OPERA, NRCan), coherence, OPERA DIST, Canadian and NOAA basemaps, erosion rates (off), shaded relief, the four susceptibility models.

*Part of the per-feature reference split out of [CLAUDE.md](../CLAUDE.md) on 2026-11-14 (text moved verbatim). "Above"/"below" references to other sections may now point into a sibling file — the index is in CLAUDE.md.*

## The overlay framework, InSAR, basemaps, erosion rates, shaded relief

**Baked overlays are PMTiles on R2, not tile trees on the droplet (2026-11-14).**
The susceptibility models (`susc_lw`, `susc_n10`, `susc_dggs`), summer
coherence (`coh_summer`), IceBoost (`iceboost_thickness|bed|overdeep`),
ITS_LIVE (`itslive_v|vamp|dvdt`) and Hugonnet (`hugonnet_dhdt|dhdt_smooth`)
are each one archive under R2 `overlays/`, read through
`/overlays/<id>.pmtiles` like the permafrost layers (`_ovArchiveTiles` in
`map.js`, `rasterDef` in `ls_overlays.js`; `/glaciers/` loads `pmtiles.js`
for it). The build scripts still write a `{z}/{x}/{y}.png` tree under
`data/…_tiles/`; **`tools/ops/pack_tile_tree.py <tree> data/overlays/<id>.pmtiles "<name>"`**
packs it byte for byte and `tools/permafrost/r2_sync_overlays.sh` pushes it
(that script pushes all of `data/overlays/`: exclude what is not for
publication with `--filter "- name*"`). The paragraphs below that describe
`/tiles/susc/…`, `/tiles/coherence/…` routes and `?v=` tokens (`SUSC_TILE_V`,
`DGGS_SUSC_V`, `COHERENCE_TILE_V`, `ICEBOOST_TILE_V`) are how it worked
before: the routes still exist in `urls.py` but nothing requests them, and a
rebuild with different pixels now gets a **new archive id** instead of a
token bump. The proxy caches (OPERA, DIST, BC ortho) are unchanged.

**The baked rows are shared (2026-11-15).** Every overlay whose tiles are one
PMTiles archive and need nothing else from the page (the four
susceptibility models, the nine DEM statistics, permafrost and climate, the
2020 glacier outline, IceBoost, ITS_LIVE, Hugonnet, summer coherence) is
defined once in `ls_overlays.js` `bakedOverlays()`; `map.js` places those rows
in `OVERLAYS` by id (`_BK.byId[...]`), and `/lidar/compare/` offers the same
rows. The overlay groups (`_OV_CATS`) are `LSOverlays.CATS`. A new baked
overlay goes in `bakedOverlays()` and gets its place in `OVERLAYS`; one that
needs page code (a protocol, a date, a sign-in) stays in `map.js`. The
required-cohesion row is the one baked raster left in `map.js`
(exploratory, switched off).

**Raster overlays — one framework** (`OVERLAYS` registry + `_ovEnsure`/`_ovApply`/`_overlayRow` in map.js): the two USGS susceptibility models AND the two OPERA InSAR velocity mosaics. **Bedrock geology** (2026-09-26) is the USGS Geologic Map of Alaska (SIM 3340, 1:1.58M) as Macrostrat's carto tiles (CC-BY 4.0, CORS open, no proxy, no bake); a click looks the unit up at Macrostrat's point API. It is the first RASTER click target: `ls_tools.js` accepts a `reference` entry with no `layers` and a `test(e)` predicate for exactly this (lowest priority, so faults/scarps/staged win under the same click). `keyNote` on an overlay renders a sentence in the key instead of a ramp. Per-overlay state is `{left, right, opLeft, opRight}` persisted per-browser (`localStorage['ls_overlays']`; migrates the short-lived `pane` form and the retired shared-`opacity` form, seeding both sides): the sidebar's Overlays section carries an on/off checkbox + opacity slider for the **left (main) pane**, the wiper's floating panel carries the same rows for the **right pane** — opacity is fully independent per pane. So ESRI can sit on both sides of the wiper with ASCENDING velocity left and DESCENDING right — each side configured on its own panel, no combined selector. Overlays are imagery-like and therefore **per-pane by design** — the pane-parity rule applies to landslide DATA only (which stays mirrored); this replaced the old mutually-exclusive susc checkboxes and the unconditional susc mirroring in `_swipeAddData`. Layers occupy the old susceptibility stack slot (above basemap/trace/pending, below faults + data); susc layer ids are unchanged so the trace-raster insertion chain still works.

**NRCan InSAR velocity overlay (2026-10-29).** Row `nrcan-asc` (Surface change, beside OPERA): NRCan's *Pilot national scale maps of active deformation processes in Canada* (Samsonov, CCMEO; Sentinel-1 2017–2024 snow-free, GAMMA + MSBAS v10, 40 m, long-wavelength signal filtered out; Open Government Licence – Canada, Open Canada record `1da588c1-0dc6-45e4-9e63-9acf2fdc353a`). Covers Canada **and parts of SE Alaska**. Tiles come straight from the GeoDatacube WMS (`datacube.services.geo.ca/ows/land-deformation`, layer `mosaic-asc`, EPSG:3857, CORS echoes the origin), ~1.5 s a tile, **pre-coloured** with NRCan's turbo-like ramp over ±0.12 m/yr — so it cannot share OPERA's ramp or feed the asc × desc histogram. `tools/nrcan_insar_color_vel.txt` is their legend written down for the key/export. Sign convention matches OPERA (negative = away from the satellite).

*Deferred plan — host it ourselves* (Hig wants this eventually, not yet). Why: the WMS has only ascending; descending, vertical and east exist only as COGs; pre-coloured tiles cannot be recoloured, sampled or histogrammed; and the service is a dependency we do not control. The data: STAC collection `land-deformation-mosaic` (`datacube.services.geo.ca/stac/api/collections/land-deformation-mosaic`), four COGs `active_deformation_processes_sentinel1_2017-2024_{asc,dsc,vertical,east}.tif` on public S3 (`datacube-prod-data-public.s3.ca-central-1.amazonaws.com/store/land/land-deformation/land-deformation-mosaic/`), each **~33 GB**, float m/yr, EPSG:3979, 40 m, 136,329 × 98,358 px, x −2,411,600 … 3,041,560. Per-tile COGs (`land-deformation-tile-asc`/`-dsc`) also exist and may be the cheaper way to fetch only the west. Steps: (1) window to SE Alaska + BC + Yukon by `/vsicurl` reads or the per-tile collections — estimate ~5–6 GB per component, hours over the Homer link, so run it overnight and **check boot-disk space first** (memory: no bulk stdout, swap fills the disk); (2) bake **value** PMTiles like the permafrost value archives (8-bit or terrain-RGB code of m/yr, a stated range, alpha = coverage) rather than coloured tiles; (3) push to R2 `overlays/` and serve through `/overlays/<id>.pmtiles`; (4) colour client-side with the OPERA ramp via an `operacolor`-style protocol so all InSAR rows share one scale, decide whether to keep ±30 mm/yr (fast slides saturate) or widen; (5) four rows (asc, desc, vertical, east), and the OPERA asc × desc histogram could then take NRCan as a source; (6) retire the WMS row, keep its `ov=` id readable (stored views name `nrcan-asc`); (7) Methods paragraph updated in the same change.

**OPERA velocity overlays.** ASF's displacement portal serves its OPERA DISP-S1 velocity mosaics as a public CloudFront pyramid of **VALUE tiles** (8-bit gray 1–255 ≙ ±30 mm/yr from their `extent.json` scale_range, alpha = coverage, maxZoom 12; the portal colors client-side — verified 2026-07-14). CloudFront CORS is locked to ASF's origin, so `inventory/opera.py` proxies raw tiles same-origin at `/inventory/tiles/opera/<asc|desc>/z/x/y.png` with a disk cache (`data/opera_tiles/`, upstream 404s cached as `.404` markers); the `operacolor` protocol in map.js canvas-decodes and applies **ASF's exact ramp** (extracted from their bundle) client-side — same-origin tiles make canvas reads legal, and later phases (view-scoped histograms, centroid sampling) read the same cached value tiles. When ASF refreshes the mosaic: `python manage.py purge_opera_tiles` + bump `OPERA_TILE_V` in map.js. Caveats (documented in Methods): 8-bit quantization ≈ 0.24 mm/yr steps, values clip at ±30 mm/yr (fast slides saturate) — visualization/exploration grade, not publication numbers; the upgrade path is DISP-S1 GeoTIFFs via Earthdata. **Refreshed 2026-12-21 (`OPERA_TILE_V` 2):** ASF replaced both mosaics on 2026-11-05 (the tiles' `Last-Modified`), and nothing here noticed, so the cache held July to August tiles beside post-November ones and upstream 404s: descending showed at low zoom but not when zoomed in around Katmai (58.82, −154.83), where the new mosaic has no descending data. Against the old cache at z5, the new descending mosaic covers about 5% less of Alaska (a block over Katmai, the upper Alaska Peninsula and Kodiak) and ascending about 8% less (not mapped). Hig's decision: follow ASF's current release. The old production cache (16,452 files, 356 MB) and dev's are kept in `data/opera_tiles_old_mosaic_backup_2026-12-21/` on the dev machine. The daily outside-service probe now checks for this (`opera_freshness` in `tools/ops/probe_services.py`, 2026-12-21): one tile per track, red on `/traffic/services/` when ASF's copy is dated after the oldest tile in our cache. Attribution: OPERA DISP-S1 © NASA/JPL; mosaic service ASF.

**Canadian basemaps (2026-10-29).** *US / Canada Topo* is the old `usgs-topo` entry (id kept: stored views and `/lidar/`'s default name it) with NRCan's **Toporama WMS** drawn over it through the descriptor's `labelTiles` slot (`labelAttr` carries its credit), **from z11 only** (`labelMinzoom`): below that Toporama draws a small-scale atlas whose land and sea fills cover Alaska too. From z11 it is transparent outside Canada and where it has no fill, and it sends CORS. *BC Orthophoto 1995-2004* (`bc-ortho`, Historical) is GeoBC's 1 m mosaic via **`inventory/bcortho.py`**, a same-origin proxy + disk cache (`data/bcortho_tiles/`) at `/inventory/tiles/bcortho/z/x/y.png`: their ERDAS WMS sends `access-control-allow-origin: (null)` so a browser cannot use it directly, and its nodata is opaque black, which the proxy turns transparent (brightest channel <= 4; very dark shadow can show as pinholes). Tiles outside the province's box are refused without an upstream call. Cold tiles hold a gunicorn worker ~0.5 s each, like the OPERA proxy.

**NOAA chart basemap (2026-11-05).** `noaa-chart` in `basemaps.js`: NOAA's Chart Display Service WMS (`gis.charttools.noaa.gov/.../MCS/NOAAChartDisplay/.../WMSServer`, ENC data in paper-chart symbology; `MCS/ENCOnline` is the same in ECDIS symbology), read directly — EPSG:3857, CORS echoes the origin, ~1 s a tile, no proxy. It rides the descriptor's `labelTiles` slot over Esri's ocean base, **from z7** (`labelMinzoom`): below that one tile draws every light and traffic lane in the Gulf. From z7 the chart is opaque over US waters and transparent elsewhere, so the ocean base shows outside coverage. **Layers 1–7 only**: 0 and 8–12 are display notes, data-quality triangles and overscale hatching. **The service draws depths in feet by default** (311 off Homer Spit is 95 m; land heights are metres either way); `DISPLAY_PARAMS` with `DisplayDepthUnits=1` switches soundings and depth contours to metres, percent-encoded in the tile URL. No other streamable source exists: the `MarineChart_Services/NOAACharts` tile cache is empty past z7 and the old raster-chart tile host is gone.

**Erosion rate overlays — built, evaluated, switched off (2026-11-05).** Hig's verdict after seeing both in dev: too little coverage to be useful. Nothing was deleted: `EROSION_ACTIVE = false` in `map.js` keeps the five rows out of `OVERLAYS` (and with them the *Erosion rates* category), the ramp keys stay in `views._RAMP_SPECS` like `dist-alert`'s, and the two data files are **not shipped** (not in git, not on R2). What was learned, so nobody re-derives it:

- **Herman et al. 2013** (Nature 504, 423–426, doi:10.1038/nature12877), global exhumation rates from a linear inversion (GLIDE) of ~18,000 thermochronometric ages. **The gridded result exists only as the paper's Supplementary Table, a 207-page PDF** (`…MOESM338_ESM.pdf` on static-content.springer.com): longitude, latitude, erosion rate (mm/yr), resolution, one block per interval. `tools/erosion/build_herman2013.py` reads it with `pdftotext -layout` (minus signs are a soft hyphen plus a non-breaking hyphen; five rows repeat verbatim in each block) into a GeoJSON of **4,116 grid nodes, 9,471 values** (2–0 Ma 4,000; 4–2 2,458; 6–4 1,679; 8–6 1,334; row count confirmed by a second extraction mode). Only nodes with resolution > 0.25 were published, at ~0.06–0.13° spacing around the dated samples, so it is point clusters, never a field. **Alaska: 316 nodes, all St. Elias–eastern Chugach** (58.3–61.4°N, 144.5–136.1°W), 0.15–1.26 mm/yr at 2–0 Ma, 119 nodes at 4–2 Ma, 11 at 6–4, none at 8–6. The age compilation is a separate spreadsheet (Extended Data Fig. 1 source data, 17,850 rows, ~414 in Alaska/Yukon); the GLIDE code and inputs are on Zenodo (doi:10.5281/zenodo.3992784), with no gridded output. Schildgen et al. 2018 (Nature 559) attribute the reported acceleration largely to spatial-correlation bias; Willett et al. 2021 (ESurf 9, 1153) is the authors' reply. No data licence (Nature supplementary material). Sources and the last built GeoJSON: `data/erosion_src/herman2013/`.
- **OCTOPUS v2.3** (Codilean et al. 2022, ESSD 14, 3695; CC BY 4.0; `octopusdata.org`, also https://ro.uow.edu.au/data/60), basin-averaged ¹⁰Be / ²⁶Al denudation rates with each sample's drainage basin. Open GeoServer **WFS** (`octopusdata.org/geoserver/wfs`, layers `be10-denude:crn_{int,aus,xxl,inprep}_{basins,outlets}`) and WMS (pre-styled, ~1.3 s a tile); **neither sends CORS**, so a browser needs a mirror or a proxy. Counts: global 5,376, Australian 297, large basins 261 (**concentrations only, every rate −9999.99**), UOW in-prep 157. 93 fields a basin; the rate is `EBE_MMKYR` ± `EBE_ERR` (mm/kyr, recalculated by OCTOPUS with CAIRN), `EBEGLA` is a glacier-corrected variant, −9999 / 'NA' are missing. Outlets carry only ids, so rates are joined by `OBSID1`. **Alaska + Yukon: 24 basins from two studies** — Matmon 2020 (Alaska Range, 17 basins, 196–3,934 mm/kyr where computed) and Bender 2018 (Yukon–Tanana, 7 small basins, 10–19 mm/kyr). `tools/erosion/build_octopus.py fetch` mirrors the two rate-bearing collections (250 MB of outlines, ~2 min, refuses a partial mirror); `tiles` packs them with GDAL's PMTiles writer (vector, z0–9, `basins` + `sites`, 20 MB, under a minute). **Sort the basins in Python, not with `ogr2ogr -sql ORDER BY`**: that held every outline in memory and added ~20 GB of swap in ten minutes beside the topobathy jobs. Mirror and last archive: `data/erosion_src/octopus/` (deliberately not `data/overlays/`, which the R2 sync pushes whole).
- **The display** put both on ONE log scale in mm/yr (`tools/erosion_color_rate.txt`, half-decade classes; `map.js` builds its `step` expression from `api/ramps/`): Herman as four rows, one per interval, so two can face each other across the wiper; OCTOPUS as basin fills with site dots. To bring it back: run the two builders, put `herman2013_rates.geojson` in `inventory/static/inventory/` and `octopus_crn.pmtiles` on R2 `overlays/`, set `EROSION_ACTIVE = true`, and write a Methods section from the bullets above (the one drafted in dev was never committed).
- **What stays live:** the **`features` overlay kind**, third in `OVERLAYS` after raster and `vector`: `ov.features.layers` (each a `suffix`, the paint properties the row's opacity drives, optionally `color: [paint prop, data prop, colour when missing]`), `lazyData` (a GeoJSON source filled on first show) and `popup(hits)`; `_ovEnsure` / `_ovApply` branch on it. One LSTools reference entry, `erosion` (priority 6), asks **the pane under the click** (`_swipe.map` right of the divider), since a right-pane-only overlay has no visible layer on the main map. Both worked in dev on both panes; with no such overlay registered they do nothing.

**Shaded relief overlays (2026-10-30).** Now in *Surface → DEM visualizations* in `_OV_CATS` (a category may carry `subs`; *Surface* holds *DEM statistics* and *DEM visualizations*, the latter with Contours): Hillshade and Preset (the lidar's `LIDAR_PRESETS`) of two DEMs nobody here hosts, shaded by the vendored maplibre-gl-demshade package (`/inventory/` uses it through `dem_shade_bridge.js`, not `dem_shade.js`). `mapterhorn` = the same spec `/lidar/` uses (512 px terrarium, maxzoom 13 + overzoom, sea 0 m → void); `arcticdem` = `DemShade.addImageServer` on PGC's public `di-pgc.img.arcgis.com/.../arcticdem_latest/ImageServer` (float32 TIFF exports, ~260 KB and ~0.5 s a tile, no renderingRule so **WGS84 ellipsoidal heights**; the old Esri `elevation2` ArcticDEM service is gone). Registered on first use in `_reliefSourceDef`. The rows carry `underlay: true`, which `_ovEnsure` places before the first non-basemap layer (`_ovUnderlayBefore`: under the basemap's labels, lidar, uploads and the other overlays). No zoom floor (Hig: zoomed out they show where there is data). `DemShade.loadTile` returns an `ImageBitmap`, not `{data}` — the shape to expect when probing tiles headless. **The ∿ profile and the Alt-click probe read ArcticDEM too** (2026-10-30): `LSDemRead.ARCTICDEM` is an `imageServer` source on the same PGC service, asked for `Height Orthometric` (EGM2008) rather than the raw ellipsoidal heights the shading uses (those sit ~14 m high at Barry Arm; orthometric reads ~1 m above Mapterhorn's NAVD88 in Anchorage and Palmer); its float32 TIFFs are decoded by `LSDemRead.decodeTiff` (uncompressed, strips or tiles). Asked only north of 50°N (`arcticCovers`), and dropped from the chart/popup when it returns no data. It reads the sea as ~0 m rather than a void. **Datum (2026-11-21):** inside Alaska the samples are moved from EGM2008 to NAVD88 (GEOID12B) as each tile is decoded (`datumShift: 'ak'` in `dem_read.js`; grid `dem_datum_ak.js`, 0.25°, built by `tools/build_dem_datum_ak.py`, good to ~0.05 m; the script tag sits before `dem_read.js` in the three templates that load it). The shift is +1.06 m at Petrof Lake, +0.1 to +2.1 m across the state; before it, ArcticDEM read a metre below 3DEP and the lidar on a profile and Hig took it for a DEM error. Canada gets no shift (Mapterhorn is EGM2008 there; the border in the grid is crude, ~15 km). The shaded overlay is untouched (ellipsoidal, shading only).

**Landscape preset (2026-12-24, first try; the design record. What changed before it shipped is in "Landscape shading as shipped" below).** The Preset for broad views: bands every **100 m** (same cyclic ramp), the slope ramp fed with the **60 m slope statistic** instead of the tile's own gradient, hillshade in Hard light over both. Rows `relief-mt-land` and `relief-adem-land` in *Surface → DEM visualizations*; in `/lidar/` the `land` box (URL `land=1`) puts it on the context shade (`ctxShadeUrl`), sun and exaggeration sliders applying, surveys untouched. All of it is `landscape_shade.js` (`LSLandscape`, `lsland://<source>/{z}/{x}/{y}?az&alt&ve&hs`), which computes nothing itself: bands and a grey hillshade are two tiles from a **second instance of the shading package** (protocol `demshade100`, `ramps.bandInterval: 100`, own worker and caches; sources copied on first use from the specs the bridge now keeps, `DemShade.sourceSpec(id)`, `fill` chain first), the slope colour is `LSSlope.tile('60', …)` (new: the baked `sp_slope_60` picture to z11, the in-page calculation at z12, decoded RGBA kept). A 256 px tile at z is one quarter of the 512 px slope tile at z − 1; past z13 the z12 slope tile is enlarged. Only the slope picture's COLOUR is used, at a flat 60 %, its alpha > 0 as the mask; since the pyramid averages premultiplied, a coarse pixel's colour leans toward steep ground (alpha 35 at 10°, 255 from 45°). The statistic is 3DEP for Alaska + 3 km whatever DEM draws the bands, so the ArcticDEM row mixes two DEMs and outside Alaska both rows are bands + hillshade. Checked 2026-12-24: the compositor equals the package's own bands + Hard light where there is no slope (max 1/255, tile 9/266/180), band colour equals the ramp of Mapterhorn's elevation mod 100 (max 2/255, tile 9/44/145). Cold tiles take 0.2 to 2 s. **Open for Hig:** interval and slope scale are constants at the top of the file (`INTERVAL`, `SID`); whether surveys in `/lidar/` should follow; whether the lidar dropdown in `/inventory/` wants it; ArcticDEM's coarse tiles are PGC's samples, not averages (see the difference rows below), so its bands are noisier zoomed out.

**Global slope for the landscape preset (2026-12-24, same day; supersedes the slope source in the paragraph above).** Hig, after seeing the first try: the slope has to be global for the preset to read uniformly. `tools/terrain/bake_slope_global.py` (its docstring is the reference) bakes the same 60 m chord measure for the planet from a local extract of Mapterhorn's planet file (`pmtiles extract --minzoom=10 --maxzoom=11 https://download.mapterhorn.com/planet.pmtiles`, 82 GB, 23 min, `/Volumes/Nunatak/terrain_src/mapterhorn_planet/`; their FAQ recommends the archives for bulk use and states no rate limit). Computed on the z11 grid (19 to 38 m), z10 for z7 blocks wholly north of 72°N or south of 60°S; coloured and averaged premultiplied as `bake_slope.py` does; **stored z0 to z10 as opaque colour + land mask** (alpha 255/0), WebP quality 50, archive `sp_slope_60_global.pmtiles`. Water is height <= 0 only (the Alaska flat-window rule would blank real lowlands at this quantisation, so Mapterhorn's +2.5 m sea cells in Prince William Sound get slope colour). `LSSlope.tile('60g', …)` reads it (`GLOBAL` table in `slope_scales.js`); `landscape_shade.js` uses `SID = '60g'`, `Z_SLOPE = 10`, enlarges past z11, and draws without slope if the archive cannot be read. Sample check: global z10 tiles 10/90/292 and 10/91/293 against Alaska's `sp_slope_60` at z10, mean colour within 3 of 255, rms 8 (compression). Sizes at quality 80 were 100 KB a z10 tile in the Alps, 55 Chugach, 34 west Siberia; 50 gives 65/35/18. A land block takes ~25 s alone, ~45 s with 8 workers; the run is `tools/terrain/run_slope_global.sh` (bake, top levels, pack to `terrain_build/pmtiles/`), resumable from `slope_global/done_blocks.txt`. Dev reads the archive through the `data/overlays/` symlink and the Nunatak mount; **production needs it on R2** (`rclone copyto`, one file, as for the DEM difference) before the code deploys, or the preset there is bands + hillshade. **Run result (2026-12-25):** 16,384 z7 blocks in 7 h 44 min with 8 workers, no failures; pack 4.5 min; 14.6 GB, 607,645 tiles. Checked in dev through `LSLandscape._render`: Chugach, Alps (z9 and z12), Netherlands, Himalaya, Amazon, the 72°N grid change, both sides of the antimeridian, Antarctica, z3; all drew with slope. Known looks: Antarctic and ice-sheet interiors show contour-like banding from the source's height quantisation; the ArcticDEM row draws the sea as a band colour because ArcticDEM carries a sea surface.

**ArcticDEM − 3DEP difference (prototype, 2026-12-17; dev only, not deployed).** Row `dem-diff-adem` in *Surface → DEM visualizations*: ArcticDEM minus Mapterhorn, subtracted in the browser by `dem_diff.js` (`lsdemdiff://adem-mt/{z}/{x}/{y}`, global `LSDemDiff`). Nothing is baked or hosted. Both DEMs come through `dem_read.js`, so the heights are the profile's: ArcticDEM as PGC's orthometric heights moved to NAVD88 in Alaska, Mapterhorn as published. A 512 px tile at zoom z is one Mapterhorn tile and ONE 512 px export of the same square from PGC (`LSDemRead.ARCTICDEM_512`, the `exportSize` field), so the grids share pixel centres and nothing is resampled; checked 2026-12-17 against the service's `identify` at 14 points of tile 13/660/2397 (rms 0.11 m at pixel centres, 0.35 m half a pixel either way). Deepest zoom 13 (4.8 m a pixel at 60°N; Mapterhorn's deepest in Alaska, where the 3DEP behind it is the IfSAR), with the z12 parent enlarged where Mapterhorn stops there. Clear where either DEM is void and where Mapterhorn is at or below 0 m; open sea never reaches PGC. Colour is PRGn as `/lidar/`'s difference uses it (green = ArcticDEM higher), square-root scale to ±50 m (`RANGE_M`), opacity rising with the difference. `dem_read.js` keeps every tile it decodes, which suits a profile; the overlay hands its tiles back through `LSDemRead.dropTile` once 48 newer ones have been read. `LSDemDiff._at(lon, lat)` reads one point from the console. **What it shows besides ground change:** canopy (ArcticDEM is a surface model, 3DEP in Alaska bare earth), two unstated years per pixel, and aspect-dependent bands on steep ground from horizontal misfit. **What a bake would add** (plan agreed with Hig 2026-12-17, to be decided after he has looked at this): ArcticDEM's `datamask` (its fill over lakes reads as data here), the `mindate`/`maxdate` rasters, speed (a tile now takes 1 to 2 s), and values instead of colours so it can be an analysis axis. PGC's mosaics are public COGs at `s3://pgc-opendata-dems/arcticdem/mosaics/v4.1/{2m,10m,32m}/<tile>/` (a 10 m `dem.tif` is about 255 MB per 100 km tile), streamable, so a bake needs no source download; scratch on Nunatak, output to R2.

**Shift-removed row and the lidar test (2026-12-17, dev only).** Most of what the difference shows on slopes is horizontal misfit between the two DEMs, 5 to 9 m, coherent over kilometres and different from place to place. Row `dem-diff-adem-fit` (`lsdemdiff://adem-mt-fit/…`) removes it per tile: where A is R moved sideways, `A − R = sx·dR/dx + sy·dR/dy + k`, so one least-squares fit gives the shift (`fitBlock` in `dem_diff.js`: ground steeper than 5° only, refitted five times dropping residuals beyond 3 scaled median deviations, so thinned ice, trees and ridge errors do not steer it). Each tile is fitted in four quarters, Mapterhorn is resampled by the shift (bilinear between quarter centres), and the fit is repeated once on the result because the shifts exceed a pixel. Vertical differences are kept. Tile edges can step, since every tile fits alone. The in-page fit matches an independent numpy fit of the same blocks (Kachemak south shore tile 13/654/2402, Anchorage hillside 13/689/2328) to about 0.5 m. `LSDemDiff._offset(moving, fixed, z, x, y)` gives where one source sits relative to another in metres east/north for any two `dem_read.js` sources. **Against lidar** (each DEM fitted to every public survey, up to five z13 tiles each; 155 tiles on 42 surveys, 50 tiles on 19 surveys after keeping those with over 60,000 sloping pixels and a residual spread under 2 m for both DEMs): ArcticDEM sits a median 2.5 m from the lidar (quartiles 1.5 and 3.3, 90th percentile 5.1), 3DEP 3.8 m (2.3, 4.6, 5.6); 3DEP is the farther one in 37 of the 50; of the ArcticDEM-to-3DEP shift, about 0.6 lines up with 3DEP's own offset and 0.4 with ArcticDEM's. Neither is clean and the direction changes by region: Eagle River / Glen Alps 2024 have 3DEP 4.5 m east and ArcticDEM 2.3 m north; Sitka 3DEP 7.6 m south, ArcticDEM 4.3 m west; Mat-Su 2011 has ArcticDEM 7 to 10 m north and 3DEP within 1 m. **That last case is not a test of the IfSAR**: where 3DEP reads within a metre of an older lidar survey it is probably that lidar, mosaicked into 3DEP, so the figures flatter 3DEP wherever that happened. The three fits close (ArcticDEM-lidar minus 3DEP-lidar against ArcticDEM-3DEP) to a median 1.1 m, which is the precision of any one tile's numbers. Not examined: how the shift behaves across ArcticDEM strip seams. For a bake this means the shift map is relative (one DEM onto the other), fitted in ~1 km blocks as a first pass and smoothed; it cannot be credited to one DEM.

**Difference rows, second round (2026-12-17, dev only; this supersedes the zoom range, the 5° floor and the main-thread fit in the two paragraphs above).** (1) **Every tile is the full-resolution difference, averaged.** Hig saw large discrepancies zoomed out that vanished zooming in. Cause: PGC's service samples when asked for a coarse tile, it does not average (at 68.3°N 149.6°W its z9 tile sat a scaled median deviation of 12 m from the mean of its own z11 data; Mapterhorn's sat 0.4 m from its own). One 2048 px export averaged 4×4 equals sixteen z11 tiles averaged, exactly, so the service is honest at any size asked; only its coarse answers are not. So `dem_diff.js` subtracts and fits only at z13 (`baseTile`) and a coarser tile is the mean of its four children (`diffTile`, checked: a z11 pixel equals the mean of the 4×4 z13 block under it to 0.0000 m). That is 4 PGC exports for a z12 tile and 16 for z11 (about 10 s a tile, a z11 screen takes two minutes), so the rows draw from zoom 11 (`Z_MIN`, source `minzoom`) and **anything coarser needs the bake**; PGC's 10 m mosaic product is the input for that, not this service. A 2048 px export is 17 MB and 8 s, so asking PGC for bigger images is no shortcut. (2) **The fit and subtraction run in a worker pool** (`subtract`, stringified with the fit functions as `slope_scales.js` does): sixteen fits a tile on the main thread froze the page. The DEM tiles are copied to the worker, not transferred, because they are `dem_read.js`'s cache. The worker source was run alone in node on a synthetic surface shifted (1.3, −0.9) px: recovered to 0.001 px, residual 0.01 m. (3) **Slope floor of the fit raised from 5° to 12°.** On glacier tongues, thinning that grows down-glacier reads to the fit as a shift; at 5° it moved whole quarters of Grewingk Glacier and they showed as blocks. Faint block edges remain on icefields; a bake should fit with an ice mask and smooth the field. (4) **Scale**: the shift-removed row saturates at ±20 m (`RANGE_M` per variant), the raw row stays ±50 m. (5) **Grey** = land where ArcticDEM is void (`VOID`), so no data is distinguishable from no difference. Hig's decision the same day: the aspect-dependent bands along ArcticDEM strip edges (e.g. 68.30519, −149.62571) are acceptable; do not chase them with heavier orthorectification.

**Pilot bake of the difference (2026-12-17, dev only, uncommitted).** `tools/terrain/demdiff/bake_demdiff.py` (its docstring is the reference) does the subtraction once on the z12 grid with ONE smooth shift field, and averages values out to z5, so the layer draws at any zoom. Row `dem-diff-bake` (`lsdemdiff://bake/…`, `bakedTile` in `dem_diff.js`) reads `/overlays/dem_diff_pilot.pmtiles`; the archive is on Nunatak (`terrain_build/pmtiles/`, 1.08 GB, 5,297 value tiles) behind the `data/overlays/` symlink and the local-only `nunatak_overlays` compose mount (the dev container had been created without that mount and was recreated with `docker compose up -d`). Region 152–146°W, 59.2–62.2°N (Kenai to Prince William Sound and the Matanuska): 324 z10 chunks, 273 with land, 22 ArcticDEM 10 m tiles streamed, 20 minutes end to end on 4 workers, under 1 GB a worker, 12 GB of scratch in `terrain_build/demdiff_pilot/` (the cache of both DEMs per chunk; safe to delete, `--stage fetch` rebuilds it). **Inputs:** PGC's 10 m mosaic COGs over `/vsicurl` (`<row>_<col>` 100 km tiles in EPSG:3413 from −4,000,000 m; tiles at the mosaic's edge are cropped, e.g. `46_07` is half a tile), `datamask` 0 → void, ellipsoidal → NAVD88 with `build_dem_datum_ak.py`'s pieces; Mapterhorn z12 from the slope bake's tiles; the glacier outline in `permafrost_src/glaciers`. **Shift:** per 128 px block (1.2 km), off ice, ground over 12°, robust; 3 × 3 median, Gaussian fill and a 0.7-block soften; a second round on what is left. About half the blocks can be fitted (41,343 of 82,944); median shift 6.2 m, 90th percentile 11.1 m, and 1.6 m left after the smooth field. On ground over 25° off ice the difference's scaled median deviation per chunk goes 4.18 → 2.59 m. Smoothing is not what limits that (5 × 5 / 1.0 gave the same): the fit's own residual is 1.5 m. **Check against the live row:** the baked z12 tile 12/330/1198 (Grewingk) minus the live shift-removed difference (a different ArcticDEM product, PGC's service, the browser's datum grid and a per-tile fit) has median 0.01 m and scaled median deviation 0.52 m. **Value tiles:** PNG, R,G = round(m × 10) + 32768, alpha 0 = no data, blue 255 = ArcticDEM void on land; coloured in the page, so the range is not baked in. **Scaling to the state:** about 15 × the pilot, so roughly 16 GB on R2 at z12 (4 GB if stopped at z11) and about 5 hours. **Not done:** mindate/maxdate, the uncorrected difference as a bake, an analysis axis, anything outside the pilot box.

**Statewide bake of the difference (2026-12-17; on R2 and deployed the same day after Hig's dev test).** The pilot above run for all of Alaska: `bake_demdiff.py --stage all --workers 6` (no `--bounds` = every z10 chunk with a Mapterhorn z12 tile on Nunatak, the slope bake's Alaska + 3 km footprint). Archive `dem_diff_adem_3dep.pmtiles`, 22.0 GB, 122,232 value tiles, z3 to z12, on Nunatak `terrain_build/pmtiles/` behind the `data/overlays/` symlink; production reads it from R2 `overlays/` (pushed as one file with `rclone copyto`, not with `r2_sync_overlays.sh` pointed at that folder, which would also push the dev-only `sp_creq` archive beside it). **The row that ships** is `dem-diff-adem-3dep` ("ArcticDEM − 3DEP (elevation difference)", `lsdemdiff://bake/…`, no source `bounds` because the western Aleutians are past the antimeridian; a missing tile is answered with a clear tile so the map finishes loading). The two live rows (`dem-diff-adem`, `dem-diff-adem-fit`) are kept on the dev machine only, by the same hostname test as `CREQ_ACTIVE`. The pilot row id `dem-diff-bake` never left dev and is gone. **Run:** 6,580 chunks (6,154 with data, 395 sea, 31 without ArcticDEM or off GEOID12B), 279 ArcticDEM tiles (names from the bucket listing, not probed), 3 h 40 min (fetch 2 h 10, two fit rounds 1 h, apply 27 min), no fetch errors; 246 GB of scratch in `terrain_build/demdiff_ak/` (the per-chunk cache of both DEMs; needed only to refit or re-apply without refetching). **Antimeridian:** chunk x counts on below zero for the Aleutians west of 180° so the shift field is one array; the ground and the written tile use x mod 2^z. **Numbers:** 701,696 blocks fitted; median shift 4.1 m, 90th percentile 10.0 m; 1.4 m left after the smooth field; difference on ground over 25° off ice, scaled median deviation per chunk, 1.95 → 1.30 m (4,610 chunks). **Checks:** a pilot chunk refetched through the statewide path equals the pilot to 3e-5 m; five tiles (z12, z9, z6) of the statewide archive equal the pilot archive's (median and scaled deviation of the difference 0.00 m); tiles at Attu, Semisopochnoi (west of 180°), Unalaska, Juneau, Ketchikan, Utqiagvik, Nome, St Lawrence, Denali and the Brooks Range read plausibly (lowland medians within 0.3 m of zero, Southeast +2 to +3 m as forest). **Not examined:** seams between IfSAR collection blocks (a faint straight-edged green band shows across the northern Brooks Range foothills at state scale), and the ground a few km inside Canada, where the reference is not 3DEP. **Not done:** mindate/maxdate, an uncorrected bake, an analysis axis.

## Radar coherence overlay (Sentinel-1, summer)

One statewide pyramid, `/tiles/coherence/summer/`, built by
`tools/fetch_coherence.py` + `tools/build_coherence_tiles.sh` from the
Sentinel-1 Global Coherence Dataset (Kellndorfer et al. 2022, CC BY 4.0, free
and unauthenticated on AWS Open Data). It lives in the **InSAR** overlay
category because its first job is to say where the OPERA velocity layer above
it can be believed.

**Why it ships**, per Hig after looking at it: low-coherence patches sit over
some very active landslides and it "highlights a few that are otherwise easy
to miss" — a second, independent way for an active slide to announce itself.
That, not the InSAR-validity reading, is what earned it a place.

**Winter was built and cut** (2026-09-10): it wins in the dry interior and
loses badly on the wet-snow coast, and on the map it added nothing summer did
not already show. The route regex and both build scripts still accept any
season, so re-baking one is a command, not a code change.

- Source tiles are 1x1 degree, uint8 **PERCENT** coherence (not 0-255),
  nodata 0, ~93 m, EPSG:4326. **The tile name is the UPPER-LEFT corner** —
  N61W150 spans lat 60..61. They are **not true COGs** (no overviews, 6-row
  strips), hence the local bake. Alaska is 666 tiles, ~450 MB a season for
  COH12; `tau`/`AMP` are ~1.9 GB, so check before reaching for those.
- **The ramp is banded, and not only for readability.** Coherence is
  speckle-noisy at 93 m, so a continuous ramp gives every neighbouring pixel
  a different colour and PNG cannot compress it: the first cut was **902 MB**
  for Alaska (78 kB/tile, against 33-43 kB for every other pyramid here).
  Banding took it to **270 MB**. Bands are written as entry PAIRS so gdaldem
  interpolation yields hard edges without `-nearest_color_entry`; verified
  100% of opaque pixels land exactly on a band colour.
- Transparent below 20%, because Alaska in summer is mostly below that
  (median 16%) and an opaque floor would blanket the state in meaningless
  colour.
- `PROCESSES=1` — gdal2tiles' multiprocessing path dies under QGIS's bundled
  Python (`module '__main__' has no attribute '__spec__'`), same as the other
  build scripts here. The warp-reuse cache under `KEEP_TMP` is keyed on
  season/pol/var; a season-agnostic key would let a winter run silently reuse
  the summer warp.

**How to read it — measured precision vs. real roughness.** These are not the
same thing, and conflating them is the easy mistake:

- **Precision is high.** Over genuinely uniform open water (Cook Inlet, true
  coherence ~0) the product reads median 3 %, **sd 1.0 %**, max 7 %. The
  seasonal median has averaged the per-pair estimator noise right down.
- **The field is genuinely rough.** Pixel-to-pixel scatter on land in coherent
  terrain is ~6 points (5x5 detrended). Since precision is ~1 point, most of
  that 6 is REAL ground variability at 93 m, not measurement noise.
- **So a gap is believable at patch scale, not pixel scale.** A single 93 m
  pixel can sit a whole 10 % band either side of its neighbours. Averaging
  3x3 (~280 m) drops the sd of the mean to ~2 points, which is well inside
  one band. The landslide cases work because they are big: a patch at 20 %
  inside terrain at 50 % is a 30-point drop — unambiguous at any scale.
  Distinguishing 25 % from 35 % in one pixel is not.
- **Read it relative to surroundings, never against an absolute threshold** —
  the baseline swings from 4 % (water) to 50 % (Talkeetna) by land cover.
- **The shipped `rmse` band is NOT the precision of COH12.** It is the
  residual of the exponential-decay fit across COH12/24/36/48 (median ~10
  coherence points here, and *larger* where coherence is high). A big residual
  means coherence does not decay exponentially at that pixel, which is its own
  signal, not an error bar on the value you are looking at.
- **The biggest interpretive limit is temporal, and nothing ships to fix it.**
  This is a seasonal MEDIAN: a pixel at 20 % might be steadily 20 %, or 50 %
  for half the season and 0 % for the other half. There is no temporal-variance
  band. So a low patch says *something decorrelates here*, never *when*. And
  low coherence has several causes — water, wet snow, dense vegetation, and
  motion — which this product alone cannot separate. What makes the landslide
  cases legible is context: a low patch with a slide-like shape inside ground
  that is otherwise coherent.

**What the data actually says**, measured rather than assumed — the intuition
"bare rock high, vegetation low" is wrong for Alaska. Median coherence over
~1.5 km boxes, summer / winter:

| Talkeetna Mtns 50 / 44 | Anchorage urban 46 / 18 | Kenai lowland 43 / 18 |
|---|---|---|
| **Koyukuk tundra 7 / 20** | **Chugach nr Valdez 8 / 4** | **Columbia Glacier 5 / 4** |
| open water 4 / 4 | | |

Steep snowy coastal alpine ground is the worst case in *both* seasons, and
the dataset's own layover/shadow mask does not single those sites out, so it
is snow and ice rather than radar geometry. Winter is not a uniform
improvement either: it wins in the dry interior and loses badly on the
wet-snow coast. Consequence worth stating plainly: this layer does **not**
give a route to talus activity — 93 m is too coarse for it, and the terrain is
radar-dark besides. Its value is the active-landslide flagging above.

## OPERA DIST — surface disturbance overlay

One overlay on the inventory map, **Surface disturbance — annual**
(`dist-ann`), backed by NASA GIBS's ready-coloured Web-Mercator tiles for
`OPERA_L3_DIST-ANN-HLS_Color_Index`. `inventory/dist.py` proxies and disk-caches
them (`data/dist_tiles/<layer>/<date>/<z>/<x>/<y>.png`, `.404` markers,
`purge_dist_tiles`); `map.js` recolours them through the `distcolor://`
protocol. Routes: `tiles/dist/<alert|ann>/<date>/<z>/<x>/<y>.png`,
`api/dist_dates/` (GIBS time domain), `api/dist_coverage/` (below).

- **GIBS axis order is `z/y/x`**, unlike every other tile route here. The swap
  happens once, in `_upstream`. Verified by md5 against the upstream URL.
- **GIBS paints class 0 "no disturbance" opaque #121212** — fine for a
  Worldview backdrop, fatal for an overlay (~97% of a tile). `_distLut` holds
  the PAINTED classes 1-8 only, so class 0 *and anything unrecognised* fall
  through to transparent. Matching class 0 by colour instead would mean one
  missed match paints near-black over the whole map.
- **Colours are ours, not GIBS's** — `tools/dist_color_status.txt` is the
  source of truth and also feeds the colour key and export legend via
  `api/ramps/`. Darkness = importance (certainty x recency), so *confirmed* is
  darkest and *finished* steps back; magnitude rides the same channel. The red
  is hue 353, not 0: the trace of blue is what keeps the freshest class
  separable under red-green CVD.
- **`api/dist_coverage/`** resolves "latest" against the viewport rather than
  the calendar, because the daily product publishes only that day's granules.
  Probes at a low zoom, crops to the viewport in tile-pixel space, walks back
  at most 20 dates. The zoom floor is 0 so the 6-tile budget is always
  satisfiable — with a floor of 3 an all-Alaska view fell through to 64 tiles.
- **Every overlay row has a collapsible colour key** (`_rampLegendEl`), fed by
  the same `api/ramps/` the PNG export uses.
- **`date=all`** (annual only) serves a MERGED composite of every year — the
  cumulative disturbance footprint, which is the view a landslide inventory
  usually wants. It merges in **palette-index space**: GIBS sends 8-bit
  colormap PNGs whose index IS the class code and all years share one palette,
  so the merge is a per-pixel index pick and the output is byte-compatible
  with a single-year tile (the client needs no special case). Which class wins
  is the ramp's own darkest-first importance order, not a second ranking —
  `tools/check_dist_palette.py` asserts that, and that map.js agrees with the
  ramp file class by class. The three year-fetches run concurrently, so a cold
  merged tile costs 1.2x a single year rather than 3x; warm it is identical
  (~6 ms), and annual composites never change so the cache is permanent. Cache
  dir is `ann/_all_<first>_<last>_<n>/`, and the client folds the year set into
  the `?v=` token, so a new annual release lands in a fresh cache rather than
  staling the old one.

### The daily layer is retired (2026-09-10) — `DIST_ALERT_ACTIVE = false`

Built, evaluated against real events, switched off; nothing was deleted, and
one line in `map.js` brings it back. Why, so nobody re-litigates it blind:

- **~Half of Alaska is unobserved on any given date** (50.5% data / 20.1%
  no-data / 29.4% no tile, Talkeetna box, 2026-09-08). An empty view reads as
  "no disturbance here".
- **It does not resolve progressive change**, which was the reason to want
  daily. The one unambiguous event tested — a Nepal landslide at
  28.288/85.518 — was a single step: 1.62 km2 of >=50% vegetation loss, every
  pixel dated 2026-08-26, next-largest date 76 px.
- The Alaska daily signal was dominated by **seasonal snow** (86% of generic
  detections at Portage fall in October) and by the alert layer's own **annual
  reset**, which makes disturbance appear to vanish each year.

### Limits that bite, and are not obvious

- **VEG only.** GIBS publishes no `GEN-*` (generic / non-vegetated) layer on
  either projection endpoint, so the overlay is blind above treeline — bare
  rock, talus, fresh debris. `GEN-*` exists only in the LP DAAC COGs; read it
  with `tools/imagery/dist_probe.py`.
- **Permanent snow and ice are masked outright.** Never-observed fraction,
  stacking a season of granules: Columbia Glacier 32.4%, Portage 21.4%,
  Kachemak 7.8%, non-glaciated Talkeetna 0.0%. Not water (only 2% of
  DATA-MASK water goes unobserved). The mask is a fixed footprint, so ground
  newly exposed by glacier retreat — the most interesting ground on a
  retreating tidewater glacier — stays masked. A supraglacial landslide
  (Iliamna, Aug 2026) is invisible.
- **Nov-Jan blackout** at Alaska latitudes: 3 DIST-ALERT granules in all of
  December 2025.
- `DATA-MASK` is the CURRENT acquisition; `*-DIST-STATUS` is carried-forward
  state and stays populated through cloud. **Rank granules by clear-land
  fraction, never by date.**
- `VEG-ANOM-MAX` is uint8 **percent**; every `GEN-*` metric and both
  `*-DIST-CONF` are int16 **unitless 0-32000**. Not comparable.
- `*-DIST-DATE` is days since **2020-12-31**; value 0 means *never disturbed*.

Research tools, kept but not shipped: `tools/imagery/dist_probe.py` (read any
DIST layer from the COGs for a point, VEG vs GEN side by side) and
`tools/imagery/dist_animate.py` (animate from GIBS tiles; accumulates by
default, because raw daily playback strobes on the coverage gaps).

## Susceptibility

**Colours: purple since 2026-11-25.** The four models were baked on
ColorBrewer yellow-orange-red, which sat under the pink (obvious creep) and
yellow (subtle creep) dots. Hig chose the purple arm of the InSAR ramp
(`#e7d4e8` → `#c2a5cf` → `#7b3294`; alpha as before, faint at the low end).
The archives the map reads are `susc_lw_purple`, `susc_n10_purple`,
`susc_dggs_purple` and `susc_nasa_purple`, made from the yellow-red ones by
`tools/recolor_susc_archives.py` (the USGS source grids are not on Hig's
machine): same tiles, same addresses, every pixel moved to the new ramp by
its green value, which falls monotonically along YlOrRd and so also carries
the pixels averaged at low zoom. Checked by `tools/check_susc_purple.py`: tile counts equal, every
opaque pixel at each raster's own zoom is one of the ramp file's class
colours, alpha unchanged against the old archive. `tools/susc_purple_ramps.py` holds
the mapping and writes the four ramp files; edit the tables there, not the
`.txt` files. The yellow-red archives are still on R2 and nothing reads them.
For one day (975313d) the browser did this mapping per tile through a
`susccolor://` protocol; that is gone. Wherever the paragraphs below say
yellow, orange, red or YlOrRd, or name `susc_lw` and the like, they describe
the first bake. The wider plan this came from (move the rainbow landform rows
and DIST off red too; leave slope, temperature, aspect, glaciers alone) is not
started.

**Susceptibility tiles** (self-hosted): USGS Slope-Relief Threshold models (Belair et al. 2024, 90 m). **Alaska coverage** — this is why they're self-hosted rather than the old `tiles.arcgis.com/.../US_Landslide_Susceptibility` MapServer, which is conterminous-US only.

How it works (pre-colored tiles):
- `tools/build_susc_tiles.sh` reprojects each AK GeoTIFF (EPSG:3338, Int32 0–81 = count of susceptible 10 m sub-cells per 90 m cell, NoData = 2147483647) to EPSG:3857, clips to an Alaska window (the Aleutians straddle the antimeridian; an unclipped warp yields a globe-width canvas), bakes color with `gdaldem color-relief`, tiles z3–10 (XYZ), and prunes fully-transparent ocean tiles. Output: `data/susc_tiles/{lw,n10}/{z}/{x}/{y}.png` (gitignored, never in the image).
- **Color scheme = discrete frequency-ratio classes** derived from sampling the models at the 314 catastrophic source centroids (see *Susceptibility analysis* below). Per-model break files: `tools/susc_color_n10.txt` (breaks `0 / 1–62 / 63–80 / 81`) and `tools/susc_color_lw.txt` (`0 / 1–74 / 75–80 / 81`) → Low / High / Very High (value 0 transparent). The script picks `tools/susc_color_<model>.txt` if present, else the shared `tools/susc_color.txt`. **To recolor / re-break: edit those files and re-run the script** (cost = re-tiling, a few minutes).
- **Why pre-colored, not recolored client-side:** MapLibre GL JS (5.5) does **not** implement Mapbox's `raster-color`/`raster-value` paint properties — confirmed absent from the 5.5.0 bundle — so a single-band value raster can't be colorized in the browser without a custom WebGL layer. `map.js` renders the tiles as a plain raster layer (`raster-opacity: 1`; per-pixel alpha is in the tiles).
- Served by the `susc_tile` view in `landslidescience/urls.py` at `/tiles/susc/<model>/{z}/{x}/{y}.png` with an immutable cache header. `data/` is volume-mounted (`docker-compose.yml`) in both dev and prod, so one route serves both. The build script runs locally (the web container has no GDAL); tiles ship to the droplet via a **separate** rsync (the main deploy rsync excludes `data/`).
- **Cache-busting:** tile URLs are not content-hashed but carry a 1-year immutable header, so `map.js`'s `SUSC_TILE_V` token is appended (`?v=N`) and **must be bumped whenever the tiles are rebuilt with different pixels** (recolor/reclass), or clients keep the stale image. Currently `v2` (discrete classes; v1 was the continuous YlOrRd ramp).
- Snapshots: tiles are not bundled (too big); `susTileBase` stays `/tiles/susc/`, so a toggled overlay is simply inert in an offline bundle.

**DGGS susceptibility (third model, 20 m).** Alaska DGGS *Susceptibility to deep-seated landslides in Alaska* (PIR 2025-3, Wikstrom Jones & Larsen, doi:10.14509/31691) — rock strength (3 classes, from the 1:1,584,000 state geologic map) crossed with slope class (8 bands, from the 5 m IFSAR DTM), giving susceptibility classes 0/3/5/6/7/8/9/10 plus a lake-river-glacier class.

DGGS publishes it **only as a dynamic ArcGIS MapServer** — no download, no tile cache, no image service; the report itself is a PDF and a map sheet, and the whole portal was searched. That service is also unreliable (504 for half an hour on 2026-09-19, flapping after). So the raster is **recovered** by `tools/harvest_dggs_susc.py`: ~1,125 requests of 4096 px at 20 m in EPSG:3338, one output pixel per source cell, rendered symbology decoded back to integer classes. Three measurements make that exact and are recorded in the tool — the source is a 20 m grid on a 20 m phase (100% of colour runs even-length *and* even-start at 10 m/px), the nine legend colours come back exact with no antialiasing, and the 4096 px service cap makes the state 1,125 requests rather than a million tiles. Licence permits reuse with attribution and requires describing modifications; both are stamped into every chunk's GeoTIFF tags.

- Tiles: `tools/build_dggs_susc_tiles.sh` → `data/susc_tiles/dggs/`, served by the same `susc_tile` view (`/tiles/susc/dggs/…`), cache-busted by `DGGS_SUSC_V` in map.js. Colour ramp `tools/dggs_susc_color.txt` is the USGS YlOrRd ramp sampled at `class/10`, so the three layers read on one scale; class 0 transparent like theirs.
- **The tiling bound is derived, never written down** (`tools/dggs_susc_bounds.py`). A raster's reported `wgs84Extent` comes from its four **corners**, and under Alaska Albers a corner is not the extreme latitude — the top edge bows north of both its ends. Hardcoding from the corners cut the tiles at **67.65 N** while the data reached **71.53 N**, silently losing the Brooks Range and the North Slope. The tool samples all four edges.
- The raster crosses the **antimeridian** (data to 179.9 E), so a single warp to Web Mercator spans the globe and produces non-square pixels. The script warps the two sides separately; XYZ tiles merge with no seam.
- `inventory/susc_dggs.py` is a live proxy of the same service, kept as a fallback (and as the record of why proxying was needed). The overlay reads the baked tiles.

**NASA global susceptibility (fourth model, ~1 km; 2026-11-05).** Row `susc-nasa`: Stanley & Kirschbaum (2017, doi:10.1007/s11069-017-2757-y) in the February 2023 update, the only file NASA still distributes (`gpm.nasa.gov/sites/default/files/downloads/global-landslide-susceptibility-map-2-27-23.tif`, 33 MB; their map server `maps.nccs.nasa.gov` no longer resolves). 30 arc-seconds, 72°N–60°S, Int8: 0 = sea (transparent), 1–5 very low … very high. `tools/build_nasa_susc.py` downloads it to `data/susc_src/nasa/`, colours exact classes from `tools/nasa_susc_color.txt` (YlOrRd like the other three), tiles z0–8 globally (nearest at z8, averaged below) and writes **`data/overlays/susc_nasa.pmtiles`** (19,393 tiles, 307 MB) — PMTiles through `/overlays/`, not a tree under `data/susc_tiles/`, because of the droplet's disk. Checked at 412 points against the source (4 differ, all at cell edges). **An analysis axis since 2026-11-07** (`nasa` in `quantities.py`: ordinal classes 1–5, nodata 0, warped nearest onto the lattice by the cube builder; 196 of 197 random lattice cells agree with a direct read, 17 of 17 landslide centroids agree with `gdallocationinfo`; reviewed-area km² by class 1→5: 510k / 407k / 319k / 188k / 71k). No slider.

**Susceptibility value sliders.** Each landslide's sampled n10/lw value (0–81) comes from `inventory/static/inventory/ls_quantities.json` (every axis-capable quantity at every centroid — see *The analysis panel*), produced offline by `tools/analysis/sample_quantities.py` because its source rasters (17.7 GB) are not on the droplet (the container has rasterio; the sampling itself takes seconds); committed, so it goes stale when landslides are added/moved (`--centroids` refreshes the centroid file from the **production** database first, `--from dev` from dev — until 2026-10-31 it read dev, whose ids above 1489 are different records, so eight prod landslides carried dev test records' values) — the analysis panel's note counts the landslides missing from it and names the command, so staleness is visible rather than silent. `map.js` merges `lw`/`n10`/`dggs` into the point features and the two dual-handle sliders in the Inventory filter panel filter on them (reusing `_setupDual`/`addRangeFilter`), with a live "N of 1424 in range" readout. Key finding from the analysis: catastrophic source values **saturate at the 81 ceiling** (median 81; ~53% n10 / ~68% lw at max), both models score AUC ~0.96–0.97 (lw marginally higher), so the predictive signal is a sharp low-vs-high contrast rather than a graded ramp — which is why landslide-quintile bands collapse and FR-based class breaks are used instead.

Task #69 (self-hosted recolorable susceptibility) — **done**. Follow-on: sample lw/n10 values at each landslide centroid and expose susceptibility-based filtering — **done** (sliders + scatter above).

**Surface picker (2026-12-25; Hig: the group had grown awkward).** In the `/inventory/` overlay list the Surface group is no longer four nested lists of rows. It is two toggles and a pull-down (source: Mapterhorn / 3DEP or ArcticDEM; kind: Visualization or Statistics; type), then the one chosen row with its usual box, opacity and key, then Contours, which sits over any of them. The picker says which layer and the row's box says whether it is on: with a surface layer on, a change swaps it; with none on, it only changes the row offered. The tree is `picker` on the `surface` entry of `LSOverlays.CATS` and the builder is `_ovPicker` in `map.js`. It names the same rows by id, so the URL, stored views, the analysis axes and `/lidar/compare/` (which still reads `subs`) are unchanged; a stored view with several surface rows on shows each of them until the next choice leaves one. Where the tree is not square: the statistics are the 3DEP 60 m grids (listed under Mapterhorn / 3DEP, with the exploratory ones in their own pull-down group), and ArcticDEM's statistics are its differences from 3DEP. A new surface row must be added to `picker.options` as well as `subs`; one in neither list is still drawn as a plain row under the picker.

**Landscape shading as shipped (2026-12-25).** Differences from the two paragraphs above. (1) **Slope source:** the global archive `sp_slope_60_global` everywhere (`LSSlope.tile('60g', …)`, `Z_SLOPE = 10`), so outside Alaska the rows have slope too; in `/lidar/` a survey uses its own pyramid's slope (docs/LIDAR.md). The archive's alpha is now a coverage weight, tapering at the shore. (2) **Flat ground carries no slope colour** (Hig: the green was added to mark flats on plain slope shades, and the bands do that already). In `landscape_shade.js` `FLAT = 'clear'`: the share of the ramp's flat green in a slope pixel is read from its colour (`(G − max(R, B)) / 143`, 1 at 0°, 0 from 10°), the green is replaced by the 10° white and the mix weight scaled by what is left, so no re-bake was needed. Averaged low-zoom pixels that mix flat and very steep ground keep a faint cast. `localStorage lsland_flat` = `green` or `white` overrides for comparison (`white` only in the landscape shading). The same rule in the 5 m Preset is the shading package's `ramps.slopeClearBelow: 10`, set in `dem_shade_bridge.js`: it applies wherever banding is drawn (`md > 0`), so slope without bands keeps its green, and it reaches every user of the bridge (`/lidar/`, `/lidar/compare/`, the `/inventory/` relief rows and lidar). The vendored build must be rebuilt from `~/Claude_projects/maplibre-gl-demshade` (`npm run build`, copy `dist/maplibre-gl-demshade.iife.js` and its map). (3) **Where it is chosen:** the Surface picker in `/inventory/`; the layer stack in `/lidar/`, on survey and context alike. (4) **Full resolution** (`ls_hires.js`, docs/MAP_UI.md) quadruples these tiles and their compositing.
