#!/opt/anaconda3/bin/python3
"""GPEX 10-day precipitation return levels, worldwide, in the compact form the slope demand companions use.

    gpex_global.py            -> /Volumes/Nunatak/climate_build/gpex_global/
        gpex_10d.tif          0.1 degree, EPSG:4326, float32 mm in 10 days, five bands:
                              1 10-year, 2 50-year, 3 100-year (GEV fit as published),
                              4 500-year with a pooled tail, 5 500-year as published (for reference),
                              6 km to the nearest cell GPEX itself gives (0 = its own), 7 class: 1 GPEX, 2 filled, 3 desert floor
        fine_sqrt.u8.npy      30 arc-second factor x 100 (0 = none): (MAP / MAP of the GPEX cell) ** 0.5 from WorldClim 2.1,
                              clipped to 0.5..2. OPTIONAL: multiply a level interpolated to a fine grid by it. It helped against
                              NOAA Atlas 14 in the Southwest, the northern Rockies, Puerto Rico and Hawaii and not in Alaska
                              (gpex_region_test.py), so it is kept apart from the levels.
    gpex_global.py --check    the Alaska part against gpex_ak_layers.py's, printed

Pooled tail (Hig, 2026-12-31): the cell's own 10-year level times the 500/10 growth of a GEV whose shape and scale/location ratio
are GPEX's, Gaussian-weighted over land cells within SIGMA_KM on the ground (the east-west width in cells grows with latitude).
Land GPEX leaves empty (Hig, 2027-01-01). GPEX's land mask is labelled about lon/3600, lat/1800 degrees off the real coast (half a
cell at the date line and the poles; measured on 177 coastal boxes), and it omits hyper-arid cells and some 1,100 small islands:
6.5% of land from 58 S to 84 N. The values themselves show no consistent shift and are left where they are. Every land cell
(WorldClim 2.1's land) without a value is filled by ONE rule, so no region is treated specially:
    desert   WorldClim mean annual precipitation under DESERT_MM: the lowest value GPEX gives anywhere, per level (class 3)
    else     scaled carry (class 2): level = MAP_cell ** p x the distance-weighted mean of level / MAP ** p over the NEAR nearest
             GPEX cells, p fitted on those cells' 10-year levels (0.5 where they do not span enough MAP; kept in 0..1.2)
Held-out coastal cells, predicted from GPEX cells beyond 15 / 60 / 150 / 600 km: spread of the log ratio 0.09 / 0.16 / 0.20 / 0.28,
bias under 0.06 (plain carry: 0.13 / 0.25 / 0.38 / 0.57). Weighting donors along latitude, or a latitude term, made it worse.
Band 6 lets an analysis leave filled land out. Antarctica has no WorldClim and stays empty.
GPEX v4: Gruendemann et al. 2023, doi 10.4121/12764429.v4, CC BY 4.0. No landslide data enters this.
"""
import glob, json, sys
from pathlib import Path
import numpy as np, netCDF4, rasterio
from rasterio.transform import from_origin
from scipy import ndimage as ndi
SRC = '/Volumes/Nunatak/climate_src'; OUT = Path('/Volumes/Nunatak/climate_build/gpex_global'); SIGMA_KM = 100.0; DESERT_MM = 50.0; NEAR = 64

def pooled(a, ok, lat):
    """Gaussian mean over valid cells, SIGMA_KM on the ground: along each row with that row's width, then across rows."""
    sy = SIGMA_KM / 11.12; num = np.where(ok, a, 0.0); den = ok.astype('f8')
    for r in range(a.shape[0]):
        sx = sy / max(np.cos(np.radians(lat[r])), 0.05)
        num[r] = ndi.gaussian_filter1d(num[r], sx, mode='wrap'); den[r] = ndi.gaussian_filter1d(den[r], sx, mode='wrap')
    num = ndi.gaussian_filter1d(num, sy, axis=0, mode='constant'); den = ndi.gaussian_filter1d(den, sy, axis=0, mode='constant')
    return np.where(den > 1e-3, num / np.maximum(den, 1e-9), np.nan)

def levels():
    d = netCDF4.Dataset(f'{SRC}/gpex/GPEX.nc'); lat, lon = np.asarray(d['lat'][:]), np.asarray(d['lon'][:]); tr = list(d['tr'][:]); k = list(d['dur'][:]).index(240)
    assert abs(lat[0] - 89.95) < 1e-3 and abs(lon[0] + 179.95) < 1e-3, (lat[0], lon[0])
    g = {T: np.ma.filled(d['gev_estimate'][:, :, k, tr.index(T)], np.nan).astype('f8') for T in (10, 50, 100, 500)}
    for v in g.values(): v[~(v > 0)] = np.nan
    par = lambda v: np.ma.filled(d[v][:, :, k], np.nan).astype('f8'); mu, sg, xi = par('gev_location'), par('gev_scale'), par('gev_shape')
    ok = np.isfinite(g[10]) & np.isfinite(g[500]) & np.isfinite(xi) & (mu > 0)
    xs, cv = pooled(xi, ok, lat), pooled(sg / np.where(mu > 0, mu, 1), ok, lat)
    rel = lambda T: 1 + cv / np.where(np.abs(xs) < 1e-6, 1e-6, xs) * ((-np.log(1 - 1 / T)) ** -xs - 1)
    t500 = np.where(ok, g[10] * rel(500) / rel(10), np.nan)
    return lat, lon, [g[10], g[50], g[100], t500, g[500]], dict(cells=int(ok.sum()), growth_fit=[float(x) for x in np.nanpercentile((g[500] / g[10])[ok], [5, 50, 95])], growth_pooled=[float(x) for x in np.nanpercentile((t500 / g[10])[ok], [5, 50, 95])])

def wc01():
    """WorldClim 2.1 mean annual precipitation and land fraction on GPEX's cells (kept beside the output)."""
    pm, pf = OUT / 'wc_map_01.npy', OUT / 'wc_landfrac_01.npy'
    if not pm.exists():
        ds = [rasterio.open(f) for f in sorted(glob.glob(f'{SRC}/worldclim/wc2.1_30s_prec_*.tif'))]; assert len(ds) == 12; M = np.full((1480, 3600), np.nan, 'f4'); F = np.zeros((1480, 3600), 'f4')
        for r0 in range(0, 1480, 40):
            w = sum(d.read(1, window=((r0 * 12, (r0 + 40) * 12), (0, 43200))).astype('f4') for d in ds); ok = w >= 0; w[~ok] = np.nan
            with np.errstate(all='ignore'): M[r0:r0 + 40] = np.nanmean(w.reshape(40, 12, 3600, 12), axis=(1, 3))
            F[r0:r0 + 40] = ok.reshape(40, 12, 3600, 12).mean((1, 3))
        np.save(pm, M); np.save(pf, F)
    return np.load(pm).astype('f8'), np.load(pf)

def fill(lat, lon, L):
    """the levels with every empty land cell filled (see the docstring); returns them with the distance and class bands."""
    from scipy.spatial import cKDTree
    M, F = wc01(); LO, LA = np.meshgrid(lon, lat); V = np.isfinite(L[0]); don = V & np.isfinite(M) & (M > 0); U = (F > 0) & ~V & np.isfinite(M)
    xyz = lambda lo, la: np.c_[np.cos(np.radians(la)) * np.cos(np.radians(lo)), np.cos(np.radians(la)) * np.sin(np.radians(lo)), np.sin(np.radians(la))]
    tree = cKDTree(xyz(LO[don], LA[don])); d, ix = tree.query(xyz(LO[U], LA[U]), k=NEAR); km = 2 * 6371 * np.arcsin(np.clip(d, 0, 2) / 2)
    w = 1 / np.maximum(km, 1.0) ** 2; w /= w.sum(1, keepdims=True); lm = np.log(M[don])[ix]; l10 = np.log(L[0][don])[ix]
    mb = (w * lm).sum(1, keepdims=True); gb = (w * l10).sum(1, keepdims=True); var = (w * (lm - mb) ** 2).sum(1); p = np.where(var > 0.05 ** 2, (w * (lm - mb) * (l10 - gb)).sum(1) / np.maximum(var, 1e-9), 0.5); p = np.clip(p, 0, 1.2)
    desert = M[U] < DESERT_MM; cls = np.where(V, 1, 0).astype('f4'); cls[U] = np.where(desert, 3, 2); dist = np.where(V, 0, np.nan).astype('f4'); dist[U] = km[:, 0]; out = []
    for a in L:
        ok = np.isfinite(a[don])[ix]; la_ = np.where(ok, np.log(np.where(a[don] > 0, a[don], 1))[ix], 0); ww = w * ok; ww /= np.maximum(ww.sum(1, keepdims=True), 1e-12)
        v = np.exp((ww * (la_ - p[:, None] * lm)).sum(1) + p * np.log(np.maximum(M[U], 1e-3))); v = np.where(desert, np.nanmin(a), v); b = a.copy(); b[U] = v; out.append(b)
    st = dict(filled_cells=int((~desert).sum()), desert_cells=int(desert.sum()), desert_floor_mm=[float(np.nanmin(a)) for a in L], p_p5_p50_p95=[float(x) for x in np.percentile(p[~desert], [5, 50, 95])],
              filled_km_p50_p95_max=[float(x) for x in (*np.percentile(km[~desert, 0], [50, 95]), km[~desert, 0].max())], filled_10yr_p5_p50_p95=[float(x) for x in np.percentile(out[0][U][~desert], [5, 50, 95])])
    return out + [dist, cls], st

def fine(only=None, name='fine_sqrt.u8.npy'):
    fs = sorted(glob.glob(f'{SRC}/worldclim/wc2.1_30s_prec_*.tif')); assert len(fs) == 12, fs
    F = np.lib.format.open_memmap(OUT / name, 'w+', np.uint8, (21600, 43200)); ds = [rasterio.open(f) for f in fs]; K = 1200; stats = []
    for r0 in ([only] if only is not None else range(0, 21600, K)):      # bands of 10 degrees with a one-cell (12 row) halo for the interpolation
        a, b = max(0, r0 - 12), min(21600, r0 + K + 12); m = np.zeros((b - a, 43200), np.float32); bad = np.zeros(m.shape, bool)
        for d in ds:
            v = d.read(1, window=((a, b), (0, 43200))).astype(np.float32); bad |= (v < 0) | (v == d.nodata) if d.nodata is not None else (v < 0); m += np.where(v > 0, v, 0)
        m[bad | ~(m > 0)] = np.nan
        q = m.reshape((b - a) // 12, 12, 3600, 12); cnt = np.isfinite(q).sum((1, 3)); mc = np.where(cnt >= 5, np.nansum(q, (1, 3)) / np.maximum(cnt, 1), np.nan)
        fi = (np.arange(b - a) + .5) / 12 - .5; fj = (np.arange(43200) + .5) / 12 - .5; FI, FJ = np.meshgrid(fi, fj, indexing='ij'); w = np.isfinite(mc).astype('f4')
        num = ndi.map_coordinates(np.pad(np.nan_to_num(mc), ((0, 0), (1, 1)), mode='wrap'), [FI, FJ + 1], order=1, mode='nearest'); den = ndi.map_coordinates(np.pad(w, ((0, 0), (1, 1)), mode='wrap'), [FI, FJ + 1], order=1, mode='nearest')
        ms = np.where(den > .5, num / np.maximum(den, 1e-6), np.nan); f = np.sqrt(m / ms); out = np.where(np.isfinite(f), np.clip(np.rint(f * 100), 50, 200), 0).astype(np.uint8)
        F[r0:r0 + K] = out[r0 - a:r0 - a + K]; v = out[r0 - a:r0 - a + K]; v = v[v > 0]
        if v.size: stats.append((90 - r0 / 120, float(np.percentile(v, 1)) / 100, float(np.percentile(v, 99)) / 100))
        print(f'fine factor, band from {90 - r0 / 120:.0f} N', flush=True)
    F.flush(); return stats

def main():
    OUT.mkdir(parents=True, exist_ok=True); lat, lon, L, st = levels(); L, st['fill'] = fill(lat, lon, L)
    with rasterio.open(OUT / 'gpex_10d.tmp.tif', 'w', driver='GTiff', height=len(lat), width=len(lon), count=7, dtype='float32', crs='EPSG:4326', transform=from_origin(-180, 90, 0.1, 0.1), nodata=-9999, compress='deflate', tiled=True) as o:
        for b, a in enumerate(L, 1): o.write(np.where(np.isfinite(a), a, -9999).astype('f4'), b)
        o.descriptions = ('10-year', '50-year', '100-year', '500-year pooled tail', '500-year GPEX fit', 'km to the nearest GPEX cell', 'class: 1 GPEX, 2 filled, 3 desert floor')
    (OUT / 'gpex_10d.tmp.tif').rename(OUT / 'gpex_10d.tif'); print(json.dumps(st), flush=True)
    old = json.load(open(OUT / 'gpex_global.json')) if (OUT / 'gpex_global.json').exists() else {}
    st['fine_p1_p99_by_band'] = old.get('fine_p1_p99_by_band') if '--levels' in sys.argv else fine(); json.dump(st, open(OUT / 'gpex_global.json', 'w'), indent=1); print('done', flush=True)

def check():
    lat, lon, L, st = levels(); print(json.dumps(st))      # unfilled: the Alaska layers are now cut from the filled file, so expect agreement only where GPEX has its own value
    root = Path(__file__).resolve().parents[2]
    from rasterio.warp import transform as tf
    for name, a in (('ak_10d_t10', L[0]), ('ak_10d_t500g', L[3]), ('ak_10d_t500', L[4])):
        with rasterio.open(root / f'data/climate_src/gpex/{name}.tif') as d:
            v = d.read(1)[::10, ::10]; T = d.transform; ii, jj = np.mgrid[0:d.height:10, 0:d.width:10]
        lo, la = tf('EPSG:3338', 'EPSG:4326', (T.c + T.a * (jj + .5)).ravel().tolist(), (T.f + T.e * (ii + .5)).ravel().tolist())
        g = a[np.clip(((90 - np.array(la)) * 10).astype(int), 0, len(lat) - 1), np.clip(((np.array(lo) + 180) * 10).astype(int), 0, len(lon) - 1)]; v = v.ravel()
        ok = (v > 0) & np.isfinite(g); r = np.log(g[ok] / v[ok]); print(name, 'cells', int(ok.sum()), 'median ratio %.3f  p5 %.3f p95 %.3f  r %.4f' % (np.exp(np.median(r)), np.exp(np.percentile(r, 5)), np.exp(np.percentile(r, 95)), np.corrcoef(np.log(g[ok]), np.log(v[ok]))[0, 1]))

if __name__ == '__main__':
    check() if '--check' in sys.argv else main()
