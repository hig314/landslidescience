#!/opt/anaconda3/bin/python3
"""Re-classify the Kodiak 2009 point cloud (points/kodiak_2009/r0) and score it.

    reclass.py extract                      r0 tiles -> buffered 1 km units, uncompressed LAS
    reclass.py classify TAG [ptd args...]   ground flags per unit for one parameter set
    reclass.py structures TAG               TAG's ground minus roofs, and a building class -> TAG+b
    reclass.py clean TAG+b                  drop new ground standing over the vendor's ground beside it, water-surface
                                            returns, and docks / floats / boats -> TAG+b+c ($KODIAK_CLEAN_SUFFIX)
    reclass.py score TAG [TAG...]           roofs and ground retained, against the vendor's classes
    reclass.py grid TAG                     1 m bare-earth tiles from TAG's ground (TAG ends +b) + mosaic VRT
    reclass.py export TAG                   the point cloud as revision r1: aligned coordinates, TAG's classes, 1 km LAZ tiles

Stages are separate so a parameter set costs only the classifier: the units
are cut once, each TAG writes one byte per point beside them, and the scoring
reads both. Nothing here writes into lidar_src.

The vendor's classes in this delivery are 1 (unclassified), 2 (ground),
7 (noise, 4 points) and 9 (water). There is no building class, so "the
original effort" on structures is only that roofs are not in class 2.
Classes 7 and 9 are never offered to the classifier and keep their class.

Classifier: tools/lidar/kenai_ptd_run.py's (Axelsson progressive TIN
densification, $LIDAR_BUILD/ptd/ptd_ground), whose LAS reader is reused.
"""
import glob, json, os, subprocess, sys, time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from kenai_ptd_run import read_las, PDAL, PTD          # noqa: E402
from points_publish import las_header                  # noqa: E402

SRC = "/Volumes/Nunatak/lidar_src/kodiak_2009/points"
OSM = "/Volumes/Nunatak/lidar_src/kodiak_2009/osm/buildings_osm.json"
W = "/Volumes/Nunatak/lidar_build/kodiak_2009/reclass"
UNIT, BUF = 1000.0, 30.0
JOBS = int(os.environ.get("KODIAK_JOBS", "4"))


def units():
    tiles = [(f, las_header(f)["bounds"]) for f in sorted(glob.glob(SRC + "/*.laz"))]
    x0 = min(b[0] for _, b in tiles) // UNIT * UNIT
    y0 = min(b[1] for _, b in tiles) // UNIT * UNIT
    x1 = max(b[2] for _, b in tiles)
    y1 = max(b[3] for _, b in tiles)
    out = []
    x = x0
    while x < x1:
        y = y0
        while y < y1:
            bx = (x - BUF, y - BUF, x + UNIT + BUF, y + UNIT + BUF)
            fs = [f for f, b in tiles if not (b[2] < bx[0] or b[0] > bx[2] or b[3] < bx[1] or b[1] > bx[3])]
            if fs:
                out.append((f"u_{int(x)}_{int(y)}", x, y, fs))
            y += UNIT
        x += UNIT
    return out


def las_path(uid):
    return f"{W}/las/{uid}.las"


def extract_one(u):
    uid, x, y, fs = u
    out = las_path(uid)
    if os.path.exists(out):
        return uid, "skip"
    b = f"([{x - BUF},{x + UNIT + BUF}],[{y - BUF},{y + UNIT + BUF}])"
    pipe = [{"type": "readers.las", "filename": f} for f in fs]
    pipe += [{"type": "filters.crop", "bounds": b}, {"type": "filters.merge"},
             {"type": "writers.las", "filename": out + ".tmp.las", "compression": "none",
              "minor_version": 2, "dataformat_id": 1, "forward": "scale,offset",
              "a_srs": "EPSG:26905"}]
    r = subprocess.run([PDAL, "pipeline", "--stdin"], input=json.dumps(pipe), text=True, capture_output=True)
    if r.returncode:
        return uid, "failed: " + r.stderr.strip()[-200:]
    if not os.path.exists(out + ".tmp.las"):
        return uid, "empty"
    os.replace(out + ".tmp.las", out)
    return uid, "ok"


ALIGN = os.environ.get("KODIAK_ALIGN")   # align.py's model file: every stage then reads the points with the flight lines aligned
_align = None


def scan_tan(raw):
    """tan(scan angle) per point (the angle is stored in whole degrees, positive to the right of the flight direction)."""
    return np.tan(np.radians(raw[:, 16].copy().view(np.int8).astype(np.float32)))


def displacement(ps, tau, model):
    """(n, 3) east, north, up by which align.py's model says each return is displaced; subtract to align.
    Per line: a constant and a part proportional to tan(scan angle); one curvature term in height for all."""
    d = np.zeros((len(ps), 3), np.float64)
    for line, m in model["lines"].items():
        k = ps == int(line)
        if k.any():
            d[k] = np.asarray(m["s"]) + np.outer(tau[k], m["m"])
    d[:, 2] += model.get("b", 0.0) * tau.astype(np.float64) ** 2
    return d


def fields(uid):
    """xyz, vendor class, return number, number of returns, flight line; all points of the unit + buffer."""
    global _align
    p = las_path(uid)
    xyz, h = read_las(p)
    raw = np.memmap(p, dtype=np.uint8, mode="r", offset=h["offset"], shape=(h["n"] * h["reclen"],)).reshape(h["n"], h["reclen"])
    if ALIGN:
        if _align is None:
            _align = json.load(open(ALIGN))
        xyz = xyz - displacement(raw[:, 18:20].copy().view("<u2")[:, 0], scan_tan(raw), _align)
    cls = raw[:, 15] & 0x1F
    rn = raw[:, 14] & 0x07
    nr = (raw[:, 14] >> 3) & 0x07
    psid = raw[:, 18:20].copy().view("<u2")[:, 0]
    return xyz, np.array(cls), np.array(rn), np.array(nr), psid


def classify_one(job):
    uid, tag, args = job
    out = f"{W}/{tag}/{uid}.npy"
    if os.path.exists(out) or not os.path.exists(las_path(uid)):
        return uid, 0, "skip"
    xyz, cls, rn, nr, _ = fields(uid)
    cand = (cls != 7) & (cls != 9)
    g = np.zeros(len(cls), np.uint8)
    if cand.sum() >= 50:
        # Outlier detection stays ON here (kenai_ptd_run switches it off for speed):
        # without it this cloud's low strays became ground, one 120 m under the surface.
        p = subprocess.run([PTD] + args, input=np.ascontiguousarray(xyz[cand]).tobytes(), capture_output=True)
        if p.returncode:
            return uid, 0, "ptd failed: " + p.stderr.decode()[-160:]
        g[cand] = np.frombuffer(p.stdout, dtype=np.uint8) == 1
    np.save(out, g)
    return uid, int(cand.sum()), "ok"


# ---- structures ------------------------------------------------------------
H_MIN = 2.0        # m above the vendor-ground base for a cell to be a roof candidate
SMOOTH = 0.30      # m, |cell - 5x5 median| of the last-return surface: a plane passes, a canopy does not
AREA_MIN = 25      # m2
STEP = 1.5         # m, drop from a roof's edge to the lowest thing beside it
STEP_FRAC = 0.6    # share of the outline that must have that drop
MULTI_MAX = 0.30   # share of a patch's returns that come from multi-return pulses: roofs median 0.07, canopy 0.48
OFF_GROUND = 1.5   # m above the base for a return in a building cell to leave ground / become class 6


def grid_median(ix, iy, z, n):
    """Median z per cell (n x n, NaN where empty)."""
    o = np.lexsort((z, iy * n + ix))
    k = (iy * n + ix)[o]
    start = np.r_[0, np.flatnonzero(np.diff(k)) + 1]
    cnt = np.diff(np.r_[start, len(k)])
    g = np.full(n * n, np.nan, np.float32)
    g[k[start]] = z[o][start + cnt // 2]
    return g.reshape(n, n)


def fill_nearest(a):
    from scipy import ndimage as ndi
    m = np.isnan(a)
    if not m.any() or m.all():
        return a
    idx = ndi.distance_transform_edt(m, return_distances=False, return_indices=True)
    return a[tuple(idx)]


def structures_one(job):
    """Buildings in one unit, from the points alone.

    Base: the vendor's ground, which almost never includes a roof (0.9 % of roof
    returns), interpolated to 1 m. A roof is a patch of the last-return surface
    that stands over the base, is locally planar, and DROPS at its outline. The
    drop is what separates it from a crest the vendor cut off: that also stands
    over the vendor's ground and is smooth, but it meets its surroundings
    without a step. Heights are compared relative to the base, so a steep
    hillside is not a step. Outline cells on the window's edge do not vote."""
    uid, x0, y0, tag = job
    out = f"{W}/{tag}+b/{uid}.npy"
    if os.path.exists(out) or not os.path.exists(las_path(uid)):
        return uid, 0, 0, "skip"
    from scipy import ndimage as ndi
    from scipy.interpolate import griddata
    xyz, cls, rn, nr, _ = fields(uid)
    g = np.load(f"{W}/{tag}/{uid}.npy").astype(bool)
    final = np.where(g, 2, 1).astype(np.uint8)
    final[cls == 9] = 9
    final[cls == 7] = 7
    ox, oy = x0 - BUF, y0 + UNIT + BUF
    n = int(UNIT + 2 * BUF)
    ix = (xyz[:, 0] - ox).astype(int).clip(0, n - 1)
    iy = (oy - xyz[:, 1]).astype(int).clip(0, n - 1)
    vg = cls == 2
    if vg.sum() < 100:
        np.save(out, final)
        return uid, 0, 0, "ok"
    B = grid_median(ix[vg], iy[vg], xyz[vg, 2].astype(np.float32), n)
    have = ~np.isnan(B)
    yy, xx = np.nonzero(have)
    gy, gx = np.mgrid[0:n, 0:n]
    Bf = griddata((yy, xx), B[have], (gy, gx), method="linear").astype(np.float32)
    Bf = fill_nearest(Bf)
    last = (rn == nr) & (cls != 9) & (cls != 7)
    S = grid_median(ix[last], iy[last], xyz[last, 2].astype(np.float32), n)
    data = ~np.isnan(S)
    Sf = fill_nearest(S)
    h = Sf - Bf
    smooth = np.abs(Sf - ndi.median_filter(Sf, size=5)) < SMOOTH
    cand = data & (h > H_MIN) & smooth
    cand = ndi.binary_opening(ndi.binary_closing(cand, np.ones((3, 3), bool)), np.ones((3, 3), bool))
    lab, k = ndi.label(cand)
    bmask = np.zeros((n, n), bool)
    nb = 0
    if k:
        area = ndi.sum(cand, lab, np.arange(1, k + 1))
        hout = np.where(cand, np.inf, h)
        low_beside = ndi.minimum_filter(hout, size=5)
        edge = cand & ~ndi.binary_erosion(cand, np.ones((3, 3), bool))
        interior = np.zeros((n, n), bool); interior[2:-2, 2:-2] = True
        vote = edge & interior & np.isfinite(low_beside)
        stepped = vote & (h - low_beside > STEP)
        nv = ndi.sum(vote, lab, np.arange(1, k + 1))
        ns = ndi.sum(stepped, lab, np.arange(1, k + 1))
        # Canopy that happens to be level passes every test above; its pulses
        # split, a roof's do not (measured on this survey against OSM footprints).
        notw = (cls != 9) & (cls != 7)
        pl = lab[iy[notw], ix[notw]]
        npts = np.bincount(pl, minlength=k + 1)[1:]
        nmulti = np.bincount(pl, weights=(nr[notw] > 1), minlength=k + 1)[1:]
        ok = ((area >= AREA_MIN) & (nv > 0) & (ns >= STEP_FRAC * np.maximum(nv, 1))
              & (nmulti < MULTI_MAX * np.maximum(npts, 1)))
        bmask = np.r_[False, ok][lab]
        nb = int(ok.sum())
        # the eaves: closing/opening and the smoothness test trim a roof's rim
        bmask = ndi.binary_dilation(bmask, np.ones((3, 3), bool)) & (h > OFF_GROUND)
    up = bmask[iy, ix] & (xyz[:, 2] - Bf[iy, ix] > OFF_GROUND) & (cls != 9) & (cls != 7)
    final[up] = 6
    # Ground the classifier put on a roof the detector above did not find (a
    # house under trees, a shed). Same idea, asked of the ground alone: a patch
    # of new ground standing over the vendor's base that ends in a drop to the
    # ground beside it, or has no ground beside it at all, is not ground. A cut
    # crest meets the ground around it and stays.
    gg = final == 2
    if gg.any():
        Gs = grid_median(ix[gg], iy[gg], xyz[gg, 2].astype(np.float32), n)
        hg = Gs - Bf
        patch = ndi.binary_closing(np.nan_to_num(hg, nan=-1) > OFF_GROUND, np.ones((3, 3), bool)) & ~np.isnan(hg)
        lab2, k2 = ndi.label(patch, np.ones((3, 3)))
        if k2:
            idx = np.arange(1, k2 + 1)
            beside = ndi.minimum_filter(np.where(patch | np.isnan(hg), np.inf, hg), size=5)
            edge = patch & ~ndi.binary_erosion(patch, np.ones((3, 3), bool))
            vote = edge & np.isfinite(beside)
            nv = ndi.sum(vote, lab2, idx)
            ns = ndi.sum(vote & (hg - beside > 1.0), lab2, idx)
            med = ndi.median(np.where(patch, hg, 0), lab2, idx)
            bad = np.where(nv >= 4, ns >= STEP_FRAC * nv, med > 2.5)
            rm = np.r_[False, bad][lab2]
            off = rm[iy, ix] & gg & (xyz[:, 2] - Bf[iy, ix] > OFF_GROUND)
            final[off] = 1
    np.save(out, final)
    np.save(f"{W}/{tag}+b/{uid}.mask.npy", np.packbits(bmask[int(BUF):int(BUF + UNIT), int(BUF):int(BUF + UNIT)]))
    return uid, nb, int(up.sum()), "ok"


# ---- clean: brush beside known ground, and returns off the water ------------
VEG_TOL = 0.4      # m a new ground return may stand over the vendor's ground surface on level ground
VEG_TOL_FLAT = 0.2 # m, the same on gentle ground (steepest slope within 5 m under VEG_FLAT): there, added returns over
                   # the vendor surface outnumber those under it 10 to 1 (brush); on steeper ground it is near 1 to 1
VEG_FLAT = 0.15    # slope (rise over run) under which VEG_TOL_FLAT applies
VEG_NEAR = 5.0     # m: the test applies only this close to a vendor ground return (beyond it the vendor says nothing)
WATER_FRAC = 0.5   # share of the returns in a 15 m window that are water for the place to count as water
WATER_UP = 0.5     # m over the local water level for a return there to be water, not ground
OVER_FAR = 8.0     # m from the nearest vendor ground return for the over-water rules to act
OVER_REACH = 20.0  # m from the nearest water return within which a water level is defined
OVER_LEVEL = 0.3   # m over that level: below it the return is the water surface, above it an object on the water
OVER_UP = 6.0      # m over that level: nothing higher is touched
OVER_OPEN = 25.0   # m from vendor ground beyond which the open-sky test is not asked
OVER_ROUNDS = 4    # passes; each takes its water level from the water found so far
LOW_T = 1.0        # m under the ground around it for an added ground return to be a low stray (class 7)
LOW_RANK = 3       # the ring's 4th-lowest cell is "the ground around it" (0 = the lowest)
LOW_CELLS = 12     # ground cells needed in the 160-cell ring for the test to be asked (under canopy ground is sparse)
LOW_ROUNDS = 3
OVER_WATER = 64    # internal code for an object over water (dock, float, boat); class 1 in a published revision


def water_share(ix, iy, is_w, keep, n):
    """Share of the returns (keep) in a 15 x 15 m window that are water; also the per-cell counts."""
    from scipy import ndimage as ndi
    call = np.zeros((n, n), np.float32); np.add.at(call, (iy[keep], ix[keep]), 1)
    c9 = np.zeros((n, n), np.float32); np.add.at(c9, (iy[is_w], ix[is_w]), 1)
    sa = ndi.uniform_filter(call, 15); s9 = ndi.uniform_filter(c9, 15)
    return np.where(sa > 0, s9 / np.maximum(sa, 1e-9), 0), call, c9


CLEAN_SUFFIX = os.environ.get("KODIAK_CLEAN_SUFFIX", "+c")   # +c = brush and water (39ac4d6); +d adds the over-water rules


def clean_one(job):
    """Two corrections to TAG+b's ground, both read off the vendor's own classes.

    Brush: a return the classifier added that stands over the vendor's ground
    surface by more than the ground could rise in the distance to the nearest
    vendor ground return (VEG_TOL + steepest slope within 5 m x (distance + 1 m)).
    Hig's example, 57.75973 -152.50990: level ground, vendor ground 1 m away,
    new "ground" 1 to 2.4 m up. A crest the vendor cut passes, because the slope
    beside it is steep and its vendor ground is farther off.

    Water: a return the classifier added, among mostly-water returns, no more
    than WATER_UP over the local water level -> class 9."""
    uid, x0, y0, tag = job
    out = f"{W}/{tag}{CLEAN_SUFFIX}/{uid}.npy"
    if os.path.exists(out) or not os.path.exists(f"{W}/{tag}/{uid}.npy"):
        return uid, 0, 0, "skip", 0, 0
    from scipy import ndimage as ndi
    from scipy.interpolate import griddata
    xyz, cls, rn, nr, _ = fields(uid)
    final = np.load(f"{W}/{tag}/{uid}.npy").copy()
    n = int(UNIT + 2 * BUF)
    ox, oy = x0 - BUF, y0 + UNIT + BUF
    ix = (xyz[:, 0] - ox).astype(int).clip(0, n - 1)
    iy = (oy - xyz[:, 1]).astype(int).clip(0, n - 1)
    z = xyz[:, 2].astype(np.float32)
    vg = cls == 2
    new = (final == 2) & ~vg
    nveg = nwat = 0
    if vg.sum() >= 10 and new.any():
        B = grid_median(ix[vg], iy[vg], z[vg], n)
        ok = np.isfinite(B)
        yy, xx = np.nonzero(ok)
        gy, gx = np.mgrid[0:n, 0:n]
        Bf = fill_nearest(griddata((yy, xx), B[ok], (gy, gx), method="linear").astype(np.float32))
        d = ndi.distance_transform_edt(~ok)
        sy, sx = np.gradient(ndi.gaussian_filter(Bf, 1.5))
        smax = ndi.maximum_filter(np.hypot(sx, sy), size=11)
        dh = z - Bf[iy, ix]
        dd = d[iy, ix]
        sm = smax[iy, ix]
        veg = new & (dd <= VEG_NEAR) & (dh > np.where(sm < VEG_FLAT, VEG_TOL_FLAT, VEG_TOL) + sm * (dd + 1.0))
        final[veg] = 1
        nveg = int(veg.sum())
    # Low strays: an added ground return more than LOW_T under nearly all the ground 2 to 6 m away -> noise.
    # The ring leaves out the return's own 3 x 3 m, so a small cluster cannot vouch for itself; taking the
    # ring's LOW_RANK-th lowest cell, not its lowest, means a few strays together still fall. A real slope,
    # gully or cliff foot has lower ground in the ring and passes. Vendor ground is never touched.
    nlow = 0
    ring = np.ones((13, 13), bool)
    ring[5:8, 5:8] = False
    for _ in range(LOW_ROUNDS):
        g = final == 2
        if g.sum() < 100:
            break
        M = grid_median(ix[g], iy[g], z[g], n)
        okm = np.isfinite(M)
        floor = ndi.rank_filter(np.where(okm, M, np.inf).astype(np.float32), rank=LOW_RANK, footprint=ring, mode="constant", cval=np.inf)
        cnt = ndi.convolve(okm.astype(np.float32), ring.astype(np.float32), mode="constant")
        low = g & ~vg & (cnt[iy, ix] >= LOW_CELLS) & (z < floor[iy, ix] - LOW_T)
        if not low.any():
            break
        final[low] = 7
        nlow += int(low.sum())
    w9 = cls == 9
    if w9.any():
        wfrac, _, _ = water_share(ix, iy, w9, cls != 7, n)
        L = grid_median(ix[w9], iy[w9], z[w9], n)
        m = np.isfinite(L).astype(np.float32)
        den = ndi.uniform_filter(m, 15)
        lev = np.where(den > 0, ndi.uniform_filter(np.where(m > 0, L, 0), 15) / np.maximum(den, 1e-9), np.nan)
        wat = (final == 2) & ~vg & (wfrac[iy, ix] > WATER_FRAC) & (z < lev[iy, ix] + WATER_UP)
        final[wat] = 9
        nwat = int(wat.sum())
    # Over water (Hig, 2026-12-22: boats and docks gridded as ground, e.g. 57.77884 -152.41258). The vendor put no
    # ground on docks, floats or boats, and in the open the vendor's ground is dense, so open-sky ground with no
    # vendor ground within OVER_FAR, beside water and within OVER_UP of its level, is the vendor's judgement that it
    # is not ground, and is taken. At or near the level it is water surface the vendor left unclassified (a lake at
    # 537237, 6408058 was half "ground" at +-0.03 m); above it, an object. Under canopy (multi-return share over
    # MULTI_MAX) nothing is touched: there the vendor's ground is missing for another reason.
    # Repeated (OVER_ROUNDS): among packed boats the vendor has few water returns, so the level is first known only at
    # the edge of a marina and the float decks found there carry it inward (57.77682 -152.41282, 57.78653 -152.41110).
    # Beyond OVER_OPEN from any vendor ground the open-sky test is dropped: rigging gives multi-return pulses
    # (57.78027 -152.41081: share 0.3 to 0.4, vendor ground 60 m away).
    nobj = 0
    if w9.any():
        vgc = np.zeros((n, n), bool); vgc[iy[vg], ix[vg]] = True
        dv = ndi.distance_transform_edt(~vgc)[iy, ix]
        keep = cls != 7
        ca = np.zeros((n, n), np.float32); np.add.at(ca, (iy[keep], ix[keep]), 1)
        cm = np.zeros((n, n), np.float32); np.add.at(cm, (iy[keep & (nr > 1)], ix[keep & (nr > 1)]), 1)
        ms = (ndi.uniform_filter(cm, 15) / np.maximum(ndi.uniform_filter(ca, 15), 1e-9))[iy, ix]
        cand = (dv > OVER_FAR) & ((ms < MULTI_MAX) | (dv > OVER_OPEN))
        for _ in range(OVER_ROUNDS):
            wr = w9 | (final == 9)
            L = grid_median(ix[wr], iy[wr], z[wr], n)
            okw = np.isfinite(L)
            dw, idx = ndi.distance_transform_edt(~okw, return_indices=True)
            Ls = ndi.uniform_filter(np.where(okw, L, 0), 15) / np.maximum(ndi.uniform_filter(okw.astype(np.float32), 15), 1e-9)
            hw = z - np.where(dw <= OVER_REACH, Ls[tuple(idx)], np.nan)[iy, ix]
            over = (final == 2) & cand & np.isfinite(hw) & (hw < OVER_UP)
            if not over.any():
                break
            final[over & (hw < OVER_LEVEL)] = 9
            final[over & (hw >= OVER_LEVEL)] = OVER_WATER
            nwat += int((over & (hw < OVER_LEVEL)).sum())
            nobj += int((over & (hw >= OVER_LEVEL)).sum())
    os.makedirs(os.path.dirname(out), exist_ok=True)
    np.save(out, final)
    return uid, nveg, nwat, "ok", nobj, nlow


# ---- gridding --------------------------------------------------------------
REACH = 30.0       # m: a cell farther than this from any ground return is left empty
GAP_NEAR = 3.0     # m from a ground return within which a cell is always gridded
GAP_VOID = 3.0     # m: no return of any class this near = nothing was measured here
GAP_MIN = 100      # m2: smaller water / no-return gaps are spanned
LONG_EDGE = 150.0  # m: a TIN facet with a longer edge is left empty


def grid_one(job):
    """1 m bare earth for one unit: a TIN through the ground returns of the unit
    and its buffer, read at cell centres on a whole-metre lattice shared by every
    unit. Empty where the vendor's water class is all there is, and beyond REACH
    of ground. Under buildings and canopy the TIN spans the gap, as the delivered
    DTM does."""
    uid, x0, y0, tag = job
    out = f"{W}/{tag}/dtm/{uid}.tif"
    if os.path.exists(out) or not os.path.exists(las_path(uid)):
        return uid, "skip"
    import rasterio
    from rasterio.transform import from_origin
    from scipy import ndimage as ndi
    from scipy.interpolate import LinearNDInterpolator
    xyz, cls, rn, nr, _ = fields(uid)
    f = np.load(f"{W}/{tag}/{uid}.npy")
    g = f == 2
    if g.sum() < 10:
        return uid, "empty"
    n = int(UNIT + 2 * BUF)
    ox, oy = x0 - BUF, y0 + UNIT + BUF
    ix = (xyz[:, 0] - ox).astype(int).clip(0, n - 1)
    iy = (oy - xyz[:, 1]).astype(int).clip(0, n - 1)
    has_g = np.zeros((n, n), bool); has_g[iy[g], ix[g]] = True
    wat = np.zeros((n, n), bool); wat[iy[cls == 9], ix[cls == 9]] = True
    wat = ndi.binary_closing(wat, np.ones((5, 5), bool)) & ~ndi.binary_dilation(has_g, np.ones((3, 3), bool))
    wat = ndi.binary_opening(wat, np.ones((3, 3), bool))
    dg = ndi.distance_transform_edt(~has_g)
    far = dg > REACH
    # Water and no-return areas are gaps (Hig, 2026-12-21: the first pass ran facets across water). The rule above
    # only caught cells that hold a water return; smooth water returns nothing at all, and anything under 60 m wide
    # was inside REACH from both banks. The TIN may span only where there are returns that are not water (canopy,
    # buildings): away from ground, a place that is mostly water returns or has no return near it is left empty.
    is_w = (cls == 9) | (f == 9) | (f == OVER_WATER)     # a dock or a boat stands on water: its cells are gaps too
    wfrac, call, _ = water_share(ix, iy, is_w, cls != 7, n)
    gap = (dg > GAP_NEAR) & ((wfrac > WATER_FRAC) | (ndi.distance_transform_edt(call == 0) > GAP_VOID))
    lab, k = ndi.label(gap)
    if k:
        gap &= np.r_[False, ndi.sum(gap, lab, np.arange(1, k + 1)) >= GAP_MIN][lab]
    wat |= gap
    b = int(BUF)
    cx = x0 + np.arange(int(UNIT)) + 0.5
    cy = y0 + UNIT - np.arange(int(UNIT)) - 0.5
    X, Y = np.meshgrid(cx, cy)
    # Coordinates relative to the unit, and exact duplicates in plan reduced to
    # their lowest return, to keep the triangulation well conditioned.
    P = xyz[g] - np.array([x0, y0, 0.0])
    o = np.lexsort((P[:, 2], P[:, 1], P[:, 0]))
    P = P[o]
    P = P[np.r_[True, (np.diff(P[:, 0]) != 0) | (np.diff(P[:, 1]) != 0)]]
    from scipy.spatial import Delaunay
    tri = Delaunay(P[:, :2])
    z = LinearNDInterpolator(tri, P[:, 2])(X - x0, Y - y0).astype(np.float32)
    # A facet with a very long edge is the hull bridging a notch in the survey's
    # outline or open water, not ground: near 530615, 6404407 one ran 85 m under
    # the points 12 m away. Left empty. (150 m still spans the largest roofs.)
    sx = tri.find_simplex(np.column_stack([(X - x0).ravel(), (Y - y0).ravel()]))
    pts = tri.points[tri.simplices]
    elen = np.max([np.hypot(*(pts[:, i] - pts[:, j]).T) for i, j in ((0, 1), (1, 2), (2, 0))], axis=0)
    long_facet = np.where(sx >= 0, elen[sx.clip(0)] > LONG_EDGE, True).reshape(z.shape)
    z[long_facet] = np.nan
    z[(wat | far)[b:b + int(UNIT), b:b + int(UNIT)]] = np.nan
    if not np.isfinite(z).any():
        return uid, "empty"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with rasterio.open(out + ".tmp.tif", "w", driver="GTiff", width=int(UNIT), height=int(UNIT), count=1, dtype="float32",
                       crs="EPSG:6334", transform=from_origin(x0, y0 + UNIT, 1, 1), nodata=-9999,
                       compress="ZSTD", predictor=3, tiled=True) as d:
        d.write(np.where(np.isfinite(z), z, -9999).astype(np.float32), 1)
    os.replace(out + ".tmp.tif", out)
    return uid, "ok"


# ---- scoring ---------------------------------------------------------------
def footprints():
    """OSM building and bridge ways as (kind, id, xy Nx2 in EPSG:26905)."""
    from rasterio.warp import transform as tf
    out = []
    for e in json.load(open(OSM))["elements"]:
        g = e.get("geometry")
        if not g or len(g) < 2:
            continue
        xs, ys = tf("EPSG:4326", "EPSG:26905", [p["lon"] for p in g], [p["lat"] for p in g])
        out.append(("bridge" if "bridge" in e.get("tags", {}) else "building", e["id"], np.column_stack([xs, ys])))
    return out


def score_unit(job):
    """Per building in this unit (centroid inside it): the points inside the
    footprint shrunk by 1 m, the ground just outside it, and how many roof
    returns each classification calls ground. A footprint counts as a building
    standing in 2009 when the first returns inside it stand >= 2.5 m over the
    surrounding ground (the vendor's ground in a 2-8 m ring; OSM is mapped from
    imagery ten years younger)."""
    uid, x0, y0, tags, fps = job
    if not os.path.exists(las_path(uid)):
        return None
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from scipy import ndimage as ndi
    xyz, cls, rn, nr, _ = fields(uid)
    raw = {t: np.load(f"{W}/{t}/{uid}.npy") for t in tags}
    G = {t: (raw[t] == 2) if "+b" in t else raw[t].astype(bool) for t in tags}
    Bd = {t: raw[t] == 6 for t in tags if "+b" in t}
    inu = (xyz[:, 0] >= x0) & (xyz[:, 0] < x0 + UNIT) & (xyz[:, 1] >= y0) & (xyz[:, 1] < y0 + UNIT)
    res = {"uid": uid, "n": int(inu.sum()), "vendor_ground": int(((cls == 2) & inu).sum()),
           "water": int(((cls == 9) & inu).sum()),
           "ground": {t: int((G[t] & inu).sum()) for t in tags},
           "both": {t: int((G[t] & (cls == 2) & inu).sum()) for t in tags}, "b": []}
    mine = [(k, i, xy) for k, i, xy in fps if k == "building"
            and x0 <= xy[:, 0].mean() < x0 + UNIT and y0 <= xy[:, 1].mean() < y0 + UNIT]
    # cells with ground at 1 m, per classification, inside the unit
    c = 1.0
    ix = ((xyz[:, 0] - x0) / c).astype(int); iy = ((xyz[:, 1] - y0) / c).astype(int)
    n1 = int(UNIT / c)
    for name, m in [("vendor", cls == 2)] + [(t, G[t]) for t in tags]:
        occ = np.zeros((n1, n1), bool); s = m & inu; occ[iy[s], ix[s]] = True
        res.setdefault("cells1m", {})[name] = int(occ.sum())
    res["c6"] = {t: int((Bd[t] & inu).sum()) for t in Bd}
    if not mine:
        return res
    r = 0.5
    ox, oy = x0 - BUF, y0 + UNIT + BUF
    n = int((UNIT + 2 * BUF) / r)
    lab = rasterize([({"type": "Polygon", "coordinates": [xy.tolist()]}, j + 1) for j, (_, _, xy) in enumerate(mine)],
                    out_shape=(n, n), transform=from_origin(ox, oy, r, r), fill=0, dtype="int32")
    inner = np.where(ndi.binary_erosion(lab > 0, iterations=2), lab, 0)        # 1 m in from the wall
    px = ((xyz[:, 0] - ox) / r).astype(int).clip(0, n - 1); py = ((oy - xyz[:, 1]) / r).astype(int).clip(0, n - 1)
    pl = inner[py, px]
    # ring ground: vendor ground 2-8 m outside each footprint
    near = ndi.grey_dilation(lab, size=(33, 33)); ring = np.where((lab == 0) & ~ndi.binary_dilation(lab > 0, iterations=4), near, 0)
    rl = ring[py, px]
    vg = cls == 2
    for j, (_, oid, xy) in enumerate(mine):
        inside = pl == j + 1
        rg = vg & (rl == j + 1)
        if inside.sum() < 10 or rg.sum() < 5:
            continue
        base = float(np.median(xyz[rg, 2]))
        first = inside & (rn == 1)
        h = float(np.median(xyz[first, 2]) - base) if first.any() else 0.0
        roof = inside & (xyz[:, 2] - base > 1.5)
        res["b"].append({"id": oid, "pts": int(inside.sum()), "h": round(h, 2), "roof": int(roof.sum()),
                         "x": round(float(xy[:, 0].mean()), 1), "y": round(float(xy[:, 1].mean()), 1),
                         "vendor": int((roof & vg).sum()), **{t: int((roof & G[t]).sum()) for t in tags},
                         "c6": {t: int((roof & Bd[t]).sum()) for t in Bd}})
    return res


R1 = "/Volumes/Nunatak/lidar_build/kodiak_2009/points_r1"   # the published revision r1 (tools/lidar/points.json)


def export_one(job):
    """One 1 km tile of revision r1: the unit's own square (each r0 point lands in exactly one tile, chosen by
    its r0 coordinates), coordinates with the flight lines aligned, classes from TAG. Everything else is r0's,
    except the user-data byte (a constant 32 in r0), which carries the surveyor's class."""
    uid, x0, y0, tag = job
    out = f"{R1}/t_{int(x0)}_{int(y0)}.laz"
    if os.path.exists(out) or not os.path.exists(f"{W}/{tag}/{uid}.npy"):
        return uid, "skip", {}
    p = las_path(uid)
    xyz, h = read_las(p)
    with open(p, "rb") as f:
        head = bytearray(f.read(h["offset"]))
    scale = np.frombuffer(bytes(head[131:155]), "<f8", 3)
    orig = np.frombuffer(bytes(head[155:179]), "<f8", 3)
    raw = np.memmap(p, dtype=np.uint8, mode="r", offset=h["offset"], shape=(h["n"] * h["reclen"],)).reshape(h["n"], h["reclen"])
    ints = raw[:, 0:12].copy().view("<i4").reshape(-1, 3)
    lo = np.rint((np.array([x0, y0]) - orig[:2]) / scale[:2]).astype(np.int64)
    hi = np.rint((np.array([x0 + UNIT, y0 + UNIT]) - orig[:2]) / scale[:2]).astype(np.int64)
    core = (ints[:, 0] >= lo[0]) & (ints[:, 0] < hi[0]) & (ints[:, 1] >= lo[1]) & (ints[:, 1] < hi[1])
    if not core.any():
        return uid, "empty", {}
    final = np.load(f"{W}/{tag}/{uid}.npy")
    model = json.load(open(ALIGN))
    rec = np.array(raw[core])
    vend = rec[:, 15] & 0x1F
    assert set(np.unique(rec[:, 17]).tolist()) <= {32}, "user data is not r0's constant"
    d = displacement(rec[:, 18:20].copy().view("<u2")[:, 0], scan_tan(rec), model)
    rec[:, 0:12] = np.rint((xyz[core] - d - orig) / scale).astype("<i4").view(np.uint8).reshape(-1, 12)
    c = final[core].astype(np.uint8)
    c[c == OVER_WATER] = 1
    rec[:, 15] = (rec[:, 15] & 0xE0) | c
    rec[:, 17] = vend
    head[107:111] = int(len(rec)).to_bytes(4, "little")
    tmp = out + ".tmp.las"
    with open(tmp, "wb") as f:
        f.write(head)
        f.write(rec.tobytes())
    r = subprocess.run([PDAL, "translate", tmp, out + ".tmp.laz", "--writers.las.compression=laszip",
                        "--writers.las.minor_version=2", "--writers.las.dataformat_id=1",
                        "--writers.las.forward=scale,offset", "--writers.las.a_srs=EPSG:26905"], capture_output=True, text=True)
    os.remove(tmp)
    if r.returncode:
        return uid, "failed: " + r.stderr.strip()[-200:], {}
    os.replace(out + ".tmp.laz", out)
    st = {"n": int(len(rec)), "moved_max_m": [float(v) for v in np.abs(d).max(axis=0)],
          "classes": {str(k): int(v) for k, v in zip(*np.unique(c, return_counts=True))},
          "from_to": {f"{a}>{b}": int(((vend == a) & (c == b)).sum()) for a in np.unique(vend) for b in np.unique(c)
                      if ((vend == a) & (c == b)).any()}}
    return uid, "ok", st


def main():
    cmd = sys.argv[1]
    us = units()
    if cmd == "extract":
        os.makedirs(W + "/las", exist_ok=True)
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(extract_one, us))
        bad = [s for s in st if s[1].startswith("failed")]
        print(f"extract: {len(us)} units, {sum(s[1] == 'ok' for s in st)} written, "
              f"{sum(s[1] == 'skip' for s in st)} there, {sum(s[1] == 'empty' for s in st)} empty, {len(bad)} failed, {time.time() - t0:.0f} s")
        for b in bad[:5]:
            print("  ", b)
    elif cmd == "classify":
        tag, args = sys.argv[2], sys.argv[3:]
        os.makedirs(f"{W}/{tag}", exist_ok=True)
        json.dump({"ptd_args": args, "align": ALIGN and json.load(open(ALIGN))}, open(f"{W}/{tag}/params.json", "w"))
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(classify_one, [(u[0], tag, args) for u in us]))
        bad = [s for s in st if s[2] not in ("ok", "skip")]
        print(f"classify {tag} {' '.join(args)}: {sum(s[2] == 'ok' for s in st)} units, {sum(s[1] for s in st):,} candidates, "
              f"{len(bad)} failed, {time.time() - t0:.0f} s")
        for b in bad[:5]:
            print("  ", b)
    elif cmd == "structures":
        tag = sys.argv[2]
        os.makedirs(f"{W}/{tag}+b", exist_ok=True)
        json.dump({"from": tag, "H_MIN": H_MIN, "SMOOTH": SMOOTH, "AREA_MIN": AREA_MIN, "STEP": STEP,
                   "STEP_FRAC": STEP_FRAC, "MULTI_MAX": MULTI_MAX, "OFF_GROUND": OFF_GROUND}, open(f"{W}/{tag}+b/params.json", "w"))
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(structures_one, [(u[0], u[1], u[2], tag) for u in us]))
        print(f"structures {tag}: {sum(s[1] for s in st):,} buildings, {sum(s[2] for s in st):,} returns to class 6, "
              f"{sum(s[3] == 'ok' for s in st)} units, {time.time() - t0:.0f} s")
    elif cmd == "clean":
        tag = sys.argv[2]
        os.makedirs(f"{W}/{tag}{CLEAN_SUFFIX}", exist_ok=True)
        json.dump({"from": tag, "VEG_TOL": VEG_TOL, "VEG_TOL_FLAT": VEG_TOL_FLAT, "VEG_FLAT": VEG_FLAT, "VEG_NEAR": VEG_NEAR, "WATER_FRAC": WATER_FRAC, "WATER_UP": WATER_UP,
                   "OVER_FAR": OVER_FAR, "OVER_REACH": OVER_REACH, "OVER_LEVEL": OVER_LEVEL, "OVER_UP": OVER_UP,
                   "OVER_OPEN": OVER_OPEN, "OVER_ROUNDS": OVER_ROUNDS,
                   "LOW_T": LOW_T, "LOW_RANK": LOW_RANK, "LOW_CELLS": LOW_CELLS, "LOW_ROUNDS": LOW_ROUNDS, "align": ALIGN and json.load(open(ALIGN))},
                  open(f"{W}/{tag}{CLEAN_SUFFIX}/params.json", "w"))
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(clean_one, [(u[0], u[1], u[2], tag) for u in us]))
        print(f"clean {tag} -> {tag}{CLEAN_SUFFIX}: {sum(s[1] for s in st):,} returns off ground as brush, {sum(s[2] for s in st):,} to water, "
              f"{sum(s[4] for s in st):,} objects over water, {sum(s[5] for s in st):,} low strays to noise, {sum(s[3] == 'ok' for s in st)} units, {time.time() - t0:.0f} s")
    elif cmd == "grid":
        tag = sys.argv[2]
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(grid_one, [(u[0], u[1], u[2], tag) for u in us]))
        tifs = sorted(glob.glob(f"{W}/{tag}/dtm/u_*.tif"))
        lst = f"{W}/{tag}/dtm/tiles.txt"
        open(lst, "w").write("\n".join(tifs) + "\n")
        subprocess.run(["/opt/homebrew/bin/gdalbuildvrt", "-q", "-overwrite", "-input_file_list", lst, f"{W}/{tag}/dtm.vrt"], check=True)
        print(f"grid {tag}: {sum(s[1] == 'ok' for s in st)} written, {sum(s[1] == 'skip' for s in st)} there, "
              f"{sum(s[1] == 'empty' for s in st)} empty, {len(tifs)} tiles in {W}/{tag}/dtm.vrt, {time.time() - t0:.0f} s")
    elif cmd == "export":
        tag = sys.argv[2]
        if not ALIGN:
            sys.exit("export needs $KODIAK_ALIGN (the model the classes were made with)")
        os.makedirs(R1, exist_ok=True)
        t0 = time.time()
        with ProcessPoolExecutor(JOBS) as ex:
            st = list(ex.map(export_one, [(u[0], u[1], u[2], tag) for u in us]))
        bad = [s for s in st if s[1].startswith("failed")]
        tot, ft = {}, {}
        for s in st:
            for k, v in s[2].get("classes", {}).items():
                tot[k] = tot.get(k, 0) + v
            for k, v in s[2].get("from_to", {}).items():
                ft[k] = ft.get(k, 0) + v
        summ = {"tag": tag, "tiles": sum(s[1] == "ok" for s in st), "points": sum(s[2].get("n", 0) for s in st), "classes": tot,
                "surveyor_class>new_class": ft,
                "moved_max_m": [max((s[2]["moved_max_m"][i] for s in st if s[2]), default=0) for i in range(3)]}
        if summ["tiles"]:
            json.dump(summ, open(f"{R1}/../points_r1_summary.json", "w"), indent=1)
        print(f"export {tag}: {summ['tiles']} written, {sum(s[1] == 'skip' for s in st)} there, {sum(s[1] == 'empty' for s in st)} empty, "
              f"{len(bad)} failed, {summ['points']:,} points, {time.time() - t0:.0f} s")
        print(json.dumps(summ))
        for b in bad[:5]:
            print("  ", b)
    elif cmd == "score":
        tags = sys.argv[2:]
        fps = footprints()
        with ProcessPoolExecutor(JOBS) as ex:
            rs = [r for r in ex.map(score_unit, [(u[0], u[1], u[2], tags, fps) for u in us]) if r]
        json.dump(rs, open(f"{W}/score_{'_'.join(tags)}.json", "w"))
        n = sum(r["n"] for r in rs); vg = sum(r["vendor_ground"] for r in rs)
        print(f"points {n:,}; vendor ground {vg:,} ({vg / n * 100:.1f}%); water {sum(r['water'] for r in rs):,}")
        b = [x for r in rs for x in r["b"]]
        st = [x for x in b if x["h"] >= 2.5 and x["roof"] >= 20]
        print(f"OSM buildings with points: {len(b)}; standing in 2009 (first returns >= 2.5 m up, >= 20 roof returns): {len(st)}, "
              f"{sum(x['roof'] for x in st):,} roof returns")
        print(f"{'':10s} {'ground pts':>12s} {'% of all':>8s} {'kept of vendor':>14s} {'1 m cells':>11s} | roofs: {'returns as ground':>18s} {'bldgs >=5':>9s} {'>=10%':>6s}")
        for name in ["vendor"] + tags:
            if name == "vendor":
                g, both = vg, vg
            else:
                g = sum(r["ground"][name] for r in rs); both = sum(r["both"][name] for r in rs)
            cells = sum(r["cells1m"][name] for r in rs)
            leak = sum(x[name] for x in st)
            print(f"{name:10s} {g:12,d} {g / n * 100:8.1f} {both / vg * 100:13.1f}% {cells:11,d} | {leak:18,d} "
                  f"{sum(x[name] >= 5 for x in st):9d} {sum(x[name] >= 0.1 * x['roof'] for x in st):6d}")
        for t in tags:
            if "+b" in t:
                c6 = sum(r.get("c6", {}).get(t, 0) for r in rs); on = sum(x["c6"][t] for x in st)
                print(f"{t}: class 6 {c6:,} returns; on the {len(st)} standing OSM buildings {on:,} of {sum(x['roof'] for x in st):,} roof returns "
                      f"({on / sum(x['roof'] for x in st) * 100:.0f}%); buildings found (>= 50% of roof returns): "
                      f"{sum(x['c6'][t] >= 0.5 * x['roof'] for x in st)}, missed (< 10%): {sum(x['c6'][t] < 0.1 * x['roof'] for x in st)}")


if __name__ == "__main__":
    main()
