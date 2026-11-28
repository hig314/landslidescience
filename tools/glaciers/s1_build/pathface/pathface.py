"""pathface.py STEP [months...]   (exploratory, 2026-11-27; crop from pf_crop.py)

The face as a wall-to-wall least-cost path through a learned ice map.
  train : ice map P for every month -> pf_P.npy   (labels: the reviewed faces, by side; far zones every month)
  path  : paths for all months -> pf_paths.json, sheets review/_pf_*.jpg for the months named
"""
import sys, os, json, time, numpy as np
sys.path.insert(0, '/Users/Hig/Claude_projects/landslidescience-glaciers/tools/glaciers/s1_build')
import facekit as fk
Q = os.path.dirname(os.path.abspath(__file__))
NAME = os.environ.get('PFNAME', 'columbia_big')
W = Q if NAME == 'columbia_big' else os.path.join(Q, 'pf_' + NAME)       # working files of one build
REJ = {91423, 91424, 91425, 91426, 91428, 91429, 91430, 91431, 91440, 91488, 91491, 91427, 91432, 91436, 91494}
FINE = [0, 1, 2, 3, 4, 8, 9, 10]          # support <= 60 m: the coarse ones blur across the face
LEGS = {'2022-01', '2022-11', '2022-12', '2024-01', '2024-02', '2024-03'} if os.environ.get('PFNAME', 'columbia_big') == 'columbia_big' else set()       # trusted near the flow line only
SKIP = {'2023-05'}                                                             # Hig 2026-11-27: wrong


def rule(month=None):
    """The rule set for one month of this glacier (pathface_rules.json): default < season < glacier < glacier's season."""
    J = json.load(open(os.path.join(Q, 'pathface_rules.json')))
    r = dict(J['default'])
    g = J.get('glaciers', {}).get(NAME, {})
    mo = int(month[5:7]) if month else None
    for name, s_ in J.get('seasons', {}).items():
        if mo in s_.get('months', []):
            r.update({k: v for k, v in s_.items() if k != 'months'}); r['season'] = name
    r.update({k: v for k, v in g.items() if k != 'seasons'})
    if r.get('season'):
        r.update(g.get('seasons', {}).get(r['season'], {}))
    return r


def load():
    z = np.load(os.path.join(W, 'pf_crop.npz'))
    D = {k: z[k] for k in ('vv', 'vh', 'channel', 'line', 'box', 'T', 'cor')}
    D['months'] = [str(m) for m in z['months']]
    T, (X0, Y0) = D['T'], D['box'][:2]
    F = {}
    if NAME == 'columbia_big':
        for id_, ext, meth, sc, g in json.load(open(os.path.join(W, 'pf_colfaces.json'))):
            mo = ext.split(':')[1]
            if id_ in REJ or mo in SKIP:
                continue
            c = g['coordinates'] if g['type'] == 'LineString' else max(g['coordinates'], key=len)
            F[mo] = np.array([((x - T[2]) / T[0] - X0, (y - T[5]) / T[4] - Y0) for x, y in c])
    else:
        # no reviewed faces: the build's own surest faces (score >= 0.9) start it off
        fc = json.load(open(os.path.join(fk.OUT, NAME, 'faces', 'faces.geojson')))
        for f in fc['features']:
            if f['properties']['score'] >= 0.9 and f['properties']['month'] not in rule().get('bad_seeds', []):
                F[f['properties']['month']] = np.array([fk.to_px(T, *c) for c in f['geometry']['coordinates']]) - [X0, Y0]
    D['reviewed'] = set(F)
    ap = os.path.join(W, 'pf_auto.json')
    if os.path.exists(ap):
        for m, c in json.load(open(ap)).items():
            F.setdefault(m, np.array(c))
    D['faces'] = F
    return D


def along_field(D):
    """(A, dist): each pixel's distance up the flow line at its nearest point, and how far off the line it is."""
    from scipy.spatial import cKDTree
    from shapely.geometry import LineString
    L = LineString(D['line'])
    ds = np.arange(0, L.length, 1.0)
    P = np.array([L.interpolate(d).coords[0] for d in ds])
    h, w = D['channel'].shape
    yy, xx = np.mgrid[0:h, 0:w]
    dist, idx = cKDTree(P).query(np.c_[xx.ravel(), yy.ravel()])
    # which side of the line: cross product with the line's direction there
    t = P[np.minimum(idx + 1, len(P) - 1)] - P[np.maximum(idx - 1, 0)]
    side = np.sign(t[:, 0] * (yy.ravel() - P[idx, 1]) - t[:, 1] * (xx.ravel() - P[idx, 0]))
    return ds[idx].reshape(h, w).astype(np.float32), dist.reshape(h, w).astype(np.float32), side.reshape(h, w).astype(np.int8)


def side_labels(D, face, A, dist, legs, reach=400):
    """(ice, water, d) from one reviewed face: the channel within `reach` px of the face, cut by it; d = px from the face."""
    from scipy.ndimage import distance_transform_edt, binary_dilation
    from skimage.draw import line as dline
    from skimage.measure import label
    h, w = D['channel'].shape
    on = np.zeros((h, w), bool)
    p = np.round(face).astype(int)
    for (x0, y0), (x1, y1) in zip(p[:-1], p[1:]):
        rr, cc = dline(y0, x0, y1, x1)
        ok = (rr >= 0) & (rr < h) & (cc >= 0) & (cc < w)
        on[rr[ok], cc[ok]] = True
    d, ix = distance_transform_edt(~on, return_indices=True)
    ends = np.zeros((h, w), bool)
    for x, y in (p[0], p[-1]):
        ends[max(0, y - 6):y + 7, max(0, x - 6):x + 7] = True
    zone = D['channel'] & (d <= reach) & (d > 4) & ~ends[ix[0], ix[1]]
    if legs:
        zone &= dist <= 150
    lab = label(zone & ~binary_dilation(on, iterations=2), connectivity=1)
    a0 = np.median(A[on & (dist < 30)]) if (on & (dist < 30)).any() else np.median(A[on])
    near = dist < 25
    up = set(np.unique(lab[near & (A > a0 + 15) & (A < a0 + 150)])) - {0}
    dn = set(np.unique(lab[near & (A < a0 - 15) & (A > a0 - 150)])) - {0}
    if not up or not dn or up & dn:
        return None
    return np.isin(lab, list(up - dn)), np.isin(lab, list(dn - up)), d


def static_feats(D):
    """Per pixel, over all months: median and spread of VV and VH, and the mean of the monthly texture features."""
    vv = np.nan_to_num(D['vv'], nan=-25.0, neginf=-25.0); vh = np.nan_to_num(D['vh'], nan=-32.0, neginf=-32.0)
    f = [np.median(vv, 0), np.median(vh, 0), vv.std(0), vh.std(0)]
    T = np.mean([fk.tex_features(D['vv'][k], D['vh'][k]) for k in range(0, len(D['months']), 6)], 0)
    return np.concatenate([np.stack(f, -1), T], -1).astype(np.float32)


def land_map(D, dist):
    """Static P(land): rock (outside the channel) against the channel near the flow line."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    fp = os.path.join(W, 'pf_land.npy')
    if os.path.exists(fp):
        return np.load(fp)
    F = static_feats(D)
    rng = np.random.default_rng(1)
    X, Y = [], []
    from skimage.filters import threshold_otsu
    Bm = (np.nan_to_num(D['vv'], nan=-25.0, neginf=-25.0) + np.nan_to_num(D['vh'], nan=-32.0, neginf=-32.0)) / 2
    dark = np.mean([Bm[k] < threshold_otsu(Bm[k][D['channel']]) for k in range(len(Bm))], 0) > 0.5
    for M, y in ((~D['channel'], 1), (D['channel'] & ((dist < 150) | dark), 0)):
        i, j = np.nonzero(M); p = rng.choice(len(i), min(40000, len(i)), replace=False)
        X.append(F[i[p], j[p]]); Y.append(np.full(len(p), y))
    X, Y = np.concatenate(X), np.concatenate(Y)
    n = len(Y) // 2
    mdl = HistGradientBoostingClassifier(max_iter=150, max_depth=4).fit(X, Y)
    L = mdl.predict_proba(F.reshape(-1, F.shape[-1]))[:, 1].reshape(F.shape[:2]).astype(np.float32)
    L[~D['channel']] = 1.0
    np.save(fp, L)
    return L


def train(D):
    from sklearn.ensemble import HistGradientBoostingClassifier
    A, dist, side = along_field(D)
    RG = rule()
    L = land_map(D, dist)
    print('land: %.0f%% of the crop (channel was %.0f%% not land)' % (100 * (L > 0.5).mean(), 100 * D['channel'].mean()), flush=True)
    ms = D['months']; F = D['faces']
    rng = np.random.default_rng(0)
    h, w = A.shape
    al = {m: np.array([A[min(h - 1, max(0, int(round(y)))), min(w - 1, max(0, int(round(x))))] for x, y in f]) for m, f in F.items()}
    lo = min(np.percentile(a, 5) for a in al.values()); hi = max(np.percentile(a, 95) for a in al.values())
    ok = D['channel'] & (L < 0.5)
    far_ice = ok & (dist < 250) & (A > hi + 150)
    far_wat = ok & (dist < 250) & (A < lo - 60)
    print('far zones: ice %d px, water %d px; faces along %.0f..%.0f' % (far_ice.sum(), far_wat.sum(), lo, hi), flush=True)
    SL = {}
    for m in F:
        f = F[m]
        if m in LEGS:
            a = al[m]; near = np.array([dist[min(h - 1, max(0, int(round(y)))), min(w - 1, max(0, int(round(x))))] for x, y in f])
            a0 = a[np.argmin(near)]
            keep = np.nonzero(a <= a0 + 60)[0]
            f = f[keep.min():keep.max() + 1]
        r = side_labels(D, f, A, dist, False)
        if r is None:
            print('  %s: face does not cut the zone' % m, flush=True)
        else:
            SL[ms.index(m)] = r
    rk = sorted(SL)
    Xs, Ys, Gs = [], [], []
    cidx = np.full(D['channel'].shape, -1); cidx[D['channel']] = np.arange(D['channel'].sum())
    LAB, EXC = {}, {}
    for k, m in enumerate(ms):
        fp = os.path.join(W, 'pf_feat', '%s.npy' % m)
        if not os.path.exists(fp):
            np.save(fp, fk.tex_features(D['vv'][k], D['vh'][k])[D['channel']].astype(np.float16))
        Fc = np.load(fp)
        prev = [j for j in rk if j <= k]; nxt = [j for j in rk if j >= k]
        if k in SL:
            ice, wat = SL[k][0] & (SL[k][2] <= 150), SL[k][1] & (SL[k][2] <= 150)
        else:
            # between two reviewed faces: ice where both have ice, water where both have water, 300 m clear of each
            ice = far_ice.copy(); wat = far_wat.copy()
            if nxt:
                u = SL[nxt[0]][0] & (SL[nxt[0]][2] > RG['label_margin_px'])
                ice |= (u & SL[prev[-1]][0]) if prev else u
            if prev:
                v = SL[prev[-1]][1] & (SL[prev[-1]][2] > RG['label_margin_px'])
                wat |= (v & SL[nxt[0]][1]) if nxt else v
        ice &= ok; wat &= ok
        LAB[m] = (ice, wat)
        # where the face cannot be: ground labelled ice or water (a month with its own face: only beyond 400 m of it)
        EXC[m] = ((ice | wat) & (SL[k][2] > 40)) | far_ice | far_wat if k in SL else (ice | wat)
        for M, y, n in ((ice, 1, 2500), (wat, 0, 2500), (far_ice, 1, 300), (far_wat, 0, 300)):
            i, j = np.nonzero(M)
            if len(i) == 0:
                continue
            p = rng.choice(len(i), min(n, len(i)), replace=False)
            Xs.append(Fc[cidx[i[p], j[p]]].astype(np.float32)); Ys.append(np.full(len(p), y)); Gs.append(np.full(len(p), k))
    np.savez_compressed(os.path.join(W, 'pf_excl.npz'), **EXC)
    old = dict(np.load(os.path.join(W, 'pf_labels.npz'))) if os.path.exists(os.path.join(W, 'pf_labels.npz')) and os.path.exists(os.path.join(W, 'pf_P.npy')) else {}
    np.savez_compressed(os.path.join(W, 'pf_labels.npz'), **{m: (a.astype(np.int8) - b.astype(np.int8)) for m, (a, b) in LAB.items()})
    X, Y, G = np.concatenate(Xs), np.concatenate(Ys), np.concatenate(Gs)
    print('samples %d (%.0f%% ice) from %d months' % (len(Y), 100 * Y.mean(), len(ms)), flush=True)
    P = np.load(os.path.join(W, 'pf_P.npy')) if old else np.zeros(D['vv'].shape, np.float16)
    sel = ok[D['channel']]
    # one model per month from that month's own labels ("ice this month looks like the trunk this month,
    # water like the fjord seaward of the last reviewed face"); the all-months model where a month lacks either
    allm = None
    for k, m in enumerate(ms):
        ice, wat = LAB[m]
        if m in old and np.array_equal(old[m], ice.astype(np.int8) - wat.astype(np.int8)):
            continue
        Fc = np.load(os.path.join(W, 'pf_feat', '%s.npy' % m))
        if ice.sum() >= RG['own_min_px'] and wat.sum() >= RG['own_min_px']:
            Xm, Ym = [], []
            for M, y in ((ice, 1), (wat, 0)):
                i, j = np.nonzero(M); p = rng.choice(len(i), min(6000, len(i)), replace=False)
                Xm.append(Fc[cidx[i[p], j[p]]][:, FINE].astype(np.float32)); Ym.append(np.full(len(p), y))
            mdl = HistGradientBoostingClassifier(max_iter=60, max_depth=3, learning_rate=0.1).fit(np.concatenate(Xm), np.concatenate(Ym))
            how = 'own'
        else:
            if allm is None:
                allm = HistGradientBoostingClassifier(max_iter=120, max_depth=5, learning_rate=0.1).fit(X, Y)
            mdl, how = allm, 'all-months'
        P[k][ok] = mdl.predict_proba(Fc[sel][:, FINE].astype(np.float32) if how == 'own' else Fc[sel].astype(np.float32))[:, 1]
        print('  %s %s model (ice %d, water %d px labelled)' % (m, how, ice.sum(), wat.sum()), flush=True)
    np.save(os.path.join(W, 'pf_P.npy'), P)


def fill_out(P, channel):
    """P carried out of the channel from its nearest channel pixel, so the wall is not an edge."""
    from scipy.ndimage import distance_transform_edt
    i = distance_transform_edt(~channel, return_distances=False, return_indices=True)
    return P[i[0], i[1]]


def walls(D, side):
    """(open ground, left wall, right wall): land is the static land map, opened so a thin strip (the seam
    between two radar scenes) is no wall, less islands under 4000 px."""
    from scipy.ndimage import binary_dilation, binary_opening
    from skimage.morphology import remove_small_holes, disk
    land = binary_opening(np.load(os.path.join(W, 'pf_land.npy')) > 0.5, disk(9))
    ch = remove_small_holes(~land, 4000)
    edge = binary_dilation(ch) & ~ch
    return ch, edge & (side > 0), edge & (side < 0)


def face_path(Pk, ch, wl, wr, ux, uy, es=0.07, excl=None, known=None):
    """Least-cost path from one wall to the other along the ice edge of Pk. Returns (coords xy, evidence along it)."""
    from scipy.ndimage import gaussian_filter
    from skimage.graph import MCP_Geometric
    G = gaussian_filter(fill_out(Pk.astype(np.float32), ch if known is None else known), 2.0)
    gy, gx = np.gradient(G)
    mag = np.hypot(gx, gy)
    cos = (gx * ux + gy * uy) / np.maximum(mag, 1e-6)
    E = mag * np.clip(0.5 + cos, 0, 1)
    cost = 1.0 - 0.96 * np.clip(E / es, 0, 1)
    cost[~(ch | wl | wr)] = -1                 # impassable
    if excl is not None:
        cost[excl & ch] = -1
    m = MCP_Geometric(cost)
    starts = list(zip(*np.nonzero(wl)))
    cum, _ = m.find_costs(starts)
    c = np.where(wr, cum, np.inf)
    end = np.unravel_index(np.argmin(c), c.shape)
    if not np.isfinite(c[end]):
        return None
    p = np.array(m.traceback(end))[:, ::-1].astype(float)
    return p, E[p[:, 1].astype(int), p[:, 0].astype(int)], G


def refine(p, B, ch, wl, wr, R=30, gs=1.0, lam=0.5):
    """The sharpest brightness edge within R px of the ice-map path, again wall to wall."""
    from scipy.ndimage import gaussian_filter, distance_transform_edt
    from skimage.graph import MCP_Geometric
    h, w = B.shape
    on = np.ones((h, w), bool)
    on[p[:, 1].astype(int), p[:, 0].astype(int)] = False
    d = distance_transform_edt(on)
    g = gaussian_filter(B, 1.5)
    gy, gx = np.gradient(g)
    cost = 1.0 - 0.96 * np.clip(np.hypot(gx, gy) / gs, 0, 1) + lam * (d / R) ** 2
    band = d <= R
    cost[~(band & (ch | wl | wr))] = -1
    m = MCP_Geometric(cost)
    st = list(zip(*np.nonzero(wl & band)))
    if not st or not (wr & band).any():
        return p
    cum, _ = m.find_costs(st)
    c = np.where(wr & band, cum, np.inf)
    end = np.unravel_index(np.argmin(c), c.shape)
    if not np.isfinite(c[end]):
        return p
    return np.array(m.traceback(end))[:, ::-1].astype(float)


def local_face(B, refs, ux, uy, half=15, gs=1.0):
    """A month with no face of its own, searched beside the kept faces either side of it in time (Hig
    2026-11-28: clear months unmarked, melange edges taken): the sharpest brightness edge from one end of
    the neighbouring face to the other, inside the ground within `half` px of the neighbours (and between
    them). Returns (path, step across it in dB, brightness just up-glacier of it) or None."""
    from scipy.ndimage import gaussian_filter, distance_transform_edt
    from skimage.graph import MCP_Geometric
    h, w = B.shape
    ds = []
    for r in refs:
        on = np.ones((h, w), bool); q = np.asarray(r).astype(int)
        on[q[:, 1].clip(0, h - 1), q[:, 0].clip(0, w - 1)] = False
        ds.append(distance_transform_edt(on))
    if len(ds) == 2:
        from scipy.spatial import cKDTree
        moved = float(np.median(cKDTree(np.asarray(refs[0])).query(np.asarray(refs[1]))[0]))
        # plus the ground beside the first neighbour itself: where one neighbour is longer than the other its
        # end lay outside the band and no path could start (11 of Chenega's 13 empty months were never searched)
        band = ((ds[0] + ds[1]) <= moved + 2 * half) | (ds[0] <= half)
    else:
        band = ds[0] <= half
    g = gaussian_filter(B, 1.5)
    gy, gx = np.gradient(g)
    # an edge with the brighter OR the darker side up-glacier, but the same way all along: both are tried
    best = None
    r0 = np.asarray(refs[0])
    for sgn in (1, -1):
        e = np.clip(sgn * (gx * ux + gy * uy) / gs, 0, 1)
        cost = 1.0 - 0.96 * e
        cost[~band] = -1
        a = r0[0].astype(int); b = r0[-1].astype(int)
        m = MCP_Geometric(cost)
        try:
            cum, _ = m.find_costs([(a[1], a[0])], [(b[1], b[0])])
        except Exception as e_:
            if os.environ.get('PFDBG'): print('    local: find_costs', repr(e_)[:120], 'band at ends', band[a[1], a[0]], band[b[1], b[0]])
            continue
        if not np.isfinite(cum[b[1], b[0]]):
            if os.environ.get('PFDBG'): print('    local: no way through; band at ends', band[a[1], a[0]], band[b[1], b[0]])
            continue
        p = np.array(m.traceback((b[1], b[0])))[:, ::-1].astype(float)
        if best is None or cum[b[1], b[0]] / len(p) < best[0]:
            best = (cum[b[1], b[0]] / len(p), p, sgn)
    if best is None:
        return None
    p, sgn = best[1], best[2]
    st = sgn * clear_along(p, g, ux, uy, (3, 4, 5, 6))
    xi = (p[:, 0] + 5 * ux[p[:, 1].astype(int), p[:, 0].astype(int)]).round().astype(int).clip(0, w - 1)
    yi = (p[:, 1] + 5 * uy[p[:, 1].astype(int), p[:, 0].astype(int)]).round().astype(int).clip(0, h - 1)
    return p, st, g[yi, xi]


def clear_along(p, G, ux, uy, offs=(20, 30, 40), best=False):
    """Per path point: smoothed P `up` px on the up-glacier side minus `dn` px on the other, across the path."""
    h, w = G.shape
    k = 6
    out = np.zeros(len(p))
    for i in range(len(p)):
        t = p[min(len(p) - 1, i + k)] - p[max(0, i - k)]
        n = np.array([-t[1], t[0]]); n = n / max(np.hypot(*n), 1e-6)
        x, y = int(p[i, 0]), int(p[i, 1])
        if n[0] * ux[y, x] + n[1] * uy[y, x] < 0:
            n = -n
        at = lambda q: G[min(h - 1, max(0, int(round(q[1])))), min(w - 1, max(0, int(round(q[0]))))]
        f_ = (np.max, np.min) if best else (np.mean, np.mean)     # best: the iciest point up-glacier against the wettest seaward
        out[i] = f_[0]([at(p[i] + o * n) for o in offs]) - f_[1]([at(p[i] - o * n) for o in offs])
    return out


def runs_of(good, gap):
    """Longest run of True, bridging gaps of up to `gap`: (first, last), or (0, 0)."""
    runs, i = [], 0
    while i < len(good):
        if good[i]:
            j = i; g = 0; last = i
            while j + 1 < len(good) and g <= gap:
                j += 1
                if good[j]: last = j; g = 0
                else: g += 1
            runs.append((i, last)); i = j + 1
        else:
            i += 1
    return max(runs, key=lambda r: r[1] - r[0]) if runs else (0, 0)


def extend(a, b, ok, gap):
    """Carry a run [a, b] outwards over points that are `ok`, across gaps of up to `gap`."""
    n = len(ok)
    i, g, lo = a, 0, a
    while i > 0 and g <= gap:
        i -= 1
        if ok[i]: lo = i; g = 0
        else: g += 1
    i, g, hi = b, 0, b
    while i < n - 1 and g <= gap:
        i += 1
        if ok[i]: hi = i; g = 0
        else: g += 1
    return lo, hi


def paths(D, show, _pass=1):
    # two passes, so a run does not depend on the run before it: first with the reviewed (or seed) faces
    # alone as the known faces, then with those it kept added
    if _pass == 1 and not show:
        D['faces'] = {m: f for m, f in D['faces'].items() if m in D['reviewed']}
    from scipy.ndimage import gaussian_filter
    from PIL import Image, ImageDraw
    A, dist, side = along_field(D)
    As = gaussian_filter(A, 15)
    uy, ux = np.gradient(As); n = np.maximum(np.hypot(ux, uy), 1e-6); ux, uy = ux / n, uy / n
    ch, wl, wr = walls(D, side)
    P = np.load(os.path.join(W, 'pf_P.npy'))
    LBL = np.load(os.path.join(W, 'pf_labels.npz'))
    # water memory (Hig 2026-11-28: bright melange in front of a face read as ice): ground that was open water,
    # well inside it, in `min` or more of the months around this one is not glacier this month either
    RG = rule(); WM = RG.get('water_memory')
    # novelty (Hig 2026-11-28, melange: "texture should be a clue"): ground unlike ANY of the month's labelled
    # ice, in brightness and fine texture together, is not ice, however the two-class model voted. Distance is
    # Mahalanobis from the labelled ice, in units of its own 97th percentile.
    NV = RG.get('novelty')
    if NV:
        npth = os.path.join(W, 'pf_nov.npy')
        if os.path.exists(npth) and os.path.getmtime(npth) > os.path.getmtime(os.path.join(W, 'pf_labels.npz')):
            NOV = np.load(npth)
        else:
            NOV = np.zeros(P.shape, np.float16)
            for k, m in enumerate(D['months']):
                F_ = np.load(os.path.join(W, 'pf_feat', '%s.npy' % m)).astype(np.float32)[:, FINE]
                ice_ = (LBL[m] == 1)[D['channel']]
                if ice_.sum() < 500:
                    continue
                X_ = F_[ice_]; mu = X_.mean(0); Ci = np.linalg.inv(np.cov(X_.T) + 1e-6 * np.eye(len(FINE)))
                d_ = np.sqrt(np.einsum('ij,jk,ik->i', F_ - mu, Ci, F_ - mu))
                NOV[k][D['channel']] = d_ / np.percentile(d_[ice_], 97)
            np.save(npth, NOV)
        from scipy.ndimage import gaussian_filter as _g
        P = P.astype(np.float32)
        for k in range(len(P)):
            P[k][_g(NOV[k].astype(np.float32), 1.5) > NV['ratio']] = 0.0
    if WM:
        from scipy.ndimage import minimum_filter
        okm_ = D['channel'] & (np.load(os.path.join(W, 'pf_land.npy')) < 0.5)
        Wat = np.stack([minimum_filter(((P[k] < 0.2) & okm_).astype(np.uint8), size=2 * WM['inside_px'] + 1) for k in range(len(P))])
        tt = [int(m[:4]) * 12 + int(m[5:7]) for m in D['months']]
        P = P.astype(np.float32)
        Pm = P.copy()
        for k in range(len(P)):
            js = [j for j in range(len(P)) if j != k and -WM['back'] <= tt[j] - tt[k] <= WM['fwd']]
            if js:
                Pm[k][Wat[js].sum(0) >= WM['min']] = 0.0
        P = Pm
    OKM = D['channel'] & (np.load(os.path.join(W, 'pf_land.npy')) < 0.5)
    EXL = np.load(os.path.join(W, 'pf_excl.npz'))
    out = {}
    tiles = []
    hh, ww = A.shape
    FA = {D['months'].index(m): float(np.percentile([A[min(hh - 1, max(0, int(round(y)))), min(ww - 1, max(0, int(round(x))))] for x, y in f], 5))
          for m, f in D['faces'].items()}
    FK = sorted(FA)
    for k, m in enumerate(D['months']):
        if show and m not in show:
            continue
        from scipy.ndimage import binary_closing, distance_transform_edt
        from skimage.morphology import disk
        ex = binary_closing(EXL[m], disk(6))
        # nor anywhere seaward of the last face before this month (the whole fjord, not just the labelled part)
        pv = [j for j in FK if j < k]
        if pv:
            ex |= ch & (A < FA[pv[-1]] - 100)          # no way through a thin gap in the labels (the seam between two radar scenes)
        if m in D['faces']:                           # a month with its own face: its side labels can wrap round the face's ends
            on = np.ones(ex.shape, bool); f = D['faces'][m].round().astype(int)
            on[f[:, 1].clip(0, ex.shape[0] - 1), f[:, 0].clip(0, ex.shape[1] - 1)] = False
            ex &= distance_transform_edt(on) > 170
        r = face_path(P[k], ch, wl, wr, ux, uy, excl=ex, known=OKM)
        if r is None:
            continue
        p0, E, G = r
        B = (np.nan_to_num(D['vv'][k], nan=-25.0, neginf=-25.0) + np.nan_to_num(D['vh'][k], nan=-32.0, neginf=-32.0)) / 2
        R = rule(m)
        p = refine(p0, B, ch, wl, wr, R=R['snap_px'])
        c = clear_along(p, G, ux, uy, R['clear_offsets'], R.get('clear_best', False))
        # the brightness step across the path (up-glacier side minus the other, dB, 30-60 m out)
        from scipy.ndimage import gaussian_filter as _gf
        st = clear_along(p, _gf(B, 1.5), ux, uy, (3, 4, 5, 6))
        # the clear stretch: the longest run with c > 0.5, bridging gaps of up to 10 px
        good = c > R['clear_thr']
        a_, b_ = runs_of(good, R['gap_px'])
        # extension (Hig, 2026-11-28): beyond the clear stretch the face carries on while the image keeps
        # the same kind of step across it (same sign, at least ext_step_frac of the clear stretch's median)
        e0, e1 = a_, b_
        if b_ > a_:
            s0 = float(np.median(st[a_:b_ + 1]))
            need = max(R['ext_min_db'], R['ext_step_frac'] * abs(s0))
            e0, e1 = extend(a_, b_, good | (np.sign(s0) * st >= need), R['ext_gap_px'])
        # ends that run along the flow (up a margin, along a shore) are not the face: trimmed back to the
        # first 150 m that lies across it
        ec = R.get('end_trim_cos')
        if ec and e1 > e0:
            kk = 6
            tg = p[np.minimum(np.arange(len(p)) + kk, len(p) - 1)] - p[np.maximum(np.arange(len(p)) - kk, 0)]
            tg = tg / np.maximum(np.hypot(tg[:, 0], tg[:, 1]), 1e-6)[:, None]
            xi, yi = p[:, 0].astype(int), p[:, 1].astype(int)
            par = np.abs(tg[:, 0] * ux[yi, xi] + tg[:, 1] * uy[yi, xi]) > ec

            # a stretch of 300 m or more along the flow, within the outer 35% of the face at either end,
            # is a leg up a margin or along a shore: the face is cut inside it
            L_ = e1 - e0
            runs_ = []; i = e0
            while i <= e1:
                if par[i]:
                    j = i
                    while j + 1 <= e1 and (par[j + 1] or par[min(e1, j + 2):min(e1, j + 6) + 1].any()):
                        j += 1
                    if j - i >= 30:
                        runs_.append((i, j))
                    i = j + 1
                else:
                    i += 1
            n0, n1 = e0, e1
            for i, j in runs_:
                if i - e0 <= 0.35 * L_ and j < e0 + 0.6 * L_:
                    n0 = max(n0, j + 1)
                if e1 - j <= 0.35 * L_ and i > e0 + 0.4 * L_:
                    n1 = min(n1, i - 1)
            if n1 - n0 >= 0.5 * L_:
                e0, e1 = n0, n1
                a_, b_ = max(a_, e0), min(b_, e1)
        ic = int(np.argmin(dist[p[:, 1].astype(int), p[:, 0].astype(int)]))
        out[m] = {'coords': p.tolist(), 'clear': float(good.mean()), 'len': len(p), 'run': [int(a_), int(b_)], 'ext': [int(e0), int(e1)], 'cross': float(A[int(p[ic, 1]), int(p[ic, 0])]),
                  'run_clear': float(good[a_:b_ + 1].mean()) if b_ > a_ else 0.0}
        out[m]['run'] = [int(a_), int(b_)]
        if m in D['faces']:
            from scipy.spatial import cKDTree
            d = cKDTree(p).query(D['faces'][m][dist[D['faces'][m][:, 1].clip(0, A.shape[0] - 1).astype(int), D['faces'][m][:, 0].clip(0, A.shape[1] - 1).astype(int)] < 150])[0]
            out[m]['to_reviewed_med'] = float(np.median(d)) if len(d) else None
            out[m]['to_reviewed_p90'] = float(np.percentile(d, 90)) if len(d) else None
        print(m, 'len %d clear %.2f run %d' % (len(p), out[m]['clear'], out[m]['run'][1] - out[m]['run'][0]), 'vs reviewed med %.1f p90 %.1f px' % (out[m]['to_reviewed_med'], out[m]['to_reviewed_p90']) if out[m].get('to_reviewed_med') is not None else '', flush=True)
        if show:
            im = Image.fromarray(fk.render(D['vv'][k], D['vh'][k]))
            raw = im.copy(); d = ImageDraw.Draw(im)
            if m in D['faces']:
                d.line([tuple(q) for q in D['faces'][m]], fill=(255, 255, 0), width=1)
            d.line([tuple(q) for q in p0], fill=(255, 255, 255), width=1)
            for i in range(len(p) - 1):
                d.line([tuple(p[i]), tuple(p[i + 1])], fill=(0, 255, 255) if a_ <= i <= b_ else (255, 255, 0) if e0 <= i <= e1 else (255, 60, 60), width=2)
            d.text((6, 6), '%s  clear %.2f' % (m, out[m]['clear']), fill='white')
            pa = np.repeat((np.clip(P[k].astype(np.float32), 0, 1) * 255).astype(np.uint8)[..., None], 3, -1)
            lb = LBL[m]
            pa[lb == 1] = (0.6 * pa[lb == 1] + [0, 100, 0]).astype(np.uint8); pa[lb == -1] = (0.6 * pa[lb == -1] + [0, 0, 100]).astype(np.uint8)
            pa[wl] = (255, 0, 0); pa[wr] = (255, 160, 0)
            pm = Image.fromarray(pa)
            row = Image.new('RGB', (im.width * 3 + 8, im.height))
            row.paste(raw, (0, 0)); row.paste(im, (im.width + 4, 0)); row.paste(pm, (2 * im.width + 8, 0))
            if os.environ.get('ZOOM'):
                x0, y0, x1, y1 = map(int, os.environ['ZOOM'].split(','))
                row = Image.new('RGB', (3 * (x1 - x0) + 8, y1 - y0))
                for n_, im_ in enumerate((raw, im, pm)):
                    row.paste(im_.crop((x0, y0, x1, y1)), (n_ * (x1 - x0 + 4), 0))
                tiles.append(row)
            else:
                tiles.append(row.resize((row.width // 2, row.height // 2)))
    if show:
        for s in range(0, len(tiles), 3):
            t = tiles[s:s + 3]
            sh = Image.new('RGB', (t[0].width, sum(x.height + 4 for x in t)))
            y = 0
            for x in t:
                sh.paste(x, (0, y)); y += x.height + 4
            sh.save(os.path.join(Q, 'review', '_pf_%s%s_%d.jpg' % ('' if NAME == 'columbia_big' else NAME + '_', TAG, s // 3)), quality=85)
    else:
        json.dump(out, open(os.path.join(W, 'pf_paths.json'), 'w'))
        # faces sure enough to label their neighbours in time: a clear stretch of 1.5 km or more
        # kept: a clear stretch long enough and clear enough for its season, then the time filter
        from scipy.ndimage import binary_dilation as _bd
        # the seam is the THIN unpredicted ground only (Chenega: the whole fjord outside the old channel is
        # unpredicted, and every face beside it was thrown out as a seam trace: 25 good months lost)
        from scipy.ndimage import binary_opening as _bo
        from skimage.morphology import disk as _dk
        unp = ch & ~OKM
        # seam_any: any unpredicted ground counts, whatever its width (Columbia: the old channel stops at the seam in places)
        seam = _bd(unp if rule().get('seam_any') else unp & ~_bo(unp, _dk(4)), iterations=rule().get('seam_px', 6))
        for m in list(out):
            q = np.array(out[m]['coords'][out[m]['run'][0]:out[m]['run'][1] + 1]).astype(int)
            if len(q) > 1 and seam[q[:, 1], q[:, 0]].mean() > rule().get('seam_frac', 0.4):
                out[m]['run'] = [0, 0]; out[m]['ext'] = [0, 0]; out[m]['run_clear'] = 0.0
        # uniform brightness (Hig 2026-11-28: "the true face is more uniform in brightness - the brightness dips
        # as the line goes out along the melange"): a path whose up-glacier side varies by more than
        # path_uniform_db along its length has left the face for a melange or water edge; it is not kept, and
        # the neighbour-guided search gets the month instead
        PU = rule().get('path_uniform_db')
        if PU:
            for m in list(out):
                e0_, e1_ = out[m]['ext']
                if e1_ - e0_ < 10 or (NAME == 'columbia_big' and m in D['reviewed']):
                    continue
                k_ = D['months'].index(m); q = np.array(out[m]['coords'][e0_:e1_ + 1])
                g_ = gaussian_filter((np.nan_to_num(D['vv'][k_], nan=-25.0, neginf=-25.0) + np.nan_to_num(D['vh'][k_], nan=-32.0, neginf=-32.0)) / 2, 1.5)
                qx, qy = q[:, 0].astype(int), q[:, 1].astype(int)
                bu_ = g_[(qy + 5 * uy[qy, qx]).round().astype(int).clip(0, hh - 1), (qx + 5 * ux[qy, qx]).round().astype(int).clip(0, ww - 1)]
                sp_ = float(np.percentile(bu_, 90) - np.percentile(bu_, 10))
                if sp_ > PU:
                    # cut back to the longest stretch within PU / 2 of its own median; too short, and the month
                    # goes to the neighbour-guided search
                    g0 = np.ones(len(bu_), bool); a2, b2 = 0, len(bu_) - 1
                    for _ in range(4):
                        g0 = np.abs(bu_ - np.median(bu_[a2:b2 + 1][g0[a2:b2 + 1]])) <= PU / 2
                        a2, b2 = runs_of(g0, 4)
                        if b2 <= a2:
                            break
                    r0_, r1_ = max(out[m]['run'][0], e0_ + a2), min(out[m]['run'][1], e0_ + b2)
                    # (tried 2026-11-28 and left off: at Chenega the longer uniform stretch was the melange one, three times)
                    if rule().get('path_uniform_cut') and r1_ - r0_ >= rule(m)['min_run_px']:
                        print('  not uniform: %s (%.1f dB), cut to %d of %d px' % (m, sp_, b2 - a2, e1_ - e0_))
                        out[m]['ext'] = [e0_ + a2, e0_ + b2]; out[m]['run'] = [r0_, r1_]
                    else:
                        print('  not uniform: %s (%.1f dB), dropped' % (m, sp_))
                        out[m]['run'] = [0, 0]; out[m]['ext'] = [0, 0]; out[m]['run_clear'] = 0.0
        ks = [m for m in D['months'] if m in out and out[m]['run'][1] - out[m]['run'][0] >= rule(m)['min_run_px']
              and out[m]['run_clear'] >= rule(m)['keep_clear']]
        R0 = rule()
        keep = fk.drop_spikes([out[m]['cross'] for m in ks], tol=R0['spike_down_px'], up_tol=R0['spike_up_px'])
        spikes = [ks[i] for i in range(len(ks)) if i not in keep and ks[i] not in D['reviewed']]
        keep = [i for i in range(len(ks)) if ks[i] not in spikes]
        ks = [ks[i] for i in keep]
        # second tier: a shorter clear stretch stands when the faces kept either side of it in time agree on
        # where the front is (it crosses the flow line between them, give or take confirm_px)
        conf = []
        for m in D['months']:
            if m in ks or m not in out:
                continue
            R = rule(m); o = out[m]
            rl = o['run'][1] - o['run'][0]; el = o['ext'][1] - o['ext'][0]
            if not (rl >= R['confirm_run_px'] or (el >= R['min_run_px'] and rl >= R['confirm_run_px'] / 2)) or o['run_clear'] < R['keep_clear']:
                continue
            before = [x for x in ks if x < m]; after = [x for x in ks if x > m]
            nb = ([out[before[-1]]['cross']] if before else []) + ([out[after[0]]['cross']] if after else [])
            if not nb:
                continue
            c0, c1 = min(nb), max(nb)
            if c0 - R['confirm_px'] <= o['cross'] <= c1 + R['confirm_px']:
                conf.append(m)
        ks = sorted(ks + conf)
        print('confirmed by their neighbours: %s' % (' '.join(conf) or 'none'))
        # seasonal shape rule (summer: a wet glacier and melange look alike, and the path can take a melange
        # edge that crosses the flow line in the right place but lies the wrong way): the clear stretch must
        # lie near the nearest faces kept in the other seasons, give or take half of what the front moved
        # between them plus shape_px
        from scipy.spatial import cKDTree
        cs = lambda m: np.array(out[m]['coords'][out[m]['run'][0]:out[m]['run'][1] + 1])
        firm = [m for m in ks if rule(m).get('shape_px') is None]
        odd = []
        for m in list(ks):
            sp = rule(m).get('shape_px')
            if sp is None:
                continue
            b4 = [x for x in firm if x < m]; af = [x for x in firm if x > m]
            refs = ([b4[-1]] if b4 else []) + ([af[0]] if af else [])
            if not refs:
                continue
            d = np.min([cKDTree(cs(r)).query(cs(m))[0] for r in refs], 0)
            moved = float(np.median(cKDTree(cs(refs[0])).query(cs(refs[1]))[0])) if len(refs) == 2 else 0.0
            if m not in D['reviewed'] and np.median(d) > 0.5 * moved + sp * (1 if len(refs) == 2 else 2):
                odd.append('%s (%.0f px off, front moved %.0f)' % (m, np.median(d), moved)); ks.remove(m)
        print('summer faces unlike their neighbours, dropped: %s' % ('; '.join(odd) or 'none'))
        # third tier, pass 2 only: months still without a face, searched beside their kept neighbours
        loc = {}
        LR = rule().get('local')
        if LR and _pass == 2:
            tt_ = {m: int(m[:4]) * 12 + int(m[5:7]) for m in D['months']}
            ext_ = lambda m: np.array(out[m]['coords'][out[m]['ext'][0]:out[m]['ext'][1] + 1])
            for k, m in enumerate(D['months']):
                if m in ks:
                    continue
                b4 = [x for x in ks if x < m and tt_[m] - tt_[x] <= LR['max_gap']]
                af = [x for x in ks if x > m and tt_[x] - tt_[m] <= LR['max_gap']]
                refs = ([ext_(b4[-1])] if b4 else []) + ([ext_(af[0])] if af else [])
                if len(refs) < LR.get('need', 2):
                    continue
                B = (np.nan_to_num(D['vv'][k], nan=-25.0, neginf=-25.0) + np.nan_to_num(D['vh'][k], nan=-32.0, neginf=-32.0)) / 2
                r = local_face(B, refs, ux, uy, LR['half_px'])
                if r is None:
                    continue
                p, st, bu = r
                strong = float((st >= LR['min_db']).mean())
                spread = float(np.percentile(bu, 90) - np.percentile(bu, 10))       # Hig: the true face is uniform in brightness
                okl = strong >= LR['min_frac'] and spread <= LR['uniform_db'] and len(p) >= rule(m)['min_run_px']
                # part of it (Hig: "the brightness dips as the line goes out along the melange"): where the whole
                # line fails, the longest stretch that keeps the step and whose up-glacier brightness stays
                # within uniform_db / 2 of that stretch's own median
                if not okl and LR.get('part_px'):
                    g0 = st >= LR['min_db']
                    for _ in range(3):
                        a2, b2 = runs_of(g0, 4)
                        if b2 - a2 < LR['part_px']:
                            break
                        g1 = (st >= LR['min_db']) & (np.abs(bu - np.median(bu[a2:b2 + 1][g0[a2:b2 + 1]])) <= LR['uniform_db'] / 2)
                        if np.array_equal(g1, g0):
                            break
                        g0 = g1
                    a2, b2 = runs_of(g0, 4)
                    if b2 - a2 >= LR['part_px'] and g0[a2:b2 + 1].mean() >= LR['min_frac']:
                        p, st, bu = p[a2:b2 + 1], st[a2:b2 + 1], bu[a2:b2 + 1]
                        strong = float(g0[a2:b2 + 1].mean()); spread = float(np.percentile(bu, 90) - np.percentile(bu, 10)); okl = True
                        print('    part %d..%d' % (a2, b2))
                print('  local %s: step>=%.0f dB along %.2f, up-side spread %.1f dB, %d px %s'
                      % (m, LR['min_db'], strong, spread, len(p), 'KEPT' if okl else ''), flush=True)
                if okl:
                    ic = int(np.argmin(dist[p[:, 1].astype(int), p[:, 0].astype(int)]))
                    loc[m] = {'coords': p.tolist(), 'clear': [0, len(p) - 1], 'run_clear': strong,
                              'cross': float(A[int(p[ic, 1]), int(p[ic, 0])]), 'method': 'local'}
        faces = {m: {'coords': out[m]['coords'][out[m]['ext'][0]:out[m]['ext'][1] + 1],
                     'clear': [out[m]['run'][0] - out[m]['ext'][0], out[m]['run'][1] - out[m]['ext'][0]],
                     'run_clear': out[m]['run_clear'], 'cross': out[m]['cross']} for m in ks}
        faces.update(loc)
        json.dump(faces, open(os.path.join(W, 'pf_faces.json'), 'w'))
        print('local faces: %s' % (' '.join(sorted(loc)) or 'none'))
        auto = {m: out[m]['coords'][out[m]['run'][0]:out[m]['run'][1] + 1] for m in ks if m not in D['reviewed']}
        json.dump(auto, open(os.path.join(W, 'pf_auto.json'), 'w'))
        ln = [len(f['coords']) for f in faces.values()]; cl = [f['clear'][1] - f['clear'][0] for f in faces.values()]
        print('pass %d: ' % _pass, end='')
        print('kept %d of %d months; spikes dropped: %s; median face %.1f km (clear part %.1f km)'
              % (len(ks), len(out), ' '.join(spikes) or 'none', np.median(ln) / 100 if ln else 0, np.median(cl) / 100 if cl else 0))
        if _pass == 1:
            for m, c in auto.items():
                D['faces'][m] = np.array(c)
            return paths(D, show, 2)


TAG = 'a'
if __name__ == '__main__':
    os.makedirs(os.path.join(W, 'pf_feat'), exist_ok=True)
    D = load()
    if sys.argv[1] == 'train':
        train(D)
    else:
        if len(sys.argv) > 2 and sys.argv[2].startswith('tag='):
            TAG = sys.argv[2][4:]; sys.argv.pop(2)
        paths(D, sys.argv[2:])
