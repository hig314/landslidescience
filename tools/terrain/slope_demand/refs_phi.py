#!/opt/anaconda3/bin/python3
"""SCOOPS on the six squares of the methods page's Figure 4 at every friction angle of its slider (15..30 degrees),
1.07e7..1e10 m3, ice as rock, on correctly placed terrain. One file per square and angle, so it can be stopped and
started again:  caffeinate -i nice -n 15 refs_phi.py [workers]
Output: multi_pilot/phi_<site>/phi<angle>.npz (ref kPa, vol m3, north up, the 20 km core) and dem.npy (core + 9 km pad).
check_<site>.json: scoops_ref on the OLD misplaced ground at 20 degrees against the vlevels.py reference of run_refs.sh."""
import json, os, sys, time
import rasterio
from lib import *
PICK = ['spire_kichatna', 'spire_arrigetch', 'chugach', 'mesa_wrangell', 'mesa_spectrum', 'chena']; PHIS = range(15, 31); PAD = 9.0
def ground(site, legacy=False):
    d = rasterio.open(MP / f'vlev_{site}_g7/block.tif'); dx = d.transform.a; n = d.height; p = int(round(PAD * 1000 / dx)); m = n + 2 * p
    return W.block_dem(d.transform.c - p * dx, d.transform.f + p * dx, m, m, dx, 256, legacy=legacy).astype(np.float64), dx, p, d.read(1)
if __name__ == '__main__':
    wk = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    for s in PICK:
        o = MP / f'phi_{s}'; o.mkdir(exist_ok=True); z = None
        for phi in PHIS:
            f = o / f'phi{phi}.npz'
            if f.exists(): continue
            if z is None: z, dx, p, _ = ground(s); np.save(o / 'dem.npy', z.astype(np.float32))
            t = time.time(); q = scoops_ref(z[::-1].copy(), dx, phi=float(phi), workers=wk); k = slice(p, -p)
            np.savez_compressed(str(f) + '.tmp.npz', ref=q[0][::-1][k, k].astype(np.float32), vol=q[1][::-1][k, k].astype(np.float32)); os.replace(str(f) + '.tmp.npz', f)
            print(s, phi, 'max %.0f needs %.2f %.0fs' % (q[0][::-1][k, k].max(), (q[0][::-1][k, k] > 0).mean(), time.time() - t), flush=True)
        c = o / 'check.json'
        if s == 'chugach' and not c.exists():
            zl, dx, p, old = ground(s, legacy=True); k = slice(p, -p); new = scoops_ref(zl[::-1].copy(), dx, phi=20.0, workers=wk)[0][::-1][k, k]
            c.write_text(json.dumps(score(new, old))); print('check', s, json.loads(c.read_text()), flush=True)
    print('all done', flush=True)
