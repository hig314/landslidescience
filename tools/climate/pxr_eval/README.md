# PXR-2 against GPEX: 10-day extreme precipitation (evaluation, 2027-01-01)

Exploratory. No landslide data was used. Scripts: `tools/climate/pxr_eval.py` (`levels`, `compare`), `pxr_ak_layers.py`.
Numbers: `compare.json`. Figures are in this folder.

## The two products

| | GPEX | PXR-2 |
|---|---|---|
| Reference | Gründemann et al. 2023 | Courty et al. 2019 (doi 10.5281/zenodo.2651343, ODbL) |
| Rainfall record | MSWEP V2.2, 1979–2017 (gauges, satellites, reanalysis) | ERA5 reanalysis, 1979–2018 |
| Grid | 0.1°, land only, 58°S–90°N | 0.25° (31 km), whole globe, sea included |
| Fit | GEV, shape fitted cell by cell | GEV, shape fixed at 0.114 (heavy tail) everywhere |
| 10-day duration | yes (240 h) | yes (240 h) |

PXR's fixed shape means its 500-year level is about twice its 10-year level everywhere (1.74–2.50); GPEX's pooled tail gives 1.38–2.47 with a median of 1.66.

## Overall agreement (GPEX averaged onto PXR's cells, 233,769 cells)

- 10-year level: median ratio GPEX ÷ PXR 1.03, 5th–95th percentile 0.68–1.86, correlation of logs 0.81.
- 5.5% of cells differ by more than a factor of two: GPEX higher in 4.2%, PXR higher in 1.3%.
- Best agreement anywhere is 40–60°N (ratio 0.94–0.98, spread 0.19–0.23). See `ratio_by_latitude.png`, `ratio_map.png`, `scatter_10yr.png`.

## Where they disagree strongly, and why

| Region | GPEX ÷ PXR | Which one is off | Evidence |
|---|---|---|---|
| Greenland ice sheet | 2 (median) to 12 | GPEX far too high | GPEX gives a 10-year *daily* total of 101 mm in the dry interior (72°N 40°W) and 258 mm in 10 days; the interior receives a few hundred mm in a year. PXR: 14 mm and 38 mm. `greenland_two.png` |
| Western Alaska, Seward Peninsula | 2.3–2.7 | GPEX too high | GPEX 10-year daily total on the Yukon delta is 136 mm (PXR 33). Against NOAA Atlas 14, GPEX is 1.83× west of 156°W; PXR is 0.94×. `alaska_three.png` |
| Arctic Russia (Taymyr, Chukotka), 70–80°N generally | 1.4–1.7 | probably GPEX | same pattern as Alaska; no gauge atlas to check against. North of 70°N, 27–30% of cells have GPEX more than twice PXR |
| Karakoram–Kunlun, northern Tibet, Altiplano, dry western Andes | 0.35–0.45 | PXR too high | PXR's 10-day 10-year level is 0.9–1.4 times the whole year's precipitation (WorldClim) there; GPEX's is about half. ERA5 is known to be too wet on high dry plateaus |
| Humid tropics (Congo, Amazon) | 1.2–1.5 | PXR too low | ERA5 daily extremes are half of GPEX's (Congo: 56 against 106 mm); a coarse model under-represents convective storms |
| Patagonian icefield | 0.58 | unclear | PXR 383 mm, GPEX 222 mm; the icefield is known to be far wetter than WorldClim shows, so PXR may be nearer |
| Sahara and Arabia patches | both ways | neither reliable | a handful of events in 40 years |

What goes with the ratio, over all cells: being poleward of 60° is the strongest single correlate (r 0.34); annual precipitation, relief, height and distance from the coast each explain little (all six together explain 22% of the variance).

## Against NOAA Atlas 14 (gauges; United States only), at 0.1°

Median ratio to Atlas / spread of the log ratio / correlation of logs:

| Region | Level | GPEX | PXR-2 |
|---|---|---|---|
| Alaska | 10 yr | 1.44 / 0.40 / 0.72 | 0.92 / 0.22 / 0.93 |
| Alaska | 500 yr | 1.31 / 0.54 / 0.54 | 0.90 / 0.26 / 0.87 |
| Southwest | 10 yr | 0.85 / 0.18 / 0.95 | 0.91 / 0.22 / 0.91 |
| Southwest | 500 yr | 0.83 / 0.22 / 0.93 | 1.03 / 0.26 / 0.88 |
| Northern Rockies | 10 yr | 0.85 / 0.18 / 0.86 | 0.94 / 0.16 / 0.83 |
| Northern Rockies | 500 yr | 0.79 / 0.21 / 0.81 | 1.03 / 0.19 / 0.77 |
| Hawaii | 10 yr | 1.39 / 0.44 / 0.59 | 0.59 / 0.63 / 0.11 |
| Puerto Rico | 10 yr | 0.86 / 0.11 / 0.82 | 0.59 / 0.12 / 0.60 |

Within Alaska, 10 yr (GPEX ÷ Atlas, PXR ÷ Atlas): 54–58°N 1.16, 0.75 · 58–60°N 1.17, 0.88 · 60–62°N 1.62, 0.93 · 62–65°N 1.39, 0.93 · 65–68°N 1.45, 0.92 · 68–72°N 1.58, 0.97 · west of 156°W 1.83, 0.94 · southeast panhandle 0.88, 0.75.

Reading: in Alaska PXR is much the closer to Atlas 14 in level, pattern and scatter, except the southeast panhandle where it is 25% low. In the two mainland regions the two are comparable. On small tropical islands PXR fails (31 km cannot see them).
Caveat: Atlas 14 in Alaska rests on sparse gauges and a PRISM pattern, so it is not the truth either; but the impossible daily totals above do not depend on Atlas.

## A likely cause

MSWEP uses satellite rainfall only between 60°S and 60°N; poleward of that it rests on reanalysis and gauges with large corrections for gauge undercatch of snow. The GPEX ÷ PXR ratio steps up just there (50–60°N 0.98, 60–70°N 1.13, 70–80°N 1.39). This is an inference from the pattern, not something the GPEX paper states.

## PXR as the thing to scale by when filling empty GPEX land

Held-out coastal GPEX cells, predicted from cells beyond a distance (spread of the log error):

| Nearest cells allowed | scaled by WorldClim annual precipitation | scaled by PXR, fitted | PXR × local GPEX/PXR ratio | both |
|---|---|---|---|---|
| beyond 60 km | 0.13 | 0.20 | 0.24 | 0.14 |
| beyond 150 km | 0.18 | 0.27 | 0.34 | 0.18 |
| beyond 300 km | 0.22 | 0.32 | 0.42 | 0.22 |
| beyond 600 km | 0.28 | 0.38 | 0.48 | 0.27 |
| beyond 1,200 km | 0.33 | 0.41 | 0.46 | 0.31 |

Annual precipitation predicts GPEX better than PXR does, and adding PXR to it gains nothing. Part of that is circular: MSWEP is itself adjusted toward a WorldClim-like climatology. The fill rule stays as it is.

## Antarctica

PXR covers it. On Antarctic land its 10-day 10-year level has a median of 14 mm (5th–95th percentile 4–102 mm); on the Peninsula (1,896 cells) a median of 105 mm, 95th percentile 238 mm, maximum 391 mm on the windward side (`antarctic_peninsula_pxr.png`).
There is no GPEX to rescale it to. Where the two overlap in the nearest comparable settings the ratio GPEX ÷ PXR is: Patagonia south of 48°S 0.74, South Georgia and the Falklands 1.09, Iceland 0.92, the Norwegian coast 1.06, Novaya Zemlya 0.98. So PXR could be used there as it stands, with an uncertainty of about ±30% from the choice of product, plus what 31 km does to a mountain range 50–100 km wide (it smears the windward maximum over the sea to the west).

## Open choices (for Hig)

1. Which product poleward of about 60°: GPEX as now, PXR, or a blend across 55–62°N where the two agree to 2%.
2. Whether to take PXR for Antarctica (as a flagged fourth class in the level file).
3. Dry high plateaus: PXR should not be used there.

In dev, Alaska: overlays `cl-pxr-10d-t10`, `cl-pxr-10d-t500` and axes `pxr_t10`, `pxr_t500` sit beside the GPEX ones.

## Two local discrepancies Hig pointed at (2027-01-01 afternoon)

**Eastern Africa: PXR hotspots are single ERA5 grid nodes.** The 22 highest PXR 500-year nodes in 26-44 E, 14 S-16 N are 4 to 9 times the
median of the nodes round them, at 1,300-2,700 m. At the worst (1.25 N 35.5 E) the PXR 10-year 10-day level is 1,843 mm where WorldClim's
mean annual total is 1,148 mm (GPEX there: 177 mm). Scale/location is ordinary (0.19), so it is the node's whole series that is high, not
one outlier year. Nodes over twice their 50 km ring: 457 worldwide (0.13 % of land), 168 of them in this box (2.2 % of its nodes), then
the Andes 91, High Asia 62, SE Asia/New Guinea 41; none in Europe, 2 in North America north of 33 N; 261 of 457 lie at 1,500-3,000 m and
285 within 15 degrees of the equator. Reading: ERA5's convection locking onto steep tropical terrain at single grid points (its documented
"rain bomb" problem; from memory, not re-read). GPEX does not show them.

**Hindu Kush (35.6 N 70.1 E): GPEX is the high one.** GPEX 10-year 10-day 641 mm (500-year pooled about 1,100), PXR 80-130 mm. GPEX's own
annual maxima at the cell: wettest day of the year, median 225 mm, never under 103 mm in 38 years; wettest ten days, median 426 mm; WorldClim
mean annual about 1,000 mm. So a fifth of the year's total falls in one day every year, and the 10-day maximum is under twice the 1-day one.
Kabul basin 100 km away: 31 mm and 49 mm. The GPEX 10-year field here is close to 0.6 x WorldClim's annual map cell for cell. Reading
(inference; MSWEP's correction factors were not inspected): MSWEP scales its daily amounts up to meet a high mountain climatology, which
multiplies the few wet days instead of adding wet days. PXR is probably low here (28 km ERA5 smooths the range) but not by a factor of five.
