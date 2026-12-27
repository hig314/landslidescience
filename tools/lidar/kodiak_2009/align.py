#!/opt/anaconda3/bin/python3
"""Flight-line alignment for the Kodiak 2009 cloud.

    align.py pairs TAG      per unit, per pair of lines sharing 2 m cells of TAG's ground: the height
                            difference of the two lines, the ground slope and each line's scan angle
                            there -> $W/align/pairs/
    align.py solve          least squares over all pairs -> $W/align/model.json
    align.py check TAG      the pair statistics again with $KODIAK_ALIGN set (reclass.fields then applies
                            the model), reported as plain pair offsets -> $W/align_check/

Why: the vendor classified ground from one line per place, so their DTM never
mixes lines. Ours takes ground from every line, and the lines disagree, which
shows as stripes along the flight direction against the delivered DTM (found
2026-12-23).

What the disagreement is. Every pair of neighbouring parallel lines is offset
the same way (about 0.15 m west, 0.45 m north, the line with the lower number
relative to the next), whichever way each was flown, while the two crossing
lines (29, 50) sit within 0.1 to 0.2 m of all of them. One rigid shift per
line cannot do that (the chain would put lines 7 and 16 1.5 m apart, and the
crossing lines say they are not). A displacement growing with the scan angle
can: at an overlap one line looks right and its neighbour looks left, so the
two differ by a constant. So, per line L and return at scan angle a,
    displacement = s_L + m_L * tan(a)          (east, north, up)
plus one height term b * tan(a)^2 for all lines (a scan-angle scale error
bows the swath). Two lines over ground of gradient g then differ by
    dz_ab = -g . (d_a - d_b)_horizontal + (d_a - d_b)_up.
Heights are residuals from the delivered DTM at each return's own position,
so where in a cell the returns fall does not matter. The mean of s is
unknowable from overlaps and is fixed at zero (weighted by ground returns);
a weak pull of s towards zero settles the near-degeneracy between a common
m and a ramp of s across the parallel lines.
"""
import glob, itertools, json, os, sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import reclass as R                                     # noqa: E402

DELIVERED = "/Volumes/Nunatak/lidar_build/cog/kodiak_2009.tif"
OUT = R.W + ("/align_check" if R.ALIGN else "/align")   # with a model applied, the pair statistics go beside, not over
CELL = 2            # m
SLOPE_MAX = 0.7     # steeper cells are left out (the linear model and the 2 m DTM both fail there)
DZ_MAX = 0.6        # m, a larger difference between two lines is not misalignment
MIN_PTS = 2         # returns of a line in a cell for its median to count
MAX_KEEP = 40000    # samples kept per pair per unit


def pairs_one(job):
    uid, x0, y0, tag = job
    out = f"{OUT}/pairs/{uid}.npz"
    if os.path.exists(out) or not os.path.exists(f"{R.W}/{tag}/{uid}.npy"):
        return uid, 0
    import rasterio
    from rasterio.vrt import WarpedVRT
    from scipy.ndimage import map_coordinates, gaussian_filter
    from kenai_ptd_run import read_las
    xyz, cls, rn, nr, ps = R.fields(uid)
    _, h = read_las(R.las_path(uid))
    raw = np.memmap(R.las_path(uid), dtype=np.uint8, mode="r", offset=h["offset"], shape=(h["n"] * h["reclen"],)).reshape(h["n"], h["reclen"])
    tau = R.scan_tan(raw)
    f = np.load(f"{R.W}/{tag}/{uid}.npy")
    n = int(R.UNIT + 2 * R.BUF)
    ox, oy = x0 - R.BUF, y0 + R.UNIT + R.BUF
    with rasterio.open(DELIVERED) as dl:
        with WarpedVRT(dl, crs="EPSG:6334", transform=rasterio.transform.from_origin(ox, oy, 1, 1), width=n, height=n,
                       resampling=rasterio.enums.Resampling.bilinear) as v:
            D = v.read(1).astype(np.float32)
            D[D == dl.nodata] = np.nan
    bad = ~np.isfinite(D)
    Ds = gaussian_filter(np.where(bad, 0, D), 1.5) / np.maximum(gaussian_filter((~bad).astype(np.float32), 1.5), 1e-6)
    gyi, gxi = np.gradient(Ds)          # per metre; rows run south, so the north gradient is -gyi
    g = (f == 2)
    Dz = map_coordinates(np.where(bad, -9999, D), [oy - xyz[g, 1] - 0.5, xyz[g, 0] - ox - 0.5], order=1)
    res = xyz[g, 2] - Dz
    ok = (Dz > -1000) & (np.abs(res) < 1.5)
    m = n // CELL
    ix = ((xyz[g, 0] - ox) // CELL).astype(int).clip(0, m - 1)[ok]
    iy = ((oy - xyz[g, 1]) // CELL).astype(int).clip(0, m - 1)[ok]
    res, pl, tg = res[ok], ps[g][ok], tau[g][ok]
    lines = [int(p) for p in np.unique(pl)]
    counts = {p: int((pl == p).sum()) for p in lines}
    med, tav = {}, {}
    for p in lines:
        k = pl == p
        if k.sum() < 2000:
            continue
        M = R.grid_median(ix[k], iy[k], res[k], m)
        c = np.bincount(iy[k] * m + ix[k], minlength=m * m)
        t = np.bincount(iy[k] * m + ix[k], weights=tg[k], minlength=m * m) / np.maximum(c, 1)
        M[c.reshape(m, m) < MIN_PTS] = np.nan
        med[p], tav[p] = M, t.reshape(m, m)
    c0 = CELL // 2
    gx2 = gxi[c0::CELL, c0::CELL][:m, :m]
    gn2 = -gyi[c0::CELL, c0::CELL][:m, :m]
    bad2 = bad[c0::CELL, c0::CELL][:m, :m]
    inner = np.zeros((m, m), bool)      # the unit proper, not its buffer, so no cell is counted twice
    b = int(R.BUF // CELL)
    inner[b:m - b, b:m - b] = True
    rng = np.random.default_rng(int(uid.split("_")[1]) * 7 + int(uid.split("_")[2]))
    rec = {}
    for a, c in itertools.combinations(sorted(med), 2):
        dz = med[a] - med[c]
        k = np.isfinite(dz) & inner & ~bad2 & (np.hypot(gx2, gn2) < SLOPE_MAX) & (np.abs(dz) < DZ_MAX)
        if k.sum() < 200:
            continue
        idx = np.flatnonzero(k)
        if len(idx) > MAX_KEEP:
            idx = rng.choice(idx, MAX_KEEP, replace=False)
        rec[f"{a}_{c}"] = np.c_[gx2.ravel()[idx], gn2.ravel()[idx], dz.ravel()[idx], tav[a].ravel()[idx], tav[c].ravel()[idx]].astype(np.float32)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    np.savez_compressed(out, counts=json.dumps(counts), **rec)
    return uid, sum(len(v) for v in rec.values())


def fit_pair(s):
    """Plain offset of one line from another: dz = -gx*de - gn*dn + du, trimmed. -> (de, dn, du), n, residual NMAD."""
    A = np.c_[-s[:, 0], -s[:, 1], np.ones(len(s))]
    k = np.ones(len(s), bool)
    for _ in range(3):
        sol = np.linalg.lstsq(A[k], s[k, 2], rcond=None)[0]
        r = s[:, 2] - A @ sol
        sc = 1.4826 * np.median(np.abs(r[k] - np.median(r[k])))
        k = np.abs(r) < 3 * max(sc, 0.01)
    return sol, int(k.sum()), float(sc)


def load_pairs():
    P, counts = {}, {}
    for p in sorted(glob.glob(f"{OUT}/pairs/u_*.npz")):
        z = np.load(p)
        for k, v in json.loads(str(z["counts"])).items():
            counts[int(k)] = counts.get(int(k), 0) + v
        for key in z.files:
            if key != "counts":
                P.setdefault(key, []).append(z[key])
    return {k: np.vstack(v) for k, v in P.items()}, counts


def report(P):
    """Plain pair offsets, and how the lines disagree in height on gentle and on steep ground."""
    tot = {"flat": [], "steep": []}
    for key in sorted(P, key=lambda k: tuple(int(t) for t in k.split("_"))):
        s = P[key]
        sol, n, sc = fit_pair(s)
        sl = np.hypot(s[:, 0], s[:, 1])
        fl, st = s[sl < 0.05, 2], s[(sl > 0.2) & (sl < 0.6), 2]
        tot["flat"].append(fl)
        tot["steep"].append(st)
        print(f"  line {key:>6s}: n {n:8,d}  east {sol[0]:+.3f} north {sol[1]:+.3f} up {sol[2]:+.3f} | flat: median {np.median(fl) if len(fl) else np.nan:+.3f}"
              f" | slopes 20-60%: median |dz| {np.median(np.abs(st)) if len(st) else np.nan:.3f}")
    fl, st = np.concatenate(tot["flat"]), np.concatenate(tot["steep"])
    print(f"  ALL PAIRS: flat cells {len(fl):,}: median |dz| {np.median(np.abs(fl)):.3f}, p90 {np.percentile(np.abs(fl), 90):.3f}; "
          f"slopes 20-60% {len(st):,}: median |dz| {np.median(np.abs(st)):.3f}, p90 {np.percentile(np.abs(st), 90):.3f}")


RIDGE_S = 0.05      # m: the horizontal constants are pulled to zero as if each were known to this accuracy from ~1e4 cells


def solve():
    P, counts = load_pairs()
    lines = sorted(counts)
    li = {p: i for i, p in enumerate(lines)}
    nl = len(lines)
    npar = 6 * nl + 1                    # per line: s (e, n, u), m (e, n, u); then b
    print("ground returns per line:", {p: counts[p] for p in lines})
    print("before:")
    report(P)

    def rows(key):
        a, c = (int(t) for t in key.split("_"))
        s = P[key].astype(np.float64)
        gx, gn, dz, ta, tc = s.T
        A = np.zeros((len(s), npar))
        for L, t, sg in ((a, ta, 1.0), (c, tc, -1.0)):
            o = 6 * li[L]
            A[:, o + 0] += sg * -gx
            A[:, o + 1] += sg * -gn
            A[:, o + 2] += sg
            A[:, o + 3] += sg * -gx * t
            A[:, o + 4] += sg * -gn * t
            A[:, o + 5] += sg * t
            A[:, -1] += sg * t * t
        return A, dz
    x = np.zeros(npar)
    wt = np.array([counts[p] for p in lines], float)
    wt /= wt.sum()
    for it in range(4):
        N = np.zeros((npar, npar))
        rhs = np.zeros(npar)
        used = 0
        for key in P:
            A, dz = rows(key)
            r = dz - A @ x
            k = np.ones(len(dz), bool) if it == 0 else np.abs(r - np.median(r)) < 3 * max(1.4826 * np.median(np.abs(r - np.median(r))), 0.01)
            N += A[k].T @ A[k]
            rhs += A[k].T @ dz[k]
            used += int(k.sum())
        for comp in range(3):            # gauge: weighted mean constant = 0
            g = np.zeros(npar)
            g[comp::6][:nl] = wt
            N += 1e9 * np.outer(g, g)
        for i in range(nl):              # weak pull of the horizontal constants to zero
            for comp in (0, 1):
                N[6 * i + comp, 6 * i + comp] += 1e4 * (0.03 / RIDGE_S) ** 2
        x = np.linalg.solve(N + 1e-9 * np.eye(npar), rhs)
    model = {"model": "displacement (east, north, up) = s + m * tan(scan angle), + b * tan^2 in height; subtract to align",
             "lines": {str(p): {"s": [round(float(v), 4) for v in x[6 * li[p]:6 * li[p] + 3]],
                                "m": [round(float(v), 4) for v in x[6 * li[p] + 3:6 * li[p] + 6]]} for p in lines},
             "b": round(float(x[-1]), 4), "samples": used, "ground_returns": {str(p): counts[p] for p in lines}}
    print(f"model ({used:,} samples kept); m is per unit tan(angle): the swath edge is at about 0.23")
    for p in lines:
        s_, m_ = model["lines"][str(p)]["s"], model["lines"][str(p)]["m"]
        print(f"  line {p:3d}: s east {s_[0]:+.3f} north {s_[1]:+.3f} up {s_[2]:+.3f} | m east {m_[0]:+.2f} north {m_[1]:+.2f} up {m_[2]:+.3f}")
    print(f"  b (height, x tan^2): {model['b']:+.3f}  = {model['b'] * 0.23 ** 2:+.3f} m at the swath edge")
    json.dump(model, open(f"{OUT}/model.json", "w"), indent=1)
    # predicted remainder, from the samples alone
    Q = {}
    for key in P:
        A, dz = rows(key)
        q = P[key].copy()
        q[:, 2] = dz - A @ x
        Q[key] = q
    print("after (predicted from the same samples; `check` measures it from the points):")
    report(Q)
    print("->", f"{OUT}/model.json")


def main():
    cmd = sys.argv[1]
    if cmd in ("pairs", "check"):
        tag = sys.argv[2]
        assert (cmd == "check") == bool(R.ALIGN), "check needs $KODIAK_ALIGN (the model file); pairs must run without it"
        os.makedirs(OUT + "/pairs", exist_ok=True)
        with ProcessPoolExecutor(R.JOBS) as ex:
            st = list(ex.map(pairs_one, [(u[0], u[1], u[2], tag) for u in R.units()]))
        print(f"pairs {tag}: {sum(1 for s in st if s[1])} units with overlaps, {sum(s[1] for s in st):,} samples -> {OUT}/pairs")
        if cmd == "check":
            report(load_pairs()[0])
    elif cmd == "solve":
        solve()


if __name__ == "__main__":
    main()
