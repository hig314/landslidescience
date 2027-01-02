#!/opt/anaconda3/bin/python3
"""Second pass of the global run: the blocks whose ground changes once ice is taken off everywhere, done again.

globe_ice.py --index                    unzip the IceBoost regions and index every thickness file (tables/ice_index_world.npz)
globe_ice.py --out DIR [--workers 7]    DIR is the first pass's folder; writes DIR/ice/blocks/..., resumes from DIR/ice/done.txt
globe_ice.py --out DIR --at lon,lat     one block, printed

Thickness: IceBoost v2.0 glacier complexes, RGI 7, all 19 regions (01 and 02 from data/iceboost/derived, the rest from
fetch_ice.sh), and under the two ice sheets ETOPO 2022 surface minus ETOPO 2022 bedrock (60 arc-seconds); the larger of the two.
Under an ice shelf that difference reaches the sea floor, so the ground there is the sea floor.
A block is done again when any thickness over 1 m falls on it, margin included, and the first pass counted its ice as rock.
The first pass's file for such a block is superseded by the one written here (or by none, when no cell demands cohesion)."""
import argparse, json, subprocess, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling, transform_bounds
import globe as G
from globe import ST, DX, CORE, MARGIN, HERE, lonlat, crs_of
SRC = Path('/Volumes/Nunatak/terrain_src/iceboost_v2'); OLD = HERE.parents[2] / 'data/iceboost/derived/thickness'; IX = HERE / 'tables/ice_index_world.npz'
BED = Path('/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_60s_N90W180_bed.tif')
_ix = _sheet = None
def sheet():
    """ETOPO surface minus bedrock, m, on its own grid (north-up from 90 N, 180 W); zero off the ice sheets."""
    global _sheet
    if _sheet is None:
        p = BED.with_suffix('.thick.i16.npy')
        if not p.exists():
            with rasterio.open(BED) as d: b = d.read(1)
            np.save(p, np.clip(ST.WM.etopo().astype(np.int32) - b, 0, 32000).astype(np.int16))
        _sheet = np.load(p, mmap_mode='r')
    return _sheet
def sheet_at(lo, la):
    E = sheet(); c = (lo + 180) * 60 - .5; r = (90 - la) * 60 - .5; c0, r0 = np.floor(c).astype(int), np.floor(r).astype(int); fc, fr = c - c0, r - r0
    v = lambda i, j: E[np.clip(i, 0, E.shape[0] - 1), j % E.shape[1]].astype(np.float32)
    return (v(r0, c0) * (1 - fc) + v(r0, c0 + 1) * fc) * (1 - fr) + (v(r0 + 1, c0) * (1 - fc) + v(r0 + 1, c0 + 1) * fc) * fr
def index():
    global _ix
    if _ix is None: q = np.load(IX, allow_pickle=True); _ix = (q['names'], q['b'])
    return _ix
def thickness(crs, x0, y1, n, dx):
    nm, b = index(); q = np.linspace(0, n * dx, 9); gx, gy = np.meshgrid(x0 + q, y1 - q); lo, la = lonlat(crs, gx, gy); out = np.zeros((n, n), np.float32); T = from_origin(x0, y1, dx, dx)
    wide = lo.max() - lo.min() > 180                                             # across the date line or round a pole: test longitude both ways
    hit = np.nonzero((b[:, 3] >= la.min()) & (b[:, 1] <= la.max()) & (wide | ((b[:, 2] >= lo.min()) & (b[:, 0] <= lo.max()))))[0]
    for i in hit:
        with rasterio.open(nm[i]) as d:
            t = np.zeros_like(out); reproject(rasterio.band(d, 1), t, dst_transform=T, dst_crs=crs, src_nodata=d.nodata if d.nodata is not None else np.nan, dst_nodata=0, resampling=Resampling.bilinear)
        out = np.maximum(out, np.nan_to_num(t))
    if la.min() < -59 or (la.max() > 58 and lo.max() > -75 and lo.min() < -10):
        L, A = lonlat(crs, *np.meshgrid(x0 + (np.arange(n) + .5) * dx, y1 - (np.arange(n) + .5) * dx))
        out = np.maximum(out, sheet_at(L, A))
    return out, True
G.thickness = thickness                                                           # globe.run reads the name at call time
def run(job):
    g, i, j, out = job; t = time.time(); m = int(MARGIN / DX); n = int(CORE / DX) + 2 * m
    try:
        crs = crs_of(g); ST.on_grid = lambda a, b, mm, d: list(lonlat(crs, *np.meshgrid(a + (np.arange(mm) + .5) * d, b - (np.arange(mm) + .5) * d)))
        th, _ = thickness(crs, i * CORE - MARGIN, (j + 1) * CORE + MARGIN, n, DX)
        if th.max() <= 1: return g, i, j, 'same', time.time() - t
    except Exception as e: return g, i, j, f'FAILED thickness {e!r}'[:300], time.time() - t
    r = G.run(job); return r[0], r[1], r[2], r[3], time.time() - t
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out'); ap.add_argument('--workers', type=int, default=7); ap.add_argument('--at'); ap.add_argument('--index', action='store_true'); a = ap.parse_args()
    if a.index:
        for z in sorted(SRC.glob('rgi*.zip')):
            if not (SRC / z.stem).is_dir(): subprocess.run(['unzip', '-q', '-o', str(z), '-d', str(SRC)], check=True)
        fs = sorted(OLD.glob('*.tif')) + sorted(SRC.glob('rgi*/*.tif')); names, b = [], []
        for k, f in enumerate(fs):
            with rasterio.open(f) as d:
                w, s, e, nn = transform_bounds(d.crs, 'EPSG:4326', *d.bounds, densify_pts=5)
            if e - w > 180: w, e = -180, 180
            names.append(str(f)); b.append((w - .02, s - .02, e + .02, nn + .02))
            if k % 20000 == 0: print(k, len(fs), flush=True)
        np.savez(IX, names=np.array(names), b=np.array(b)); sheet(); print(len(names), 'files indexed'); sys.exit()
    out = Path(a.out) / 'ice'; (out / 'blocks').mkdir(parents=True, exist_ok=True)
    if a.at: lo, la = map(float, a.at.split(',')); print(run((*G.block_at(lo, la), out))); sys.exit()
    first = [l.split() for l in (Path(a.out) / 'done.txt').read_text().splitlines()]; todo = [(l[0], int(l[1]), int(l[2])) for l in first if l[3] in ('ok', 'none', 'flat') and l[10].startswith('rock')]
    df = out / 'done.txt'; done = {(l.split()[0], int(l.split()[1]), int(l.split()[2])) for l in df.read_text().splitlines()} if df.exists() else set()
    jobs = [(g, i, j, out) for g, i, j in todo if (g, i, j) not in done]; print(len(todo), 'blocks counted ice as rock', len(jobs), 'to look at', flush=True); t0 = time.time()
    with Pool(a.workers, maxtasksperchild=20) as P:
        for k, (g, i, j, msg, dt) in enumerate(P.imap_unordered(run, jobs, chunksize=1), 1):
            if msg != 'same' or k % 500 == 0: print(f'{k}/{len(jobs)} {g} {i}_{j} {msg} ({dt:.0f}s, {(time.time() - t0) / 60:.0f} min)', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{g} {i} {j} {msg} {dt:.0f}\n')
