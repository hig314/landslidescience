#!/opt/anaconda3/bin/python3
"""Slope demand for all land on Earth: state.py's method, unchanged, on Mapterhorn's planet terrain (z10-11 extract on Nunatak).

globe.py --out DIR [--workers 7]     every block; resumes from done.txt (stop it at any time)
globe.py --out DIR --at lon,lat      one block, printed          globe.py --layout     count the blocks
globe.py --check                     the reader and the whole path against the Alaska map (tables/globe_check.json)

Grids, 50 m cells in 50 km blocks with a 14 km margin, as in Alaska:
  u01..u60  UTM zones (EPSG:326zz, also south of the equator), latitude -60 to 60
  arc       EPSG:3413 north of 60 N          ant   EPSG:3031 south of 60 S, to 85 S where the terrain source ends
Neighbouring grids overlap by up to a block. On the polar grids the map scale k is not 1, so a 50 m cell is 50/k m of ground
and the method is given that size; k = (1 + sin 70 or 71) / (1 + sin |lat|) at the block's centre (1.04 at 60, 0.97 at 85).
Terrain: z11 tiles (38 m x cos lat) to 60 degrees, z10 beyond; averaged to the block's grid.
Ice: IceBoost thickness where we hold it (RGI regions 01 and 02); elsewhere ice counts as rock and the block is marked 'rock',
to be done again when a bed is to hand. Sea floor: state.py's rule (ETOPO 2022 beyond 1.5 km from shore).
Land the terrain source lacks (south of 85 S) gets no value ('nosource'), nor does land within 14 km of it.
A block is not computed ('flat') when nowhere on its ground, margin included, do 100 m cells slope more than PHI - 3 degrees.
Output: blocks/<grid>/<i>_<j>.tif, int16, only where some cell demands cohesion: demand kPa | log10 volume x 1000 |
slope deg x 100 | kappa x 1000; -32768 = sea or no value. done.txt: grid i j status land needs max ice seconds."""
import argparse, hashlib, json, math, os, sys, time, traceback
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import rasterio
from affine import Affine
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling, transform as tf
import state as ST
_alaska_grid = ST.on_grid
from state import PHI, DX, CORE, MARGIN, HERE
sys.path.insert(0, str(HERE.parent)); import bake_slope_global as BG
R = 6378137.0; WORLD = 2 * math.pi * R; TILE = 512; ND = -32768
BOXES = ((44, 36, 56, 48), (34.5, 29, 36.5, 34), (39, 10, 43.5, 16), (88, 42, 91, 43.5), (25, 28, 30.5, 31), (-118, 32, -114.5, 37.5), (136, -30, 139, -26), (-69.5, -50, -67, -48.5))   # land below sea level
def crs_of(g): return 'EPSG:3413' if g == 'arc' else 'EPSG:3031' if g == 'ant' else f'EPSG:326{int(g[1:]):02d}'
def scale(g, lat): return 1.0 if g[0] == 'u' else (1 + math.sin(math.radians(70 if g == 'arc' else 71))) / (1 + math.sin(math.radians(abs(lat))))
def lonlat(crs, x, y): lo, la = tf(crs, 'EPSG:4326', np.ravel(x), np.ravel(y)); return np.array(lo).reshape(np.shape(x)), np.array(la).reshape(np.shape(x))
def planet_dem(crs, x0, y1, n, dx, zoom=None):
    """north-up heights on any grid, and where the source had a tile. Absent tiles read 0."""
    e = np.linspace(0, n * dx, 40); xs = np.r_[x0 + e, x0 + e, np.full(40, x0), np.full(40, x0 + n * dx)]; ys = np.r_[np.full(40, y1), np.full(40, y1 - n * dx), y1 - e, y1 - e]
    lc, la = lonlat(crs, [x0 + n * dx / 2], [y1 - n * dx / 2]); lc, la = float(lc[0]), float(la[0]); merc = f'+proj=merc +lon_0={lc:.6f} +R={R} +units=m +no_defs'
    mx, my = tf(crs, merc, xs, ys); zc = zoom or (11 if abs(la) <= 60 else 10); N = 2 ** zc; res = WORLD / N; f = 1
    while res / TILE * math.cos(math.radians(min(abs(la), 85))) * f * 2 <= 25 and f < 8: f *= 2           # thin the oversampled polar tiles
    tp = TILE // f; sh = R * math.radians(lc)                                                            # local mercator x = true x - sh
    c0 = int(math.floor((min(mx) + sh + WORLD / 2) / res)) - 1; c1 = int(math.floor((max(mx) + sh + WORLD / 2) / res)) + 1
    r0 = max(int(math.floor((WORLD / 2 - max(my)) / res)) - 1, 0); r1 = min(int(math.floor((WORLD / 2 - min(my)) / res)) + 1, N - 1)
    if r1 < r0: return np.zeros((n, n), np.float32), np.zeros((n, n), bool)                              # beyond the mercator tiles (85.05 degrees)
    a = np.zeros(((r1 - r0 + 1) * tp, (c1 - c0 + 1) * tp), np.float32); have = np.zeros(a.shape, np.uint8); arc = BG.archive()
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            b = arc.get(zc, c % N, r)
            if b is None: continue
            h = BG.decode(b, f'{zc}/{c % N}/{r}'); s = np.s_[(r - r0) * tp:(r - r0 + 1) * tp, (c - c0) * tp:(c - c0 + 1) * tp]
            a[s] = h.reshape(tp, f, tp, f).mean((1, 3)) if f > 1 else h; have[s] = 1
    px = res / tp; T = Affine(px, 0, c0 * res - WORLD / 2 - sh, 0, -px, WORLD / 2 - r0 * res); D = from_origin(x0, y1, dx, dx)
    out = np.zeros((n, n), np.float32); hv = np.zeros((n, n), np.uint8)
    reproject(a, out, src_transform=T, src_crs=merc, dst_transform=D, dst_crs=crs, resampling=Resampling.average)
    reproject(have, hv, src_transform=T, src_crs=merc, dst_transform=D, dst_crs=crs, resampling=Resampling.nearest)
    return out, hv > 0
_ice = None
def thickness(crs, x0, y1, n, dx):
    """IceBoost thickness on the block's grid, and whether any file reaches it."""
    global _ice
    if _ice is None:
        from bed import index, TH
        ix = index(); b = np.array([q[1:] for q in ix]); lo, la = lonlat('EPSG:3338', b[:, [0, 0, 2, 2]], b[:, [1, 3, 1, 3]]); _ice = ([q[0] for q in ix], lo.min(1) - .05, la.min(1) - .05, lo.max(1) + .05, la.max(1) + .05, TH)
    nm, w, s, e, nn, TH = _ice; q = np.linspace(0, n * dx, 9); gx, gy = np.meshgrid(x0 + q, y1 - q); lo, la = lonlat(crs, gx, gy)
    if lo.max() - lo.min() > 180: return np.zeros((n, n), np.float32), False
    out = np.zeros((n, n), np.float32); T = from_origin(x0, y1, dx, dx); hit = np.nonzero((e >= lo.min()) & (w <= lo.max()) & (nn >= la.min()) & (s <= la.max()))[0]
    for i in hit:
        with rasterio.open(TH / nm[i]) as d:
            t = np.zeros_like(out); reproject(rasterio.band(d, 1), t, dst_transform=T, dst_crs=crs, src_nodata=-9999, dst_nodata=0, resampling=Resampling.bilinear)
        out = np.maximum(out, np.nan_to_num(t))
    return out, len(hit) > 0
def ground(g, x0, y1, n):
    crs = crs_of(g); ST.on_grid = lambda a, b, m, d: list(lonlat(crs, *np.meshgrid(a + (np.arange(m) + .5) * d, b - (np.arange(m) + .5) * d)))      # state.py's sea floor on this grid
    z, have = planet_dem(crs, x0, y1, n, DX); z = z.astype(float); sea, dep = ST.sea_floor(x0, y1, n, DX, z); gap = ~have & ~sea
    if gap.any(): lo, la = ST.on_grid(x0, y1, n, DX); e = ST.etopo(lo[gap], la[gap]); z[gap] = -e; gap[gap] = e <= 0      # where the source has no tile: ETOPO. Shoals stay ground; land (south of 85 S) is marked as lacking
    th, held = thickness(crs, x0, y1, n, DX)
    return np.where(sea, -dep, z - th), sea, held, gap
def steep(z, dxe):
    m = z.shape[0] // 2 * 2; q = z[:m, :m].reshape(m // 2, 2, m // 2, 2).mean((1, 3)); gy, gx = np.gradient(q, 2 * dxe); return float(np.hypot(gx, gy).max()) >= math.tan(math.radians(PHI - 3))
def run(job):
    g, i, j, out = job; t = time.time()
    try:
        m, nc = int(MARGIN / DX), int(CORE / DX); n = nc + 2 * m; x, y = i * CORE, (j + 1) * CORE; k = slice(m, -m)
        z, sea, held, gap = ground(g, x - MARGIN, y + MARGIN, n); s = sea[k, k]; tag = f'land {1 - s.mean():.2f}'
        if s.all(): return g, i, j, 'sea land 0 needs 0 max 0 -', time.time() - t
        if gap.any(): from scipy.ndimage import distance_transform_edt as edt; gap = edt(~gap) * DX < MARGIN      # no value where the terrain source has none, nor within reach of its edge
        s = s | gap[k, k]; gap = float(gap[k, k].mean())
        if s.all(): return g, i, j, 'nosource land 1 needs 0 max 0 -', time.time() - t
        _, la = lonlat(crs_of(g), [x + CORE / 2], [y - CORE / 2]); dxe = DX / scale(g, float(la[0])); ice = 'ice' if held else 'rock'
        if gap > 0: ice += f',etopo{gap:.2f}'
        if not steep(z, dxe): return g, i, j, f'flat {tag} needs 0 max 0 {ice}', time.time() - t
        q = ST.demand_bands(z[::-1], dxe)[:, ::-1][:, k, k]; need = (q[0] > 0) & ~s
        if not need.any(): return g, i, j, f'none {tag} needs 0 max 0 {ice}', time.time() - t
        o = np.stack([np.clip(np.round(q[0]), 0, 32000), np.round(q[1] * 1000), np.round(q[2] * 100), np.clip(np.round(q[3] * 1000), -32000, 32000)]); o[1:, ~need] = ND; o[:, s] = ND
        p = Path(out) / 'blocks' / g / f'{i}_{j}.tif'; p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_suffix('.tmp')
        with rasterio.open(tmp, 'w', driver='GTiff', height=nc, width=nc, count=4, dtype='int16', crs=crs_of(g), transform=from_origin(x, y, DX, DX), nodata=ND, compress='deflate', predictor=2, tiled=True) as d:
            d.write(o.astype(np.int16)); d.descriptions = ('demand kPa', 'log10 volume x1000', 'slope deg x100', 'kappa x1000'); d.update_tags(cell_m=f'{dxe:.3f}', phi=f'{PHI:g}')
        tmp.rename(p); return g, i, j, f'ok {tag} needs {need.sum() / max((~s).sum(), 1):.3f} max {q[0][~s].max():.0f} {ice}', time.time() - t
    except Exception: return g, i, j, 'FAILED ' + traceback.format_exc()[-500:].replace('\n', ' | '), time.time() - t
def layout():
    """every block with land in it (ETOPO above the sea, or one of the basins below it), each grid in turn."""
    E = ST.WM.etopo(); B = []; u = (np.arange(6) + .5) / 6 * CORE; fine = np.linspace(0, CORE, 26)
    def land(crs, i, j, keep):
        lo, la = lonlat(crs, *np.meshgrid(i * CORE + fine, j * CORE + fine)); ok = keep(lo, la)
        if not ok.any(): return False
        v = E[np.clip(((90 - la[ok]) * 60).astype(int), 0, E.shape[0] - 1), ((lo[ok] + 180) * 60).astype(int) % E.shape[1]]
        return bool((v > 0).any()) or any(((lo[ok] >= a) & (lo[ok] <= c) & (la[ok] >= b) & (la[ok] <= d)).any() for a, b, c, d in BOXES)
    for zn in range(1, 61):
        g = f'u{zn:02d}'; l0 = -183 + 6 * zn; keep = lambda lo, la: (np.abs((lo - l0 + 180) % 360 - 180) <= 3) & (np.abs(la) <= 60)
        B += [(g, i, j) for j in range(-135, 135) for i in range(3, 17) if land(crs_of(g), i, j, keep)]
    B += [('arc', i, j) for j in range(-68, 68) for i in range(-68, 68) if math.hypot(i + .5, j + .5) < 70 and land('EPSG:3413', i, j, lambda lo, la: la >= 60)]
    B += [('ant', i, j) for j in range(-68, 68) for i in range(-68, 68) if math.hypot(i + .5, j + .5) < 70 and land('EPSG:3031', i, j, lambda lo, la: la <= -60)]
    return B
def block_at(lon, lat):
    g = 'arc' if lat > 60 else 'ant' if lat < -60 else f'u{int((lon + 180) // 6) % 60 + 1:02d}'; x, y = tf('EPSG:4326', crs_of(g), [lon], [lat]); return g, int(x[0] // CORE), int(y[0] // CORE)
def check():
    """1 the reader against the Alaska reader on the same grid; 2 whole blocks against the Alaska map; 3 the flat rule against that map."""
    from lib import W, score
    from rasterio.windows import from_bounds
    res = {}; (x,), (y,) = tf('EPSG:4326', 'EPSG:3338', [-151.0063], [63.0692]); n = 800; a = W.block_dem(x - 20000, y + 20000, n, n, 50, 256)
    for zc in (11, 10):
        b, _ = planet_dem('EPSG:3338', x - 20000, y + 20000, n, 50, zoom=zc); r, c = np.unravel_index(b.argmax(), b.shape)
        res[f'reader z{zc}'] = dict(r=float(np.corrcoef(a.ravel(), b.ravel())[0, 1]), med_abs=float(np.median(np.abs(a - b))), p95_abs=float(np.percentile(np.abs(a - b), 95)), summit_off_m=float(math.hypot((c + .5) * 50 - 20000, 20000 - (r + .5) * 50)), top=[float(a.max()), float(b.max())]); print(zc, res[f'reader z{zc}'], flush=True)
    D = Path('/Volumes/Nunatak/terrain_build/slope_demand/phi15_v2'); old = rasterio.open(D / 'demand.vrt'); tmp = Path('/Volumes/Nunatak/terrain_build/slope_demand/globe_check'); tmp.mkdir(exist_ok=True)
    for nm, lo, la in (('Denali', -151.0, 63.07), ('Chugach', -148.81, 61.38), ('St. Elias', -140.96, 60.27), ('Brooks', -151, 68), ('Chena', -146.1, 65.07), ('Kodiak', -153.24, 57.51), ('Coast', -135.6, 59.28), ('Seward Pen.', -164.5, 65.3), ('Yukon flats', -146, 66.5)):
        g, i, j = block_at(lo, la); _, _, _, msg, dt = run((g, i, j, tmp)); o = dict(block=f'{g} {i}_{j}', msg=msg, sec=dt); p = tmp / 'blocks' / g / f'{i}_{j}.tif'
        nc = int(CORE / DX); new = np.zeros((nc, nc), np.float32); ref = np.full((nc, nc), np.nan, np.float32); T = from_origin(i * CORE, (j + 1) * CORE, DX, DX)
        if p.exists(): v = rasterio.open(p).read(1).astype(np.float32); new = np.where(v == ND, np.nan, v)
        reproject(rasterio.band(old, 1), ref, dst_transform=T, dst_crs=crs_of(g), resampling=Resampling.bilinear, dst_nodata=np.nan); ok = np.isfinite(ref) & np.isfinite(new)
        if ok.sum() > 1000: o.update(score(new[ok], ref[ok])); o['old_max'] = float(np.nanmax(ref))
        res[nm] = o; print(nm, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in o.items()}, flush=True)
    rng = np.random.default_rng(3); rows = [l.split() for l in open(HERE.parents[2] / 'logs/slope_demand_phi15_v2.log') if ' ok land ' in l]; pick = [rows[q] for q in rng.choice(len(rows), 90, replace=False)]; bad = []; sk = 0; X0, Y1, _ = ST.layout(); ST.on_grid = _alaska_grid
    for r in pick:
        i, j = map(int, r[1].split('_')); m = int(MARGIN / DX); nn = int(CORE / DX) + 2 * m; z, sea = ST.ground(X0 + i * CORE - MARGIN, Y1 - j * CORE + MARGIN, nn); st = steep(z, DX); mx = float(r[r.index('max') + 1]); sk += not st
        if not st and mx > 0: bad.append((r[1], mx))
    res['flat rule'] = dict(blocks=len(pick), would_skip=sk, of_which_had_demand=bad, had_none=sum(float(r[r.index('max') + 1]) == 0 for r in pick)); print(res['flat rule']); json.dump(res, open(HERE / 'tables/globe_check.json', 'w'), indent=1)
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out'); ap.add_argument('--workers', type=int, default=7); ap.add_argument('--at'); ap.add_argument('--layout', action='store_true'); ap.add_argument('--check', action='store_true'); a = ap.parse_args()
    if a.check: check(); sys.exit()
    if a.at: lo, la = map(float, a.at.split(',')); print(run((*block_at(lo, la), a.out))); sys.exit()
    lf = HERE / 'tables/globe_layout.json'
    if not lf.exists(): t = time.time(); B = layout(); lf.write_text(json.dumps(B)); print('layout', len(B), 'blocks', f'{time.time() - t:.0f}s', flush=True)
    B = [tuple(b) for b in json.loads(lf.read_text())]
    if a.layout:
        import collections; c = collections.Counter(b[0][0] if b[0][0] == 'u' else b[0] for b in B); print(len(B), dict(c)); sys.exit()
    out = Path(a.out); (out / 'blocks').mkdir(parents=True, exist_ok=True)
    h = {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest()[:16] for f in ('globe.py', 'state.py', 'lib.py', 'bed.py', f'tables/phi{PHI:g}.npz', 'tables/gains.json', 'tables/globe_layout.json', '../bake_slope_global.py', '../water_mask_global.py')}
    mf = out / 'method.json'
    if mf.exists() and json.loads(mf.read_text())['sha256'] != h: sys.exit('the method changed since this run began: use another --out')
    mf.write_text(json.dumps(dict(sha256=h, phi=PHI, gains=ST.LAM, vmin=ST.VMIN, vmax=ST.VMAX, no_landslide_information_used=True)))
    df = out / 'done.txt'; done = {(l.split()[0], int(l.split()[1]), int(l.split()[2])) for l in df.read_text().splitlines()} if df.exists() else set()
    jobs = [(g, i, j, out) for g, i, j in B if (g, i, j) not in done]; jobs.sort(key=lambda b: b[0] in ('arc', 'ant'))          # the polar grids last
    print(len(B), 'blocks', len(jobs), 'to do', flush=True); t0 = time.time()
    with Pool(a.workers, maxtasksperchild=20) as P:
        for k, (g, i, j, msg, dt) in enumerate(P.imap_unordered(run, jobs, chunksize=1), 1):
            print(f'{k}/{len(jobs)} {g} {i}_{j} {msg} ({dt:.0f}s, {(time.time() - t0) / 60:.0f} min)', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{g} {i} {j} {msg} {dt:.0f}\n')
