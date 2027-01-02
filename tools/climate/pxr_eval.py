#!/opt/anaconda3/bin/python3
"""PXR-2 (Courty et al. 2019; ERA5 1979-2018, GEV with a fixed shape, 0.25 degree, whole globe) against GPEX at 10 days.

    pxr_eval.py levels     -> /Volumes/Nunatak/climate_build/pxr/pxr_10d.npy  (3 bands: 10, 100, 500 year, mm in 240 h; 721 x 1440, lat 90..-90, lon -180..180)
    pxr_eval.py compare    -> pxr_eval/*.png and pxr_eval/compare.json

Level = duration x (location + scale / k x ((-ln(1 - 1/T)) ** -k - 1)), k = SHAPE. The file does not state the shape; SHAPE below is the
value the paper fixes (see the README note). GPEX is averaged to PXR's cells before comparing (only cells that are at least half GPEX land).
No landslide data enters this."""
import json, sys
from pathlib import Path
import numpy as np, netCDF4, rasterio
SRC = '/Volumes/Nunatak/climate_src/pxr/pxr2-2.0.1.nc'; OUT = Path('/Volumes/Nunatak/climate_build/pxr'); FIG = Path(__file__).resolve().parent / 'pxr_eval'; SHAPE = 0.114
def levels():
    OUT.mkdir(parents=True, exist_ok=True); d = netCDF4.Dataset(SRC); k = list(d['duration'][:]).index(240); lo = np.ma.filled(d['location'][:, :, k], np.nan).astype('f8'); sc = np.ma.filled(d['scale'][:, :, k], np.nan).astype('f8')
    q = lambda T: 240 * (lo + sc / SHAPE * ((-np.log(1 - 1 / T)) ** -SHAPE - 1)); L = np.stack([q(10), q(100), q(500)]); L = np.roll(L, 720, axis=2)     # longitudes 0..360 -> -180..180
    np.save(OUT / 'pxr_10d.npy', L.astype('f4')); np.save(OUT / 'pxr_cv.npy', np.roll(sc / lo, 720, axis=1).astype('f4')); print('levels', L.shape, 'median 10-yr over all cells %.0f mm' % np.nanmedian(L[0]), 'scale/location median %.3f' % np.nanmedian(sc / lo), flush=True)

GB = Path('/Volumes/Nunatak/climate_build/gpex_global'); LATP = 90 - np.arange(721) * .25; LONP = -180 + np.arange(1440) * .25
def to_pxr(a, ok, need=4):
    """0.1 degree field (1480 x 3600 from 90 N) averaged onto PXR's node-centred cells."""
    lat = 90 - (np.arange(1480) + .5) / 10; lon = -180 + (np.arange(3600) + .5) / 10; ii = np.rint((90 - lat) / .25).astype(int); jj = np.rint((lon + 180) / .25).astype(int) % 1440
    key = (ii[:, None] * 1440 + jj[None, :]); s = np.bincount(key[ok], a[ok], 721 * 1440); c = np.bincount(key[ok], None, 721 * 1440); return np.where(c >= need, s / np.maximum(c, 1), np.nan).reshape(721, 1440)
def relief():
    p = OUT / 'etopo_relief_025.npy'
    if p.exists(): return np.load(p)
    sd = np.full((720, 1440), np.nan, 'f4'); mn = sd.copy(); land = sd.copy()
    with rasterio.open('/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_30s_N90W180_surface.tif') as d:
        for r0 in range(0, 720, 40):
            z = d.read(1, window=((r0 * 30, (r0 + 40) * 30), (0, 43200))).astype('f4').reshape(40, 30, 1440, 30); sd[r0:r0 + 40] = z.std((1, 3)); mn[r0:r0 + 40] = z.mean((1, 3)); land[r0:r0 + 40] = (z > 0).mean((1, 3))
    def node(a):          # edge-aligned quarter-degree blocks -> node-centred cells (mean of the four blocks round each node)
        b = np.pad(a, ((1, 1), (0, 0)), mode='edge'); b = np.concatenate([b[:, -1:], b], 1); return (b[:-1, :-1] + b[1:, :-1] + b[:-1, 1:] + b[1:, 1:]) / 4
    R = np.stack([node(sd), node(mn), node(land)]); np.save(p, R); return R
def load():
    L = np.load(OUT / 'pxr_10d.npy').astype('f8'); g = rasterio.open(GB / 'gpex_10d.tif'); cls = g.read(7); own = cls == 1
    G = {k: to_pxr(g.read(b).astype('f8'), own) for k, b in (('10', 1), ('100', 3), ('500p', 4), ('500f', 5))}; M = np.load(GB / 'wc_map_01.npy').astype('f8'); Mp = to_pxr(np.nan_to_num(M), np.isfinite(M))
    d = netCDF4.Dataset('/Volumes/Nunatak/climate_src/gpex/GPEX.nc'); k = list(d['dur'][:]).index(240); xi = to_pxr(np.nan_to_num(np.ma.filled(d['gev_shape'][:, :, k], np.nan).astype('f8')), own)
    return L, G, Mp, relief(), xi
def compare():
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    FIG.mkdir(exist_ok=True); L, G, M, R, xi = load(); LA = np.broadcast_to(LATP[:, None], (721, 1440)); LO = np.broadcast_to(LONP[None, :], (721, 1440)); res = {}
    sd, zm, lf = R; ok = np.isfinite(G['10']) & np.isfinite(L[0]) & (L[0] > 0); w = np.cos(np.radians(LA))
    q = {k: np.log(G[k] / L[i]) for k, i in (('10', 0), ('100', 1), ('500p', 2), ('500f', 2))}
    def summ(x, m):
        v = x[m]; v = v[np.isfinite(v)]
        return dict(cells=int(v.size), ratio_p50=float(np.exp(np.median(v))), ratio_p5=float(np.exp(np.percentile(v, 5))), ratio_p95=float(np.exp(np.percentile(v, 95))), sd_log=float(v.std()), over2x=float((np.abs(v) > np.log(2)).mean()), gpex_over2x=float((v > np.log(2)).mean()), pxr_over2x=float((v < -np.log(2)).mean())) if v.size > 20 else None
    res['all'] = {k: summ(q[k], ok) for k in q}; res['all']['r_log_10'] = float(np.corrcoef(np.log(G['10'][ok]), np.log(L[0][ok]))[0, 1])
    res['growth_500_over_10'] = dict(pxr=[float(x) for x in np.percentile((L[2] / L[0])[ok], [5, 50, 95])], gpex_pooled=[float(x) for x in np.nanpercentile((G['500p'] / G['10'])[ok], [5, 50, 95])], gpex_fit=[float(x) for x in np.nanpercentile((G['500f'] / G['10'])[ok], [5, 50, 95])], r_pxr_vs_pooled=float(np.corrcoef((L[2] / L[0])[ok], np.nan_to_num((G['500p'] / G['10'])[ok], nan=1.66))[0, 1]))
    res['by_latitude'] = {f'{a}..{a + 10}': summ(q['10'], ok & (LA >= a) & (LA < a + 10)) for a in range(-60, 90, 10)}
    res['by_map_mm'] = {f'{a}-{b}': summ(q['10'], ok & (M >= a) & (M < b)) for a, b in ((0, 100), (100, 300), (300, 600), (600, 1000), (1000, 2000), (2000, 4000), (4000, 1e5))}
    res['by_relief_sd_m'] = {f'{a}-{b}': summ(q['10'], ok & (sd >= a) & (sd < b)) for a, b in ((0, 20), (20, 75), (75, 200), (200, 400), (400, 800), (800, 1e5))}
    res['by_gpex_shape'] = {f'{a}..{b}': summ(q['10'], ok & (xi >= a) & (xi < b)) for a, b in ((-1, -.1), (-.1, 0), (0, .1), (.1, .2), (.2, .4), (.4, 2))}
    res['coast'] = dict(coastal=summ(q['10'], ok & (lf < .9)), inland=summ(q['10'], ok & (lf >= .9)))
    # what goes with the ratio: a regression, and each term alone
    X = np.stack([np.log(np.maximum(M, 1)), np.log(np.maximum(sd, 1)), np.abs(LA), (np.abs(LA) > 60) * 1.0, zm / 1000, lf], -1)[ok]; y = q['10'][ok]; g = np.isfinite(X).all(1) & np.isfinite(y); X, y = X[g], y[g]; Xs = (X - X.mean(0)) / X.std(0); A = np.c_[Xs, np.ones(len(y))]; c = np.linalg.lstsq(A, y, rcond=None)[0]
    names = ['log MAP', 'log relief', '|lat|', 'poleward of 60', 'mean height km', 'land fraction']; res['regression'] = dict(r2=float(1 - ((y - A @ c) ** 2).sum() / ((y - y.mean()) ** 2).sum()), coef_per_sd={n: float(v) for n, v in zip(names, c)}, alone_r={n: float(np.corrcoef(Xs[:, i], y)[0, 1]) for i, n in enumerate(names)})
    # the extreme disagreements, by 10 degree box
    ext = ok & (np.abs(q['10']) > np.log(2)); bx = {}
    for la, lo, v, m_, s_, a_ in zip(LA[ext], LO[ext], q['10'][ext], M[ext], sd[ext], (w * 27.8 ** 2)[ext]):
        k = (int(np.floor(la / 10)) * 10, int(np.floor(lo / 10)) * 10); b = bx.setdefault(k, [0, [], [], []]); b[0] += a_; b[1].append(v); b[2].append(m_); b[3].append(s_)
    tot = {}
    for la, lo in zip(LA[ok], LO[ok]): k = (int(np.floor(la / 10)) * 10, int(np.floor(lo / 10)) * 10); tot[k] = tot.get(k, 0) + 1
    res['extreme_boxes'] = [dict(box_sw=list(k), km2=int(b[0]), share_of_box=round(len(b[1]) / tot[k], 2), median_ratio=round(float(np.exp(np.median(b[1]))), 2), median_map_mm=int(np.nanmedian(b[2])), median_relief_sd_m=int(np.median(b[3]))) for k, b in sorted(bx.items(), key=lambda x: -x[1][0])[:30]]
    # Atlas 14 as a third party, on PXR's cells
    sys.path.insert(0, str(Path(__file__).resolve().parent)); import gpex_region_test as GR
    res['atlas14'] = {}
    for reg in ('ak', 'hi', 'sw', 'inw', 'pr'):
        o = {}
        for T, i, kk in ((10, 0, '10'), (100, 1, '100'), (500, 2, '500p')):
            a, tfm = GR.atlas(reg, T); H, W = a.shape; lon = tfm.c + tfm.a * (np.arange(W) + .5); lon = np.where(lon > 180, lon - 360, lon); lat = tfm.f + tfm.e * (np.arange(H) + .5)
            ii = np.rint((90 - lat) / .25).astype(int); jj = np.rint((lon + 180) / .25).astype(int) % 1440; key = ii[:, None] * 1440 + jj[None, :]; v = np.isfinite(a)
            if reg == 'ak': v &= (lon < 0)[None, :]
            s = np.bincount(key[v], a[v], 721 * 1440); cnt = np.bincount(key[v], None, 721 * 1440); full = (abs(tfm.e) and (0.25 / abs(tfm.e)) ** 2); ac = np.where(cnt >= .8 * full, s / np.maximum(cnt, 1), np.nan).reshape(721, 1440)
            m = np.isfinite(ac) & np.isfinite(G[kk]) & np.isfinite(L[i])
            if m.sum() < 8: continue
            o[T] = dict(cells=int(m.sum()), gpex_over_atlas=float(np.exp(np.median(np.log(G[kk][m] / ac[m])))), pxr_over_atlas=float(np.exp(np.median(np.log(L[i][m] / ac[m])))), r_gpex=float(np.corrcoef(np.log(G[kk][m]), np.log(ac[m]))[0, 1]), r_pxr=float(np.corrcoef(np.log(L[i][m]), np.log(ac[m]))[0, 1]), sd_gpex=float(np.std(np.log(G[kk][m] / ac[m]))), sd_pxr=float(np.std(np.log(L[i][m] / ac[m]))))
        res['atlas14'][reg] = o
    # Antarctica and its nearest analogues
    ant = (LA < -60) & (lf > .3) & np.isfinite(L[0]); pen = ant & (LO > -78) & (LO < -54) & (LA > -75)
    res['antarctica'] = dict(pxr_10yr_all=[float(x) for x in np.percentile(L[0][ant], [5, 50, 95, 100])], pxr_10yr_peninsula=[float(x) for x in np.percentile(L[0][pen], [5, 50, 95, 100])], peninsula_cells=int(pen.sum()),
        analogues={n: summ(q['10'], ok & (LA >= s) & (LA < nn) & (LO >= w_) & (LO < e)) for n, (w_, s, e, nn) in dict(patagonia_south_of_48S=(-77, -56, -64, -48), south_georgia_falklands=(-62, -55.5, -34, -50), svalbard=(8, 76, 34, 81), greenland=(-75, 59, -10, 84), iceland=(-25, 63, -13, 67), canadian_arctic_islands=(-125, 70, -60, 83), southern_alaska_coast=(-155, 57, -134, 62), norway_coast=(4, 58, 20, 71), novaya_zemlya_franz_josef=(45, 70, 70, 82)).items()})
    json.dump(res, open(FIG / 'compare.json', 'w'), indent=1)
    # ---- figures
    ext_ = (-180, 180, -90, 90); lr = np.where(ok, q['10'] / np.log(2), np.nan)
    f, ax = plt.subplots(figsize=(13, 6.2)); im = ax.imshow(lr, extent=(-180.125, 179.875, -90.125, 90.125), cmap='PuOr_r', vmin=-1.5, vmax=1.5, interpolation='nearest'); ax.set_ylim(-60, 85); ax.set_facecolor('#eeeeee')
    cb = plt.colorbar(im, ax=ax, shrink=.75, ticks=[-1.5, -1, -.5, 0, .5, 1, 1.5]); cb.ax.set_yticklabels(['PXR 2.8x', 'PXR 2x', 'PXR 1.4x', 'equal', 'GPEX 1.4x', 'GPEX 2x', 'GPEX 2.8x']); ax.set_title('Which is higher: 10-day, 10-year precipitation, GPEX (MSWEP) against PXR-2 (ERA5), on 0.25 degree cells', loc='left', fontsize=11); ax.set_xlabel('longitude'); ax.set_ylabel('latitude'); f.savefig(FIG / 'ratio_map.png', dpi=130, bbox_inches='tight'); plt.close(f)
    f, ax = plt.subplots(figsize=(6.4, 6)); hb = ax.hexbin(L[0][ok], G['10'][ok], xscale='log', yscale='log', gridsize=70, bins='log', cmap='Blues', mincnt=1); ax.plot([5, 3000], [5, 3000], color='#333', lw=1); ax.plot([5, 3000], [10, 6000], color='#999', lw=.8, ls='--'); ax.plot([10, 6000], [5, 3000], color='#999', lw=.8, ls='--'); ax.set_xlim(5, 3000); ax.set_ylim(5, 3000); ax.set_xlabel('PXR-2 (ERA5), mm in 10 days'); ax.set_ylabel('GPEX (MSWEP), mm in 10 days'); ax.set_title('10-year level, cell by cell (dashed: a factor of 2)', loc='left', fontsize=11); plt.colorbar(hb, ax=ax, shrink=.7, label='cells'); f.savefig(FIG / 'scatter_10yr.png', dpi=130, bbox_inches='tight'); plt.close(f)
    f, ax = plt.subplots(figsize=(7.5, 4.2)); lats = np.arange(-58, 84, 2.0); med = []; lo_ = []; hi_ = []
    for a in lats:
        v = q['10'][ok & (LA >= a) & (LA < a + 2)]; med.append(np.exp(np.median(v)) if v.size > 30 else np.nan); lo_.append(np.exp(np.percentile(v, 10)) if v.size > 30 else np.nan); hi_.append(np.exp(np.percentile(v, 90)) if v.size > 30 else np.nan)
    ax.fill_between(lats + 1, lo_, hi_, color='#c6dbef', label='10th to 90th percentile'); ax.plot(lats + 1, med, color='#08519c', lw=2, label='median'); ax.axhline(1, color='#333', lw=.8); ax.set_yscale('log'); ax.set_yticks([.5, .7, 1, 1.4, 2]); ax.set_yticklabels(['0.5', '0.7', '1', '1.4', '2']); ax.set_xlabel('latitude'); ax.set_ylabel('GPEX / PXR-2, 10-year level'); ax.legend(frameon=False, fontsize=9); ax.set_title('The ratio by latitude', loc='left', fontsize=11); f.savefig(FIG / 'ratio_by_latitude.png', dpi=130, bbox_inches='tight'); plt.close(f)
    # Antarctic Peninsula: what PXR gives
    f, ax = plt.subplots(figsize=(7, 6.5)); sub = np.where(np.isfinite(L[0]), L[0], np.nan); im = ax.imshow(sub, extent=(-180.125, 179.875, -90.125, 90.125), cmap='YlGnBu', vmin=0, vmax=400, interpolation='nearest'); ax.contour(LONP, LATP, lf, levels=[.5], colors='#333', linewidths=.6); ax.set_xlim(-80, -50); ax.set_ylim(-76, -60); ax.set_aspect(2.6); plt.colorbar(im, ax=ax, shrink=.7, label='mm in 10 days'); ax.set_title('PXR-2 10-day, 10-year level round the Antarctic Peninsula (line: coast at this resolution)', loc='left', fontsize=10); f.savefig(FIG / 'antarctic_peninsula_pxr.png', dpi=130, bbox_inches='tight'); plt.close(f)
    print(json.dumps({k: res[k] for k in ('all', 'growth_500_over_10', 'regression', 'coast', 'atlas14', 'antarctica')}, indent=1)[:6000], flush=True)
if __name__ == '__main__':
    {'levels': levels, 'compare': compare}[sys.argv[1]]()
