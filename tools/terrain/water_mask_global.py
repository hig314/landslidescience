#!/opt/anaconda3/bin/python3
"""The sea, as Mapterhorn's terrain implies it, on the z10 grid (Hig, 2026-12-25).

Mapterhorn publishes no water mask. Its open sea is height exactly 0 (and,
far from land, no tile at all), but 0 m is not a safe test for water: land
below sea level (Death Valley, the Dutch polders, the Dead Sea shore) was
being blanked by "height <= 0", and at these zooms heights are whole metres,
so flat ground near sea level is often exactly 0 too.

The mask made here is the set of zero-height pixels CONNECTED TO DEEP WATER
THROUGH WIDE PASSAGES:

  seed    a zero pixel (or a missing tile) where a global bathymetry grid
          (NOAA ETOPO 2022, 60 arc-seconds) is deeper than 100 m: water
          beyond argument
  grow    through 4-connected zero pixels, across tile edges and through
          missing tiles, until nothing more joins; but only through the CORE
          of the zero set, what is left after eroding it by NECK pixels, so
          a passage narrower than about 2*NECK+1 pixels does not carry the sea
  restore the sea core grown back NECK+1 steps within the zero set, so the
          shoreline is Mapterhorn's own again

Why the core (Hig, 2026-12-25): heights are whole metres here, so coastal
marsh within half a metre of 0 is exactly 0 too, and a ditch, canal or river
mouth through a dike joined it to the sea; the Elbe marshes (53.869 N,
9.332 E) came out as holes. With NECK = 2 (5 pixels, roughly 400 m at z10 at
the equator, less poleward) a sluice no longer floods the land behind it.
The price: real water narrower than that, and a lagoon reached only through
such a channel, counts as land and draws flat, as a lake at 0 does. Marsh at
0 fronting the open sea with no dike is still masked; only an outside
shoreline could separate that. SEA_NECK=0 gives the first rule back.

So the sea reaches up every fjord and estuary wider than the neck that
Mapterhorn drew at 0, a lake or polder at 0 behind a dike stays land, and
anything below zero is land. Water a lidar source resolved with relief
(waves off Helgoland, 54.176 N 7.858 E) is not 0 and stays drawn: accepted.

Passes over the local planet extract (bake_slope_global.py's source):

  zeros    per z7 block, in parallel: which pixels are exactly 0, as bits
           (the only pass that decodes terrain) -> BUILD/zero/<bx>_<by>.npz
  label    per z7 block, in parallel: erode (with a halo from the
           neighbouring blocks), label the core of every z10 tile, keep each
           tile's four edge rows of labels and which labels hold a seed
                                -> BUILD/label/<bx>_<by>.npz
  stitch   one process: union labels across tile edges (and with missing
           tiles, grouped into regions of the tile grid), spread "sea" from
           the seeds            -> BUILD/sea/<bx>_<by>.npz
  write    per z7 block, in parallel, twice: the sea core as bits
           (-> BUILD/core/), then grown back within the zero set, with a
           halo again           -> BUILD/mask/<bx>_<by>.npz  (4096 x 4096)

A block with no file in mask/ has no sea in its present tiles.

For the browser (the shading package's `seaMask`, so hillshade and bands are
drawn below sea level too), the same mask as 512 px one-bit PNG tiles, z10
down to z0, each coarser pixel sea if ANY of its four is (the shader still
asks for height 0 as well), and sea wherever Mapterhorn has no z10 tile:

  --tiles  -> BUILD/tiles/z/x/y.png        --pack -> mt_sea_mask.pmtiles

    water_mask_global.py --all --workers 8
    water_mask_global.py --check LON LAT        # what the mask says at a point
"""
import argparse, math, os, sys
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_slope_global as G                               # noqa: E402  (archive, decode)

BUILD = Path(os.environ.get('WATER_BUILD', '/Volumes/Nunatak/terrain_build/water_mask'))
ETOPO_TIF = Path(os.environ.get('ETOPO', '/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_60s_N90W180_surface.tif'))
ETOPO_NPY = ETOPO_TIF.with_suffix('.i16.npy')
DEEP = -100.0
NECK = int(os.environ.get('SEA_NECK', '2'))   # erosion radius, pixels: passages under ~2*NECK+1 px do not carry the sea
Z, TILE, Z_BLOCK = 10, 512, 7
K = 2 ** (Z - Z_BLOCK)          # 8 z10 tiles to a block side
N = 2 ** Z


def etopo():
    """ETOPO as an int16 memory map (rows from 90 N, columns from 180 W, 60 to a degree)."""
    if not ETOPO_NPY.exists():
        import rasterio
        with rasterio.open(ETOPO_TIF) as t:
            a = t.read(1)
        np.save(ETOPO_NPY, np.clip(np.nan_to_num(a, nan=0), -32000, 32000).astype(np.int16))
    return np.load(ETOPO_NPY, mmap_mode='r')


_E = None


def depth_tile(x, y):
    """ETOPO sampled (nearest) on z10 tile (x, y): 512 x 512 int16."""
    global _E
    if _E is None:
        _E = etopo()
    px = (np.arange(TILE) + 0.5) / TILE
    lon = (x + px) / N * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + px) / N))))
    c = np.clip(((lon + 180) * 60).astype(np.int64), 0, _E.shape[1] - 1)
    r = np.clip(((90 - lat) * 60).astype(np.int64), 0, _E.shape[0] - 1)
    return np.asarray(_E[r[:, None], c[None, :]])


def label_zero(h):
    """4-connected labels of the zero pixels: (count incl. background, int32 labels)."""
    return cv2.connectedComponents((h == 0).astype(np.uint8), connectivity=4, ltype=cv2.CV_32S)


def present_tiles(bx, by):
    arc = G.archive()
    out = []
    for j in range(K):
        for i in range(K):
            x, y = bx * K + i, by * K + j
            b = arc.get(Z, x, y)
            if b is not None:
                out.append((x, y, b))
    return out


# ---- pass 0: the zero pixels ---------------------------------------------------
B = K * TILE                    # 4096 pixels to a block side
NB = 2 ** Z_BLOCK


def zeros_block(a):
    bx, by = a
    try:
        tiles = present_tiles(bx, by)
        if not tiles:
            return bx, by, 0
        zero = np.zeros((B, B), bool)
        have = np.zeros((K, K), bool)
        for x, y, b in tiles:
            i, j = x - bx * K, y - by * K
            zero[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = G.decode(b, f'{Z}/{x}/{y}') == 0
            have[j, i] = True
        d = BUILD / 'zero'
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f'{bx}_{by}.tmp.npz'
        np.savez_compressed(tmp, bits=np.packbits(zero), have=have)
        tmp.replace(d / f'{bx}_{by}.npz')
        return bx, by, len(tiles)
    except Exception as e:
        return bx, by, f'ERROR {e}'


def _bits(fp, key='bits'):
    return np.unpackbits(np.load(fp)[key])[:B * B].reshape(B, B).astype(bool)


def load_zero(bx, by):
    """(zero pixels with missing tiles counted as zero, pixels of present tiles) of a block.
    Off the top or bottom of the world, and where the block has no tile, all zero."""
    fp = BUILD / 'zero' / f'{bx % NB}_{by}.npz'
    if not 0 <= by < NB or not fp.exists():
        return np.ones((B, B), bool), np.zeros((B, B), bool)
    d = np.load(fp)
    zero = np.unpackbits(d['bits'])[:B * B].reshape(B, B).astype(bool)
    pres = np.repeat(np.repeat(d['have'], TILE, 0), TILE, 1)
    return zero | ~pres, pres


def halo(get, bx, by, pad):
    """The block's array from get(bx, by) with `pad` pixels of its eight neighbours round it."""
    out = np.empty((B + 2 * pad, B + 2 * pad), bool)
    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            a = get(bx + di, by + dj)
            sy = slice(B - pad, B) if dj < 0 else slice(0, B) if dj == 0 else slice(0, pad)
            sx = slice(B - pad, B) if di < 0 else slice(0, B) if di == 0 else slice(0, pad)
            oy = slice(0, pad) if dj < 0 else slice(pad, pad + B) if dj == 0 else slice(pad + B, None)
            ox = slice(0, pad) if di < 0 else slice(pad, pad + B) if di == 0 else slice(pad + B, None)
            out[oy, ox] = a[sy, sx]
    return out


def core_block(bx, by):
    """(core of the zero set within present tiles, present pixels) of a block, or (None, None)."""
    if not (BUILD / 'zero' / f'{bx}_{by}.npz').exists():
        return None, None
    _, pres = load_zero(bx, by)
    if NECK <= 0:
        return load_zero(bx, by)[0] & pres, pres
    z = halo(lambda i, j: load_zero(i, j)[0], bx, by, NECK)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * NECK + 1, 2 * NECK + 1))
    core = cv2.erode(z.astype(np.uint8), k)[NECK:-NECK, NECK:-NECK].astype(bool)
    return core & pres, pres


# ---- pass 1 ------------------------------------------------------------------
def label_block(a):
    bx, by = a
    try:
        core, pres = core_block(bx, by)
        if core is None:
            return bx, by, 0, 0
        rec, nz, present = {}, 0, []
        for j in range(K):
            for i in range(K):
                if not pres[j * TILE, i * TILE]:
                    continue
                x, y = bx * K + i, by * K + j
                present.append([x, y])
                c = core[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE]
                if not c.any():
                    continue                    # no core pixel: nothing to record
                n, lab = cv2.connectedComponents(c.astype(np.uint8), connectivity=4, ltype=cv2.CV_32S)
                nz += 1
                d = depth_tile(x, y)
                seeds = np.unique(lab[(d < DEEP) & (lab > 0)])
                rec[f'e_{x}_{y}'] = np.stack([lab[0], lab[-1], lab[:, 0], lab[:, -1]]).astype(np.int32)
                rec[f's_{x}_{y}'] = seeds.astype(np.int32)
        d = BUILD / 'label'
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f'{bx}_{by}.tmp.npz'
        rec['present'] = np.array(present, np.int32).reshape(-1, 2)
        np.savez_compressed(tmp, **rec)
        tmp.replace(d / f'{bx}_{by}.npz')
        return bx, by, len(present), nz
    except Exception as e:
        return bx, by, -1, f'ERROR {e}'


# ---- pass 2 ------------------------------------------------------------------
class UF:
    def __init__(self):
        self.p = []
        self.sea = []

    def new(self, sea=False):
        self.p.append(len(self.p))
        self.sea.append(sea)
        return len(self.p) - 1

    def find(self, a):
        p = self.p
        r = a
        while p[r] != r:
            r = p[r]
        while p[a] != r:
            p[a], a = r, p[a]
        return r

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a
            self.sea[a] = self.sea[a] or self.sea[b]


def stitch():
    present = np.zeros((N, N), bool)                       # [y, x]
    edges, seeds = {}, {}
    files = sorted((BUILD / 'label').glob('*_*.npz'))
    for i, fp in enumerate(files):
        if '.tmp' in fp.name:
            continue
        d = np.load(fp)
        pr = d['present']
        present[pr[:, 1], pr[:, 0]] = True
        for k in d.files:
            if k[0] == 'e':
                _, x, y = k.split('_')
                edges[(int(x), int(y))] = d[k]
            elif k[0] == 's':
                _, x, y = k.split('_')
                seeds[(int(x), int(y))] = d[k]
        if i % 2000 == 0:
            print(f'  read {i}/{len(files)}', flush=True)
    print(f'{int(present.sum())} tiles present, {len(edges)} with zero pixels', flush=True)

    uf = UF()
    # Missing tiles: regions of the tile grid (the x axis wraps; joined below).
    # A region is sea outright where the bathymetry under any of its tiles is deep.
    _, ab = cv2.connectedComponents((~present).astype(np.uint8), connectivity=4, ltype=cv2.CV_32S)
    E = etopo()
    ty = np.arange(N) + 0.5
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * ty / N))))
    rr = np.clip(((90 - lat) * 60).astype(np.int64), 0, E.shape[0] - 1)
    cc = np.clip((ty / N * 360 * 60).astype(np.int64), 0, E.shape[1] - 1)
    centre_depth = np.asarray(E[rr[:, None], cc[None, :]])  # one sample at each tile centre
    nab = int(ab.max())
    deep = np.zeros(nab + 1, bool)
    sel = (ab > 0) & (centre_depth < DEEP)
    deep[np.unique(ab[sel])] = True
    ab_node = [None] + [uf.new(bool(deep[i])) for i in range(1, nab + 1)]
    for y in range(N):                                     # wrap at the antimeridian
        if ab[y, 0] and ab[y, N - 1]:
            uf.union(ab_node[ab[y, 0]], ab_node[ab[y, N - 1]])
    print(f'{nab} regions of missing tiles, {int(deep.sum())} seeded deep', flush=True)

    node = {}                                              # (x, y, label) -> uf id, edge labels only

    def nid(x, y, lab):
        k = (x, y, int(lab))
        v = node.get(k)
        if v is None:
            v = node[k] = uf.new(False)
        return v

    for (x, y), s in seeds.items():
        for lab in s:
            uf.sea[uf.find(nid(x, y, lab))] = True
    TOP, BOT, LEFT, RIGHT = 0, 1, 2, 3
    for n, ((x, y), e) in enumerate(edges.items()):
        for side, (dx, dy), other in ((RIGHT, (1, 0), LEFT), (BOT, (0, 1), TOP), (LEFT, (-1, 0), RIGHT), (TOP, (0, -1), BOT)):
            x2, y2 = (x + dx) % N, y + dy
            if not 0 <= y2 < N:
                continue
            mine = e[side]
            if not present[y2, x2]:
                for lab in np.unique(mine[mine > 0]):
                    uf.union(ab_node[ab[y2, x2]], nid(x, y, lab))
            elif side in (RIGHT, BOT):                     # each shared edge once
                e2 = edges.get((x2, y2))
                if e2 is None:
                    continue                               # neighbour has no zero pixel
                theirs = e2[other]
                m = (mine > 0) & (theirs > 0)
                if m.any():
                    for a, b in np.unique(np.stack([mine[m], theirs[m]], 1), axis=0):
                        uf.union(nid(x, y, a), nid(x2, y2, b))
        if n % 50000 == 0:
            print(f'  stitched {n}/{len(edges)}, {len(uf.p)} nodes', flush=True)

    out = {}
    for (x, y, lab), v in node.items():
        if uf.sea[uf.find(v)]:
            out.setdefault((x, y), set()).add(lab)
    for (x, y), s in seeds.items():
        if len(s):
            out.setdefault((x, y), set()).update(int(v) for v in s)
    d = BUILD / 'sea'
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob('*.npz'):
        old.unlink()
    blocks = {}
    for (x, y), s in out.items():
        blocks.setdefault((x // K, y // K), {})[f't_{x}_{y}'] = np.array(sorted(s), np.int32)
    for (bx, by), rec in blocks.items():
        np.savez_compressed(d / f'{bx}_{by}.npz', **rec)
    print(f'{len(out)} tiles hold sea, in {len(blocks)} blocks; {len(uf.p)} nodes', flush=True)


# ---- pass 3 ------------------------------------------------------------------
def write_core(a):
    """The sea core of a block (the labels pass 2 called sea), as bits."""
    bx, by = a
    try:
        fp = BUILD / 'sea' / f'{bx}_{by}.npz'
        if not fp.exists():
            return bx, by, 0
        sea = np.load(fp)
        core, _ = core_block(bx, by)
        out = np.zeros((B, B), bool)
        for k in sea.files:
            _, x, y = k.split('_')
            i, j = int(x) - bx * K, int(y) - by * K
            sl = (slice(j * TILE, (j + 1) * TILE), slice(i * TILE, (i + 1) * TILE))
            _, lab = cv2.connectedComponents(core[sl].astype(np.uint8), connectivity=4, ltype=cv2.CV_32S)
            out[sl] = np.isin(lab, sea[k])
        d = BUILD / 'core'
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f'{bx}_{by}.tmp.npz'
        np.savez_compressed(tmp, bits=np.packbits(out))
        tmp.replace(d / f'{bx}_{by}.npz')
        return bx, by, int(out.sum())
    except Exception as e:
        return bx, by, f'ERROR {e}'


def load_core(bx, by):
    """Sea core of a block for the grow-back; a missing tile is sea, as everywhere downstream."""
    bx %= NB
    if not 0 <= by < NB:
        return np.ones((B, B), bool)
    fp = BUILD / 'core' / f'{bx}_{by}.npz'
    c = _bits(fp) if fp.exists() else np.zeros((B, B), bool)
    return c | ~load_zero(bx, by)[1]


def write_block(a):
    """The mask: the sea core grown back NECK+1 steps within the zero set."""
    bx, by = a
    try:
        if not (BUILD / 'zero' / f'{bx}_{by}.npz').exists():
            return bx, by, 0
        steps = NECK + 1 if NECK > 0 else 0
        zero, pres = load_zero(bx, by)
        if steps:
            z = halo(lambda i, j: load_zero(i, j)[0], bx, by, steps).astype(np.uint8)
            m = halo(load_core, bx, by, steps).astype(np.uint8) & z
            cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
            for _ in range(steps):
                m = cv2.dilate(m, cross) & z
            mask = m[steps:-steps, steps:-steps].astype(bool) & pres
        else:
            mask = load_core(bx, by) & zero & pres
        if not mask.any():
            return bx, by, 0
        d = BUILD / 'mask'
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f'{bx}_{by}.tmp.npz'
        np.savez_compressed(tmp, bits=np.packbits(mask))
        tmp.replace(d / f'{bx}_{by}.npz')
        return bx, by, int(mask.sum())
    except Exception as e:
        return bx, by, f'ERROR {e}'


def load_mask(bx, by):
    """The z10 sea mask of z7 block (bx, by): 4096 x 4096 bool, or None (no sea in its tiles)."""
    fp = BUILD / 'mask' / f'{bx}_{by}.npz'
    if not fp.exists():
        return None
    return np.unpackbits(np.load(fp)['bits'])[:(K * TILE) ** 2].reshape(K * TILE, K * TILE).astype(bool)


# ---- tiles for the browser ---------------------------------------------------
def any_half(m):
    return m.reshape(m.shape[0] // 2, 2, m.shape[1] // 2, 2).any(axis=(1, 3))


def write_png(m, path):
    if not m.any():
        return 0
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    Image.fromarray((m * 255).astype(np.uint8), 'L').convert('1').save(tmp, 'PNG', optimize=True)
    tmp.replace(path)
    return 1


def tiles_block(a):
    bx, by = a
    try:
        m = load_mask(bx, by)
        if m is None:
            m = np.zeros((K * TILE, K * TILE), bool)
        # Where Mapterhorn has no z10 tile its coarser tiles hold open sea at 0,
        # so the tiles for the browser say "sea" there (the slope bake already
        # reads a missing tile as sea). Without this the mid-ocean drew as flat
        # land at low zoom (Hig, 2026-12-25).
        fp = BUILD / 'label' / f'{bx}_{by}.npz'
        have = np.zeros((K, K), bool)
        if fp.exists():
            pr = np.load(fp)['present']
            have[pr[:, 1] - by * K, pr[:, 0] - bx * K] = True
        m |= np.repeat(np.repeat(~have, TILE, 0), TILE, 1)
        if not m.any():
            return bx, by, 0
        out, wrote = BUILD / 'tiles', 0
        for zz in range(Z, Z_BLOCK - 1, -1):
            n = 2 ** (zz - Z_BLOCK)
            for j in range(n):
                for i in range(n):
                    wrote += write_png(m[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE],
                                       out / str(zz) / str(bx * n + i) / f'{by * n + j}.png')
            if zz > Z_BLOCK:
                m = any_half(m)
        hold = BUILD / '_z7'
        hold.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(hold / f'{bx}_{by}.npz', bits=np.packbits(m))
        return bx, by, wrote
    except Exception as e:
        return bx, by, f'ERROR {e}'


def top_tiles():
    cur = {}
    for fp in (BUILD / '_z7').glob('*_*.npz'):
        x, y = fp.stem.split('_')
        cur[(int(x), int(y))] = np.unpackbits(np.load(fp)['bits'])[:TILE * TILE].reshape(TILE, TILE).astype(bool)
    for zz in range(Z_BLOCK - 1, -1, -1):
        parents = {}
        for (x, y), m in cur.items():
            p = parents.setdefault((x // 2, y // 2), np.zeros((TILE, TILE), bool))
            ox, oy = (x % 2) * TILE // 2, (y % 2) * TILE // 2
            p[oy:oy + TILE // 2, ox:ox + TILE // 2] = any_half(m)
        for (x, y), m in parents.items():
            write_png(m, BUILD / 'tiles' / str(zz) / str(x) / f'{y}.png')
        cur = parents
        print(f'z{zz}: {len(parents)} tiles', flush=True)


def pack(dest):
    import subprocess
    sys.path.insert(0, str(HERE.parents[1] / 'tools' / 'lidar'))
    import build_lidar as BL
    name = 'mt_sea_mask'
    title = "Sea mask implied by Mapterhorn's terrain (zero height connected to deep water)"
    mb = BUILD / f'{name}.mbtiles'
    BL.dir_to_mbtiles(BUILD / 'tiles', mb, {'id': name, 'title': title, 'min_zoom': 0, 'max_zoom': Z}, 'png',
                      title + '; tools/terrain/water_mask_global.py')
    final = Path(dest) / f'{name}.pmtiles'
    subprocess.run(['/opt/homebrew/bin/pmtiles', 'convert', '--tmpdir', str(BUILD), str(mb), str(final)], check=True)
    mb.unlink()
    print(f'{final}: {final.stat().st_size / 2**20:.0f} MB', flush=True)


def run_pool(fn, work, workers, what):
    bad = 0
    with Pool(workers) as pool:
        for i, r in enumerate(pool.imap_unordered(fn, work, chunksize=8), 1):
            if isinstance(r[-1], str) and r[-1].startswith('ERROR'):
                bad += 1
                print(f'FAILED {what} {r[0]}/{r[1]}: {r[-1]}', flush=True)
            if i % 1000 == 0 or i == len(work):
                print(f'{what} {i}/{len(work)}', flush=True)
    if bad:
        print(f'{bad} blocks failed in {what}', flush=True)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--zeros', action='store_true')
    ap.add_argument('--label', action='store_true')
    ap.add_argument('--stitch', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--tiles', action='store_true', help='PNG tiles of the mask, z10..z0')
    ap.add_argument('--pack', action='store_true', help='tiles -> mt_sea_mask.pmtiles')
    ap.add_argument('--dest', default='/Volumes/Nunatak/terrain_build/pmtiles')
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--check', nargs=2, type=float, metavar=('LON', 'LAT'))
    a = ap.parse_args()
    if a.check:
        lon, lat = a.check
        fx = (lon + 180) / 360 * N
        fy = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * N
        x, y = int(fx), int(fy)
        b = G.archive().get(Z, x, y)
        m = load_mask(x // K, y // K)
        i, j = int((fx - x) * TILE), int((fy - y) * TILE)
        h = G.decode(b, 'check')[j, i] if b is not None else None
        sea = bool(m[(y % K) * TILE + j, (x % K) * TILE + i]) if m is not None else False
        return print(f'tile {Z}/{x}/{y} px {i},{j}: height {h}, {"SEA" if sea or b is None else "land"}'
                     f'{" (no tile)" if b is None else ""}')
    BUILD.mkdir(parents=True, exist_ok=True)
    blocks = [(x, y) for y in range(2 ** Z_BLOCK) for x in range(2 ** Z_BLOCK)]
    if a.all or a.zeros:
        run_pool(zeros_block, blocks, a.workers, 'zeros')
    if a.all or a.label:
        etopo()                                            # made once, before the workers start
        for old in (BUILD / 'label').glob('*.npz') if (BUILD / 'label').exists() else []:
            old.unlink()
        run_pool(label_block, blocks, a.workers, 'label')
    if a.all or a.stitch:
        stitch()
    if a.all or a.write:
        for d in ('core', 'mask'):
            for old in (BUILD / d).glob('*.npz') if (BUILD / d).exists() else []:
                old.unlink()
        run_pool(write_core, blocks, a.workers, 'core')
        run_pool(write_block, blocks, a.workers, 'write')
    if a.tiles:
        import shutil
        for d in ('tiles', '_z7'):
            shutil.rmtree(BUILD / d, ignore_errors=True)
        run_pool(tiles_block, blocks, a.workers, 'tiles')
        top_tiles()
    if a.pack:
        pack(a.dest)


if __name__ == '__main__':
    main()
