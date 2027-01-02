#!/opt/anaconda3/bin/python3
"""The audit squares as the methods page shows them (methods/audit/): the statewide map's own cells beside SCOOPS on the same ground.
export_audit.py DIR      one RGB PNG pair per square, 400 x 400 cells of 50 m, and audit/index.json
  <id>_a.png  R = map demand, G = SCOOPS demand, both as round(3.5 sqrt(kPa)) (0 = none, 255 = 5300 kPa or more), B = hillshade
  <id>_b.png  R = map log10 V x 20, G = SCOOPS log10 V x 20, B = 255 where the map has a value (land)"""
import json, math, sys
from pathlib import Path
import numpy as np, rasterio
from PIL import Image
from rasterio.windows import Window
from rasterio.warp import transform
from state import ground
HERE = Path(__file__).resolve().parent; out = Path(sys.argv[1]); dst = HERE / 'methods/audit'; dst.mkdir(exist_ok=True); nc = 400; dx = 50.0
NAMES = {(60.6, -141.5): 'St. Elias Mountains', (63.6, -144.4): 'Eastern Alaska Range, north side', (67.8, -153.8): 'Central Brooks Range', (63.1, -162.1): 'Nulato Hills',
         (68.3, -146.8): 'Northeastern Brooks Range', (61.2, -147.5): 'Chugach Mountains', (55.7, -160.3): 'Alaska Peninsula', (67.6, -146.2): 'Southern edge of the Brooks Range',
         (61.3, -153.1): 'Alaska Range west of Cook Inlet', (59.1, -137.0): 'Fairweather Range', (56.7, -134.7): 'Baranof Island', (67.8, -149.1): 'Brooks Range near Atigun Pass'}
enc = lambda v: np.where(v > 0, np.clip(np.round(3.5 * np.sqrt(np.maximum(v, 0))), 1, 255), 0).astype(np.uint8)
d = rasterio.open(out / 'demand.vrt'); lv = rasterio.open(out / 'logv.vrt'); idx = []
for jf in sorted(out.glob('audit_*.json')):
    r, c = map(int, jf.stem.split('_')[1:]); o = json.loads(jf.read_text()); a = np.load(jf.with_suffix('.npz')); r0, c0 = r - nc // 2, c - nc // 2; x, y = d.transform * (c0, r0)
    g = d.read(1, window=Window(c0, r0, nc, nc)); assert np.array_equal(np.nan_to_num(g, nan=-1), np.nan_to_num(a['g'], nan=-1)), 'the map changed since the audit'
    z, sea = ground(x, y, nc); gy, gx = np.gradient(z, dx); az, al = math.radians(315), math.radians(45)
    hs = np.clip((math.sin(al) + math.cos(al) * (-gx * math.sin(az) + gy * math.cos(az))) / np.sqrt(1 + gx * gx + gy * gy), 0, 1)
    land = np.isfinite(g) & ~sea; ref = np.where(land, a['ref'], 0); gm = np.where(land, g, 0); L = lv.read(1, window=Window(c0, r0, nc, nc))
    lg = lambda v, m: np.where(m & np.isfinite(v) & (v > 0), np.clip(np.round(v * 20), 1, 255), 0).astype(np.uint8)
    Image.fromarray(np.dstack([enc(gm), enc(ref), np.round(hs * 255).astype(np.uint8)])).save(dst / f'{jf.stem}_a.png', optimize=True)
    Image.fromarray(np.dstack([lg(L, gm > 0), lg(np.log10(np.maximum(a['vol'], 1)), ref > 0), (land * 255).astype(np.uint8)])).save(dst / f'{jf.stem}_b.png', optimize=True)
    xs, ys = [x, x + nc * dx, x, x + nc * dx], [y, y, y - nc * dx, y - nc * dx]; lo, la = transform(d.crs, 'EPSG:4326', xs, ys)
    nm = min(NAMES, key=lambda k: (k[0] - o['lat']) ** 2 + ((k[1] - o['lon']) * .5) ** 2)
    idx.append(dict(id=jf.stem, name=NAMES[nm], lat=round(o['lat'], 4), lon=round(o['lon'], 4), corners=[[round(b, 5), round(a_, 5)] for a_, b in zip(lo, la)],
                    ratio=round(o['ratio'], 3), r=round(o['r'], 3), iou=round(o['iou'], 3), within30=round(o['within30'], 3), needs=round(o['needs_s'], 3), land=round(float(land.mean()), 3)))
    print(jf.stem, NAMES[nm], (dst / f'{jf.stem}_a.png').stat().st_size // 1024, 'KB', (dst / f'{jf.stem}_b.png').stat().st_size // 1024, 'KB', flush=True)
idx.sort(key=lambda o: -o['needs']); (dst / 'index.json').write_text(json.dumps(idx)); print(len(idx), 'squares')
