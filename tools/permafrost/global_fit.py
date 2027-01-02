#!/opt/anaconda3/bin/python3
"""Gruber 2012 worldwide: the lapse fit of kernel_fit.py on his own 30 arc-second
grid (60 S to 90 N), so his air temperature can be taken to any finer grid as

    MAAT_fine = MAAT_30s + b (elev_fine - elev_30s)      PZI from pzi_curve

Same rule as Alaska: at every cell MAAT is regressed on elevation under a
Gaussian kernel (sigma 15 km; 50 km where the relief under it is too small,
sd < 75 m; else the median of the local fits), b clipped to a physical range.
On a latitude-longitude grid the kernel is kept round on the ground by working
in latitude bands, with the east-west sigma in cells divided by cos(latitude).

Elevation for the FIT is ETOPO 2022 at 30 arc-seconds (Gruber's own was
SRTM30/GTOPO30-class). When b is applied, elev_30s must be the fine terrain
averaged to the 30 s cell, not ETOPO.

    global_fit.py             -> permafrost_build/global/gruber_b.i16 (C/km x 1000), gruber_scale.u8, fit.json
"""
import json, sys, time
from pathlib import Path
import numpy as np, rasterio
from rasterio.windows import Window
from scipy.ndimage import gaussian_filter1d

SRC = Path('/Volumes/Nunatak/permafrost_src/gruber')
ETOPO = '/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_30s_N90W180_surface.tif'
OUT = Path('/Volumes/Nunatak/permafrost_build/global')
NY, NX, CELL = 18000, 43200, 1 / 120.0
KM = 111.195 * CELL                     # km per cell, north-south
S_LOC, S_WIDE, RELIEF_MIN, W_MIN = 15.0, 50.0, 75.0, 50.0
B_RANGE = (-0.010, 0.002)
BAND = 240                              # rows (2 degrees)
ND = -32768


def G(a, sy, sx):
    a = gaussian_filter1d(a, sy, axis=0, mode='constant', truncate=3.0)
    return gaussian_filter1d(a, sx, axis=1, mode='wrap', truncate=3.0)


def fit(w, e, T, sy, sx):
    S1 = G(w, sy, sx)
    n_eff = S1 * 2 * np.pi * sy * sx
    S = np.maximum(S1, 1e-9)
    em, Tm = G(w * e, sy, sx) / S, G(w * T, sy, sx) / S
    Vee = G(w * e * e, sy, sx) / S - em ** 2
    VeT = G(w * e * T, sy, sx) / S - em * Tm
    ok = (n_eff >= W_MIN) & (Vee > RELIEF_MIN ** 2)
    return np.where(ok, VeT / np.where(Vee > 0, Vee, 1), np.nan), ok


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    maat = np.memmap(SRC / 'MAAT_MEAN.flt', '<f4', 'r', shape=(NY, NX))
    donef = OUT / 'bands_done.txt'              # resumable: one line per finished band
    done = set(int(x) for x in donef.read_text().split()) if donef.exists() else set()
    if done:
        bo = np.load(OUT / 'gruber_b.i16.npy', mmap_mode='r+'); so = np.load(OUT / 'gruber_scale.u8.npy', mmap_mode='r+')
    else:
        bo = np.lib.format.open_memmap(OUT / 'gruber_b.i16.npy', 'w+', np.int16, (NY, NX)); bo[:] = ND
        so = np.lib.format.open_memmap(OUT / 'gruber_scale.u8.npy', 'w+', np.uint8, (NY, NX))
    t0 = time.time()
    with rasterio.open(ETOPO) as ds:
        assert ds.width == NX and abs(ds.transform.f - 90) < 1e-6
        for r0 in range(0, NY, BAND):
            if r0 in done:
                continue
            lat = 90 - (r0 + BAND / 2) * CELL
            c = max(np.cos(np.radians(min(abs(lat) + 1, 88))), 0.035)
            pad = int(np.ceil(3 * S_WIDE / KM)) + 2
            a, b = max(0, r0 - pad), min(NY, r0 + BAND + pad)
            T = np.array(maat[a:b], np.float64)
            core = T[r0 - a:r0 - a + BAND]
            if not (core > -9000).any():
                continue
            e = ds.read(1, window=Window(0, a, NX, b - a)).astype(np.float64)
            w = (T > -9000).astype(np.float64)
            T *= w; e *= w
            out = []
            for s in (S_LOC, S_WIDE):
                bb, ok = fit(w, e, T, s / KM, s / (KM * c))
                out.append((bb[r0 - a:r0 - a + BAND], ok[r0 - a:r0 - a + BAND]))
            land = w[r0 - a:r0 - a + BAND] > 0
            (bL, okL), (bW, okW) = out
            code = np.where(okL, 1, np.where(okW, 2, 3)).astype(np.uint8)
            val = np.clip(np.where(okL, bL, np.where(okW, bW, np.nan)), *B_RANGE)
            q = np.where(np.isfinite(val), np.rint(val * 1e6), ND + 1)      # ND + 1 = to be filled with the median
            bo[r0:r0 + BAND] = np.where(land, q, ND).astype(np.int16)
            so[r0:r0 + BAND] = np.where(land, code, 0)
            bo.flush(); so.flush()
            with open(donef, 'a') as f:
                f.write(f'{r0}\n')
            print(f'{lat:6.1f}  land {land.mean():.3f}  local {okL[land].mean():.2f}  wide {(~okL & okW)[land].mean():.2f}  '
                  f'b {np.nanmedian(val[land]) * 1000:.2f} C/km  ({time.time() - t0:.0f}s)', file=sys.stderr, flush=True)
    sample = []                                 # median of the local fits, thinned by cos(latitude)
    for r0 in range(0, NY, BAND):
        sel = np.asarray(so[r0:r0 + BAND]) == 1
        if sel.any():
            v = np.asarray(bo[r0:r0 + BAND])[sel] / 1e6
            k = max(1, int(v.size * np.cos(np.radians(90 - (r0 + BAND / 2) * CELL)) / 400))
            sample.append(np.random.default_rng(r0).choice(v, min(k, v.size), replace=False))
    med = float(np.median(np.concatenate(sample)))
    for r0 in range(0, NY, 2000):
        blk = bo[r0:r0 + 2000]
        blk[blk == ND + 1] = int(round(med * 1e6))
    bo.flush(); so.flush()
    n = [int((so[r0:r0 + 2000] == k).sum()) for k in (1, 2, 3) for r0 in range(0, NY, 2000)]
    cnt = [sum(n[i * 9:(i + 1) * 9]) for i in range(3)]
    json.dump(dict(median_b_C_per_km=med * 1000, cells_local=cnt[0], cells_wide=cnt[1], cells_median=cnt[2],
                   sigma_km=[S_LOC, S_WIDE], relief_min_m=RELIEF_MIN, b_range=B_RANGE, elevation='ETOPO 2022 30 s surface',
                   units='gruber_b.i16.npy = C/m x 1e6; rows from 90 N, columns from 180 W, 30 arc-seconds'),
              open(OUT / 'fit.json', 'w'), indent=1)
    print('median', med * 1000, cnt, file=sys.stderr)


if __name__ == '__main__':
    main()
