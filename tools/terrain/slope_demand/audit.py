#!/opt/anaconda3/bin/python3
"""SCOOPS on random 20 km squares of the finished statewide map, same ground (no ice, sea floor), phi 15, 1.07e7..1e11 m3.
Centres: seed 20261228, uniform over mapped cells that demand more than 50 kPa, at least 60 km apart.  audit.py DIR [n]"""
import json
from real import *
from state import ground, PHI, on_grid
from rasterio.windows import Window
out = Path(sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 12; rng = np.random.default_rng(20261228); dx = 50.0; nc, m = 400, 280
d = rasterio.open(out / 'demand.vrt'); C = []
while len(C) < N:
    r, c = int(rng.integers(nc, d.height - nc)), int(rng.integers(nc, d.width - nc)); v = d.read(1, window=Window(c, r, 1, 1))[0, 0]
    if v > 50 and all(math.hypot(r - a, c - b) * dx > 60000 for a, b in C): C.append((r, c))
res = []
for r, c in C:
    jf = out / f'audit_{r}_{c}.json'
    if jf.exists(): res.append(json.loads(jf.read_text())); continue        # done before a pause
    r0, c0 = r - nc // 2, c - nc // 2; x, y = d.transform * (c0, r0); g = d.read(1, window=Window(c0, r0, nc, nc)); n = nc + 2 * m
    z, sea = ground(x - m * dx, y + m * dx, n); t = time.time(); s = scoops_ref(z[::-1].copy(), dx, phi=PHI, workers=7, vtop=1e11); k = slice(m, -m); ref, vol = s[0][::-1][k, k], s[1][::-1][k, k]
    ok = np.isfinite(g) & ~sea[k, k]; o = score(np.where(ok, g, 0), np.where(ok, ref, 0)); lv = rasterio.open(out / 'logv.vrt').read(1, window=Window(c0, r0, nc, nc)); u = ok & (g > 50) & (ref > 50)
    lo, la = on_grid(x + nc / 2 * dx, y - nc / 2 * dx, 1, 1.0); o.update(lon=float(lo[0, 0]), lat=float(la[0, 0]), size_dex=float(np.median(np.abs(lv[u] - np.log10(vol[u])))), sec=time.time() - t); res.append(o)
    np.savez_compressed(out / f'audit_{r}_{c}.npz', g=g, ref=ref.astype(np.float32), vol=vol.astype(np.float32)); jf.write_text(json.dumps(o)); print({a: round(b, 3) for a, b in o.items()}, flush=True)
json.dump(res, open(HERE / ('tables/audit.json' if PHI == 15 else f'tables/audit_phi{PHI:g}.json'), 'w')); print('median', {k: round(float(np.median([o[k] for o in res if k in o])), 3) for k in ('ratio', 'sd_dex', 'r', 'iou', 'within30', 'size_dex')})
