#!/opt/anaconda3/bin/python3
"""Glacier contact, first measure, worldwide: slope demand with the ice taken off minus slope demand with the ice counted as rock (kPa).

globe_contact.py --out DIR [--workers 7]     DIR is the first pass's folder; writes DIR/contact/blocks/<grid>/<i>_<j>.tif, resumes

Pairs:  blocks the first pass counted as rock and globe_ice.py did again   off = DIR/ice/blocks    rock = DIR/blocks
        blocks the first pass took the ice off and globe_rock.py did again  off = DIR/blocks        rock = DIR/rock/blocks
A missing file means no cell demanded cohesion (zero). int16, one band, nodata -32768 where both runs have none (sea, no terrain).
A block with no file here has zero contact everywhere: no ice on it, or no cell changed.
Ice sheets: the value is set to zero only in the BULK of a sheet (Hig, 2027-01-01: "zeroing out in the bulk is fine, but not where
there's steep topography to consider", outlet glaciers and ranges standing out of the Antarctic sheet). Bulk = a cell whose only ice is
the coarse ETOPO sheet (no IceBoost glacier) AND that is more than BULK_KM from every cell that is any of: steep at the surface (the
ice-as-rock run demands cohesion there, so it is a geometric test on the fine terrain), free of ice on the ETOPO grid, or an IceBoost
glacier. Everything nearer keeps the difference as it comes and inherits the coarse (about 1.8 km) bed under and beside the sheet.
The first build zeroed every sheet-only cell; at the East Greenland margin (72.35 N 27.1 W) that blanked the outlet glaciers and lower
valley walls and kept the upper walls. It is kept as DIR/contact_masked; CONTACT_SHEETS=all brings that rule back, =none no zeroing.
No landslide data enters this."""
import argparse, os, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np, rasterio
from rasterio.transform import from_origin
import globe as G
from globe import DX, CORE, crs_of, lonlat
ND = G.ND; NC = int(CORE / DX)
def read(p):
    if not p.exists(): return None
    with rasterio.open(p) as d: return d.read(1)
def sheet_only(g, i, j):
    """cells whose ice is known only from the ETOPO sheet grid; None when the block is nowhere near a sheet."""
    crs = crs_of(g); x0, y1 = i * CORE, (j + 1) * CORE; q = np.linspace(0, CORE, 9); lo, la = lonlat(crs, *np.meshgrid(x0 + q, y1 - q))
    if not (la.min() < -59 or (la.max() > 58 and lo.max() > -75 and lo.min() < -10)): return None
    import globe_ice as GI
    L, A = lonlat(crs, *np.meshgrid(x0 + (np.arange(NC) + .5) * DX, y1 - (np.arange(NC) + .5) * DX)); sh = GI.sheet_at(L, A)
    if sh.max() <= 1: return None
    keep = GI.sheet_at; GI.sheet_at = lambda a, b: np.zeros(np.shape(a), np.float32)
    try: gl, _ = GI.thickness(crs, x0, y1, NC, DX)
    finally: GI.sheet_at = keep
    return (sh > 1) & (gl <= 1)
BULK_KM = 10.0
def bulk(g, i, j, rockdir):
    """sheet-only cells more than BULK_KM from steep ground, ice-free ground and IceBoost glaciers; None when the block has none."""
    crs = crs_of(g); x0, y1 = i * CORE, (j + 1) * CORE; q = np.linspace(0, CORE, 9); lo, la = lonlat(crs, *np.meshgrid(x0 + q, y1 - q))
    if not (la.min() < -59 or (la.max() > 58 and lo.max() > -75 and lo.min() < -10)): return None
    import globe_ice as GI
    from scipy import ndimage as ndi
    P = int(BULK_KM * 1000 / DX); n = NC + 2 * P; X0, Y1 = x0 - P * DX, y1 + P * DX
    L, A = lonlat(crs, *np.meshgrid(X0 + (np.arange(n) + .5) * DX, Y1 - (np.arange(n) + .5) * DX)); sh = GI.sheet_at(L, A)
    if sh[P:P + NC, P:P + NC].max() <= 1: return None
    keep = GI.sheet_at; GI.sheet_at = lambda a, b: np.zeros(np.shape(a), np.float32)
    try: gl, _ = GI.thickness(crs, X0, Y1, n, DX)
    finally: GI.sheet_at = keep
    steep = np.zeros((n, n), bool)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            r = read(Path(rockdir) / g / f'{i + di}_{j + dj}.tif')
            if r is None: continue
            c0, r0 = P + di * NC, P - dj * NC; a0, a1, b0, b1 = max(r0, 0), min(r0 + NC, n), max(c0, 0), min(c0 + NC, n)
            if a1 > a0 and b1 > b0: steep[a0:a1, b0:b1] = r[a0 - r0:a1 - r0, b0 - c0:b1 - c0] > 0
    anchor = steep | (sh <= 1) | (gl > 1)
    far = ndi.distance_transform_edt(~anchor) * DX > BULK_KM * 1000 if anchor.any() else np.ones((n, n), bool)
    return ((sh > 1) & (gl <= 1) & far)[P:P + NC, P:P + NC]
def diff(off, rock):
    """off minus rock, kPa; (None, 'zero') when nothing differs."""
    if off is None and rock is None: return None, 'zero'
    a = off if off is not None else np.where(rock == ND, ND, 0).astype(np.int16); b = rock if rock is not None else np.where(off == ND, ND, 0).astype(np.int16)
    none = (a == ND) & (b == ND); d = np.where(a == ND, 0, a).astype(np.int32) - np.where(b == ND, 0, b)
    return np.where(none, ND, np.clip(d, -32000, 32000)).astype(np.int16), 'ok'
def run(job):
    g, i, j, off, rock, out = job; t = time.time()
    try:
        d, msg = diff(read(Path(off) / g / f'{i}_{j}.tif'), read(Path(rock) / g / f'{i}_{j}.tif'))
        if d is not None:
            mode = os.environ.get('CONTACT_SHEETS', 'bulk'); so = sheet_only(g, i, j) if mode == 'all' else bulk(g, i, j, rock) if mode == 'bulk' else None
            if so is not None: d[so & (d != ND)] = 0
            v = d[d != ND]
            if v.size == 0 or not v.any(): d, msg = None, 'zero'
        if d is None: return g, i, j, 'zero 0 0', time.time() - t
        p = Path(out) / 'blocks' / g / f'{i}_{j}.tif'; p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_suffix('.tmp')
        with rasterio.open(tmp, 'w', driver='GTiff', height=NC, width=NC, count=1, dtype='int16', crs=crs_of(g), transform=from_origin(i * CORE, (j + 1) * CORE, DX, DX), nodata=ND, compress='deflate', predictor=2, tiled=True) as o:
            o.write(d, 1); o.descriptions = ('contact kPa: demand ice off minus ice as rock',)
        tmp.rename(p); return g, i, j, f'ok {int(v.max())} {int(v.min())}', time.time() - t
    except Exception as e: return g, i, j, f'FAILED {e!r}'[:300], time.time() - t
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out'); ap.add_argument('--workers', type=int, default=7); a = ap.parse_args(); D = Path(a.out); out = D / 'contact'; (out / 'blocks').mkdir(parents=True, exist_ok=True)
    rd = lambda p: [l.split() for l in p.read_text().splitlines()] if p.exists() else []
    pairs = [(l[0], int(l[1]), int(l[2]), D / 'ice/blocks', D / 'blocks', out) for l in rd(D / 'ice/done.txt') if l[3] != 'same']
    pairs += [(l[0], int(l[1]), int(l[2]), D / 'blocks', D / 'rock/blocks', out) for l in rd(D / 'rock/done.txt') if l[3] != 'same']
    df = out / 'done.txt'; done = {(l[0], int(l[1]), int(l[2])) for l in rd(df)}; jobs = [q for q in pairs if q[:3] not in done]
    print(len(pairs), 'glacierised blocks', len(jobs), 'to difference', flush=True); t0 = time.time()
    with Pool(a.workers, maxtasksperchild=200) as P:
        for k, (g, i, j, msg, dt) in enumerate(P.imap_unordered(run, jobs, chunksize=4), 1):
            if k % 200 == 0 or msg.startswith('FAILED'): print(f'{k}/{len(jobs)} {g} {i}_{j} {msg} ({(time.time() - t0) / 60:.0f} min)', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{g} {i} {j} {msg}\n')
    print('done', flush=True)
