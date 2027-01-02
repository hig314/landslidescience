#!/opt/anaconda3/bin/python3
"""The fine terrain averaged to Gruber's 30 arc-second cells, worldwide: the reference elevation his air temperature is
anchored on when it is taken to a finer grid,

    MAAT_fine = MAAT_30s + b (elev_fine - elev_30s)          b from global_fit.py; PZI from the curve in kfit/pzi_curve.json

It must be the SAME terrain the fine grid is cut from (the Mapterhorn planet extract), not ETOPO: the correction then sums to
zero over each cell and his published value is kept as the cell mean. Every z10 tile is read once and its pixels binned into the
30 s cells they fall in (sea pixels count, at the height the source gives them).

    global_elev30.py            -> permafrost_build/global/elev30.i16.npy (m; -32768 where no tile), resumes by tile row
    global_elev30.py --check    compare with ETOPO 2022 30 s and print
"""
import json, math, sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'terrain'))
import bake_slope_global as BG                            # noqa: E402
OUT = Path('/Volumes/Nunatak/permafrost_build/global'); NY, NX, Z, TILE = 18000, 43200, 10, 512; N = 2 ** Z

def rows_of(ty):
    """30 s row of each pixel row of tile row ty (rows count from 90 N)."""
    y = (ty + (np.arange(TILE) + .5) / TILE) / N; lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * y)))); return np.floor((90 - lat) * 120).astype(int)

def main():
    OUT.mkdir(parents=True, exist_ok=True); sp, cp, dp = OUT / 'elev30_sum.f4.npy', OUT / 'elev30_n.u2.npy', OUT / 'elev30_rows.txt'
    done = set(int(x) for x in dp.read_text().split()) if dp.exists() else set()
    if done: S = np.load(sp, mmap_mode='r+'); C = np.load(cp, mmap_mode='r+')
    else: S = np.lib.format.open_memmap(sp, 'w+', np.float32, (NY, NX)); C = np.lib.format.open_memmap(cp, 'w+', np.uint16, (NY, NX))
    arc = BG.archive(); t0 = time.time(); cols = [np.floor(((tx + (np.arange(TILE) + .5) / TILE) / N * 360) * 120).astype(int) for tx in range(N)]
    for ty in range(N):
        r = rows_of(ty)
        if r.max() < 0 or r.min() >= NY or ty in done: continue
        ok = (r >= 0) & (r < NY); rr = r[ok]; ru, rs = np.unique(rr, return_index=True); rn = np.diff(np.r_[rs, rr.size]); got = 0
        for tx in range(N):
            b = arc.get(Z, tx, ty)
            if b is None: continue
            h = BG.decode(b, f'{Z}/{tx}/{ty}')[ok]; c = cols[tx]; cu, cs = np.unique(c, return_index=True); cn = np.diff(np.r_[cs, c.size])
            a = np.add.reduceat(np.add.reduceat(h, cs, axis=1), rs, axis=0)
            S[ru[0]:ru[-1] + 1, cu[0]:cu[-1] + 1] += a; C[ru[0]:ru[-1] + 1, cu[0]:cu[-1] + 1] += np.outer(rn, cn).astype(np.uint16); got += 1
        S.flush(); C.flush(); open(dp, 'a').write(f'{ty}\n')
        if ty % 10 == 0: print(f'tile row {ty} lat {90 - r.mean() / 120:.1f} tiles {got} ({(time.time() - t0) / 60:.0f} min)', flush=True)
    E = np.lib.format.open_memmap(OUT / 'elev30.i16.npy', 'w+', np.int16, (NY, NX))
    for r0 in range(0, NY, 1000):
        s, c = np.asarray(S[r0:r0 + 1000]), np.asarray(C[r0:r0 + 1000]); E[r0:r0 + 1000] = np.where(c > 0, np.rint(s / np.maximum(c, 1)), -32768).astype(np.int16)
    E.flush(); print('wrote', OUT / 'elev30.i16.npy', flush=True)

def check():
    import rasterio
    from rasterio.windows import Window
    E = np.load(OUT / 'elev30.i16.npy', mmap_mode='r'); out = {}
    with rasterio.open('/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_30s_N90W180_surface.tif') as d:
        for name, (lat, lon) in dict(alps=(46.5, 9.5), himalaya=(28.5, 86.0), andes=(-13.5, -72.0), denali=(63.0, -151.0), kilimanjaro=(-3.1, 37.3), nz=(-43.6, 170.2)).items():
            r0, c0 = int((90 - lat) * 120) - 120, int((lon + 180) * 120) - 120; a = np.asarray(E[r0:r0 + 240, c0:c0 + 240]).astype(float); e = d.read(1, window=Window(c0, r0, 240, 240)).astype(float)
            ok = (a > -32768) & (e > 0); df = (a - e)[ok]; out[name] = dict(cells=int(ok.sum()), have=float((a > -32768).mean()), median=float(np.median(df)), p5=float(np.percentile(df, 5)), p95=float(np.percentile(df, 95)), r=float(np.corrcoef(a[ok], e[ok])[0, 1]), max_ours=float(a[ok].max()), max_etopo=float(e[ok].max()))
    json.dump(out, open(OUT / 'elev30_check.json', 'w'), indent=1); print(json.dumps(out, indent=1))

if __name__ == '__main__':
    check() if '--check' in sys.argv else main()
