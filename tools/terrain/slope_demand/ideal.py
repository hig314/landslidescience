#!/opt/anaconda3/bin/python3
"""One spherical surface under idealised ground: the closed form against the SCOOPS core.

Ground: z = -x tan(b) in map coordinates bent by curvatures ks (down slope) and kt (across), both measured
normal to the slope and positive where the ground is convex. A sphere centred on the normal through the
origin cuts a cap of volume V. For each radius: required cohesion (Bishop and Ordinary) from scoops.single.
Closed form (thin cap): thickness T = D - (ks + 1/R) s^2/2 - (kt + 1/R) t^2/2, so
    D = sqrt(V/pi) [(ks + 1/R)(kt + 1/R)]^(1/4),   c = gamma (D/2) sin(b - phi)/cos(phi).
"""
import sys, json, math
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scoops_dev'))
import scoops as S
G = 26.0
r0 = lambda V: 1.36 * V ** (1 / 3)

def ground(b, ks, kt, dx, n):
    """Height map of the tilted quadratic surface; solved for the normal offset at each map point."""
    x = (np.arange(n) - n / 2 + .5) * dx
    X, Y = np.meshgrid(x, x)
    cb, sb = math.cos(b), math.sin(b)
    # point = s*(cb, -sb) + m*(sb, cb) in (x down slope, z);  m = -ks s^2/2 - kt y^2/2
    # beyond s1 = 1.7 r0 the profile carries on straight, so a strong bend never folds back over itself
    s1 = 1.7 * r0(1e7)
    a = np.linspace(-4 * n * dx, 4 * n * dx, 400001)
    q = np.where(np.abs(a) < s1, -.5 * ks * a * a, -.5 * ks * s1 * s1 - ks * s1 * (np.abs(a) - s1))
    t1 = 1.7 * r0(1e7)
    mt = np.where(np.abs(Y[:, 0]) < t1, -.5 * kt * Y[:, 0] ** 2, -.5 * kt * t1 * t1 - kt * t1 * (np.abs(Y[:, 0]) - t1))
    out = np.zeros_like(X)
    for j in range(n):
        xx = a * cb + (q + mt[j]) * sb
        zz = -a * sb + (q + mt[j]) * cb
        inc = np.maximum.accumulate(xx)
        ok = np.r_[True, np.diff(inc) > 0]
        out[j] = np.interp(X[j], inc[ok], zz[ok])
    return out

def creq(g, xc, yc, zc, R, phi):
    o = S.single(g, xc, yc, zc, R, 1e-6, phi, G)
    if not o['v'] > 0: return None
    f = lambda c: S.single(g, xc, yc, zc, R, c, phi, G)['f_bishop'] - 1
    co = o['tau'] - o['sigma'] * math.tan(math.radians(phi))
    lo, hi = 0.0, max(4 * abs(co), 50)
    if f(1e-6) >= 0: return o['v'], 0.0, co, o
    for _ in range(40):
        mid = .5 * (lo + hi)
        if f(mid) < 0: lo = mid
        else: hi = mid
    return o['v'], .5 * (lo + hi), co, o

def best(b_deg, ks_r, kt_r, phi=20.0, V=1e7, res=14, half=5):
    """ks_r, kt_r: curvature x r0. Returns rows (R/r0, D, c_bishop, c_ordinary, c_closed, footprint area)."""
    r = r0(V); dx = r / res; n = int(2 * half * res)
    b = math.radians(b_deg)
    dem = ground(b, ks_r / r, kt_r / r, dx, n)
    if not np.isfinite(dem).all(): return []
    g = S.Grid(dem, dx)
    o0 = n * dx / 2
    rows = []
    for m in (0.6, .8, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5, 7):
        R = m * r
        if ks_r + 1 / m <= 0.05 or kt_r + 1 / m <= 0.05: continue
        lo, hi = 0.0, 1.6 * r
        for _ in range(26):
            D = .5 * (lo + hi)
            c = (R - D)
            v = S.single(g, o0 + c * math.sin(b), o0, c * math.cos(b), R, 0, phi, G)['v']
            if v < V: lo = D
            else: hi = D
        if hi > 1.55 * r: continue
        c = R - D
        q = creq(g, o0 + c * math.sin(b), o0, c * math.cos(b), R, phi)
        if q is None or abs(q[0] / V - 1) > .05: continue
        Dc = math.sqrt(V / math.pi) * ((ks_r / r + 1 / R) * (kt_r / r + 1 / R)) ** .25
        cc = G * Dc / 2 * math.sin(b - math.radians(phi)) / math.cos(math.radians(phi))
        rows.append((m, D, q[1], q[2], cc, q[3]['ah'], q[3]['sigma'], q[3]['tau'], Dc))
    return rows

def table(phi, betas, kss, kts):
    from concurrent.futures import ProcessPoolExecutor
    jobs = [(b, s, t, phi) for b in betas for s in kss for t in kts]
    with ProcessPoolExecutor(4) as ex:
        rs = list(ex.map(_one, jobs, chunksize=4))
    return np.array(rs).reshape(len(betas), len(kss), len(kts), 5)

def _one(j):
    q = best(*j[:3], phi=j[3])
    if not q: return [np.nan] * 5
    k = max(q, key=lambda t: t[2]); r = r0(1e7)
    return [k[2] / (G * r), k[0], k[1] / r, math.sqrt(k[5] / math.pi) / r, k[4] / (G * r)]

if __name__ == '__main__' and len(sys.argv) > 1:
    phi = float(sys.argv[1]); S._load()
    betas = [b for b in range(5, 70, 5) if b > phi] if phi % 5 else [phi + 2.5] + [b for b in range(5, 70, 5) if b > phi]
    kss = kts = [-.8, -.6, -.4, -.2, 0, .2, .4, .6, .9, 1.3]
    T = table(phi, betas, kss, kts)
    out = Path(sys.argv[2]); np.savez(out, phi=phi, betas=betas, kss=kss, kts=kts, T=T, fields=['c/(G r0)', 'R/r0', 'D/r0', 'a_map/r0', 'closed'])
    b = betas.index(35) if 35 in betas else len(betas) // 2
    print('beta', betas[b]); print('c / plane c, rows ks, cols kt'); print(np.round(T[b, :, :, 0] / T[b, 4, 4, 0], 2))
    print('closed / solver'); print(np.round(T[b, :, :, 4] / T[b, :, :, 0], 2))
    print('plane: beta, c/(G r0), R/r0, D/r0, a/r0'); print(np.c_[betas, np.round(T[:, 4, 4, :4], 3)])
elif __name__ == '__main__':
    print('plane: beta | R/r0 of best, c_bishop, c_ord at it, c/(G r0), closed form there, D/r0, aspect D/sqrt(A/pi)')
    V = 1e7; r = r0(V)
    for phi in (0, 20, 30):
        for b in (15, 25, 30, 35, 40, 45, 50, 55):
            if b <= phi: continue
            q = best(b, 0, 0, phi)
            if not q: continue
            k = max(q, key=lambda t: t[2])
            print(phi, b, k[0], *[round(v, 3) for v in (k[2], k[3], k[2] / (G * r), k[4], k[1] / r, k[1] / math.sqrt(k[5] / math.cos(math.radians(b)) / math.pi))], '| c by R', [(t[0], round(t[2])) for t in q])
    print('curved, phi 20, beta 35: ks_r kt_r | best R/r0 cB | cB / plane | (closed form at that R)/cB')
    p = max(best(35, 0, 0), key=lambda t: t[2])[2]
    for ks in (-.6, -.3, 0, .3, .6):
        for kt in (-.6, -.3, 0, .3, .6):
            q = best(35, ks, kt)
            if not q: print(ks, kt, 'none'); continue
            k = max(q, key=lambda t: t[2])
            print(ks, kt, k[0], round(k[2]), round(k[2] / p, 3), round(k[4] / k[2], 3) if k[2] else None)
