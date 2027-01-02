#!/opt/anaconda3/bin/python3
"""Statewide grids -> overlay archives (z3-10), with scoops/bake_required.py's tiler.  bake.py DIR [demand|logv|slope|kappa]"""
import subprocess, sys
from pathlib import Path
import numpy as np, rasterio
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parent / 'scoops'))
import bake_required as B
SRC = Path(sys.argv[1]); ONLY = sys.argv[2:]; OFF = 100.0                    # values are shifted by OFF, so that the tiler's -1 is free for "no value"
import os
P = os.environ.get('SD_PREFIX', 'sd')                                            # 'sd20' for the phi 20 map
JOBS = dict(demand=(P + '_demand', HERE / 'color_demand.txt', True), logv=(P + '_size', HERE / 'color_size.txt', False),
            slope=(P + '_slope', HERE.parents[1] / 'permafrost/sp_color_slope.txt', False), kappa=(P + '_kappa', HERE / 'color_kappa.txt', False))
def ramp(path, classes):
    t = np.array([[float(x) for x in l.split()] for l in open(path) if l.strip() and l[0] not in '#n']); v, c = t[:, 0], t[:, 1:5]
    if not classes: q = np.linspace(v[0], v[-1], 400); c = np.stack([np.interp(q, v, c[:, k]) for k in range(4)], 1); v = q; v[0] = -OFF + .5
    return v + OFF, np.concatenate([[[0, 0, 0, 0]], c]).round().astype(np.uint8)
for b, (name, path, classes) in JOBS.items():
    if ONLY and b not in ONLY: continue
    tif = SRC / f'{name}.tif'
    with rasterio.open(SRC / f'{b}.vrt') as d:
        p = d.profile; p.update(driver='GTiff', nodata=-1, compress='deflate', predictor=3, tiled=True, blockxsize=512, blockysize=512, BIGTIFF='YES')
        with rasterio.open(tif, 'w', **p) as o:
            for _, w in o.block_windows(1): v = d.read(1, window=w); o.write(np.where(np.isfinite(v), v + OFF, -1).astype(np.float32), 1, window=w)
    B.ramp = lambda r=ramp(path, classes): r
    sys.argv = ['bake', str(tif), name, '10', f'Slope demand: {b}']; B.main(); tif.unlink()
