#!/usr/bin/env python
"""Rough out the pre-failure surface of a large landslide.

    /opt/anaconda3/bin/python tools/terrain/prefailure/reconstruct.py <slug> [...]

Reads data/prefailure/<slug>/{dem.tif,polygons.geojson} (fetch_site.py) and
writes pre.tif, top.tif, the differences, stats.json and figure.png beside them.  The method
and its assumptions are in README.md; in short:

  * The surface is unknown inside the source and deposit polygons and known
    outside.  One thin-plate solve fills the unknown region so that it meets
    the surrounding ground in height AND slope (the edges project the
    surrounding slope inward).
  * Two numbers shape the fill.  A uniform upward load on the source makes it
    bulge above that plate; its size is read from intact slopes nearby (how
    far real ground stands above the same plate laid across the same
    footprint), taking an upper quantile.  A uniform downward load on the
    deposit sags the plate; its size is whatever makes the deposit volume
    equal the source volume times the bulking factor.
  * Rock cannot have been added to the source or removed under the deposit,
    so volumes count only (pre - now) > 0 in the source and < 0 in the
    deposit.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
import scipy.sparse as sp
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from scipy import ndimage as ndi
from scipy.signal import fftconvolve
from scipy.sparse.linalg import splu
from shapely.geometry import shape, mapping
from shapely.ops import unary_union

OUT = Path(__file__).resolve().parents[3] / 'data' / 'prefailure'
SITES = Path(__file__).resolve().parent / 'sites'

# Every setting, with its default.  A site overrides any of them, and adds
# what is known about it, in sites/<slug>.json (see README.md, "Site files").
DEFAULTS = dict(
    quantile=0.8,           # how convex the source was, among comparable intact slopes
    quantiles=[0.5, 0.8, 0.9],   # the spread shown beside it
    bulking=1.0,            # deposit volume / source volume
    # The rim.  Polygons are drawn at or just inside the scarp crest, so the
    # fill is tied to ground a little beyond the line, and to that ground as
    # it is: a blur of the rim biases the volume (README, "The rim").  The
    # source volume is also run at buffer_range_m and both are reported.
    buffer_m=50.0,          # the unknown region grows this far past the polygons
    buffer_range_m=[30.0, 100.0],
    # The source polygon is not precisely known, so it is a prior, not the
    # edge: ground near it that lies below a smooth surface laid over the
    # slope is scar too (loose_scar).  With loose on, buffer_m applies to the
    # deposit only and the source's rim is the scar found, grown loose_buffer_m.
    loose=True,
    loose_reach_frac=0.2,   # how far past the line scar may be found, as a share of
    loose_reach_min_m=100.0,  # the source's size (sqrt area), within these limits
    loose_reach_max_m=300.0,
    loose_tol_m=5.0,        # ground this far below the smooth surface is scar
    loose_length_m=30.0,    # the smooth surface follows trusted ground at about this scale
    loose_buffer_m=30.0,
    # Scenarios.  The source alone says one volume (at `quantile`), the
    # deposit alone another (above a plate tied to the ground around it).
    # Each scenario matches source and deposit at a volume part of the way
    # (pull) from the first to the second, by moving the source's convexity,
    # but never past quantile_extreme (or below 1 - it) of the intact slopes.
    scenario_pulls=[0.0, 0.5, 1.0],
    quantile_extreme=0.95,
    slope_tol=0.25, aspect_tol_deg=45.0, min_samples=5.0,
    restore_radius_m=250.0,  # canyons narrower than twice this are refilled; 0 = off
    restore_core_m=40.0,     # ...but only where the cut somewhere reaches this depth,
    restore_min_m=10.0,      # and then out to where the refill thins to this
    restore_width_frac=0.15,  # ...and never wider than this share of the deposit's width
    # A canyon's walls stand at about the angle of repose, so the canyon ends
    # where ground seen from its floor rises more gently than that; only the
    # canyon is refilled, rim to rim (Hig, 2026-12-26: the closing alone laid
    # fill out past the rim at Bull River).  0 = the closing as it is.
    canyon_wall_deg=30.0,
    canyon_floor_frac=0.6,    # floor: refill at least this share of the deepest nearby
    envelope_radius_m=100.0,  # hummocks narrower than twice this are deposit, not old ground
    envelope_smooth_m=100.0,
    shape_smooth_m=100.0,     # blur on where the deposit is thick
    min_thickness_frac=0.25,  # thinnest parts, as a share of the mean, before the edge taper
    min_thickness_m=1.0,
    taper_m=150.0,            # thickness fades to zero over at least this distance from the
    taper_width_frac=0.2,     # outer edge, or this share of the deposit's width,
    taper_max_m=500.0,        # up to this
    hummock_share=0.5,        # most of the deposit volume that relief above the envelope may hold
    drape_reach=1.0,          # draped lower scar: within this many source-lengths (sqrt area)
    # Seams.  The scar's floor is bare, so the deposit thins to nothing where
    # it meets the source (seam_taper_m), and the pre-failure surface is
    # re-laid as a plate across a band this wide either side of the source's
    # edge and the draped zone's edge (seam_blend_m), where it used to step.
    # 0 turns either off.
    seam_taper_m=100.0,
    seam_blend_m=150.0,
    pin_reach_m=300.0,        # how far a thickness pin pulls the thickness around it
    pins=[],                # known points on the pre-failure surface
    profile=None,           # [[lon, lat], [lon, lat]] for the figure's section
)


class Cfg(dict):
    __getattr__ = dict.__getitem__


def load_cfg(slug, cli):
    c = Cfg(DEFAULTS)
    f = SITES / f'{slug}.json'
    if f.exists():
        site = json.loads(f.read_text())
        unknown = set(site) - set(DEFAULTS) - {'notes'}
        if unknown:
            raise SystemExit(f'{f.name}: unknown keys {sorted(unknown)}')
        c.update({k: v for k, v in site.items() if k != 'notes'})
    c.update({k: v for k, v in cli.items() if v is not None})
    if c.quantile not in c.quantiles:
        c['quantiles'] = sorted(set(c.quantiles) | {c.quantile})
    return c


def restore_top(z, D, radius_cells, min_fill, core_fill, res=10.0, wall_deg=0.0, floor_frac=0.6):
    """The deposit's surface with later canyons refilled: a morphological
    closing by a disk, using deposit cells only so a valley wall beside the
    deposit never counts as a canyon rim.  A plane closes to itself, so an
    even slope is left alone.  The closing also fills every hollow between
    hummocks, which is not erosion, so a fill is kept only where it belongs
    to a patch (deeper than min_fill throughout) that somewhere reaches
    core_fill: a canyon, with its flanks.

    With wall_deg the flanks go too.  The canyon is the ground that, seen
    from its floor, stands at wall_deg or steeper (cones rising from the
    floor cells); beyond the rim the ground falls below the cones.  It is
    refilled by a membrane stretched across it from the ground at its rim,
    so the fill meets the rim at the rim's height and adds nothing beyond."""
    if radius_cells < 1 or not D.any():
        return z.copy()
    win = crop(D, radius_cells + 2)
    zz, dd = z[win], D[win]
    y, x = np.ogrid[-radius_cells:radius_cells + 1, -radius_cells:radius_cells + 1]
    disk = x * x + y * y <= radius_cells * radius_cells
    big = 1e6
    up = ndi.grey_dilation(np.where(dd, zz, -big), footprint=disk, mode='constant', cval=-big)
    clo = ndi.grey_erosion(np.where(dd, up, big), footprint=disk, mode='constant', cval=big)
    fill = np.where(dd, clo - zz, 0.0)
    top = z.copy()
    lab, n = ndi.label(fill >= min_fill)
    if n:
        peak = ndi.maximum(fill, lab, index=np.arange(1, n + 1))
        keep = np.concatenate([[False], peak >= core_fill])[lab]
        if wall_deg > 0 and keep.any():
            fill = canyon_fill(zz, dd, np.where(keep, fill, 0.0), disk, res, wall_deg, floor_frac)
        top[win] = zz + np.where(keep, fill, 0.0)
    return top


def canyon_fill(zz, dd, fill, disk, res, wall_deg, floor_frac):
    """The closing's fill cut back to the canyon itself (restore_top)."""
    big = 1e6
    tan = np.tan(np.radians(wall_deg))
    floor = (fill > 0) & (fill >= floor_frac * ndi.maximum_filter(fill, footprint=disk))
    kr = int(min(np.ceil(fill.max() / tan / res) + 3, 80))
    y, x = np.ogrid[-kr:kr + 1, -kr:kr + 1]
    cone = -tan * res * np.hypot(x, y)            # grey_erosion gives min(input - structure)
    C = ndi.grey_erosion(np.where(floor, zz, big), structure=cone, mode='constant', cval=big)
    M = dd & (C < big / 2) & (zz >= C - 1.0)
    lab, _ = ndi.label(M | floor)
    M = np.isin(lab, np.unique(lab[floor])) & (lab > 0)
    M = ndi.binary_fill_holes(ndi.binary_closing(M, iterations=2))
    M = ndi.binary_dilation(M) & dd               # tie to ground just past the rim
    # Membrane (harmonic) across M: held at the deposit's ground around it,
    # no flux across the deposit's own edge (a valley wall is not a rim).
    h, w = zz.shape
    idx = -np.ones(h * w, int)
    mi = np.flatnonzero(M.ravel())
    idx[mi] = np.arange(mi.size)
    clo = (zz + fill).ravel()
    eps = 1e-6                                    # a canyon with no rim in the deposit: the closing
    diag = np.full(mi.size, eps)
    rhs = eps * clo[mi]
    rows, cols, vals = [], [], []
    r_, c_ = np.divmod(mi, w)
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        rr, cc = r_ + dr, c_ + dc
        ok = (rr >= 0) & (rr < h) & (cc >= 0) & (cc < w)
        nb = np.where(ok, rr * w + cc, 0)
        ok &= dd.ravel()[nb]
        inM = ok & (idx[nb] >= 0)
        held = ok & ~inM
        diag += ok
        rows.append(np.flatnonzero(inM)); cols.append(idx[nb[inM]]); vals.append(-np.ones(inM.sum()))
        rhs = rhs + np.where(held, zz.ravel()[nb], 0.0)
    A = sp.csc_matrix((np.concatenate(vals + [diag]),
                       (np.concatenate(rows + [np.arange(mi.size)]),
                        np.concatenate(cols + [np.arange(mi.size)]))), shape=(mi.size, mi.size))
    u = splu(A).solve(rhs)
    out = np.zeros(h * w)
    out[mi] = np.clip(np.minimum(u, clo[mi]) - zz.ravel()[mi], 0, None)
    return out.reshape(h, w)


def loose_scar(z, S, free, res, a):
    """The scar as the terrain shows it, with the drawn polygon as a prior.

    A smooth (thin-plate) surface is laid over the slope around the source.
    It may not dip below today's ground: rock was not added.  Ground BELOW it
    pulls it down with a weight that is zero inside the polygon and rises to
    full at `reach` beyond the line, where the ground is trusted outright.
    Ground near the polygon left more than loose_tol_m below the surface, and
    joined to the polygon, is scar; it is then freed like the polygon's own
    ground and the fit repeated until nothing more joins.  `free` cells
    (deposit, other landslides, sea) say nothing either way and never join.
    Nor does ground that does not drain into the polygon: a scar's walls
    slope into it, and without this the scar spread over the ridge crest into
    the gullies of the far face (Tana, Puddingstone, 2026-12-06).
    Returns the scar and the reach used."""
    area = S.sum() * res * res
    reach = float(np.clip(a.loose_reach_frac * np.sqrt(area), a.loose_reach_min_m, a.loose_reach_max_m))
    dist = ndi.distance_transform_edt(~S) * res
    U = dist <= reach
    win = crop(U, 4)
    Uw, zw, Sw, fw = U[win], z[win], S[win], (free & ~S)[win]
    t = np.clip(dist[win] / reach, 0, 1)
    prior = t * t * (3 - 2 * t)
    k = (res / a.loose_length_m) ** 4
    L = laplacian(Uw.shape)
    B = (L @ L).tocsr()
    ui = np.flatnonzero(Uw.ravel())
    ki = np.flatnonzero(~Uw.ravel())
    Bu = B[ui]
    Buu = Bu[:, ui].tocsc()
    rhs0 = -(Bu[:, ki] @ zw.ravel()[ki])
    zu, fu = zw.ravel()[ui], fw.ravel()[ui]
    # Steepest descent (8 neighbours), followed until it enters the polygon or stops.
    h, w = zw.shape
    zp = np.pad(zw, 1, mode='edge')
    best, ptr = np.zeros(zw.shape), np.arange(h * w).reshape(h, w)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                drop = (zw - zp[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]) / np.hypot(dr, dc)
                rr, cc = np.clip(np.arange(h) + dr, 0, h - 1), np.clip(np.arange(w) + dc, 0, w - 1)
                nb = rr[:, None] * w + cc[None, :]
                better = drop > best
                best, ptr = np.where(better, drop, best), np.where(better, nb, ptr)
    ptr = np.where(Sw, np.arange(h * w).reshape(h, w), ptr).ravel()
    for _ in range(14):                       # paths up to 2^14 cells
        ptr = ptr[ptr]
    drains = Sw.ravel()[ptr].reshape(h, w)
    E = Sw.copy()
    uu = zu.copy()
    surf = zw.copy()
    for _ in range(5):
        pu = np.where(E, 0.0, prior).ravel()[ui]
        below = None
        for _ in range(15):
            now_below = uu < zu
            if below is not None and (now_below != below).mean() < 1e-3:
                break
            below = now_below
            c = np.where(below, k, k * pu)
            c[fu] = 0.0
            uu = splu((Buu + sp.diags(c)).tocsc()).solve(rhs0 + c * zu)
        surf = zw.copy()
        surf.ravel()[ui] = uu
        cand = Uw & ~fw & ~E & drains & (zw < surf - a.loose_tol_m)
        lab, _ = ndi.label(cand | E)
        grow = cand & np.isin(lab, np.unique(lab[E]))
        if not grow.any():
            break
        E |= grow
    # Single-cell fringes are noise in the test, not scar.
    E = ndi.binary_opening(E, iterations=2) | Sw
    lab, _ = ndi.label(E)
    E = ndi.binary_fill_holes(np.isin(lab, np.unique(lab[Sw]))) & ~fw
    out = np.zeros(z.shape, bool)
    out[win] = E
    return out, reach


def laplacian(shape_):
    """5-point Laplacian on a grid, cell units, as a sparse matrix.  Rows on
    the grid's rim are wrong (missing neighbours) and are never used: the
    unknown region is kept at least two cells inside."""
    h, w = shape_
    n = h * w
    main = -4.0 * np.ones(n)
    ew = np.ones(n - 1)
    ew[np.arange(1, n) % w == 0] = 0.0
    ns = np.ones(n - w)
    return sp.diags([main, ew, ew, ns, ns], [0, 1, -1, w, -w], format='csr')


class Plate:
    """Thin-plate (biharmonic) fill of `unknown` with everything else held."""

    def __init__(self, unknown):
        self.shape = unknown.shape
        self.u = np.flatnonzero(unknown.ravel())
        k = np.flatnonzero(~unknown.ravel())
        L = laplacian(self.shape)
        B = (L @ L).tocsr()
        Bu = B[self.u]
        self.Buk = Bu[:, k].tocsr()
        self.k = k
        self.lu = splu(Bu[:, self.u].tocsc())

    def solve(self, known=None, load=None):
        """Surface with Δ²z = load inside, z = known outside."""
        rhs = np.zeros(self.u.size)
        out = np.zeros(self.shape)
        if known is not None:
            rhs -= self.Buk @ known.ravel()[self.k]
            out[:] = known
        if load is not None:
            rhs += load.ravel()[self.u]
        out.ravel()[self.u] = self.lu.solve(rhs)
        return out


def crop(mask, pad):
    r, c = np.nonzero(mask)
    return (slice(max(r.min() - pad, 0), r.max() + pad + 1),
            slice(max(c.min() - pad, 0), c.max() + pad + 1))


def correlate(field, kernel):
    """Sum of field x kernel with the kernel's array centre laid on each cell."""
    return fftconvolve(field, kernel[::-1, ::-1], mode='same')


def hillshade(z, res, az=315.0, alt=40.0):
    gy, gx = np.gradient(z, res)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(gy, -gx)
    a, e = np.radians(360.0 - az + 90.0), np.radians(alt)
    return np.clip(np.sin(e) * np.cos(slope) + np.cos(e) * np.sin(slope) * np.cos(a - aspect), 0, 1)


def run(slug, a, write=True):
    d = OUT / slug
    with rasterio.open(d / 'dem.tif') as ds:
        z = ds.read(1).astype('float64')
        tf, prof, res = ds.transform, ds.profile, ds.res[0]
    if np.isnan(z).any():
        # Empty cells would poison every sum; fill from the nearest value and
        # keep them out of the sampling.
        idx = ndi.distance_transform_edt(np.isnan(z), return_distances=False, return_indices=True)
        empty = np.isnan(z)
        z = z[tuple(idx)]
    else:
        empty = np.zeros(z.shape, bool)
    cell = res * res
    # Seabed where the DEM is only the sea surface (fetch_site.py stages it).
    sea = np.zeros(z.shape, bool)
    if (d / 'bathy.tif').exists():
        with rasterio.open(d / 'bathy.tif') as ds:
            bt = ds.read(1).astype('float64')
        sea = (np.abs(z) < 2) & (bt < -1)
        z = np.where(sea, np.minimum(z, bt), z)

    fc = json.loads((d / 'polygons.geojson').read_text())
    geoms = {'source': [], 'deposit': [], 'other': []}
    for f in fc['features']:
        geoms[f['properties'].get('role') or 'other'].append(
            shape(transform_geom('EPSG:4326', 'EPSG:3338', f['geometry'])))
    if not geoms['source'] or not geoms['deposit']:
        raise SystemExit(f'{slug}: needs a source and a deposit polygon')
    burn = lambda gs: rasterize([(mapping(g), 1) for g in gs], out_shape=z.shape,
                                transform=tf, fill=0, dtype='uint8').astype(bool)
    S = burn(geoms['source'])
    D = burn(geoms['deposit']) & ~S
    other = burn(geoms['other']) if geoms['other'] else np.zeros(z.shape, bool)

    # The polygon line sits on disturbed ground as often as not (the scarp
    # face, the deposit's front).  Grow the unknown region a little so the
    # heights and slopes it is tied to come from ground beyond the line, and
    # take them from a lightly smoothed surface so one boulder or gully at
    # the edge is not projected across the whole fill.
    grow = max(int(round(a.buffer_m / res)), 0)
    scar, scar_reach = S, 0.0
    if a.loose:
        scar, scar_reach = loose_scar(z, S, D | other | sea | empty, res, a)
        gs = max(int(round(a.loose_buffer_m / res)), 0)
        Sg = ndi.binary_dilation(scar, iterations=gs) if gs else scar
    else:
        Sg = ndi.binary_dilation(S, iterations=grow) if grow else S
    Dg = (ndi.binary_dilation(D, iterations=grow) if grow else D) & ~Sg
    zs = z      # the statistic reads the ground as it is
    # The deposit as it was laid down: later canyons refilled.
    # A canyon is narrow beside the deposit it cuts.  In a deposit that fills
    # a narrow valley a wide disk takes the valley itself for a canyon (Big
    # River B, 2026-12-02), so the disk shrinks with the deposit's width.
    width = 2 * ndi.distance_transform_edt(D).max() * res
    disk_m = min(a.restore_radius_m, a.restore_width_frac * width)
    top = restore_top(z, D, int(round(disk_m / res)), a.restore_min_m, a.restore_core_m,
                      res, a.canyon_wall_deg, a.canyon_floor_frac)
    eroded = float((top - z)[D].sum() * cell)
    filled = (top - z) > 0.5
    refill = dict(disk_radius_m=round(float(disk_m), 1), patches=int(ndi.label(filled)[1]),
                  area_m2=float(filled.sum() * cell), max_m=round(float((top - z).max()), 1))

    # ---- how far intact ground stands above a slope-projecting plate ----
    # For the source footprint laid anywhere, (ground - plate) summed over the
    # footprint equals sum(w x Δ²ground), w being the plate's deflection under
    # unit load: exact for these discrete operators, so one FFT gives the
    # answer for every placement.  `bulge` is that excess as a mean height, m.
    sw = crop(Sg, 3)
    fp = Sg[sw]
    w_iso = Plate(fp).solve(load=fp.astype(float))
    L = laplacian(z.shape)
    bih = (L @ (L @ zs.ravel())).reshape(z.shape)
    n_fp = fp.sum()
    bulge = correlate(bih, w_iso) / n_fp
    # correlate() centres the kernel array; shift so index = footprint as placed.
    r0 = sw[0].start + fp.shape[0] // 2
    c0 = sw[1].start + fp.shape[1] // 2          # the source's own placement
    gy, gx = np.gradient(zs, res)
    mgx = correlate(gx, fp.astype(float)) / n_fp   # mean gradient over the footprint:
    mgy = correlate(gy, fp.astype(float)) / n_fp   # fixed by the rim alone, so the
    mslope = np.hypot(mgx, mgy)                    # failure did not change it
    masp = np.arctan2(mgy, mgx)
    taken = correlate((S | D | other | empty | sea).astype(float), fp.astype(float)) / n_fp
    inside = np.zeros(z.shape, bool)
    hh, ww = fp.shape
    inside[hh // 2 + 3: z.shape[0] - hh // 2 - 3, ww // 2 + 3: z.shape[1] - ww // 2 - 3] = True
    s0, a0 = mslope[r0, c0], masp[r0, c0]
    dasp = np.abs(np.angle(np.exp(1j * (masp - a0))))
    base = inside & (taken < 0.02) & (np.abs(mslope / s0 - 1) < a.slope_tol)
    match = base & (dasp < np.radians(a.aspect_tol_deg))
    n_eff = match.sum() / n_fp
    aspect_used = True
    if n_eff < a.min_samples:                     # too few same-facing slopes
        match, aspect_used = base, False
        n_eff = match.sum() / n_fp
    if match.sum() == 0:
        raise SystemExit(f'{slug}: no comparable intact slope in the window')
    qs = sorted(float(q) for q in a.quantiles)
    bq = np.quantile(bulge[match], qs)

    # ---- the fill ----
    U = Sg | Dg
    win = crop(U, 4)
    Uw, Sw, Dw = U[win], Sg[win], Dg[win]
    zw, topw = z[win], top[win]
    load_per_m = n_fp / w_iso[fp].sum()           # load that lifts the footprint 1 m on average

    # Pins: points where the pre-failure surface is known.  In the source the
    # plate is made to pass through them; under the deposit they set the
    # thickness there and pull the thickness around them (pin_reach_m).
    pinS = np.zeros(Uw.shape, bool)
    pinS_val = np.zeros(Uw.shape)
    pinsD, pins_out = [], []
    for pin in a.pins:
        g = transform_geom('EPSG:4326', 'EPSG:3338', {'type': 'Point',
                           'coordinates': [pin['lon'], pin['lat']]})['coordinates']
        c = int((g[0] - tf.c) / res) - win[1].start
        r = int((tf.f - g[1]) / res) - win[0].start
        if not (0 <= r < Uw.shape[0] and 0 <= c < Uw.shape[1] and Uw[r, c]):
            raise SystemExit(f'{slug}: pin {pin} is outside the source and deposit')
        if 'pre_elevation_m' in pin:
            v = pin['pre_elevation_m']
        elif 'thickness_m' in pin:        # deposit thickness, below its restored top
            v = topw[r, c] - pin['thickness_m']
        elif 'depth_m' in pin:            # rock lost from the source, above today's ground
            v = zw[r, c] + pin['depth_m']
        else:
            raise SystemExit(f'{slug}: pin needs pre_elevation_m, thickness_m or depth_m: {pin}')
        if Sw[r, c]:
            pinS[r, c], pinS_val[r, c] = True, v
        else:
            pinsD.append((r, c, topw[r, c] - v))
        pins_out.append(dict(pin, pre_elevation_m=round(float(v), 1)))

    # Step 1, one plate over source and deposit together, tied to the ground
    # around both.  It is not the answer under the deposit (it leaves holes
    # wherever it stands above the deposit); it says WHERE the old ground lay
    # low, which is where the deposit is taken to be thick.
    plate = Plate(Uw & ~pinS)
    b = plate.solve(known=np.where(pinS, pinS_val, zw))
    wS = plate.solve(load=(Sw & ~pinS).astype(float))
    v0 = (np.clip(b - zw, 0, None)[Sw].sum() * cell, np.clip(topw - b, 0, None)[Dw].sum() * cell)

    # The deposit's surface with its hummocks taken off (they are deposit, so
    # the envelope runs under them), smoothed: the old ground under the
    # deposit is this surface lowered by a thickness that is positive
    # everywhere.  So the pre-failure ground keeps the broad shape of the
    # deposit's surface, as a drape over it would.
    er = max(int(round(a.envelope_radius_m / res)), 1)
    yy, xx = np.ogrid[-er:er + 1, -er:er + 1]
    disk = xx * xx + yy * yy <= er * er
    lowd = ndi.grey_erosion(np.where(Dw, topw, 1e6), footprint=disk, mode='constant', cval=1e6)
    opened = ndi.grey_dilation(np.where(Dw, lowd, -1e6), footprint=disk, mode='constant', cval=-1e6)
    md = Dw.astype(float)

    def blur_in_deposit(f, sigma_m):
        sg = sigma_m / res
        return ndi.gaussian_filter(np.where(Dw, f, 0.0), sg) / np.maximum(ndi.gaussian_filter(md, sg), 1e-3)

    ref = np.where(Dw, np.minimum(blur_in_deposit(opened, a.envelope_smooth_m), topw), topw)
    # Thickness fades to nothing at the deposit's outer edge, not at the source.
    # The fade is wider for a wider deposit and eases in with no kink, or a
    # thick deposit leaves a trench just inside its edge (Tana's snout).
    reach = float(np.clip(a.taper_width_frac * width, a.taper_m, a.taper_max_m))
    taper = np.clip(ndi.distance_transform_edt(Uw) * res / reach, 0, 1)
    taper = taper * taper * (3 - 2 * taper)
    # ...and at the source: the scar's floor is bare ground, so the debris
    # thins to nothing against it (or the failure surface steps down by the
    # deposit's thickness where the two meet).
    seam = np.ones(Uw.shape)
    if a.seam_taper_m > 0:
        ss = lambda t: t * t * (3 - 2 * t)
        seam = ss(np.clip(ndi.distance_transform_edt(~Sw) * res / a.seam_taper_m, 0, 1))
        # The same at the outer edge, for the whole thickness: the taper
        # above fades only the part below the envelope, and relief above it
        # left a small cliff along the deposit's edge.
        seam = seam * ss(np.clip(ndi.distance_transform_edt(Uw) * res / a.seam_taper_m, 0, 1))
    # Just below the source the plate usually stands ABOVE today's ground on
    # ground mapped as deposit: the lower scar, draped in debris.  There the
    # pre-failure surface is the plate, the debris still has its thickness,
    # and the rock lost is everything between the two (plate down to the
    # deposit's base).  Only ground joined to the source and within about one
    # source-length of it is read this way; farther off, a plate above the
    # deposit is just the plate being wrong.
    near = ndi.distance_transform_edt(~Sw) * res <= a.drape_reach * np.sqrt(S.sum() * cell)
    if pinsD:
        pr = np.array([q[0] for q in pinsD]); pc = np.array([q[1] for q in pinsD])
        rr_, cc_ = np.indices(Uw.shape)
        kern = [taper * np.exp(-((rr_ - r) ** 2 + (cc_ - c) ** 2) * res * res / (2 * a.pin_reach_m ** 2))
                for r, c, _ in pinsD]
        kern = [k / k[r, c] for k, (r, c, _) in zip(kern, pinsD)]
        K = np.array([[k[r, c] for k in kern] for r, c, _ in pinsD])

    def build(bm, keep=True):
        raw0 = b + bm * load_per_m * wS
        dig = blur_in_deposit(np.clip(ref - raw0, 0, None), a.shape_smooth_m)
        mean_dig = dig[Dw].mean()
        psi = taper * (dig + a.min_thickness_frac * mean_dig) if mean_dig > 0 else taper.copy()
        psi = np.where(Dw, psi / psi[Dw].mean(), 0.0)      # mean 1: alpha is a mean thickness, m

        def deposit_base(alpha, f=1.0):
            # f < 1 flattens the hummocks' share (see the loop below).
            ref_f = topw - f * (topw - ref)
            t = alpha * psi
            if pinsD:                             # bend the thickness through the pins
                want = np.array([T - (topw[r, c] - ref_f[r, c]) for r, c, T in pinsD])
                for dlt, k in zip(np.linalg.solve(K, want - t[pr, pc]), kern):
                    t = t + dlt * k
            return topw - seam * (topw - np.minimum(ref_f - t, topw - a.min_thickness_m * taper))

        def deposit_volume(alpha, f=1.0):
            return (topw - deposit_base(alpha, f))[Dw].sum() * cell

        # Net loss only: the plate above today's surface, not merely
        # above the deposit's base (that version fed on itself: a deeper
        # base made a bigger zone made a bigger source; Tana, 2026-12-02).
        cand = Dw & near & (raw0 > topw)
        lab, _ = ndi.label(cand | Sw)
        zone = cand & np.isin(lab, np.unique(lab[Sw]))
        # The seams: where source meets deposit, and the draped zone's edge.
        # The pre-failure surface is laid again as a plate across a band
        # around them, tied in height and slope to what lies either side.
        band_plate = None
        if a.seam_blend_m > 0:
            SZ = Sw | zone
            edge = (ndi.binary_dilation(SZ) & Dw & ~zone) | (ndi.binary_dilation(Dw) & Sw)
            if edge.any():
                band = (ndi.distance_transform_edt(~edge) * res <= a.seam_blend_m) & Uw & ~pinS
                band_plate = Plate(band)

        def assemble(alpha, f=1.0):
            base = deposit_base(alpha, f)
            fs = np.where(Sw, zw, base)           # the failure surface: what the rock lay on
            pre = zw.copy()
            pre[Dw] = base[Dw]
            pre[zone] = raw0[zone]
            pre[Sw] = np.maximum(raw0, zw)[Sw]    # never below today's ground in the source
            if band_plate is not None:
                pre = np.where(Uw, np.maximum(band_plate.solve(known=pre), fs), zw)
            lost = np.where(Uw, np.clip(pre - fs, 0, None), 0.0)
            return base, pre, lost, (lost[Sw].sum() * cell, lost[Dw].sum() * cell)

        # The draped zone's loss depends on the deposit's base, and the base
        # on the volume to be placed: a few rounds settle it.
        alpha, over, f = 0.0, False, 1.0
        hummocks = (topw - ref)[Dw].sum() * cell
        for _ in range(8):
            base, pre, lost, (vs_scar, vs_drape) = assemble(alpha, f)
            want_v = a.bulking * (vs_scar + vs_drape)
            # Where the source is small beside the deposit's area, the relief
            # above the envelope would use up the whole volume or more (Big
            # River B).  It may take at most hummock_share of it; the envelope
            # is drawn up toward the surface to make that so.
            f = min(1.0, a.hummock_share * want_v / max(hummocks, 1.0))
            if deposit_volume(0.0, f) >= want_v:
                new, over = 0.0, True
            else:
                lo, hi, over = 0.0, 10.0, False
                while deposit_volume(hi, f) < want_v and hi < 1e4:
                    hi *= 2
                for _ in range(50):
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if deposit_volume(mid, f) < want_v else (lo, mid)
                new = 0.5 * (lo + hi)
            done = abs(new - alpha) < 0.01
            alpha = new
            if done:
                break
        base, pre, lost, (vs_scar, vs_drape) = assemble(alpha, f)
        vs = vs_scar + vs_drape
        vd = deposit_volume(alpha, f)
        raw = raw0
        dz = raw - zw
        thick = (topw - base)[Dw]
        out = dict(
            bulge_m=round(float(bm), 2),
            source_volume_m3=round(float(vs)), deposit_volume_m3=round(float(vd)),
            # ...of which from under the debris-draped ground below the source:
            source_volume_draped_m3=round(float(vs_drape)),
            draped_area_m2=float(zone.sum() * cell),
            # The same, counting only cells inside the drawn source polygon
            # (the figure above includes the grown rim).
            source_volume_in_polygon_m3=round(float(
                np.clip(dz, 0, None)[S[win]].sum() * cell)),
            source_mean_depth_m=round(float(vs / (S.sum() * cell)), 1),
            source_max_depth_m=round(float(dz[Sw].max()), 1),
            deposit_mean_thickness_m=round(float(vd / (D.sum() * cell)), 1),
            deposit_max_thickness_m=round(float(thick.max()), 1),
            deposit_min_thickness_in_polygon_m=round(float((topw - base)[D[win]].min()), 2),
            # True when even the minimum thickness holds more than the source
            # supplied: the source is too small for the deposit's area.
            deposit_over_budget=bool(over),
            # Share of the source where the plate dips below today's ground.
            source_below_now_frac=round(float((dz[Sw] < -1).mean()), 3),
            _pre=pre, _thick=np.where(Dw, topw - base, 0.0),
            # Thickness of the rock that failed; sums to source_volume_m3.
            _lost=lost)
        return out if keep else {k: v for k, v in out.items() if not k.startswith('_')}

    cache = {}

    def built(bm, keep=True):
        key = round(float(bm), 3)
        if key not in cache or (keep and '_pre' not in cache[key]):
            cache[key] = build(bm, keep)
        return cache[key]

    runs = [dict(built(bm), quantile=q) for q, bm in zip(qs, bq)]
    best = min(runs, key=lambda r: abs(r['quantile'] - a.quantile))
    if not write:
        return dict(runs=[{k: v for k, v in r.items() if not k.startswith('_')} for r in runs])
    # ---- scenarios: source and deposit matched at volumes between what the
    # source alone says and what the deposit alone says ----
    vals = bulge[match]
    qx = float(a.quantile_extreme)
    qgrid = sorted({1 - qx, qx, float(a.quantile)} | {q for q in (0.2, 0.35, 0.5, 0.65, 0.8, 0.9)
                                                   if 1 - qx < q < qx})
    gb = np.quantile(vals, qgrid)
    gv = np.maximum.accumulate([built(bm_, keep=False)['source_volume_m3'] for bm_ in gb])
    v_src = float(best['source_volume_m3'])
    v_dep = float(v0[1] / a.bulking)          # the source volume the deposit alone asks for
    v_far = float(np.clip(v_dep, gv[0], gv[-1]))
    scen = []
    for pull in a.scenario_pulls:
        vt = v_src + pull * (v_far - v_src)
        bm_ = np.quantile(vals, a.quantile) if pull == 0 else np.interp(vt, gv, gb)
        r = built(bm_)
        if any(abs(r['source_volume_m3'] - o['source_volume_m3']) < 0.03 * v_src for o in scen):
            continue                           # nothing to tell it from one already made
        scen.append(dict(r, name={0.0: 'source_led', 1.0: 'deposit_led'}.get(
                             float(pull), 'balanced' if pull == 0.5 else f'pull_{pull:g}'),
                         pull=float(pull), quantile=round(float((vals < bm_).mean()), 3),
                         # the deposit asked for more (or less) than any nearby slope shape allows
                         capped=bool(pull > 0 and not gv[0] <= v_dep <= gv[-1])))
    pre_full = z.copy()
    pre_full[win] = best['_pre']
    prof.update(dtype='float32', nodata=np.nan, compress='deflate', predictor=3, tiled=True)
    with rasterio.open(d / 'pre.tif', 'w', **prof) as ds:
        ds.write(pre_full.astype('float32'), 1)
    with rasterio.open(d / 'diff.tif', 'w', **prof) as ds:
        ds.write((pre_full - z).astype('float32'), 1)
    thick_full = np.zeros(z.shape)
    thick_full[win] = best['_thick']
    with rasterio.open(d / 'thickness.tif', 'w', **prof) as ds:   # deposit thickness, > 0
        ds.write(thick_full.astype('float32'), 1)                  # all through the polygon
    with rasterio.open(d / 'top.tif', 'w', **prof) as ds:   # ground just after the failure,
        ds.write(top.astype('float32'), 1)                   # as far as the deposit goes
    # One difference a step: now -> canyons refilled -> before the failure.
    # (diff.tif is the two together.)
    with rasterio.open(d / 'refill.tif', 'w', **prof) as ds:
        ds.write((top - z).astype('float32'), 1)
    with rasterio.open(d / 'failure.tif', 'w', **prof) as ds:
        ds.write((pre_full - top).astype('float32'), 1)

    rec = json.loads((d / 'record.json').read_text()) if (d / 'record.json').exists() else {}
    stats = dict(
        slug=slug, name=rec.get('unique_name'), res_m=res,
        source_area_m2=float(S.sum() * cell), deposit_area_m2=float(D.sum() * cell),
        params={k: a[k] for k in DEFAULTS if k not in ('pins', 'profile')},
        pins=pins_out, sea_cells_in_deposit=int((sea & D).sum()),
        # Everything the refill put back, and the part of it that lies above
        # the pre-failure surface.  Only that part is landslide debris and
        # only that part is in the deposit volume; the rest is the river
        # cutting on down into older ground.
        deposit_eroded_volume_m3=round(eroded), refill=refill,
        eroded_landslide_volume_m3=round(float(
            np.clip(top - np.maximum(pre_full, z), 0, None)[D].sum() * cell)),
        footprint=dict(mean_slope_deg=round(float(np.degrees(np.arctan(s0))), 1),
                       bulge_now_m=round(float(bulge[r0, c0]), 2)),
        sampling=dict(aspect_matched=aspect_used, footprints_worth=round(float(n_eff), 1),
                      cells=int(match.sum()),
                      bulge_quantiles_m={str(q): round(float(v), 2) for q, v in zip(
                          (0.1, 0.25, 0.5, 0.75, 0.9),
                          np.quantile(bulge[match], (0.1, 0.25, 0.5, 0.75, 0.9)))}),
        no_load=dict(source_volume_m3=round(float(v0[0])), deposit_volume_m3=round(float(v0[1]))),
        inventory=dict(volume_preferred=rec.get('volume_preferred'),
                       volume_method=rec.get('volume_method')),
        chosen_quantile=best['quantile'],
        scar=dict(loose=bool(a.loose), reach_m=round(scar_reach, 1),
                  polygon_area_m2=float(S.sum() * cell), found_area_m2=float(scar.sum() * cell),
                  footprint_area_m2=float(Sg.sum() * cell)),
        source_volume_hard_rim_m3=a.get('_hard'),
        deposit_alone_volume_m3=round(v_dep),
        source_volume_at_extremes_m3=[round(float(gv[0])), round(float(gv[-1]))],
        scenarios=[{k: v for k, v in r.items() if not k.startswith('_')} for r in scen],
        runs=[{k: v for k, v in r.items() if not k.startswith('_')} for r in runs])
    (d / 'stats.json').write_text(json.dumps(stats, indent=1))
    figure(d, slug, stats, z, scen, win, S, D, scar, match, bulge, res, tf, geoms, top, a)

    # The results to hand on, under names that say what each one is.  The
    # files above keep their short working names.
    out = d / 'results'
    out.mkdir(exist_ok=True)
    for f in out.iterdir():
        f.unlink()
    for r in scen:
        for name, key in (('prefailure_surface_elevation_m', '_pre'),
                          ('failed_rock_thickness_m', '_lost'),
                          ('deposit_thickness_m', '_thick')):
            arr = z.copy() if key == '_pre' else np.zeros(z.shape)
            arr[win] = r[key]
            with rasterio.open(out / f'{slug}_{r["name"]}_{name}.tif', 'w', **prof) as ds:
                ds.write(arr.astype('float32'), 1)
    # The ground now, as the surfaces above were built on it (empty cells
    # filled, seabed in place of the sea surface): pre-failure minus this is
    # zero outside the scar and deposit.
    with rasterio.open(out / f'{slug}_modern_surface_elevation_m.tif', 'w', **prof) as ds:
        ds.write(z.astype('float32'), 1)
    (out / f'{slug}_scenarios.json').write_text(json.dumps(dict(
        slug=slug, deposit_alone_volume_m3=stats['deposit_alone_volume_m3'],
        scenarios=stats['scenarios']), indent=1))
    for role in ('source', 'deposit'):
        (out / f'{slug}_{role}_polygon.geojson').write_text(json.dumps(dict(
            type='FeatureCollection',
            features=[f for f in fc['features'] if f['properties'].get('role') == role])))
    (out / f'{slug}_figure.png').write_bytes((d / 'figure.png').read_bytes())
    return stats


def figure(d, slug, stats, z, scen, win, S, D, scar, match, bulge, res, tf, geoms, top, a):
    """Row 1: the ground now, the same with later canyons refilled (the ground
    just after the failure), and the refill.  Then one column a scenario: the
    ground before the failure, and under it what the failure changed."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    view = crop(S | D, int(1500 / res))
    ext = [tf.c + view[1].start * res, tf.c + view[1].stop * res,
           tf.f - view[0].stop * res, tf.f - view[0].start * res]
    ext_km = [(v - (ext[0] if i < 2 else ext[2])) / 1000 for i, v in enumerate(ext)]
    asp = (ext_km[3] - ext_km[2]) / (ext_km[1] - ext_km[0])
    mh = min(max(6.0 * asp, 3.5), 8.0)            # height of a map row, inches
    fig = plt.figure(figsize=(20, 3 * mh + 7.5))
    gs = fig.add_gridspec(4, 3, height_ratios=[mh, mh, mh, 5.0])
    ax = np.array([[fig.add_subplot(gs[i, j]) for j in range(3)] for i in range(3)])
    cols = ('#3182bd', '#6a51a3', '#d94801', '#000000')
    label = lambda r: r['name'].replace('_', ' ')

    def outlines(a_, col=('#ffd400', '#00e5ff'), lw=1.1):
        for gs_, c in ((geoms['source'], col[0]), (geoms['deposit'], col[1])):
            for g in gs_:
                for p in getattr(g, 'geoms', [g]):
                    x, y = p.exterior.xy
                    a_.plot((np.array(x) - ext[0]) / 1000, (np.array(y) - ext[2]) / 1000, c, lw=lw)
        if scar is not S:                         # the scar as found from the terrain
            a_.contour(scar[view].astype(float), [0.5], colors=[col[0]], linewidths=lw, linestyles=':',
                       extent=ext_km, origin='upper')
        a_.set_xlim(ext_km[0], ext_km[1]); a_.set_ylim(ext_km[2], ext_km[3])
        a_.set_aspect('equal'); a_.set_xlabel('km')

    def shade(a_, surf, title, lines=True):
        a_.imshow(hillshade(surf[view], res), cmap='gray', extent=ext_km, vmin=0, vmax=1)
        a_.set_title(title, fontsize=11)
        if lines:
            outlines(a_)

    def bar(a_, im, text):                        # beside the map, so every map is one size
        cb = fig.colorbar(im, cax=a_.inset_axes([1.02, 0.1, 0.03, 0.8]))
        cb.set_label(text, fontsize=9)

    # ---- steps 1 and 2 ----
    shade(ax[0, 0], z, '1. The ground now (ArcticDEM)\nsource yellow (dotted: scar as found), deposit cyan')
    shade(ax[0, 1], top, '2. Canyons refilled: the ground just after the failure')
    refill = (top - z)[view]
    shade(ax[0, 2], z, '', lines=False)
    if refill.max() > 0.5:
        im = ax[0, 2].imshow(np.where(refill > 0.5, refill, np.nan), cmap='plasma', vmin=0,
                             vmax=max(float(refill.max()), 1.0), extent=ext_km, alpha=0.8)
        bar(ax[0, 2], im, 'refill, m')
    ax[0, 2].set_title(f'Step 2 minus step 1: the refill, '
                       f'{stats["deposit_eroded_volume_m3"] / 1e6:.1f} Mm³'
                       + ('' if refill.max() > 0.5 else ' (none)'), fontsize=11)
    outlines(ax[0, 2], ('w', 'w'), 0.8)

    # ---- step 3, a column a scenario ----
    fulls = []
    for r in scen:
        f_ = z.copy(); f_[win] = r['_pre']
        fulls.append(f_)
    lim = max(max(float(np.nanpercentile(np.abs((f_ - top)[view][(S | D)[view]]), 99)) for f_ in fulls), 1.0)
    for j in range(3):
        if j >= len(scen):
            ax[1, j].axis('off'); ax[2, j].axis('off')
            continue
        r, f_ = scen[j], fulls[j]
        shade(ax[1, j], f_, f'3. Before the failure: {label(r)}\n'
              f'{r["source_volume_m3"] / 1e6:.0f} Mm³, slope shape at quantile {r["quantile"]:.2f}')
        # Before minus just-after: rock lost where positive (the source, and
        # the draped ground below it); under the deposit, minus its thickness.
        dz = (f_ - top)[view]
        shade(ax[2, j], top, '', lines=False)
        im = ax[2, j].imshow(np.where(np.abs(dz) > 0.5, dz, np.nan), cmap='RdBu_r', vmin=-lim, vmax=lim,
                             extent=ext_km, alpha=0.75)
        bar(ax[2, j], im, 'rock lost (+) / deposit thickness (−), m')
        ax[2, j].set_title(f'Step 3 minus step 2, {label(r)}: rock lost (red), deposit (blue)', fontsize=11)
        outlines(ax[2, j], ('k', 'k'), 0.8)

    bot = gs[3, :].subgridspec(1, 3, width_ratios=[0.8, 1.5, 1.0])
    # ---- where the bulge comes from ----
    h = fig.add_subplot(bot[0])
    vals = bulge[match]
    h.hist(vals, bins=80, color='0.6')
    qx = stats['params']['quantile_extreme']
    for v in np.quantile(vals, [1 - qx, qx]):
        h.axvline(v, color='0.3', lw=1, ls=':')
    for r, c in zip(scen, cols):
        h.axvline(r['bulge_m'], color=c, lw=1.5, label=f'{label(r)}: {r["bulge_m"]:.0f} m')
    h.axvline(stats['footprint']['bulge_now_m'], color='r', lw=1.5,
              label=f'the scar now: {stats["footprint"]["bulge_now_m"]:.0f} m')
    h.set_xlabel('mean height of ground above the slope-projecting plate, m')
    h.set_title(f'Source footprint laid on comparable intact slopes\n'
                f'(about {stats["sampling"]["footprints_worth"]:.0f} footprints\' worth'
                f'{", same-facing" if stats["sampling"]["aspect_matched"] else ", any aspect"}; '
                f'dotted: quantiles {1 - qx:.2f}, {qx:.2f})', fontsize=10)
    h.legend(fontsize=8)

    # ---- section: through the source's centroid, straight down the slope.
    # The direction is the mean downhill vector of the whole source (the mean
    # gradient over it, which its rim fixes, so the failure did not turn it).
    # The line runs from where it enters the scar or deposit to where it
    # last leaves them, and a tenth as far again at each end.
    sc = unary_union(geoms['source']).centroid
    ox, oy = sc.x, sc.y
    cells = lambda px_, py_: (((px_ - tf.c) / res).astype(int), ((tf.f - py_) / res).astype(int))
    inside = lambda rr_, cc_: (rr_ >= 0) & (rr_ < z.shape[0]) & (cc_ >= 0) & (cc_ < z.shape[1])
    if a.profile:
        (ox, oy), far = [transform_geom('EPSG:4326', 'EPSG:3338', {'type': 'Point',
                         'coordinates': q})['coordinates'] for q in a.profile]
        v = np.array([far[0] - ox, far[1] - oy]); ln = np.hypot(*v); v /= ln
        t = np.arange(0.0, ln, res)
    else:
        gy, gx = np.gradient(z, res)              # rows run south, so north is -gy
        v = np.array([-gx[S].mean(), gy[S].mean()]); v /= np.hypot(*v)
        t = np.arange(-z.shape[0] - z.shape[1], z.shape[0] + z.shape[1]) * res
        cc, rr = cells(ox + t * v[0], oy + t * v[1])
        ok = inside(rr, cc)
        hit = np.zeros(t.size, bool)
        hit[ok] = (S | D | scar)[rr[ok], cc[ok]]
        t0, t1 = t[hit].min(), t[hit].max()
        t = np.arange(t0 - 0.1 * (t1 - t0), t1 + 0.1 * (t1 - t0), res)
    px, py = ox + t * v[0], oy + t * v[1]
    cc, rr = cells(px, py)
    ok = inside(rr, cc)
    t, rr, cc = t[ok], rr[ok], cc[ok]
    for a_ in ax[0, :2]:
        a_.plot((px[ok][[0, -1]] - ext[0]) / 1000, (py[ok][[0, -1]] - ext[2]) / 1000, 'w--', lw=0.8)
    p = fig.add_subplot(bot[1])
    for r, f_, c in zip(scen, fulls, cols):
        p.plot(t / 1000, f_[rr, cc], color=c, lw=1.2, label=f'3. before, {label(r)}')
    p.plot(t / 1000, top[rr, cc], color='#31a354', lw=1.2, label='2. canyons refilled')
    p.plot(t / 1000, z[rr, cc], 'k', lw=1.4, label='1. now')
    p.fill_between(t / 1000, z[rr, cc].min() - 20, z[rr, cc].min() - 5, where=S[rr, cc], color='#ffd400')
    p.fill_between(t / 1000, z[rr, cc].min() - 20, z[rr, cc].min() - 5, where=D[rr, cc], color='#00bcd4')
    p.set_xlabel('km along the dashed line, from the source centroid'); p.set_ylabel('m'); p.legend(fontsize=8)
    p.set_title('Section along the dashed line' + ('' if a.profile else
                ': through the source centroid, down its mean slope'), fontsize=11)

    tx = fig.add_subplot(bot[2]); tx.axis('off')
    sr, rf = stats['scar'], stats['refill']
    lines = [stats.get('name') or slug, '',
             f'source polygon {sr["polygon_area_m2"] / 1e6:.2f} km², scar as found '
             f'{sr["found_area_m2"] / 1e6:.2f} km²',
             f'  (looked {sr["reach_m"]:.0f} m past the line)' if sr['loose'] else '  (polygon as drawn)',
             f'deposit {stats["deposit_area_m2"] / 1e6:.2f} km²   bulking {stats["params"]["bulking"]:g}', '',
             'source and deposit matched, Mm³:',
             'scenario     quantile  volume  source m  deposit m',
             '                               mean/max  mean/max']
    for r in scen:
        lines.append(f'{label(r):<12} {r["quantile"]:>7.2f} {r["source_volume_m3"] / 1e6:>7.0f}  '
                     f'{r["source_mean_depth_m"]:>4.0f}/{r["source_max_depth_m"]:<4.0f} '
                     f'{r["deposit_mean_thickness_m"]:>4.0f}/{r["deposit_max_thickness_m"]:<4.0f}'
                     + (' *' if r['capped'] else '') + (' OVER' if r['deposit_over_budget'] else ''))
    ex = stats['source_volume_at_extremes_m3']
    lines += ['',
              f'the deposit alone asks for {stats["deposit_alone_volume_m3"] / 1e6:.0f} Mm³;',
              f'nearby slope shapes allow {ex[0] / 1e6:.0f} to {ex[1] / 1e6:.0f}'
              + ('  (* held at the limit)' if any(r['capped'] for r in scen) else ''),
              f'of the source-led volume, under draped ground',
              f'  below the scar: {scen[0]["source_volume_draped_m3"] / 1e6:.0f} Mm³']
    if stats.get('source_volume_hard_rim_m3'):
        lines.append(f'polygon as a hard rim (+{stats["params"]["buffer_m"]:g} m): '
                     f'{stats["source_volume_hard_rim_m3"] / 1e6:.0f} Mm³')
    lines += [f'refill: {stats["deposit_eroded_volume_m3"] / 1e6:.1f} Mm³ in {rf["patches"]} patches, '
              f'deepest {rf["max_m"]:.0f} m'
              + (f'   pins: {len(stats["pins"])}' if stats['pins'] else ''),
              ]
    if stats['sea_cells_in_deposit']:
        lines.append('seabed from NOAA relief model')
    iv = stats['inventory'].get('volume_preferred')
    if iv:
        lines.append(f'inventory: {float(iv) / 1e6:.0f} Mm³')
    tx.text(0, 1, '\n'.join(lines), va='top', family='monospace', fontsize=9)
    fig.tight_layout()
    fig.savefig(d / 'figure.png', dpi=100)
    plt.close(fig)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Settings come from DEFAULTS, then '
                                 'sites/<slug>.json, then these flags.')
    ap.add_argument('slugs', nargs='+')
    ap.add_argument('--quantile', type=float)
    ap.add_argument('--bulking', type=float)
    ap.add_argument('--restore-radius-m', type=float)
    cli = vars(ap.parse_args())
    for s in cli.pop('slugs'):
        cfg = load_cfg(s, cli)
        if cfg.loose:       # for comparison: the polygon as drawn, grown buffer_m, as a hard rim
            alt = Cfg(cfg); alt['loose'] = False
            rr = run(s, alt, write=False)['runs']
            cfg['_hard'] = min(rr, key=lambda r: abs(r['quantile'] - cfg.quantile))['source_volume_m3']
        st = run(s, cfg)
        print(json.dumps({k: st[k] for k in ('slug', 'footprint', 'sampling', 'scar', 'no_load',
                                             'deposit_eroded_volume_m3', 'scenarios')}, indent=1))
