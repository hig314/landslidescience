"""Place each Earth Engine S1 timelapse on real Sentinel-1 data: two months of the archive over a
generous box round the export's frame, one to locate it and one, in another season and year, to confirm.

    anchor.py --sources data/glaciers/s1_tiles_src/sources.json [--only ID ...] [--margin-km 4]
              [--workers 6] [--plan] [--force]

docs/GLACIERS.md "Anchoring the Earth Engine exports on the archive". Hig, 2026-11-28: correct the
placements by downloading S1 scenes; keep the generous-area downloads (they need not be fetched again
and could be a frame of the animation themselves); take two frames, the second in a different season
and year, one to locate and one to confirm.

Per export (OUT/<id>/):
  scenes/<item id>.npz  each scene's window, VV/VH dB float16, on the anchor grid (kept for good)
  m_YYYY-MM.npz         monthly mean of the scenes (vv, vh, transform, items, n) on the anchor grid
  m_YYYY-MM.png         that month rendered as the Earth Engine script renders (build.render)
  result.json           both months' shifts, scores, quadrant shifts, agreement, the corrected bounds
  look.jpg              the locate month with the export's frame where it was placed (red) and
                        where the match puts it (green); beside it the export blended over ours

The anchor grid is the export's own pixel grid (Hig's exports are 10 m in Web-Mercator units),
extended by the margin in whole pixels, so a shift is in the export's pixels and the scale is
fixed. It is STORED f times coarser (f = 10 m / the export's ground pixel, 2 in most of Alaska),
which is the radar's own resolution, and upsampled for the match. The Earth Engine videos are a monthly mean of every scene of their pass direction (no
relative-orbit filter in their names), so the month here is the same: every scene of that
direction that month, NaN-aware mean. Source: Planetary Computer sentinel-1-rtc (gamma0, terrain
flattened) against Earth Engine's S1_GRD (sigma0): slopes facing the radar differ in brightness,
edges agree, so the match is on edges (as tile_audit.py).

Months: from the export's labelled frames (a month given twice is skipped: an export that holds its
last frame). Locate = late summer (Aug, Sep, then Jul, Oct), the year nearest the record's middle;
confirm = winter (Feb, Mar, Jan, Dec) at least two years from the locate month, else another
season, else any month a year or more away. A month needs scenes covering >= 60% of the frame.

Matching: grey of the export frame (label box masked) and of our month, difference of Gaussians,
normalised cross-correlation; coarse at half resolution over the whole margin, then +-6 px at full
resolution with a parabolic sub-pixel peak.

Tiebreaks (Hig, 2026-11-28): when the two months disagree (shifts more than AGREE_M apart on the
ground, or one has no usable match), up to --max-tiebreaks more months are fetched, each a year or more
from every month used and in a season not used yet, until one group of months agrees. The shift is
the mean of that group (`votes`; the others are `outvoted`). `decision`: confirmed | tiebreak |
disagree | one month | no match. Run again with --tiebreak to reopen finished exports that disagree. `sharp` = the peak over the best value more than 8
coarse px from it (1.0 = no distinct peak). Each quadrant of the frame is matched again within
+-30 px of the shift (a quadrant whose peak is at that limit is marked `edge` and left out of the spread): their spread says whether the scale or rotation is off. `agree_m` = ground
distance between the two months' shifts.
"""
import argparse, concurrent.futures as cf, datetime as dt, json, math, os, subprocess, sys, time
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import build
from rasterio.transform import Affine

OUT = '/Volumes/Nunatak/glacier_s1_anchor'
VIDEOS = '/Users/Hig/Claude_projects/landslidescience/data/glacier_videos'
FFMPEG, FFPROBE = '/opt/homebrew/bin/ffmpeg', '/opt/homebrew/bin/ffprobe'
MIN_COVER = 0.6
LOCATE = (8, 9, 7, 10)
CONFIRM = (2, 3, 1, 12)


def ground(lat):
    return math.cos(math.radians(lat))


def frame_size(path):
    o = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                        '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip().split(',')
    return int(o[0]), int(o[1])


def frame(path, k, w, h):
    """Frame k by number (select, not -ss, which lands a frame late)."""
    b = subprocess.run([FFMPEG, '-loglevel', 'error', '-i', path, '-vf', f'select=eq(n\\,{k})', '-vframes', '1',
                        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(h, w, 3)


def label_mask(rgb):
    """True where the burned-in label is (top left), padded; a fixed box if it is not found."""
    import s1_labels
    from PIL import Image
    import tempfile
    m = np.zeros(rgb.shape[:2], bool)
    with tempfile.NamedTemporaryFile(suffix='.png') as t:
        Image.fromarray(rgb).save(t.name)
        bx, _ = s1_labels.boxes(t.name)
    if bx:
        x1 = max(b[1] for b in bx); y1 = max(b[3] for b in bx)
        m[:min(y1 + 25, 200), :min(x1 + 40, 600)] = True
    else:
        m[:130, :420] = True
    return m


def dog(a, s1, s2):
    import cv2
    return cv2.GaussianBlur(a, (0, 0), s1) - cv2.GaussianBlur(a, (0, 0), s2)


def grey(rgb):
    return rgb.astype(np.float32).mean(-1)


def pick_months(months, have):
    """months: the export's month per frame; have: {month: cover} for months with scenes. -> (locate, confirm)."""
    from collections import Counter
    c = Counter(m for m in months if m)
    cand = [m for m in c if c[m] == 1 and have.get(m, 0) >= MIN_COVER]
    if not cand:
        return None, None
    ys = sorted(int(m[:4]) for m in cand)
    mid = (ys[0] + ys[-1]) / 2

    def rank(m, prefs):
        mo = int(m[5:7])
        return (prefs.index(mo) if mo in prefs else 9, abs(int(m[:4]) - mid), -have[m])
    loc = min(cand, key=lambda m: rank(m, LOCATE))
    ly = int(loc[:4]) + int(loc[5:7]) / 12

    def far(m, yrs):
        return abs(int(m[:4]) + int(m[5:7]) / 12 - ly) >= yrs
    for pool in ([m for m in cand if int(m[5:7]) in CONFIRM and far(m, 2)],
                 [m for m in cand if int(m[5:7]) not in LOCATE and far(m, 1.5)],
                 [m for m in cand if far(m, 1)]):
        if pool:
            return loc, min(pool, key=lambda m: rank(m, CONFIRM))
    return loc, None


AGREE_M = 20.0          # two months agree when their shifts are within this many ground m (two radar pixels)
MIN_NCC = 0.1           # a month whose best match is weaker than this has no vote (agreement is the real test:
                        # export 10 matched at 0.18 and 0.23 and its two months agree within 2 m)


def decide(res, g):
    """From the months matched so far: the largest group of months whose shifts all lie within AGREE_M of
    each other. Two or more, and larger than any other group -> its mean is the shift. decision:
    'confirmed' (locate and confirm agree), 'tiebreak' (decided with the help of extra months),
    'disagree' (no group of two, or two groups tie), 'one month' (only one month could vote)."""
    v = {k: x for k, x in res['months'].items() if 'dx' in x and x['ncc'] >= MIN_NCC}
    L, C = res['months'].get('locate', {}), res['months'].get('confirm', {})
    if 'dx' in L and 'dx' in C:
        res['agree_m'] = round(math.hypot(L['dx'] - C['dx'], L['dy'] - C['dy']) * g, 1)
    near = lambda p, q: math.hypot(v[p]['dx'] - v[q]['dx'], v[p]['dy'] - v[q]['dy']) * g <= AGREE_M
    groups = []
    for k in v:
        grp = [q for q in v if near(k, q)]
        grp = [q for q in grp if all(near(q, o) for o in grp)]
        groups.append(sorted(grp))
    groups = sorted(set(map(tuple, groups)), key=lambda x: (-len(x), -sum(v[q]['ncc'] for q in x)))
    res.pop('shift', None); res.pop('votes', None); res.pop('weak', None)
    # three or more months agreeing stand whatever their correlation (export 50: five months within 2 px,
    # every one under 0.1; a featureless scene matches weakly but not five times at the same place by chance)
    allm = {k: x for k, x in res['months'].items() if 'dx' in x}
    near3 = lambda p, q: math.hypot(allm[p]['dx'] - allm[q]['dx'], allm[p]['dy'] - allm[q]['dy']) * g <= AGREE_M
    for k in allm:
        grp = [q for q in allm if near3(k, q)]
        grp = [q for q in grp if all(near3(q, o) for o in grp)]
        if len(grp) >= 3 and len(grp) > len(v):
            v = {q: allm[q] for q in grp}
            groups = [tuple(sorted(grp))]
            break
    if len(v) < 2:
        res['decision'] = 'one month' if v else 'no match'
        return
    best = groups[0]
    if len(best) < 2 or (len(groups) > 1 and len(groups[1]) == len(best) and not set(groups[1]) & set(best)):
        res['decision'] = 'disagree'
        return
    res['shift'] = {'dx': round(float(np.mean([v[q]['dx'] for q in best])), 2),
                    'dy': round(float(np.mean([v[q]['dy'] for q in best])), 2)}
    res['votes'] = list(best)
    res['outvoted'] = [k for k in v if k not in best]
    res['decision'] = 'confirmed' if set(best) >= {'locate', 'confirm'} and len(v) == 2 else 'tiebreak'
    # weak: every vote correlates under 0.2 (the shift may still be right; worth a look)
    res['weak'] = bool(max(v[q]['ncc'] for q in best) < 0.2)


def pick_tiebreak(months, have, used):
    """Another month for a vote: a year or more from every month used, a season not used yet if possible."""
    from collections import Counter
    c = Counter(mm for mm in months if mm)
    cand = [mm for mm in c if c[mm] == 1 and have.get(mm, 0) >= MIN_COVER and mm not in used]
    t = lambda mm: int(mm[:4]) + (int(mm[5:7]) - 0.5) / 12
    season = lambda mm: (int(mm[5:7]) % 12) // 3          # DJF, MAM, JJA, SON
    far = [mm for mm in cand if all(abs(t(mm) - t(u)) >= 1 for u in used)] or cand
    if not far:
        return None
    seen = {season(u) for u in used}
    return min(far, key=lambda mm: (season(mm) in seen, -min(abs(t(mm) - t(u)) for u in used), -have[mm]))


def match(ex, ex_mask, ours, ours_ok, mx, my):
    """Shift (dx, dy) in px of the export inside our larger image whose frame-at-placement starts at (mx, my).
    Returns dict or None."""
    import cv2
    valid = (~ex_mask).astype(np.float32)
    # coarse, half resolution, over the whole margin
    A = cv2.resize(grey(ex), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    B = cv2.resize(np.where(ours_ok[..., None], ours, 0).astype(np.uint8), None, fx=0.5, fy=0.5,
                   interpolation=cv2.INTER_AREA)
    B = grey(B)
    Mk = cv2.resize(valid, (A.shape[1], A.shape[0]), interpolation=cv2.INTER_NEAREST)
    okB = cv2.resize(ours_ok.astype(np.float32), (B.shape[1], B.shape[0]), interpolation=cv2.INTER_NEAREST)
    Ae, Be = dog(A, 1.0, 7.0), dog(B, 1.0, 7.0) * okB
    # the label box is zeroed in the template's edges (a zero edge carries no weight in the sum)
    r = cv2.matchTemplate(Be.astype(np.float32), (Ae * Mk).astype(np.float32), cv2.TM_CCOEFF_NORMED)
    r = np.nan_to_num(r, nan=-1)
    _, peak, _, loc = cv2.minMaxLoc(r)
    rr = r.copy(); cv2.circle(rr, loc, 8, -1, -1)
    second = float(rr.max())
    cx, cy = loc[0] * 2 - mx, loc[1] * 2 - my               # coarse shift in full px
    # fine: +-6 px at full resolution round the coarse shift
    S = 6
    Ae = dog(grey(ex), 1.5, 12.0) * valid
    x0, y0 = mx + cx - S, my + cy - S
    h, w = ex.shape[:2]
    if x0 < 0 or y0 < 0 or x0 + w + 2 * S > ours.shape[1] or y0 + h + 2 * S > ours.shape[0]:
        return None
    Bs = ours[y0:y0 + h + 2 * S, x0:x0 + w + 2 * S]
    Be = dog(grey(Bs), 1.5, 12.0) * ours_ok[y0:y0 + h + 2 * S, x0:x0 + w + 2 * S]
    f = np.nan_to_num(cv2.matchTemplate(Be.astype(np.float32), Ae.astype(np.float32), cv2.TM_CCOEFF_NORMED), nan=-1)
    _, fpk, _, fl = cv2.minMaxLoc(f)

    def sub(v, i, n):
        if 0 < i < n - 1:
            a, b, c = v[i - 1], v[i], v[i + 1]
            d = a - 2 * b + c
            return 0.5 * (a - c) / d if d < 0 else 0.0
        return 0.0
    sx = sub(f[fl[1], :], fl[0], f.shape[1]); sy = sub(f[:, fl[0]], fl[1], f.shape[0])
    dx, dy = cx + fl[0] - S + sx, cy + fl[1] - S + sy
    # quadrants, +-12 px round the shift
    quads, Q = [], 30
    for qy in (0, 1):
        for qx in (0, 1):
            ys, xs = slice(qy * h // 2, (qy + 1) * h // 2), slice(qx * w // 2, (qx + 1) * w // 2)
            if valid[ys, xs].mean() < 0.5:
                continue
            ox, oy = mx + int(round(dx)) + xs.start - Q, my + int(round(dy)) + ys.start - Q
            qh, qw = ys.stop - ys.start, xs.stop - xs.start
            if ox < 0 or oy < 0 or ox + qw + 2 * Q > ours.shape[1] or oy + qh + 2 * Q > ours.shape[0]:
                continue
            Bq = dog(grey(ours[oy:oy + qh + 2 * Q, ox:ox + qw + 2 * Q]), 1.5, 12.0)
            qr = cv2.matchTemplate(Bq.astype(np.float32), Ae[ys, xs].astype(np.float32), cv2.TM_CCOEFF_NORMED)
            _, qp, _, ql = cv2.minMaxLoc(np.nan_to_num(qr, nan=-1))
            quads.append({'q': 'NW NE SW SE'.split()[qy * 2 + qx], 'dx': int(round(dx)) + ql[0] - Q,
                          'dy': int(round(dy)) + ql[1] - Q, 'ncc': round(float(qp), 3),
                          'edge': bool(ql[0] in (0, 2 * Q) or ql[1] in (0, 2 * Q))})   # at the search limit: no answer
    return {'dx': round(float(dx), 2), 'dy': round(float(dy), 2), 'ncc': round(float(fpk), 3),
            'coarse_ncc': round(float(peak), 3), 'sharp': round(peak / second, 3) if second > 0 else None,
            'at_placement': round(float(r[my // 2, mx // 2]), 3) if my // 2 < r.shape[0] and mx // 2 < r.shape[1] else None,
            'quadrants': quads}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sources', required=True)
    ap.add_argument('--only', nargs='*', default=[])
    ap.add_argument('--margin-km', type=float, default=4.0, help='ground km added round the frame on each side')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--plan', action='store_true', help='pick the months and count scenes; download nothing')
    ap.add_argument('--force', action='store_true', help='match again even where result.json exists')
    ap.add_argument('--tiebreak', action='store_true', help='reopen finished exports whose months disagree')
    ap.add_argument('--max-tiebreaks', type=int, default=3)
    a = ap.parse_args()
    rows = [r for r in json.load(open(a.sources)) if not r.get('build') and r.get('bounds_3857') and r.get('months')]
    if a.only:
        rows = [r for r in rows if str(r['id']) in a.only]
    sign = build.Signer()
    summary = []
    for r in rows:
        t0 = time.time()
        od = os.path.join(OUT, str(r['id']))
        if os.path.exists(os.path.join(od, 'result.json')) and not (a.force or a.plan):
            prev = json.load(open(os.path.join(od, 'result.json')))
            if 'decision' not in prev:          # made before tiebreaks existed: decide from what it has
                decide(prev, prev['ground_px_m'])
                json.dump(prev, open(os.path.join(od, 'result.json'), 'w'), indent=1)
            if not (a.tiebreak and prev['decision'] in ('disagree', 'one month', 'no match')):
                summary.append(prev)
                continue
        path = os.path.join(VIDEOS, r['file'])
        w, h = frame_size(path)
        W, S, E, N = r['bounds_3857']
        px = (E - W) / w
        lat = build.unmerc((W + E) / 2, (S + N) / 2)[1]
        m = int(round(a.margin_km * 1000 / (px * ground(lat))))     # margin in export px
        # stored at the radar's own ~10 m on the ground: the exports' 10 Web-Mercator m is ~5 m at 60 N, so
        # every f x f export pixels are one stored pixel (a quarter the bytes); upsampled to match
        sf = max(1, int(round(10.0 / (px * ground(lat)))))
        m = -(-m // sf) * sf
        T = Affine(px * sf, 0, W - m * px, 0, -px * sf, N + m * px)
        GW, GH = -(-(w + 2 * m) // sf), -(-(h + 2 * m) // sf)
        x0, y1 = T.c, T.f; x1, y0 = x0 + GW * px * sf, y1 - GH * px * sf
        lo0, la0 = build.unmerc(x0, y0); lo1, la1 = build.unmerc(x1, y1)
        state = r['dir']
        months = r['months']
        first = min(mm for mm in months if mm); last = max(mm for mm in months if mm)
        y, mo = map(int, last.split('-'))
        end = (dt.date(y + mo // 12, mo % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
        items = [i for i in build.search([lo0, la0, lo1, la1], first + '-01', end)
                 if 'vv' in i['assets'] and 'vh' in i['assets'] and i['properties'].get('sat:orbit_state') == state]
        by_month = defaultdict(list)
        for i in items:
            by_month[i['properties']['datetime'][:7]].append(i)
        # cover of the frame (not the margin) by the month's footprints, from the catalogue geometry
        from shapely.geometry import shape, box as sbox
        from shapely.ops import unary_union
        flo0, fla0 = build.unmerc(W, S); flo1, fla1 = build.unmerc(E, N)
        fr = sbox(flo0, fla0, flo1, fla1)
        have = {mm: unary_union([shape(i['geometry']) for i in its]).intersection(fr).area / fr.area
                for mm, its in by_month.items()}
        loc, con = pick_months(months, have)
        print('%4d %-10s %4dx%-4d px %.1f m  margin %d px  %d scenes  locate %s (%d)  confirm %s (%d)' % (
            r['id'], state, w, h, px, m, len(items), loc, len(by_month.get(loc, [])), con,
            len(by_month.get(con, []))), flush=True)
        if a.plan or not loc:
            continue
        os.makedirs(os.path.join(od, 'scenes'), exist_ok=True)

        def fetch(it):
            f = os.path.join(od, 'scenes', it['id'] + '.npz')
            if os.path.exists(f):
                return f
            for attempt in range(8):
                u = sign(it['assets']['vv']['href'])
                try:
                    vv = build.read_window(u, T, GW, GH)
                    vh = build.read_window(sign(it['assets']['vh']['href']), T, GW, GH)
                    break
                except Exception as e:
                    msg = str(e)[:120]
                    if attempt == 7:
                        print('  failed', it['id'], msg); return None
                    if '403' in msg and sign.renew(u.split('?', 1)[1]):
                        continue
                    time.sleep(20)
            tmp = f[:-4] + '.part.npz'
            np.savez_compressed(tmp, vv=vv.astype(np.float16), vh=vh.astype(np.float16))
            os.replace(tmp, f)
            return f

        res = {'id': r['id'], 'file': r['file'], 'dir': state, 'grade': r.get('grade'), 'px_m': px,
               'ground_px_m': round(px * ground(lat), 3), 'margin_px': m, 'store_factor': sf, 'grid_transform_3857': list(T)[:6],
               'grid_wh': [GW, GH], 'bounds_3857_placed': r['bounds_3857'], 'months': {}}
        g = ground(lat) * px                  # ground m per export px

        def one(role, mm):
            its = by_month[mm]
            with cf.ThreadPoolExecutor(a.workers) as ex:
                fs = [f for f in ex.map(fetch, its) if f]
            vvs, vhs = [], []
            for f in fs:
                z = np.load(f)
                vvs.append(z['vv'].astype(np.float32)); vhs.append(z['vh'].astype(np.float32))
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)
                VV, VH = np.nanmean(vvs, 0), np.nanmean(vhs, 0)
            np.savez_compressed(os.path.join(od, f'm_{mm}.npz'), vv=VV.astype(np.float16), vh=VH.astype(np.float16),
                                transform=np.array(T)[:6], crs='EPSG:3857', items=np.array([i['id'] for i in its]),
                                n=len(fs))
            ours = build.render(VV, VH)
            from PIL import Image
            Image.fromarray(ours).save(os.path.join(od, f'm_{mm}.png'))
            import cv2
            ok = np.isfinite(VV)
            if sf > 1:      # onto the export's pixel grid
                ours = cv2.resize(ours, (GW * sf, GH * sf), interpolation=cv2.INTER_LINEAR)
                ok = cv2.resize(ok.astype(np.uint8), (GW * sf, GH * sf), interpolation=cv2.INTER_NEAREST) > 0
            k = months.index(mm)
            exf = frame(path, k, w, h)
            mk = label_mask(exf)
            mt = match(exf, mk, ours, ok, m, m)
            if mt:
                mt['shift_m'] = round(float(math.hypot(mt['dx'], mt['dy']) * g), 1)
                q = mt['quadrants']
                q = [q_ for q_ in q if not q_['edge']]
                mt['quad_spread_px'] = round(float(max(math.hypot(a_['dx'] - mt['dx'], a_['dy'] - mt['dy'])
                                                       for a_ in q)), 1) if q else None
            res['months'][role] = dict(month=mm, frame=k, scenes=len(fs), cover=round(have[mm], 3),
                                       valid=round(float(ok.mean()), 3), **(mt or {'error': 'no match'}))
            print('     %-9s %s  %d scenes  shift %s' % (role, mm, len(fs), mt and '%+.1f %+.1f px (%.0f m) ncc %.2f sharp %.2f quads %s' % (
                mt['dx'], mt['dy'], mt['shift_m'], mt['ncc'], mt['sharp'] or 0,
                ' '.join('%s%+d%+d' % (q_['q'], q_['dx'], q_['dy']) for q_ in mt['quadrants']))), flush=True)
            if role == 'locate' and mt:
                look(od, ours, exf, m, mt, w, h)

        prev = json.load(open(os.path.join(od, 'result.json'))) if os.path.exists(os.path.join(od, 'result.json')) else None
        if prev and not a.force:
            # a tiebreak pass over a finished export: keep its months, add only what is missing
            res['months'] = prev['months']
            loc = prev['months'].get('locate', {}).get('month', loc)
            con = prev['months'].get('confirm', {}).get('month', con)
        for role, mm in (('locate', loc), ('confirm', con)):
            if mm and role not in res['months']:
                one(role, mm)
        decide(res, g)
        used = [v['month'] for v in res['months'].values()]
        while res['decision'] in ('disagree', 'one month', 'no match') and sum(1 for k_ in res['months'] if k_.startswith('tiebreak')) < a.max_tiebreaks:
            tb = pick_tiebreak(months, have, used)
            if not tb:
                break
            one('tiebreak%d' % (1 + sum(1 for k_ in res['months'] if k_.startswith('tiebreak'))), tb)
            used.append(tb)
            decide(res, g)
        L = res.get('shift')
        if L:
            dxm, dym = L['dx'] * px, L['dy'] * px
            res['bounds_3857'] = [round(W + dxm, 1), round(S - dym, 1), round(E + dxm, 1), round(N - dym, 1)]
        else:
            res.pop('bounds_3857', None)
        res['seconds'] = round(time.time() - t0)
        res['made'] = dt.datetime.now().isoformat(timespec='seconds')
        json.dump(res, open(os.path.join(od, 'result.json'), 'w'), indent=1)
        print('     %s%s, agree %s m, %d s' % (res['decision'], ' (' + ', '.join(res['votes']) + ')' if res.get('votes') else '',
              res.get('agree_m'), res['seconds']), flush=True)
        summary.append(res)
    if not a.plan:
        json.dump(summary, open(os.path.join(OUT, 'summary.json' if not a.only else 'summary_only.json'), 'w'), indent=1)


def look(od, ours, exf, m, mt, w, h):
    """The locate month, the frame as placed (red) and as matched (green); beside it a blend at the match."""
    import cv2
    from PIL import Image
    a = ours.copy()
    dx, dy = int(round(mt['dx'])), int(round(mt['dy']))
    cv2.rectangle(a, (m, m), (m + w, m + h), (255, 40, 40), 6)
    cv2.rectangle(a, (m + dx, m + dy), (m + dx + w, m + dy + h), (40, 255, 40), 6)
    b = ours[m + dy:m + dy + h, m + dx:m + dx + w].copy()
    if b.shape[:2] == (h, w):
        # checkerboard: export and ours in alternate squares, so a misfit shows as broken lines
        c = max(w, h) // 8
        yy, xx = np.mgrid[0:h, 0:w]
        sel = ((yy // c + xx // c) % 2 == 0)[..., None]
        b = np.where(sel, exf, b)
    s = 1400.0 / a.shape[1]
    A = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    B = cv2.resize(b, (int(w * 1400.0 / w), int(h * 1400.0 / w)), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((max(A.shape[0], B.shape[0]), A.shape[1] + B.shape[1] + 10, 3), np.uint8)
    canvas[:A.shape[0], :A.shape[1]] = A; canvas[:B.shape[0], A.shape[1] + 10:] = B
    Image.fromarray(canvas).save(os.path.join(od, 'look.jpg'), quality=85)


if __name__ == '__main__':
    main()
