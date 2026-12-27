# Pre-failure topography (exploratory)

Roughs out the ground surface before a large landslide from today's
ArcticDEM and the record's source and deposit polygons. Started 2026-12-01.
Nothing here is wired into the site; outputs go to `data/prefailure/<slug>/`
(not in git).

```bash
/opt/anaconda3/bin/python tools/terrain/prefailure/fetch_site.py <slug> [...]
/opt/anaconda3/bin/python tools/terrain/prefailure/reconstruct.py <slug> [...]
```

`fetch_site.py` reads the polygons from the public site API (public records
only) and a 10 m ArcticDEM window (orthometric, EPSG:3338) reaching 5 km past
them from PGC's ImageServer. `reconstruct.py` writes one surface and one
difference a step, plus `thickness.tif`, `stats.json` and `figure.png`:

| Step | Surface | Difference from the step before |
|---|---|---|
| 1. The ground now | `dem.tif` | |
| 2. Canyons refilled (just after the failure) | `top.tif` | `refill.tif` |
| 3. Before the failure | `pre.tif` | `failure.tif` (rock lost +, deposit thickness −) |

`diff.tif` is steps 2 and 3 together (pre-failure minus now). The figure's
top row is steps 1 and 2 and the refill; below it one column a scenario, the
pre-failure surface over its difference (since 2026-12-06). The section runs
through the source's centroid along the mean downhill direction of the whole
source (since 2026-12-26; a site's `profile` overrides it).
About 10 s a site; Spring Point takes a few minutes.

Those are working names. The results to hand on are copied to
`data/prefailure/<slug>/results/`, rewritten on every run, each file prefixed
with the slug:

| File | What it is |
|---|---|
| `_figure.png` | the figure |
| `_scenarios.json` | the scenarios and their volumes |
| `_modern_surface_elevation_m.tif` | the ground now, as used: ArcticDEM with empty cells filled and seabed in place of the sea surface |
| `_<scenario>_prefailure_surface_elevation_m.tif` | the ground before the failure |
| `_<scenario>_failed_rock_thickness_m.tif` | thickness of the rock that failed: zero outside the scar and the draped ground below it; sums to the scenario's volume |
| `_<scenario>_deposit_thickness_m.tif` | deposit thickness, same volume |
| `_source_polygon.geojson`, `_deposit_polygon.geojson` | the polygons as drawn (EPSG:4326) |

`<scenario>` is `source_led`, `balanced` or `deposit_led`. The working files
(`pre.tif`, `failure.tif`, `thickness.tif`, `diff.tif`) are the source-led one.

## State (2026-12-26): restart here

**Committed and pushed 2026-12-26 (ad852cf); nothing here is on the site.**
Five sites are run on one version of the code with the defaults
(`puddingstone-hill`, `bull-river`, `big-river-b`, `tana`,
`spring-point`, each `-holocene`). The results are rough ground truth for
a colleague's runout model of large, highly mobile landslides (Hig,
2026-12-26). Hig looked at the figures that day and called the result
workable. **Nothing is owed**; the next move is his, or his colleague's
after using the data.

Handed on: `data/prefailure/prefailure_surfaces_2026-12-26.zip` (not in
git), for Hig to send. One folder a site with the modern surface, and for
each scenario the pre-failure surface and failed-rock thickness, plus the
figure, `scenarios.json` and a `README.txt`. Deposit thickness and the
polygons were left out (not asked for). A rerun changes `results/` but not
the zip: rebuild it if the surfaces change after it has been sent, and say
so.

Hig's answers, 2026-12-26, to the questions of 2026-12-07: the refill looked
reasonable except that at Bull River it ran out past the canyon rim (canyons
cut in at the angle of repose); the found scar at Bull River is reasonable;
the unconfirmed choices (draped lower scar as source loss, quantile limits
0.05 and 0.95, the 5 m scar tolerance, "balanced" as the midpoint, polygons
and deposit thickness in `results/`) are accepted; the steps should be
smoothed out.

What changed that day:

- **The refill is cut back to the canyon** (Method, "Deposit top";
  `canyon_wall_deg`).
- **The seams are smooth** (Method, "Seams"; `seam_taper_m`,
  `seam_blend_m`): no step where source meets deposit, at the draped
  zone's edge, or along the deposit's outer edge.
- **The figure's section** runs through the source centroid down the
  source's mean slope. At Spring Point that is along the scar's long axis,
  not across it; a `profile` in a site file would override it.
- **`results/` gained the modern surface** as used (seabed in, empty cells
  filled).

Volumes, Mm³ (from each site's `results/<slug>_scenarios.json`; the run of
2026-12-06 is kept in `data/prefailure/_before_2026-12-26/`):

| Site | Refill, before → now | Source led | Balanced | Deposit led | Deposit alone asks for |
|---|---|---|---|---|---|
| Bull River | 14.3 → 3.5 | 47 | 52 | 57 (at the limit) | 167 |
| Tana | 7.6 → 3.8 | 222 | 169 | 119 (quantile 0.54) | 121 |
| Big River B | 0 → 0 | 16 | 18 | 19 (at the limit) | 55 |
| Puddingstone | 115 → 58 | 181 | 217 | 253 (at the limit) | 569 |
| Spring Point | 83 → 23 | 699 | 659 | 621 (quantile 0.72) | 622 |

Scenario volumes moved by 2 % or less. Spring Point now has three scenarios:
with less refill the deposit asks for 622, far enough from 699 to tell
apart. "At the limit" means the source convexity reached quantile 0.95 of
nearby intact slopes before the volumes met.

My choices on 2026-12-26, told to Hig and covered only by his general
"workable", not confirmed one by one:

- The deposit thins to nothing against the source over 100 m. That is what
  removes the step in the failure surface; it also says no thick debris
  lies right at the scar's lower edge unless the plate stands above it (the
  draped zone).
- Wall angle 30° for the canyon test, and a membrane rim to rim as the
  refilled surface.
- Tana's refill halved as well (7.6 to 3.8), though he had called it
  reasonable; Puddingstone still has a few small patches that are hollows,
  not canyons.

Known weak points, not yet worked on:

- "What the deposit alone asks for" is the volume above a plate tied to the
  ground around the deposit. It has no link to nearby terrain the way the
  source has, and at three of five sites it is far more than any nearby slope
  shape lets the source supply. A deposit statistic of the same kind needs a
  much wider DEM window than the 5 km pad.
- Spring Point's rise from 568 (hard rim) to about 700 is not explained, and
  its section shows a shelf near 540 m partway down the scar.
- Big River B moves a lot with the settings (7 to 16); the scar found is a
  third larger than the polygon.
- `check_volumes.py` counts the draped lower scar by the drawn deposit
  polygon and the code by the grown one, so the two differ by a few percent
  (Spring Point 82 against 89); it has not been brought up to date with the
  seam band.
- Puddingstone has field thickness (Hig); unused for now by his choice. Pins
  are the way in.

Reference only, not adopted (Hig, 2026-12-06): SLBL (Jaboyedoff and others
2019), a constant-curvature surface under a hard outline, reported accuracy
about 35 %. No open-source tool was found that ties the surface to nearby
intact slopes.

To rerun: `fetch_site.py <slug>` only for a new site or an edited polygon,
then `reconstruct.py <slug>`. Spring Point takes about two minutes; run it
in the background. `check_volumes.py <slug>` checks the source-led scenario.
`reconstruct.py` with `loose=False` gives the old hard-rim behaviour;
`canyon_wall_deg: 0`, `seam_taper_m: 0` and `seam_blend_m: 0` give the
run of 2026-12-06.

## Method

The surface is unknown inside the scar (below) and the deposit polygon (grown
50 m) and known outside. One thin-plate solve (discrete biharmonic) fills the
unknown region so it meets the surrounding ground in height and in slope.
The source drives everything downslope of it:

- **The scar.** The source polygon is a prior, not the edge (`loose`, on by
  default; Hig, 2026-12-06: the line is not precisely known). A smooth
  surface is laid over the slope around the source. It may not dip below
  today's ground; ground below it pulls it down with a weight that is zero
  inside the polygon and full at the reach (a fifth of the source's size,
  100-300 m). Ground left more than 5 m below it, joined to the polygon and
  draining into it, is scar. The drainage test is what keeps the scar from
  spreading over a ridge crest into the gullies of the far face. The scar
  found, grown 30 m, is the footprint for everything that follows; the
  volume with the polygon as a hard rim is still reported beside it.
- **Source bulge.** An upward load on the source. Its size comes from intact
  ground: lay the source's footprint on every nearby slope of similar mean
  gradient (and aspect, when at least five footprints' worth face the same
  way), and measure how far the real ground stands above the same plate, as
  a mean height. The identity `sum(ground - plate) = sum(w * Δ²ground)`, `w`
  being the plate's deflection under unit load, gives that for every
  placement in one FFT. Placements overlapping any mapped landslide or the
  sea are left out. The median is near zero at all five first sites (the
  plate alone is a fair picture of an ordinary slope); the 0.8 quantile, the
  default (Hig, 2026-12-01), is "the more convex portions".
- **Deposit top.** Canyons cut since the failure are refilled first
  (`restore_top`: a closing by a disk within the deposit, kept only in
  patches whose cut somewhere reaches 40 m). `top.tif` is that surface. The
  disk is 250 m or 15 % of the deposit's width, whichever is less: in a
  deposit that fills a narrow valley a wide disk takes the valley itself for
  a canyon (Big River B). Only the refill above the pre-failure surface
  counts as deposit. The closing alone lays fill out past the canyon's rim
  (Bull River; Hig, 2026-12-26), so it is cut back to the canyon: walls
  stand at about the angle of repose, so the canyon is the ground that,
  seen from its floor, rises at `canyon_wall_deg` (30°) or steeper. The
  floor is where the closing's fill is at least 0.6 of the deepest nearby.
  A membrane stretched across the canyon from the ground at its rim is the
  refilled surface (never above the closing), so the fill meets the rim at
  the rim's own height and adds nothing beyond it.
- **Deposit base.** The old ground under the deposit is the deposit's own
  surface, hummocks taken off and smoothed (the "envelope"), lowered by a
  thickness that is positive everywhere (`thickness.tif`). So the buried
  ground keeps the broad shape of today's surface, as under a drape. The
  thickness is greatest where the plate says the old ground lay low, never
  less than a quarter of the mean, and fades to nothing at the outer edge.
  One scale factor makes the deposit volume equal the source volume times
  the bulking factor (1.0). Relief above the envelope may hold at most half
  the volume; in a thin deposit the envelope is drawn up toward the surface.
  (Until 2026-12-02 the base was the plate itself, which left holes wherever
  it stood above the deposit.)
- **Draped lower scar.** Just below the source the plate usually stands above
  today's ground on ground mapped as deposit. Where that ground joins the
  source and lies within one source-length of it, the pre-failure surface is
  the plate, the debris keeps its thickness, and the rock lost is everything
  from the plate down to the deposit's base. It is reported apart
  (`source_volume_draped_m3`) because it grows fast with the quantile.
- **Seams.** The scar's floor is bare, so the deposit's thickness fades to
  nothing over `seam_taper_m` (100 m) where it meets the source, and
  likewise at its outer edge; the failure surface (today's ground in the
  scar, the deposit's base beyond) is then continuous. The pre-failure
  surface is laid again as a thin plate across a band `seam_blend_m`
  (150 m) either side of the source's edge and the draped zone's edge, tied
  in height and slope to what lies beyond the band, and never below the
  failure surface. The rock lost is the pre-failure surface minus the
  failure surface everywhere, so the volumes are counted on the smoothed
  surface and source still equals deposit.
- **Seabed.** Where the window holds sea, `fetch_site.py` stages NOAA's
  Southern Alaska Coastal Relief Model (24 arc-seconds) as `bathy.tif` and
  it replaces ArcticDEM's water surface. Rough, and "sea level" rather than
  the geoid.

**Scenarios.** The source alone says one volume (bulge at quantile 0.8). The
deposit alone says another (what lies above a plate tied to the ground
around it), usually very different. Each scenario matches the two at a
volume part of the way from the first to the second (`scenario_pulls`: 0
source led, 0.5 balanced, 1 deposit led) by moving the source's convexity
among the intact slopes, never past quantile 0.95 or below 0.05
(`quantile_extreme`). Where the deposit asks for more than that allows, the
scenario stops at the limit and is marked. The deposit's base is then built
as above to hold the matched volume. Scenarios within 3 % of one already
made are dropped, so there may be fewer than three.

`stats.json` gives, for each scenario and each quantile, the source volume (whole, inside the
drawn polygon, and under draped ground), the deposit's mean, maximum and
minimum thickness, and the share of the source where the plate dips below
today's ground.

## The rim

Written before the loose scar (2026-12-06), which replaced the fixed 50 m
buffer for the source; kept because the lesson stands and `loose: false`
brings it back. `source_volume_hard_rim_m3` is the volume this way. The
source volume depends more on how the rim is treated than on anything else:

- The unknown region is grown `buffer_m` (50 m) past the drawn polygons.
  Polygons sit at or just inside the scarp crest; tied to the line itself,
  the plate projects the scarp face inward and reads far too low (Spring
  Point: 174 Mm³ at 0 m, 470-530 from 30 m outward). The large sources
  settle within about 10 % between 30 and 100 m; the two small ones (Bull
  River, Big River B) keep rising, because 100 m is a large part of their
  width.
- The rim ground is used as it is (`smooth_m` 0). A blur mixes the scar
  floor into the rim. Until 2026-12-02 a 30 m blur was the default and every
  source read 15-35 % low. A blur from outside ground only is also biased
  (one-sided mean on a slope). Roughness at the rim only disturbs the fill
  locally.

`check_volumes.py` recomputes the volumes from the written rasters with
point-in-polygon membership. Checked the same day by other routes: the FFT
bulge map equals a direct plate solve at random placements to the
centimetre; the written source stands above its own rim-clamped plate by the
target bulge; the 10 m grid equals block means of the native 2 m to 0.01 m.

## Site files

Settings are `DEFAULTS` in `reconstruct.py`, then
`sites/<slug>.json` (in git: this is where what is known about a site is
recorded), then command-line flags. Any default can be overridden; unknown
keys are an error. Beyond the defaults a site file may hold:

```json
{
  "notes": "free text, ignored by the code",
  "bulking": 1.2,
  "restore_radius_m": 0,
  "pins": [
    {"lon": -148.30, "lat": 61.85, "thickness_m": 40, "note": "canyon exposure"},
    {"lon": -148.31, "lat": 61.88, "depth_m": 120},
    {"lon": -148.29, "lat": 61.86, "pre_elevation_m": 655}
  ],
  "profile": [[-148.31, 61.89], [-148.30, 61.84]]
}
```

A pin is a point where the pre-failure surface is known. In the source the
plate passes through it; under the deposit it sets the thickness there and
pulls the thickness around it (`pin_reach_m`). `thickness_m` is measured down from the restored deposit top,
`depth_m` up from today's ground in the source, `pre_elevation_m` is
absolute. A new kind of constraint goes in the same place: a key in
`DEFAULTS`, read in `run()`.

## Known weaknesses

- The mean gradient over a footprint is fixed by its rim, so it is the same
  before and after the failure; that is why it is the matching variable.
  Position on the slope (ridge crest against mid-slope) is not matched.
- A canyon that already existed and was only partly filled is not
  recognised: the pre-failure surface comes from the plate, which does not
  know a canyon was there. A pin on the old canyon floor is the fix.
- Lakes have no bed: only the sea is replaced.
- The envelope is a morphological opening, and its facets show in the
  hillshade of `pre.tif` under the deposit.
- The thickness pattern is a guess shaped by the plate; only pins make it
  more than that.
- ArcticDEM is a surface model (trees, snow), and neighbouring glaciers are
  not kept out of the sampling.
