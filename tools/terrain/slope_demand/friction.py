#!/opt/anaconda3/bin/python3
"""How much the map depends on the friction angle, and whether the slope scales already baked (chord slopes) can stand in."""
import json, sys
from real import *
from shape import demand
from scipy.stats import spearmanr
sys.path.insert(0, str(HERE.parent)); from chord_slope import diameter_slope
SITES = sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7'))); PH = (5.0, 10.0, 15.0, 20.0, 25.0, 30.0)
def chords(z, dx, phi, Ls, factor=1.37, ratio=1.13, vmin=1.07e7, vmax=1e10):
    """demand() with the slope over a footprint of radius a read from steepest-chord slopes of length factor x a, interpolated in log length."""
    f, b, ks, kt = table(phi); t = np.load(HERE / f'tables/phi{phi:g}.npz'); i0 = int(np.argmin(np.abs(ks)))
    al = np.r_[t['T'][0, i0, i0, 3], t['T'][:, i0, i0, 3]]; al = np.minimum.accumulate(np.r_[al[:1], al[1:]]); cb = np.r_[0, t['T'][:, i0, i0, 0]]
    st = np.stack([np.nan_to_num(diameter_slope(z, L, dx)) for L in Ls]); lL = np.log(Ls)
    best = np.zeros(z.shape, np.float32); a = al.min() * R0(vmin); amax = al.max() * R0(vmax)
    while a < amax:
        x = np.log(factor * a)
        if x > lL[-1] + .15: break
        i = int(np.clip(np.searchsorted(lL, x) - 1, 0, len(Ls) - 2)); u = np.clip((x - lL[i]) / (lL[i + 1] - lL[i]), 0, 1)
        bd = np.clip((1 - u) * st[i] + u * st[i + 1], b[0], b[-1]); r = a / np.interp(bd, b, al); V = (r / 1.36) ** 3
        c = np.where((V >= vmin) & (V <= vmax), np.interp(bd, b, cb) * G * r, 0); best = np.maximum(best, disc_max(c, a, dx)); a *= ratio
    return best
allm = {p: [] for p in PH}; rows = []; ch = {}; top = []
for s in SITES:
    z, dx, p, ref, *_ = load(s); k = slice(p, -p); m = {}; am = {}
    for ph in PH: g, a = demand(z, dx, phi=ph); m[ph] = g[k, k][::4, ::4].ravel(); am[ph] = a[k, k][::4, ::4].ravel(); allm[ph].append(m[ph])
    rows.append([spearmanr(m[20.0], m[ph])[0] for ph in PH] + [float(np.median(am[ph][m[ph] > 50])) if (m[ph] > 50).any() else np.nan for ph in PH])
    for nm, Ls in (('our five scales', (60., 200., 500., 1000., 2000.)), ('plus 4 km', (60., 200., 500., 1000., 2000., 4000.))): ch[f'{s}|{nm}'] = score(chords(z, dx, 20.0, Ls)[k, k], ref)
    print(f'{s:18s} rank corr with 20: ' + ' '.join(f'{v:.3f}' for v in rows[-1][:6]) + ' | median footprint radius ' + ' '.join(f'{v:.0f}' for v in rows[-1][6:]) + ' | chords ' + '  '.join(f"{n.split('|')[1]} {o['ratio']:.2f}/{o['sd_dex']:.3f}/{o['r']:.3f}" for n, o in ch.items() if n.startswith(s + '|')), flush=True)
A = {p: np.concatenate(v) for p, v in allm.items()}; q20 = A[20.0] >= np.percentile(A[20.0], 90); out = {}
print('pooled over all patches')
for ph in PH:
    q = A[ph] >= np.percentile(A[ph], 90); on = (A[ph] > 0) & (A[20.0] > 50); out[ph] = dict(rank=float(spearmanr(A[ph], A[20.0])[0]), top10=float((q & q20).sum() / q20.sum()), needs=float((A[ph] > 0).mean()), ratio=float(np.median(A[ph][on] / A[20.0][on])), p50=float(np.median(A[ph])), p99=float(np.percentile(A[ph], 99)))
    print(ph, {k: round(v, 3) for k, v in out[ph].items()})
r = np.array(rows); json.dump(dict(pooled=out, rank=r[:, :6].tolist(), a=np.nan_to_num(r[:, 6:]).tolist(), sites=SITES, chords=ch), open(HERE / 'tables/friction.json', 'w'))
for n in ('our five scales', 'plus 4 km'):
    q = [o for k, o in ch.items() if k.endswith('|' + n)]; print(n, 'median ratio %.2f spread %.3f r %.3f' % tuple(np.median([o[k] for o in q]) for k in ('ratio', 'sd_dex', 'r')))
