#!/opt/anaconda3/bin/python3
"""Bake the 60 m slope picture for the whole planet, z0-z10 (Hig, 2026-12-24).

The landscape preset (inventory/static/inventory/js/landscape_shade.js) mixes
the colour of the 60 m slope statistic into its bands. bake_slope.py makes
that statistic for Alaska on the z12 grid (~9 m), 4.2 GB. This is the same
measure and the same ramp everywhere Mapterhorn has ground, at about a tenth
of the detail, so the preset looks the same in the Alps as in the Chugach:

  measure  steepest diameter of a 60 m circle (chord_slope.py), unchanged
  grid     Mapterhorn z11 (512 px tiles: 38 m a pixel at the equator, 19 m at
           60 N); z10 where a z7 block lies wholly north of 72 N or south of
           60 S (24 m and finer there). So the pixel is never coarser than
           38 m, about what Copernicus GLO-30, the source outside the
           national surveys, holds. In the US the 10 m 3DEP has been averaged
           to this grid by Mapterhorn, so slopes read a little gentler than
           bake_slope.py's.
  colour   tools/permafrost/sp_color_slope.txt, premultiplied by its alpha and
           averaged 2 x 2 down the pyramid, exactly as bake_slope.py: a coarse
           pixel leans toward the steep ground under it.
  stored   z0-z10, 512 px WebP. NOT bake_slope.py's see-through picture: the
           tile holds the averaged colour made opaque (premultiplied RGB / its
           alpha) and alpha 255 = land with a value, 0 = sea or no data. The
           preset uses only the colour and the mask, and a constant alpha
           costs nothing to store. Top zoom 10 = 76 m x cos(latitude) a pixel.
  water    the sea mask of water_mask_global.py (2026-12-25): zero-height
           pixels connected to deep water, plus missing tiles. Land below sea
           level (Death Valley, the polders) and ground at exactly 0 m that
           the sea does not reach are land. The first bake (12-24) used
           height <= 0, which blanked both. Set WATER_RULE=le0 for that rule.
           bake_slope.py's flat-window rule is not used: at these grids
           heights are whole metres, so real lowlands are exactly flat too.

Source: one local PMTiles extract of Mapterhorn's planet file, z10-z11
(their recommended route for bulk use; 82 GB):

    pmtiles extract --minzoom=10 --maxzoom=11 \\
        https://download.mapterhorn.com/planet.pmtiles planet_z10_11.pmtiles

The work unit is a z7 tile. Finished blocks are recorded in done_blocks.txt
and skipped, so a run can be stopped and resumed.

    bake_slope_global.py --block 7 20 36 --out DIR     # one block: a test
    bake_slope_global.py --workers 8                   # everything, then z6-z0
    bake_slope_global.py --pack --dest DIR             # -> DIR/sp_slope_60_global.pmtiles
"""
import argparse, io, math, mmap, os, subprocess, sys
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from pmtiles.tile import (Compression, deserialize_directory, deserialize_header,
                          find_tile, zxy_to_tileid)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'tools' / 'lidar'))
import chord_slope as C                                     # noqa: E402
import bake_slope as B                                      # noqa: E402  (ramp, colour, half)

SRC = Path(os.environ.get('MAPTERHORN_PLANET',
                          '/Volumes/Nunatak/terrain_src/mapterhorn_planet/planet_z10_11.pmtiles'))
BUILD = Path(os.environ.get('SLOPE_BUILD', '/Volumes/Nunatak/terrain_build/slope_global'))
# 50: sample tiles are 35-65 KB in mountains (100 at 80), colour rms ~10 of 255
# against the 80 picture; the preset mixes it at 60 % under a hillshade.
QUALITY = int(os.environ.get('BAKE_QUALITY', '50'))
TILE, Z_BLOCK, Z_TOP, Z_MIN = 512, 7, 10, 0
LENGTH = 60
LAT_COARSE_N, LAT_COARSE_S = 72.0, -60.0
NAME = os.environ.get('SLOPE_NAME', 'sp_slope_60_global')
WATER_RULE = os.environ.get('WATER_RULE', 'mask')


# ---- the source archive ------------------------------------------------------
class Archive:
    """Tiles out of a local PMTiles file; directories are kept once decoded
    (the library's own Reader decodes them again for every tile)."""

    def __init__(self, path):
        self.f = open(path, 'rb')
        self.m = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        self.h = deserialize_header(self.m[0:127])
        assert self.h['tile_compression'] in (Compression.NONE, Compression.UNKNOWN), self.h['tile_compression']
        self.dirs = {}

    def _dir(self, off, length):
        d = self.dirs.get(off)
        if d is None:
            if len(self.dirs) > 400:
                self.dirs.clear()
            d = self.dirs[off] = deserialize_directory(self.m[off:off + length])
        return d

    def get(self, z, x, y):
        tid = zxy_to_tileid(z, x, y)
        off, length = self.h['root_offset'], self.h['root_length']
        for _ in range(4):
            r = find_tile(self._dir(off, length), tid)
            if not r:
                return None
            if r.run_length == 0:
                off, length = self.h['leaf_directory_offset'] + r.offset, r.length
            else:
                o = self.h['tile_data_offset'] + r.offset
                return self.m[o:o + r.length]
        return None


_ARC = None


def archive():
    global _ARC
    if _ARC is None:
        _ARC = Archive(SRC)
    return _ARC


def decode(b, what):
    try:
        a = np.asarray(Image.open(io.BytesIO(b)).convert('RGB'), np.float32)
    except Exception as e:
        raise RuntimeError(f'cannot decode {what}: {e}') from e
    if a.shape[:2] != (TILE, TILE):
        raise RuntimeError(f'{what}: {a.shape}')
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def block_lat(by):
    """(north, south) latitude of z7 row by."""
    f = lambda y: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / 2 ** Z_BLOCK))))
    return f(by), f(by + 1)


def calc_zoom(by):
    n, s = block_lat(by)
    return 10 if (s >= LAT_COARSE_N or n <= LAT_COARSE_S) else 11


def read_block(bx, by, zc):
    """Elevation of z7 block (bx, by) on the zc grid plus a one-tile margin;
    absent tiles are 0 m (sea). -> z, global row of z[0], tiles found inside,
    which tiles of the span were found."""
    k = 2 ** (zc - Z_BLOCK)
    n = 2 ** zc
    span = k + 2
    z = np.zeros((span * TILE, span * TILE), np.float32)
    x0, y0 = bx * k - 1, by * k - 1
    arc, inside = archive(), 0
    have = np.zeros((span, span), bool)
    for j in range(span):
        y = y0 + j
        if not 0 <= y < n:
            continue
        for i in range(span):
            x = (x0 + i) % n
            b = arc.get(zc, x, y)
            if b is None:
                continue
            z[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = decode(b, f'{zc}/{x}/{y}')
            have[j, i] = True
            if 1 <= i <= k and 1 <= j <= k:
                inside += 1
    return z, y0 * TILE, inside, have


def land_of(z, have, bx, by, zc):
    """Where the block's own tiles are land (the margin is left True: it only
    feeds the slope window). Sea = a zero-height pixel within two pixels of
    the z10 sea mask (the mask is made on z10; on z11 it is doubled, and the
    two grids' zeros differ by a pixel at the shore), or a missing tile."""
    if WATER_RULE == 'le0':
        return z > 0
    import water_mask_global as W
    k = 2 ** (zc - Z_BLOCK)
    land = np.ones(z.shape, bool)
    m = W.load_mask(bx, by)
    inner = np.zeros((k * TILE, k * TILE), bool)             # sea, block tiles only
    if m is not None:
        f = k // W.K
        if f > 1:
            m = np.repeat(np.repeat(m, f, 0), f, 1)
        m = cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
        inner = m & (z[TILE:-TILE, TILE:-TILE] == 0)
    for j in range(k):
        for i in range(k):
            if not have[j + 1, i + 1]:
                inner[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = True
    land[TILE:-TILE, TILE:-TILE] = ~inner
    return land


def write_webp(rgba, path):
    """Premultiplied float RGBA -> opaque colour + land mask. False if empty."""
    a = rgba[..., 3]
    land = a > 0.5 / 255
    if not land.any():
        return False
    rgb = np.where(land[..., None], rgba[..., :3] / np.maximum(a, 1e-6)[..., None], 0)
    u8 = np.empty(rgba.shape, np.uint8)
    u8[..., :3] = (rgb.clip(0, 1) * 255 + 0.5).astype(np.uint8)
    u8[..., 3] = np.where(land, 255, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    Image.fromarray(u8, 'RGBA').save(tmp, 'WEBP', quality=QUALITY, method=4, alpha_quality=100, exact=False)
    tmp.replace(path)
    return True


def bake_block(args):
    bx, by, out_root = args
    zc = calc_zoom(by)
    z, y_global, inside, have = read_block(bx, by, zc)
    if inside == 0:
        return bx, by, 'no tiles'
    k = 2 ** (zc - Z_BLOCK)
    land = land_of(z, have, bx, by, zc)
    m = 2 ** (Z_TOP - Z_BLOCK)                       # z10 tiles per block side
    img = np.zeros((m * TILE, m * TILE, 4), np.float32)
    f = k // m                                       # 2 where computed on z11
    for ty in range(k):
        for tx in range(k):
            ya, xa = (ty + 1) * TILE, (tx + 1) * TILE
            vis = land[ya:ya + TILE, xa:xa + TILE]
            if not vis.any():
                continue
            rows = y_global + np.arange(ya, ya + TILE)
            row_m = C.mercator_res(zc) * np.cos(np.radians(C.row_lat(rows, zc)))
            r = (LENGTH / 2) / row_m[TILE // 2]
            pad = int(math.ceil(r)) + 1
            v = C.diameter_slope_tile(z[ya - pad:ya + TILE + pad, xa - pad:xa + TILE + pad], LENGTH, r, row_m)
            c = B.colour(np.where(vis, v, np.nan))
            if f == 2:
                c = B.half(c)
            s = TILE // f
            img[ty * s:(ty + 1) * s, tx * s:(tx + 1) * s] = c
    wrote = 0
    for zz in range(Z_TOP, Z_BLOCK - 1, -1):
        n = 2 ** (zz - Z_BLOCK)
        for j in range(n):
            for i in range(n):
                wrote += write_webp(img[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE],
                                    out_root / 'tiles' / str(zz) / str(bx * n + i) / f'{by * n + j}.webp')
        if zz > Z_BLOCK:
            img = B.half(img)
    if wrote:
        hold = out_root / '_z7'
        hold.mkdir(parents=True, exist_ok=True)
        tmp = hold / f'{bx}_{by}.tmp.npz'
        np.savez_compressed(tmp, a=img.astype(np.float16))
        tmp.replace(hold / f'{bx}_{by}.npz')
    return bx, by, f'ok z{zc} {inside} tiles' if wrote else 'all water'


def bake_block_safe(args):
    try:
        return bake_block(args)
    except Exception as e:
        return args[0], args[1], f'ERROR {e}'


def top_levels(out_root):
    """z6..z0 from the z7 RGBA the blocks left behind."""
    cur = {}
    for fp in (out_root / '_z7').glob('*_*.npz'):
        if '.tmp' in fp.name:
            continue
        x, y = fp.stem.split('_')
        cur[(int(x), int(y))] = fp
    load = lambda v: np.load(v)['a'].astype(np.float32) if isinstance(v, Path) else v
    for zz in range(Z_BLOCK - 1, Z_MIN - 1, -1):
        parents = {}
        for (x, y), v in cur.items():
            p = parents.setdefault((x // 2, y // 2), np.zeros((TILE, TILE, 4), np.float32))
            ox, oy = (x % 2) * TILE // 2, (y % 2) * TILE // 2
            p[oy:oy + TILE // 2, ox:ox + TILE // 2] = B.half(load(v))
        for (x, y), a in parents.items():
            write_webp(a, out_root / 'tiles' / str(zz) / str(x) / f'{y}.webp')
        cur = parents
        print(f'z{zz}: {len(parents)} tiles', flush=True)


def pack(out_root, dest):
    import build_lidar as BL
    title = 'Slope, steepest diameter of a 60 m circle, global (Mapterhorn z11 grid)'
    ds = {'id': NAME, 'title': title, 'min_zoom': Z_MIN, 'max_zoom': Z_TOP}
    mb = out_root / f'{NAME}.mbtiles'
    BL.dir_to_mbtiles(out_root / 'tiles', mb, ds, 'webp', title + '; tools/terrain/bake_slope_global.py')
    final = Path(dest) / f'{NAME}.pmtiles'
    subprocess.run(['/opt/homebrew/bin/pmtiles', 'convert', '--tmpdir', str(out_root), str(mb), str(final)],
                   check=True)
    mb.unlink()
    print(f'{final}: {final.stat().st_size / 2**20:.0f} MB', flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--block', nargs=3, type=int, metavar=('Z', 'X', 'Y'))
    ap.add_argument('--out', default=str(BUILD))
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--rows', nargs=2, type=int, metavar=('Y0', 'Y1'), help='z7 rows to bake (a partial run)')
    ap.add_argument('--top', action='store_true', help='only rebuild z6-z0')
    ap.add_argument('--pack', action='store_true')
    ap.add_argument('--dest', default='/Volumes/Nunatak/terrain_build/pmtiles')
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.pack:
        return pack(out, a.dest)
    if a.top:
        return top_levels(out)
    if a.block:
        assert a.block[0] == Z_BLOCK
        return print(bake_block((a.block[1], a.block[2], out)))
    n = 2 ** Z_BLOCK
    y0, y1 = a.rows or (0, n)
    done_f = out / 'done_blocks.txt'
    done = set(done_f.read_text().split()) if done_f.exists() else set()
    # Middle rows first: the populated latitudes are usable while the rest runs.
    order = sorted(range(y0, y1), key=lambda y: abs(y - 45))
    work = [(x, y, out) for y in order for x in range(n) if f'{x}/{y}' not in done]
    print(f'{len(work)} z7 blocks to look at, {len(done)} done', flush=True)
    failed = []
    with Pool(a.workers) as pool, open(done_f, 'a') as log:
        for i, (x, y, st) in enumerate(pool.imap_unordered(bake_block_safe, work, chunksize=4), 1):
            if st.startswith('ERROR'):
                failed.append((x, y, st))
                print(f'FAILED {x}/{y}: {st}', flush=True)
            else:
                log.write(f'{x}/{y}\n'); log.flush()
            if i % 50 == 0 or i == len(work):
                print(f'{i}/{len(work)} (last {x}/{y}: {st})', flush=True)
    if failed:
        print(f'{len(failed)} blocks failed; fix them and re-run (done blocks are skipped). '
              'Top levels not built.', flush=True)
        sys.exit(1)
    if not a.rows:
        top_levels(out)


if __name__ == '__main__':
    main()
