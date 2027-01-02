#!/opt/anaconda3/bin/python3
"""PXR-2 10-day return levels on the Alaska 1 km lattice, to set beside the GPEX layers (exploratory, dev only).

PXR-2: Courty et al. 2019, ERA5 1979-2018, GEV with the shape fixed at 0.114 (heavy tail), 0.25 degree; levels from pxr_eval.py.
Bilinear between PXR's nodes, nothing else: no fine pattern (it added nothing against NOAA Atlas 14 in Alaska).
    -> data/climate_src/pxr/ak_10d_t10.tif, ak_10d_t500.tif        No landslide data enters this."""
import sys
from pathlib import Path
import numpy as np, rasterio
from rasterio.transform import Affine
from rasterio.warp import transform as tf
from scipy import ndimage as ndi
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT / 'tools/analysis'))
from quantities import GRID                                   # noqa: E402
L = np.load('/Volumes/Nunatak/climate_build/pxr/pxr_10d.npy').astype('f8'); OUT = ROOT / 'data/climate_src/pxr'; OUT.mkdir(parents=True, exist_ok=True)
W, H = GRID['width'], GRID['height']; T = Affine(*GRID['transform']); X, Y = np.meshgrid(T.c + T.a * (np.arange(W) + .5), T.f + T.e * (np.arange(H) + .5))
lo, la = tf('EPSG:3338', 'EPSG:4326', X.ravel().tolist(), Y.ravel().tolist()); lo = np.array(lo).reshape(H, W); la = np.array(la).reshape(H, W)
for name, b in (('ak_10d_t10', 0), ('ak_10d_t500', 2)):
    a = np.concatenate([L[b], L[b][:, :1]], 1); v = ndi.map_coordinates(a, [(90 - la) / .25, (lo + 180) / .25], order=1, mode='nearest')
    v = np.where(np.load(ROOT / 'data/quantities/land.npy'), v, np.nan)          # PXR covers the sea; the map layer is land only
    with rasterio.open(OUT / f'{name}.tif', 'w', driver='GTiff', height=H, width=W, count=1, dtype='float32', crs='EPSG:3338', transform=T, nodata=-9999, compress='deflate', tiled=True) as o: o.write(np.where(np.isfinite(v), v, -9999).astype('f4'), 1)
    print(name, 'p1 %.0f p50 %.0f p99 %.0f max %.0f' % tuple(np.nanpercentile(v, [1, 50, 99, 100])))
