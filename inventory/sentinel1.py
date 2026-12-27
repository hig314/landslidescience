"""Sentinel-1 radar by date and place, for the Bracket-in-time panel.

Radar sees through cloud and through the polar night, and C-band passes
through dry snow, so a Sentinel-1 scene can show a deposit on a date when
every optical scene is cloud, darkness or fresh snow. The record starts in
October 2014.

Source: Planetary Computer's `sentinel-1-rtc` (terrain-corrected gamma-nought,
10 m, UTM, tiled GeoTIFFs read by range request with the same anonymous token
as Landsat; tools/glaciers/s1_build/build.py reads the same collection).

THE RENDERING IS FIXED, NOT FITTED TO THE VIEW, unlike the optical chips:
RGB = VV [-20, 0] dB, VH [-25, -5] dB, VV - VH [1, 15] dB, after a 3 x 3 mean
in power to calm the speckle. Those are the ranges of Hig's Earth Engine
timelapses and of s1_build, so a chip looks like the videos, and two dates
toggle against each other without the colours shifting.

COMPARE LIKE WITH LIKE. Each relative orbit looks at the ground from its own
direction, with its own layover and shadow, so a scene is only comparable
with others of the same orbit. The panel shows the orbit ("desc 131") with
every radar scene; it does not enforce it.
"""
from . import landsat

COLLECTION = 'sentinel-1-rtc'
FIRST = '2014-10-03'
RANGES = ((-20.0, 0.0), (-25.0, -5.0), (1.0, 15.0))     # VV, VH, VV - VH, in dB


def scenes(lon, lat, start, end):
    start = max(str(start), FIRST)
    if str(end) < start:
        return []
    feats = landsat.stac_search(landsat.STAC + '/search', {
        'collections': [COLLECTION],
        'intersects': {'type': 'Point', 'coordinates': [float(lon), float(lat)]},
        'datetime': f'{start}T00:00:00Z/{end}T23:59:59Z',
        'limit': 1000, 'fields': landsat._FIELDS})
    return landsat.scene_rows(feats)


def item(scene):
    if not landsat.SCENE_RE.match(scene or ''):
        raise ValueError('not a scene id')
    f = landsat._get(f'{landsat.STAC}/collections/{COLLECTION}/items/{scene}')
    p, a = f.get('properties', {}), f.get('assets', {})
    assets = {b: a[b]['href'] for b in ('vv', 'vh', 'hh', 'hv') if b in a and a[b].get('href')}
    if not assets:
        raise ValueError('that scene has no backscatter bands')
    return {'scene': f['id'], 'collection': COLLECTION,
            'datetime': p.get('datetime', ''), 'date': (p.get('datetime') or '')[:10],
            'platform': p.get('platform'), 'cloud_cover': None,
            'orbit': landsat.orbit_label(p), 'assets': assets}


def band_names(assets):
    """Co-polarised first, cross-polarised second (the same again if there is
    only one: most of Alaska is VV + VH, some early scenes a single band)."""
    co = 'vv' if 'vv' in assets else ('hh' if 'hh' in assets else next(iter(assets)))
    cross = 'vh' if 'vh' in assets else ('hv' if 'hv' in assets else co)
    return [co, cross]


def read_db(assets, lon, lat, half_m, max_px=None):
    """-> (stack[3, y, x] in dB: co, cross, co - cross; valid mask; crs; transform)."""
    import numpy as np
    names = band_names(assets)
    arr, crs, tr = landsat.read_window([landsat.sign(assets[n]) for n in names],
                                       lon, lat, half_m, max_px=max_px)
    arr = arr.astype('f4')
    valid = np.isfinite(arr[0]) & (arr[0] > 0)
    out = []
    for band in arr:
        p = np.where(np.isfinite(band) & (band > 0), band, 0.0)
        # 3 x 3 mean in power, edges by reflection: speckle is multiplicative
        q = np.pad(p, 1, mode='edge')
        m = sum(q[i:i + p.shape[0], j:j + p.shape[1]] for i in range(3) for j in range(3)) / 9.0
        out.append(10.0 * np.log10(np.maximum(m, 1e-6)))
    out.append(out[0] - out[1])
    return np.stack(out), valid, crs, tr


def composite(db, valid):
    """The fixed RGB. A single-band scene (co == cross) comes out grey."""
    import numpy as np
    single = not np.any(db[2])
    rgb = np.zeros((3,) + db.shape[1:], 'uint8')
    for i, (lo, hi) in enumerate(RANGES):
        band, (lo, hi) = (db[0], RANGES[0]) if single else (db[i], (lo, hi))
        rgb[i] = np.where(valid, 1 + 254 * np.clip((band - lo) / (hi - lo), 0, 1), 0)
    return rgb


def fetch_window(ref, lon, lat, half_m, out_tif):
    """A row's linkage -> an 8-bit RGB GeoTIFF, which the baker passes through
    untouched (no stretch of its own), so the layer matches the chip."""
    import rasterio
    from rasterio.enums import ColorInterp
    db, valid, crs, tr = read_db(ref['assets'], lon, lat, half_m)
    if not valid.any():
        raise ValueError('window is entirely empty -- off the scene edge?')
    rgb = composite(db, valid)
    with rasterio.open(out_tif, 'w', driver='GTiff', count=3, height=rgb.shape[1],
                       width=rgb.shape[2], transform=tr, crs=crs, dtype='uint8',
                       compress='deflate', nodata=0, photometric='RGB') as d:
        d.write(rgb)
        d.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue]
    return out_tif
