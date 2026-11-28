"""pf_check.py OUT.jpg month... : raw | face pairs at full resolution, 3 pairs a row (PFNAME picks the build)."""
import sys, os, json, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk
from PIL import Image, ImageDraw
Q = os.path.dirname(os.path.abspath(__file__))
NAME = os.environ.get('PFNAME', 'columbia_big'); Wd = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME)
z = np.load(os.path.join(Wd, 'pf_crop.npz')); ms = [str(m) for m in z['months']]; vv, vh = z['vv'], z['vh']
P = json.load(open(os.path.join(Wd, 'pf_faces.json')))
S = int(os.environ.get('SZ', 320)); tiles = []
for m in (sys.argv[2:] if sys.argv[2] != 'all' else ms[int(sys.argv[3]):int(sys.argv[4])]):
    o = P.get(m); k = ms.index(m)
    ref = o or P[min(P, key=lambda x: abs(ms.index(x) - k))]
    cx, cy = np.array(ref['coords']).mean(0)
    x0 = int(min(max(0, cx - S / 2), vv.shape[2] - S)); y0 = int(min(max(0, cy - S / 2), vv.shape[1] - S))
    raw = Image.fromarray(fk.render(vv[k][y0:y0 + S, x0:x0 + S], vh[k][y0:y0 + S, x0:x0 + S])); im = raw.copy()
    if o:
        ImageDraw.Draw(im).line([(x - x0, y - y0) for x, y in o['coords']], fill=(255, 0, 255) if o.get('method') == 'local' else (0, 255, 255), width=1)
    pair = Image.new('RGB', (2 * S + 2, S)); pair.paste(raw, (0, 0)); pair.paste(im, (S + 2, 0))
    ImageDraw.Draw(pair).text((4, 4), m + ('' if o else ' (none)'), fill='white'); tiles.append(pair)
c = int(os.environ.get('COLS', 2)); sh = Image.new('RGB', (c * (2 * S + 8), ((len(tiles) + c - 1) // c) * (S + 4)))
for i, t in enumerate(tiles):
    sh.paste(t, ((i % c) * (2 * S + 8), (i // c) * (S + 4)))
sh.save(sys.argv[1], quality=88); print(sh.size)
