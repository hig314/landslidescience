# Trace rasters

Editor-uploaded GeoTIFF overlays to trace over.

*Part of the per-feature reference split out of [CLAUDE.md](../CLAUDE.md) on 2026-11-14 (text moved verbatim). "Above"/"below" references to other sections may now point into a sibling file — the index is in CLAUDE.md.*

## Trace rasters — editor-uploaded GeoTIFF overlays

Editors upload a georeferenced image from the map (Reference maps tab → **Traced imagery (uploads)**), it renders as an overlay under the landslide layers, and they trace geometry over it with the existing ✏ draw tool — no GIS round-trip. The upload row doubles as the provenance record (image, capture date = date-bracketing evidence, source note, uploader, optional link to the landslide it produced — set via "⚲ link" while that landslide's info panel is open). (The design plan this was built from is gone; the shipped behaviour below is the record.)

- **Pipeline** (`inventory/raster_tiles.py`): validate (must carry CRS + real geotransform; instant 400 otherwise) → `WarpedVRT` to EPSG:3857 snapped to the max-zoom tile grid covering the **min-zoom tile range** (tile grids nest, so every tile at every zoom is an exact pixel-aligned window — WarpedVRT forbids boundless reads, and a partial window + `out_shape` silently stretches pixels) → **render mode** (`TraceRaster.render`, 2026-09-07): `auto` = false colour NIR–R–G whenever a 4th band exists, natural RGB for 3 bands, grey otherwise (Hig's call: false colour is the default for landslide/glacier scenes — bright ice, dark rubble, red vegetation; revisit if a case argues otherwise). Band roles come from the file's ColorInterp (PlanetScope is B,G,R,NIR), NIR = the last non-alpha band. Non-8-bit or false-colour output is **contrast-limited histogram-equalised** per band from a decimated sample (1024 bins between the 0.5/99.5 % tails, each bin capped at 4× its fair share with the excess spread evenly — `_equalise_edges`). Plain equalisation was tried first and failed on a scene that was mostly dark sea: the sea's noise took nearly all 256 levels and the island crushed to white. The cap keeps glacier and rubble contrast whatever surrounds them, and a **gamma 0.8** lift on the output ramp (`DEFAULT_GAMMA`) brightens shadows a little — chosen by Hig on the Jan Mayen scenes; a water-masked stretch sample (`--water-mask`) exists but is off, it shifted colour balance without helping the dark end. Plain 8-bit RGB passes through untouched → **Pre-bake locally instead (preferred, 2026-09-07):** `tools/imagery/bake_trace.py scene.tif --render nrg` runs the identical bake on the Mac (Django stubbed) into WebP **q95** tiles (q80 visibly smoothed the native grain — lossy WebP also halves colour resolution, which in false colour is the signal; q95 keeps it at ~1/7 the lossless size) with **cubic** resampling, packed as ONE PMTiles archive per mode, `<stem>.<mode>.pmtiles`, written next to the source with a JSON sidecar. A 400 MB Planet scene: 245 MB of PNG on the droplet vs 46 MB WebP, 40 s here vs minutes of droplet CPU; a mostly-sea scene is ~2 MB. `--max-zoom N` downsamples (Planet at native 3 m is soft; z13 halves the resolution and quarters the size — not the default). The upload form accepts the `.pmtiles` (the mode comes from the name, bounds/zooms/tile count from the archive's 127-byte header via `read_pmtiles_header`, no sidecar needed), registers it **ready** with no bake, and the map reads it as a `pmtiles://` source through the editor-gated ranged route `tiles/trace/<id>/<mode>.pmtiles` (`_tiles_for` in `_row_json` tells the client which kind it is). Another mode = bake locally + upload that file; the row's rebuild refuses with a message pointing at the tool. Planet imagery is licensed → these stay on the droplet behind the editor gate, never in the public R2 bucket. Server-side: **one pyramid per mode** under `data/trace_tiles/<id>/<mode>/` with `.started`/`.complete` markers, so switching modes reuses a finished bake instantly (the selector re-bakes on change; tile URLs carry `?v=<bake mtime>` because tiles are served immutable) → 256 px RGBA PNGs via GDAL's PNG driver (alpha from the warp mask / `add_alpha`; fully-transparent tiles skipped; `.aux.xml` sidecars removed). Zoom range from native GSD +1 headroom, clamped by a ~6000-tile budget. Storage: originals `data/media/trace_rasters/originals/` (kept verbatim → always re-bakeable), tiles `data/trace_tiles/<id>/` — both volume-mounted, gitignored, survive deploys.
- **Bakes run in a background thread** (`trace_views._spawn_bake`) because gunicorn runs 2 workers (timeout raised to 600 s on 2026-09-07 after a 67 MB upload over a slow uplink was killed at the 30 s default — the upload itself, not the bake); the row always ends in a terminal `status` (`ready`/`error` + message) and the map polls `status/` every 2.5 s. A container restart mid-bake leaves `processing` — rows whose bake started more than 30 min ago (`.started` marker; upload time as fallback) surface as **stalled** with a ⟳ re-bake button; `python manage.py rebuild_trace_rasters --stalled|--id N|--all` is the CLI equivalent (synchronous, idempotent). **A deploy is the usual cause**, so the deploy command runs `manage.py deploy_ready` before recreating the container: it exits 1 while a row is `processing` with a sign of life in the last 30 min (2026-11-14, after a deploy killed a bake nine minutes in).
- **Only the finest zoom is read from the source; each coarser zoom is the alpha-weighted 2×2 average of its four child tiles** (`raster_tiles._bake`, 2026-11-14). Before that every zoom was a decimated read of the warped grid, so a coarse tile warped most of the image at full resolution: a 23,434 × 6,605 px Maxar JPEG GeoTIFF with no overviews took nine minutes for its first tile on the droplet, and about two minutes for all 3,308 on dev with the new loop. Coarse tiles are also smoother (an average, not a nearest pick). The equalise sample for non-8-bit imagery is still one decimated read of the whole image.
- **Model `TraceRaster`** (SQLite, normal Django migration `0003` — auto-applies via entrypoint; **no PostGIS change anywhere**). `landslide_id` is an FK-in-spirit like `LandslideEditMeta`.
- **Editor-only end to end**: all `api/trace_rasters/*` endpoints are `inventory_editor_required`; tiles (`/inventory/tiles/trace/<id>/z/x/y.png`, all-integer params — no traversal) check `is_inventory_editor` and return 403 (not a login redirect — they're image fetches), with `Cache-Control: private, immutable`. The map.js registry fetch is gated on `_isInventoryEditor`, so public maps and snapshots never reference any of it.
- **Layer stack position**: the very **bottom of the data stack** — below pending magenta too (`beforeId` candidate chain in `_traceAddLayer`; pending is the lowest data layer, and a freshly-traced-then-committed record must draw on top of the image it was traced from), then susc/faults/landslide layers above (`_traceReplayLayers()` in `initDataLayers`, re-added on basemap switch). **Deliberately NOT mirrored to the swipe pane** — an intentional exception to the pane-parity rule: the overlay is *imagery*, so keeping it main-pane-only makes the wiper a before/after comparator (uploaded historical image left, any basemap right) while landslide data stays continuous across the divider. Each row has an opacity slider (dim against the basemap while tracing), ⌖ zoom-to, and × delete (removes tiles + original + row).
- **UI scaling**: the uploads list is **collapsed by default** behind a summary line ("N uploads · M on map · processing…"); the ＋ Upload control stays visible regardless. Uploading auto-opens the list to show bake progress. A landslide whose info panel is open shows its **linked trace imagery as "Traced from" cards** (tile-derived thumbnail via `_traceThumbUrl` + title + image date); clicking a card enables the overlay and zooms to it — so returning to a record resurfaces its source imagery without hunting the list.
- **rasterio dependency** (+numpy; requirements.txt) is pyogrio's raster twin — GDAL in the wheel — and is imported **only inside `raster_tiles.py` functions**, never at module import: the site runs fine without it, and a broken wheel breaks only new uploads. The Dockerfile installs `libexpat1` (runtime lib rasterio's bundled GDAL links against; python:slim lacks it).
- **The tracing itself is the existing draw flow** — nothing changed there: trace → name+role → staged → Commit (same-name attach, 5 km hard-block, etc.) → review.

## Landsat fetch and "Bracket in time" (built and deployed 2026-12-26)

Two things added beside the Sentinel-2 fetch, both for dating an event from
imagery older than 2015.

**Landsat windows (`inventory/landsat.py`).** Planetary Computer serves
Landsat Collection 2 as tiled GeoTIFFs, read by range request with a free
token that needs no account (the USGS bucket on AWS is requester-pays).
`landsat-c2-l2` is TM / ETM+ / OLI at 30 m from 1982; `landsat-c2-l1` is MSS
at 60 m from 1972. A row is a public `TraceRaster` like a Sentinel-2 one, with
the linkage in `source_ref` (`kind` starts with `landsat`, plus `bands` and
`composite`); `sentinel.build()` sends such a row to `landsat.fetch_window`.
The default composite is **SWIR / NIR / red**, written as a three-band file
and baked as `rgb`: ice and snow absorb at 1.6 um and come out cyan, rock
debris stays brown. MSS has no SWIR and is written red, green, NIR, NIR for
the baker's positional `nrg`. Asset URLs always come from a server-side
lookup by scene id (`landsat.item`), and `landsat.sign` refuses anything that
is not a Planetary Computer blob URL.

**Bracket in time (`inventory/bracket.py`, `bracket.js`).** Opened from
*Traced imagery* (the line under the Sentinel-2 fetch; same zoom rule). A
floating panel with three chips: latest scene judged "not there", the
candidate, earliest judged "it's there". The editor answers *Not there yet* /
*It's there* / *Can't tell* and the open interval halves; when no scene is
left between the two, that is the provisional pair, with *Add both to map*
and a copyable line naming the two scene ids.

- **Answers are on a five-step scale** (Hig, 2026-12-26): definitely not
  there, probably not, can't tell, probably there, definitely there.
  Definite answers fix the firm pair. Between those, the "probably" answers
  are fitted with one step (not there before, there after) that breaks as few
  of them as possible, and where several steps tie the likely pair spans all
  of them (`bounds()` in `bracket.js`). The search narrows the likely pair;
  the result line and the copyable record give both.
- **Three renderings of a chip** (`m=` on the chip route; *Colour / Bright /
  Shadow* in the panel's toolbar; all are local stretches, fitted to what is
  in view). *Shadow* (`_render_dark`, added 2026-12-26) is false colour equalised over the darkest
  35 % of the view, so cast shadow is spread over the whole scale and lit
  snow clips to white. Once the editor has switched rendering, all three of
  the middle image are fetched ahead. *False colour* is a
  per-band percentile stretch over everything in view, so snow and ice sit in
  the top few levels. *Ice detail* (`_render_ice`) is grey, with the scale
  equalised over the bright half of the picture only, in whichever of NIR and
  red saturates less there, after doubling the fine detail: it is the one to
  use for relief or shadow in near-white. A linear stretch was tried first
  and the brightest snowfield set the top, leaving the glacier dark.
- **Chips fill the panel** (three across, square, growing as it is resized;
  default view 3 km, 1.5 to 12 km selectable). *« clear* / *clear »* jump to
  the nearest clear unjudged scene either side of the one showing, anywhere
  in the record, for choosing a first image; *‹ ›* step one scene.
- **Getting the dates into a record.** The panel shows the pair as one
  string, `1982-08-27 to 1983-07-15`, with a Copy button (and the definite
  pair beside it when "probably" answers make the likely pair tighter).
  Pasted into either date field of the edit or review form it fills both
  (`autosave.js`: any pasted text holding two or more dates, first and last
  taken, saved in the order the per-field bracket check allows). Each chip's
  date is on its own line. A layer added from the panel carries "event
  bracketed A to B" in its source note, so the pair survives the panel.
- **Refining a record's own bracket.** For an editor, a landslide whose info
  panel shows two different dates gets a *refine this bracketing* link beside
  them (`map.js` writes it, `trace_rasters.js` catches the click). The panel
  opens at the record's centroid with its two dates and **All year**, the
  scenes of those two dates already in the side cards as the definite before
  and after (a date with no Landsat or Sentinel-2 scene, because it came from
  other imagery, leaves that side open and says so), and the
  automatic pass reads every scene in the interval instead of a sample (any
  search of 160 scenes or fewer does). *Save these dates to #id* writes the
  likely pair back through the edit form's per-field endpoint, start first,
  and is enabled only once the pair is tighter than the record's. With a
  mostly-winter set the reference is a winter one, so the summer scenes at
  the ends score lower than they would in a whole-record search.
- **Reviewing, reassigning and toggling** (Hig, 2026-12-26). Any judged scene
  can be shown again in the middle card (*Review* on the two side cards, or
  the row of date pills: the definite and likely bounds, every "probably"
  between the definite pair, and the candidate). The scale under it shows the
  scene's answer and changes it; *Clear answer* withdraws it. *⇄ Toggle with
  <date>* swaps the middle image in place with the scene shown before it,
  drawn in the same frame, because a change that is hard to find glancing
  between cards shows when the picture flips. When nothing is left to ask,
  the middle card becomes the before / after of the likely pair with that
  toggle. Not done: the per-scene shift the survey measures is not applied
  to chips, so two early (Tier 2) scenes can jump a pixel or three on a flip.
- **Sentinel-1 radar** (`inventory/sentinel1.py`, added 2026-12-26). In the
  same scene list from October 2014 (650 scenes over the test site): no
  cloud, usable in the dark and through dry snow. Planetary Computer's
  `sentinel-1-rtc`, the collection `tools/glaciers/s1_build` reads. Drawn in
  **fixed** colours, RGB = VV [-20, 0], VH [-25, -5], VV − VH [1, 15] dB
  after a 3 × 3 mean in power: the ranges of Hig's timelapses, and the same
  on every date so a toggle does not shift colour (Bright and Shadow are
  still fitted to the view). A radar scene ranks as clear with a small
  penalty, so a clear optical scene of about the same date is asked first;
  the season filter does not apply to it; the clarity survey skips it.
  *VV* and *VH* in the rendering buttons show one polarisation alone in
  grey at its fixed range (radar scenes only; optical ones stay in colour):
  a slide can show in one and not the other, and the composite mixes them.
  Each scene shows its orbit ("desc 131"): scenes of different orbits have
  different layover and shadow and should not be compared, which the panel
  states but does not enforce. *Optical + radar / Optical only / Radar only*
  in the toolbar. Added to the map it is an 8-bit RGB the baker passes
  through, so the layer matches the chip.
- **View width**: *− Zoom out* / *+ Zoom in* step the ground width by two
  (1.5 to 24 km) for every image until changed again; the select beside
  them shows and sets the same thing.
- **Add to map on the middle card** is always there, for whatever scene is
  showing, judged or not: the best image to trace from is often not one of
  the bracketing pair.
- **Timeline** (bottom of the panel, drawn as one SVG by `drawTimeline`).
  A row per decade with **at most one dot a month** (thin ticks for every
  scene were tried first and the colours could not be read): the dot takes
  the strongest answer among that month's scenes (definite over probable
  over can't tell over unjudged-clear over unjudged), split in two when the
  month holds both a "not there" and a "there". Clicking a year label opens
  that year into a row of its own with a dot for every scene, stacked where
  they crowd; the years of a bracket two years long or less open by
  themselves, and so does the year of the scene in the middle (a month dot
  shows only its strongest answer, so judging a second scene of one month
  changed nothing on the decade row and the timeline seemed dead). An
  answered month that still has unjudged scenes carries a small open pip.
  The dots are small, so a press snaps to the nearest dot within about 18 px
  and a ring follows the pointer. Colours: definitely not, probably not, probably, definitely,
  can't tell as a very pale grey circle, and unjudged as an open circle
  with a hairline outline (larger, heavier line when the scene scored
  clear). The pale band is the range
  the search was given; the green band is the bracket so far and the dashed
  outline the definite one. A filled pointer marks the image showing in the
  middle and an open one its toggle partner, which the middle card repeats
  as two date buttons (● showing, ○ the other). A click on a mark shows that
  scene (an unjudged one becomes the candidate); a drag from one mark to
  another makes those two the toggle pair. Hit-testing is against the list
  of what was drawn (`tlItems`), nearest dot centre.
- **The season is a filter and can change mid-search.** Only scenes in the
  chosen months are offered. Changing the select keeps every answer. When
  the season's scenes run out, *Continue with all-year scenes (n)* switches
  to All year; the candidates are then the unjudged scenes between the
  definite pair (the likely pair first, then the rest of the definite one).
- **The range given is where to start, not a limit** (Hig, 2026-12-26). The
  scene list is always the whole record, 1972 to now. A **year estimate**
  fills the range: a year either side for a recent event, wider the older it
  is (`yearRange`: half-width `max(1, round(1 + age / 8))` years, so 2 at 8
  years back, 4 at 24, 6 at 40). While one side is still open the candidate
  is aimed at that end of the range; once the answers reach it ("not there"
  at the late end, or "there" at the early end) the aim moves a year past
  the last answer, then twice as far each time, to the end of the record. A
  worse scene costs years in that choice (fair 3, unscored 5, poor 10), so a
  clear scene a few years off is asked before an unclear one at the target.
  The survey reads the range first when it holds 160 scenes or fewer, then
  the sample of every year, and its scores reach the panel in stages.
- **Which scene is offered** once both sides have an answer: the scene
  minimising distance from the middle of the interval plus a small penalty
  for scene cloud cover. In-season scenes first (default Jun 15 to Oct 5),
  then any with the sun above 12 degrees, then the rest.
- **An automatic pass runs first** (`inventory/bracket_survey.py`, added the
  same day at Hig's request: easy sorting by the tool, clear images first,
  confusing ones last). It reads red and NIR for the four lowest-cloud
  in-season scenes of each year (then four more for years left without a
  clear one), builds a cloud-free reference as the per-pixel median, and
  scores each scene's **clarity** as its correlation with that reference
  after a high-pass. Clarity is reliable: 0.6 and up kept 88 of 581 summer
  scenes at the test site, all worth judging. The panel then offers clear
  scenes (0.6+) before fair (0.4+), before unscored, before poor, and each
  time the interval narrows it has the scenes inside it scored too. About
  5.5 minutes for 224 scenes at six reads at once (now ten); the editor can
  judge meanwhile. Status in `data/bracket_chips/survey_<key>/status.json`,
  reused for a week.
- **The tool does not decide "there" or "not there".** Two detectors were
  tried on the test site and neither is trustworthy. Unsupervised (darkening
  on bright ground between the scenes before and after each gap) put the
  true gap first in one configuration and third in two others, and scores
  about as high over years with no event. Supervised (match each scene to
  the editor's yes and no examples) fitted the step in the wrong place four
  times in five. So the top three unsupervised gaps are shown as "weak
  hints" the editor may click to look at, and nothing acts on them. The
  numbers are in the module docstring.
- **Cloud cover rejects nothing.** Landsat's cloud flag calls clean glacier
  ice cloud: over the test site (62.7018, -152.2500) it passed 36 of 456
  summer scenes and several of those were overcast. A SWIR-brightness screen
  was only somewhat better. The eye decides; *Can't tell* sets a scene aside.
- **Chips are made in a background thread**, never in the request: each is
  2 to 13 s of remote reads and production has two single-threaded workers.
  `api/bracket/chip/` answers 202 until the PNG is cached under
  `data/bracket_chips/` (pruned to the newest 1,500 files); a `.job` marker
  file keeps the two workers from both starting it. The panel requests the
  chip for each possible next answer while the editor is looking.
- **Moving debris.** A click on a chip records "the debris was here on this
  date". Chips for earlier dates are then centred halfway between the
  starting point and the mark for the next later date, widened if needed, so
  the stretch the debris must lie on stays in view. Deliberately simple.
- **State** (point, dates, answers, marks) is kept in `localStorage`
  (`ls_bracket_v1`); *Resume last* re-runs the scene search and re-applies it.
- **Known gaps in the record for Alaska**: almost no Landsat in 1988-91 and
  1996-98, Landsat 7 striped from mid-2003, MSS scenes are Tier 2 (a pixel or
  more of misregistration). Snow hides a fall or winter deposit until
  melt-out, so the last clear "not there" is often the previous summer.
- **Tested**: endpoints through Django's test client in dev; the search
  logic by a node run of `bracket.js` against the real scene list with a
  made-up event date (it reached the tightest clear pair in about 20
  answers). The panel itself in a browser: by Hig.

### Planet as a further source (notes only, 2026-12-28; not started)

Hig has Planet access through the US federal civilian route (NASA's
Commercial SmallSat Data Acquisition programme, CSDA) and asked whether
Planet's imagery can be searched by program. It can; nothing is built.

- **What it would add**: RapidEye (5 m, 2009 to 2020) for the years where
  the optical record is Landsat alone, and PlanetScope (3 m, about 2016 on,
  near-daily), far denser than Sentinel-2.
- **Planet's interfaces** (docs.planet.com/develop/apis/, read 2026-12-28):
  the Data API searches scenes by geometry, date and filters (it also has a
  STAC form, like the two searches above); the tile service serves any one
  scene as XYZ tiles by scene id, which is what a chip would be cut from
  without ordering the scene; Orders and Subscriptions deliver full scenes
  and are what a download quota counts. All take an account API key.
- **CSDA terms, from older NASA pages, to be checked against Hig's own
  agreement**: PlanetScope and RapidEye only (no SkySat), scientific
  non-commercial use, new imagery held back 30 days, and one page gives a
  first quota of 5 million km2 a user.
- **Not established**: whether a CSDA account's key may call the Data API
  and the tile service, and whether tile previews count against quota. Ask
  CSDA or Planet support before any building.
- **Constraints if built**: Planet imagery is licensed, so its chips and any
  layer made from one are editor-only, never public as the Landsat and
  Sentinel ones are (uploaded Planet scenes are already handled that way);
  the key goes in each environment's `.env`, added by Hig, and is used
  server-side only (a tile URL carries the key, so the browser must never be
  given one: the server fetches and cuts the chip). It would be a fourth
  source beside `landsat.py` and `sentinel1.py`, with its own row in the
  panel's source menu.
