"""The automatic first pass of "Bracket in time": which scenes are worth
looking at, and a guess at where the change is.

WHAT IS RELIABLE AND WHAT IS NOT (measured 2026-12-26 on 581 summer scenes
over a supraglacial landslide at 62.7018, -152.2500 whose date was known):

  Clarity (q).  The per-pixel median of many scenes is a cloud-free picture
  of the place, because cloud is never the median. A scene's correlation with
  that reference, after a high-pass, is high when the ground shows and low
  under cloud, haze or a sensor fault. q >= 0.6 kept 88 of 581 scenes and
  every one was a scene worth judging. Landsat's own cloud flag kept 36, some
  of them overcast. This is the part the tool leans on.

  Where the change is (the suggestion).  For each gap between consecutive
  clear scenes: the median of the few after minus the median of the few
  before, smoothed, scored where it DARKENS on ground that is bright in the
  reference (ice, snow), near the point. On the test site the true gap came
  first in one run (score 6.5, next 5.0) and third in another that differed
  only in the blur and the season's first day (4.3, behind a June snow-melt
  week in 2001 at 6.3). The same search over years with no event still scores
  about 5, and the general forms (any change, no ice mask) put other gaps
  first. So it is a weak hint: the panel lists the top three as places to
  look and never acts on them. A supervised version (match each scene to the
  editor's "yes" and "no" examples) was tried and fitted the step in the wrong
  place four times in five; it is not here.

A survey reads red and near-infrared for a sample of scenes (the four
lowest-cloud in-season scenes of each year, then four more for any year left
without a clear one), so it is a few minutes of background reads. It runs in
a thread; the panel polls `status.json`.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

N = 266                 # analysis grid: 30 m over an 8 km square
HALF_M = 4000.0
Q_CLEAR = 0.6
PER_YEAR = 4
REFINE_MAX = 160


# --- analysis: numpy only, no Django ------------------------------------------

def _blur(a, sigma):
    """Gaussian blur by FFT (periodic edges; the margins are not scored)."""
    import numpy as np
    fy = np.fft.fftfreq(a.shape[0])[:, None]
    fx = np.fft.rfftfreq(a.shape[1])[None, :]
    g = np.exp(-2 * (np.pi * sigma) ** 2 * (fy ** 2 + fx ** 2))
    return np.fft.irfft2(np.fft.rfft2(a) * g, s=a.shape)


def to_grid(a):
    """Any square read -> the N x N analysis grid, by nearest pixel."""
    import numpy as np
    iy = np.minimum((np.arange(N) + 0.5) * a.shape[0] / N, a.shape[0] - 1).astype(int)
    ix = np.minimum((np.arange(N) + 0.5) * a.shape[1] / N, a.shape[1] - 1).astype(int)
    return a[np.ix_(iy, ix)].astype('f4')


def normalise(a):
    """2-98 % stretch to 0..1, or None when the read is mostly empty or flat."""
    import numpy as np
    v = a[a > 0]
    if v.size < a.size * 0.7:
        return None
    lo, hi = np.percentile(v, 2), np.percentile(v, 98)
    if hi - lo < 1:
        return None
    return np.clip((a - lo) / (hi - lo), 0, 1)


def reference(nirs):
    import numpy as np
    step = max(1, len(nirs) // 150)
    return np.median(np.stack(nirs[::step]), axis=0)


class Scorer:
    """Clarity of a scene against the reference, and the shift that aligns it
    (early Landsat is a pixel or three off)."""

    def __init__(self, ref):
        self.ref = ref
        self.m = slice(12, N - 12)
        r = (ref - _blur(ref, 25))[self.m, self.m]
        self.refh = (r - r.mean()) / (r.std() + 1e-6)

    def _c(self, h):
        b = h[self.m, self.m]
        return float(((b - b.mean()) / (b.std() + 1e-6) * self.refh).mean())

    def score(self, nir):
        import numpy as np
        h = nir - _blur(nir, 25)
        best = (self._c(h), 0, 0)
        if best[0] >= 0.4:
            for dy in range(-6, 7, 2):
                for dx in range(-6, 7, 2):
                    c = self._c(np.roll(np.roll(h, dy, 0), dx, 1))
                    if c > best[0]:
                        best = (c, dy, dx)
        return best


def suggest(clear, ref, m=4, r=40):
    """clear: [(date, id, red aligned)] oldest first -> the gaps most likely to
    hold a darkening near the centre, best first:
    [{score, lo, hi, dy, dx}] with dy, dx in 30 m pixels from the centre."""
    import numpy as np
    if len(clear) < 6:
        return []
    c = N // 2
    S = np.stack([x[2][c - r:c + r, c - r:c + r] for x in clear]).copy()
    ice = ref[c - r:c + r, c - r:c + r] > np.percentile(ref, 50)
    if ice.sum() < 200:
        return []
    for i in range(len(S)):
        v = S[i][ice]
        S[i] = (S[i] - np.median(v)) / (np.percentile(v, 90) - np.percentile(v, 10) + 1e-3)
    yy, xx = np.mgrid[-r:r, -r:r]
    near = np.exp(-(yy ** 2 + xx ** 2) / (2 * 20.0 ** 2))
    out = []
    for k in range(2, len(S) - 1):
        if clear[k][0] == clear[k - 1][0]:
            continue
        d = _blur(np.median(S[k:k + m], axis=0) - np.median(S[max(0, k - m):k], axis=0), 2.0) * ice
        s = d / (1.4826 * np.median(np.abs(d[ice] - np.median(d[ice]))) + 1e-3)
        w = -s * near
        j = np.unravel_index(np.argmax(w), w.shape)
        out.append({'score': round(float(w[j]), 2), 'lo': clear[k - 1][1], 'hi': clear[k][1],
                    'dy': int(j[0] - r), 'dx': int(j[1] - r)})
    return sorted(out, key=lambda o: -o['score'])


def analyse(reads, ref=None):
    """reads: [(date, id, red, nir)] on the analysis grid, normalised.
    -> (ref, {id: q}, clear list for suggest())."""
    import numpy as np
    reads = sorted(reads, key=lambda x: (x[0], x[1]))
    if ref is None:
        ref = reference([x[3] for x in reads])
    sc = Scorer(ref)
    q, clear = {}, []
    for date, sid, red, nir in reads:
        c, dy, dx = sc.score(nir)
        q[sid] = round(c, 3)
        if c >= Q_CLEAR:
            clear.append((date, sid, np.roll(np.roll(red, dy, 0), dx, 1)))
    return ref, q, clear


# --- the job --------------------------------------------------------------------

def _read(scene, lat, lon):
    """One scene -> (date, id, red, nir) on the grid, or None."""
    from . import bracket, landsat, sentinel
    c, s = scene['collection'], scene['scene']
    if c == bracket.S2_COLLECTION:
        f = landsat._get(f'{bracket.S2_STAC}/collections/{c}/items/{s}')
        hrefs = [sentinel._http(f['assets'][b]['href']) for b in ('red', 'nir')]
    else:
        it = landsat.item(c, s)
        hrefs = [landsat.sign(it['assets'][b]) for b in ('red', 'nir08')]
    arr, _crs, _tr = landsat.read_window(hrefs, lon, lat, HALF_M, max_px=N)
    red, nir = normalise(to_grid(arr[0])), normalise(to_grid(arr[1]))
    if red is None or nir is None:
        return None
    return scene['date'], s, red, nir


def _sample(scenes, m0, m1, skip=(), years=None):
    by = {}
    for s in scenes:
        md = s['date'][5:7] + s['date'][8:10]
        if not (m0 <= md <= m1) or s['scene'] in skip:
            continue
        if years is not None and s['date'][:4] not in years:
            continue
        by.setdefault(s['date'][:4], []).append(s)
    out = []
    for y in sorted(by):
        out += sorted(by[y], key=lambda s: 50 if s['cloud_cover'] is None else s['cloud_cover'])[:PER_YEAR]
    return out


SAMPLE_SEASON = ('0615', '1005')    # the reference should be the ground, not snow


def run(folder, lat, lon, scenes, refine=None, focus=None):
    """The survey of a place, or (refine=(lo_date, hi_date)) the scoring of
    every scene between two dates against the reference a survey left behind.

    `scenes` is the whole record. `focus` is the range the editor gave: when it
    is short enough to read whole (a record's own bracket being refined) that
    is done first and its scores published at once, so judging can start in
    seconds; the sample of every year follows, because the search may have to
    leave the range, and the scores are then redone against the summer
    reference that sample gives.
    """
    import numpy as np
    status = folder / 'status.json'
    state = {'state': 'running', 'done': 0, 'total': 0, 'message': '', 'q': {}, 'suggestions': []}
    if status.exists():
        try:
            old = json.loads(status.read_text())
            state['q'], state['suggestions'] = old.get('q', {}), old.get('suggestions', [])
        except ValueError:
            pass
    lock = threading.Lock()

    def put(**kw):
        state.update(kw)
        tmp = status.with_suffix('.tmp')
        tmp.write_text(json.dumps(state))
        tmp.replace(status)

    def fetch(batch, what):
        got = []
        put(done=0, total=len(batch), message=what)

        def one(s):
            try:
                r = _read(s, lat, lon)
            except Exception:                                  # noqa: BLE001
                r = None
            with lock:
                if r is not None:
                    got.append(r)
                else:
                    state['q'][s['scene']] = 0.0               # unreadable or empty: nothing to judge
                put(done=state['done'] + 1)
        with ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(one, batch))
        return got

    def lit(s):
        return s['sun'] is None or s['sun'] >= 8

    try:
        put()
        if refine:
            ref = np.load(folder / 'ref.npy')
            batch = [s for s in scenes if refine[0] < s['date'] < refine[1]
                     and s['scene'] not in state['q'] and lit(s)][:REFINE_MAX]
            reads = fetch(batch, 'scoring the scenes inside the interval')
            _ref, q, _clear = analyse(reads, ref)
            state['q'].update(q)
        else:
            near = []
            if focus:
                batch = [s for s in scenes if focus[0] <= s['date'] <= focus[1] and lit(s)]
                if 0 < len(batch) <= REFINE_MAX:
                    near = fetch(batch, 'reading every scene in the range given')
                    if len(near) >= 4:
                        _ref, q, _clear = analyse(near)
                        state['q'].update(q)
                        put()
            m0, m1 = SAMPLE_SEASON
            seen = {r[1] for r in near}
            first = [s for s in _sample(scenes, m0, m1) if s['scene'] not in seen]
            sample = fetch(first, 'reading a sample of every year')
            in_season = lambda r: m0 <= r[0][5:7] + r[0][8:10] <= m1      # noqa: E731
            sample += [r for r in near if in_season(r)]
            if len(sample) < 6:
                put(state='done', finished=time.time(),
                    message='' if len(near) >= 4 else 'too few readable scenes to score clarity')
                return
            ref, q, clear = analyse(sample)
            thin = {s['date'][:4] for s in first} - {c[0][:4] for c in clear}
            more = _sample(scenes, m0, m1, skip={s['scene'] for s in first} | seen, years=thin)
            if more:
                sample += fetch(more, 'more scenes for the years with no clear one')
                ref, q, clear = analyse(sample)
            np.save(folder / 'ref.npy', ref)
            state['q'].update(q)
            if near:                       # the range's own scenes, against the summer reference
                state['q'].update(analyse(near, ref)[1])
            mlat, mlon = 111320.0, 111320.0 * np.cos(np.radians(lat))
            res = 2 * HALF_M / N
            sug = suggest(clear, ref)[:3]
            for o in sug:
                o['lat'] = round(lat - o.pop('dy') * res / mlat, 5)
                o['lon'] = round(lon + o.pop('dx') * res / mlon, 5)
            state['suggestions'] = sug
        put(state='done', message='', finished=time.time())
    except Exception as exc:                                   # noqa: BLE001
        put(state='error', message=str(exc)[:300])
    finally:
        (folder / '.job').unlink(missing_ok=True)
