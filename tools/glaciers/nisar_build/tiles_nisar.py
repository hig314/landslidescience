"""Video tiles of a NISAR layer for /glaciers/ (NISAR timelapse, step 7).

    tiles_nisar.py NAME A164 [--palette hh_hv] [--out DIR] [--zmin 8]

The same tile scheme as the Sentinel-1 tiles (tools/glaciers/s1_build/tiles.py,
version 2: 512 px tiles on the web map's grid, zoom 12 native, coarser levels the
zoom-12 pixels averaged in whole blocks, one frame per calendar month, a month
with no pass holding the month before), in its OWN manifest with its own epoch
(the first NISAR month), served at /glaciers/timelapse/nisar/. The stored months
(fetch.py) are already on the zoom-12 grid, so a tile is a crop; where the area
ends inside a tile, the tile is cut to the area and its corners say so.
Keys are 'a/z/x/y' (ascending) or 'd/...', as in the S1 manifest.

Output: OUT/tiles/<manifest>/ (a/..., d/..., manifest.json). With several areas
or tracks the manifest is merged (tiles of this layer replaced, others kept).
"""
import argparse, glob, hashlib, json, math, os, subprocess, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render as rd                                     # noqa: E402

OUT = '/Volumes/Nunatak/glacier_nisar'
FFMPEG = '/opt/homebrew/bin/ffmpeg'
FPS = 10                     # frames stored per second of video; the player seeks, it does not play
VERSION = 2
R = 6378137.0
HALF = math.pi * R


def lonlat(x, y):
    return round(x / R * 180 / math.pi, 7), round(math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2), 7)


def cal(m0, m1):
    y, m = int(m0[:4]), int(m0[5:7]); out = []
    while f'{y:04d}-{m:02d}' <= m1:
        out.append(f'{y:04d}-{m:02d}'); m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('layer')
    ap.add_argument('--palette', default='hh_hv')
    ap.add_argument('--manifest', default='nisar')
    ap.add_argument('--zmin', type=int, default=8)
    ap.add_argument('--crf', type=int, default=20)
    a = ap.parse_args()
    od = os.path.join(OUT, a.name); ld = os.path.join(od, a.layer)
    g = json.load(open(os.path.join(od, 'grid.json')))
    have = sorted(os.path.basename(f)[:7] for f in glob.glob(os.path.join(ld, '*.npz')) if '.part' not in f)
    td = os.path.join(OUT, 'tiles', a.manifest); os.makedirs(td, exist_ok=True)
    mp = os.path.join(td, 'manifest.json')
    man = json.load(open(mp)) if os.path.exists(mp) else {'tiles': {}, 'scenes': {}}
    scene = f'nisar_{a.name}_{a.layer}'
    d = a.layer[0].lower()                               # 'a' or 'd'
    # one clock for the whole manifest; another layer's tiles hold frame numbers on the old clock
    epoch, last = have[0], have[-1]
    others = [k for k, v in man['scenes'].items() if k != scene]
    if man.get('epoch') and others:
        old_months = cal(man['epoch'], '2100-01')[:man['n']]
        if min(epoch, man['epoch']) != man['epoch'] or max(last, old_months[-1]) != old_months[-1]:
            raise SystemExit(f'this layer would change the clock ({man["epoch"]}, {man["n"]} frames) under {others}: rebuild those too')
        epoch, last = man['epoch'], old_months[-1]
    months = cal(epoch, last)
    real = [months.index(m) for m in have]
    print(f'{len(have)} months with a pass, clock {months[0]}..{months[-1]} ({len(months)} frames)', flush=True)

    t0 = time.time()
    W, H = g['w'], g['h']
    # the rendered months at zoom 12, then each coarser level by block means
    frames = {}
    for m in have:
        z = np.load(os.path.join(ld, m + '.npz'))
        hh = rd.lee(z['hh'].astype(np.float32)); hv = rd.lee(z['hv'].astype(np.float32))
        frames[m] = rd.paint(hh, hv, a.palette)
        del hh, hv
        print(f'  rendered {m} ({time.time() - t0:.0f} s)', flush=True)
    sig_base = f'{VERSION}|{FPS}|{a.palette}|{",".join(have)}|{months[0]}'
    tx0, ty0, tx1, ty1 = g['tiles_x0y0x1y1']
    # drop this layer's old tiles from the manifest
    man['tiles'] = {k: v for k, v in man['tiles'].items() if scene not in v['scenes']}
    n_tiles = 0
    for zl in range(12, a.zmin - 1, -1):
        f = 2 ** (12 - zl)
        if f > 1:                                        # halve the level above, one month at a time
            for m in frames:
                fr = frames[m]; h2, w2 = fr.shape[0] // 2, fr.shape[1] // 2
                frames[m] = fr.reshape(h2, 2, w2, 2, 3).astype(np.float32).mean((1, 3)).round().astype(np.uint8)
        lvl = frames
        span = 2 * HALF / 2 ** zl                        # Mercator m per tile at this level
        pxm = g['px'] * f                                # Mercator m per pixel at this level
        gx1 = g['x0'] + W * g['px']; gy0 = g['y1'] - H * g['px']
        for zy in range(int((HALF - g['y1']) // span), int((HALF - gy0 - 1e-6) // span) + 1):
            for zx in range(int((g['x0'] + HALF) // span), int((gx1 - 1e-6 + HALF) // span) + 1):
                bx0 = max(-HALF + zx * span, g['x0']); bx1 = min(-HALF + (zx + 1) * span, gx1)
                by1 = min(HALF - zy * span, g['y1']); by0 = max(HALF - (zy + 1) * span, gy0)
                c0 = int(round((bx0 - g['x0']) / pxm)); c1 = int(round((bx1 - g['x0']) / pxm))
                r0 = int(round((g['y1'] - by1) / pxm)); r1 = int(round((g['y1'] - by0) / pxm))
                w, h = c1 - c0, r1 - r0
                if w < 2 or h < 2:
                    continue
                key = f'{d}/{zl}/{zx}/{zy}'
                src = key + '.mp4'
                fp = os.path.join(td, src); os.makedirs(os.path.dirname(fp), exist_ok=True)
                ew, eh = w + (w % 2), h + (h % 2)        # yuv420p wants even sizes
                p = subprocess.Popen([FFMPEG, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                      '-s', f'{ew}x{eh}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-threads', '2',
                                      '-pix_fmt', 'yuv420p', '-crf', str(a.crf), '-g', '5', '-bf', '0',
                                      '-movflags', '+faststart', fp], stdin=subprocess.PIPE)
                last = None
                for m in months:
                    if m in lvl:
                        last = np.ascontiguousarray(np.pad(lvl[m][r0:r1, c0:c1], ((0, eh - h), (0, ew - w), (0, 0)), mode='edge'))
                    p.stdin.write((last if last is not None else np.zeros((eh, ew, 3), np.uint8)).tobytes())
                p.stdin.close(); p.wait()
                x0_, y1_ = lonlat(bx0, by1); x1_, y0_ = lonlat(bx0 + ew * pxm, by1 - eh * pxm)
                man['tiles'][key] = {'src': src, 'scenes': [scene], 'first': real[0], 'last': len(months) - 1,
                                     'nreal': len(real), 'w': ew, 'h': eh,
                                     'v': hashlib.md5((sig_base + key).encode()).hexdigest()[:10],
                                     'coords': [[x0_, y1_], [x1_, y1_], [x1_, y0_], [x0_, y0_]]}
                n_tiles += 1
        print(f'  level {zl} done, {n_tiles} tiles so far ({time.time() - t0:.0f} s)', flush=True)
    # the pass's own date for each frame that has one (Hig, 2026-11-29: show the precise date)
    dates = {str(months.index(m)): str(np.load(os.path.join(ld, m + '.npz'))['start'])[:10] for m in have}
    man['scenes'][scene] = {'dir': d, 'id': None, 'kind': 'nisar', 'grade': 'good', 'months': real, 'dates': dates,
                            'track': a.layer, 'palette': a.palette}
    man.update({'epoch': months[0], 'fps': FPS, 'tile': 512, 'z0': 12, 'version': VERSION, 'n': len(months),
                'built': time.strftime('%Y-%m-%dT%H:%M:%S'), 'sensor': 'NISAR L-band'})
    json.dump(man, open(mp, 'w'))
    print(f'{n_tiles} tiles, manifest {mp}, {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
