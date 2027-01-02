#!/opt/anaconda3/bin/python3
"""How much would depth matter beside a deep fjord? Upper Lynn Canal / Taiya and Chilkoot Inlets: flat sea, ETOPO, and assumed U-shaped floors."""
from real import *
from shape import demand
from rasterio.warp import transform as tf
from scipy.ndimage import distance_transform_edt as edt, label
sys.path.insert(0, str(HERE.parent)); import water_mask_global as WM
dx, n = 50.0, 900; (cx,), (cy,) = tf('EPSG:4326', 'EPSG:3338', [-135.35], [59.30]); x0, y1 = cx - n / 2 * dx, cy + n / 2 * dx
z = W.block_dem(x0, y1, n, n, dx, 256).astype(float); lab, k = label(z < 1.0); size = np.bincount(lab.ravel()); size[0] = 0; sea = size[lab] > 2000; d = edt(sea) * dx
xx, yy = np.meshgrid(x0 + (np.arange(n) + .5) * dx, y1 - (np.arange(n) + .5) * dx); lo, la = [np.array(v).reshape(n, n) for v in tf('EPSG:3338', 'EPSG:4326', xx.ravel(), yy.ravel())]
E = WM.etopo(); et = np.maximum(-E[((90 - la) * 60).astype(int), ((lo + 180) * 60).astype(int)].astype(float), 0)
print('sea share', round(float(sea.mean()), 2), 'ETOPO depth under it: median, p90, max', np.percentile(et[sea], [50, 90, 100]))
near = ~sea & (edt(~sea) * dx < 1500); near[:120] = near[-120:] = False; near[:, :120] = near[:, -120:] = False
for nm, dep in (('flat', 0 * d), ('ETOPO', et), ('U, 100 m', 100 * (1 - np.exp(-d * .6 / 100))), ('U, 200 m', 200 * (1 - np.exp(-d * .6 / 200))), ('U, 400 m', 400 * (1 - np.exp(-d * .6 / 400)))):
    v = demand(np.where(sea, -dep, z)[::-1], dx)[0][::-1][near]; print(f'{nm:10s} mean demand within 1.5 km of the shore {v.mean():.0f} kPa, p95 {np.percentile(v, 95):.0f}', flush=True)
