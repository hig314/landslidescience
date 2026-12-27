#!/usr/bin/env python
"""Fetch one landslide's polygons and an ArcticDEM window around them.

    /opt/anaconda3/bin/python tools/terrain/prefailure/fetch_site.py <slug> [...]

Writes data/prefailure/<slug>/polygons.geojson (EPSG:4326, role = source |
deposit) and dem.tif (EPSG:3338, orthometric metres, RES m pixels), plus
bathy.tif on the same grid when the window holds sea.  The
window is the polygons' bounding box grown by PAD on every side: the pad is
where the intact slopes that set the source's convexity are sampled.

Polygons come from the public site API, so only public records work.  The
DEM is PGC's ArcticDEM mosaic through their ImageServer (the same service
the map's profile tool reads, dem_read.js), resampled by the server.
"""
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_geom
from shapely.geometry import shape

SITE = 'https://landslidescience.org'
IMG = ('https://di-pgc.img.arcgis.com/arcgis/rest/services/'
       'arcticdem_latest/ImageServer/exportImage')
RES = 10.0        # m; scars here are 0.4-2 km across
PAD = 5000.0      # m of surrounding terrain on every side
MAXPX = 4000      # the service refuses more than 4100 rows a request
# NOAA NCEI's mosaic of every DEM they hold; off Alaska that is the Southern
# Alaska Coastal Relief Model (24 arc-seconds, "sea level"), which is rough
# but is seabed where ArcticDEM is only the water surface.
BATHY = ('https://gis.ngdc.noaa.gov/arcgis/rest/services/DEM_mosaics/'
         'DEM_all/ImageServer/exportImage')
OUT = Path(__file__).resolve().parents[3] / 'data' / 'prefailure'


def get(url, timeout=180):
    req = urllib.request.Request(url, headers={'User-Agent': 'prefailure-tool'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_polygons(slug):
    # The slug route redirects to the map with the record id in the hash;
    # urllib drops the fragment, so read the id from the detail the long way.
    req = urllib.request.Request(f'{SITE}/inventory/{slug}/', method='HEAD',
                                 headers={'User-Agent': 'prefailure-tool'})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        urllib.request.build_opener(NoRedirect).open(req, timeout=60)
        raise SystemExit(f'{slug}: no redirect')
    except urllib.error.HTTPError as e:
        loc = e.headers.get('Location', '')
    lid = int(loc.split('id=')[1].split('&')[0])
    det = json.loads(get(f'{SITE}/inventory/api/landslide/{lid}/'))
    lat, lon = float(det['centroid_lat']), float(det['centroid_lon'])
    dlat = 0.5
    dlon = dlat / math.cos(math.radians(lat))
    fc = json.loads(get(f'{SITE}/inventory/api/polygons/?bbox='
                        f'{lon-dlon},{lat-dlat},{lon+dlon},{lat+dlat}'))
    feats = [f for f in fc['features']
             if f['properties'].get('landslide_id') == lid
             or f['properties'].get('id') == lid]
    if not feats:
        raise SystemExit(f'{slug}: no polygons for id {lid}; properties look like '
                         f'{fc["features"][0]["properties"] if fc["features"] else None}')
    others = [f for f in fc['features'] if f not in feats]
    return det, feats, others


def fetch_dem(bounds, path, service=IMG, rule='Height Orthometric'):
    x0, y0, x1, y1 = bounds
    nx, ny = round((x1 - x0) / RES), round((y1 - y0) / RES)
    out = np.full((ny, nx), np.nan, 'float32')
    for r0 in range(0, ny, MAXPX):
        for c0 in range(0, nx, MAXPX):
            h, w = min(MAXPX, ny - r0), min(MAXPX, nx - c0)
            bx0, by1 = x0 + c0 * RES, y1 - r0 * RES
            args = {
                'bbox': f'{bx0},{by1 - h * RES},{bx0 + w * RES},{by1}',
                'bboxSR': 3338, 'imageSR': 3338, 'size': f'{w},{h}',
                'format': 'tiff', 'pixelType': 'F32', 'interpolation': 'RSP_BilinearInterpolation',
                'noData': -9999, 'f': 'image'}
            if rule:
                args['renderingRule'] = json.dumps({'rasterFunction': rule})
            q = urllib.parse.urlencode(args)
            tmp = path.with_suffix(f'.part{r0}_{c0}.tif')
            tmp.write_bytes(get(f'{service}?{q}', timeout=600))
            with rasterio.open(tmp) as ds:
                a = ds.read(1).astype('float32')
            tmp.unlink()
            a[(a <= -9000) | (a > 9000)] = np.nan
            out[r0:r0 + h, c0:c0 + w] = a
    prof = dict(driver='GTiff', height=ny, width=nx, count=1, dtype='float32',
                crs='EPSG:3338', transform=from_origin(x0, y1, RES, RES),
                nodata=np.nan, compress='deflate', predictor=3, tiled=True)
    with rasterio.open(path, 'w', **prof) as ds:
        ds.write(out, 1)
    return out


def main(slug):
    d = OUT / slug
    d.mkdir(parents=True, exist_ok=True)
    det, feats, others = fetch_polygons(slug)
    for f in others:
        f['properties']['role'] = 'other'      # neighbours: kept out of the sampling
    (d / 'polygons.geojson').write_text(json.dumps(
        {'type': 'FeatureCollection', 'features': feats + others}))
    (d / 'record.json').write_text(json.dumps(det, indent=1))
    b = None
    for f in feats:
        g = shape(transform_geom('EPSG:4326', 'EPSG:3338', f['geometry']))
        b = g.bounds if b is None else (min(b[0], g.bounds[0]), min(b[1], g.bounds[1]),
                                        max(b[2], g.bounds[2]), max(b[3], g.bounds[3]))
    snap = lambda v, f: f(v / RES) * RES
    bounds = (snap(b[0] - PAD, math.floor), snap(b[1] - PAD, math.floor),
              snap(b[2] + PAD, math.ceil), snap(b[3] + PAD, math.ceil))
    a = fetch_dem(bounds, d / 'dem.tif')
    # Seabed only where there is sea: ArcticDEM near zero and the relief
    # model below it.  reconstruct.py does the merge; this just stages it.
    bath = d / 'bathy.tif'
    bath.unlink(missing_ok=True)
    sea = ''
    if (np.abs(a) < 2).mean() > 0.01:
        b = fetch_dem(bounds, bath, service=BATHY, rule=None)
        wet = (np.abs(a) < 2) & (b < -1)
        if wet.mean() > 0.005:
            sea = f', sea {100 * wet.mean():.0f}% of window, seabed to {np.nanmin(b[wet]):.0f} m'
        else:
            bath.unlink()
    print(f'{slug}: id {det["id"]}, {len(feats)} polygons '
          f'({[f["properties"].get("role") for f in feats]}), {len(others)} neighbours, '
          f'dem {a.shape[1]}x{a.shape[0]} px, {np.nanmin(a):.0f}-{np.nanmax(a):.0f} m, '
          f'{100 * np.isnan(a).mean():.1f}% empty{sea}')


if __name__ == '__main__':
    for s in sys.argv[1:]:
        main(s)
