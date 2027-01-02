#!/opt/anaconda3/bin/python3
"""Idealised mountains, SCOOPS against the geometry: what lies beyond the summit (spire, ridge, mesa, plateau)."""
import json, sys, time
import numpy as np
from lib import *
dx = 50.0; N = 280; H = 1000.0
x = (np.arange(N) - N / 2 + .5) * dx; X, Y = np.meshgrid(x, x); r = np.hypot(X, Y)
def forms_(face):
    t = math.tan(math.radians(face)); L = H / t
    out = {}
    out['cone'] = H - t * r
    for w in (250, 500, 1000, 2000): out[f'mesa {w}'] = np.minimum(H, H - t * (r - w))
    out['ridge'] = H - t * np.abs(X)
    for w in (250, 500, 1000): out[f'flat-topped ridge {w}'] = np.minimum(H, H - t * (np.abs(X) - w))
    out['plateau edge'] = np.minimum(H, H - t * X)
    for bk in (-.5, -.25, .25, .5): out[f'back slope {bk:+g} t'] = np.where(X > 0, H - t * X, H - bk * t * X)
    out['amphitheatre'] = np.maximum(0, np.minimum(H, t * (r - 1000)))
    return {k: np.clip(v, 0, 2.5 * H) for k, v in out.items()}
if __name__ == '__main__':
    res = {}
    for face in (35, 45):
        for name, z in forms_(face).items():
            t0 = time.time(); s, sv, sx = scoops_ref(z, dx, workers=4); ts = time.time() - t0
            m = slice(60, 220)
            row = dict(face=face, scoops=float(s[m, m].max()), logV=float(np.log10(sv[m, m].ravel()[s[m, m].argmax()])), sec=round(ts, 1))
            for c in ('both', 'across', 'along', 'none'):
                g, gv = geometric(z, dx, curv=c); row[c] = float(g[m, m].max())
                if c == 'both': row['glogV'] = float(np.log10(gv[m, m].ravel()[g[m, m].argmax()])); row['score'] = score(g[m, m], s[m, m])
            for c in ('none', 'both'):
                g = footprint_first(np.pad(z, 90, mode='edge'), dx, curv=c)[0][90:-90, 90:-90]  # edge-pad: the discs reach 3.5 km
                row['ff_' + c] = float(g[m, m].max()); row['ffs_' + c] = score(g[m, m], s[m, m])
            res[f'{name}|{face}'] = row
            print(f"{face} {name:24s} scoops {row['scoops']:6.0f} V {row['logV']:.2f} | footprint slope {row['ff_none']:6.0f} ({row['ff_none']/row['scoops']:.2f}) +both {row['ff_both']:6.0f} ({row['ff_both']/row['scoops']:.2f}) | iou {row['ffs_none']['iou']:.2f} ratio {row['ffs_none'].get('ratio',0):.2f}", flush=True)
    json.dump(res, open(HERE / 'tables/landforms.json', 'w'))
