#!/opt/anaconda3/bin/python3
"""The slope-only geometric estimate against SCOOPS at each friction angle with a plane table, on the six squares of refs_phi.py."""
import json
import refs_phi
from lib import *
out = {}
for s in refs_phi.PICK:
    z, dx, p, _ = refs_phi.ground(s); z = z[::-1]; k = slice(p, -p)
    for phi in (15, 20, 25, 30):
        ref = np.load(MP / f'phi_{s}/phi{phi}.npz')['ref'][::-1]; g = footprint_first(z, dx, phi=float(phi))[0][k, k]
        o = out[f'{s}|{phi}'] = score(g, ref); print(s, phi, {a: round(b, 3) for a, b in o.items()}, flush=True)
json.dump(out, open(HERE / 'tables/phi_sweep.json', 'w'))
