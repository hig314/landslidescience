#!/opt/anaconda3/bin/python3
"""Glacier contact on the Alaska map's own grid (EPSG:3338, 50 m, the lattice of phi15_v2/demand.vrt), for the analysis axis.

contact_alaska.py  ->  phi15_v2/contact.tif   int16 kPa; 0 where the Alaska map has a value and nothing changed; -32768 elsewhere

Each block of the global run's contact/ is put on the grid by nearest cell, only where its grid owns the place (UTM zone by
longitude south of 60 N, the Arctic grid north of it), so the overlaps between grids are not drawn twice. No landslide data."""
import sys
from pathlib import Path
import numpy as np, rasterio
from rasterio.warp import reproject, Resampling, transform as tf
from rasterio.windows import Window
from scipy.ndimage import zoom
sys.path.insert(0, str(Path(__file__).resolve().parent)); import globe_tiles as GT
SD = Path('/Volumes/Nunatak/terrain_build/slope_demand/phi15_v2'); ND = -32768
paths = GT.block_paths('contact')
with rasterio.open(SD / 'demand.vrt') as d:
    p = d.profile; T = d.transform; H, Wd = d.height, d.width; p.update(driver='GTiff', dtype='int16', nodata=ND, count=1, compress='deflate', predictor=2, tiled=True, blockxsize=512, blockysize=512, BIGTIFF='YES')
    with rasterio.open(SD / 'contact.tmp.tif', 'w', **p) as o:
        for r0 in range(0, H, 2048):
            w = Window(0, r0, Wd, min(2048, H - r0)); v = d.read(1, window=w); ok = np.isfinite(v) if d.nodata is None or np.isnan(d.nodata) else np.isfinite(v) & (v != d.nodata); o.write(np.where(ok, 0, ND).astype(np.int16), 1, window=w)
print('base written', flush=True); n = 0; q = np.linspace(0, GT.CORE, 11)
with rasterio.open(SD / 'contact.tmp.tif', 'r+') as o:
    for (g, i, j), path in sorted(paths.items()):
        crs = GT.crs_of(g); ex = np.r_[i * GT.CORE + q, i * GT.CORE + q, np.full(11, i * GT.CORE), np.full(11, (i + 1) * GT.CORE)]; ey = np.r_[np.full(11, j * GT.CORE), np.full(11, (j + 1) * GT.CORE), j * GT.CORE + q, j * GT.CORE + q]
        lo, la = tf(crs, 'EPSG:4326', ex.tolist(), ey.tolist()); lo = np.array(lo)
        if not (((lo < -125) | (lo > 170)).any() and max(la) > 50): continue
        ax, ay = tf(crs, 'EPSG:3338', ex.tolist(), ey.tolist()); c0 = max(int((min(ax) - T.c) / T.a) - 2, 0); c1 = min(int((max(ax) - T.c) / T.a) + 3, Wd); r0 = max(int((T.f - max(ay)) / -T.e) - 2, 0); r1 = min(int((T.f - min(ay)) / -T.e) + 3, H)
        if c1 <= c0 or r1 <= r0: continue
        w = Window(c0, r0, c1 - c0, r1 - r0); wt = rasterio.windows.transform(w, T); t = np.full((r1 - r0, c1 - c0), ND, np.int16)
        with rasterio.open(path) as s: reproject(rasterio.band(s, 1), t, dst_transform=wt, dst_crs='EPSG:3338', src_nodata=ND, dst_nodata=ND, resampling=Resampling.nearest)
        ny, nx = t.shape; gy = np.linspace(0, ny, 24); gx = np.linspace(0, nx, 24); X, Y = np.meshgrid(wt.c + gx * wt.a, wt.f + gy * wt.e); L, A = tf('EPSG:3338', 'EPSG:4326', X.ravel().tolist(), Y.ravel().tolist())
        L = np.array(L).reshape(24, 24); A = np.array(A).reshape(24, 24); L = np.where(L > 0, L - 360, L)                    # Alaska: keep longitude continuous across 180
        from scipy.interpolate import RegularGridInterpolator as RGI
        pts = np.stack(np.meshgrid(np.arange(ny) + .5, np.arange(nx) + .5, indexing='ij'), -1); lon = RGI((gy, gx), L)(pts); lat = RGI((gy, gx), A)(pts); lon = np.where(lon < -180, lon + 360, lon)
        mine = GT.owner(lon, lat) == (61 if g == 'arc' else int(g[1:])); cur = o.read(1, window=w); put = mine & (t != ND) & (cur != ND); cur[put] = t[put]; o.write(cur, 1, window=w); n += 1
        if n % 100 == 0: print(n, 'blocks', flush=True)
(SD / 'contact.tmp.tif').rename(SD / 'contact.tif'); print('done', n, 'blocks', flush=True)
