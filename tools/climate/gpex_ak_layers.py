#!/opt/anaconda3/bin/python3
"""GPEX 10-day precipitation return levels for Alaska on the 1 km analysis lattice (EPSG:3338).

GPEX v4 (Gruendemann et al. 2023, CC BY 4.0): 0.1 degree, MSWEP V2.2, GEV fit of annual maxima,
used as published. Fine pattern: each value is multiplied by (MAP / MAP of the GPEX cell) ** 0.5,
MAP = Daymet's 1 km mean annual precipitation -- the square-root relation NOAA Atlas 14 maps its
extremes with (gpex_ak_test.py). Three layers, mm in 10 days:

    ak_10d_t10.tif     10-year level
    ak_10d_t500.tif    500-year level, GPEX's own fit cell by cell
    ak_10d_t500g.tif   500-year level with a regionally pooled tail: the cell's own 10-year level times the
                       500/10 growth of a GEV whose shape and scale/location ratio are GPEX's, Gaussian-weighted
                       over land cells within SIGMA_KM (regional frequency analysis in its simplest form).
                       Against NOAA Atlas 14 this agrees better than the cell-by-cell fit in Alaska, the
                       Southwest and the northern Rockies, and better than smoothing the 500/10 ratio itself,
                       which is biased high (2026-12-31).

No landslide data enters any of this.   Output: data/climate_src/gpex/
"""
import json, sys
from pathlib import Path
import numpy as np, netCDF4, rasterio
from rasterio.transform import Affine
from rasterio.warp import reproject, Resampling, transform as tf
from scipy import ndimage as ndi
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/analysis'))
from quantities import GRID                                   # noqa: E402
SRC = '/Volumes/Nunatak/climate_src/gpex/GPEX.nc'; OUT = ROOT / 'data/climate_src/gpex'
SIGMA_KM, P = 100.0, 0.5

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    W, H = GRID['width'], GRID['height']; T = Affine(*GRID['transform'])
    x = T.c + T.a * (np.arange(W) + .5); y = T.f + T.e * (np.arange(H) + .5)
    X, Y = np.meshgrid(x, y); lo, la = tf('EPSG:3338', 'EPSG:4326', X.ravel().tolist(), Y.ravel().tolist())
    lo = np.array(lo).reshape(H, W); la = np.array(la).reshape(H, W)
    d = netCDF4.Dataset(SRC); lat, lon = np.asarray(d['lat'][:]), np.asarray(d['lon'][:])
    i = np.where((lat > 50) & (lat < 72.5))[0]; j = np.where(lon < -128)[0]        # east of the date line only; the western Aleutians get no value
    # Levels from gpex_global.py's file (2027-01-01): the same GPEX values and pooled tail, with the land GPEX leaves
    # empty filled by that script's rule (coast margins, small islands), so the two never differ.
    with rasterio.open('/Volumes/Nunatak/climate_build/gpex_global/gpex_10d.tif') as gt:
        rd = lambda b: (lambda a: np.where(a > 0, a, np.nan))(gt.read(b, window=((int(i[0]), int(i[-1]) + 1), (int(j[0]), int(j[-1]) + 1))).astype('f8'))
        g10, g500g, g500, cls = rd(1), rd(4), rd(5), rd(7)
    glat, glon = lat[i], lon[j]; ok = cls == 1; gf = g500 / g10; gfs = g500g / g10
    # lattice point -> fractional GPEX index (lat descending)
    FI = (glat[0] - la) / 0.1; FJ = (lo - glon[0]) / 0.1
    inside = (FI >= 0) & (FI <= len(glat) - 1) & (FJ >= 0) & (FJ <= len(glon) - 1) & (lo < 0)
    def interp(a):
        v = ndi.map_coordinates(np.where(np.isfinite(a), a, 0), [FI, FJ], order=1, mode='nearest'); w = ndi.map_coordinates(np.isfinite(a).astype('f8'), [FI, FJ], order=1, mode='nearest')
        return np.where(inside & (w > .5), v / np.maximum(w, 1e-9), np.nan)
    # fine MAP on the lattice, and its mean over each GPEX cell
    with rasterio.open(ROOT / 'data/climate_src/daymet/prcp_mean.tif') as r:
        m = np.full((H, W), np.nan, 'f4'); reproject(rasterio.band(r, 1), m, dst_transform=T, dst_crs='EPSG:3338', resampling=Resampling.bilinear, src_nodata=r.nodata, dst_nodata=np.nan)
    m = m.astype('f8'); m[~(m > 0)] = np.nan
    ci = np.clip(np.rint(FI).astype(int), 0, len(glat) - 1); cj = np.clip(np.rint(FJ).astype(int), 0, len(glon) - 1); cell = ci * len(glon) + cj
    okm = np.isfinite(m) & inside; n = len(glat) * len(glon)
    s = np.bincount(cell[okm], m[okm], n); c = np.bincount(cell[okm], None, n)
    mc = np.where(c >= 5, s / np.maximum(c, 1), np.nan).reshape(len(glat), len(glon))
    fac = (m / interp(mc)) ** P
    fac = np.where(np.isfinite(fac), np.clip(fac, 0.5, 2.0), 1.0)          # no fine pattern where Daymet has none
    prof = dict(driver='GTiff', height=H, width=W, count=1, dtype='float32', crs='EPSG:3338', transform=T, nodata=-9999, compress='deflate', tiled=True)
    stats = {}
    for name, a in (('ak_10d_t10', g10), ('ak_10d_t500', g500), ('ak_10d_t500g', g500g)):
        v = interp(a) * fac
        with rasterio.open(OUT / f'{name}.tif', 'w', **prof) as o: o.write(np.where(np.isfinite(v), v, -9999).astype('f4'), 1)
        q = v[np.isfinite(v)]; stats[name] = dict(cells=int(q.size), p1=float(np.percentile(q, 1)), p50=float(np.median(q)), p99=float(np.percentile(q, 99)), max=float(q.max()))
    q = gf[ok]; qs = gfs[ok]
    stats['growth_500_over_10'] = dict(raw_p5=float(np.percentile(q, 5)), raw_p50=float(np.median(q)), raw_p95=float(np.percentile(q, 95)), smooth_p5=float(np.percentile(qs, 5)), smooth_p50=float(np.median(qs)), smooth_p95=float(np.percentile(qs, 95)))
    stats['fine_factor'] = dict(p1=float(np.nanpercentile(fac, 1)), p99=float(np.nanpercentile(fac, 99)), clipped=float(((fac <= .5) | (fac >= 2)).mean()))
    json.dump(stats, open(OUT / 'ak_layers.json', 'w'), indent=1); print(json.dumps(stats, indent=1))

if __name__ == '__main__':
    main()
