"""Stage 2 of the registration experiment: tie a build's scenes to Sentinel-2.

For each clear summer Sentinel-2 NIR image in OUT/NAME/ref/s2_<date>.tif (on the
build grid), the build's scenes within +-DAYS of it are shifted by registration.json
(stage 1, register.py) and their median compared with the optical waterline:
land/water edges (Otsu threshold of each image) found along rows (east-west
shift) and columns (north-south), each optical edge paired with the nearest radar
edge of the same polarity within 200 m, kept only on low ground (Copernicus DEM in
ref/cop.tif under --max-dem m) where the stale-DEM displacement is small. The tie
is the median over the dates; per-date values show whether anything drifts.
The same is printed for the unregistered scenes for comparison.

    tie_s2.py NAME [--days 20] [--max-dem 10]
adds 'tie' to registration.json: dx, dy in px (applied on top of each scene's own).
"""
import argparse, datetime as dt, glob, json, os, re, sys
import numpy as np
import rasterio
from scipy.ndimage import gaussian_filter, shift as nd_shift

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import facekit as fk                                    # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('name')
ap.add_argument('--days', type=int, default=20)
ap.add_argument('--max-dem', type=float, default=10)
ap.add_argument('--write', action='store_true', help='store the tie in registration.json')
a = ap.parse_args()
d = os.path.join(fk.OUT, a.name)
R = json.load(open(os.path.join(d, 'registration.json')))
dem = rasterio.open(os.path.join(d, 'ref', 'cop.tif')).read(1)


def otsu(x):
    h, e = np.histogram(x[np.isfinite(x)], 256); c = (e[:-1] + e[1:]) / 2; w = np.cumsum(h); mu = np.cumsum(h * c)
    return c[np.argmax((mu[-1] * w / w[-1] - mu) ** 2 / (w * (w[-1] - w) + 1e-9))]


def cross(img, axis):
    b = gaussian_filter(img, 1.2); b = b - otsu(b); b = b if axis == 1 else b.T
    out = {}
    for r in range(b.shape[0]):
        row = b[r]; k = np.where(np.sign(row[:-1]) * np.sign(row[1:]) < 0)[0]
        for j in k:
            out.setdefault((r, 1 if row[j + 1] > row[j] else -1), []).append(j + row[j] / (row[j] - row[j + 1]))
    return {k: np.array(v) for k, v in out.items()}


def offset(radar, ref_cross):
    """Median (east, north) offset of radar minus optical, in px, low ground only."""
    res = []
    for ax in (1, 0):
        c = cross(radar, ax); v = []
        for (r, p), xr in ref_cross[ax].items():
            xt = c.get((r, p))
            if xt is None:
                continue
            for x in xr:
                j = np.argmin(np.abs(xt - x)); dd = xt[j] - x
                h = dem[r, int(x)] if ax == 1 else dem[int(x), r]
                if abs(dd) < 20 and h < a.max_dem:
                    v.append(dd)
        res.append((np.median(v) if v else np.nan, len(v)))
    (e, ne), (s, ns) = res
    return e, -s, ne, ns                                     # +east, +north (px)


sc = R['scenes']
when = [dt.datetime.fromisoformat(s['when']) for s in sc]
rows = []
print('S2 date      scenes  unregistered E / N (m)   registered E / N (m)   edges')
for fp in sorted(glob.glob(os.path.join(d, 'ref', 's2_*.tif'))):
    day = dt.datetime.strptime(os.path.basename(fp)[3:13], '%Y-%m-%d')
    opt = np.log(np.maximum(rasterio.open(fp).read(1).astype(np.float32), 1))
    rc = {ax: cross(opt, ax) for ax in (1, 0)}
    near = [i for i, w in enumerate(when) if abs((w - day).days) <= a.days and sc[i]['valid'] >= 0.5]
    if len(near) < 2:
        print(day.date(), 'too few scenes'); continue
    imgs0, imgs1 = [], []
    for i in near:
        z = np.load(os.path.join(d, 'scenes', sc[i]['scene'] + '.npz'))
        x = np.nan_to_num(z['vv'].astype(np.float32) + z['vh'].astype(np.float32), nan=-40)
        imgs0.append(x); imgs1.append(nd_shift(x, (sc[i]['dy'], sc[i]['dx']), order=1, mode='nearest'))
    e0, n0, *_ = offset(np.median(imgs0, 0), rc)
    e1, n1, ne, nn = offset(np.median(imgs1, 0), rc)
    rows.append((day, e1, n1))
    print(f'{day.date()}  {len(near):3d}     {e0 * 10:+6.0f} / {n0 * 10:+5.0f}           {e1 * 10:+6.0f} / {n1 * 10:+5.0f}        {ne}/{nn}')
E = np.array([r[1] for r in rows]); N = np.array([r[2] for r in rows])
tie = {'dx': float(-np.median(E)), 'dy': float(np.median(N))}        # move east by -E; north offset n -> move down by +n px
print(f'tie: move scenes {tie["dx"] * 10:+.0f} m east, {-tie["dy"] * 10:+.0f} m north; '
      f'per-date spread after tie E {np.std(E - np.median(E)) * 10:.0f} m, N {np.std(N - np.median(N)) * 10:.0f} m')
if a.write:
    R['tie'] = {**tie, 'dates': [str(r[0].date()) for r in rows], 'max_dem': a.max_dem, 'days': a.days}
    json.dump(R, open(os.path.join(d, 'registration.json'), 'w'), indent=1)
    print('written')
