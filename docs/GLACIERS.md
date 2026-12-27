# /glaciers app

Glacier identity and retreat histories, flow tracers, IceBridge points, the experimental gate.

## Since 2026-11-16: a glacier browser, retreat histories first

Plan, decisions and the source survey: [GLACIERS_PLAN.md](../GLACIERS_PLAN.md).
Phases 0–2 are built (see docs/STATE.md for whether they are deployed). What
follows is the plumbing; the sections further down, written when the page was
only a flow viewer, still describe the Flow tab and the overlays.

**Three files where there was one.** `glaciers.js` is the page shell (map,
basemap, raster overlays, IceBridge points, tabs, URL hash, `window.GL`).
`gl_retreat.js` is the Retreat tab. `gl_tracers.js` is the tracer engine,
moved out mechanically with the engine code unchanged, **loaded only when the
Flow tab is first opened** and stopped (frame loop off, canvas hidden) while
another tab shows. Clicks, cursor and the popup slot go through `LSTools`,
as on `/inventory/` and `/lidar/`.

**Tabs and the hash.** `tab=retreat|flow|layers` is always written. A link
with `site=` or `t=` and no `tab=` is a pre-tabs flow link and opens on Flow.
Retreat adds `g` (selected glacier), `yr` (year bar), `src` (sources on;
absent = all), `gc=0` (ice cover off). Params a not-yet-loaded module owns
are carried through untouched.

**Identity: `glaciers`, keyed by RGI 7.0 id, not GLIMS id.** RGI 7.0 region
01, 27,509 rows, from the GLIMS WFS (no login). RGI gives one GLIMS id to as
many as eight glaciers (135 ids are shared), so the GLIMS id is an attribute.
Only 661 rows have a name. Deep link: `/glaciers/g/<id>/`.

**Mirrored sources: `glacier_obs`.** One row per published feature,
publisher attributes verbatim in `props`; beside them our reading (`kind`
outline / debris / terminus, `glacier_id` + `link_how`, `date_min`/`date_max`).
Registry, readers, matching rules and the schema are all in
`glaciers/sources.py`. A fetch replaces one source in one transaction and is
count-checked.

| Source id | What | Rows (dev, 2026-11-16) |
|---|---|---|
| `glims` | GLIMS outlines, Alaska box, via WFS | 68,760 (63,558 matched) |
| `nsidc0634` | McNabb & Hock tidewater termini 1948–2012 | 10,333 |
| `usgs_glacier_bay` | USGS Glacier Bay termini 1700–2019 | 233 (151 matched) |
| `usgs_benchmark` | USGS benchmark margins, Alaska | 46 |

- **GLIMS has no primary key over WFS**, so `startIndex` paging has no stable
  order. The fetch cuts the box into cells, asks each whole, and recognises a
  feature that straddles an edge by content. The total is checked against
  the server's.
- **Matching** (`link()`): GLIMS by id where the id names exactly one of our
  glaciers, else by largest overlap; polygons by overlap; a terminus line to
  the glacier it runs across furthest, else the nearest within 2 km;
  NSIDC-0634 once per file, a same-named candidate winning outright. A row
  that matches nothing stays unmatched and is still drawn.
- **The file-based sources are prepared on the workstation**
  (`tools/glaciers/download_sources.sh` then `prep_sources.sh`; NSIDC-0634
  needs the Earthdata login in `~/.netrc`, and wget fetches nothing there,
  curl works) into `data/glaciers/sources/*.geojsonl`, which travels to
  production by rsync. The container has no GDAL.
- **Tile geometry is stored in Web Mercator at two detail levels**
  (`geom_s` about 30 m, `geom_c` about 250 m). Transforming full outlines per
  request made a statewide tile take 3.2 s; it is 0.4 s now. Small-scale
  tiles are also kept per worker, keyed on the stamp.
- **The stamp** (`data/glaciers/.extent_stamp`) is bumped by every fetch and
  rides tile and JSON URLs as `?v=`.
- **Size**: the two tables are about 1 GB in PostGIS (824 MB + 193 MB in
  dev). The droplet had 12 GB free on 2026-11-14 (docs/STATE.md). Check before
  loading production.

Per environment, in order: `migrate_glaciers`, `fetch_glacier_source rgi7`,
`fetch_glacier_source --all`. `--relink` re-matches without refetching.

**Statewide ice cover (NSIDC G10040) is one raster archive of bit masks**,
`data/overlays/glac_cover_mask.pmtiles` (+ `glac_debris_mask`), built by
`tools/glaciers/build_cover_mask.py`: bit i of a pixel = ice in epoch
1986 + 2i. The `glcover` protocol in `gl_retreat.js` decodes a tile once and
colours it for the year on the bar, so all 18 epochs cost one download and
"ice lost since 1986" is a bit test. **The tiles are data: PNG, nearest
resampling at every zoom, alpha only 0 or 255.** The epoch list is held in
both the builder and the page; `check_invariants` compares them. Vector tiles
were tried first and abandoned: GDAL's writer filled whole tiles solid on
these polygons.

**Year colours** for every dated line are `LSColors.glacierYearColor`
(`ls_colors.js`).

### The flow network and ice faces (2026-11-16, later the same day)

Hig's refocus (GLACIERS_PLAN.md §1): area is not the target; **calving-face
position** is, then surface elevation, both against distance along a
**river-like network of centrelines with feeders**. Built: `glaciers/network.py`,
`gl_network.js`.

- **`glacier_centerlines`** is the RGI 7.0 centrelines product as published
  (41,293 lines, reference only, tile layer `lines`). Lines run down-flow and
  stop at the glacier's outline and terminus. Load: `fetch_glacier_source
  centerlines` (file prepared on the workstation from the Bremen mirror; the
  NSIDC copy needs Earthdata).
- **`glacier_lines`** is what we edit: `kind = flowline` (adopted from RGI,
  drafted, or drawn) and `kind = face` (a dated line along an ice front; no
  polygon asked for, partial lines welcome). Kept apart from the reference so
  the editor's whole list stays small.
- **A join is a shared coordinate** (Hig, 2026-11-16). `normalize()` runs
  after every flow-line change: a line END that lies on another line (within
  2 m, which in practice means the editor snapped it there) becomes a vertex
  of both; a line END on another line's START **fuses the two into one row**,
  permanently (origin `mixed` when the halves differ). `rebuild()` then sets
  `down_id`, `join_frac`, `end_chain_m` (distance of the line's downstream
  end from the outlet) and `network_id`. The dots on the map are downstream
  ends: ring = joined, solid = outlet.
  - RGI tributaries stop 150 to 330 m short of the line they feed. On
    adoption `join_rgi()` carries each on to the line RGI names
    (`outflow_id`). The first version guessed joins by proximity (300 m):
    do not bring that back.
  - **An existing vertex within 2 m wins over inserting a new one.** The
    editor works at 6 decimals, so a trunk saved from the browser sits
    centimetres off its feeders' ends; inserting "the exact point" added a
    duplicate vertex at every join on every save.
  - `normalize()` is global: the first call after this rule shipped fused
    every end-to-end pair in the table, including two machine drafts that
    were about to be regenerated. Expected now; worth knowing.
  - A fused line no longer records where the RGI part ended, so the plot
    cannot shade "glacier today" against "drawn beyond". Not yet replaced by
    a present-terminus marker.
- **The editor is scarps.js** (options added for this page: docs/TRACES.md),
  mounted with `api: '/glaciers/lines/'`, explicit drawing and end snapping;
  `network.py` answers that module's contract (`api/scarps/`, `create/`,
  `<id>/`), which is the only reason those URLs say "scarps". Extra fields
  (name, date, basis, source, reverse, pin) ride its `save()`. The session is
  an `LSTools` mode (the ✎ control), editors only. **Start it only after the
  map style has loaded**: its list answer once beat the style and its first
  `addSource` threw.
- **Editing, after Hig's first sessions**: nothing is drawn until a ＋ button
  arms one line; a clicked vertex is active and Delete removes it; a **+** at
  each end of the selected line extends it from that end (the start too);
  geometry saves are serialised per line, latest wins, because fast deletes
  were being overdrawn by stale answers. All in scarps.js (docs/TRACES.md).
  The page's scripts carry `?v=<newest mtime>` so an edit is never run
  against a cached older file.
- **Getting lines in**: *Add its centrelines to the network* on a glacier's
  card (`api/adopt/`); *Draft the former bed* (`api/draft/`: the median midpoint of
  the mirrored faces in each km out from the terminus, smoothed, fused onto
  the main line; a guess to correct by hand. The first version chained
  midpoints one by one and zig-zagged where the terminus had sat still); draw; or
  import GeoJSON lines with a `date` property (`api/import/`). Dates are
  brackets: `1904`, `1904-08`, `1904-08-15`, `1894 to 1904`.
- **A path** (`api/path/<line id>/`) is one line followed down to its outlet.
  A face is placed at the mean of its vertices' positions along the reach it
  crosses (width-averaged; the bare crossing is returned too); a face that
  stops short but lies within 1.5 km is projected and marked; a pinned face
  (`pin_line_id`, `pin_frac`: schema and maths are in, the control to set a
  pin is not) sits where pinned. The plot is time across and distance up,
  measured down-flow from the HEAD of the line so a retreat reads as falling
  numbers (Hig, 2026-11-17; the API still counts `x_m` up from the outlet,
  the page converts) (Hig's preference; the other way round is a menu choice kept
  per browser), the distance axis fitted to where the faces are; `np=<line
  id>` in the URL.
- **Check against the publisher** (Icy Bay, dev): McNabb & Hock's own length
  plus our distance should be constant. NMAD 0.12 km at Tyndall over an
  18.5 km retreat, 0.26 Guyot, 0.38 Yahtse, 0.04 Tsaa; worst single faces 1
  to 4 km, on drafted lines not yet corrected.

*Part of the per-feature reference split out of [CLAUDE.md](../CLAUDE.md) on 2026-11-14 (text moved verbatim). "Above"/"below" references to other sections may now point into a sibling file — the index is in CLAUDE.md.*

## /glaciers app (experimental; tracer MVP ships, pair stack does not)

Sibling map app at `/glaciers/` (`glaciers/` Django app; public, like
/inventory/* — it keeps a `noindex` robots block rather than a login barrier,
since it is experimental rather than sensitive). Hig declared the tracer app
MVP on 2026-08-19, so it deploys under the normal flow. The RAW IMAGE-PAIR
stack does NOT: `/glaciers/pairs/`, the fitted-pair overlays and the
"robust pair fit" tracer field are all gated on `experimental_enabled()`
in `glaciers/views.py`, which tests for `data/glaciers/experiments/` — a
directory that is never rsynced to prod. Keep new research scaffolding
behind that same gate rather than inventing a second switch.

**Right-click → copy coords** (2026-11-22, Hig: "add our ctrl-click for
coordinates tool"): right-click (Ctrl-click on a Mac) copies `lat, lon` with a
toast, as on /inventory/ and /lidar/; glaciers.js keeps its own copy of
map.js's handler (same rule: `LSTools.blocked()` wins, except tracing with no
line in progress). This is the third copy (map.js, lidar_preview.html,
glaciers.js); moving them into one helper is a main-stream job.

**The retreat year bar is closed by default** (2026-11-22, Hig: "keep the
functionality but hide it by default, opening it with a control"): a
"▶ Retreat by year" button at the bottom of the map opens it on the Retreat
and Layers tabs; its × closes it and puts the year back to the present (so a
past year never stays applied to the ice cover and outlines unseen). A link
with `yr=` opens it. Flow keeps its own bar.

- **Shared-module discipline**: basemaps from `basemaps.js`, glacier
  overlays from `ls_overlays.js` (single source of truth with the inventory
  map — add/change glacier overlays ONLY there). Planned convergence
  (in order): shared hash codec (`ls_hash.js` — **done 2026-10-06**, map.js
  parses and writes through it), shared overlay framework
  (state/rows/ov= codec into ls_overlays.js), shared wiper (`ls_swipe.js`)
  — each extracted behavior-identical from map.js with the inventory as the
  regression baseline, then consumed by /glaciers.
- **Lagrangian tracers**: particles advected through the time-varying
  ITS_LIVE field (annual vx/vy 1984–2025 + climatological seasonal
  amp/phase superposition), density-managed respawn with fade-out. Engine:
  `glaciers/static/glaciers/js/glaciers.js`. Bundles: built by
  `tools/build_glacier_tracers.py` (venv w/ zarr; reads the v2 annual
  composite cubes; 240 m int16 gzipped) into `data/glaciers/<slug>.bin.gz`
  + `.json`, served at `/glaciers/data/` (Content-Encoding: gzip against
  the .bin URL). Composite-cube dir naming = TRUNCATION toward zero of
  center lon/lat (verified; script HEAD-probes candidates).
- **Seasonality is window-bounded, and must stay that way**: ITS_LIVE's
  `vx_amp`/`vx_phase` are *climatological over a stated window* ("[2014-
  2024]"), while the tracer timeline runs 1984–2025. `seasonWeight()` in
  glaciers.js fades the sinusoid to zero outside that window (one-year
  taper) so pre-2014 playback shows annual means only — replaying the cycle
  across the Landsat-5/7 era asserts seasonality the product never fitted.
  The window comes from `season_window` in the bundle header; both builders
  parse it from the cube attribute. Conventions verified against the cube
  metadata: amp is amplitude (not peak-to-peak), phase is the day of
  MAXIMUM (so cosine, peaking there), and the annual field is the
  sinusoidal fit's own mean — the added term is zero-mean, nothing is
  double-counted. Caveat worth remembering: across the pair-sweep work a
  single annual sinusoid explained only 12–34% of temporal variance, so the
  tracers show the climatological cycle, not the year's actual seasonality.
  Where observed quarterly fields exist (`recent` block, 2013–2025) they
  take precedence and no model is used at all.
- **Dev mount**: `./glaciers` is volume-mounted in docker-compose.override
  like the other app dirs.
- **IceBridge radar bed elevation / ice thickness (UAF HF + ARES)**: two
  point-data overlay toggles, statewide AK — a precursor layer toward a
  planned ice-dam flotation analysis (that analysis itself is a separate,
  still-evolving raster-stack workflow, tracked outside this app for now).
  Pipeline: `tools/fetch_icebridge_data.py` (workstation venv w/
  `earthaccess`; NASA CMR short_names **IRUAFHF2** 2013–2016 and **IRARES2**
  2016–2021, both Alaska + NW Canada, both the identical field layout —
  `lon_deg_e`/`lat_deg_n`/`bed_height_m`/`ice_thickness_m`; bed/thickness are
  left EMPTY, not a sentinel, on traces with no bed interpretation) → raw
  CSVs into `data/glaciers/icebridge_raw/<short_name>/` (2+ GB, gitignored,
  never rsynced to prod — the record of truth stays local) →
  `tools/build_icebridge_points.py` filters to rows with a `bed_height_m`,
  keeps lon/lat/bed_height_m/ice_thickness_m, and writes
  `data/glaciers/icebridge_{uaf_hf,ares}.json`. **Each NSIDC CSV opens with a
  block of `#`-prefixed metadata lines before the real header row** — skip
  them or every column comes back empty. **ARES alone is 2.88M qualifying
  rows** (a 545 MB GeoJSON, unfetchable client-side), so the build script
  grid-decimates to one point per `GRID_DEG` cell (~55 m) — a display
  simplification, not a science product; the raw CSVs remain authoritative.
  Named `.json` not `.geojson` so the existing `glaciers:tracer_data`
  route/regex serves them with zero backend changes (`_catalog()` already
  skips any `data/glaciers/*.json` without `name`/`center`/`bin` keys, so
  these don't get mistaken for a tracer bundle). **Not gated behind
  `experimental_enabled()`** — unlike the pair-fit stack, this is general,
  statewide reference data rather than a one-glacier research probe, so it
  ships through the normal dev→test→approve→push flow. Rendering is local to
  `glaciers.js`, not `ls_overlays.js` — that shared module is raster-tile-
  only (`sourceDef()` → `rasterDef()`), and this is sparse vector/point data;
  `ensureOverlays()`/`applyOverlays()` branch on `ov.type === 'circle'` to
  add a MapLibre `geojson` source + data-driven `circle-color` layer instead
  of a raster one. **Color-by is a shared toggle** (`ICEBRIDGE_RAMPS`, one
  control drives both instrument layers so they stay comparable): ice
  thickness is a plain magnitude (sequential, one hue light→dark); bed
  height renders as an ABRUPT seam at 0 m — blue below (flotation-relevant),
  green above — each arm still gradated by magnitude, medium-toned at the
  seam (not pale) so the hue swap itself reads clearly, fading darker toward
  each extreme. Domain bounds (-450..900 m bed height, 0..700 m thickness)
  come from the real pulled data's printed percentiles, not guessed. The
  legend bar's `stops` array doubles as its CSS gradient definition (a
  repeated value = the hard seam); tick labels are positioned by actual
  value percentage, NOT CSS flex `space-between` — space-between spaces
  labels evenly regardless of value, which silently put the "0 m" label at
  the visual center instead of over the real color seam. Deploy note: the
  two built JSON files are gitignored like all of `data/` — they need their
  own rsync to the droplet's `data/glaciers/`, independent of the code push
  (same pattern as the susceptibility/OPERA tiles).
- **Future**: glacier-properties tab paralleling the inventory's landslide
  tab — eventual input to Bayesian failure-likelihood analysis surfaced in
  the landslides app. Keep sidebar/tab chrome and per-glacier identity
  (RGI ids) in mind when refactoring.

## Reference maps tab and tracing faces (2026-11-17)

- **The Layers tab is now "Reference maps"** (tab key still `layers`, the
  URL grammar is additive). It mirrors the inventory's tab with a subset:
  basemap cards by category (the card is shared, `LSBasemaps.buildCard`,
  and the inventory's `_buildBasemapCard` now calls it), the admin-shared
  QuickMapServices layers from `/inventory/api/qms/promoted/`, the glacier
  overlays as before, then lidar and (editors) uploaded GeoTIFFs and
  Sentinel-2 fetches. No wiper, no susceptibility / InSAR rows.
- **Lidar and imagery are the inventory's own modules** (`lidar_ui.js`,
  `trace_rasters.js`), mounted by `glaciers.js` with this page's map and
  stub context (no wiper, no susceptibility layers, no landslide link).
  Their APIs stay under `/inventory/`, their URL params are the same
  (`li=`, `im=`), and the template sets the three globals they read
  (`_isInventoryEditor`, `_canViewRestricted`, `CSRF_TOKEN`). The one hook
  added to both is `ctx.floorLayer(map)`: the layer id rasters go beneath.
  Here that is the first layer that is neither basemap nor raster, so
  outlines, faces and flow lines always draw over the image.
- **Tracing a face** (editing panel, "Trace an ice face"): date, read-from
  and source are set BEFORE drawing and saved with the line in the create
  request (`drawFields` in `scarps.js`; `api_line_create` takes `date`,
  `basis`, `source_note` for faces). "From the map" fills them from what is
  switched on (`GL.imagery()`: imagery overlays with their `image_date`,
  lidar surveys with their year, then the basemap; AHAP and BC orthophoto
  carry a bracket, the rest no date). A date the server cannot read does
  not cost the line: the face is saved undated with a warning. The reply
  carries `placement` (`network._placement`, the plot's own rule: crossing,
  else projected within `NEAR_M`), and the panel says which line the face
  landed on and how far from its head, or that it is on no plot. "keep
  tracing" re-arms after each save (`onCreated`).

## Typed dates (2026-11-17)

Face dates are read by `landslidescience/dates.py` (`parse_span`), the one
place on the site for reading a date a person typed; `span_text` writes them
back ("18 Aug 2003", "Aug 2003", "2003", "1894 to 1904"), and every text it
writes reads back to the same pair of days. python-dateutil does the free-form
reading; the module's docstring says how precision is kept (read twice against
two defaults) and what is refused on purpose (two-digit years, all-number
dates other than ISO). The inventory's single-field date save
(`views._parse_human_date`) falls back to `parse_day` after its own formats.

## Editing panel states and the Source pull-down (2026-11-17)

The editing panel (`#nw-panel`) sits above the tab panes, so it stays up on
Retreat and Reference maps, and shows one state at a time: `#nw-create` (new
flow line, trace a face, import) with nothing selected, `#nw-selBox` with a
line selected. Editors open it from the ✎ map button or the `.nw-open`
buttons in either tab.

A new face's Source is one pull-down (`nw-fFrom`), the trace-groups pattern:
layers on the map now (`GL.imagery()`; choosing one also fills date and
basis), every `source_note` already on a face, then "＋ New source…", which
opens a text box (`nw-fSrc`, which always holds the value that is saved). A
typed source joins the list for the session and, once a face is saved with
it, for good. There is no sources table: the list is the distinct notes.

## Along-line positions are metric; split, adopt, extend (2026-11-17)

Every position along a flow line (`join_frac`, a face's place on a reach, the
clipped path geometry) is a fraction of length taken in `METRIC_SRID` (3338,
Alaska Albers), not in degrees; see the comment above `_REBUILD_SQL` in
`network.py`. Lengths stay geodesic. `rebuild()` must be run once per
environment after this code lands, or stored `join_frac` / `end_chain_m` keep
the old skewed values.

A path is the clicked line plus only the part of each downstream line below
the join: `reaches[].length_m` is that part, `full_m` the whole line, and the
returned geometry is clipped the same way.

Server-side helpers with no button yet: `split_line` (cut a trunk at a
confluence vertex and name the lower part, as "Icy Bay" below the Guyot
join), `adopt` (the body of `api_adopt`), `extend_to` (one straight link from
a line's end to a trunk, meeting it slightly down-flow; a first guess to
correct by hand).

## Videos on the network (2026-11-17)

`glaciers/videos.py` + `gl_videos.js`; the module docstring is the design
note. A video is linked to one or more SEGMENTS (a flow line between two
junctions), stored as anchor points and resolved to segments at read time, so
links survive lines being split or redrawn. Kinds (`videos.KINDS`): `planet`
(a story slug; the mp4 is archived and served by `inventory/planet.py` at
`/inventory/planet/<slug>.mp4`, one copy shared with landslide records; a
comparison story is linked out) and `s1` (an uploaded .mp4/.webm/.gif under
`data/glacier_videos/`, served at `/glaciers/video/<name>`, 150 MB cap). A
new uploaded kind is one more row in `KINDS`.

Endpoints under `/glaciers/lines/api/`: `videos/` (public list + map
layers), `segment/?lon=&lat=` (the segment under a point, for the picker),
`videos/save/` (editors; multipart; create, change, delete). `api_path`
returns `videos` with the stretches of the path each covers; the plot draws
them as boxes (distance by years) and lists them under the chart.

The map marker's click is an LSTools `reference` entry at priority 50, above
the network's own (40), so it plays the video instead of plotting the path.
The picker is its own hold (`glvideo`) with an `action` entry, so it cannot
overlap a line-editing session.

Tables `glacier_videos`, `glacier_video_anchors` are created by
`migrate_glaciers` (once per environment). `data/glacier_videos/` is data: it
is not in git or the image and must be copied to prod with the rows.

Also 2026-11-17: a new face's Source and Read from default to the topmost
thing on the map (`autoSrc` in `gl_network.js`) until the editor chooses or
types one; a reused source brings the Read from it was last saved with.

**Which line a face lands on (2026-11-17, evening).** A face that crosses a
flow line is placed where it crosses. A face that crosses none is projected
onto ONE line: a line of the glacier it was published for if one is within
`NEAR_M`, else the nearest (`proj_id` in `_FACES_SQL`). Before this every
face within `NEAR_M` of a line was projected onto it, so side-by-side
glaciers plotted each other's faces (Tsaa's plot carried 318 of Grotto's).

## Distributaries (2026-11-17, evening)

A flow line that STARTS on another line is a distributary: ice leaving a
trunk for a second front (Moraine/Apron off Grotto). Like a join it is
nothing but a shared coordinate; `rebuild()` derives `up_id` / `up_frac`
from it as it derives `down_id` / `join_frac` from where a line ends.

- **What counts.** A start anywhere on another line except that line's own
  start. At the other line's END it is a fork only when a second line starts
  there too (a trunk splitting); a single line starting where others end is
  a confluence carried on under a new name (Icy Bay) and gets no up-link.
- **normalize()** makes a start that lands on a line a shared vertex (step
  1b), and fuses end-to-start only when one line ends there and one starts.
- **Network.** `network_id` is now the connected set over joins AND forks,
  named for the outlet most lines drain to, so a distributary with its own
  outlet stays in its parent's network.
- **Path and plot.** `api_path` for a distributary starts at the PARENT's
  head: the parent down to the fork (`to_frac` < 1, labelled "above the
  fork"), then the line, then whatever it flows into. A reach is now the
  stretch `from_frac`..`to_frac` of its line, `end_m` the distance from the
  outlet at `to_frac`. The parent's own path is unchanged (it follows its
  own line).
- **Segments** (videos) are cut at forks as well as joins.
- **Map.** `api_nodes` adds an orange dot where each distributary leaves.

The editor needed nothing: it already snaps a dragged or drawn FIRST vertex
onto other flow lines, as it does the last.

**Edit cost (2026-11-17, late).** `normalize()` and `rebuild()` run on every
geometry edit. They used to compare every line end with every vertex of every
line (3 s an edit at 89 lines). Now `normalize()` looks only at lines whose
bounding box holds the point and `rebuild()` finds candidates through the
GIST index (`c.geom && ST_Expand(point, 0.001)`): 0.35 s, identical results.
What still grows with the network: `normalize()` loads every flow line's
coordinates, and the editor downloads every line as one GeoJSON
(`lines/api/scarps/`, 2.5 KB a line). Fine for hundreds of lines; adopting
all 41,293 RGI centrelines at once is not what this design is for.

## Outlines on the plot (2026-11-20)

Portage plotted one point although its map showed fronts from 1951 to 2019:
the plot read only face LINES (ours, NSIDC-0634, USGS Glacier Bay), and
Portage's history is 17 GLIMS outlines. Now an outline gives one point,
`how = outline`: where the path LEAVES it, furthest down-flow
(`_outline_points`, `_OUTLINES_SQL` in `network.py`).

- **Only outlines of glaciers whose lines are on the path** (`glacier_id`
  of the path's reaches), never a neighbour's. A drawn line with no
  `glacier_id` brings none.
- **Dropped**: an exit within `OUTLINE_DIVIDE_M` (150 m) of another glacier's
  RGI outline (the ice runs on into that glacier, so it is a divide, not a
  front); an exit at the end of the part of a reach that is on the path (the
  next reach gives the exit, or the path stops inside the ice and measured
  no front); `debris` rows (not faces).
- **Every submission is plotted**, several on one date included. One
  position, so `x_m` = `cross_m` (no width averaging).
- **Page**: light points under the faces, in the source's colour (GLIMS
  grey-blue, USGS benchmark brown), an "outlines (n)" switch in the plot
  header, remembered per browser (`gl_nw_outlines`); on by default (Hig).
- **Checked against McNabb & Hock** on dev's Icy Bay network: the eight GLIMS
  outlines of 2000 and 2010 on Guyot, Tyndall, Tsaa and Yahtse sit within
  30 m of the 0634 centreline crossing of the same date, one at 0.37 km
  (Tsaa 2010). Portage (prod's line 377, run in a rolled-back dev
  transaction): 12 of 17 outlines plot, 10.63 km from the head in 1951 to
  8.31 km in 2018; the other five are 0.01 to 0.05 km² fragments off the
  line, among them the whole of the 2019 USFS "outline" (that submission maps
  the tongue as debris).
- **Cost**: each outline is cut to the line's box before reprojection;
  Yahtse's path went 0.6 s → 1.0 s, the others less.

## Sentinel-1 timelapses from a Drive folder (2026-11-20)

Hig makes monthly S1 RGB timelapses in Earth Engine into one Drive folder
(`1glvNdBsjprtNPjXyIZhASgbF8Lyng3Mc`, 145 videos on 2026-11-20). Bringing them
in is three steps; the record of each run is in the main checkout's
`data/glaciers/s1_review/` (not in git).

1. **Probe** (workstation): `tools/glaciers/s1_videos.py probe <folder>` lists
   the public folder (no login) and, by HTTP range requests, saves each
   video's index, the label corners of its first and last frames and a
   thumbnail of the last frame. The month is burned into every frame;
   `s1_labels.py` reads it against digit templates (`s1_glyphs.json`).
   `gap` finds the S1B outage (S1B failed 23 Dec 2021; S1C from 2025) by
   seeking to the frames either side of January 2022.
2. **Resolve and review** (dev): `manage.py s1_videos resolve <dir>` names each
   video's glacier (rules in `tools/glaciers/s1_sites.json`; Hig's named lines;
   RGI and GLIMS names; GNIS points from `data/glaciers/gnis/`) and picks one
   video per glacier and subject (no gap, then the latest). Hig reviews one
   frame per video on a page (https://claude.ai/artifact/48wufseowgxA4pztWZKKwe):
   approve, reject, or type the glacier (GLIMS id, RGI id or name). Export its
   `decisions` collection, then `s1_videos.py collect <exported dir>` and
   `manage.py s1_videos fixes <dir> <dir>/decisions.json`, which reads the typed
   corrections; republish the page's `videos.json` to show what they became.
3. **Import** (prod, after copying `manifest.json` and `decisions.json` to the
   droplet's `data/glaciers/s1_review/`): `manage.py s1_videos import ...
   [--dry-run]`. Approved, or assigned and not rejected, videos become public
   `s1` videos; the glacier's RGI centrelines are adopted if the network has
   none; the anchor is the RGI terminus, moved onto the nearest of Hig's lines
   when they miss it. Each video is one transaction with its download; a failed
   download rolls back its adoption and the run carries on. What the site
   already has (by Drive file id) is skipped, so reruns are safe.

**Drive's download quota.** A publicly shared file allows only a few full
downloads a day, and every ffmpeg open counts as one. The probe, a full-stream
date read (abandoned: Drive serves a 35 MB file in minutes) and two gap passes
used it up on most of the folder on 2026-11-20; Drive then answers with a
"Quota exceeded" page, from the droplet too. Touch each file as few times as
possible. Bounded ranges still work, but do not use them to get round the quota.

## Placing S1 timelapses from their content (2026-11-21/22)

`tools/glaciers/s1_georef/`. Per video: register frames on edge strength,
drop frames that correlate badly with the median over stable pixels (median
- 8 MAD; Brady-Abyss 2022-05 is a warped scene), take per-pixel statistics
(median colour, p10/median/p90, temporal spread, sign persistence, median
edge strength), simulate S1 from 3DEP (cos local incidence, cast shadow,
look 77 deg asc / 283 deg desc, 38 deg incidence) and match by NCC. Hig's
exports are **10 m in Web Mercator units** (ground pixel 10 cos(lat));
`match.py --merc 10` fixes the scale. The ctx_3dep bake is holey away from
lidar surveys; `sim.py` reads Mapterhorn z11 (same 3DEP) by default.
Exploration write-up: https://claude.ai/artifact/WBGwjcCGMxY1FHk9wz1RQr

Two rules learned on Hubbard (2026-11-22), which has little rock in frame:
**water is filled dark** in the simulation (DEM <= 2 m; it was the land mean,
which threw away the coastline, the strongest stable feature of a tidewater
scene), and a third product `stab` weights the template by stability
(|sign persistence| smoothed, thresholded, grown 15 px), which demotes the
calving face and flowing ice and keeps islands and shore. With both, Hubbard
lands within ~130 m of a hand tie point (Gilbert Point); before, 1.6 km off.

**Second method, `match2.py` + `fine.py` (2026-11-22), the one in use.**
`match.py` left three things free that are not: the scale (its +-5 % search
let Hubbard's candidates range 4.5..5.02 m; the reference is Web Mercator
too, so the template size is exactly 10 / reference pixel), the orbit (the
video's name says it; it agreed with the winner on 53 of 56 accepted), and
which product to trust (decide.py voted over six separate peaks). match2
sums the three products' significance maps into one consensus, runs it with
water filled dark AND with water left out of the correlation (two-sided
weighted NCC; Icy Bay's mélange is bright, so the dark fill is wrong there
and Guyot only placed this way), keeps the better, and uses the anchor as a
soft prior (-1 significance a km beyond 3 km from the frame). `fine.py`
repeats it on a 10 m simulation (Mapterhorn z13) around the result, at the
video's own pixel. 3 s a video for match2, ~15 s for fine (tile fetches).
On the 76 site videos: 60 of the 63 accepted unchanged (< 300 m), three
moved and better (Hubbard ~730 m, now on the ascending orbit its name says:
Gilbert Point's coast on the rock and the islet on its outline; Grand
Pacific; Columbia), and 8 of the 13 rejected placed (two Guyot, two Tsaa,
Margerie, Skilak, Tyndall, Alsek). Still not placed: Grand Pacific "Ferris",
Knik (3b7679), both Agassiz, Bering East (flat piedmont ice, little to hold).
`compare.py` is the regression gate (against the eye-checked placements);
`look.py` the eye check (median beside the DEM hillshade, coast + RGI on both).

Pipeline (all of it on the workstation; work dir `/Volumes/Nunatak/glacier_s1_georef/`):
1. `batch.py site_videos.txt`: per site video (list = prod's s1 videos with
   their anchors) fetch, `stack.py`, `sim.py` (±30 km around the anchor),
   RGI export from dev, then (first method) `match.py --merc 10`.
   One at a time: `stack.py` is row-blocked float16 (~5 GB peak; the first
   version took 28 GB on a 2572x1960x105 video).
2. `m2_all.sh m2_p1` (match2 per video), `fine_all.sh` (fine.py), eye check
   with `look.py`, the accepted ids into `accepted.txt`, then
   `decide2.py m2_p1 accepted.txt` -> `v/<id>/placement.json` (the first
   method's kept as `placement_v1.json`; first method: `decide.py`, which
   voted over match.py's six candidates and graded them with an RGI score).
3. `web_products.py OUT [--skip ...] [--manual tie.json]`: five WebP images per
   video (median, range, variability, sign, edges; the frame's own grid,
   label box transparent) and `georef.json` keyed by video file name.
4. rsync the WebPs to `data/glacier_videos/georef/` (each environment), copy
   georef.json, `manage.py s1_videos georef <georef.json> [--dry-run]` (it
   refuses a video whose images are not there yet).

On the map (`gl_videos.js`): a placed video is a faint dashed box with a
dot at its NW corner; hovering the edge lights it, clicking the edge or dot
opens a menu (the video, or a product); the choice zooms to the box and
draws it in place, directly above the topmost raster (outlines and flow
lines stay on top), with a panel (product, opacity, play/pause + seek for
the video, zoom). A placed video's dot and segment on the glacier path are
left off (Hig, 2026-11-22: one way in per video); unplaced videos keep them.
Column `glacier_videos.georef` (jsonb, `migrate_glaciers`).

## Building S1 timelapses ourselves (2026-11-23)

`tools/glaciers/s1_build/build.py NAME LAT LON [--stage]` makes a monthly
Sentinel-1 timelapse for a frame centred on a point (default 10.6 x 6.7 km,
the median of the placed Earth Engine videos), georeferenced from the start:
no matching. Source: Microsoft Planetary Computer `sentinel-1-rtc` (terrain
corrected GRD, 10 m COGs, anonymous SAS token); only the frame's window is
read from each scene. Rendering repeats Hig's Earth Engine script (monthly
mean in dB, 3x3 Lee, RGB VV [-20,0], VH [-25,-5], VV-VH [1,15]); the one
difference is the source, gamma0 flattened for terrain rather than sigma0,
so slopes facing the radar are less bright. Work dir
`/Volumes/Nunatak/glacier_s1_build/NAME/`: per-scene windows (cached, so a
rerun fetches only new scenes), `stack.npz` (monthly VV/VH in dB, the input
for any further analysis), frames, a clean and a labelled mp4, `meta.json`.
~30 min for ~270 scenes at 8 threads.

**Which pass.** Every direction + relative orbit over the frame is scored:
months from the catalogue, then one scene a year (nearest mid-July) read at
1/10 resolution to check it covers >= 70 % of the frame; the most months in
covered years wins. The candidate table (first/last month, gaps) is printed
and kept in meta.json, so a run forced onto the other direction (`--orbit
desc`, `--rel N`) shows how far it goes. Over the test frame (58.329,
-133.436) descending stops in Dec 2021 (Sentinel-1B); ASF's own archive has
no descending scenes there 2022-2026 either, so that is the acquisition
plan, not the catalogue. A stopped pass can resume (S1C from 2025, S1D from
2026): rerun later and the new scenes come in.

**Onto /glaciers/.** `--stage` copies the clean mp4 + meta.json to
`data/glaciers/s1_build/NAME/`; `manage.py s1_videos built
data/glaciers/s1_build/NAME [--caption ..] [--anchor lon,lat] [--dry-run]`
adds it as a placed `s1` video (georef.method 'built'), anchored
on the nearest flow line in the frame (adopting the RGI centrelines of the
glacier at the centre if there is none). Rerunning it for the same NAME
replaces the file and keeps the video's id. For prod: rsync the staged dir to
the droplet's `data/glaciers/s1_build/` and run the same command there.

No date is burned in: `georef.months[k]` is frame k at `georef.fps`, and
`gl_videos.js` shows the month as the video plays, as a label at the frame's
NW corner on the map, beside the time slider in the panel, and over the video
in the popup.

Products (2026-11-23): build.py computes the same five images as the Earth
Engine videos (median, brightness range, variability, sign persistence,
edges) from its rendered frames, with stack.py's definitions and
web_products.py's rendering, minus registration and the frame check (the
frames are already on the grid); `built` copies them to
`data/glacier_videos/georef/<video stem>_<product>.webp`. In the overlay
panel, Left / Right step one frame while the panel has the focus (any video;
fps from georef.fps, else 10, which is what the Earth Engine exports use).

Open: a layover mask from the viewing geometry (the streaked faces are where
terrain correction smears slopes tilted toward the radar, opposite slopes in
the two directions) and an ascending + descending merge; feature tracking on the stack.

**Months for the Earth Engine timelapses too (2026-11-24).** Their date is
burned in, so the page showed none while they played. `python3
tools/glaciers/s1_videos.py months data/glacier_videos --out
/Volumes/Nunatak/glacier_s1_georef/video_months.json` reads every frame's
label from the SERVED files (dev and prod hold the same file names; only
built videos are not in the main checkout) with the glyph reader; then
`manage.py s1_videos months <that json>` writes `georef.months` / `fps`
for every placed s1 video that is not built (same keys as a built one, so
the panel, map label and popup need nothing new). The exports skip months
(2014-12 then 2015-04), so a frame's month is its own label, never counted
from the first; an unread frame between two read ones is filled only when
the months between match the frames one for one, else null and no month is
shown for it (`gl_videos.frameMonth`). Some exports use a larger font that
matches the glyph templates less well (Ellsworth: every frame at 0.10
against the 0.03 limit), so labels up to 0.15 are taken and a misread is
dropped by order: two labels k frames apart must be at least k months
apart (Ellsworth frame 40, misread 05 as 06, dropped and refilled as
2022-05, checked against the frame extracted by number; note `-ss` before
`-i` lands a frame late, so check by `select=eq(n,K)`). 10,427 of 10,466
labelled frames got a month; every video at least 92%. The json is
`data/glaciers/s1_video_months.json` (dev) for the prod run. Unplaced videos get none (the page
reads `georef` as "placed").

## Ice faces from our S1 timelapses (2026-11-23)

### Start here (as shipped 2026-11-24)

**Where work stopped, 2026-11-30 (dev only; branch `glaciers` committed
locally, origin/glaciers at a182960; production unchanged).** Newest first:
0. *NISAR layer + one playback tool*: section "NISAR monthly timelapse, and
   one playback tool for every video" (its *Resume here* block). Built and
   in dev; Hig tested the NISAR layer and the switches; the convergence (the
   single S1 videos giving way to the map timelapse) was not yet tried.
   Sitkagi offset accepted for now ("Where the radar puts the lagoon").

**Earlier stop, 2026-11-28 (production at ab4f702).** Two threads, both waiting on Hig's review in dev:
1. *Tiled timelapse, two look directions, on R2*: section "Two look
   directions, every placed video, R2". Built, uploaded, playing in dev.
   Next: Hig's review; then the "Still to do before production" list there;
   then deploy and set `GLACIER_TILES_ON` (two separate approvals).
   Rebuild: `manage.py s1_videos tilesrc data/glaciers/s1_tiles_src/sources.json`,
   `tools/glaciers/s1_build/tiles.py --sources ...`, `r2_tiles.sh`.
2. *Path faces* (Columbia 70 months, Chenega 74, loaded in dev): section
   "Path faces, last round before the pause", with its "Next" list.
Nothing was left running. On Nunatak: `glacier_s1_tiles/out` (the tiles,
3.1 GB, also on R2) and `glacier_s1_tiles/cache` (8 GB, deletable).

**Live on prod** (ead84b5): source `s1auto` in `glacier_obs`, 234 faces:
Endicott/Dawes 63 (video 112, line 2199), South Sawyer 69 (video 113, line
149), Sitkagi 102 (video 114, line 280, lake mode; filed under RGI's
"Seward Glacier"). They show like any terminus source (year colours, year
bar, source switch, card, distance plot); admins reject and restore them
(below). Every placed S1 video, Earth Engine ones included, shows each
frame's month as it plays.

**A new glacier, end to end** (frame centred on the front, a network flow
line running through it on prod):

    python3 tools/glaciers/s1_build/build.py NAME LAT LON [--w-km --h-km] --stage   # ~30-45 min
    python3 tools/glaciers/s1_build/faces.py NAME --stage        # add --lake for a lagoon front
    python3 tools/glaciers/s1_build/judge.py NAME                # if Hig has judged months for it
    # look at OUT/NAME/faces/kept.jpg and position.png before loading
    rsync -a data/glaciers/s1_build/NAME/ root@143.198.140.54:/opt/landslidescience/data/glaciers/s1_build/NAME/
    manage.py s1_videos built data/glaciers/s1_build/NAME --caption "..."   # the video (keeps its id on a rerun)
    manage.py s1_videos faces data/glaciers/s1_build/NAME                   # after built: faces follow the video

(`manage.py` lines run in the container, dev or prod; OUT is
`/Volumes/Nunatak/glacier_s1_build`.) Rerunning `faces` replaces that build's
faces; rejections hold (keyed by build and month).

**The rules, briefly** (detail and reasons in faces.py's docstring and the
history below): first pass (consistent / single candidates, 500 m
continuity, past-year water, score >= 0.6); second pass near the nearest
kept face (>= 4 dB step); the bright cliff (checks edge faces within 80 m,
the face put on the cliff where seen, cliff alone if >= 60% of the width,
unconfirmed edge faces need 0.75); two-sided spike filter. `--lake` for a
lagoon. Judged against Hig's months: South Sawyer all right; Endicott
misses Dec 2019 and Jun 2018 (no cliff, curved faces under 0.75) and Jul
2020 (the cliff runs up the tributary's edge). At `--unconfirmed 0.7` Dec
2019 returns along with one wrong South Sawyer face.

**Admin side:** reject on the card (select rows, *Reject selected*), the
map popup or a plot point; *Rejected faces* on the card restores. A face
belongs to its video: `s1_videos georef` / `built` / `refit <id>` redraw
its faces inside the video's current bounds. Face switches: *Ice faces*
bar atop Extent sources (all on / all off / traced here; `tf=0`).

**Open:** more glaciers (only these three run); Endicott's three misses;
an on-page nudge for a video's placement (faces would follow it); coastal
erosion at Sitkagi (Hig: a possible later topic); lake mode wanders up
small inlets now and then; months for unplaced videos (none: the page
reads `georef` as placed); `tools/glaciers/s1_build/track_scenes.py`
(motion tracking, dropped) is left uncommitted on purpose.

### How it got here

Hig: map only the faces the radar shows clearly; a face every month is not
needed for the story. Tried on Endicott (Dawes) against Hig's four traces:
edges of bright ice (floating ice is bright too), change dates, then
month-to-month texture persistence and offset tracking. Tracking separates
the slow trunk from the fjord, but the last few hundred metres before the
face decorrelate within 12 days at 10 m, which is exactly where the bergs
sit, so it was dropped (Hig). What ships is a confidence score.

**`tools/glaciers/s1_build/faces.py NAME [--line ID] [--min-score 0.6]
[--stage]`** on a build.py stack (method in its docstring; the parts in
`facekit.py`, which also keeps the exploration):
- the flow line: the network's (read from prod's public list), the line
  with most length in the frame followed down its `down_id` chain;
- the channel: what moves (low month-to-month texture correlation), joined
  to the line; rock keeps its speckle, ice and water do not;
- per month two candidates, *consistent* (bright through the months either
  side, not water in > 25% of the past 12) and *single* (this month's
  smoothed image), each the glacier's edge against the fjord inside the
  channel;
- score = fraction of the face that is a > 3 dB bright-to-water step ×
  straightness × reaches both walls × lies within 250 m (along the line) of
  where it crosses it; kept at >= 0.6; then a kept face more than 200 m
  down-fjord of the kept faces on both sides is dropped (winter ice or
  packed melange read as glacier). Endicott: 70 of 120 months, Mar–Apr 2020
  out, Dec 2019 and Jul 2020 in; Hig judged two of the 47 kept since 2021
  questionable (2024-05, 2026-08) and accepted that rate.
- after South Sawyer (Tracy Arm, narrow and full of bergs): a bright
  component counts as glacier only if the line runs along it for 500 m
  (`--connect 50`, px; a berg patch is short where the line crosses it), and
  the single-month candidate also refuses pixels that were water in more
  than 40% of the past 12 months (`--single-wet 0.4`; at 0.25 Endicott's
  winter readvances of 2016–17 went, at 0.55 Tracy Arm's 2022 melange fronts
  came back). Endicott 65 kept, South Sawyer 12 (all on the real front).
  A walk down the line from the trunk ("continuous with the trunk across
  gaps") was tried first and lost Endicott's summer months, when the trunk
  is as dark as water along stretches of the line.
- Sitkagi (debris-covered Malaspina lobe at the coast): the texture test
  calls the slow debris-covered ice rock, so the channel is a few patches
  and the lake-cliff series stops in 2022; `--strip-m 1500` (channel = a
  strip along the line) finds the ocean beach instead. Hig: the lagoon's
  ice cliff is the face, followed to its logical end, "the part that's
  changing" (coastal erosion is a possible later topic). **`--lake`**: the
  lagoon each month (dark water the line crosses, not touching the frame
  edge, i.e. not the sea) and its shore next to pixels that turned from
  ice to water once in the record (`facekit.changing_mask`, the change-date
  step > 3 dB, t > 6); the longest such run of shore is the face, so it
  runs the whole moving arc and stops at stable shore. Scored by the clear
  fraction alone. 102 of 113 months, 2.4 to 3.7 km up the line 2017–2026.
- **Second pass** (Hig, 2026-11-24: South Sawyer missed clear faces,
  Nov 2017 bright ice on darker water, Feb 2024 a bright line between dimmer
  ice and water; winter melange is bright enough that the whole-channel
  split calls it glacier): each month without a confident face is searched
  within 400 m of the nearest confident face in time (<= 12 months;
  `facekit.faces_local`): up-glacier of that band is glacier, inside it the
  band's own Otsu split plus bright ridges (`sato`), and "water" in the
  score is judged by the band's split. That makes almost any face look
  clear, so it must also have a median bright-to-dark step >= 4 dB
  (`--min-step`): Endicott Feb–Jun 2020 stay out (0.7 to 3.9 dB), South
  Sawyer Nov 2017 (12.8) and Feb 2024 (6.3) come in. Endicott 65 -> 100,
  South Sawyer 12 -> 82; `--no-second` turns it off; not used with
  `--lake`.
- **The bright front** (Hig, 2026-11-24, South Sawyer: Aug 2017 slightly in
  front, Jul 2018 outlined a plume, Jul 2025 followed floating ice; "the
  face itself is often substantially brighter than other features"): a
  calving cliff facing the radar returns strongly. `facekit.face_bright`:
  the brightest 3% of the channel, the bright component the line meets
  first going up it, and across the fjord (2 px bins in line coordinates,
  `facekit.line_coords`) its most down-fjord pixel. Where that front is
  strong (>= 4 dB above the water 60–180 m in front, no along-line jumps
  over 40 m), an edge face counts only if it lies within 80 m of it along
  >= 80% of it, and the front is itself a candidate if it spans >= 60% of
  the fjord (full marks at 80%; an agreeing wall-to-wall edge face wins).
  Where there is no strong front, an edge face needs score >= 0.75
  (`--unconfirmed`), not 0.6. Shape does not separate the rest: floating
  ice edges are as crisp as faces, and the wrong ones (Aug 2023 0.68, Nov
  2020 0.73) sit just under Endicott's clear Dec 2019 (0.73) and Jun 2018;
  at 0.7 Dec 2019 comes back with Nov 2020. Chosen tighter (Hig: fewer,
  surer faces). South Sawyer 64, Endicott 64 (loses Dec 2019, Jun 2018,
  and Jul 2020, where the bright front runs up the tributary's edge).
  `judge.py NAME` checks a run against the months Hig has judged.
- **The face on the cliff** (Hig, 2026-11-24, South Sawyer Aug 2019: the
  edge face ~125 m in front of a clear cliff, let through by the 80 m
  agreement, the cliff itself spanning only 51% of the fjord). Where the
  bright front is strong, `facekit.cliff_hybrid` takes the cliff where it
  is seen and the best edge candidate beyond it on each side out to the
  walls: cliff bins more than 200 m (along the line) from the edge face at
  the same place across are dropped (a tributary's edge), and an edge part
  joins only within 150 m of the cliff's end. Method `cliff`; wall to wall
  scores 1 and wins ties; needs >= 30% cliff cover. Edge faces at both
  glaciers sit a little down-fjord of the cliff; Hig reads the cliff as the
  face. South Sawyer 69 (judged months all right), Endicott 63 (same three
  misses as before, none new). `--no-cliff` turns it off.
- **A face belongs to its video** (Hig, 2026-11-24, Sitkagi: our build and
  the Earth Engine videos are registered slightly differently). faces.py
  writes each face also as fractions of the frame (`frame_uv`, Web
  Mercator); `sources.refit_video_faces` redraws a video's faces inside its
  current bounds, run by `s1_videos faces` (so they are drawn where the
  video is, not where the build put the frame), `built`, `georef`, and on
  its own `s1_videos refit <video id>`. A corrected placement or a new
  video carries its faces. `georef` now also keeps a video's frame months
  when it re-places it (it used to overwrite the whole georef).
- The spike filter is two-sided: down-fjord spikes first (> 200 m below
  both kept neighbours), then up-glacier ones (> 500 m above both: another
  pond on the line); in the other order a true face next to two false
  down-fjord ones was dropped (South Sawyer 2017-08).

Writes `faces/faces.geojson`, `scores.json`, `kept.jpg`, `position.png`;
`--stage` copies the geojson beside the staged mp4.

**Into the app**: `manage.py s1_videos faces data/glaciers/s1_build/NAME`
loads them as source `s1auto` in `glacier_obs` (sources.py `S1AUTO`: ours,
not mirrored, `fetch: None` so `fetch_glacier_source --all` skips it,
`link: 'given'`). `ext_id = '<build>:<month>'`; a re-run replaces that
build's rows. The glacier is that of the flow line the detector followed,
else of the line most faces cross, else the nearest RGI glacier; `props`
carry month, score, method, along_m, build, video_id. Being a source, the
faces get everything a mirrored terminus has: the year colours, the year
bar, a source switch, the glacier card and the plot.

**Rejecting a face** (site admins and superusers): on the glacier's card,
click face rows of a terminus source to select them (white on the map,
whatever the year bar says; for admins a click there selects instead of
moving the year bar), then *Reject selected*; or *Reject this face* on a
face's map popup, or click its point on the plot. Any terminus row can be
rejected, published ones too. `glacier_face_rejects` (source, ext_id, who,
when) is the record and survives a refetch or a re-run; `glacier_obs.rejected`
is the flag every face query filters on (tiles, card, plot, draft bed,
outline points), re-applied after each load (`apply_rejects`). The extent
stamp is bumped (now in ms), so tiles reload under a new URL. Undo is
offered at once; later, *Rejected faces* on the glacier's card lists them,
select and *Restore selected*. API: `POST /glaciers/api/face/reject/
{ids, undo}` (all or nothing),
`GET /glaciers/api/face/rejected/?glacier=`.

**Face switches**: the top of *Extent sources* has an *Ice faces* bar with
*all on* / *all off* (traced here + every terminus source; outline sources
are not faces and are left alone) and *traced here* (the network editor's
face kind, `LSScarps.setHiddenKinds`; `tf=0` in the URL). The distance plot
follows the same switches and says how many faces are switched off.
Starting an editing session turns traced faces back on.

Also 2026-11-23: card dates read "18 Aug 2003", a whole month "Mar 2020"; a
selected glacier is dropped once the map has moved wholly off it (a stored
view had left Columbia selected, card and `g=`, with the map at Endicott);
the year bar ends at the current year (it stopped at 2025, hiding 2026).

New schema: `manage.py migrate_glaciers` once per environment.

## Similar frames: one video shown per framing (2026-11-24)

Hig: videos of nearly the same frame clutter the map (an Earth Engine
export, its re-export, the other pass direction, our own build). The rule
is in `videos.py` (`mark_similar`, module docstring "SIMILAR FRAMES"), and
is worked out at read time, so nothing is stored and a new or re-placed
video changes the answer by itself:

- **Similar** = the two frames share more than `SIMILAR_FRAC` (0.5) of the
  LARGER one (so of both; areas in Web Mercator). A detail inside a wide
  view is not similar: Baird Middle / Baird (0.40) and Margerie / Margerie
  Grand Pacific (0.36) both stay.
- **The one shown**: latest last month, then most months, then a built one,
  then the newest row. Taken best first, and a video is hidden only by one
  that is itself shown.
- **Hidden** (`hidden_by` = the id shown in its place, in
  `lines/api/videos/`): no footprint box or corner dot, and left out of the
  distance plot's video boxes and list (`on_path`). Nothing is deleted: the
  shown video's menu (click its box) lists them under "Similar framing, not
  drawn on the map", each with the same buttons; every menu row now says
  its span ("Mar 2015 to Nov 2026, 120 months"). Faces are untouched (a
  hidden video keeps its faces).
- **The other look direction stays if it is mostly complete** (Hig, same
  day, Sitkagi): an ascending video is not hidden by a descending one, or
  the reverse, when it has `OTHER_LOOK_FULL` (0.75) of the months between
  its own first and last, and of the shown video's count. Direction:
  `georef.orbit` (built), else the `m2_asc_*` / `m2_desc_*` in
  `georef.method` (the match used the orbit in the file name), else the
  caption; unknown counts as the same direction. Sitkagi's ascending export
  (116 of 141 months, 0.82) stays beside the descending build; the Icy Bay
  ascending exports (82 of 141, 0.58) and Pedersen Aialik (75 of 131) do not.
- On prod's 107 placed videos (2026-11-24) it hides eight: the Earth Engine
  South Sawyer and Endicott under our builds, Sitkagi's second ascending
  export under the first, three Icy Bay 82-month ascending exports under
  their 111-month descending twins, Pedersen Aialik under Pedersen, and the
  8-month Margerie Grand Pacific under Ferris Grand Pacific.

## Tyndall: the flow line has to cross the face (2026-11-24)

`build.py tyndall 60.19131 -141.13606` (default frame; descending rel 116,
113 months 2017-06 to 2026-11) is on prod as video 115 (dev 113) and, by
the similar-frames rule, stands for the two Earth Engine Tyndall exports.

**First run: 1 face of 113** (`--lake` 12 with 7 dropped as spikes,
`--strip-m 600` none). The cause was the flow line, not the image: line 24
ran along the east edge of the tongue and missed the front as the radar
shows it (the timelapse sits slightly west of the fjord there; Hig: maybe
the DEM under the terrain correction). Every score is tied to where a face
crosses the line (within 250 m along it, reaching both walls from it), so
a line beside the front fails every month. Hig moved the line on prod to
cross the face as the radar shows it; the same command then kept **68 of
113** (35 first pass, 84 after the second, 68 after the bright check, four
spikes dropped), 0.9 to 1.45 km up the line, loaded as `tyndall:<month>`
on prod and dev. Checked by eye on every third kept face: all on the
ice/water edge; a few carry a small loop (2018-06, 2019-12). The last kept
month is 2025-08: nothing in 2026 passed.

**Rule for a new glacier**: before `faces.py`, look at the flow line over
the build's median image; it must cross the front where the radar shows
it. A first run that keeps almost nothing means look at the line first.
The trial outputs of the old line are in
`/Volumes/Nunatak/glacier_s1_build/tyndall/faces_oldline` and `faces_tried`.

**A video opened from the plot plays on the map (2026-11-24).** The
distance plot's video boxes and list, and a face popup's video link, called
`GLVideos.open`, the popup player, which hung below the screen from a point
on the path. They now call `GLVideos.show(id, lngLat)`: a placed video
plays in place on the map (zoomed to, with the panel), exactly as from its
footprint's menu; only an unplaced one (a Planet story, an S1 video with no
georef) still opens the popup box.

## Faces at the imported scenes: the overnight queue (2026-11-25)

Every imported (Earth Engine) S1 scene whose frame holds a known ice face
was rebuilt from the archive on the same frame and run through `faces.py`
with default settings: 24 scenes. **Nothing from this run is loaded**, in dev
or prod; the builds and detector outputs are in
`/Volumes/Nunatak/glacier_s1_build/<name>/`, unstaged, waiting for Hig's
review. The queue itself (lists, `run_lane.sh`, logs, `review.py` for the
close-up sheet of every kept face, `lines_over.py` for the flow lines drawn
on a late-summer frame) is in `/Volumes/Nunatak/glacier_s1_build/queue/`,
sheets in `queue/review/`.

Result, by what it needs next:

| state | scenes (kept / months) |
|---|---|
| Looks loadable after a read of the sheet | Grand Plateau Lake 88/101, LeConte 76/121, Chenega 63/90, Margerie 58/101 |
| Partial; the kept faces look right, many months skipped | Alsek + Grand Plateau 37/101, Barry 31/90, Aialik 30/111, Alsek 30/101 (two kept months in early 2021 sit 2.5 km up-glacier: wrong), Alsek Lake 22/101 (none after 2021), Guyot 17/113, McBride 11/118 |
| The flow line stops at or short of the front, or runs along the margin | Hubbard 0 (line 1689 ends inside the ice, the face is west of its end), Harvard 9 (line 1885 ends at the water's edge, all kept at 0 m), Grand Pacific 0 (line 1702 follows the east margin, as at Tyndall; also only 53 months, the one full-cover pass ended in 2021) |
| The face is at the frame edge or outside it | Yahtse 8 (frame is nearly all ice), Portage (`v16`) 0 (lake only in the top edge), Johns Hopkins 10 (those are Gilman's line 1920; Johns Hopkins itself has no flow line in the frame and its face is outside it) |
| The detector's rules do not fit | Columbia 6/90: the best candidates trace a steady 5 km retreat but fail the continuity tests (wide front, bright melange); Tsaa (`grotto_tsaa`) 0, no candidate in any month, cause not found |
| No calving face on the line | Brady 1/101 (the front rests on its outwash plain, with only a thin strip of marginal water); Lituya 0 (the terminus is behind its delta); `lituya_deltas` crashed (`water_months` with an empty channel: 0% of the frame is channel) |
| No flow line in the frame | Shoup, Northwestern |

`--lake` was tried on the three Alsek scenes and was worse on each (2, 3
and 33 kept), so the default results stand there (`faces_lake` kept beside
`faces`).

Three things the run taught about `build.py`:

- **The access token expires on its own clock.** Planetary Computer serves
  one shared SAS token that turns over about every 15 minutes, so a token
  can have minutes left when received. `Signer` renewed by age (25 min) and
  the first two builds lost most scenes to HTTP 403. It now renews by the
  token's `msft:expiry`, and `fetch` retries (a 403 asks for a new token).
  The wait between retries must be outside the signer's lock: the first
  version slept inside it and froze every thread.
- **Scene cache files are written beside and renamed.** A run killed
  mid-write left an empty `.npz` that the next run took for a cached scene
  and died on at the stacking step (Hubbard).
- **Two builds at once are no faster than one**: they share one download
  rate (about 14 s a scene together).

And one about queue scripts: a child process that reads stdin eats the
next line of a `while read` list; give each child `< /dev/null`.

## Wide fronts: `faces.py --wide` (2026-11-26)

Hig: at Chenega and Columbia the trace covered a small part of the face.
Drawing the detector's masks on the frames (`queue/dbg.py`) gave two
different causes, neither the one first guessed:

- **Columbia**: the first pass already traced the whole 5 km front, and the
  score threw it out on the `across` term (the share of the face within
  250 m, along the flow line, of where it crosses: 0.29 for a clear
  wall-to-wall face, Sep 2018). A wide front bends and sits oblique to the
  line. A seam between two radar scenes also cut the channel in two.
- **Chenega**: the texture test calls the water in front of the face rock
  (a banded pattern that repeats month to month), and a face is only
  traced inside the channel, so it was cut to where the channel touched it.

`--wide` therefore: opens the rock mask wider (thin seams and strips no
longer cut the channel), adds to the channel what is dark in over half the
months and touches it (`widen_channel`), drops the `across` term and asks
less straightness (`shape_terms`), and refuses second-pass faces under
300 m. Without the flag the output is unchanged (checked at Chenega).

Result: **Columbia 18 months kept (6 before), median face 5.6 km (1.2 km)**;
loaded in dev. Known faults there: Jan and Apr 2022 carry a leg up the
south margin, May 2023 loops. **Chenega is not better** (43 kept against
63, median 0.8 km against 0.7 km): its flow line meets the front at the
north end and stops, and the fjord in front is often as bright as the ice,
so the full front is seen only as the bright rim. Default results stand
there (`faces_wide` kept beside `faces`). Letting the bright-cliff step
follow an oblique front bin to bin was tried and lost months; backed out.
Next for Chenega: a flow line through the middle of the front, then the
bright rim as the face.

## Tiled timelapse: one growing stack (rough-out, 2026-11-27)

Hig, 2026-11-27: the single-video-per-scene frame size came from the Earth
Engine script; he wants coverage that grows as needs emerge, one animation
stack, pan and zoom that do not break, and the result to subsume the videos
assembled so far. Dev only; nothing here is on prod.

**The grid.** The web map's own tiles. 512 px tiles at zoom 12 are 19.1
Web-Mercator m per pixel = 9.2 m on the ground at 61 N, the radar's 10 m
(zoom 13 would be 4.6 m: twice too fine). A tile is about 4.7 km.
**The calendar.** Every tile video holds one frame per calendar month from
`EPOCH` 2014-10 to the newest month in the set (black before a tile's first
month, the last frame held across a gap), so a frame number is the same
month in every tile.

- `tools/glaciers/s1_build/tiles.py NAME...` cuts a built stack into
  `data/glaciers/s1_tiles/{z}/{x}/{y}.mp4` + `manifest.json` (zoom 12 down
  to where the scene is under 64 px, zoom 9 for a 10 km scene). A tile's
  video covers only the part of the tile the scene covers; the manifest
  holds its corners. Level edges are rounded to even pixels so pieces meet
  with no gap. Key frame every 5th frame, no B frames (the player seeks).
  About 2 MB per zoom-12 tile for 146 months; a 10 x 7 km scene is ~25 MB
  over all levels and takes 30 s to cut.
- `/glaciers/timelapse/` (`glaciers/templates/glaciers/timelapse.html`,
  `gl_timelapse.js`, views at the end of `glaciers/videos.py`; shown only
  where `experimental_enabled()`). **Nothing ever plays.** One clock holds
  the frame number; a step seeks every tile's video to it, and no tile's
  frame is copied to the map until all tiles of the level have landed, so a
  month changes everywhere at once. Measured in Chrome, nine tiles: 8 to 10
  months a second at the 10/s setting, no screen frame with mixed months;
  a level change completes in 0.1 to 0.4 s, the level being left staying
  underneath until then.

**Not done yet (in the order I would do them):**
1. Two scenes that share a tile overwrite each other's piece. The builder
   should fetch and cache per tile, so coverage is a list of tiles and a
   scene is only a request for some.
2. One satellite pass per scene today; neighbours on different passes will
   show a seam. Decide per region.
3. The detector reads `stack.npz` per scene; it should read tiles.
4. The older videos (Earth Engine exports) enter by Hig's route: fetch one
   month of the same data over a generous box (that request is its own
   georeference), match the animation's frame for that month to it (a shift
   only, the pixel size being known), and the whole video is placed. Then
   resample onto the grid.
5. The bytes belong on R2; Django serves them only in dev.
6. Faces, flow lines and the retreat plot on this page, and this player
   replacing the placed single videos in `/glaciers/`.

**In the main viewer (2026-11-27, same day).** The engine is
`gl_tiles.js` (`GLTiles.create(map, {base, before})`); `gl_timelapse.js` is
only the bare page. `gl_videos.js` makes one engine (`TL`) and, when a
placed video's scene (`georef.build`, now in the listing) has tiles in the
manifest, `showOverlay(id, 'video')` attaches the engine instead of adding
the single `gv-ov` video: all tiles in view play, not only that scene's.
The panel's play, slider (months of the shared calendar), arrow keys,
opacity and date label drive the engine. No manifest (production) means
`TL.M` is unset and the single video plays as before. The product images
(Median and the rest) are still the single frames. Checked in Chrome on
video 139 (`columbia_big`, loaded into dev with its 17 `--wide` faces).

### Two look directions, every placed video, R2 (2026-11-28)

Hig, 2026-11-28: move the embedded single videos to the free-navigation
tiles, as two layers (ascending, descending, mostly not overlapping); reuse
the Earth Engine exports already downloaded rather than fetch the same
images again; one direction shows by default, and where both exist a toggle
"Alt look direction" appears. **This supersedes items 1, 2, 4 and 5 of the
list above.** Dev only; production still plays the single videos
(`GLACIER_TILES_ON` is off there by default, see below).

**The scheme (`version: 2`).** A tile's key is `a/{z}/{x}/{y}` or
`d/{z}/{x}/{y}`. The manifest: `tiles[key] = {src, scenes: [names], first,
last, nreal, w, h, v, coords, alt?}` and `scenes[name] = {dir, id, kind:
build | export, grade, months: [calendar index]}`. A scene is named for its
build, or `v` + the file's stem for an export. `v` is a hash of what went
into the tile; it rides on the tile's URL (`?v=`) so a recut tile gets past
the browser's and the CDN's cached copy.

**The builder, per tile** (`tools/glaciers/s1_build/tiles.py --sources
FILE [--only NAME|id ...] [--plan]`).
- `manage.py s1_videos tilesrc data/glaciers/s1_tiles_src/sources.json`
  lists every placed S1 video: bounds, the month of each frame, direction.
  **Not into `data/glaciers/` itself**: `views._catalog` reads every
  `*.json` there as a site bundle and a list in one is a 500 on `/glaciers/`.
- Two kinds of source: a build (`stack.npz`, rendered here) and an export
  (the mp4 as placed: `georef.bounds_3857` over its frame, `georef.months`
  per frame; a frame whose label was not read is skipped).
- Every source of one direction that reaches a tile is drawn into it, the
  surest last: a build over an export, a `good` placement over a `fair` one,
  then the longer record. Sources that do not touch inside a tile each get
  their own piece (`d/11/x/y`, `d/11/x/y-1`, ...): one box round them all
  was mostly black at Icy Bay. A piece's video covers the box round its
  sources; ground inside that box that none covers is **black** (mp4 has no
  transparency), so two overlapping but offset scenes still leave black
  corners. Coarser levels are the zoom-12 pixels averaged in whole
  blocks.
- Nothing is stored between sources and tiles except the builds' rendered
  zoom-12 frames (`/Volumes/Nunatak/glacier_s1_tiles/cache/`, 8 GB, safe to
  delete; Nunatak had 30 GB free). Tiles are cut 40 at a time (one ffmpeg
  each), the exports decoded again for each batch.
- Resumable: `out/done.json` holds each finished tile's signature; a rerun
  cuts only tiles whose sources changed. `--only` merges into the manifest.
- **Default direction** (`prefer`): where both directions have a tile, the
  choice is made per patch of touching zoom-12 tiles (more ground x months
  wins) and carried down the levels, so neither a pan inside a patch nor a
  zoom changes the look. The other tile carries `alt: 1`.

**How well the exports sit** (`tile_audit.py SOURCES`): each export against
a build of ours covering the same ground the same way (median images,
edges, cross-correlation). 24 of the 104 overlap a build: 21 within 100 m,
Columbia 101 m, Guyot and Tsaa about 250 m (both weak matches, 0.19 and
0.25). Where the match is clear (0.4 or more) `tiles.py` moves the export
onto the build (`cache/audit.json`). The other 80 exports have no build to
check against.

**The player** (`gl_tiles.js`): every tile in view is on the map, both
directions; where a place is seen both ways the `alt` tile lies under the
other, and on top while `setAlt(true)`. (Showing one or the other per tile
tore a scene apart wherever only part of it was seen both ways. The cost is
that both directions' tiles load there.) `hasAlt()` is true where the view holds
a place seen both ways, and the panel of `/glaciers/` (and the bare page)
shows the "Alt look direction" box only then, with the directions on
screen named beside it. `gl_videos.js` `tiled(v)` now matches exports too,
so any placed video's "Video" plays from tiles.

**Where the bytes are.** R2, `glaciers/s1_tiles/` in the lidar bucket
(`tools/glaciers/s1_build/r2_tiles.sh`: tiles first, manifest last; never
deletes). the environment variable `GLACIER_TILES_URL` is the public address
(read in `glaciers/videos.py`); `GLACIER_TILES_ON` (default: on in dev, **off in production**) decides
whether `/glaciers/timelapse/manifest.json` answers at all, and with no
manifest the single videos play as before. So deploying this code changes
nothing on production until that variable is set. The manifest view reads
R2's manifest (kept 5 minutes) and adds `tile_base`: R2 itself in
production (the bucket's CORS allows `https://landslidescience.org`), and
in dev `/glaciers/timelapse/t/`, which passes R2's bytes through Django
because the bucket does not allow `127.0.0.1`. A copy under
`data/glaciers/s1_tiles/` wins where there is one (the first rough-out's
tiles were moved to `s1_tiles_v0/`, old scheme, deletable).

**Checked in Chrome** (bare page, Icy Bay, both directions): 18 tiles land
through the dev pass-through, the box appears, the toggle swaps which
direction is on top. Not checked: the same in the `/glaciers/` panel, play
speed with both directions loaded, any other region. Dev's pass-through
reads a whole tile per request, so first load of a view takes 10 to 20 s;
production reads R2 directly.

**A full run** (2026-11-28): 134 sources, 1,360 pieces, 3.1 GB, about 15
minutes with two workers. Five workers at 40 tiles a batch held 200 ffmpeg
at once; two at 24 is what was used. The first attempt kept every decoded
frame of an export in memory (15 GB across five workers): `frames()` now
yields one at a time. The upload took 30 minutes at 1.5 MB/s.

**Still to do before production:** the product images (Median and the
rest) and Zoom are per video; faces and flow lines are untouched by this;
the month label burned into each export shows in its tiles (and reads a
different month from the clock when that export is holding its last frame); exports and builds are rendered with
different stretches, which shows at a seam between them; nothing builds the
second direction for a glacier that has only one.

### Anchoring the Earth Engine exports on the archive (2026-11-28)

Hig, 2026-11-28: correct the exports' placements by downloading S1 scenes;
keep the generous-area downloads (they need not be fetched again and could be
a frame of the animation); take two months, one to locate and one in another
season and year to confirm; where they disagree, fetch tiebreaker months.

**The tool** (`tools/glaciers/s1_build/anchor.py --sources FILE [--only ID]
[--tiebreak] [--plan] [--force]`, details in its docstring). Per export,
under `/Volumes/Nunatak/glacier_s1_anchor/<id>/`: every scene's window
(`scenes/`, VV/VH float16, kept for good), each month's mean (`m_YYYY-MM.npz`
+ `.png`), `result.json`, and `look.jpg` (placed frame red, matched green;
checkerboard of the export over ours). Source: Planetary Computer
`sentinel-1-rtc`, every scene of the export's pass direction that month (the
EE scripts do not filter relative orbit). Match: difference-of-Gaussians
edges, normalised cross-correlation, label box masked; four quadrant matches
(+-30 px, `edge` when a peak sits at the limit) show warp within the frame.
Around 80 MB and 2 minutes an export at 4.8 MB/s.

**The decision** (`decide()`): months agree when their shifts are within
20 m on the ground (`AGREE_M`) and each has NCC >= 0.1; three or more
agreeing months are taken whatever their scores; `weak` when the best
NCC is below 0.2. `confirmed` (locate + confirm agree), `tiebreak` (a
tiebreaker month sided with one), `disagree`, `one month`, `no match`.
`tiles.py` takes the anchor shift for `confirmed` and `tiebreak` (not a
`weak` one with fewer than three months), else the old build audit (NCC
>= 0.4), else the placement as it was; the manifest's scene entry says
which (`fix`: anchor | audit | placed | exact). Results agree with the
independent build audit where both exist (Chenega anchor -12.4/-1.3 px,
audit -14/-2).

**The run** (2026-11-28/29, all 104 exports; Nunatak unplugged once and
the token fetch timed out once, both resumed, `build.Signer` now retries):
92 confirmed, 7 decided by a tiebreak, 3 disagree after tiebreaks (Guyot
13, then 68 and 77 settled by a second pass), 5 exports left `placed` in
the tiles (13; weak with two votes: 8, 15, 48, 92). Shifts applied:
median 32 m, 90th percentile 83 m; 8 over 100 m, largest 22 (425 m) and
94 (266 m), both with locate and confirm within 1.5 px of each other and
their `look.jpg` checkerboards continuous (moraines, shoreline). 8 GB on Nunatak.

**Applied in dev**: recut into `/Volumes/Nunatak/glacier_s1_tiles/out_anchor`
(hard links to `out/` plus recut tiles; writes go via `.part` + rename, so
the R2 mirror `out/` is untouched), and the changed tiles + manifest copied
to the main checkout's `data/glaciers/s1_tiles/`, which dev serves ahead of
R2. Not on R2, not in production.

**The quarter-frame scatter.** Among good matches the east-west spread
is about 4 times the north-south one (2.5 vs 0.6 px sd). Untested
explanation: Earth Engine's terrain correction (a coarser DEM north of
60 N) misplaces pixels along the look direction, which in Alaska is near
east-west, by an amount that depends on height and on which relative orbits
went into the month. A single shift per export cannot remove that; a face
traced on one direction can still sit off on the other by tens of metres.

### Where the radar puts the lagoon: Sitkagi (2026-11-29, measured; correction not built)

Hig at Sitkagi: the ascending timelapse sat off the faces after anchoring,
and the lagoon outlet (59.71006, -140.63317, at sea level in every DEM)
also moves between look directions, so a stale DEM could not be the whole
story. Measured against clear summer Sentinel-2 NIR waterlines (one a
year, 2017-2026) and two NISAR GCOV passes (Aug 2026). Scripts, figures,
cut-outs: `/Volumes/Nunatak/glacier_s1_anchor/geoloc_2026-11-29/`; the
NISAR files in `../nisar/`; the build's references in
`/Volumes/Nunatak/glacier_s1_build/sitkagi/ref/`.

**What the Planetary Computer RTC is.** Terrain-corrected with
*PlanetDEM* (SRTM-based, i.e. the February 2000 surface), not Copernicus
(collection description). Orbits RESORB. At Sitkagi SRTM runs a median
12.6 m above Copernicus; at the lagoon ice cliff 57-76 m where the water is
now.

**Findings.**
1. *Within one relative orbit the scenes agree with each other to 1-8 m*
   (`register.py`: phase correlation of each scene against the median of
   its neighbours, 142 windows, NCC 0.85; a planted shift comes back within
   0.2 px). Orbit 116 (our descending build), S1A 2017-26 and S1D 2026: sd
   about 1 m. Ascending orbits 50 and 123 each hold across 2018-2026 and
   S1A/B/C/D. So a single-orbit monthly mean is not blurred, and per-scene
   registration buys nothing (experiment (a), concluded; restack not
   needed). I had said earlier the error varied scene to scene: wrong, that
   was edge-method noise and real waterline change between dates.
2. *Between ascending orbits 50 and 123 there is ~55 m east-west.* A month
   that mixes them (our ascending archive months in `anchor.py`, likely the
   Earth Engine ascending exports) is blurred by that much, and anchoring
   to such a month inherits it. This, not terrain, is most of what Hig saw
   at the outlet.
3. *The stale DEM is the main error for the faces.* Descending minus
   Sentinel-2, east-west, binned by SRTM height: -31 m (3-8 m), -47 (15-25),
   -92 (40-60), -134 (60-90): about 1.4 m per m of height (1/tan 36 deg)
   plus a constant of roughly -20 m. North-south scatters ~22 m between
   dates (the coast runs east-west; the tide moves it).
4. *NISAR is well placed*: both passes within ~5 m east-west of Sentinel-2
   on low ground. Its DEM is Copernicus 2023_1 (still the 2011-15 surface),
   so it is not fresher; it is an independent geolocation, readable by
   window over HTTP (512x512 gzip chunks; 3 s for this window; needs the
   Earthdata login in ~/.netrc).

**The faces now on prod are ~110 m west of the shore.** Current faces
(`sitkagi/faces/faces.geojson`) against the Sentinel-2 lagoon shore on the
same month, ten summers: median -110 m (MAD 70). Moving each vertex east
by SRTM height / tan 36 deg: -19 m. Plus 20 m: +1 m; single dates mostly
within +-20 m, 2017-18 about -40, 2024 +59 (the cloudiest image).
(`faces_vs_s2.py` in the folder above.)

**What a correction would be (not built; Hig to decide, and Hig may move
to single-view builds instead):** per face vertex, move toward the
satellite by (PlanetDEM height - water level) / tan(incidence) plus the
orbit's constant (here ~20 m); SRTM stands in for PlanetDEM. The display
choice from the earlier plan (draw faces into the shown direction's
distortion, or warp images) still stands. `anchor.py` should not anchor on
months that mix relative orbits.

**The look-direction toggle now switches** (Hig, 2026-11-29): `gl_tiles.js`
loads only one direction per both-way place; `setAlt` swaps them. The seam
where a scene is only partly seen both ways now shows (the overlay hid it).
Dev only, uncommitted to prod.

**Decision (Hig, 2026-11-29):** accept the Sitkagi offset for now; no
correction built. Future faces and animations may come from single-view
(one relative orbit) builds instead.

## NISAR monthly timelapse, and one playback tool for every video (2026-11-29/30)

### Resume here (2026-11-30)

State: everything below is in dev (:8004), committed on branch `glaciers`
locally, not pushed, not on R2, not deployed.
- **Tried by Hig in dev:** NISAR layer at Malaspina/Icy Bay; hh_hv colours;
  4 fps; skip-missing; the centrelines and outline switches; pass dates.
- **Not yet tried by Hig:** Kachemak Bay layer; the convergence (single S1
  videos dropped in favour of the map timelapse).
- **Not browser-tested by me** (no unasked browser tests): the convergence,
  and the pale wide `gv-seg` lines hiding with the centrelines switch.
- **Open question to Hig:** should S1 playback also default to 4 fps? It is
  still 10.
- **Before production**, each step on its own approval:
  1. Fast-forward `main`.
  2. Upload `/Volumes/Nunatak/glacier_nisar/tiles/nisar/` (448 MB, 772 tiles)
     to R2 at `glaciers/nisar_tiles/`.
  3. Deploy.
  4. Set `GLACIER_TILES_ON=true` on the droplet.

  The S1 tiles also wait on their own R2 refresh after anchoring (section
  "Anchoring the Earth Engine exports on the archive"). Until tiles are on,
  prod keeps the single-video fallback, so the code deploys safely.
- **Possible next:**
  - A descending layer.
  - More areas.
  - Feb-May 2026 once ASF has them: rerun scenes.py, fetch.py and
    tiles_nisar.py. A new month inside the clock is fine; one beyond it
    extends the clock for every area, so rebuild them all.

### What NISAR gives

**Product.** NISAR L2 GCOV:
- Gamma0, HHHH and HVHV, Copernicus DEM 2023_1.
- Left-looking, so ascending passes look west.
- Releases: BETA_V1 (Nov 2025-Jan 2026), PROVISIONAL_V1 (Jun-Oct 2026),
  V1 (Nov 2026). Feb-May 2026 were not on ASF on 2026-11-29.

**Reading it.** Each file is several GB, but chunked 512x512 gzip, so
fetch.py reads only the area's window over HTTP:
- h5py + fsspec on ASF's signed address, fetched per pass with `curl -n -L`
  and the Earthdata login in `~/.netrc`.
- Each window is warped in linear power to the zoom-12 Web Mercator grid
  (19.109 m px, whole 512 px tiles) and stored as dB float16.

**Monthly picks.**
- One pass per month: the one nearest the 15th that covers the whole area,
  latest release kept.
- A pass reaching the area in two frames (Kachemak, track 78, frames 31+32)
  is read frame by frame, and the second fills the first's gaps.
- Hig, 2026-11-29: one image a month even though there are more; beta
  months included; ascending first.

**Two areas, both ascending, both nine months** (2025-11, -12, 2026-01,
-06 to -11), on one 13-frame clock from 2025-11. Feb-May are held frames
(the month before is shown), skipped by default:

| Area | bbox W S E N | Track | Pass dates |
|---|---|---|---|
| Malaspina lower lobe + Icy Bay (`malaspina_icy`) | -141.85 59.62 -139.75 60.22 | A164 | 21 Nov, 15 Dec, 20 Jan, 25 Jun, 19 Jul, 12 Aug, 17 Sep, 11 Oct, 16 Nov |
| Kachemak Bay (`kachemak`) | -151.65 59.33 -150.35 59.81 (east edge trimmed from -150.2: the union of frames covered only 94%) | A78 | 15 Nov, 9 Dec, 14 Jan, 19 Jun, 13 Jul, 18 Aug, 11 Sep, 17 Oct, 10 Nov |

check.py: the months agree in geometry to within a few metres. Kachemak's
winter HV runs up to 3.4 dB darker, which is real (snow and frozen ground),
not a calibration step between releases.

**Colours** (render.py `hh_hv`, chosen by Hig): R = HH [-22, 2],
G = HV [-28, -5], B = HH-HV [1, 14]. The ranges are fixed across months and
were taken from the data; the S1 ranges saturated L-band land to yellow.
The 3x3 Lee filter is applied first.

**The bright band at 60.15071, -141.39204** (Hig asked): an RTC artifact.
The Copernicus DEM still holds the old ice cliff there. Area normalisation
over that false slope brightens a strip. It is the DEM, not the scene.

### The pipeline (`tools/glaciers/nisar_build/`, OUT = `/Volumes/Nunatak/glacier_nisar`)

    python scenes.py NAME --bbox W S E N --track 164 --dir A     # OUT/NAME/scenes_A164.json (editable)
    python fetch.py NAME --scenes scenes_A164.json              # OUT/NAME/A164/<month>.npz + grid.json
    python check.py NAME A164 [--ref 2026-08]                   # geometry + brightness vs one month
    python render.py NAME A164 sheet | video --palette hh_hv    # stills / preview mp4
    python tiles_nisar.py NAME A164                             # OUT/tiles/nisar/ (merged manifest)

Run these with `/opt/anaconda3/bin/python` and `/opt/homebrew` GDAL.

**Tiles.** tiles_nisar.py uses the same scheme as the S1 tiles (version 2:
512 px, zoom 8-12, one frame per calendar month, held frames, keys
`a/z/x/y`) but keeps its own manifest and epoch:
- It merges into the existing manifest and refuses a layer that would
  change the clock under the others.
- Per scene, `dates` maps frame index to the pass date. The manifest carries
  `sensor: 'NISAR L-band'`.

**Serving.** Dev copy: main checkout `data/glaciers/nisar_tiles/`.
`glaciers/videos.py` `TILE_SETS` serves the manifest and tiles:
- At `/glaciers/timelapse/nisar/manifest.json` and `.../nisar/t/...`.
- Local directory first, else R2 (`GLACIER_NISAR_TILES_URL`, default
  `https://lidar.landslidescience.org/glaciers/nisar_tiles/`).

### Page changes (Hig's requests, 2026-11-29/30)

**Engines and playback.**
- `gl_tiles.js` takes `opts.id`, the layer-id prefix: S1 keeps `tl-` and
  NISAR uses `tn-`. Two engines live side by side (TLS, TLN in
  `gl_videos.js`).
- The timelapse panel has a *Sensor* select. NISAR opens at 4 fps; S1 is
  still at 10.
- *Skip missing scenes* (on by default) steps and plays past held months.
- The date line shows the frame's month and the exact pass date(s) of the
  scenes on screen. A held month shows "(no image) · showing <date>".

**Switches, kept in the URL.**
- *Centrelines* turns off everything drawn as a line: RGI reference, the
  network (`gn-path`, `gn-nodes`; the `flowline` LSScarps kind), and the
  video-linked segments `gv-seg`, the pale wide lines. Hash `cl=0` when off.
- New *Glacier outline* switch on the Retreat tab (`rt-outline`; hash
  `go=0` when off) hides the reference outline, selected or not.
- Both hash keys are additive.

**One playback tool** (Hig, 2026-11-30: "converge the interface to just the
generalized timelapse interface"). Every placed video now plays through the
map timelapse:
- `GLVideos.playHere(id, month)` frames the video's footprint and opens the
  S1 timelapse with that video's look direction on top.
- A face popup also seeks to the face's month, paused.
- The footprint menu offers *▶ Timelapse* plus the products (Median, Range,
  Variability, Sign, Edges). Hig chose to keep the products, via the
  footprint.
- *Video* and *In a box* are gone.

What still plays in a popup:
- The three unplaced videos.
- Every video when no tile manifest is served (prod while
  `GLACIER_TILES_ON` is off).

**Accepted loss** (Hig: "accept for now"): where an export lies under one
of our builds in the same direction, its own frames cannot be seen in the
overlap (about 24 exports).

## Amalia Glacier, Chile: a timelapse outside Alaska (2026-12-26, dev only)

Two builds, tiles only: **no `glacier_videos` row**, because `s1_videos built`
needs a flow line and the network and RGI table are Alaska only. The map's
Timelapse button works from the tile manifest alone. No faces, no retreat plot.

| Build | Frame | Track | Months |
|---|---|---|---|
| `amalia_desc` | 18 x 14 km at -50.935, -73.65 | desc 112 | 83, 2015-05 to 2026-11; none 2022-01 to 2025-02 |
| `amalia_asc` (`--rel 106 --min-valid 0.6`) | 11 x 8 km at -50.935, -73.69 | asc 106 | 84, 2017-02 to 2026-07; none 2019-06 to 2020-05, 2022-01 to 2023-03 |

Track 106 ends about 2 km behind the front (black beyond), but it is the
one with images through 2023-24.

They are listed in `data/glaciers/s1_tiles_src/extra.json` (next section), so
a full tile run keeps them. 35 tiles, 68 MB, in `out_anchor` and the dev copy; not on R2.

## Create timelapse: a build asked for from the map (2026-12-26, dev only)

Hig, 2026-12-26: where no timelapse covers the view, the *Timelapse* button
becomes *Create timelapse* and starts a run for the view, with a clear
warning for a giant area. Editors only; everyone else keeps the greyed-out
button.

**The parts.** The container cannot build (no ffmpeg or OpenCV, no Nunatak),
so the page only queues.
- `gl_create.js`: the panel. The frame is the view less 3% a side, drawn
  dashed; size, time and disk follow the map as it moves. The button shows
  the progress of a build in view. When one finishes, `GLTiles.reload()`
  reads the manifest again, so no page reload is needed.
- `glaciers/timelapse_jobs.py`: the queue (one JSON file a job in
  `data/glaciers/s1_jobs/`), the checks, and **the size limits**: a warning
  and a box to tick above 200 km2, refused above 400 km2, at most 5 waiting.
  `GLACIER_BUILD_ON` (default on in dev, off in production).
- `tools/glaciers/s1_build/worker.py`: does the work, one job at a time.
  **It must be running on the workstation**; the panel says when it is not:

      caffeinate -i -s /opt/anaconda3/bin/python tools/glaciers/s1_build/worker.py

  It picks the best pass in each look direction, runs `build.py` for each,
  cuts the tiles and copies them to the dev site. Not to R2. An interrupted
  job goes on from its fetched scenes when the worker starts again. Logs:
  `/Volumes/Nunatak/glacier_s1_build/logs/job_<id>.log`.

**Adding to a tile set: `tiles.py --near`, not `--only`.** `--only` draws a
tile from the named sources alone, so a coarse tile shared with a neighbour
lost the neighbour. `--near` brings in every source that shares a tile, recuts
only those tiles, and stops if a scene already in one is not among its
sources. Checked at Tyndall, Columbia and Guyot: nothing to recut, so it
reproduces the full run's signatures.

**`extra.json`** (beside `sources.json`) lists builds that are not
`glacier_videos` rows; `tiles.py` adds it to whatever `--sources` gives.

**Publishing a build to production (2026-12-26).** Production plays only what
was chosen, from its own R2 folder `glaciers/s1_tiles_pub/`
(`GLACIER_TILES_ON=true` and `GLACIER_TILES_URL` in the droplet's `.env`):

    /opt/anaconda3/bin/python tools/glaciers/s1_build/publish.py NAME          # says what would go
    /opt/anaconda3/bin/python tools/glaciers/s1_build/publish.py NAME --push   # uploads

NAME is the job's name (its json in `s1_jobs/`) or one build. It adds to what is
already there (`s1_tiles_src/published.json`), needs no deploy, and shows
within 5 minutes. First two: `amalia` and `n6145w15189_b2ea` (west of Cook
Inlet), 83 tiles, 186 MB. The full set in `glaciers/s1_tiles/` (the anchored
Earth Engine videos) and NISAR still wait on Hig's review, so on production
those videos play singly beside the tiles; their panel keeps its *Video*
button by asking `tiled(v)`, not whether any tiles exist.

**Limits to know.**
- Builds end at the tile set's last month (2026-11 now). A later month
  lengthens the clock for every tile, which takes a full recut.
- The button offers a build only where *nothing* covers any of the view. Next
  to an existing timelapse, zoom or pan until it is out of view.
- No database row, so no footprint box, product images, faces or flow line.
- Nothing deletes a build from the page.

Tested 2026-12-26: Grey Glacier, 63 km2, both directions, 502 scenes, 10.3
minutes; a cancel while queued and while fetching.

**Hig's first build played nothing (2026-12-26, fixed).** The build was good;
the manifest was a 500. Docker Desktop: when the host renames a new file over
an old one, a running container process still sees the name but cannot open it
until the directory is listed again. `videos.on_disk()` lists and retries;
anything the dev server reads that a host tool replaces should go through it.
The page also played its old manifest without a word: *Play* now rereads it
when the build is not in it, and says so if it still is not.

## Texture: ice against water (`faces.py --texture`, 2026-11-27)

Hig, 2026-11-27: the glacier's texture differs from the water's; explore
roughness at several length scales, and a directional measure for the
lines of crevasses.

**The test** (`/Volumes/Nunatak/glacier_s1_build/queue/texstats.py`, not in
the repo; Columbia small frame, labels from the 18 `--wide` faces by
distance along the flow line, 62 months, 9 of them "hard": water within
4 dB of the ice). AUC of each statistic alone, ice against water:
brightness 0.88 in a typical month but 0.41 in the hard ones (wrong way in
7 months); roughness at 20 m 0.74 / 0.71 and never the wrong way; Gabor
stripe anisotropy at 80 m wavelength 0.74 / 0.74, its energy 0.78 / 0.75,
never the wrong way; roughness at 80 and 160 m flips in a third of months
(it lights the face and the shore, not the ice). Boosted trees, each year
predicted from the others: brightness only 0.90 typical / 0.42 hard;
roughness + direction with no brightness 0.93 / 0.85; all 0.98 / 0.90.
Single scenes score the same as monthly means, so the monthly stack is
enough. Still wrong: a fjord filled edge to edge with bright ice (2026-03).

**In the detector.** `fk.tex_features` (13 statistics; the Gabor bank is
applied in the frequency domain), `fk.ice_likeness` (trains on the faces
the other passes kept, writes `faces/ice_like.npy` as 10 x (P - 0.5) so the
edge finders' dB thresholds keep their meaning) and `faces.texture_pass`:
one more candidate per month, found by `faces_single` and scored by
`face_confidence` in that map, **only in months the other passes left
empty**, and at least half as long as the shortest face it learned from
(300 m stubs along the scene seam scored well otherwise).
Columbia small frame, `--wide --texture`: 30 months kept against 18.
By eye about 11 of the 14 texture faces follow the calving front
(2020-01 to -03, 2020-07, 2020-12, 2021-01, 2022-06, 2022-12, 2024-02,
2024-08, 2025-01); 2018-11 is a hooked stub and 2025-09 wanders in
melange. 2024-03 (a brightness face 350 m down-glacier of its texture
neighbours, the month Hig flagged) is now dropped as a spike.

**Open: margin legs.** `fk.trim_margin_legs` (drop the ends of a trace
where the ground on the non-ice side is ice in under 25% of all months)
changes 23 of 30 faces on paper and nothing visible on `kept.jpg`: the
legs up the south-east margin in 2020-12, 2021-01, 2022-04 remain. The
land beside the glacier is called ice in many months (the classifier has
only seen ice and water). Next: check the sheet draws the trimmed
coordinates, then give the classifier a third class from the texture
correlation's rock.

**Wide Columbia frame, `--wide --texture` (2026-11-27):** only 3 texture
faces added (20 kept against 17; 2021-12, 2022-11, 2022-12), where the
small frame gained 12. Same number of texture candidates (71 months) but
the share of each trace with a clear step is half (median `clear` 0.21
against 0.44, median step 2.1 against 2.9 on the 10-point scale): in the
wider channel the traces run further along the margins, and the margin
length counts against them. So the margin legs are what holds the texture
pass back, not only a cosmetic fault. Loaded in dev (video 139).

**Review aids (2026-11-27).** (1) "Highlight this month's faces" in the
video panel (`gl_videos.js` `hlApply`, layers `gv-hl`, `gv-hl-casing` over
the `gx` obs tiles): terminus lines of every source whose dates include
the month on screen, in cyan. The obs tiles now carry `ym0` / `ym1`
(year * 12 + month of `date_min` / `date_max`); **after a deploy the tile
stamp must be bumped** (`views.bump_stamp()`), and a browser that has
`api/sources/` cached keeps the old stamp until a hard reload. (2) A month
the scene has no image for (the manifest's `scenes[name]` lists the frames
that are real) shows "(no image)" beside the date: the tile holds the
month before. Columbia's pass (descending 160) has no scene in 2025-02 or
2025-04, which is why March and April 2025 looked the same.

**What the review found (Hig, 2026-11-27), not fixed:** Columbia 2025-03
(wide frame, `single`, score 0.91) follows the front on its east half and
a melange edge out in the fjord on its west half; 2021-09 (small frame)
likewise follows a contrast in the water. And the texture map is not a
position reference: its ice edge sits up to 300 m up-glacier of very clear
brightness faces on the small frame (2021-02, 2021-03, 2021-12, 2023-03,
2024-01) and 50 to 110 m seaward on the wide frame, from the 250 m label
margin and the 80 to 160 m windows. So a texture face's position is good
to a few hundred metres only, and 2024-03 being "a spike" against its
texture neighbours was that bias, not evidence against the face. Use
texture to say which side is ice, and the brightness edge (as
`faces_local` does) to place the line; score each stretch of a trace, not
the whole.

### The timelapse as a property of the map (2026-11-27)

Hig: access to the videos should belong to the map, not to the face traces
or a video's box. `gl_videos.js` puts one button on the map, "▶ Timelapse"
(`mapBtn`, `.gv-tlbtn`), greyed out where nothing covers the view. Pressed,
it plays the tiles in view (`showTimelapse`: `OV.map`, no single video, so
the panel has no products and no Zoom); where the view has no tiles
(production today) it plays the placed video nearest the middle of the view.
A video's box and corner dot still open that video and its products.

### Columbia: one face a month (dev, 2026-11-27)

With two Columbia builds loaded, months had two faces. Each month's faces
were looked at over that month's image and all but the best hidden through
the rejection table (`glacier_face_rejects`, user `claude`, the note says
"Duplicate: ..." or "Bad: ..."), so each can be restored from the glacier's
rejected list. 23 months remain, one face each. Hidden as bad, not as
duplicates: `columbia:2019-08`, `columbia:2021-09`, `columbia:2022-04`,
`columbia_big:2025-03`. A rejection is keyed on build and month, so it will
also hide a better face a later detector run makes for that month: clear
the "Bad" rows when the detector is re-run. Kept with known flaws (the face
stretch is right, a leg runs on along the margin or shore): 2022-01,
2022-11, 2022-12, 2023-05, 2024-02, 2024-03.

### Path faces: a wall-to-wall path through a per-month ice map (experiment, 2026-11-27)

Hig's review of the pruned Columbia set: May 2023 follows dark water
against berg-rich water and misses the obvious face; January 2024 outlines
some melange; clear faces go untraced (May 2026, a shadow along the face;
November 2026, shadow turning to a bright face). The existing passes all
start from "the glacier is the bright part", so they fail when it is not,
and their traces are contours, which run on up a margin.

The experiment (`tools/glaciers/s1_build/pathface/`, working copies and
data in `/Volumes/Nunatak/glacier_s1_build/queue/`: `pf_crop.py`,
`pathface.py`, `pf_sheet.py`, `pf_run.sh NAME MINRUN`; not yet part of
`faces.py`):

1. **Land, once.** A classifier on per-pixel statistics over all months
   (median and spread of VV and VH, mean texture) separates rock (outside
   the old channel) from the channel near the flow line. At Columbia the
   old channel was 67% of the crop and took in the vegetated ground beside
   the glacier; the land map cuts it to the fjord and the ice. The fjord
   walls are this land, opened by 9 px so the seam between two radar
   scenes is not a wall.
2. **Labels for every month, from the faces either side in time.** For a
   month between two known faces: ice where both have ice, water where
   both have water, 300 m clear of each; plus ice far up the trunk and
   water far down the fjord. A month with its own known face is labelled
   by the side of it.
3. **One ice/water model per month, from that month's own labels**
   ("ice this month looks like the trunk this month, water like the fjord
   seaward of the last face"). This is what fixed the reversed months: a
   single model for all months called bright melange ice in May 2023 and
   May 2026 whatever labels it had. Fine features only (brightness,
   roughness at 20 and 40 m, gradient, 40 m striping): with the coarse
   ones the map called the last 300 m of the glacier water.
4. **The face is the cheapest path from one wall to the other** along the
   ice edge of that map (`skimage.graph.MCP_Geometric`), ice on the
   up-glacier side, kept out of ground already labelled ice or water and
   out of the fjord more than 1 km seaward of the last known face. A path
   has two ends on the walls, so it cannot run up a margin.
5. **Snapped to the sharpest brightness edge within 300 m**, by a second
   path. The ice map says which side is ice; the image places the line.
6. **Clear stretch.** Along the path, ice-map value 200-400 m up-glacier
   minus the same seaward; the longest run above 0.5 is the face. A run
   of 1.5 km at 90% clear is used as a known face for its neighbours in
   the next round.

Columbia, 90 months, two rounds from the 22 reviewed faces: 60 months
with a clear run of 1.5 km or more (the old passes kept 20 on this
frame). Against the reviewed faces the path is 10-40 m off (median).
Looked at one by one (`review/_pfsheet_*.jpg`): about 50 right, among
them March 2025 and September 2021 (which the old passes got wrong), May
2023, May and November 2026, and most of 2025-26; about 7 wrong, nearly
all June to September, when the wet glacier and the melange look alike
(2022-08, 2022-09, 2024-06, 2024-08, 2024-09), one down the scene seam
(2019-02). November 2026 is traced only along the shadowed 1.6 km.

Not done: the wrong summer months pass the clear test (it was loosened
from a 250/100 m to a 200-400 m comparison to survive the map's bias, and
went from 29 to 59 months passing; that needs a second look); no time
filter (the worst misses sit far seaward of their neighbours); rounds are
not stable (a face accepted in one round can change the next); the far
ice zone is assumed to be ice in every month; nothing is loaded into the
viewer.

Chenega through the same scripts (`pf_run.sh chenega 60`, seeded from its
53 existing faces scoring 0.9 or more, there being no reviewed ones): 84
of 90 months have a clear run of 600 m or more. Of the 30 looked at
(`review/_pfsheet_chenega_0.jpg` and `_4.jpg`) all but one (2018-11,
inside the glacier) lie on the face, but many cover only 0.7-1.4 km of a
face about 2.5 km wide. The front barely moves, so the "water where both
neighbours have water, 300 m clear" rule leaves almost none: only 33 of
the 134 month-fits over the two rounds had labels enough for a month's own
model; the rest used the all-months model.

#### Path faces, second day (2026-11-28): rules by glacier and season, extension, time and shape filters

Hig: keep improving, extend the partial traces, consider glacier-specific
and season-specific rule parameters.

- **Rules file** `pathface_rules.json` (beside `pathface.py`). A month's
  rule is `default`, then its season, then the glacier, then the glacier's
  season; later wins (`rule(month)`). Today: `summer` (June to September)
  asks a clearer stretch (`clear_thr` 0.6, `keep_clear` 0.85) and sets
  `shape_px`; `chenega` has shorter lengths, nearer clear offsets
  (100-200 m, not 200-400 m), a 100 m label margin (not 300 m) and a lower
  bar for a month's own model, its front being narrow and nearly still.
- **Extension.** Beyond the clear stretch the face carries on along the
  path while the image keeps the same kind of step across it: same sign as
  the clear stretch's median step, and at least half its size (2 dB at
  least), across gaps of 80 m. Columbia November 2026: the clear 1.5 km is
  the shadowed part, and the extension carries it up the bright north end
  (3.0 km); the tails to the walls over debris do not pass.
- **Kept** = a clear stretch of `min_run_px` at `keep_clear`; then the
  time filter (`facekit.drop_spikes` on where the path crosses the flow
  line); then a **second tier**, a shorter stretch (`confirm_run_px`) that
  crosses the line between the kept faces either side of it in time, give
  or take `confirm_px`; then the **summer shape rule**: the clear stretch
  must lie within `shape_px` plus half of what the front moved between the
  nearest faces kept in the other seasons (a melange edge can cross the
  flow line in the right place and lie the wrong way: Columbia August and
  September 2024, 36-39 px off, dropped). Reviewed faces are exempt from
  the filters.
- **The scene seam** was an edge in the ice map (unpredicted pixels read
  as 0): the map is now filled from where it was predicted. February 2019
  moved from the seam onto the face.
- **Two passes in one run**, the first with the reviewed (or seed) faces
  alone as the known ones, the second with those it kept added, so a run
  no longer depends on the run before it.

Columbia: 58 of 90 months kept, median face 3.2 km (clear part 3.0 km).
The 28 months of 2023-26 were looked at again and all lie on the face or
plausibly so. Known doubtful: 2022-09 (through the fjord, position
plausible), 2022-06 (extension round a melange lobe), 2024-10. Where the
front crosses the flow line now reads as a clean retreat series, 594 px
(2018-08) to 1260 px (2026-11).

Chenega with its own rules: 60 of 90 months kept, median face 2.2 km
with a clear part of 1.1 km (the extension doubles it; the face is about
2.5 km). A month's own model now fits in 57 of 88 month-fits (was 33 of
134). Of the 30 looked at (`_pfsheet_chenega_1.jpg`, `_3.jpg`) all lie on
the face; still short: 2022-03, 2025-03, 2025-05 (0.6-0.8 km); 2026-06
and 2026-08 sit at the north corner and turn along the shore. There is no
far-water zone at all (the flow line leaves the frame just past the
face), which a slightly larger frame would cure.

**In dev for review (2026-11-28).** `pathface/pf_export.py NAME` writes
the kept path faces as `OUT/NAME/faces_path/faces.geojson` (method
`path`, score = clear share of the clear stretch, plus `clear_m` and
`length_m`) and stages it beside the mp4, keeping the older staged file
as `faces_before_path.geojson`; `OUT/NAME/faces/faces.geojson` is left
alone because it seeds pathface. Loaded with `manage.py s1_videos faces`:
columbia_big 58 faces (replacing 20), chenega 60 (replacing 63). In the
dev rejection table the three `columbia_big` rejections of 2026-11-27 were
cleared (they would have hidden the new faces of those months) and the six
small-frame `columbia` faces still showing were hidden as "Superseded", so
Columbia shows one S1 face a month. Chenega was cut into tiles
(`tiles.py chenega`, 10 tiles), so the map's Timelapse button plays it
with the highlight.

#### Path faces, after Hig's dev review (2026-11-28, later)

Hig: melange in front of the face traced as the face (Chenega 2020-03,
2020-09, 2024-04, 2024-05, 2026-09; Columbia September months, 2023-09
north end), clear months unmarked (Chenega 2018-08, 2023-11; Columbia
2018-11, 2025-01), Columbia January-April 2022 running up the southeast
margin. Cues offered: the true face is uniform in brightness along its
length; melange texture differs from the glacier's.

- **Water memory** (`water_memory`): ground that was open water, well
  inside it, in 3 or more of the months around this one is not glacier
  this month. Columbia looks 12 months back only (it retreats); Chenega
  12 each way (it oscillates).
- **Novelty** (`novelty`, Columbia): ground unlike any of the month's
  labelled ice (Mahalanobis distance in brightness and fine texture, over
  1.3 x the ice's own 97th percentile) is not ice whatever the two-class
  model said. Fixed Columbia 2023-09's north end. Texture alone (no
  brightness) did not separate Chenega's melange from its ice
  (`pf_tex1.py`), so it is off there.
- **End trim** (`end_trim_cos`): a stretch of 300 m or more running along
  the flow within the outer 35% of the face is a margin or shore leg; the
  face is cut inside it. Removed the 2022-01 and 2022-04 tails.
- **Land map**: ground dark in most months is never land (Chenega's calm
  fjord kept a steady pattern and read as rock, so there was no water in
  front of the face to label).
- **Seeds**: `bad_seeds` per glacier (the Chenega months above were among
  the old detector's 0.9 faces it was seeded from).
- **Second tier** takes the extended length and one-sided neighbours
  (Columbia 2025-01 kept); a trace along the scene seam is no face;
  `ext_step_frac` 0.35; Chenega's clear test compares the iciest point
  up-glacier with the wettest seaward (`clear_best`), its fjord being too
  narrow for a fixed offset.

Columbia: 68 of 90 months. Chenega: 35 of 90, median face 2.4 km (was 60
months at 2.2 km with a 1.1 km clear part); the 30 looked at run the full
face. 2024-04 and 2026-09 now follow the face; 2018-08 is kept. Still
missed: Chenega 2020-03 (path still on the melange edge), 2020-09,
2024-05, 2023-11 (no face kept); Columbia 2018-11 (the ice map calls the
melange in front ice; only far labels exist that early). Not tried: the
uniform-brightness-along-the-face cue as a path cost.

#### Path faces, more experiments (2026-11-28, evening)

- **A bug cost Chenega 39 months.** The seam test ("a trace along
  unpredicted ground is no face") took the whole fjord outside the old
  channel for a seam once the land fix had opened it, and zeroed every
  face beside it. Only thin unpredicted ground counts now, except where a
  glacier's rule says `seam_any` (Columbia, where the old channel stops at
  the scene seam in places and two seam traces, 2019-09 and 2019-10, came
  through the thin test). The right cure is to predict the ice map on all
  non-land ground, not only the old channel (features are stored for the
  channel only): not done.
- **Local faces** (`local`, third tier, method `local`): a month still
  without a face is searched within `half_px` of the kept faces either
  side of it in time (within `max_gap` months), for the sharpest
  brightness edge of one sign from one end of the neighbour to the other.
  Kept if the step is 2 dB or more along 80% of it and the brightness
  just up-glacier of it varies by under 5 dB (10th to 90th percentile;
  Hig's cue that the true face is uniform along its length). Chenega
  2023-01, 2024-03, 2025-06 and Columbia 2019-01 are right; Columbia
  2026-03 passed at 70% and was wrong, hence 80%.

Chenega 77 of 90 months (median face 2.4 km); 2020-09 now follows the
face behind the melange. Columbia 69. Still without a face: Chenega
2020-03, 2020-10, 2021-10, 2022-11, 2023-09, 2023-10, 2023-11, 2026-10
(the first path crosses the flow line about 400 m seaward, on a melange
edge, and nothing is kept; no neighbour-guided face passed either),
2024-05, 2018-09, 2019-09, 2023-04, 2026-03; Columbia 2018-11. Doubtful
and kept: Chenega 2024-10 (about 300 m up-glacier of the bright face
line), 2022-04, 2022-05.

#### Path faces, last round before the pause (2026-11-28, late)

State in dev: Columbia 70 months (68 path + 2 neighbour-guided), Chenega 74
(53 path + 21 neighbour-guided). The sets they replaced are kept as
`queue/pf_faces_r6.json` and `queue/pf_chenega/pf_faces_r6.json`.

- **The neighbour-guided search had never run for most empty months.** Its
  band was the ground between the two neighbouring faces; where one
  neighbour is longer than the other, the path's start lay outside the band
  and the search returned nothing without a word (11 of Chenega's 13 empty
  months). The band now includes the ground beside the first neighbour.
  `PFDBG=1` prints why a search returned nothing.
- **Partial neighbour-guided faces** (`local.part_px`): where the whole line
  fails the step or the uniform-brightness test, the longest stretch that
  passes both is kept if it is `part_px` long.
- **What the Chenega "400 m seaward" months were.** Not a melange edge: a
  strip of unpredicted ground (the seam between two radar scenes) runs down
  the fjord in front of the face, and the path ran along it. The seam test
  was already throwing those out. It also means a path face that hugs the
  dark water for a long way at Chenega is suspect: the face is the bright
  rim, and since about 2020 a lobe of melange sits between the rim and the
  water. `seam_frac` (default 0.4, Chenega 0.3) is the share of the clear
  stretch on the seam above which a face is dropped; 0.6 let three seam
  traces back in.
- **Uniform brightness as a test on path faces** (`path_uniform_db`, Chenega
  8.5, off elsewhere): brightness 50 m up-glacier of the line, 10th to 90th
  percentile along it. Twelve Chenega path faces fail; the search above
  re-traces six of them along the rim. It also drops months that look clear
  (March, April and December 2022, December 2023, March 2025, April 2026):
  not checked whether their traces were right, and the search does not
  recover them. Columbia's kept faces all sit under 7.6 dB except two
  reviewed ones, so the test would cost nothing there, but it is not on.
- **Tried and left off** (`path_uniform_cut`): cutting a non-uniform path
  back to its longest uniform stretch. At Chenega the longer stretch was the
  melange one three times out of five.
- `pf_check.py OUT.jpg month...|all i j` draws raw / traced pairs at full
  resolution (magenta = neighbour-guided); the half-size contact sheets hid
  the rim against the water edge.

Next, in order: (1) predict the ice map on all non-land ground, which
removes the seam strip that causes most of the above; (2) Chenega seeds that
fail the uniform test should stop being seeds (they label the melange lobe
as ice) and the model retrained; (3) the uniform test as a cost in the path
itself, not only a test after it.
