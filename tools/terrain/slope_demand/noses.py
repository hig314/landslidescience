#!/opt/anaconda3/bin/python3
"""Does the one-number shape correction remove the hollow/nose bias on real ground? Cells binned by the across-slope bulge at their winning footprint."""
import sys
from real import *
from shape import demand, variables
L = dict(across=.294, bulge=.661); rows = {k: [] for k in ('none', 'across', 'bulge')}; B = []
for s in sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7'))):
    z, dx, p, ref, vol, _ = load(s); k = slice(p, -p); m = ref > 50
    if m.sum() < 500: print(s, 'few cells need cohesion:', int(m.sum())); continue
    st = np.zeros_like(z); g, am = demand(z, dx); q = np.zeros_like(z)
    for a in np.unique(am[am > 0]): v = variables(z, dx, float(a))[1]['across']; u = am == a; q[u] = v[u]
    B.append(q[k, k][m][::7])
    for n in rows: rows[n].append(np.log10(np.maximum((g if n == 'none' else demand(z, dx, var=n, lam=L[n])[0])[k, k][m], 1) / ref[m])[::7])
    print(s, {n: round(float(10 ** np.median(v[-1])), 2) for n, v in rows.items()}, flush=True)
b = np.concatenate(B); e = np.percentile(b, [0, 5, 20, 40, 60, 80, 95, 100]); print('bulge bins', e.round(2))
for n, v in rows.items():
    v = np.concatenate(v); print(f'{n:7s}', [round(float(10 ** np.median(v[(b >= lo) & (b <= hi)])), 2) for lo, hi in zip(e[:-1], e[1:])], 'spread', round(float((np.percentile(v, 84) - np.percentile(v, 16)) / 2), 4))
