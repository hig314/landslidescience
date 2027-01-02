#!/opt/anaconda3/bin/python3
"""A simple guess at fjord depth, tested on the 1977-84 NOS soundings of Kachemak Bay's fjord arms, and what the guess does to the demand.
Rule: the floor falls away from the shore at a fraction k of the slope of the wall above it, and flattens at a depth cap:
depth = C (1 - exp(-k tan(wall) d / C)). k and C fitted on the western half of the fjord water, tested on the eastern, and the reverse."""
import json, csv
from real import *
from shape import demand
from rasterio.warp import transform as tf
from scipy.ndimage import distance_transform_edt as edt, label, uniform_filter, maximum_filter
from scipy.interpolate import griddata
from scipy.optimize import minimize
sys.path.insert(0, str(HERE.parent)); import water_mask_global as WM
a = np.genfromtxt('/Volumes/Nunatak/lidar_build/obs/soundings/nos_1977_1984_20261031.csv', delimiter=',', skip_header=1, usecols=(0, 1, 2))
X, Y = map(np.array, tf('EPSG:6334', 'EPSG:3338', a[:, 0], a[:, 1])); dx = 50.0
(cx,), (cy,) = tf('EPSG:4326', 'EPSG:3338', [-151.35], [59.52]); n = 1000
x0, y1 = round(cx / 50) * 50 - n / 2 * dx, round(cy / 50) * 50 + n / 2 * dx
z = W.block_dem(x0, y1, n, n, dx, 256).astype(float)
lab, k = label(z < 1.0); size = np.bincount(lab.ravel()); size[0] = 0; sea = size[lab] > 2000
d = edt(sea) * dx; land = np.where(sea, 0, z)
gy, gx = np.gradient(uniform_filter(land, 3), dx); g = np.hypot(gx, gy); ok = ~sea & (edt(~sea) * dx < 1000)
f = lambda v: uniform_filter(v, 21); sl = np.where(ok, g, 0); wall0 = f(sl) / np.maximum(f(ok.astype(float)), 1e-6)
ix = edt(sea, return_distances=False, return_indices=True); wall = wall0[ix[0], ix[1]]
half = maximum_filter(np.where(sea, d, 0), size=61)
j = ((X - x0) / dx).astype(int); i = ((y1 - Y) / dx).astype(int); q = (i >= 0) & (i < n) & (j >= 0) & (j < n); i, j, zz = i[q], j[q], a[q, 2]
s = np.zeros((n, n)); c = np.zeros((n, n)); np.add.at(s, (i, j), zz); np.add.at(c, (i, j), 1); has = (c > 0) & sea; obs = np.where(has, -s / np.maximum(c, 1), np.nan)
fj = has & (half < 1500) & (d > 75); print('water cells with soundings', int(has.sum()), 'in fjord arms (half-width < 1.5 km)', int(fj.sum()), 'median depth %.0f p90 %.0f' % tuple(np.percentile(obs[fj], [50, 90])))
rule = lambda p, d, w: p[1] * (1 - np.exp(-p[0] * w * d / p[1]))
E = WM.etopo(); LON, LAT = [np.array(v).reshape(n, n) for v in tf('EPSG:3338', 'EPSG:4326', (x0 + (np.arange(n)[None] + .5) * dx + np.zeros((n, 1))).ravel(), (y1 - (np.arange(n)[:, None] + .5) * dx + np.zeros((1, n))).ravel())]
et = np.maximum(-E[((90 - LAT) * 60).astype(int), ((LON + 180) * 60).astype(int)].astype(float), 0)
col = np.arange(n)[None] + np.zeros((n, 1)); mid = np.median(col[fj]); P = []; pred = np.full((n, n), np.nan)
for A, B in ((col < mid, col >= mid), (col >= mid, col < mid)):
    t = fj & A; p = minimize(lambda p: np.abs(rule(np.abs(p) + 1e-6, d[t], wall[t]) - obs[t]).mean(), [.5, 80.], method='Nelder-Mead').x; p = np.abs(p); P.append(p.tolist()); u = B & sea; pred[u] = rule(p, d[u], wall[u])
mae = lambda v: (round(float(np.abs(v[fj] - obs[fj]).mean()), 1), round(float(np.median(v[fj] - obs[fj])), 1), round(float(np.corrcoef(v[fj], obs[fj])[0, 1]), 2))
print('fits (k, cap m)', np.round(P, 2).tolist()); print('held out: mean abs error, median error, r | rule', mae(pred), '| ETOPO 60s', mae(et), '| flat sea', round(float(obs[fj].mean()), 1), '| constant median', round(float(np.abs(obs[fj] - np.median(obs[fj])).mean()), 1))
yy, xx = np.nonzero(has | (~sea & (edt(~sea) <= 1.5))); val = np.where(has, -np.nan_to_num(obs), 0)[yy, xx]
true = np.where(sea, griddata((yy, xx), val, tuple(np.mgrid[0:n, 0:n]), method='linear', fill_value=0), z)
near = edt(~fj) * dx < 1500; near[:120] = near[-120:] = False; near[:, :120] = near[:, -120:] = False; near &= ~sea
G0 = {k: demand(v[::-1], dx)[0][::-1] for k, v in dict(soundings=true, flat=np.where(sea, 0, z), etopo=np.where(sea, -et, z), rule=np.where(sea, -np.nan_to_num(pred), z)).items()}
T = G0['soundings'][near]; print('land within 1.5 km of sounded fjord: cells', T.size, 'mean demand with real depths %.0f kPa' % T.mean())
out = dict(P=P, rule=mae(pred), etopo=mae(et), demand={})
for k in ('flat', 'etopo', 'rule'):
    v = G0[k][near]; o = out['demand'][k] = dict(mean=float(v.mean()), mae=float(np.abs(v - T).mean()), r=float(np.corrcoef(v, T)[0, 1]), true=float(T.mean())); print(k, {a: round(b, 3) for a, b in o.items()})
json.dump(out, open(HERE / 'tables/fjord.json', 'w'))
