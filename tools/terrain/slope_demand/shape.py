#!/opt/anaconda3/bin/python3
"""One gross curvature number for cones and bowls. Calibrated on ideal landforms only; real patches are the test.

shape.py forms    SCOOPS on a family of ideal forms, and candidate variables at the winning footprint -> tables/shape_forms.json
shape.py real     the same correction, unchanged, on the 16 patches"""
import json, sys
from real import *
CAND = ('across', 'along', 'sum', 'bulge')
def ring_kernel(a, dx, w=.15):
    k = int(math.ceil(a * (1 + w) / dx)); x = np.arange(-k, k + 1) * dx; X, Y = np.meshgrid(x, x); r = np.hypot(X, Y)
    m = np.maximum(1 - np.abs(r - a) / max(w * a, dx), 0); return m / m.sum()
def variables(z, dx, a):
    """slope (rad) and four dimensionless curvatures at footprint radius a, + convex. bulge: how far the middle of the
    footprint stands above its rim, relative to a (4 x bulge = mean of the two curvatures x a for a quadratic)."""
    be, k1, k2, *_ = forms(z, dx, a)
    mid = kernels(a, dx)[5]; k = np.cos(be)
    T = np.maximum(1 - np.add.outer((np.arange(-(mid.shape[0] // 2), mid.shape[0] // 2 + 1) * dx) ** 2, (np.arange(-(mid.shape[0] // 2), mid.shape[0] // 2 + 1) * dx) ** 2) / a ** 2, 0)
    b = (fftconvolve(z, T / T.sum(), mode='same') - fftconvolve(z, ring_kernel(a, dx), mode='same')) * k / a
    return be, dict(across=k2 * a, along=k1 * a, sum=(k1 + k2) / 2 * a, bulge=3 * b)
def demand(z, dx, phi=20.0, vmin=1.07e7, vmax=1e10, ratio=1.13, var=None, lam=0.0, lo=.6, hi=1.5, want=False):
    """footprint_first with the demand multiplied by clip(1 + lam x variable). want: also the variables at the winner."""
    f, b, ks, kt = table(phi); t = np.load(HERE / f'tables/phi{phi:g}.npz'); i0 = int(np.argmin(np.abs(ks)))
    al = np.r_[t['T'][0, i0, i0, 3], t['T'][:, i0, i0, 3]]; al = np.minimum.accumulate(np.r_[al[:1], al[1:]]); cb = np.r_[0, t['T'][:, i0, i0, 0]]
    best = np.zeros(z.shape, np.float32); am = np.zeros(z.shape, np.float32); a = al.min() * R0(vmin); amax = al.max() * R0(vmax); top = (0,)
    while a < amax:
        if var or want: be, q = variables(z, dx, a)
        else: be = forms(z, dx, a)[0]
        bd = np.clip(np.degrees(be), b[0], b[-1]); r = a / np.interp(bd, b, al); V = (r / 1.36) ** 3
        c = np.interp(bd, b, cb) * G * r
        if var: c = c * np.clip(1 + (lam * q[var] if np.isscalar(lam) else np.where(q[var] > 0, lam[0], lam[1]) * q[var]), lo, hi)   # lam: one gain, or (convex, hollow)
        c = np.where((V >= vmin) & (V <= vmax), c, 0)
        if want:
            m = c[90:-90, 90:-90]; j = np.unravel_index(m.argmax(), m.shape)
            if m[j] > top[0]: top = (float(m[j]), float(a), float(bd[90:-90, 90:-90][j]), {k: float(v[90:-90, 90:-90][j]) for k, v in q.items()})
        cp = disc_max(c, a, dx); u = cp > best; best[u] = cp[u]; am[u] = a; a *= ratio
    return (best, am, top) if want else (best, am)
def ideal_forms(dx=50.0):
        N = 280; x = (np.arange(N) - N / 2 + .5) * dx; X, Y = np.meshgrid(x, x); r = np.hypot(X, Y); F = {}
        for face in (30, 40, 50):
            t = math.tan(math.radians(face))
            for H in (700, 1400):
                L = H / t; tag = f'{face} {H}'
                F['cone ' + tag] = H - t * r
                for w in (400, 1200): F[f'mesa{w} ' + tag] = np.minimum(H, H - t * (r - w))
                for w in (300, 1200): F[f'bowl{w} ' + tag] = np.minimum(H, t * (r - w))
                F['ridge ' + tag] = H - t * np.abs(X); F['plateau ' + tag] = np.minimum(H, H - t * X); F['v-valley ' + tag] = np.minimum(H, t * np.abs(X))
                F['spur ' + tag] = np.minimum(H, H - t * np.maximum(X, np.abs(Y) * .8 + X * .3 - 0))
        return F
if __name__ == '__main__':
    if sys.argv[1] == 'forms':
        PHI = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0; dx = 50.0; F = ideal_forms(); out = {}; m = slice(60, 220)
        for n, z in F.items():
            z = np.clip(z, 0, 5000); s = scoops_ref(z, dx, phi=PHI, workers=7)[0][m, m]
            _, _, top = demand(np.pad(z, 90, mode='edge'), dx, phi=PHI, want=True)
            out[n] = dict(scoops=float(s.max()), geom=top[0], a=top[1], beta=top[2], **top[3]); o = out[n]
            print(f"{n:18s} scoops {o['scoops']:6.0f} ratio needed {o['scoops'] / o['geom']:.2f} a {o['a']:5.0f} b {o['beta']:.0f} | " + ' '.join(f'{k} {o[k]:+.2f}' for k in CAND), flush=True)
        json.dump(out, open(HERE / ('tables/shape_forms.json' if PHI == 20 else f'tables/shape_forms_phi{PHI:g}.json'), 'w'))
        y = np.array([o['scoops'] / o['geom'] for o in out.values()]) - 1
        print('uncorrected: rms', round(float(np.sqrt(np.mean(y ** 2))), 3))
        for k in CAND:
            v = np.array([o[k] for o in out.values()]); lam = float(v @ y / (v @ v)); print(f'{k:8s} lambda {lam:.3f} rms left {np.sqrt(np.mean((y - lam * v) ** 2)):.3f} r {np.corrcoef(v, y)[0, 1]:.2f}')
    else:
        o = json.load(open(HERE / 'tables/shape_forms.json')).values(); y = np.array([q['scoops'] / q['geom'] for q in o]) - 1
        L = {k: float(np.array([q[k] for q in o]) @ y / np.sum(np.array([q[k] for q in o]) ** 2)) for k in CAND}
        res = {}
        for s in sorted(p.split('vlev_')[1][:-3] for p in glob.glob(str(MP / 'vlev_*_g7'))):
            z, dx, p, ref, *_ = load(s); k = slice(p, -p)
            for v in (None,) + CAND: res[f'{s}|{v}'] = score(demand(z, dx, var=v, lam=L.get(v, 0))[0][k, k], ref)
            print(f'{s:18s} ' + '  '.join(f"{v or 'slope'} {res[f'{s}|{v}'][ 'ratio']:.2f}/{res[f'{s}|{v}']['sd_dex']:.3f}/{res[f'{s}|{v}']['r']:.3f}" for v in (None,) + CAND), flush=True)
        json.dump(dict(lam=L, res=res), open(HERE / 'tables/shape_real.json', 'w'))
        for v in (None,) + CAND:
            q = [o for k, o in res.items() if k.endswith(f'|{v}')]; print(f"{v or 'slope only':10s} median ratio {np.median([o['ratio'] for o in q]):.3f} spread {np.median([o['sd_dex'] for o in q]):.4f} r {np.median([o['r'] for o in q]):.4f} within30 {np.median([o['within30'] for o in q]):.3f}")
