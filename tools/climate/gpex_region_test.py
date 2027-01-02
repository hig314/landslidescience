#!/opt/anaconda3/bin/python3
"""gpex_ak_test.py for any NOAA Atlas 14 region, with the fine pattern from WorldClim 2.1 (the map that
could be used worldwide) or, in Alaska, Daymet.

    gpex_region_test.py ak|hi|sw|inw|pr [worldclim|daymet]

(a) GPEX (GEV fit, 10 days) against Atlas 14 at GPEX's own 0.1 degree scale;
(b) the pattern inside GPEX cells: Atlas 14's against (MAP / MAP of the cell) ** p for p = 0, 0.5, 1.
Nothing is fitted to Atlas 14. Atlas 14 is itself stations + PRISM sqrt(MAP): the same family of method.
Output: tools/climate/gpex_region_test.json (one entry per region and map)
"""
import json, os, sys, glob, numpy as np, netCDF4, rasterio
from rasterio.warp import reproject, Resampling
from rasterio.windows import from_bounds
from scipy import ndimage as ndi
SRC = '/Volumes/Nunatak/climate_src'; OUT = os.path.dirname(os.path.abspath(__file__)) + '/gpex_region_test.json'

def atlas(reg, T):
    with rasterio.open(f'{SRC}/atlas14_{reg}/{reg}{T}yr10da.asc') as r:
        a = r.read(1).astype('f4'); a[a < 0] = np.nan
        return a * 25.4 / 1000.0, r.transform

def fine_map(kind, tf, H, W, lon, lat):
    m = np.full((H, W), np.nan, 'f4')
    if kind == 'daymet':
        with rasterio.open(f'{SRC}/daymet/normals/prcp_mean.tif') as r:
            reproject(rasterio.band(r, 1), m, dst_transform=tf, dst_crs='EPSG:4269', resampling=Resampling.bilinear, src_nodata=r.nodata, dst_nodata=np.nan)
    else:                       # WorldClim: 30 arc-second lattice; nearest cell, summed over the months
        tot = np.zeros((H, W), 'f4')
        fs = sorted(glob.glob(f'{SRC}/worldclim/wc2.1_30s_prec_*.tif')); assert len(fs) == 12, fs
        for f in fs:
            with rasterio.open(f) as r:
                rr = np.clip(((r.transform.f - lat) / -r.transform.e).astype(int), 0, r.height - 1); cc = ((lon - r.transform.c) / r.transform.a).astype(int) % r.width
                r0, r1 = rr.min(), rr.max() + 1
                blk = r.read(1, window=((r0, r1), (0, r.width))).astype('f4')
                if r.nodata is not None: blk[blk == r.nodata] = np.nan
                blk[blk < 0] = np.nan
                tot += blk[(rr - r0)[:, None], cc[None, :]]
        m = tot
    m[~(m > 0)] = np.nan
    return m

def main():
    reg = sys.argv[1]; kind = sys.argv[2] if len(sys.argv) > 2 else 'worldclim'
    TR = [10, 100, 500]
    a0, tf = atlas(reg, 10); H, W = a0.shape
    lon = tf.c + tf.a * (np.arange(W) + .5); lon = np.where(lon > 180, lon - 360, lon); lat = tf.f + tf.e * (np.arange(H) + .5)
    east = lon < 0 if reg == 'ak' else np.ones(W, bool)
    d = netCDF4.Dataset(f'{SRC}/gpex/GPEX.nc'); gl_, go_ = np.asarray(d['lat'][:]), np.asarray(d['lon'][:])
    i = np.where((gl_ > lat.min() - .3) & (gl_ < lat.max() + .3))[0]; j = np.where((go_ > lon[east].min() - .3) & (go_ < lon[east].max() + .3))[0]
    gl, go = gl_[i], go_[j]; tr = list(d['tr'][:]); k = list(d['dur'][:]).index(240)
    g = np.ma.filled(d['gev_estimate'][i[0]:i[-1] + 1, j[0]:j[-1] + 1, k, :], np.nan).astype('f8'); g[~(g > 0)] = np.nan
    m = fine_map(kind, tf, H, W, lon, lat); m[:, ~east] = np.nan
    FI, FJ = np.meshgrid((gl[0] - lat) / 0.1, (lon - go[0]) / 0.1, indexing='ij')
    ci = np.clip(np.rint(FI).astype(int), 0, len(gl) - 1); cj = np.clip(np.rint(FJ).astype(int), 0, len(go) - 1); cell = ci * len(go) + cj; n = len(gl) * len(go)
    def cmean(x, ok):
        s = np.bincount(cell[ok], x[ok], n); c = np.bincount(cell[ok], None, n); return np.where(c > 0, s / np.maximum(c, 1), np.nan), c
    def smooth(cg):
        v = np.where(np.isfinite(cg), cg, 0).reshape(len(gl), len(go)); w = np.isfinite(cg).reshape(len(gl), len(go)).astype('f4')
        a = ndi.map_coordinates(v, [FI, FJ], order=1, mode='nearest'); b = ndi.map_coordinates(w, [FI, FJ], order=1, mode='nearest'); return np.where(b > .5, a / np.maximum(b, 1e-6), np.nan)
    res = {}
    for T in TR:
        a, _ = atlas(reg, T); G = g[:, :, tr.index(T)].ravel()
        ok = np.isfinite(a) & np.isfinite(m); ac, cnt = cmean(a, ok); mc, _ = cmean(m, ok)
        use = (cnt >= 0.8 * 144) & np.isfinite(G); some = (cnt >= 20) & np.isfinite(G)
        if use.sum() < 30: use = some
        rr = np.log(G[use] / ac[use])
        o = dict(cells=int(use.sum()), atlas_p50_mm=float(np.median(ac[use])), gpex_p50_mm=float(np.median(G[use])), ratio_p50=float(np.exp(np.median(rr))), ratio_p10=float(np.exp(np.percentile(rr, 10))), ratio_p90=float(np.exp(np.percentile(rr, 90))), r_log=float(np.corrcoef(np.log(G[use]), np.log(ac[use]))[0, 1]))
        Gs = smooth(np.where(some, G, np.nan)); As = smooth(np.where(some, ac, np.nan)); Ms = smooth(np.where(some, mc, np.nan))
        okf = ok & np.isfinite(Gs) & np.isfinite(As) & np.isfinite(Ms)
        ta = np.log(a[okf] / As[okf]); tm = np.log(m[okf] / Ms[okf])
        v2, _ = cmean(np.where(okf, np.log(np.where(okf, m, 1) / np.where(okf, Ms, 1)) ** 2, 0), okf); sd = np.sqrt(np.maximum(v2, 0))[cell[okf]]
        for name, sel in (('all', np.ones(ta.size, bool)), ('varied', sd > 0.15)):
            if sel.sum() < 100: continue
            o[name] = dict(n=int(sel.sum()), sd_atlas=float(ta[sel].std()), r=float(np.corrcoef(ta[sel], tm[sel])[0, 1]), slope=float(np.polyfit(tm[sel], ta[sel], 1)[0]), **{f'rms_p{p}': float(np.sqrt(np.mean((ta[sel] - p * tm[sel]) ** 2))) for p in (0, 0.5, 1)})
        res[T] = o; print(reg, kind, T, json.dumps(o), flush=True)
    allr = json.load(open(OUT)) if os.path.exists(OUT) else {}
    allr[f'{reg}_{kind}'] = res; json.dump(allr, open(OUT, 'w'), indent=1)

if __name__ == '__main__':
    main()
