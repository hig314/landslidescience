#!/opt/anaconda3/bin/python3
"""Bake ArcticDEM minus 3DEP (Mapterhorn), with the horizontal misfit between
the two removed. Piloted on Kenai to Prince William Sound, then run for all of
Alaska (2026-12-17).

The live rows (inventory/static/inventory/js/dem_diff.js) subtract in the
browser from PGC's image service and Mapterhorn's tiles; they are faithful
only from zoom 11 inward (PGC's service samples, it does not average) and fit
the shift tile by tile. This does the same subtraction once, on the z12 grid
(512 px tiles, about 9.5 m at 60 N), with one smooth shift field for the whole
region, and averages it out to z3.

  ArcticDEM   PGC's v4.1 10 m mosaic, public COGs, streamed (/vsicurl), never
              downloaded: s3://pgc-opendata-dems/arcticdem/mosaics/v4.1/10m/.
              100 km tiles in EPSG:3413 named <row>_<col>, origin -4,000,000 m.
              Ellipsoidal heights -> NAVD88 as tools/build_dem_datum_ak.py has
              it (h + dh - GEOID12B). `datamask` 0 = PGC's fill = void here.
  3DEP        Mapterhorn z12 terrarium tiles already on Nunatak (the slope
              bake's), sea = 0 m.
  ice         permafrost_src/glaciers outline: kept out of the shift fit,
              because thinning that grows down-glacier reads as a shift.

Stages (each resumable; the unit is a z10 tile = 4 x 4 z12 tiles = 2048 px):
  fetch    R, A, ice per chunk -> W/cache/<x>_<y>/*.npy
  fit      A - R = sx dR/dx + sy dR/dy + k per 128 px block (1.2 km), ground
           over 12 degrees, off ice, refitted dropping residuals beyond three
           scaled median deviations; the block field is median-filtered,
           filled and smoothed; then once more on what is left -> W/shift.npz
  apply    R moved by the field, subtracted; z12, z11, z10 value tiles
  pyramid  z9 .. z5, each the mean of its four children (of VALUES)
  pack     W/tiles -> <dest>/<name>.pmtiles

Value tiles (PNG): R,G = round(metres * 10) + 32768, big-endian; alpha 0 = no
data; blue 255 = land where ArcticDEM is void. The browser colours them, so
the range is not baked in.

    bake_demdiff.py --stage all --workers 6                              # Alaska
    bake_demdiff.py --stage all --bounds -152 59.2 -146 62.2 --work <dir> --name dem_diff_pilot   # a region
"""
import argparse, json, math, os, subprocess, sys, time
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault('GDAL_DISABLE_READDIR_ON_OPEN', 'EMPTY_DIR')
os.environ.setdefault('CPL_VSIL_CURL_ALLOWED_EXTENSIONS', '.tif')
os.environ.setdefault('GDAL_HTTP_MERGE_CONSECUTIVE_RANGES', 'YES')
os.environ.setdefault('GDAL_HTTP_MAX_RETRY', '5')
os.environ.setdefault('GDAL_HTTP_RETRY_DELAY', '3')
os.environ.setdefault('GDAL_CACHEMAX', '256')
os.environ.setdefault('VSI_CACHE', 'TRUE')

import cv2
import numpy as np
import rasterio
from PIL import Image
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.warp import reproject, Resampling, transform as warp_transform, transform_geom
from scipy.ndimage import gaussian_filter, map_coordinates

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_dem_datum_ak as DATUM                                  # noqa: E402

SRC = Path('/Volumes/Nunatak/terrain_src/mapterhorn/12')
ICE = Path('/Volumes/Nunatak/permafrost_src/glaciers/AK_2020_overall_glacier_covered_area.shp')
PGC = 'https://pgc-opendata-dems.s3.us-west-2.amazonaws.com/arcticdem/mosaics/v4.1/10m/'
GDALBUILDVRT = '/opt/homebrew/bin/gdalbuildvrt'
Z, TILE, CH = 12, 512, 4                 # chunk = CH x CH z12 tiles = one z10 tile
N = TILE * CH                            # 2048
BLK = 128                                # fit block, px (1.2 km at 60 N)
NB = N // BLK                            # 16 blocks a chunk side
ZC = Z - 2                               # the chunk's own zoom
WORLD = 2 * math.pi * 6378137
RES = WORLD / (2 ** Z * TILE)            # z12 pixel, mercator metres
MIN_SLOPE = math.tan(math.radians(12))
VOID = -np.inf
W = None                                 # work directory, set in main (and in each worker)


def say(*a):
    print(f"[{time.strftime('%F %T')}]", *a, flush=True)


# ---- geometry ---------------------------------------------------------------
def chunk_origin(cx, cy):                # mercator x of the left edge, y of the top edge
    # cx counts on past the antimeridian (the western Aleutians are cx < 0, so
    # the shift field is one piece); the ground is where cx mod 2^ZC puts it.
    s = WORLD / 2 ** ZC
    return -WORLD / 2 + (cx % 2 ** ZC) * s, WORLD / 2 - cy * s


def chunks_on_disk():
    """Every chunk with a Mapterhorn tile on Nunatak (the slope bake's coverage: Alaska + 3 km)."""
    n = 2 ** Z; out = set()
    for d in SRC.iterdir():
        if d.name.isdigit():
            x = int(d.name); ux = x - n if x >= n // 2 else x
            out.update((ux // CH, int(f.stem) // CH) for f in d.glob('*.webp'))
    return sorted(out, key=lambda c: (c[1], c[0]))


def chunks_for(bounds):
    lo0, la0, lo1, la1 = bounds
    n = 2 ** ZC
    fx = lambda lon: (lon + 180) / 360 * n
    fy = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return [(x, y) for y in range(int(fy(la1)), int(fy(la0)) + 1) for x in range(int(fx(lo0)), int(fx(lo1)) + 1)]


def row_metres(cy):                      # ground metres a pixel, per row of the chunk
    _, y1 = chunk_origin(0, cy)
    ym = y1 - (np.arange(N) + 0.5) * RES
    lat = np.arctan(np.sinh(ym / 6378137))
    return (RES * np.cos(lat)).astype(np.float32)


def cdir(cx, cy):
    return W / 'cache' / f'{cx}_{cy}'


# ---- fetch --------------------------------------------------------------------
def read_reference(cx, cy):
    R = np.zeros((N, N), np.float32)     # absent tile = open sea = 0 m
    n = 2 ** Z
    for j in range(CH):
        for i in range(CH):
            p = SRC / str((cx * CH + i) % n) / f'{cy * CH + j}.webp'
            if not p.exists():
                continue
            with rasterio.open(p) as t:
                a = t.read().astype(np.float32)
            if a.shape[1:] != (TILE, TILE):
                raise RuntimeError(f'{p}: {a.shape}')
            R[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = a[0] * 256 + a[1] + a[2] / 256 - 32768
    return R


def pgc_tiles():
    """Names of the 10 m mosaic tiles PGC publishes (the bucket's own listing)."""
    import re, urllib.parse, urllib.request
    base = 'https://pgc-opendata-dems.s3.us-west-2.amazonaws.com/?list-type=2&prefix=arcticdem/mosaics/v4.1/10m/&delimiter=/&max-keys=1000'
    names, tok = set(), None
    while True:
        u = base + ('&continuation-token=' + urllib.parse.quote(tok, safe='') if tok else '')
        t = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'dem-bake'}), timeout=60).read().decode()
        names |= set(re.findall(r'10m/(\d\d_\d\d)/', t))
        m = re.search(r'<NextContinuationToken>([^<]*)', t)
        if not m:
            return names
        tok = m.group(1)


def build_vrts(todo):
    """The ArcticDEM tiles the chunks touch, as two VRTs of remote COGs."""
    out = W / 'adem_dem.vrt', W / 'adem_mask.vrt'
    if all(p.exists() for p in out):
        return
    want = set(); g = np.linspace(0, 1, 5)
    for cx, cy in todo:
        x0, y1 = chunk_origin(cx, cy)
        mx, my = np.meshgrid(x0 + g * N * RES, y1 - g * N * RES)
        x, y = warp_transform('EPSG:3857', 'EPSG:3413', mx.ravel().tolist(), my.ravel().tolist())
        for r in range(int((min(y) - 1000 + 4e6) // 1e5) + 1, int((max(y) + 1000 + 4e6) // 1e5) + 2):
            for c in range(int((min(x) - 1000 + 4e6) // 1e5) + 1, int((max(x) + 1000 + 4e6) // 1e5) + 2):
                want.add((r, c))
    listed = pgc_tiles()
    dem, mask = [], []
    for r, c in sorted(want):
        name = f'{r:02d}_{c:02d}'
        if name not in listed:
            continue
        u = f'/vsicurl/{PGC}{name}/{name}_10m_v4.1_'
        with rasterio.open(u + 'dem.tif') as s:
            # inside the square the name stands for (a tile at the mosaic's edge is cropped, 46_07 is half)
            x0, y0 = -4e6 + (c - 1) * 1e5 - 100, -4e6 + (r - 1) * 1e5 - 100
            b = s.bounds
            ok = b.left >= x0 - 1 and b.bottom >= y0 - 1 and b.right <= x0 + 1e5 + 201 and b.top <= y0 + 1e5 + 201
        if not ok:
            raise RuntimeError(f'{name}: not where the grid rule puts it')
        dem.append(u + 'dem.tif'); mask.append(u + 'datamask.tif')
    say(f'ArcticDEM tiles: {len(dem)} of {len(want)} squares the chunks touch (the rest are sea or outside the mosaic)')
    for p, urls in zip(out, (dem, mask)):
        lst = p.with_suffix('.txt'); lst.write_text('\n'.join(urls) + '\n')
        subprocess.run([GDALBUILDVRT, '-q', '-input_file_list', str(lst), str(p)], check=True,
                       env={**os.environ, 'PATH': '/opt/homebrew/bin:' + os.environ['PATH']})


_ice = None
def ice_shapes():
    global _ice
    if _ice is None:
        import fiona
        from shapely.geometry import shape
        from shapely.strtree import STRtree
        with fiona.open(ICE) as f:
            crs = f.crs_wkt
            geoms = [shape(transform_geom(crs, 'EPSG:3857', r['geometry'])) for r in f if r['geometry']]
        geoms = [g if g.is_valid else g.buffer(0) for g in geoms]
        _ice = (geoms, STRtree(geoms))
    return _ice


def to_navd88(A, cx, cy):
    """Ellipsoidal (ITRF) -> NAVD88, from a 9 x 9 grid of corrections (it is smooth)."""
    x0, y1 = chunk_origin(cx, cy)
    g = np.linspace(0, 1, 9)
    mx, my = np.meshgrid(x0 + g * N * RES, y1 - g * N * RES)
    lon, lat = warp_transform('EPSG:3857', 'EPSG:4326', mx.ravel().tolist(), my.ravel().tolist())
    lon, lat = np.array(lon), np.array(lat)
    n12 = DATUM.grid_at(f'{DATUM.PROJ}/us_noaa_g2012ba0.tif', lon, lat, True)
    corr = (DATUM.dh_itrf(lon, lat) - n12).reshape(9, 9)
    if not np.isfinite(corr).all():
        return None                      # off GEOID12B: not Alaska
    rr, cc = np.meshgrid((np.arange(N) + 0.5) / N * 8, (np.arange(N) + 0.5) / N * 8, indexing='ij')
    return A + map_coordinates(corr, [rr, cc], order=1, mode='nearest').astype(np.float32)


def fetch_chunk(arg):
    try:
        return _fetch_chunk(arg)
    except Exception as e:               # a dropped connection: the chunk is left for the next pass
        return arg, f'error: {type(e).__name__}: {str(e)[:120]}'


def _fetch_chunk(arg):
    cx, cy = arg
    d = cdir(cx, cy)
    if (d / 'done').exists() or (d / 'empty').exists():
        return arg, 'kept'
    d.mkdir(parents=True, exist_ok=True)
    R = read_reference(cx, cy)
    if not (R > 0).any():
        (d / 'empty').write_text('no land in Mapterhorn\n'); return arg, 'sea'
    x0, y1 = chunk_origin(cx, cy)
    T = Affine(RES, 0, x0, 0, -RES, y1)
    A = np.full((N, N), np.nan, np.float32)
    M = np.zeros((N, N), np.uint8)
    with rasterio.open(W / 'adem_dem.vrt') as s:
        reproject(rasterio.band(s, 1), A, dst_transform=T, dst_crs='EPSG:3857', resampling=Resampling.bilinear,
                  src_nodata=-9999, dst_nodata=np.nan, init_dest_nodata=True)
    with rasterio.open(W / 'adem_mask.vrt') as s:
        reproject(rasterio.band(s, 1), M, dst_transform=T, dst_crs='EPSG:3857', resampling=Resampling.nearest,
                  src_nodata=None, dst_nodata=0)
    A[(M == 0) | (A < -1000)] = np.nan
    A = to_navd88(A, cx, cy)
    if A is None or not np.isfinite(A).any():
        (d / 'empty').write_text('no ArcticDEM data, or outside GEOID12B\n'); return arg, 'no-adem'
    geoms, tree = ice_shapes()
    from shapely.geometry import box
    hit = [geoms[i] for i in tree.query(box(x0, y1 - N * RES, x0 + N * RES, y1))]
    ice = rasterize(hit, out_shape=(N, N), transform=T, fill=0, default_value=1, dtype='uint8') if hit else np.zeros((N, N), np.uint8)
    np.save(d / 'R.npy', R); np.save(d / 'A.npy', A.astype(np.float32)); np.save(d / 'ice.npy', ice)
    (d / 'done').write_text(time.strftime('%F %T\n'))
    return arg, 'ok'


# ---- the shift ----------------------------------------------------------------
def have(cx, cy):
    return (cdir(cx, cy) / 'done').exists()


def padded_reference(cx, cy, pad):
    """R with `pad` pixels of its neighbours around it (edge repeated where there is none)."""
    out = np.empty((N + 2 * pad, N + 2 * pad), np.float32)
    R = np.load(cdir(cx, cy) / 'R.npy', mmap_mode='r')
    out[pad:-pad, pad:-pad] = R
    out[:pad, pad:-pad] = R[:1]; out[-pad:, pad:-pad] = R[-1:]
    out[:, :pad] = out[:, pad:pad + 1]; out[:, -pad:] = out[:, -pad - 1:-pad]
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dx or dy) and have(cx + dx, cy + dy):
                Q = np.load(cdir(cx + dx, cy + dy) / 'R.npy', mmap_mode='r')
                ys = slice(0, pad) if dy < 0 else slice(pad, pad + N) if dy == 0 else slice(pad + N, N + 2 * pad)
                xs = slice(0, pad) if dx < 0 else slice(pad, pad + N) if dx == 0 else slice(pad + N, N + 2 * pad)
                qy = slice(N - pad, N) if dy < 0 else slice(0, N) if dy == 0 else slice(0, pad)
                qx = slice(N - pad, N) if dx < 0 else slice(0, N) if dx == 0 else slice(0, pad)
                out[ys, xs] = Q[qy, qx]
    return out


def pixel_field(field, cx, cy, origin):
    """The block field (sx, sy), read bilinearly at every pixel of a chunk."""
    bx0 = (cx - origin[0]) * NB; by0 = (cy - origin[1]) * NB
    c = ((np.arange(N) + 0.5) / BLK - 0.5 + bx0).astype(np.float32)
    r = ((np.arange(N) + 0.5) / BLK - 0.5 + by0).astype(np.float32)
    mc, mr = np.meshgrid(c, r)
    return [cv2.remap(f.astype(np.float32), mc, mr, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) for f in field]


def moved_reference(cx, cy, field, origin, pad=8):
    """R read at (c + sx, r + sy). NaN where a sample touches sea."""
    P = padded_reference(cx, cy, pad)
    if field is None:
        R = P[pad:-pad, pad:-pad].copy(); R[R <= 0] = np.nan; return R
    sx, sy = pixel_field(field, cx, cy, origin)
    mc, mr = np.meshgrid(np.arange(N, dtype=np.float32) + pad, np.arange(N, dtype=np.float32) + pad)
    land = (P > 0).astype(np.float32)
    Rm = cv2.remap(P, mc + sx, mr + sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    lm = cv2.remap(land, mc + sx, mr + sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    Rm[lm < 0.999] = np.nan
    return Rm


def blocks(a):                           # (N, N) -> (NB, NB, BLK*BLK)
    return a.reshape(NB, BLK, NB, BLK).transpose(0, 2, 1, 3).reshape(NB, NB, BLK * BLK)


def fit_chunk(arg):
    """Per-block (sx, sy, k, n, nmad) of A against R (moved by `field` if given)."""
    cx, cy, field, origin = arg
    if field is not None:
        field = np.load(field, mmap_mode='r')
    A = np.load(cdir(cx, cy) / 'A.npy'); ice = np.load(cdir(cx, cy) / 'ice.npy')
    R = moved_reference(cx, cy, field, origin)
    gx = np.full((N, N), np.nan, np.float32); gy = np.full((N, N), np.nan, np.float32)
    gx[:, 1:-1] = (R[:, 2:] - R[:, :-2]) / 2
    gy[1:-1, :] = (R[2:, :] - R[:-2, :]) / 2
    d = A - R
    pxm = row_metres(cy)[:, None]
    ok = np.isfinite(d) & np.isfinite(gx) & np.isfinite(gy) & (ice == 0) & (gx * gx + gy * gy >= (MIN_SLOPE * pxm) ** 2)
    gx = np.nan_to_num(gx); gy = np.nan_to_num(gy); d = np.nan_to_num(d)
    bgx, bgy, bd = blocks(gx).astype(np.float64), blocks(gy).astype(np.float64), blocks(d).astype(np.float64)
    bok = blocks(ok)
    p = np.zeros((NB, NB, 3)); nmad = np.full((NB, NB), np.nan); cnt = np.zeros((NB, NB), int)
    for it in range(5):
        w = bok.astype(np.float64)
        cnt = bok.sum(-1)
        m = np.empty((NB, NB, 3, 3)); v = np.empty((NB, NB, 3))
        cols = (bgx, bgy, np.ones_like(bgx))
        for i in range(3):
            v[..., i] = (w * cols[i] * bd).sum(-1)
            for j in range(3):
                m[..., i, j] = (w * cols[i] * cols[j]).sum(-1)
        good = (cnt >= 300) & (np.abs(np.linalg.det(m)) > 1e-6)
        m[~good] = np.eye(3)
        p = np.linalg.solve(m, v[..., None])[..., 0]
        p[~good] = 0
        e = bd - p[..., 0:1] * bgx - p[..., 1:2] * bgy - p[..., 2:3]
        e[~bok] = np.nan
        with np.errstate(all='ignore'):
            med = np.nanmedian(e, -1, keepdims=True)
            nmad = 1.4826 * np.nanmedian(np.abs(e - med), -1)
        bok = bok & (np.abs(e - med) < 3 * np.maximum(nmad, 0.3)[..., None])
    p[~good] = np.nan
    return (cx, cy), p[..., 0], p[..., 1], p[..., 2], np.where(good, cnt, 0), nmad


def smooth_field(sx, sy, n, nmad, win=5, soft=1.0):
    """Block estimates -> a field defined everywhere: drop the unbelievable,
    5 x 5 median, fill from neighbours, soften. Far from any estimate: no shift."""
    ok = (n >= 300) & np.isfinite(sx) & np.isfinite(sy) & (np.hypot(sx, sy) < 3) & (nmad < 6)
    out = []
    for s in (sx, sy):
        a = np.where(ok, s, np.nan)
        pad = np.pad(a, win // 2, constant_values=np.nan)
        st = np.stack([pad[i:i + a.shape[0], j:j + a.shape[1]] for i in range(win) for j in range(win)])
        with np.errstate(all='ignore'):
            med = np.nanmedian(st, 0)
        med[np.isfinite(st).sum(0) < 3] = np.nan
        w = np.isfinite(med).astype(np.float64)
        num = gaussian_filter(np.nan_to_num(med), 2.5, mode='nearest'); den = gaussian_filter(w, 2.5, mode='nearest')
        fill = np.where(den > 0.02, num / np.maximum(den, 1e-9), 0.0)
        f = np.where(np.isfinite(med), med, fill)
        out.append((gaussian_filter(f, soft, mode='nearest') if soft > 0 else f).astype(np.float32))
    return out, ok


def stage_fit(todo, workers, win=5, soft=1.0, rounds=2):
    live = [c for c in todo if have(*c)]
    xs = [c[0] for c in live]; ys = [c[1] for c in live]
    origin = (min(xs), min(ys)); shape = ((max(ys) - origin[1] + 1) * NB, (max(xs) - origin[0] + 1) * NB)
    field = None; total = [np.zeros(shape, np.float32), np.zeros(shape, np.float32)]
    for rnd in range(1, rounds + 1):
        g = {k: np.full(shape, np.nan, np.float32) for k in ('sx', 'sy', 'k', 'nmad')}; g['n'] = np.zeros(shape, np.int32)
        with Pool(workers, initializer=_init, initargs=(str(W),)) as pool:
            for (cx, cy), sx, sy, k, n, nmad in pool.imap_unordered(fit_chunk, [(cx, cy, field, origin) for cx, cy in live]):
                r = slice((cy - origin[1]) * NB, (cy - origin[1] + 1) * NB); c = slice((cx - origin[0]) * NB, (cx - origin[0] + 1) * NB)
                g['sx'][r, c], g['sy'][r, c], g['k'][r, c], g['n'][r, c], g['nmad'][r, c] = sx, sy, k, n, nmad
        (fx, fy), ok = smooth_field(g['sx'], g['sy'], g['n'], g['nmad'], win, soft)
        mag = np.hypot(g['sx'], g['sy'])[ok] * RES * 0.5      # rough metres (cos 60)
        say(f'fit round {rnd}: {ok.sum()} of {ok.size} blocks fitted; shift left to explain, median {np.median(mag):.2f} m, '
            f'90th pct {np.percentile(mag, 90):.2f} m; residual nmad median {np.nanmedian(g["nmad"][ok]):.2f} m')
        total[0] += fx; total[1] += fy
        np.save(W / 'field.npy', np.stack(total)); field = str(W / 'field.npy')
        if rnd == 1:
            first = {k: v.copy() for k, v in g.items()}; first_ok = ok.copy()
    np.savez(W / 'shift.npz', sx=total[0], sy=total[1], origin=np.array(origin), raw_sx=first['sx'], raw_sy=first['sy'],
             raw_n=first['n'], raw_nmad=first['nmad'], raw_ok=first_ok, left_sx=g['sx'], left_sy=g['sy'])
    say(f'shift field {shape[1]} x {shape[0]} blocks -> {W / "shift.npz"}')


# ---- apply, tiles -------------------------------------------------------------
def reduce2(d):
    """Half resolution: mean of the valid among each 2 x 2 (two at least); VOID where only voids."""
    h, w = d.shape
    q = d.reshape(h // 2, 2, w // 2, 2).transpose(0, 2, 1, 3).reshape(h // 2, w // 2, 4)
    fin = np.isfinite(q); n = fin.sum(-1)
    s = np.where(fin, q, 0).sum(-1)
    out = np.full((h // 2, w // 2), np.nan, np.float32)
    np.divide(s, n, out=out, where=n >= 2)
    out[(n < 2) & (q == VOID).any(-1)] = VOID
    return out


def write_tile(d, z, x, y):
    fin = np.isfinite(d); void = d == VOID
    if not (fin.any() or void.any()):
        return 0
    q = np.clip(np.round(np.where(fin, d, 0) * 10) + 32768, 1, 65535).astype(np.uint16)
    rgba = np.zeros(d.shape + (4,), np.uint8)
    rgba[..., 0] = np.where(fin, q >> 8, 0); rgba[..., 1] = np.where(fin, q & 255, 0)
    rgba[..., 2] = np.where(void, 255, 0); rgba[..., 3] = np.where(fin | void, 255, 0)
    p = W / 'tiles' / str(z) / str(x % 2 ** z) / f'{y}.png'
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    Image.fromarray(rgba, 'RGBA').save(tmp, 'PNG', compress_level=6)
    os.replace(tmp, p)
    return 1


def apply_chunk(arg):
    cx, cy, origin = arg
    d0 = cdir(cx, cy)
    if (d0 / 'applied').exists():
        return arg[:2], None
    f = np.load(W / 'shift.npz')
    A = np.load(d0 / 'A.npy'); R0 = np.load(d0 / 'R.npy')
    Rm = moved_reference(cx, cy, [f['sx'], f['sy']], origin)
    raw = A - np.where(R0 > 0, R0, np.nan); d = A - Rm
    d[(R0 > 0) & ~np.isfinite(A)] = VOID
    # how much the slopes quietened: scaled median deviation of the difference on ground over 25 degrees, off ice
    gx = np.gradient(R0, axis=1); gy = np.gradient(R0, axis=0); ice = np.load(d0 / 'ice.npy')
    steep = (np.hypot(gx, gy) > math.tan(math.radians(25)) * row_metres(cy)[:, None]) & (ice == 0) & (R0 > 0)
    nm = lambda v: float(1.4826 * np.nanmedian(np.abs(v - np.nanmedian(v)))) if np.isfinite(v).sum() > 1000 else None
    stat = (int(steep.sum()), nm(raw[steep & np.isfinite(raw)]), nm(d[steep & np.isfinite(d)]))
    for j in range(CH):
        for i in range(CH):
            write_tile(d[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE], Z, cx * CH + i, cy * CH + j)
    d1 = reduce2(d)
    for j in range(2):
        for i in range(2):
            write_tile(d1[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE], Z - 1, cx * 2 + i, cy * 2 + j)
    d2 = reduce2(d1)
    write_tile(d2, ZC, cx, cy)
    (W / 'levels' / str(ZC)).mkdir(parents=True, exist_ok=True)
    np.save(W / 'levels' / str(ZC) / f'{cx}_{cy}.npy', d2)
    (d0 / 'applied').write_text(json.dumps(stat) + '\n')
    return arg[:2], stat


def stage_pyramid(zmin):
    for z in range(ZC - 1, zmin - 1, -1):
        src = W / 'levels' / str(z + 1); dst = W / 'levels' / str(z); dst.mkdir(parents=True, exist_ok=True)
        kids = {tuple(map(int, p.stem.split('_'))) for p in src.glob('*.npy')}
        made = 0
        for x, y in sorted({(kx // 2, ky // 2) for kx, ky in kids}):
            full = np.full((2 * TILE, 2 * TILE), np.nan, np.float32)
            for j in range(2):
                for i in range(2):
                    if (2 * x + i, 2 * y + j) in kids:
                        full[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = np.load(src / f'{2 * x + i}_{2 * y + j}.npy')
            d = reduce2(full)
            np.save(dst / f'{x}_{y}.npy', d); made += write_tile(d, z, x, y)
        say(f'z{z}: {made} tiles')


def stage_pack(dest, bounds, zmin, name):
    from pmtiles.writer import Writer
    from pmtiles.tile import zxy_to_tileid, TileType, Compression
    tiles = []
    for p in (W / 'tiles').glob('*/*/*.png'):
        z, x, y = int(p.parts[-3]), int(p.parts[-2]), int(p.stem)
        tiles.append((zxy_to_tileid(z, x, y), p))
    tiles.sort()
    out = Path(dest) / f'{name}.pmtiles'
    tmp = out.with_suffix('.tmp')
    with open(tmp, 'wb') as fh:
        w = Writer(fh)
        for tid, p in tiles:
            w.write_tile(tid, p.read_bytes())
        lo0, la0, lo1, la1 = bounds
        w.finalize({'tile_type': TileType.PNG, 'tile_compression': Compression.NONE, 'min_zoom': zmin, 'max_zoom': Z,
                    'min_lon_e7': int(lo0 * 1e7), 'min_lat_e7': int(la0 * 1e7), 'max_lon_e7': int(lo1 * 1e7), 'max_lat_e7': int(la1 * 1e7),
                    'center_zoom': 9, 'center_lon_e7': int((lo0 + lo1) / 2 * 1e7), 'center_lat_e7': int((la0 + la1) / 2 * 1e7)},
                   {'name': 'ArcticDEM minus 3DEP, horizontal shift removed',
                    'encoding': 'R,G = round(m*10)+32768; alpha 0 = no data; blue 255 = ArcticDEM void on land',
                    'attribution': 'ArcticDEM: Polar Geospatial Center; USGS 3DEP via Mapterhorn', 'generator': 'tools/terrain/demdiff/bake_demdiff.py'})
    os.replace(tmp, out)
    say(f'{len(tiles)} tiles -> {out} ({out.stat().st_size / 1e6:.0f} MB)')


def _init(w):
    global W
    W = Path(w)


def main():
    global W
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', default='all', choices=['fetch', 'fit', 'apply', 'pyramid', 'pack', 'all'])
    ap.add_argument('--bounds', type=float, nargs=4, metavar=('W', 'S', 'E', 'N'), help='a region; without it, every chunk Mapterhorn has on Nunatak (Alaska)')
    ap.add_argument('--name', default='dem_diff_adem_3dep', help='archive name, without .pmtiles')
    ap.add_argument('--work', default='/Volumes/Nunatak/terrain_build/demdiff_ak')
    ap.add_argument('--dest', default='/Volumes/Nunatak/terrain_build/pmtiles')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--zmin', type=int, default=3)
    ap.add_argument('--median', type=int, default=3); ap.add_argument('--soft', type=float, default=0.7); ap.add_argument('--rounds', type=int, default=2)
    ap.add_argument('--limit', type=int, default=0, help='only the first N chunks (a test)')
    a = ap.parse_args()
    W = Path(a.work); W.mkdir(parents=True, exist_ok=True)
    todo = chunks_for(a.bounds) if a.bounds else chunks_on_disk()
    if a.limit:
        todo = todo[:a.limit]
    stages = ['fetch', 'fit', 'apply', 'pyramid', 'pack'] if a.stage == 'all' else [a.stage]
    say(f'{len(todo)} chunks (z{ZC} tiles), stages {stages}, work {W}')
    if 'fetch' in stages:
        build_vrts(todo)
        left = todo
        for attempt in range(1, 5):
            tally, bad = {}, []
            with Pool(a.workers, initializer=_init, initargs=(str(W),)) as pool:
                for i, (c, r) in enumerate(pool.imap_unordered(fetch_chunk, left), 1):
                    if r.startswith('error'):
                        bad.append(c); say(f'  {c}: {r}'); r = 'error'
                    tally[r] = tally.get(r, 0) + 1
                    if i % 100 == 0 or i == len(left):
                        say(f'fetch pass {attempt}: {i}/{len(left)} {tally}')
            left = bad
            if not left:
                break
            time.sleep(60)
        if left:
            sys.exit(f'{len(left)} chunks would not fetch after 4 passes; re-run --stage fetch')
    if 'fit' in stages:
        stage_fit(todo, a.workers, a.median, a.soft, a.rounds)
    if 'apply' in stages:
        origin = tuple(int(v) for v in np.load(W / 'shift.npz')['origin'])
        live = [c for c in todo if have(*c)]
        before, after = [], []
        with Pool(a.workers, initializer=_init, initargs=(str(W),)) as pool:
            for i, (c, st) in enumerate(pool.imap_unordered(apply_chunk, [(cx, cy, origin) for cx, cy in live]), 1):
                if st and st[1] is not None and st[2] is not None:
                    before.append(st[1]); after.append(st[2])
                if i % 20 == 0 or i == len(live):
                    say(f'apply {i}/{len(live)}')
        if before:
            say(f'difference on ground over 25 deg, off ice, scaled median deviation per chunk: '
                f'median {np.median(before):.2f} m -> {np.median(after):.2f} m ({len(before)} chunks)')
    if 'pyramid' in stages:
        stage_pyramid(a.zmin)
    if 'pack' in stages:
        stage_pack(a.dest, a.bounds or (-180.0, 51.0, -129.0, 71.6), a.zmin, a.name)


if __name__ == '__main__':
    main()
