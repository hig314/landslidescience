#!/opt/anaconda3/bin/python3
"""Can GPEX (0.1 deg) be taken to about 1 km with a mean-annual-precipitation
pattern? Test in Alaska against NOAA Atlas 14 Vol. 7 (30 arc-second, stations +
PRISM sqrt(MAP)); the fine MAP used here is Daymet's 1 km normal, not PRISM's.

  p = 0    smooth interpolation only
  p = 0.5  GPEX * (MAP_fine / MAP_cell)^0.5
  p = 1    GPEX * (MAP_fine / MAP_cell)

Two questions kept apart: (a) does GPEX agree with Atlas 14 at GPEX's own
scale; (b) does the pattern added inside a GPEX cell resemble Atlas 14's.
Nothing is fitted to Atlas 14.   Output: tools/climate/gpex_ak_test.json
"""
import json, os, sys, zipfile, numpy as np, rasterio
from rasterio.warp import reproject, Resampling
from scipy import ndimage as ndi
SRC = '/Volumes/Nunatak/climate_src'
OUT = os.path.dirname(os.path.abspath(__file__))
TR = [10, 50, 100, 500]

def gpex():
    f = f'{SRC}/gpex/ak_subset.npz'
    if os.path.exists(f):
        return dict(np.load(f))
    import netCDF4
    d = netCDF4.Dataset(f'{SRC}/gpex/GPEX.nc')      # the server's OPeNDAP subsetting fails on these variables
    lat, lon = d['lat'][:], d['lon'][:]
    i = np.where((lat > 50) & (lat < 72.5))[0]; j = np.where((lon > -180) & (lon < -128))[0]
    tr = list(d['tr'][:]); dur = list(d['dur'][:]); k = dur.index(240)
    o = dict(lat=np.asarray(lat[i]), lon=np.asarray(lon[j]), tr=np.asarray(tr))
    for v in ('mev_estimate', 'gev_estimate'):
        o[v] = np.ma.filled(d[v][i[0]:i[-1] + 1, j[0]:j[-1] + 1, k, :], np.nan).astype('f4')
    np.savez_compressed(f, **o)
    return o

def atlas(T):
    z = f'{SRC}/atlas14_ak/ak{T}yr10da.zip'
    asc = f'{SRC}/atlas14_ak/ak{T}yr10da.asc'
    if not os.path.exists(asc):
        zipfile.ZipFile(z).extractall(f'{SRC}/atlas14_ak')
    with rasterio.open(asc) as r:
        a = r.read(1).astype('f4'); a[a == r.nodata] = np.nan; a[a < 0] = np.nan
        return a, r.transform, r.crs or 'EPSG:4269'

def main():
    g = gpex()
    a0, tf, crs = atlas(TR[0])
    H, W = a0.shape
    print('atlas grid', H, W, tf.a, tf.e, tf.c, tf.f, 'raw p50', np.nanmedian(a0), file=sys.stderr)
    # fine MAP on the atlas grid
    with rasterio.open(f'{SRC}/daymet/normals/prcp_mean.tif') as r:
        m = np.full((H, W), np.nan, 'f4')
        reproject(rasterio.band(r, 1), m, dst_transform=tf, dst_crs='EPSG:4269', resampling=Resampling.bilinear,
                  src_nodata=r.nodata, dst_nodata=np.nan)
    m[m <= 0] = np.nan
    # atlas cell centres -> fractional GPEX index
    lon = tf.c + tf.a * (np.arange(W) + .5)
    lon = np.where(lon > 180, lon - 360, lon)        # the Atlas grid runs 172 E to 237 E
    west = lon > 0                                   # west of the date line: outside the GPEX slice read here
    lat = tf.f + tf.e * (np.arange(H) + .5)
    gl, go = g['lat'], g['lon']
    fi = np.interp(lat, gl[::-1], np.arange(len(gl))[::-1]); fj = np.interp(lon, go, np.arange(len(go)))
    FI, FJ = np.meshgrid(fi, fj, indexing='ij')
    m[:, west] = np.nan
    ci = np.clip(np.rint(FI).astype(int), 0, len(gl) - 1); cj = np.clip(np.rint(FJ).astype(int), 0, len(go) - 1)
    cell = ci * len(go) + cj
    n = len(gl) * len(go)
    def cmean(x, ok):
        s = np.bincount(cell[ok], x[ok], n); c = np.bincount(cell[ok], None, n)
        return np.where(c > 0, s / np.maximum(c, 1), np.nan), c
    def smooth(cg):           # coarse grid -> fine, bilinear, nan-aware
        v = np.where(np.isfinite(cg), cg, 0).reshape(len(gl), len(go)); w = np.isfinite(cg).reshape(len(gl), len(go)).astype('f4')
        a = ndi.map_coordinates(v, [FI, FJ], order=1); b = ndi.map_coordinates(w, [FI, FJ], order=1)
        return np.where(b > .5, a / np.maximum(b, 1e-6), np.nan)
    res = {}
    for T in TR:
        a, _, _ = atlas(T)
        a = a * 25.4 / 1000.0          # thousandths of an inch -> mm
        k = list(g['tr']).index(T)
        out = {}
        for dist in ('mev_estimate', 'gev_estimate'):
            G = g[dist][:, :, k].ravel()
            ok = np.isfinite(a) & np.isfinite(m)
            ac, cnt = cmean(a, ok); mc, _ = cmean(m, ok)
            full = cnt >= 0.8 * 144                  # 12 x 12 Atlas cells in a GPEX cell: mostly land
            some = (cnt >= 20) & np.isfinite(G) & (G > 0)
            use = full & np.isfinite(G) & (G > 0)
            rr = np.log(G[use] / ac[use])
            out[dist] = dict(cells=int(use.sum()), median_ratio=float(np.exp(np.median(rr))),
                             p10=float(np.exp(np.percentile(rr, 10))), p90=float(np.exp(np.percentile(rr, 90))),
                             r_log=float(np.corrcoef(np.log(G[use]), np.log(ac[use]))[0, 1]))
            if dist != 'mev_estimate':
                continue
            # (b) pattern inside cells: anomaly of each fine cell from its smoothed coarse field
            Gs = smooth(np.where(some, G, np.nan)); As = smooth(np.where(some, ac, np.nan)); Ms = smooth(np.where(some, mc, np.nan))
            okf = ok & np.isfinite(Gs) & np.isfinite(As) & np.isfinite(Ms)
            ta = np.log(a[okf] / As[okf]); tm = np.log(m[okf] / Ms[okf])
            # relief class by spread of MAP inside the cell
            sd = np.sqrt(np.maximum(cmean(np.where(okf, np.log(np.where(okf, m, 1) / np.where(okf, Ms, 1)), 0) ** 2, okf)[0], 0))[cell[okf]]
            pat = {}
            for name, sel in (('all', np.ones(ta.size, bool)), ('varied', sd > 0.15), ('smooth', sd <= 0.15)):
                d = dict(n=int(sel.sum()), sd_atlas=float(ta[sel].std()), r=float(np.corrcoef(ta[sel], tm[sel])[0, 1]),
                         slope=float(np.polyfit(tm[sel], ta[sel], 1)[0]))
                for p in (0, 0.5, 1):
                    d[f'rms_p{p}'] = float(np.sqrt(np.mean((ta[sel] - p * tm[sel]) ** 2)))
                pat[name] = d
            out['pattern'] = pat
            # total error against Atlas 14 at 1 km, GPEX bias included
            tot = {}
            for p in (0, 0.5, 1):
                e = np.log(Gs[okf] * (m[okf] / Ms[okf]) ** p / a[okf])
                tot[f'p{p}'] = dict(rms=float(np.sqrt(np.mean(e ** 2))), median=float(np.exp(np.median(e))))
            out['total'] = tot
        res[T] = out
        print(T, json.dumps(out), file=sys.stderr)
    json.dump(res, open(f'{OUT}/gpex_ak_test.json', 'w'), indent=1)

if __name__ == '__main__':
    main()
