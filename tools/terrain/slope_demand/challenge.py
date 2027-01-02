#!/opt/anaconda3/bin/python3
"""Attempts to break the slope-only geometric estimate."""
import json, subprocess, sys
import real
from real import *
from rasterio.warp import reproject, Resampling
out = {}
def line(tag, o): out[tag] = o; print(f"{tag:44s} ratio {o.get('ratio', 0):.2f} sd {o.get('sd_dex', 0):.3f} r {o.get('r', 0):.3f} in30 {o.get('within30', 0):.2f} iou {o['iou']:.2f} needs {o['needs_s']:.2f}/{o['needs_g']:.2f} max {o.get('max_s', 0):.0f}/{o.get('max_g', 0):.0f}", flush=True)
print('--- 1. other friction angles (references tag p<phi>)')
AT = dict(chugach='-148.81,61.38', talkeetna='-148.10790,61.99785', spire_kichatna='-152.75,62.42', mesa_wrangell='-143.8435,62.2169')
for phi in (15, 25, 30):
    for s, at in AT.items():
        d = MP / f'vlev_{s}_p{phi}'
        if not (d / 'stats.json').exists():
            subprocess.run([sys.executable, '-W', 'ignore', 'vlevels.py', '--name', s, f'--at={at}', '--tag', f'p{phi}', '--phi', str(phi), '--levels', '200,100,50', '--workers', '7'], cwd=HERE.parent / 'scoops_dev', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        z, dx, p, *_ = load(s); r = rasterio.open(d / 'block.tif').read(1)[::-1]
        line(f'phi {phi} {s}', score(footprint_first(z, dx, phi=float(phi))[0][p:-p, p:-p], r))
print('--- 2. the independent fine-lattice search, single decades')
for s, k in (('chena', 7), ('chugach', 8), ('talkeetna', 8)):
    z, dx, p, *_ = load(s)
    q = rasterio.open(glob.glob(str(MP / f'v{k}_finerec_{s}/blocks/*[0-9].tif'))[0]); d = rasterio.open(MP / f'vlev_{s}_g7/block.tif')
    ref = np.zeros((d.height, d.width), np.float32)
    reproject(q.read(1), ref, src_transform=q.transform, src_crs=q.crs, dst_transform=d.transform, dst_crs=d.crs, resampling=Resampling.nearest, dst_nodata=-1)
    g = footprint_first(z, dx, vmin=10.0 ** k, vmax=10.0 ** (k + 1))[0][p:-p, p:-p][::-1]; ok = ref >= 0
    line(f'fine lattice 1e{k} {s}', score(np.where(ok, g, 0)[ok][None], ref[ok][None]))
print('--- 3. does the residual know about curvature, or about what is beyond the crest?')
from scipy.stats import spearmanr
rows = []; A = 500.0
for s in sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7'))):
    z, dx, p, ref, vol, _ = load(s); c = slice(p, -p)
    g, am = footprint_first(z, dx); b, k1, k2, zx, zy = forms(z, dx, A)
    # ground half a footprint up and down the fall line from each cell: mean slope of the upper and of the lower half
    jj, ii = np.mgrid[p:z.shape[0] - p, p:z.shape[0] - p]; h = np.hypot(zx, zy)[c, c] + 1e-9; ux, uy = zx[c, c] / h, zy[c, c] / h
    from scipy.ndimage import map_coordinates as mc
    at = lambda d: mc(z, [jj + uy * d / dx, ii + ux * d / dx], order=1)
    up, dn = (at(2 * A) - z[c, c]) / (2 * A), (z[c, c] - at(-2 * A)) / (2 * A)
    pos = (z[c, c] - fftconvolve(z, kernels(1000., dx)[5], mode='same')[c, c]) / 1000
    m = (ref > 50) & (g[c, c] > 0); t = np.zeros_like(m); t[::6, ::6] = True; m &= t
    rows.append(np.c_[np.log10(g[c, c][m] / ref[m]), k1[c, c][m] * A, k2[c, c][m] * A, up[m], dn[m], pos[m], np.degrees(b[c, c][m]), np.full(m.sum(), s.startswith('spire') * 1 + s.startswith('mesa') * 2)])
a = np.concatenate(rows); np.save(HERE / 'tables/resid.npy', a.astype(np.float32)); print(len(a), 'cells')
names = ['curvature down slope x500 m', 'curvature across slope x500 m', 'mean gradient 1 km upslope (neg = beyond crest)', 'mean gradient 1 km downslope', 'height above 1 km surroundings', 'slope at 500 m']
for i, n in enumerate(names, 1):
    q = np.percentile(a[:, i], [0, 10, 25, 50, 75, 90, 100]); md = [round(float(10 ** np.median(a[(a[:, i] >= q[k]) & (a[:, i] <= q[k + 1]), 0])), 3) for k in range(6)]
    print(f'  {n:50s} spearman {spearmanr(a[:, i], a[:, 0])[0]:+.2f}  ratio by bin {md}  edges {q[1:-1].round(2).tolist()}')
X = np.c_[np.ones(len(a)), a[:, 1:7]]; co, *_ = np.linalg.lstsq(X, a[:, 0], rcond=None); print('  linear in all six explains', round(1 - np.var(a[:, 0] - X @ co) / np.var(a[:, 0]), 3), 'of log-residual variance')
json.dump(out, open(HERE / 'tables/challenge.json', 'w'))
