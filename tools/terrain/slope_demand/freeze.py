#!/opt/anaconda3/bin/python3
"""Gains for phi 15 from the ideal forms alone -> tables/gains.json; then checks on the four phi-15 SCOOPS patches (surface terrain)."""
import json
from real import *
fit = lambda o, sgn: sum(q['across'] * (q['scoops'] / q['geom'] - 1) for q in o if sgn * q['across'] > .1) / sum(q['across'] ** 2 for q in o if sgn * q['across'] > .1)
g = {}
for ph, f in (('20', 'shape_forms'), ('15', 'shape_forms_phi15')):
    o = list(json.load(open(HERE / f'tables/{f}.json')).values()); g[ph] = [round(float(fit(o, 1)), 3), round(float(fit(o, -1)), 3)]
json.dump(g, open(HERE / 'tables/gains.json', 'w')); print(g)
from shape import demand, ideal_forms
from state import demand_bands
o = json.load(open(HERE / 'tables/shape_forms_phi15.json')); r = {}
for n, z in ideal_forms().items(): r[n] = float(demand_bands(np.pad(np.clip(z, 0, 5000), 100, mode='edge'), 50.0)[0][160:320, 160:320].max()) / o[n]['scoops']
for f, t in (('cones, mesas', ('cone', 'mesa')), ('bowls', ('bowl',)), ('straight', ('ridg', 'plat', 'v-va', 'spur'))):
    v = [q for n, q in r.items() if n[:4] in t]; u = [q['geom'] / q['scoops'] for n, q in o.items() if n[:4] in t]; print(f, 'slope only %.2f' % np.median(u), 'corrected %.2f (%.2f-%.2f)' % (np.median(v), min(v), max(v)))
import time
for s in ('chugach', 'talkeetna', 'spire_kichatna', 'mesa_wrangell'):
    z, dx, p, *_ = load(s); k = slice(p, -p); ref = rasterio.open(MP / f'vlev_{s}_p15/block.tif').read(1)[::-1]; t = time.time(); a = demand_bands(z, dx)[0][k, k]; t = time.time() - t
    b = demand(z, dx, phi=15.0, var='across', lam=tuple(g['15']))[0][k, k]; c = demand(z, dx, phi=15.0)[0][k, k]; f = lambda q: {m: round(score(q, ref)[m], 3) for m in ('ratio', 'sd_dex', 'r', 'iou')}
    print(s, 'statewide code', f(a), 'one grid', f(b), 'slope only', f(c), 'two codes differ by median %.3f p99 %.3f' % tuple(np.percentile(np.abs(a - b)[b > 50] / b[b > 50], [50, 99])), f'{t:.0f}s', flush=True)
