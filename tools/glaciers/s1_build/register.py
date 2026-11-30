"""Per-scene co-registration of a build's cached scenes (experiment, Sitkagi 2026-11-29).

Why: the Planetary Computer RTC scenes carry their own geolocation error, tens of
metres and different from scene to scene (Sitkagi: -27..-60 m E for descending
orbit 116 against Sentinel-2 and NISAR at sea level). A monthly mean of 2-5 such
scenes is blurred and placed wrong. See docs/GLACIERS.md, "Sitkagi: the radar
archive's own geolocation".

Stage 1 (relative): each scene against the median of the other scenes of the same
orbit within +-WIN days, on high-passed dB (VV+VH): phase correlation in windows,
upsampled, windows kept where the match is good (NCC), the median shift of those
windows taken. Two rounds (the reference is rebuilt from the shifted scenes).
Stage 2 (absolute) is tie_s2.py: one shift for the whole series from Sentinel-2.

    register.py NAME [--win 90] [--rounds 2]
writes OUT/NAME/registration.json: per scene dx, dy (pixels of the output grid,
+x east, +y down; the scene is moved BY this to match), windows used, spread.
"""
import argparse, datetime as dt, glob, json, os, re, sys, time
import numpy as np
from scipy.ndimage import gaussian_filter, shift as nd_shift
from skimage.registration import phase_cross_correlation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import facekit as fk                                    # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('name')
ap.add_argument('--win', type=int, default=90, help='reference: other scenes within this many days')
ap.add_argument('--rounds', type=int, default=2)
ap.add_argument('--box', type=int, default=96, help='window size, px')
ap.add_argument('--step', type=int, default=64)
ap.add_argument('--min-ncc', type=float, default=0.35)
a = ap.parse_args()
d = os.path.join(fk.OUT, a.name)
files = sorted(glob.glob(os.path.join(d, 'scenes', '*.npz')))
files = [f for f in files if not f.endswith('.part.npz')]
when = [dt.datetime.strptime(re.search(r'_(\d{8}T\d{6})_', f).group(1), '%Y%m%dT%H%M%S') for f in files]


def hp(img):
    v = np.isfinite(img)
    a_ = np.where(v, img, np.nanmedian(img)).astype(np.float32)
    a_ = gaussian_filter(a_, 1.0)
    return a_ - gaussian_filter(a_, 8.0), v


t0 = time.time()
raw = []
for f in files:
    z = np.load(f)
    raw.append((z['vv'].astype(np.float32) + z['vh'].astype(np.float32)))
raw = np.array(raw)
H, W = raw.shape[1:]
valid = np.isfinite(raw).mean((1, 2))
print(f'{len(files)} scenes {H}x{W}, loaded {time.time() - t0:.0f} s', flush=True)

days = np.array([(w - when[0]).total_seconds() / 86400 for w in when])
sh = np.zeros((len(files), 2))                          # (dy, dx) applied so far
res = {}
for rnd in range(a.rounds):
    moved = np.array([nd_shift(np.nan_to_num(raw[i], nan=-40), sh[i], order=1, mode='nearest')
                      if np.any(sh[i]) else np.nan_to_num(raw[i], nan=-40) for i in range(len(files))])
    new = np.zeros_like(sh)
    for i in range(len(files)):
        if valid[i] < 0.5:
            continue
        nb = [j for j in np.where(np.abs(days - days[i]) <= a.win)[0] if j != i and valid[j] >= 0.5]
        if len(nb) < 3:
            continue
        ref = np.median(moved[nb], 0)
        A, _ = hp(np.nan_to_num(raw[i], nan=-40)); B, _ = hp(ref)
        if np.any(sh[i]):
            A = nd_shift(A, sh[i], order=1, mode='nearest')
        got = []
        for y0 in range(0, H - a.box + 1, a.step):
            for x0 in range(0, W - a.box + 1, a.step):
                p = A[y0:y0 + a.box, x0:x0 + a.box]; q = B[y0:y0 + a.box, x0:x0 + a.box]
                if p.std() < 1e-3 or q.std() < 1e-3:
                    continue
                s, _, _ = phase_cross_correlation(q, p, upsample_factor=10, normalization=None)
                if abs(s[0]) > 8 or abs(s[1]) > 8:
                    continue
                pm = nd_shift(p, s, order=1, mode='nearest')[8:-8, 8:-8]; qm = q[8:-8, 8:-8]
                c = np.corrcoef(pm.ravel(), qm.ravel())[0, 1]
                if c >= a.min_ncc:
                    got.append((s[0], s[1], c, y0 + a.box / 2, x0 + a.box / 2))
        if len(got) < 5:
            res[i] = {'n': len(got)}
            continue
        g = np.array(got)
        med = np.median(g[:, :2], 0)
        mad = np.median(np.abs(g[:, :2] - med), 0) * 1.4826
        keep = np.all(np.abs(g[:, :2] - med) <= np.maximum(3 * mad, 0.3), 1)
        g = g[keep]
        new[i] = np.median(g[:, :2], 0)
        # a plane through the window shifts says whether one translation is enough
        X = np.c_[np.ones(len(g)), g[:, 4] / W - .5, g[:, 3] / H - .5]
        px, *_ = np.linalg.lstsq(X, g[:, 1], rcond=None); py, *_ = np.linalg.lstsq(X, g[:, 0], rcond=None)
        res[i] = {'n': int(len(g)), 'ncc': float(np.median(g[:, 2])),
                  'spread_px': [float(v) for v in np.median(np.abs(g[:, :2] - np.median(g[:, :2], 0)), 0) * 1.4826],
                  'tilt_dx_px': [float(px[1]), float(px[2])], 'tilt_dy_px': [float(py[1]), float(py[2])]}
    sh = sh + new
    print(f'round {rnd + 1}: median |update| {np.median(np.abs(new[valid >= .5]), 0)} px, '
          f'{time.time() - t0:.0f} s', flush=True)

out = []
for i, f in enumerate(files):
    r = res.get(i, {})
    out.append({'scene': os.path.basename(f)[:-4], 'when': when[i].isoformat(), 'valid': float(valid[i]),
                'dy': float(sh[i][0]), 'dx': float(sh[i][1]), **r})
json.dump({'win_days': a.win, 'rounds': a.rounds, 'note': 'dx, dy in output-grid px; the scene is moved by them',
           'scenes': out}, open(os.path.join(d, 'registration.json'), 'w'), indent=1)
S = np.array([[o['dx'], o['dy']] for o in out if 'ncc' in o]) * 10
print(f'done {time.time() - t0:.0f} s; shifts (ground m, approx): dx median {np.median(S[:, 0]):+.1f} '
      f'spread {np.percentile(S[:, 0], [5, 95])}, dy median {np.median(S[:, 1]):+.1f} spread {np.percentile(S[:, 1], [5, 95])}')
