#!/opt/anaconda3/bin/python3
"""Baselines, and the data behind methods/index.html (methods/data.js)."""
import base64, json
from real import *
import refs_phi
SITES = sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7')))
real = json.load(open(HERE / 'tables/real.json'))
base = {}
for s in SITES:
    z, dx, p, ref, *_ = load(s); k = slice(p, -p)
    f, b, ks, kt = table(20.0)
    for nm, a in (('slope at 100 m', 100.), ('slope at 300 m', 293.), ('slope at 1000 m', 1000.)):
        be = np.degrees(forms(z, dx, a)[0]); r = 293.0
        c = f(np.stack([np.clip(be, b[0], b[-1]), 0 * be, 0 * be], -1).reshape(-1, 3)).reshape(z.shape) * G * r
        base[f'{s}|{nm}'] = score(disc_max(c, max(a, 293.), dx)[k, k], ref)
vs = ['slope at 100 m', 'slope at 300 m', 'slope at 1000 m']
for v in vs:
    q = [base[f'{s}|{v}'] for s in SITES]
    print(v, 'median ratio %.2f [%.2f-%.2f] sd %.3f r %.3f [%.3f] max %.2f' % (np.median([o['ratio'] for o in q]), min(o['ratio'] for o in q), max(o['ratio'] for o in q), np.median([o['sd_dex'] for o in q]), np.median([o['r'] for o in q]), min(o['r'] for o in q), np.median([o['max_g'] / o['max_s'] for o in q])))
json.dump(base, open(HERE / 'tables/baseline.json', 'w'))
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
PICK = dict(spire_kichatna='Kichatna Spires, Alaska Range', spire_arrigetch='Arrigetch Peaks, Brooks Range', chugach='Chugach Mountains', mesa_wrangell='Flat-topped summits, Wrangell Mountains',
            mesa_spectrum='Flat-topped summits, northwest British Columbia', chena='Chena uplands, interior Alaska')
A = [150 * 1.16 ** i for i in range(22)]; F = 4                      # 200 m cells, 3.6 km margin
sites = []
def vmax4(ref, vol):
    """log10 of the winning SCOOPS volume at the most demanding 50 m cell of each 200 m cell, x 20, as bytes (0 = none)"""
    n = ref.shape[0] // F; r = ref[:n * F, :n * F].reshape(n, F, n, F).transpose(0, 2, 1, 3).reshape(n, n, -1); v = vol[:n * F, :n * F].reshape(n, F, n, F).transpose(0, 2, 1, 3).reshape(n, n, -1)
    w = np.take_along_axis(v, np.nanargmax(np.nan_to_num(r, nan=-1), -1)[..., None], -1)[..., 0]
    return np.where((r.max(-1) > 0) & (w > 0), np.round(np.log10(np.maximum(w, 1)) * 20), 0).astype(np.uint8)
for s, name in PICK.items():
    z, dx, p, _ = refs_phi.ground(s); z = z[::-1]; m = 72; e = slice(p - m, z.shape[0] - p + m)          # correctly placed ground; SCOOPS at each friction angle (refs_phi.py)
    rv = [np.load(MP / f'phi_{s}/phi{ph}.npz') for ph in refs_phi.PHIS]; rv = [(q['ref'][::-1], q['vol'][::-1]) for q in rv]
    st = [np.degrees(forms(z, dx, a)[0])[e, e][F // 2::F, F // 2::F][::-1] for a in A]
    n = st[0].shape[0]; bl = lambda q: q.reshape(q.shape[0] // F, F, -1, F).mean((1, 3))
    gy, gx = np.gradient(bl(z[e, e]), F * dx); g = np.hypot(gx, gy); az, al = math.radians(315), math.radians(45)
    hs = (math.sin(al) + math.cos(al) * (-gx * math.sin(az) - gy * math.cos(az)) * 1.0) / np.sqrt(1 + g * g)
    sites.append(dict(id=s, name=name, n=n, cell=F * dx, margin=m // F, slope=b64(np.round(np.clip(np.stack(st), 0, 63) * 4).astype(np.uint8)),
                      hs=b64(np.round(np.clip(hs, 0, 1) * 255).astype(np.uint8)[::-1]), scoops=[b64(np.round(np.clip(bl(ref.astype(float)), 0, 65000)).astype(np.uint16)[::-1]) for ref, vol in rv],
                      svol=[b64(vmax4(ref, vol)[::-1]) for ref, vol in rv]))
tabs = []
for phi in (15, 20, 25, 30):
    t = np.load(HERE / f'tables/phi{phi}.npz'); i = int(np.argmin(np.abs(t['kss']))); T = t['T'][:, i, i]
    tabs.append(dict(phi=phi, beta=[float(v) for v in t['betas']], c=T[:, 0].round(5).tolist(), R=T[:, 1].tolist(), D=T[:, 2].round(4).tolist(), a=np.minimum.accumulate(T[:, 3]).round(4).tolist()))
t = np.load(HERE / 'tables/phi20.npz')
curv = dict(beta=[float(v) for v in t['betas']], k=[float(v) for v in t['kss']], c=np.where(np.isfinite(t['T'][..., 0]), t['T'][..., 0], -1).round(5).tolist())
lf = {k: dict(scoops=v['scoops'], slope=v['ff_none'], both=v['ff_both'], logV=v['logV']) for k, v in json.load(open(HERE / 'tables/landforms.json')).items()}
keep = lambda o: {k: round(o[k], 3) for k in ('ratio', 'sd_dex', 'r', 'iou', 'max_s', 'max_g') if k in o}
data = dict(A=A, phis=list(refs_phi.PHIS), sites=sites, tabs=tabs, curv=curv, landforms=lf, scores={**{k: keep(v) for k, v in real.items()}, **{k: keep(v) for k, v in base.items()}}, challenge={k: keep(v) for k, v in json.load(open(HERE / 'tables/challenge.json')).items()})
(HERE / 'methods').mkdir(exist_ok=True)
(HERE / 'methods/data.js').write_text('window.SD = ' + json.dumps(data, separators=(',', ':')) + ';\n')
print('data.js', (HERE / 'methods/data.js').stat().st_size / 1e6, 'MB')
