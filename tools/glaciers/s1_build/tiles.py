"""Cut a built Sentinel-1 stack into video tiles on the one shared grid.

    tiles.py NAME [NAME ...] [--out DIR] [--min-z 8]

ROUGH-OUT (2026-11-27, docs/GLACIERS.md "Tiled timelapse"). The grid is the
web map's own: 512 px tiles at zoom 12 are 19.1 Web-Mercator m per pixel,
which is 9.2 m on the ground at 61 N, the radar's 10 m. Each tile is a small
mp4 holding one frame per calendar month from EPOCH to the newest month in
the set, so every tile of every scene plays against one clock. Coarser
levels (zoom 11 down to --min-z) are the same frames averaged down.

A tile's video covers only the part of the tile the scene covers (the
manifest gives the corners), since mp4 has no transparency.

This version resamples a scene's finished stack. Two scenes that share a
tile overwrite each other: the builder writing tiles natively, with a scene
cache per tile, is the next step.
"""
import argparse, json, os, subprocess, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build

EPOCH = '2014-10'            # Sentinel-1A's first full month
Z0 = 12                      # native level
TS = 512
R = 6378137.0
HALF = np.pi * R
FPS = 10
OUT = '/Users/Hig/Claude_projects/landslidescience/data/glaciers/s1_tiles'
SRC = '/Volumes/Nunatak/glacier_s1_build'


def mi(m):
    return (int(m[:4]) - int(EPOCH[:4])) * 12 + int(m[5:7]) - int(EPOCH[5:7])


def month_of(i):
    y, m = divmod(int(EPOCH[5:7]) - 1 + i, 12)
    return '%04d-%02d' % (int(EPOCH[:4]) + y, m + 1)


def res(z):
    return 2 * HALF / (TS * 2 ** z)


def lonlat(x, y):
    return [round(float(np.degrees(x / R)), 7), round(float(np.degrees(2 * np.arctan(np.exp(y / R)) - np.pi / 2)), 7)]


def level_frame(rgb, T, z, box):
    """rgb (h, w, 3) on the scene grid T -> the level's pixels gx0..gx1, gy0..gy1."""
    from scipy.ndimage import map_coordinates, gaussian_filter
    gx0, gy0, gx1, gy1 = box
    r = res(z); s = r / T[0]
    X = (np.arange(gx0, gx1) + 0.5) * r - HALF
    Y = HALF - (np.arange(gy0, gy1) + 0.5) * r
    col = (X - T[2]) / T[0] - 0.5
    row = (Y - T[5]) / T[4] - 0.5
    rr, cc = np.meshgrid(row, col, indexing='ij')
    out = np.empty((len(row), len(col), 3), np.uint8)
    for c in range(3):
        a = rgb[..., c].astype(np.float32)
        if s > 1.2:
            a = gaussian_filter(a, 0.45 * s)
        out[..., c] = np.clip(map_coordinates(a, [rr, cc], order=1, mode='nearest'), 0, 255)
    return out


def cover(T, w, h, z):
    """Whole level pixels inside the scene."""
    r = res(z)
    x0, x1 = T[2], T[2] + T[0] * w
    y1, y0 = T[5], T[5] + T[4] * h
    up = lambda v: int(np.ceil(v / 2.0)) * 2          # even edges: every piece of a tile then has even
    dn = lambda v: int(np.floor(v / 2.0)) * 2         # sides (h264 needs them) with no gap at a seam
    return (up((x0 + HALF) / r), up((HALF - y1) / r), dn((x1 + HALF) / r), dn((HALF - y0) / r))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('names', nargs='+')
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--min-z', type=int, default=8)
    ap.add_argument('--crf', type=int, default=20)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    mp = os.path.join(a.out, 'manifest.json')
    man = json.load(open(mp)) if os.path.exists(mp) else {'epoch': EPOCH, 'fps': FPS, 'tile': TS, 'z0': Z0, 'n': 0, 'tiles': {}}
    for name in a.names:
        z = np.load(os.path.join(SRC, name, 'stack.npz'))
        T = [float(v) for v in z['transform']]
        months = [str(m) for m in z['months']]
        vv, vh = z['vv'], z['vh']
        h, w = vv.shape[1:]
        at = {mi(m): k for k, m in enumerate(months)}
        first, last = min(at), max(at)
        man['n'] = max(man['n'], last + 1)
        # the frames that are this scene's own months; the others hold the month before (no acquisition)
        man.setdefault('scenes', {})[name] = sorted(at)
        n = man['n']
        # the tiles of every level, each with its open encoder
        jobs = []
        for lv in range(Z0, a.min_z - 1, -1):
            box = cover(T, w, h, lv)
            if box[2] - box[0] < 64 or box[3] - box[1] < 64:
                break
            for ty in range(box[1] // TS, (box[3] - 1) // TS + 1):
                for tx in range(box[0] // TS, (box[2] - 1) // TS + 1):
                    px0, py0 = max(box[0], tx * TS), max(box[1], ty * TS)
                    px1, py1 = min(box[2], (tx + 1) * TS), min(box[3], (ty + 1) * TS)
                    if px1 - px0 < 32 or py1 - py0 < 32:
                        continue
                    r = res(lv)
                    xa, xb = px0 * r - HALF, px1 * r - HALF
                    ya, yb = HALF - py0 * r, HALF - py1 * r
                    rel = '%d/%d/%d.mp4' % (lv, tx, ty)
                    fp = os.path.join(a.out, rel); os.makedirs(os.path.dirname(fp), exist_ok=True)
                    # every 5th frame a key frame: the player steps by seeking, and a seek
                    # decodes from the key frame before it
                    p = subprocess.Popen([build.FFMPEG, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                          '-s', '%dx%d' % (px1 - px0, py1 - py0), '-r', str(FPS), '-i', '-',
                                          '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', str(a.crf), '-g', '5',
                                          '-bf', '0', '-movflags', '+faststart', fp], stdin=subprocess.PIPE)
                    jobs.append({'z': lv, 'box': box, 'sl': (py0 - box[1], py1 - box[1], px0 - box[0], px1 - box[0]), 'p': p,
                                 'key': '%d/%d/%d' % (lv, tx, ty),
                                 'm': {'src': rel, 'scene': name, 'first': first, 'last': last, 'w': px1 - px0, 'h': py1 - py0,
                                       'coords': [lonlat(xa, ya), lonlat(xb, ya), lonlat(xb, yb), lonlat(xa, yb)]}})
        levels = sorted({j['z'] for j in jobs}, reverse=True)
        print('%s: %d months (%s to %s), %d tiles over zoom %d-%d' % (name, len(months), months[0], months[-1], len(jobs),
                                                                    levels[-1], levels[0]), flush=True)
        held = {lv: None for lv in levels}
        for i in range(n):
            if i in at:
                rgb = build.render(vv[at[i]], vh[at[i]])
                for lv in levels:
                    held[lv] = level_frame(rgb, T, lv, next(j['box'] for j in jobs if j['z'] == lv))
            for j in jobs:
                f = held[j['z']]
                y0, y1, x0, x1 = j['sl']
                if f is None:
                    j['p'].stdin.write(bytes((y1 - y0) * (x1 - x0) * 3))      # black before the first month
                else:
                    j['p'].stdin.write(np.ascontiguousarray(f[y0:y1, x0:x1]).tobytes())
        size = 0
        for j in jobs:
            j['p'].stdin.close(); j['p'].wait()
            size += os.path.getsize(os.path.join(a.out, j['m']['src']))
            man['tiles'][j['key']] = j['m']
        print('  %.1f MB' % (size / 1e6))
    json.dump(man, open(mp, 'w'))
    print('manifest: %d tiles, %d frames (%s to %s)' % (len(man['tiles']), man['n'], EPOCH, month_of(man['n'] - 1)))


if __name__ == '__main__':
    main()
