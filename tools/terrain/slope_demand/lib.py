"""Shared: SCOOPS size-free search on any height map, and the geometric estimate of required cohesion."""
import sys, math, warnings
from pathlib import Path
import numpy as np
from scipy.signal import fftconvolve
from scipy.interpolate import RegularGridInterpolator
warnings.filterwarnings('ignore')
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'scoops_dev'))
import scoops as S
import statewide as W
G = 26.0
MP = Path('/Volumes/Nunatak/terrain_build/scoops_state/multi_pilot')
R0 = lambda v: 1.36 * v ** (1 / 3)

def scoops_ref(dem, dx, phi=20.0, levels=(200., 100., 50.), workers=4, spacing=.44, span=20, extras=False, vtop=1e10):
    """dem south-up on the finest grid (levels[-1] == dx). As scoops_dev/vlevels.py, fresh seeds only.
    Returns creq, volume of the winner (and its sphere) on the fine grid."""
    acc = None
    for li, d in enumerate(levels):
        f = int(round(d / dx)); n = dem.shape[0] // f * f
        z = dem[:n, :n].reshape(n // f, f, n // f, f).mean((1, 3)) if f > 1 else dem
        vmin = (6 * d / 1.36) ** 3; vmax = vtop if li == 0 else span * vmin
        v = 3 * vmin; r = R0(v); step = max(1, int(round(spacing * r / d)))
        xn, yn = W.active_nodes(z, d, r, phi, step)
        if not len(xn): continue
        q = S.search(S.Grid(z.astype(float), d), xn, yn, 0, 0, 1, 1, vmin, vmax, 0, gamma=G, phis=[phi], edges=[vmin, vmax], workers=workers, extras=True,
                     vclimb=dict(lnR=np.full(len(xn), math.log(3 * r)), lnV=np.full(len(xn), math.log(v)), hxy=.22, hlr=.15, hlv=.4, nhalve=2, maxmoves=24))
        up = lambda a: np.pad(np.repeat(np.repeat(a, f, -2), f, -1), [(0, 0)] * (a.ndim - 2) + [(0, dem.shape[0] - n)] * 2)
        new = [up(q['creq'][0, 0]), up(q['creq_vol'][0, 0]), up(q['xf'][[13, 14, 15, 16]])]
        if acc is None: acc = new
        else:
            b = new[0] > acc[0]
            acc = [np.where(b, new[0], acc[0]), np.where(b, new[1], acc[1]), np.where(b[None], new[2], acc[2])]
    if acc is None: z = np.zeros_like(dem); return z, z, np.zeros((4,) + dem.shape)
    return acc

_T = {}
def table(phi):
    if phi not in _T:
        t = np.load(HERE / f'tables/phi{phi:g}.npz')
        b = np.r_[phi, t['betas']]; ks, kt = t['kss'], t['kts']
        c, a = t['T'][..., 0].copy(), t['T'][..., 3].copy()
        # blanks (no cap of this volume closes under so hollow a ground): needs nothing here
        c = np.nan_to_num(c); a = np.where(np.isfinite(a), a, 1.3)
        c = np.concatenate([np.zeros((1,) + c.shape[1:]), c]); a = np.concatenate([a[:1], a])
        _T[phi] = (RegularGridInterpolator((b, ks, kt), c), b, ks, kt)
    return _T[phi]

def kernels(a, dx):
    """Weighted least-squares quadratic over a disc of radius a, weight = thickness of a paraboloid cap, 1 - r^2/a^2.
    Returns convolution kernels (already flipped) for zx, zy, zxx, zyy, zxy, mean."""
    k = int(math.ceil(a / dx)); x = np.arange(-k, k + 1) * dx
    X, Y = np.meshgrid(x, x); w = np.maximum(1 - (X * X + Y * Y) / a ** 2, 0)
    B = np.stack([np.ones_like(X), X, Y, X * X / 2, Y * Y / 2, X * Y]).reshape(6, -1)
    M = np.linalg.solve((B * w.ravel()) @ B.T, B * w.ravel()).reshape((6,) + X.shape)
    return M[[1, 2, 3, 4, 5, 0]][:, ::-1, ::-1]

def forms(z, dx, a):
    """slope (rad), curvature down slope and across it (1/m, + convex, normal to the slope), at footprint radius a."""
    p, q, r, t, s, m = [fftconvolve(z, k, mode='same') for k in kernels(a, dx)]
    g2 = p * p + q * q + 1e-12
    zss = (p * p * r + 2 * p * q * s + q * q * t) / g2
    ztt = (q * q * r - 2 * p * q * s + p * p * t) / g2
    return np.arctan(np.sqrt(g2)), -zss / (1 + g2) ** 1.5, -ztt / np.sqrt(1 + g2), p, q

def disc_max(c, a, dx):
    from cv2 import dilate
    k = int(round(a / dx)); y, x = np.ogrid[-k:k + 1, -k:k + 1]
    return dilate(c.astype(np.float32), (x * x + y * y <= k * k).astype(np.uint8))

VOLS = 10 ** np.arange(7.05, 10.01, .15)
def geometric(z, dx, phi=20.0, vols=VOLS, fa=1.0, fpaint=.9, curv='both', cap=1.29, detail=False):
    """Pseudo-SCOOPS: at each volume the slope and curvatures over the cap's footprint, the cohesion of the best cap
    on that quadratic ground (table), painted over the footprint; the most demanding volume wins."""
    f, b, ks, kt = table(phi)
    best = np.zeros(z.shape, np.float32); vol = np.zeros(z.shape, np.float32); per = []
    for v in vols:
        r = R0(v)
        be, k1, k2, *_ = forms(z, dx, fa * r)
        if curv == 'none': k1 = k2 = np.zeros_like(be)
        if curv == 'across': k1 = np.zeros_like(be)
        if curv == 'along': k2 = np.zeros_like(be)
        P = np.stack([np.clip(np.degrees(be), b[0], b[-1]), np.clip(k1 * r, ks[0], ks[-1]), np.clip(k2 * r, kt[0], kt[-1])], -1)
        c = f(P.reshape(-1, 3)).reshape(z.shape) * G * r
        per.append(c)
        cp = disc_max(c, fpaint * r, dx)
        u = cp > best; best[u] = cp[u]; vol[u] = v
    return (best, vol, per) if detail else (best, vol)

def footprint_first(z, dx, phi=20.0, vmin=1.07e7, vmax=1e10, ratio=1.13, curv='none', fpaint=1.0, law=False, detail=False):
    """The same estimate with the footprint as the scale. At each map radius a: slope (and curvature) over the disc;
    the table gives the best cap's footprint radius in units of r0 at that slope, hence r0, the volume and the cohesion.
    law: no table; a cap of fixed shape, c = gamma h cos(b) sin(b - phi)/cos(phi), h = LAW_H a."""
    f, b, ks, kt = table(phi)
    t = np.load(HERE / f'tables/phi{phi:g}.npz'); i0 = int(np.argmin(np.abs(ks)))
    al = np.r_[t['T'][0, i0, i0, 3], t['T'][:, i0, i0, 3]]; al = np.minimum.accumulate(np.r_[al[:1], al[1:]])
    best = np.zeros(z.shape, np.float32); vol = np.zeros(z.shape, np.float32); amap = np.zeros(z.shape, np.float32)
    a = al.min() * R0(vmin); amax = al.max() * R0(vmax)
    while a < amax:
        be, k1, k2, *_ = forms(z, dx, a); bd = np.clip(np.degrees(be), b[0], b[-1])
        r = a / np.interp(bd, b, al); V = (r / 1.36) ** 3
        zero = np.zeros_like(be)
        k1 = k1 if curv in ('both', 'along') else zero; k2 = k2 if curv in ('both', 'across') else zero
        if law:
            c = G * LAW_H * a * np.cos(be) * np.sin(be - math.radians(phi)) / math.cos(math.radians(phi))
        else:
            c = f(np.stack([bd, np.clip(k1 * r, ks[0], ks[-1]), np.clip(k2 * r, kt[0], kt[-1])], -1).reshape(-1, 3)).reshape(z.shape) * G * r
        c = np.where((V >= vmin) & (V <= vmax), np.maximum(c, 0), 0)
        cp = disc_max(c, fpaint * a, dx); vp = V if not detail else V
        u = cp > best; best[u] = cp[u]; amap[u] = a
        a *= ratio
    return best, amap
LAW_H = .13

def score(g, s):
    """g, s: geometric and SCOOPS cohesion on the same cells."""
    m = (g > 0) & (s > 0); o = dict(needs_s=float((s > 0).mean()), needs_g=float((g > 0).mean()), iou=float(m.sum() / max(((g > 0) | (s > 0)).sum(), 1)))
    t = s > 50
    o['n50'] = float(t.mean())
    if t.sum() > 50:
        q = np.log10(np.maximum(g[t], 1) / s[t])
        o.update(ratio=float(10 ** np.median(q)), sd_dex=float((np.percentile(q, 84) - np.percentile(q, 16)) / 2),
                 within30=float(np.mean(np.abs(q - np.median(q)) < math.log10(1.3))), r=float(np.corrcoef(g[t], s[t])[0, 1]),
                 max_s=float(s.max()), max_g=float(g.max()))
    return o
