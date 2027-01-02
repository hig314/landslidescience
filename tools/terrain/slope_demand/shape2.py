#!/opt/anaconda3/bin/python3
"""Two gains (convex, hollow) fitted on the ideal forms, re-maximised over scale and place; then real patches, fitted on none of them."""
import json
from real import *
from shape import demand, ideal_forms
o = json.load(open(HERE / 'tables/shape_forms.json')); y = {n: q['scoops'] / q['geom'] - 1 for n, q in o.items()}
fit = lambda sgn, v: float(sum(q[v] * y[n] for n, q in o.items() if sgn * q[v] > .1) / sum(q[v] ** 2 for q in o.values() if sgn * q[v] > .1))
F = ideal_forms(); m = slice(60, 220); out = {}
fam = lambda n: 'cone/mesa' if n[:4] in ('cone', 'mesa') else 'bowl' if n[:4] == 'bowl' else 'straight'
for v in (None, 'across', 'bulge'):
    lam = (fit(1, v), fit(-1, v)) if v else 0
    r = {n: float(demand(np.pad(np.clip(z, 0, 5000), 90, mode='edge'), 50.0, var=v, lam=lam)[0][90:-90, 90:-90][m, m].max()) / o[n]['scoops'] for n, z in F.items()}
    g = {f: [r[n] for n in r if fam(n) == f] for f in ('cone/mesa', 'bowl', 'straight')}
    print(v, np.round(lam, 3), 'ideal, geometry/SCOOPS:', {f: (round(float(np.median(q)), 2), round(min(q), 2), round(max(q), 2)) for f, q in g.items()}, flush=True)
    res = {}
    for s in sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7'))):
        z, dx, p, ref, *_ = load(s); k = slice(p, -p); res[s] = score(demand(z, dx, var=v, lam=lam)[0][k, k], ref)
    print('   real: ' + ' '.join(f"{c} {np.median([q[c] for q in res.values() if c in q]):.3f}" for c in ('ratio', 'sd_dex', 'r', 'within30')), '| debauch', {c: round(res['debauch'][c], 3) for c in ('ratio', 'sd_dex', 'r', 'iou', 'needs_s', 'max_s', 'max_g') if c in res['debauch']}, flush=True)
    out[str(v)] = dict(lam=lam, ideal=r, real=res)
json.dump(out, open(HERE / 'tables/shape2.json', 'w'))
