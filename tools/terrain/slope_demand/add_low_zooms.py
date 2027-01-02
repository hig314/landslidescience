#!/opt/anaconda3/bin/python3
"""Add zooms 0-2 to a PMTiles archive that starts at zoom 3 (one-off for the global archives baked before globe_tiles.py made them itself).

add_low_zooms.py ARCHIVE.pmtiles [...]     rewrites each in place (through ARCHIVE.tmp), tiles otherwise byte for byte

Why: the map is a globe, and MapLibre's zoom falls as the view nears a pole at a fixed height (by log2 cos latitude, 3.5 levels at 85
degrees), so a source that starts at zoom 3 vanishes there. Lower tiles are the average of the coloured picture, as in globe_tiles.py."""
import io, sys, os
import numpy as np
from PIL import Image
from pmtiles.reader import Reader, MmapSource, all_tiles
from pmtiles.writer import Writer
from pmtiles.tile import zxy_to_tileid, TileType
def premul(a): f = a.astype(np.float32) / 255; f[..., :3] *= f[..., 3:4]; return f
def run(path):
    with open(path, 'rb') as f:
        src = MmapSource(f); rd = Reader(src); h = rd.header(); meta = rd.metadata()
        if h['min_zoom'] == 0: print(path, 'already starts at zoom 0'); return
        if h['min_zoom'] != 3: sys.exit(f'{path}: starts at zoom {h["min_zoom"]}, expected 3')
        fmt = 'WEBP' if h['tile_type'] == TileType.WEBP else 'PNG'; cur = {}
        for x in range(8):
            for y in range(8):
                b = rd.get(3, x, y)
                if b: cur[(x, y)] = premul(np.array(Image.open(io.BytesIO(bytes(b))).convert('RGBA')))
        low = {}
        for z in (2, 1, 0):
            nxt = {}
            for X in range(2 ** z):
                for Y in range(2 ** z):
                    kids = [(i, j, cur.get((2 * X + i, 2 * Y + j))) for i in (0, 1) for j in (0, 1)]
                    if all(k[2] is None for k in kids): continue
                    fl = np.zeros((512, 512, 4), np.float32)
                    for i, j, k in kids:
                        if k is not None: fl[j * 256:(j + 1) * 256, i * 256:(i + 1) * 256] = k
                    nxt[(X, Y)] = fl.reshape(256, 2, 256, 2, 4).mean((1, 3))
            for (X, Y), fl in nxt.items():
                a = fl[..., 3:4]; img = (np.concatenate([np.where(a > 1e-4, fl[..., :3] / np.maximum(a, 1e-4), 0), a], -1).clip(0, 1) * 255 + .5).astype(np.uint8); o = io.BytesIO()
                Image.fromarray(img, 'RGBA').save(o, fmt, **(dict(quality=85) if fmt == 'WEBP' else dict(optimize=True))); low[zxy_to_tileid(z, X, Y)] = o.getvalue()
            cur = nxt
        tmp = path + '.tmp'; n = 0
        with open(tmp, 'wb') as out:
            w = Writer(out)
            for tid in sorted(low): w.write_tile(tid, low[tid])
            for (z, x, y), data in all_tiles(src):
                w.write_tile(zxy_to_tileid(z, x, y), bytes(data)); n += 1
                if n % 200000 == 0: print(path, n, 'tiles copied', flush=True)
            hh = dict(h); hh['min_zoom'] = 0; meta = dict(meta); meta['minzoom'] = 0 if 'minzoom' in meta else meta.get('minzoom', 0)
            w.finalize(hh, meta)
    os.replace(tmp, path); print(path, 'done:', len(low), 'low tiles added,', n, 'copied', flush=True)
if __name__ == '__main__':
    for p in sys.argv[1:]: run(p)
