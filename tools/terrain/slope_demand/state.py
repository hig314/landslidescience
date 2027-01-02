#!/opt/anaconda3/bin/python3
"""Slope demand over Alaska: phi 15, every size from 1.07e7 to 1e11 m3, ground without its ice and with a sea floor.

state.py --out DIR [--workers 6]    blocks/<bx>_<by>.tif (50 m, EPSG:3338, int16/float bands below), resumes from done.txt
state.py --out DIR --at lon,lat     one block        state.py --out DIR --mosaic     one VRT per band
Bands: demand kPa (0 = friction alone holds) | log10 critical volume m3 | mean slope at that footprint, deg | kappa at that
footprint (across-slope curvature x radius: + cone, - bowl) | ground used, m. Sea is nodata. Under glaciers the value is the bed's.
The last three belong to the footprint that sets the demand, painted over its disc as SCOOPS paints a sphere."""
import argparse, hashlib, json, math, subprocess, sys, time, traceback
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import cv2, rasterio
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling, transform as tf
from scipy.ndimage import distance_transform_edt as edt, gaussian_filter
from lib import W, G, R0, HERE, table, forms
from bed import thickness
sys.path.insert(0, str(HERE.parent)); import water_mask_global as WM
import os
PHI = float(os.environ.get('SD_PHI', 15))                                       # 15 is the headline map; run.sh sets 20 for the second one
LAM, VMIN, VMAX, RATIO = json.loads((HERE / 'tables/gains.json').read_text())[f'{PHI:g}'], 1.07e7, 1e11, 1.13
DX, CORE, MARGIN = 50.0, 50000.0, 14000.0
BANDS = ('demand', 'logv', 'slope', 'kappa', 'ground')
cv2.setNumThreads(1)
def disc(k):
    y, x = np.ogrid[-k:k + 1, -k:k + 1]; return (x * x + y * y <= k * k).astype(np.uint8)
def demand_bands(z, dx, phi=PHI, lam=LAM, pyramid=((1000., 1), (2000., 2), (4000., 4), (1e9, 8))):
    """shape.demand with the winner's own size, slope and kappa carried over its disc. Wide footprints on coarser copies of z."""
    f, b, ks, kt = table(phi); t = np.load(HERE / f'tables/phi{phi:g}.npz'); i0 = int(np.argmin(np.abs(ks)))
    al = np.r_[t['T'][0, i0, i0, 3], t['T'][:, i0, i0, 3]]; al = np.minimum.accumulate(np.r_[al[:1], al[1:]]); cb = np.r_[0, t['T'][:, i0, i0, 0]]
    n = z.shape[0]; out = np.zeros((4, n, n), np.float32); a = al.min() * R0(VMIN); amax = al.max() * R0(VMAX); lev = {}
    while a < amax:
        fac = next(q for lim, q in pyramid if a < lim)
        if fac not in lev: m = n // fac * fac; lev[fac] = z[:m, :m].reshape(m // fac, fac, m // fac, fac).mean((1, 3)) if fac > 1 else z
        zz = lev[fac]; d = dx * fac; be, k1, k2, *_ = forms(zz, d, a); kap = k2 * a
        bd = np.clip(np.degrees(be), b[0], b[-1]); r = a / np.interp(bd, b, al); V = (r / 1.36) ** 3
        c = np.interp(bd, b, cb) * G * r * np.clip(1 + np.where(kap > 0, lam[0], lam[1]) * kap, .6, 1.5)
        c = np.where((V >= VMIN) & (V <= VMAX), np.maximum(c, 0), 0)
        if c.max() > 0:
            key = np.floor(c * 32) * 2 ** 22 + np.arange(c.size).reshape(c.shape) * (c > 0)      # demand, then which cell
            p = cv2.dilate(key, disc(int(round(a / d)))); j = (p % 2 ** 22).astype(np.int64); g = np.stack([c.ravel()[j], np.log10(V).ravel()[j], np.degrees(be).ravel()[j], kap.ravel()[j]]) * (p >= 2 ** 22)
            if fac > 1: g = np.repeat(np.repeat(g, fac, 1), fac, 2)
            if g.shape[1] < n: g = np.pad(g, ((0, 0), (0, n - g.shape[1]), (0, n - g.shape[2])), mode='edge')
            u = g[0] > out[0]; out[:, u] = g[:, u]
        a *= RATIO
    return out
def on_grid(x0, y1, n, dx):
    xx, yy = np.meshgrid(x0 + (np.arange(n) + .5) * dx, y1 - (np.arange(n) + .5) * dx)
    return [np.array(v).reshape(n, n) for v in tf('EPSG:3338', 'EPSG:4326', xx.ravel(), yy.ravel())]
def etopo(lo, la):
    """depth, m, bilinear"""
    E = WM.etopo(); c = (lo + 180) * 60 - .5; r = (90 - la) * 60 - .5; c0, r0 = np.floor(c).astype(int), np.floor(r).astype(int); fc, fr = c - c0, r - r0
    v = lambda i, j: -E[np.clip(i, 0, E.shape[0] - 1), j % E.shape[1]].astype(float)
    return (v(r0, c0) * (1 - fc) + v(r0, c0 + 1) * fc) * (1 - fr) + (v(r0 + 1, c0) * (1 - fc) + v(r0 + 1, c0 + 1) * fc) * fr
def sea_mask(lo, la, et):
    """the site's own z10 sea mask, nearest; a z7 square with no mask file is sea where ETOPO is under water"""
    X = (lo + 180) % 360 / 360 * 2 ** 7; Y = (1 - np.arcsinh(np.tan(np.radians(la))) / math.pi) / 2 * 2 ** 7; bx, by = np.floor(X).astype(int), np.floor(Y).astype(int); out = np.zeros(lo.shape, bool)
    for q in set(zip(bx.ravel().tolist(), by.ravel().tolist())):
        u = (bx == q[0]) & (by == q[1]); m = WM.load_mask(*q)
        if m is None: out[u] = False if (WM.BUILD / 'zero' / f'{q[0]}_{q[1]}.npz').exists() else et[u] > 0
        else: s = m.shape[0]; out[u] = m[((Y[u] - q[1]) * s).astype(int), ((X[u] - q[0]) * s).astype(int)]
    return out
def sea_floor(x0, y1, n, dx, z=None):
    """(sea, depth). Over 1.5 km from shore ETOPO is trusted. Nearer, and in arms too narrow for it, the floor drops away from the
    shore at a gradient of 0.6 to a typical depth: the average of trusted ETOPO water 1.5 to 5 km from a shore, Gaussian of 3 km
    (10 km, then 40 m, where there is none)."""
    lo, la = on_grid(x0, y1, n, dx); et = etopo(lo, la); sea = sea_mask(lo, la, et)
    if z is not None: sea |= (z == 0) & (et > 5)          # open sea where the terrain source has no tile and the mask no entry
    if not sea.any(): return sea, np.zeros((n, n))
    D2, H = 250.0, 40000.0; m = int(math.ceil((n * dx + 2 * H) / D2)); X0, Y1 = x0 - H, y1 + H
    lo2, la2 = on_grid(X0, Y1, m, D2); e2 = etopo(lo2, la2); s2 = sea_mask(lo2, la2, e2); ds = edt(s2) * D2; ok = s2 & (ds > 1500) & (ds < 5000) & (e2 > 5); typ2 = np.full((m, m), 40.0)
    for sg in (10000, 3000): w = gaussian_filter(ok.astype(float), sg / D2, truncate=3.5); typ2 = np.where(w > 1e-3, gaussian_filter(np.where(ok, e2, 0), sg / D2, truncate=3.5) / np.maximum(w, 1e-3), typ2)
    d2 = edt(np.pad(s2, 1, constant_values=True))[1:-1, 1:-1] * D2
    i = np.clip(((np.arange(n) + .5) * dx + H) / D2, 0, m - 1).astype(int); typ = np.maximum(gaussian_filter(typ2, 1)[np.ix_(i, i)], 5); d = np.maximum(edt(sea) * dx, 0)
    near = typ * (1 - np.exp(-.6 * d / typ)); far = np.where(et > 5, et, typ); u = np.clip((np.minimum(d, d2[np.ix_(i, i)] + 500) - 750) / 1500, 0, 1)
    return sea, np.where(sea, near * (1 - u) + far * u, 0)
def ground(x0, y1, n, dx=DX):
    """north-up ground: surface - ice on land, -depth at sea; and the sea mask."""
    z = W.block_dem(x0, y1, n, n, dx, 256).astype(float); sea, dep = sea_floor(x0, y1, n, dx, z)
    return np.where(sea, -dep, z - thickness(x0, y1, n, dx)), sea
def placement_check():
    """Denali's summit (63.0692 N, 151.0063 W) must be where it is: the shared reader was 1.5 km off until 2026-12-29."""
    (x,), (y,) = tf('EPSG:4326', 'EPSG:3338', [-151.0063], [63.0692]); z = W.block_dem(x - 5000, y + 5000, 200, 200, 50, 256); r, c = np.unravel_index(z.argmax(), z.shape)
    e = math.hypot((c + .5) * 50 - 5000, 5000 - (r + .5) * 50); assert e < 150, f'terrain misplaced by {e:.0f} m'
def layout():
    import shapely
    g = W.coverage(); w, s, e, n = g.bounds; X0, Y1 = math.floor(w / CORE) * CORE, math.ceil(n / CORE) * CORE; shapely.prepare(g)
    return X0, Y1, [(i, j) for j in range(int(math.ceil((Y1 - s) / CORE))) for i in range(int(math.ceil((e - X0) / CORE))) if g.intersects(shapely.box(X0 + i * CORE, Y1 - (j + 1) * CORE, X0 + (i + 1) * CORE, Y1 - j * CORE))]
def run(job):
    X0, Y1, i, j, out = job; t = time.time()
    try:
        m, nc = int(MARGIN / DX), int(CORE / DX); n = nc + 2 * m; x, y = X0 + i * CORE, Y1 - j * CORE
        z, sea = ground(x - MARGIN, y + MARGIN, n); k = slice(m, -m)
        if sea[k, k].all(): return i, j, 'sea', time.time() - t
        q = np.concatenate([demand_bands(z[::-1], DX)[:, ::-1], z[None]])[:, k, k].astype(np.float32); s = sea[k, k]; q[1:4, q[0] <= 0] = np.nan; q[:, s] = np.nan
        p = Path(out) / 'blocks' / f'{i}_{j}.tif'; tmp = p.with_suffix('.tmp')
        with rasterio.open(tmp, 'w', driver='GTiff', height=nc, width=nc, count=5, dtype='float32', crs='EPSG:3338', transform=from_origin(x, y, DX, DX), nodata=np.nan, compress='deflate', predictor=3, tiled=True) as d:
            d.write(q); d.descriptions = BANDS
        tmp.rename(p); return i, j, f'ok land {1 - s.mean():.2f} needs {np.nanmean(q[0] > 0) if s.mean() < 1 else 0:.2f} max {np.nanmax(q[0]):.0f}', time.time() - t
    except Exception: return i, j, 'FAILED ' + traceback.format_exc()[-500:].replace('\n', ' | '), time.time() - t
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out', required=True); ap.add_argument('--workers', type=int, default=6); ap.add_argument('--at'); ap.add_argument('--mosaic', action='store_true'); a = ap.parse_args()
    out = Path(a.out); (out / 'blocks').mkdir(parents=True, exist_ok=True)
    if a.mosaic:
        fs = sorted(str(p) for p in (out / 'blocks').glob('*.tif')); (out / 'blocks.txt').write_text('\n'.join(fs))
        for k, b in enumerate(BANDS, 1): subprocess.run(['/opt/homebrew/bin/gdalbuildvrt', '-q', '-b', str(k), '-input_file_list', str(out / 'blocks.txt'), str(out / f'{b}.vrt')], check=True)
        print(len(fs), 'blocks'); sys.exit()
    X0, Y1, B = layout()
    if a.at:
        (x,), (y,) = tf('EPSG:4326', 'EPSG:3338', [float(a.at.split(',')[0])], [float(a.at.split(',')[1])]); print(run((X0, Y1, int((x - X0) // CORE), int((Y1 - y) // CORE), out))); sys.exit()
    placement_check()
    h = {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest()[:16] for f in ('state.py', 'lib.py', 'bed.py', f'tables/phi{PHI:g}.npz', 'tables/gains.json', '../scoops_dev/statewide.py')}
    mf = out / 'method.json'
    if mf.exists() and json.loads(mf.read_text())['sha256'] != h: sys.exit('the method changed since this run began: use another --out')
    mf.write_text(json.dumps(dict(sha256=h, phi=PHI, gains=LAM, vmin=VMIN, vmax=VMAX, frozen_before_any_landslide_was_sampled=True)))
    df = out / 'done.txt'; done = {tuple(map(int, l.split()[:2])) for l in df.read_text().splitlines()} if df.exists() else set(); jobs = [(X0, Y1, i, j, out) for i, j in B if (i, j) not in done]; print(len(B), 'blocks', len(jobs), 'to do', flush=True); t0 = time.time()
    with Pool(a.workers, maxtasksperchild=10) as P:
        for k, (i, j, msg, dt) in enumerate(P.imap_unordered(run, jobs), 1):
            print(f'{k}/{len(jobs)} {i}_{j} {msg} ({dt:.0f}s, {(time.time() - t0) / 60:.0f} min)', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{i} {j} {msg.split()[0]}\n')
