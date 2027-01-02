#!/opt/anaconda3/bin/python3
"""Map tiles of the global slope demand run and its companions, cut straight from the per-block files (no mosaic is made).

globe_tiles.py sd      [--z 11]   sdg_demand (classes, PNG) and sdg_size (WebP): the demand with the ice taken off where a bed is held
globe_tiles.py sd2     [--z 11]   sdg_slope, sdg_kappa: the mean slope and the cone-or-bowl number of the footprint that sets the demand
globe_tiles.py contact [--z 11]   sdg_contact: demand with the ice off minus demand with the ice as rock
globe_tiles.py contact --alaska --z 10 --id sd_contact      the Alaska part, for the dev overlay beside sd_demand
globe_tiles.py pf      [--z 10]   pfg_maat_fine, pfg_pzi_fine: Gruber 2012 moved to the fine terrain (MAAT_30s + b (elev - elev_30s))
options: --dest DIR (default Nunatak terrain_build/pmtiles)  --workers 7  --box w,s,e,n (test: tiles whose centre is inside)

Every pixel of a top-zoom tile takes the value of the cell it falls in (nearest), in the grid that owns its place: UTM zone by
longitude between 60 S and 60 N, the polar grids beyond. Lower zooms average the coloured picture, as the Alaska bakes do.
sd: a block the ice pass did again is read from ice/blocks (no file there = no demand); every other from blocks.
Display only. No landslide data enters this."""
import argparse, json, math, shutil, subprocess, sys, time
from collections import OrderedDict
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from PIL import Image
HERE = Path(__file__).resolve().parent
RUN = Path('/Volumes/Nunatak/terrain_build/slope_demand/globe_phi15_v1'); PFG = Path('/Volumes/Nunatak/permafrost_build/global'); GR = Path('/Volumes/Nunatak/permafrost_src/gruber')
W = 20037508.342789244; R = 6378137.0; SIZE = 256; ZMIN = 0; ND = -32768; CORE = 50000.0; DX = 50.0; NC = 1000
def crs_of(g): return 'EPSG:3413' if g == 'arc' else 'EPSG:3031' if g == 'ant' else f'EPSG:326{int(g[1:]):02d}'
def gname(o): return 'arc' if o == 61 else 'ant' if o == 62 else f'u{o:02d}'
def owner(lon, lat): return np.where(lat > 60, 61, np.where(lat < -60, 62, (np.floor((lon + 180) / 6).astype(int) % 60) + 1))
def read_ramp(path):
    v, c = [], []
    for l in open(path):
        p = l.split()
        if p and p[0][0] not in '#n': v.append(float(p[0])); c.append([float(x) for x in p[1:5]])
    return np.array(v), np.array(c)
def classes(path):
    v, c = read_ramp(path); lut = np.concatenate([[[0, 0, 0, 0]], c]).round().astype(np.uint8); return lambda a, ok: np.where(ok[..., None], lut[np.digitize(a, v)], 0).astype(np.uint8)
def smooth(path):
    v, c = read_ramp(path)
    def f(a, ok):
        o = np.stack([np.interp(a, v, c[:, k]) for k in range(4)], -1); o[~ok] = 0; return (o + .5).astype(np.uint8)
    return f
def pix(z, x, y):
    n = 2 ** z; q = (np.arange(SIZE) + .5) / SIZE; lon = (x + q) / n * 360 - 180; lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * (y + q) / n))))
    return np.broadcast_to(lon[None, :], (SIZE, SIZE)), np.broadcast_to(lat[:, None], (SIZE, SIZE))
def save(img, work, name, ext, z, x, y):
    if not img[..., 3].any(): return 0
    p = work / name / str(z) / str(x) / f'{y}.{ext}'; p.parent.mkdir(parents=True, exist_ok=True)
    if ext == 'png': Image.fromarray(img, 'RGBA').save(p, compress_level=7)
    else: Image.fromarray(img, 'RGBA').save(p, 'WEBP', quality=88, method=4)
    return 1
# ---- the block kinds
_S = {}
def init(kind, paths, layers, work):
    _S.update(kind=kind, paths=paths, work=Path(work), cache=OrderedDict(), layers=[(n, e, b, s, (classes if c else smooth)(r)) for n, e, b, s, c, r in layers])
    if kind == 'pf':
        sys.path.insert(0, str(HERE.parent)); import bake_slope_global as BG
        from scipy.special import ndtr
        cv = dict(T0=-4.58, sigma=2.67, T_zero=0.0)      # kfit/pzi_curve.json of the Alaska downscale (the file went to R2 with permafrost_build): Gruber's curve refitted to reach 0 at 0 C
        p0 = ndtr((cv['T0'] - cv['T_zero']) / cv['sigma'])
        _S.update(BG=BG, maat=np.memmap(GR / 'MAAT_MEAN.flt', '<f4', 'r', shape=(18000, 43200)), b=np.load(PFG / 'gruber_b.i16.npy', mmap_mode='r'), e30=np.load(PFG / 'elev30.i16.npy', mmap_mode='r'),
                  pzi=lambda t: np.clip((ndtr((cv['T0'] - t) / cv['sigma']) - p0) / (1 - p0), 0, 1))
def block(g, i, j):
    k = (g, i, j); c = _S['cache']
    if k in c: c.move_to_end(k); return c[k]
    p = _S['paths'].get(k); a = None
    if p is not None:
        import rasterio
        with rasterio.open(p) as d: a = d.read()
    c[k] = a
    if len(c) > 48: c.popitem(last=False)
    return a
def render_blocks(t):
    from rasterio.warp import transform as tf
    z, x, y = t; lon, lat = pix(z, x, y); own = owner(lon, lat); nb = max(l[2] for l in _S['layers']); v = np.full((nb, SIZE, SIZE), ND, np.int16); hit = False
    for o in np.unique(own):
        g = gname(int(o)); m = np.nonzero(own.ravel() == o)[0]
        if not any(k[0] == g for k in _S['paths']) and g not in _S.setdefault('grids', {k[0] for k in _S['paths']}): continue
        X, Y = tf('EPSG:4326', crs_of(g), lon.ravel()[m].tolist(), lat.ravel()[m].tolist()); X = np.array(X); Y = np.array(Y); ok = np.isfinite(X) & np.isfinite(Y); m, X, Y = m[ok], X[ok], Y[ok]
        bi = np.floor(X / CORE).astype(int); bj = np.floor(Y / CORE).astype(int); cc = np.clip(((X - bi * CORE) / DX).astype(int), 0, NC - 1); rr = np.clip((((bj + 1) * CORE - Y) / DX).astype(int), 0, NC - 1)
        for i, j in set(zip(bi.tolist(), bj.tolist())):
            a = block(g, i, j)
            if a is None: continue
            s = (bi == i) & (bj == j); v.reshape(nb, -1)[:, m[s]] = a[:nb, rr[s], cc[s]]; hit = True
    if not hit: return 0
    n = 0
    for name, ext, band, sc, col in _S['layers']:
        a = v[band - 1]; n += save(col(a * sc, a != ND), _S['work'], name, ext, z, x, y)
    return n
def bil(arr, fy, fx, nd):
    """bilinear over the valid neighbours of a (rows from 90 N, 30 s) grid; NaN where none is valid."""
    y0 = np.floor(fy).astype(int); x0 = np.floor(fx).astype(int); wy = fy - y0; wx = fx - x0; r0 = max(int(y0.min()), 0); r1 = min(int(y0.max()) + 2, arr.shape[0]); c0 = int(x0.min()); c1 = int(x0.max()) + 2
    cols = np.arange(c0, c1) % arr.shape[1]; a = np.asarray(arr[r0:r1][:, cols], np.float32); ok = a != nd; a = np.where(ok, a, 0); s = 0; w = 0
    for dy in (0, 1):
        for dx in (0, 1):
            yy = np.clip(y0 + dy - r0, 0, a.shape[0] - 1); xx = x0 + dx - c0; q = (wy if dy else 1 - wy) * (wx if dx else 1 - wx) * ok[yy, xx]; s = s + q * a[yy, xx]; w = w + q
    return np.where(w > 1e-6, s / np.maximum(w, 1e-6), np.nan)
def render_pf(t):
    z, x, y = t; BG = _S['BG']; b = BG.archive().get(z, x, y)
    if b is None: return 0
    h = BG.decode(b, f'{z}/{x}/{y}').reshape(SIZE, 2, SIZE, 2).mean((1, 3)); lon, lat = pix(z, x, y)
    if lat.min() < -59.99: return 0
    fy = (90 - lat) * 120 - .5; fx = (lon + 180) * 120 - .5; ny = np.clip(np.floor((90 - lat) * 120).astype(int), 0, 17999); nx = np.floor((lon + 180) * 120).astype(int) % 43200
    land = (np.asarray(_S['maat'][ny.min():ny.max() + 1])[ny - ny.min(), nx] != -9999) & (h != 0)
    if not land.any(): return 0
    m = bil(_S['maat'], fy, fx, -9999); bb = bil(_S['b'], fy, fx, -32768) * 1e-6; e = bil(_S['e30'], fy, fx, -32768); t_ = m + np.nan_to_num(bb * (h - e)); ok = land & np.isfinite(t_); t_ = np.nan_to_num(t_); n = 0
    for name, ext, band, sc, col in _S['layers']:
        if band == 1: n += save(col(t_, ok), _S['work'], name, ext, z, x, y)
        else: p = _S['pzi'](t_); n += save(col(p, ok & (p >= .01)), _S['work'], name, ext, z, x, y)
    return n
def render(t):
    try: return (render_pf if _S['kind'] == 'pf' else render_blocks)(t)
    except Exception as e: return f'FAILED {t} {e!r}'
# ---- lower zooms
def premul(a): f = a.astype(np.float32) / 255; f[..., :3] *= f[..., 3:4]; return f
def parent(job):
    d, ext, z, X, Y = job; f = np.zeros((SIZE * 2, SIZE * 2, 4), np.float32); d = Path(d)
    for i in (0, 1):
        for j in (0, 1):
            p = d / str(z + 1) / str(2 * X + i) / f'{2 * Y + j}.{ext}'
            if p.exists(): f[j * SIZE:(j + 1) * SIZE, i * SIZE:(i + 1) * SIZE] = premul(np.array(Image.open(p).convert('RGBA')))
    f = f.reshape(SIZE, 2, SIZE, 2, 4).mean((1, 3)); a = f[..., 3:4]; img = (np.concatenate([np.where(a > 1e-4, f[..., :3] / np.maximum(a, 1e-4), 0), a], -1).clip(0, 1) * 255 + .5).astype(np.uint8)
    return save(img, d.parent, d.name, ext, z, X, Y)
def pack(work, name, ext, z, title, dest, workers):
    sys.path.insert(0, str(HERE.parents[1] / 'lidar')); import build_lidar as BL
    d = work / name
    if not (d / str(z)).exists(): print(name, 'has no tiles', flush=True); return
    done = {(int(p.parent.name), int(p.stem)) for p in (d / str(z)).glob(f'*/*.{ext}')}; print(f'{name} z{z}: {len(done)} tiles', flush=True)
    with Pool(workers) as P:
        for zz in range(z - 1, ZMIN - 1, -1):
            done = {(a >> 1, b >> 1) for a, b in done}; list(P.imap_unordered(parent, [(str(d), ext, zz, a, b) for a, b in done], chunksize=64)); print(f'{name} z{zz}: {len(done)}', flush=True)
    mb = work / f'{name}.mbtiles'; BL.dir_to_mbtiles(d, mb, {'id': name, 'title': title, 'min_zoom': ZMIN, 'max_zoom': z}, ext, title); final = Path(dest) / f'{name}.pmtiles'
    subprocess.run(['/opt/homebrew/bin/pmtiles', 'convert', '--tmpdir', str(work), str(mb), str(final)], check=True); mb.unlink(); shutil.rmtree(d); print(f'{final}: {final.stat().st_size / 2**20:.1f} MB', flush=True)
# ---- which tiles
def block_paths(kind):
    rd = lambda p: [l.split() for l in p.read_text().splitlines()] if p.exists() else []
    if kind == 'contact': return {(l[0], int(l[1]), int(l[2])): str(RUN / 'contact/blocks' / l[0] / f'{l[1]}_{l[2]}.tif') for l in rd(RUN / 'contact/done.txt') if l[3] == 'ok'}
    ice = {(l[0], int(l[1]), int(l[2])): l[3] for l in rd(RUN / 'ice/done.txt') if l[3] != 'same'}; out = {}
    for l in rd(RUN / 'done.txt'):
        k = (l[0], int(l[1]), int(l[2]))
        if k in ice:
            if ice[k] == 'ok': out[k] = str(RUN / 'ice/blocks' / l[0] / f'{l[1]}_{l[2]}.tif')
        elif l[3] == 'ok': out[k] = str(RUN / 'blocks' / l[0] / f'{l[1]}_{l[2]}.tif')
    return out
def tiles_of_blocks(paths, z, alaska):
    from rasterio.warp import transform as tf
    n = 2 ** z; T = set(); q = np.linspace(0, CORE, 41); qx, qy = np.meshgrid(q, q); by = {}
    for g, i, j in paths: by.setdefault(g, []).append((i, j))
    for g, bl in by.items():
        for s in range(0, len(bl), 200):
            c = bl[s:s + 200]; X = np.concatenate([(i * CORE + qx).ravel() for i, j in c]); Y = np.concatenate([(j * CORE + qy).ravel() for i, j in c]); lo, la = tf(crs_of(g), 'EPSG:4326', X.tolist(), Y.tolist()); lo = np.array(lo); la = np.array(la)
            ok = np.isfinite(lo) & (np.abs(la) < 85.05) & (owner(lo, la) == (61 if g == 'arc' else 62 if g == 'ant' else int(g[1:])))
            if alaska: ok &= ((lo < -129) | (lo > 172)) & (la > 50) & (la < 72.5)
            lo, la = lo[ok], la[ok]; tx = np.floor((lo + 180) / 360 * n).astype(int) % n; ty = np.floor((1 - np.arcsinh(np.tan(np.radians(la))) / math.pi) / 2 * n).astype(int); T.update(zip(tx.tolist(), ty.tolist()))
    return T
def tiles_pf(z):
    n = 2 ** z; maat = np.memmap(GR / 'MAAT_MEAN.flt', '<f4', 'r', shape=(18000, 43200)); T = []; q = (np.arange(4) + .5) / 4
    for y in range(n):
        lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * (y + q) / n))))
        if lat.max() > 84 or lat.min() < -60: continue
        rows = np.floor((90 - lat) * 120).astype(int); cols = np.floor((np.arange(n)[:, None] + q[None, :]) / n * 43200).astype(int).ravel(); ok = (np.asarray(maat[rows])[:, cols] != -9999).any(0).reshape(n, 4).any(1); T += [(int(x), y) for x in np.nonzero(ok)[0]]
    return T
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('kind', choices=('sd', 'sd2', 'contact', 'pf')); ap.add_argument('--z', type=int); ap.add_argument('--alaska', action='store_true'); ap.add_argument('--id'); ap.add_argument('--box')
    ap.add_argument('--dest', default='/Volumes/Nunatak/terrain_build/pmtiles'); ap.add_argument('--workers', type=int, default=7); a = ap.parse_args(); z = a.z or (10 if a.kind == 'pf' else 11); t0 = time.time()
    PF = HERE.parents[1] / 'permafrost'          # layers: name, ext, band, scale, classes?, ramp
    L = dict(sd=[('sdg_demand', 'png', 1, 1.0, True, HERE / 'color_demand.txt'), ('sdg_size', 'webp', 2, .001, False, HERE / 'color_size.txt')],
             sd2=[('sdg_slope', 'webp', 3, .01, False, PF / 'sp_color_slope.txt'), ('sdg_kappa', 'webp', 4, .001, False, HERE / 'color_kappa.txt')],
             contact=[(a.id or 'sdg_contact', 'png', 1, 1.0, True, HERE / 'color_contact.txt')],
             pf=[('pfg_maat_fine', 'webp', 1, 1.0, False, PF / 'pf_color_maat_global.txt'), ('pfg_pzi_fine', 'webp', 2, 1.0, False, PF / 'pf_color_pzi.txt')])[a.kind]
    TITLE = dict(sdg_demand='Slope demand, global, phi 15', sdg_size='Slope demand, global: critical size', sdg_slope='Slope demand, global: mean slope', sdg_kappa='Slope demand, global: cone or bowl', sdg_contact='Glacier contact, global', sd_contact='Glacier contact, Alaska', pfg_maat_fine='Gruber 2012 MAAT on fine terrain', pfg_pzi_fine='Gruber 2012 PZI on fine terrain')
    tag = (a.id or a.kind) + ('_test' if a.box else ''); work = Path(a.dest) / 'work' / tag; shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    paths = {} if a.kind == 'pf' else block_paths('sd' if a.kind == 'sd2' else a.kind); T = tiles_pf(z) if a.kind == 'pf' else sorted(tiles_of_blocks(paths, z, a.alaska))
    if a.box:
        w, s, e, n_ = map(float, a.box.split(',')); N = 2 ** z; T = [(x, y) for x, y in T if w <= (x + .5) / N * 360 - 180 <= e and s <= math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + .5) / N)))) <= n_]
    T.sort(key=lambda t: (t[0] >> 4, t[1] >> 4, t[0], t[1])); print(a.kind, f'z{z}', len(paths), 'blocks', len(T), 'tiles to look at', f'({time.time() - t0:.0f}s)', flush=True); n = 0; bad = 0
    with Pool(a.workers, initializer=init, initargs=(a.kind, paths, L, str(work))) as P:
        for k, r in enumerate(P.imap_unordered(render, [(z, x, y) for x, y in T], chunksize=32), 1):
            if isinstance(r, str): bad += 1; print(r, flush=True)
            else: n += r
            if k % 20000 == 0: print(f'{k}/{len(T)} looked at, {n} written ({(time.time() - t0) / 60:.0f} min)', flush=True)
    print(f'top zoom: {n} tiles written, {bad} FAILED ({(time.time() - t0) / 60:.0f} min)', flush=True)
    if bad: sys.exit('failed tiles: not packing')
    for name, ext, *_ in L: pack(work, name, ext, z, TITLE.get(name, name) + (' (test)' if a.box else ''), work if a.box else a.dest, a.workers)
    if not a.box: shutil.rmtree(work, ignore_errors=True)
    print('done', f'{(time.time() - t0) / 60:.0f} min', flush=True)
