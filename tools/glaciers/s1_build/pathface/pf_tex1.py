"""pf_tex1.py months...: one-class texture test. Mahalanobis distance of each pixel's texture features (no
brightness) from the month's labelled ice; image | distance (dark = ice-like)."""
import sys, os, json, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk
from PIL import Image
Q = os.path.dirname(os.path.abspath(__file__))
NAME = os.environ.get('PFNAME', 'columbia_big'); W = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME)
z = np.load(os.path.join(W, 'pf_crop.npz')); ms = [str(m) for m in z['months']]; ch = z['channel']
LB = np.load(os.path.join(W, 'pf_labels.npz'))
TEX = [int(v) for v in os.environ.get('TEX', '3,4,8,9,10,11,12').split(',')]
x0, y0, x1, y1 = map(int, os.environ['ZOOM'].split(','))
rows = []
for m in sys.argv[1:]:
    k = ms.index(m)
    F = np.load(os.path.join(W, 'pf_feat', m + '.npy')).astype(np.float32)[:, TEX]
    ice = (LB[m] == 1)[ch]
    X = F[ice]; mu = X.mean(0); C = np.cov(X.T) + 1e-6 * np.eye(len(TEX)); Ci = np.linalg.inv(C)
    d = np.sqrt(np.einsum('ij,jk,ik->i', F - mu, Ci, F - mu))
    t = np.percentile(d[ice], [50, 90, 97]); print(m, 'ice distance p50/p90/p97', t.round(2), 'n', ice.sum())
    D = np.zeros(ch.shape, np.float32); D[ch] = d / t[2]
    im = Image.fromarray(fk.render(z['vv'][k], z['vh'][k])).crop((x0, y0, x1, y1))
    dm = Image.fromarray((np.clip(D[y0:y1, x0:x1], 0, 2) / 2 * 255).astype(np.uint8)).convert('RGB')
    r = Image.new('RGB', (2 * (x1 - x0) + 4, y1 - y0)); r.paste(im, (0, 0)); r.paste(dm, (x1 - x0 + 4, 0)); rows.append(r)
sh = Image.new('RGB', (rows[0].width, sum(r.height + 4 for r in rows)))
y = 0
for r in rows:
    sh.paste(r, (0, y)); y += r.height + 4
sh.save(os.path.join(Q, 'review', '_pftex_%s.jpg' % NAME), quality=85)
