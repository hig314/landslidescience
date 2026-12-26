#!/usr/bin/env python
"""Independent checks on reconstruct.py's volumes.  Run after it:

    /opt/anaconda3/bin/python tools/terrain/prefailure/check_volumes.py <slug> [...]

Each check goes by a different route from the code it tests.
"""
import json
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_geom
from scipy import ndimage as ndi
from shapely.geometry import shape, Point
from shapely.ops import unary_union
from shapely.prepared import prep

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reconstruct as R


def main(slug):
    d = R.OUT / slug
    st = json.loads((d / 'stats.json').read_text())
    run = [r for r in st['runs'] if r['quantile'] == st['chosen_quantile']][0]
    with rasterio.open(d / 'dem.tif') as ds:
        z = ds.read(1).astype('float64'); tf = ds.transform; crs = ds.crs
    pre = rasterio.open(d / 'pre.tif').read(1).astype('float64')
    top = rasterio.open(d / 'top.tif').read(1).astype('float64')
    if (d / 'bathy.tif').exists():
        bt = rasterio.open(d / 'bathy.tif').read(1).astype('float64')
        z = np.where((np.abs(z) < 2) & (bt < -1), np.minimum(z, bt), z)
    print(f'== {slug}')
    # 1. Grid: is a pixel what the code thinks it is?
    print(f'  grid {crs.to_string()} pixel {tf.a:g} x {-tf.e:g} m')
    fc = json.loads((d / 'polygons.geojson').read_text())
    g = {r: unary_union([shape(transform_geom('EPSG:4326', 'EPSG:3338', f['geometry']))
                         for f in fc['features'] if f['properties'].get('role') == r])
         for r in ('source', 'deposit')}
    rec = json.loads((d / 'record.json').read_text())
    print(f'  source area: polygon {g["source"].area/1e6:.3f} km2, inventory '
          f'{float(rec["area_source"])/1e6:.3f}, raster {st["source_area_m2"]/1e6:.3f}')
    # 2. Volumes again from the written rasters, membership by point-in-polygon
    #    on cell centres (not rasterize), no clamps assumed.
    r, c = np.nonzero(np.abs(pre - z) > 1e-6)
    sl = (slice(r.min() - 5, r.max() + 6), slice(c.min() - 5, c.max() + 6))
    yy, xx = np.mgrid[sl]
    X = tf.c + (xx + 0.5) * tf.a; Y = tf.f + (yy + 0.5) * tf.e
    ps, pd_ = prep(g['source']), prep(g['deposit'])
    inS = np.array([ps.contains(Point(x, y)) for x, y in zip(X.ravel(), Y.ravel())]).reshape(X.shape)
    inD = np.array([pd_.contains(Point(x, y)) for x, y in zip(X.ravel(), Y.ravel())]).reshape(X.shape) & ~inS
    dz = (pre - z)[sl]; cell = tf.a * -tf.e
    thick = rasterio.open(d / 'thickness.tif').read(1).astype('float64')[sl]
    vs = dz[inS].sum() * cell
    # Draped lower scar: deposit cells where the pre-failure surface stands
    # above the deposit's base by more than its thickness, i.e. above its top.
    base = top[sl] - thick
    drape = inD & (pre[sl] > top[sl] + 1e-6) & (top[sl] - z[sl] < 0.01)
    vdr = (pre[sl] - base)[drape].sum() * cell
    vd = thick[inD].sum() * cell
    # Deposit cells within the grown rim of the source belong to the source
    # in the solve and carry no thickness; they are not holes.
    from scipy import ndimage as ndi
    rim = ndi.distance_transform_edt(~inS) * tf.a <= st['params']['buffer_m'] + tf.a
    holes = inD & ~rim & (thick <= 0)
    print(f'  deposit cells with no thickness: {int(holes.sum())} beyond the source rim '
          f'({int((inD & rim & (thick <= 0)).sum())} inside it)')
    print(f'  source volume inside the polygon: recomputed {vs/1e6:.1f} Mm3, reported '
          f'{run["source_volume_in_polygon_m3"]/1e6:.1f}   (negative cells: {(dz[inS] < -0.01).sum()})')
    print(f'  draped lower scar: recomputed {vdr/1e6:.1f}, reported {run["source_volume_draped_m3"]/1e6:.1f}')
    print(f'  deposit volume: recomputed {vd/1e6:.1f}, reported {run["deposit_volume_m3"]/1e6:.1f}')
    # 3. What lies outside both masks or on the wrong side of the rule.
    changed = np.abs(dz) > 1e-6
    ring = changed & ~inS & ~inD
    print(f'  change outside both polygons (the 30 m grown rim): '
          f'+{np.clip(dz,0,None)[ring].sum()*cell/1e6:.1f} / -{np.clip(-dz,0,None)[ring].sum()*cell/1e6:.1f} Mm3')
    return z, pre, top, inS, inD, sl, st, tf


if __name__ == '__main__':
    for s in sys.argv[1:]:
        main(s)
