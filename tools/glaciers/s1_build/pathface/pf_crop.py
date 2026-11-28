"""pf_crop.py: the terminus crop of columbia_big for the path-face experiments (pathface.py)."""
import sys, os, json, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk, faces as fz
from shapely.geometry import LineString, box
from shapely.affinity import translate
Q = os.path.dirname(os.path.abspath(__file__))
NAME = sys.argv[1]
S = fk.load(NAME)
X0, Y0, X1, Y1 = map(int, sys.argv[2:6]) if len(sys.argv) > 2 else (0, 0, S['vv'].shape[2], S['vv'].shape[1])
fd = os.path.join(S['dir'], 'faces')
feats = [f for f in json.load(open(os.path.join(fd, 'network_lines.json')))['features'] if f['properties'].get('kind') == 'flowline']
fc = json.load(open(os.path.join(fd, 'faces.geojson')))
line, lid = fz.path_line(S, feats, fc['line_id'])
ch = fz.channel_mask(S, line, os.path.join(fd, 'texture_corr.npy'), True)
cor = np.load(os.path.join(fd, 'texture_corr.npy'))
lc = np.array(line.coords) - [X0, Y0]
T = S['T']
Wd = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME); os.makedirs(Wd, exist_ok=True)
np.savez(os.path.join(Wd, 'pf_crop.npz'), vv=S['vv'][:, Y0:Y1, X0:X1], vh=S['vh'][:, Y0:Y1, X0:X1], months=np.array(S['months']),
         channel=ch[Y0:Y1, X0:X1], cor=cor[Y0:Y1, X0:X1], line=lc, box=np.array([X0, Y0, X1, Y1]), T=np.array(T), line_id=lid)
print('line', lid, 'len', line.length, 'channel', ch[Y0:Y1, X0:X1].mean())
