#!/opt/anaconda3/bin/python3
"""Spire-like and mesa-like ground in Alaska, picked from the terrain alone (no landslide information).
On a 150 m grid, for high ground with steep faces: how much of the ring just behind the crest stays high.
summit = local maximum within 1.5 km; relief = drop to the lowest ground within 2 km (>= 500 m, face >= 30 deg somewhere);
flatness = share of the 1 km disc within 60 m of the summit. Spires: smallest; mesas: largest."""
import json, sys
from concurrent.futures import ProcessPoolExecutor
from rasterio.warp import transform as tr
from scipy.ndimage import maximum_filter, minimum_filter, gaussian_gradient_magnitude
from lib import *
dx = 150.0; B = 90000.0
def disc(a): k = int(a / dx); y, x = np.ogrid[-k:k + 1, -k:k + 1]; return x * x + y * y <= k * k
def job(q):
    x0, y1 = q; n = int(B / dx) + 40
    lon, lat = tr('EPSG:3338', 'EPSG:4326', [x0 + B / 2], [y1 - B / 2])
    try: z = W.block_dem(x0 - 20 * dx, y1 + 20 * dx, n, n, dx, 64)
    except Exception: return []
    if z.max() < 300: return []
    f1 = disc(1000).astype(float); near = np.zeros_like(z)
    pk = (z == maximum_filter(z, footprint=disc(1500))) | (maximum_filter(z, footprint=disc(1000)) - z < 0)
    drop = z - minimum_filter(z, footprint=disc(2000))
    st = maximum_filter(np.degrees(np.arctan(gaussian_gradient_magnitude(z, 1) / dx)), footprint=disc(1500))
    out = []
    for j, i in zip(*np.nonzero(pk & (drop > 500) & (st > 32))):
        if not (20 <= j < n - 20 and 20 <= i < n - 20): continue
        w = z[j - 6:j + 7, i - 6:i + 7]; e = disc(900)[:13, :13]
        fl = float((w[e] > z[j, i] - 60).mean())
        X, Y = x0 - 20 * dx + (i + .5) * dx, y1 + 20 * dx - (j + .5) * dx
        out.append((fl, float(drop[j, i]), float(z[j, i]), float(st[j, i]), X, Y))
    return out
if __name__ == '__main__':
    xs = np.arange(-900000, 1500000, B); ys = np.arange(400000, 2400000, B)
    with ProcessPoolExecutor(5) as ex: rs = [r for q in ex.map(job, [(x, y) for x in xs for y in ys]) for r in q]
    a = np.array(rs); lon, lat = tr('EPSG:3338', 'EPSG:4326', a[:, 4].tolist(), a[:, 5].tolist())
    a = np.c_[a, lon, lat]; np.save(HERE / 'tables/summits.npy', a)
    print(len(a), 'summits; flatness percentiles', np.percentile(a[:, 0], [1, 10, 50, 90, 99]).round(3))
    # clusters: 20 km cells by mean over their summits, at least 4 summits for spires, 2 for mesas
    key = np.round(a[:, 4:6] / 20000).astype(int); uq, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True); inv = inv.ravel()
    mean = np.bincount(inv, a[:, 0]) / cnt; md = np.bincount(inv, a[:, 1]) / cnt; mx = np.array([a[inv == k, 0].max() for k in range(len(uq))])
    for nm, o in (('spires (steep drop, sharp)', np.argsort(mean - md / 2500)[:400]), ('mesas (flattest single summit)', np.argsort(-mx)[:400])):
        print(nm); sh = 0
        for k in o:
            if nm.startswith('spires') and cnt[k] < 8: continue
            s = a[inv == k]; q = s[np.argmin(s[:, 0] - s[:, 1] / 2500)] if nm.startswith('spires') else s[np.argmax(s[:, 0])]
            print(f'  lon {q[6]:.4f} lat {q[7]:.4f} flat {q[0]:.2f} drop {q[1]:.0f} z {q[2]:.0f} max slope {q[3]:.0f} | cell mean flat {mean[k]:.2f} drop {md[k]:.0f} n {cnt[k]}'); sh += 1
            if sh >= 12: break
