"""pf_sheet.py [min_run]: contact sheet of the path faces (pf_paths.json) over each month's image."""
import sys, os, json, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk
from PIL import Image, ImageDraw
Q = os.path.dirname(os.path.abspath(__file__))
NAME = os.environ.get('PFNAME', 'columbia_big'); Wd = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME)
z = np.load(os.path.join(Wd, 'pf_crop.npz'))
ms = [str(m) for m in z['months']]; vv, vh = z['vv'], z['vh']
P = json.load(open(os.path.join(Wd, 'pf_paths.json')))
mr = int(sys.argv[1]) if len(sys.argv) > 1 else 150
tiles = []
W = min(560, vv.shape[1] // 2 * 2, vv.shape[2] // 2 * 2)
for m in ms:
    o = P.get(m)
    if not o or o['run'][1] - o['run'][0] < mr:
        continue
    k = ms.index(m); p = np.array(o['coords']); a, b = o['run']
    cx, cy = p[a:b + 1].mean(0)
    x0 = int(min(max(0, cx - W / 2), vv.shape[2] - W)); y0 = int(min(max(0, cy - W / 2), vv.shape[1] - W))
    raw = Image.fromarray(fk.render(vv[k][y0:y0 + W, x0:x0 + W], vh[k][y0:y0 + W, x0:x0 + W]))
    im = raw.copy(); d = ImageDraw.Draw(im)
    q = [(x - x0, y - y0) for x, y in p]
    d.line(q[:a + 1], fill=(255, 60, 60), width=1); d.line(q[b:], fill=(255, 60, 60), width=1)
    d.line(q[a:b + 1], fill=(0, 255, 255), width=2)
    pair = Image.new('RGB', (W, W // 2)); pair.paste(raw.resize((W // 2, W // 2)), (0, 0)); pair.paste(im.resize((W // 2, W // 2)), (W // 2, 0))
    ImageDraw.Draw(pair).text((4, 4), '%s  %.1f km clear' % (m, (b - a) / 100), fill='white')
    tiles.append(pair)
cols = 3; per = 15
for s in range(0, len(tiles), per):
    t = tiles[s:s + per]
    sh = Image.new('RGB', (cols * (W + 4), ((len(t) + cols - 1) // cols) * (W // 2 + 4)))
    for i, x in enumerate(t):
        sh.paste(x, ((i % cols) * (W + 4), (i // cols) * (W // 2 + 4)))
    sh.save(os.path.join(Q, 'review', '_pfsheet_%s%d.jpg' % ('' if NAME == 'columbia_big' else NAME + '_', s // per)), quality=85)
print(len(tiles), 'months')
