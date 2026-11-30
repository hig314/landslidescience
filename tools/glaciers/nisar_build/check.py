"""Are a track's months consistent? (NISAR timelapse, step 4.)

    check.py NAME A164 [--ref 2026-08]

Geometry: each month against the reference month, phase correlation of high-passed
HH+HV in 256 px windows over the whole grid (upsampled x10), the median shift of the
windows that match well (NCC >= 0.4) and their spread; a plane through the window
shifts says whether the error is more than a translation.
Brightness: each month's median HH and HV over pixels that are steady in every
month (low month-to-month spread), against the reference; a release with a
different calibration shows as a step.
"""
import argparse, glob, os
import numpy as np
from scipy.ndimage import gaussian_filter
from skimage.registration import phase_cross_correlation

OUT = '/Volumes/Nunatak/glacier_nisar'
ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('layer'); ap.add_argument('--ref', default='2026-08')
a = ap.parse_args()
d = os.path.join(OUT, a.name, a.layer)
months = sorted(os.path.basename(f)[:7] for f in glob.glob(os.path.join(d, '*.npz')) if '.part' not in f)
S = 2                                               # work at half resolution (~19 m) for speed


def load(m):
    z = np.load(os.path.join(d, m + '.npz'))
    return z['hh'][::S, ::S].astype(np.float32), z['hv'][::S, ::S].astype(np.float32), str(z['release'])


def hp(x):
    x = np.where(np.isfinite(x), x, np.nanmedian(x)); x = gaussian_filter(x, 1)
    return x - gaussian_filter(x, 6)


ref_hh, ref_hv, _ = load(a.ref)
B = hp(ref_hh + ref_hv); H, W = B.shape
stack_hh, stack_hv, rel = {}, {}, {}
for m in months:
    stack_hh[m], stack_hv[m], rel[m] = load(m)
steady = np.nanstd(np.array([stack_hh[m] for m in months]), 0) < 1.5
print(f'{len(months)} months; steady pixels for brightness: {steady.mean():.0%}')
print('month    release          shift E / N (m)   spread (m)  windows  tilt E across grid (m)   HH, HV minus ref on steady ground (dB)')
for m in months:
    A = hp(stack_hh[m] + stack_hv[m]); got = []
    for y0 in range(0, H - 256 + 1, 192):
        for x0 in range(0, W - 256 + 1, 192):
            p = A[y0:y0 + 256, x0:x0 + 256]; q = B[y0:y0 + 256, x0:x0 + 256]
            s, _, _ = phase_cross_correlation(q, p, upsample_factor=10, normalization=None)
            if max(abs(s)) > 15:
                continue
            c = np.corrcoef(np.roll(p, (int(round(s[0])), int(round(s[1]))), (0, 1))[20:-20, 20:-20].ravel(),
                            q[20:-20, 20:-20].ravel())[0, 1]
            if c >= 0.4:
                got.append((s[0], s[1], x0 + 128))
    g = np.array(got); px = 19.109 * S * 0.5        # Mercator m -> ground m at ~60 N
    sh = np.median(g[:, :2], 0)
    spread = np.median(np.abs(g[:, :2] - sh), 0) * 1.4826 * px
    tilt = np.polyfit(g[:, 2] / W - .5, g[:, 1], 1)[0] * px if len(g) > 5 else np.nan
    dhh = np.nanmedian(stack_hh[m][steady]) - np.nanmedian(ref_hh[steady])
    dhv = np.nanmedian(stack_hv[m][steady]) - np.nanmedian(ref_hv[steady])
    print(f'{m}  {rel[m]:15s}  {-sh[1] * px:+6.1f} / {sh[0] * px:+6.1f}    {spread[1]:4.1f}/{spread[0]:4.1f}   {len(g):4d}      {tilt:+6.1f}'
          f'                 {dhh:+5.2f}, {dhv:+5.2f}')
