"""pf_export.py NAME: the kept path faces (pf_faces.json) as a faces.geojson the app loads
(`manage.py s1_videos faces data/glaciers/s1_build/NAME`), written to OUT/NAME/faces_path/ and staged
beside the mp4. The older detector's OUT/NAME/faces/faces.geojson is left alone (it seeds pathface)."""
import sys, os, json, shutil, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk
from build import STAGE
Q = os.path.dirname(os.path.abspath(__file__))
NAME = sys.argv[1]
Wd = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME)
z = np.load(os.path.join(Wd, 'pf_crop.npz'))
T = [float(v) for v in z['T']]; X0, Y0 = [int(v) for v in z['box'][:2]]
meta = json.load(open(os.path.join(fk.OUT, NAME, 'meta.json')))
w, h = meta['grid']['w'], meta['grid']['h']
F = json.load(open(os.path.join(Wd, 'pf_faces.json')))
feats = []
for m in sorted(F):
    f = F[m]
    c = np.array(f['coords'], float)[::2] + [X0, Y0]          # every 20 m
    feats.append({'type': 'Feature',
                  'properties': {'month': m, 'score': round(f['run_clear'], 2), 'method': f.get('method', 'path'),
                                 'along_m': round(f['cross'] * 10), 'line_id': int(z['line_id']),
                                 'clear_m': int((f['clear'][1] - f['clear'][0]) * 10), 'length_m': len(f['coords']) * 10,
                                 'frame_uv': [[round(x / w, 6), round(y / h, 6)] for x, y in c]},
                  'geometry': {'type': 'LineString',
                               'coordinates': [[round(v, 6) for v in fk.to_lonlat(T, x, y)] for x, y in c]}})
fc = {'type': 'FeatureCollection', 'build': meta.get('name', NAME), 'min_score': 0.75, 'mode': 'path',
      'line_id': int(z['line_id']), 'features': feats}
d = os.path.join(fk.OUT, NAME, 'faces_path'); os.makedirs(d, exist_ok=True)
json.dump(fc, open(os.path.join(d, 'faces.geojson'), 'w'))
dst = os.path.join(STAGE, NAME)
old = os.path.join(dst, 'faces.geojson')
if os.path.exists(old) and not os.path.exists(os.path.join(dst, 'faces_before_path.geojson')):
    shutil.copyfile(old, os.path.join(dst, 'faces_before_path.geojson'))
shutil.copyfile(os.path.join(d, 'faces.geojson'), old)
print(NAME, len(feats), 'faces staged at', os.path.normpath(old))
