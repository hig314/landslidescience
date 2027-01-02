#!/opt/anaconda3/bin/python3
"""Glacier contact, first measure: slope demand with the ice taken off minus slope demand with the ice counted as rock.

    contact.py run                 the blocks round each example glacier, both ways (resumes)
    contact.py fig                 one picture per glacier in contact_examples/

Both runs are globe.run on the same blocks; only the thickness differs (IceBoost, or none). Test squares only:
nothing here is tuned on where landslides are, and nothing is shown on the site.
"""
import sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np, rasterio
from rasterio.transform import from_origin
from rasterio.warp import reproject, Resampling, transform as tf
import globe as G
from globe import DX, CORE, crs_of
OUT = Path('/Volumes/Nunatak/terrain_build/slope_demand/contact_test'); FIG = G.HERE / 'contact_examples'
SITES = dict(columbia=(-147.05, 61.15), matanuska=(-147.60, 61.70), malaspina=(-140.55, 59.98), ellsworth=(-148.93, 60.10), grewingk=(-150.98, 59.60))
_real = G.thickness
def blocks(lon, lat):
    g, i, j = G.block_at(lon, lat); x, y = tf('EPSG:4326', crs_of(g), [lon], [lat]); fx, fy = x[0] / CORE - i, y[0] / CORE - j
    return [(g, i + a, j + b) for a in ((0, 1) if fx > .5 else (-1, 0)) for b in ((0, 1) if fy > .5 else (-1, 0))]
def one(job):
    kind, g, i, j = job; t = time.time()
    G.thickness = _real if kind == 'bed' else (lambda crs, x0, y1, n, dx: (np.zeros((n, n), np.float32), False))
    r = G.run((g, i, j, OUT / kind)); return kind, g, i, j, r[3], time.time() - t
def run():
    df = OUT / 'done.txt'; OUT.mkdir(parents=True, exist_ok=True); done = set(df.read_text().split('\n')) if df.exists() else set()
    jobs = sorted({(k, *b) for p in SITES.values() for b in blocks(*p) for k in ('bed', 'rock')}); jobs = [q for q in jobs if ' '.join(map(str, q)) not in done]
    print(len(jobs), 'runs', flush=True)
    with Pool(3, maxtasksperchild=4) as P:
        for kind, g, i, j, msg, dt in P.imap_unordered(one, jobs, chunksize=1):
            print(kind, g, i, j, msg, f'{dt:.0f}s', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{kind} {g} {i} {j}\n')
def mosaic(kind, bl, T, n, band=1):
    """the blocks' values on an Alaska Albers window (north roughly up), kPa; 0 where no cell demands cohesion."""
    o = np.zeros((n, n), np.float32)
    for g, i, j in bl:
        p = OUT / kind / 'blocks' / g / f'{i}_{j}.tif'
        if not p.exists(): continue
        with rasterio.open(p) as d:
            t = np.full((n, n), np.nan, np.float32); reproject(rasterio.band(d, band), t, dst_transform=T, dst_crs='EPSG:3338', src_nodata=G.ND, dst_nodata=np.nan, resampling=Resampling.nearest)
        o = np.where(np.isfinite(t), t, o)
    return o
def fig():
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    FIG.mkdir(exist_ok=True); half = 22000; n = int(2 * half / DX); stats = {}
    for name, (lon, lat) in SITES.items():
        bl = blocks(lon, lat); x, y = tf('EPSG:4326', 'EPSG:3338', [lon], [lat]); x0, y1 = x[0] - half, y[0] + half; T = from_origin(x0, y1, DX, DX)
        G.ST.on_grid = G._alaska_grid
        z, _ = G.planet_dem('EPSG:3338', x0, y1, n, DX); th, _ = _real('EPSG:3338', x0, y1, n, DX)
        rock, bed = mosaic('rock', bl, T, n), mosaic('bed', bl, T, n); d = bed - rock; ice = th > 1; sea = z <= 0
        hs = LightSource(315, 45).hillshade(z.astype(float), dx=DX, dy=DX, vert_exag=1)
        f, ax = plt.subplots(2, 2, figsize=(15, 15.4), constrained_layout=True); ext = (-half / 1000, half / 1000, -half / 1000, half / 1000)
        def base(a, title):
            a.imshow(hs, cmap='gray', vmin=0, vmax=1, extent=ext); a.set_title(title, fontsize=13, loc='left'); a.set_xlabel('km'); a.set_ylabel('km')
        def outline(a): a.contour(np.linspace(ext[0], ext[1], n), np.linspace(ext[3], ext[2], n), ice.astype(float), levels=[.5], colors='#1f6fd0', linewidths=.8)
        base(ax[0, 0], f'{name.title()} Glacier: ice thickness (IceBoost), m'); im = ax[0, 0].imshow(np.where(ice, th, np.nan), cmap='Blues', vmin=0, vmax=max(200, float(np.percentile(th[ice], 99)) if ice.any() else 200), extent=ext, alpha=.85); plt.colorbar(im, ax=ax[0, 0], shrink=.7)
        vmax = 2500
        for a, v, t in ((ax[0, 1], rock, 'Demand, ice counted as rock (kPa)'), (ax[1, 0], bed, 'Demand, ice taken off (kPa)')):
            base(a, t); im = a.imshow(np.where(v > 0, v, np.nan), cmap='magma_r', vmin=0, vmax=vmax, extent=ext, alpha=.8); outline(a); plt.colorbar(im, ax=a, shrink=.7)
        base(ax[1, 1], 'Contact: ice taken off minus ice as rock (kPa)'); im = ax[1, 1].imshow(np.where(np.abs(d) > 10, d, np.nan), cmap='RdBu_r', vmin=-800, vmax=800, extent=ext, alpha=.85); outline(ax[1, 1]); plt.colorbar(im, ax=ax[1, 1], shrink=.7)
        f.savefig(FIG / f'{name}.png', dpi=110); plt.close(f)
        from scipy.ndimage import distance_transform_edt as edt
        dist = edt(~ice) * DX; land = ~sea
        row = {}
        for nm, sel in (('on ice', ice), ('rock within 500 m of ice', land & ~ice & (dist <= 500)), ('rock 0.5 to 2 km', land & ~ice & (dist > 500) & (dist <= 2000)), ('rock beyond 2 km', land & ~ice & (dist > 2000))):
            if sel.sum() < 50: continue
            row[nm] = dict(cells=int(sel.sum()), rock_p50=float(np.median(rock[sel])), bed_p50=float(np.median(bed[sel])), diff_p5=float(np.percentile(d[sel], 5)), diff_p50=float(np.median(d[sel])), diff_p95=float(np.percentile(d[sel], 95)), diff_max=float(d[sel].max()), diff_min=float(d[sel].min()), share_up50=float((d[sel] > 50).mean()), share_down50=float((d[sel] < -50).mean()))
        stats[name] = row; print(name, row, flush=True)
    import json; json.dump(stats, open(FIG / 'stats.json', 'w'), indent=1)
if __name__ == '__main__':
    {'run': run, 'fig': fig}[sys.argv[1]]()
