#!/opt/anaconda3/bin/python3
"""Geometry against SCOOPS on the reference patches (run_refs.sh, tag g7). real.py [site ...]"""
import json, sys, time, glob
import rasterio
from lib import *
def load(site, pad_km=9.0):
    d = rasterio.open(MP / f'vlev_{site}_g7/block.tif'); a = d.read(); dx = d.transform.a; n = a.shape[1]
    p = int(round(pad_km * 1000 / dx)); m = n + 2 * p
    z = W.block_dem(d.transform.c - p * dx, d.transform.f + p * dx, m, m, dx, 256, legacy=True)      # the references predate the placement fix of 2026-12-29
    return z[::-1].astype(np.float64), dx, p, a[0][::-1], a[1][::-1], a[7:11, ::-1]
VARIANTS = {'fixed V, slope': lambda z, dx: geometric(z, dx, curv='none'), 'fixed V, slope+curv': lambda z, dx: geometric(z, dx),
            'footprint, slope': lambda z, dx: footprint_first(z, dx), 'footprint, +across': lambda z, dx: footprint_first(z, dx, curv='across'),
            'footprint, +both': lambda z, dx: footprint_first(z, dx, curv='both'), 'one-line law': lambda z, dx: footprint_first(z, dx, law=True)}
if __name__ == '__main__':
    sites = sys.argv[1:] or sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7')))
    allq = {}
    for s in sites:
        z, dx, p, ref, vol, _ = load(s); k = slice(p, -p)
        for name, fn in VARIANTS.items():
            t = time.time(); g = fn(z, dx)[0][k, k]; t = time.time() - t
            o = allq[f'{s}|{name}'] = dict(score(g, ref), sec=t)
            print(f"{s:18s} {name:20s} ratio {o.get('ratio', 0):.2f} sd {o.get('sd_dex', 0):.3f} r {o.get('r', 0):.3f} in30 {o.get('within30', 0):.2f} iou {o['iou']:.2f} needs {o['needs_s']:.2f}/{o['needs_g']:.2f} max {o.get('max_s', 0):.0f}/{o.get('max_g', 0):.0f} {t:.0f}s", flush=True)
    json.dump(allq, open(HERE / 'tables/real.json', 'w'))
