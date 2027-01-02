#!/opt/anaconda3/bin/python3
"""Ground without its ice: surface minus IceBoost thickness (so no datum question), and what it does to the demand.
bed.py [site ...] -> tables/bed.json. SCOOPS is rerun on the bed for the same 20 km core."""
import json, sys, glob
from real import *
from shape import demand
from rasterio.warp import reproject, Resampling, transform_bounds
from rasterio.transform import from_origin
TH = HERE.parents[2] / 'data/iceboost/derived/thickness'
_ix = None
def index():
    global _ix
    if _ix is None:
        p = HERE / 'tables/ice_index.json'
        if p.exists(): _ix = json.load(open(p))
        else:
            _ix = []
            for f in sorted(TH.glob('*.tif')):
                with rasterio.open(f) as d: _ix.append([f.name, *transform_bounds(d.crs, 'EPSG:3338', *d.bounds)])
            json.dump(_ix, open(p, 'w'))
    return _ix
def thickness(x0, y1, n, dx):
    """north-up thickness (m) on an EPSG:3338 grid; 0 where IceBoost has no ice."""
    out = np.zeros((n, n), np.float32); T = from_origin(x0, y1, dx, dx); x1, y0 = x0 + n * dx, y1 - n * dx
    for f, l, b, r, t in index():
        if r < x0 or l > x1 or t < y0 or b > y1: continue
        with rasterio.open(TH / f) as d:
            q = np.zeros_like(out); reproject(rasterio.band(d, 1), q, dst_transform=T, dst_crs='EPSG:3338', src_nodata=-9999, dst_nodata=0, resampling=Resampling.bilinear)
        out = np.maximum(out, np.nan_to_num(q))
    return out
if __name__ == '__main__':
    out = {}
    for s in sys.argv[1:]:
        _, dx, p, *_ = load(s); d = rasterio.open(MP / f'vlev_{s}_g7/block.tif'); k = slice(p, -p); n = d.width + 2 * p
        z = W.block_dem(d.transform.c - p * dx, d.transform.f + p * dx, n, n, dx, 256)[::-1].astype(np.float64); ref = scoops_ref(z, dx, workers=6)[0][k, k]     # true placement, so SCOOPS again
        t = thickness(d.transform.c - p * dx, d.transform.f + p * dx, z.shape[0], dx)[::-1]
        g0 = demand(z, dx)[0][k, k]; zb = z - t; g1 = demand(zb, dx)[0][k, k]; r1 = scoops_ref(zb, dx, workers=6)[0][k, k]
        ice = t[k, k] > 20
        o = out[s] = dict(ice=float(ice.mean()), tmax=float(t[k, k].max()), surf=score(g0, ref), bed=score(g1, r1),
                          scoops_mean=[float(ref.mean()), float(r1.mean())], scoops_max=[float(ref.max()), float(r1.max())],
                          ice_mean=[float(ref[ice].mean()), float(r1[ice].mean())] if ice.any() else None, rock_mean=[float(ref[~ice].mean()), float(r1[~ice].mean())])
        print(s, json.dumps({a: (round(b, 3) if isinstance(b, float) else {c: round(v, 3) for c, v in b.items() if c in ('ratio', 'sd_dex', 'r', 'iou')} if isinstance(b, dict) else b) for a, b in o.items()}), flush=True)
    json.dump(out, open(HERE / 'tables/bed.json', 'w'))
