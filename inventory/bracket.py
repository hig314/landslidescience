"""Bracketing an event in time: the latest image without it and the earliest
image with it, found by looking at small previews across Landsat (1972 on)
and Sentinel-2 (2015 on).

The judging is done by a person in the map's "Bracket in time" panel
(bracket.js): the panel proposes the scene nearest the middle of the open
interval, the editor answers "not there yet", "it's there" or "can't tell",
and the interval halves. This module only supplies what the panel asks for:

  scenes   every scene over a point between two dates (light rows)
  chip     a small false-colour preview of one scene around a point
  add      a Landsat window as a public imagery layer (Sentinel-2 uses the
           existing api/sentinel/add/)

WHY THE CHIP IS NOT MADE IN THE REQUEST. A chip is two to ten seconds of
remote reads, and production runs two single-threaded workers: a panel asking
for three chips at once would stall the site for everyone. So the first
request for a chip starts it in a background thread and answers 202; the
panel asks again until the cached PNG is there. A `.job` marker file makes
that hold across the two workers.

Scene cloud cover is not used to reject anything. Landsat's own cloud flag
calls clean glacier ice cloud (it passed 36 of 456 summer scenes over a test
site in the Alaska Range, 2026-12-26, several of them overcast), so cover
only nudges which scene is proposed first and the editor's eye decides.
"""
import datetime
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST, require_safe

from . import landsat, sentinel1
from .auth import inventory_editor_required
from .models import TraceRaster

CHIP_DIR = settings.BASE_DIR / 'data' / 'bracket_chips'
CHIP_MAX_PX = 400
CHIP_MODES = ('colour', 'ice', 'dark', 'vv', 'vh')     # the last two: radar only, one polarisation in grey
CHIP_HALF_RANGE = (500.0, 12000.0)
S1_COLLECTION = sentinel1.COLLECTION
CHIP_KEEP = 1500                 # files; the oldest go first (~0.1 MB each; the droplet's disk is small)
JOB_FRESH_S = 150                # a .job marker older than this is a dead thread
ERR_FRESH_S = 600
S2_COLLECTION = 'sentinel-2-l1c'
S2_STAC = 'https://earth-search.aws.element84.com/v1'
S2_FIRST = '2015-06-23'
RECORD_START = '1972-07-01'
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='bracket-chip')
_inflight = set()
_lock = threading.Lock()


def _bad(msg, status=400):
    return JsonResponse({'ok': False, 'error': msg}, status=status)


def _point(src):
    lat, lon = round(float(src['lat']), 5), round(float(src['lon']), 5)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError
    return lat, lon


# --- scenes ------------------------------------------------------------------

@inventory_editor_required
@require_POST
def scenes(request):
    """Body: {"lat":, "lon":, "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}.
    Each source is searched on its own, so one being down still returns the
    other with a warning."""
    try:
        p = json.loads(request.body.decode('utf-8'))
        lat, lon = _point(p)
        start = datetime.date.fromisoformat(str(p.get('start') or '1972-07-01')[:10])
        end = datetime.date.fromisoformat(str(p.get('end') or datetime.date.today())[:10])
    except (KeyError, TypeError, ValueError, UnicodeDecodeError):
        return _bad('lat, lon and dates (YYYY-MM-DD) are required.')
    if end <= start:
        return _bad('The end date must be after the start date.')
    out, warnings = [], []
    try:
        out += landsat.scenes(lon, lat, start, end)
    except Exception as exc:                                   # noqa: BLE001
        warnings.append(f'Landsat search failed: {exc}')
    if end.isoformat() >= S2_FIRST:
        try:
            feats = landsat.stac_search(S2_STAC + '/search', {
                'collections': [S2_COLLECTION],
                'intersects': {'type': 'Point', 'coordinates': [lon, lat]},
                'datetime': f'{max(start.isoformat(), S2_FIRST)}T00:00:00Z/{end}T23:59:59Z',
                'limit': 500, 'fields': landsat._FIELDS})
            out += landsat.scene_rows(feats)
        except Exception as exc:                               # noqa: BLE001
            warnings.append(f'Sentinel-2 search failed: {exc}')
    try:
        out += sentinel1.scenes(lon, lat, start, end)
    except Exception as exc:                                   # noqa: BLE001
        warnings.append(f'Sentinel-1 search failed: {exc}')
    if not out and warnings:
        return _bad('; '.join(warnings), status=502)
    out.sort(key=lambda s: s['datetime'])
    return JsonResponse({'ok': True, 'warnings': warnings, 'scenes': [
        {'s': s['scene'], 'c': s['collection'], 'd': s['date'],
         'cc': None if s['cloud_cover'] is None else round(s['cloud_cover']),
         'sun': None if s['sun'] is None else round(s['sun']),
         'p': s['platform'], 'o': s.get('orbit')} for s in out]})


# --- chips -------------------------------------------------------------------

def _chip_hrefs(collection, scene, mode='colour'):
    """-> (band hrefs ready to open, composite name). The "ice" mode reads
    near-infrared and red: _render_ice picks whichever saturates less."""
    if mode == 'ice':
        if collection == S2_COLLECTION:
            from . import sentinel
            if not landsat.SCENE_RE.match(scene or ''):
                raise ValueError('not a scene id')
            f = landsat._get(f'{S2_STAC}/collections/{S2_COLLECTION}/items/{scene}')
            return [sentinel._http(f['assets'][b]['href']) for b in ('nir', 'red')], 'ice'
        it = landsat.item(collection, scene)
        return [landsat.sign(it['assets'][b]) for b in ('nir08', 'red')], 'ice'
    if collection == S2_COLLECTION:
        from . import sentinel
        if not landsat.SCENE_RE.match(scene or ''):
            raise ValueError('not a scene id')
        f = landsat._get(f'{S2_STAC}/collections/{S2_COLLECTION}/items/{scene}')
        a = f.get('assets', {})
        return [sentinel._http(a[b]['href']) for b in ('swir16', 'nir', 'red')], 'swir'
    it = landsat.item(collection, scene)
    bands, comp = landsat.bands_for(it['assets'], 'swir')
    if comp == 'nrg':                      # MSS: NIR, red, green
        bands = ['nir08', 'red', 'green']
    return [landsat.sign(it['assets'][b]) for b in bands], comp


def _render_ice(arr, valid):
    """Grey, with the whole tonal range spent on the bright surface.

    The colour chip stretches each band over everything in view, so rock and
    shadow take most of the range and snow and ice sit in the top few levels:
    near-white on near-white. Here the grey scale is spent on the bright half
    of the picture only (the ice and snow), the band is whichever of
    near-infrared and red is less saturated there (MSS red clips on snow), and
    the fine detail is doubled first, so a low rise of debris under snow, or
    its shadow at a low sun, has something to show in. Rock goes near black.
    """
    import numpy as np
    from .bracket_survey import _blur

    best = None
    for band in arr[:2]:
        a = band.astype('f4')
        v = a[valid]
        bright = valid & (a >= np.percentile(v, 50))
        top = a[bright].max()
        sat = float((a[bright] >= top).mean())
        if best is None or sat < best[0] - 0.02:
            best = (sat, a, bright)
    _sat, a, bright = best
    fill = np.where(valid, a, np.median(a[bright]))
    sharp = fill + 1.0 * (fill - _blur(fill, max(2.0, a.shape[0] / 40.0)))
    # Equalised over the bright surface: a linear stretch was tried first and
    # the brightest snowfield in view set the top, leaving the glacier dark.
    # A pixel's grey is its rank among the bright pixels, so every level is
    # used wherever the surface values actually are.
    ref = np.sort(sharp[bright])
    s = np.searchsorted(ref, sharp) / max(ref.size, 1)
    floor = np.percentile(sharp[valid], 2)
    dark = sharp < ref[0]
    s = np.where(dark, 0.12 * np.clip((sharp - floor) / max(ref[0] - floor, 1e-3), 0, 1),
                 0.12 + 0.88 * s)
    g = np.where(valid, s * 255, 0).astype('uint8')
    return np.stack([g, g, g])


def _render_dark(arr, valid):
    """False colour with the range spent on the dark part of the picture.

    The opposite of _render_ice: shadowed slopes, the foot of a north wall,
    dark rubble. Each band is equalised over the darkest 35 % of the pixels
    (by the mean of the bands, each first scaled to its own range), so what
    sits in shadow is spread over the whole scale and lit snow and ice clip to
    white. Still colour, because in shadow the composite goes on telling rock
    from ice when brightness alone does not.
    """
    import numpy as np

    f = arr.astype('f4')
    scaled = []
    for band in f:
        v = band[valid]
        lo, hi = np.percentile(v, 1), np.percentile(v, 99.5)
        scaled.append(np.clip((band - lo) / max(hi - lo, 1.0), 0, 1))
    lum = np.mean(scaled, axis=0)
    dark = valid & (lum <= np.percentile(lum[valid], 35))
    out = np.zeros(arr.shape, 'uint8')
    for i, band in enumerate(f):
        # Equalised over the dark pixels, as _render_ice is over the bright
        # ones. A linear stretch over them was tried first: sunlit rock took
        # most of the range and a cast shadow stayed black.
        ref = np.sort(band[dark])
        s = np.searchsorted(ref, band) / max(ref.size, 1)
        out[i] = np.where(valid, s * 255, 0)
    return out


def _render_chip(collection, scene, lat, lon, half, mode='colour'):
    """-> (png bytes, stats). A per-band percentile stretch: these are for
    telling debris from ice at a glance, not for comparing brightness."""
    import numpy as np
    from rasterio.io import MemoryFile

    if collection == S1_COLLECTION:
        # radar: decibels, and a fixed colour rendering (see sentinel1.py)
        arr, valid, _crs, _tr = sentinel1.read_db(sentinel1.item(scene)['assets'], lon, lat, half,
                                                  max_px=CHIP_MAX_PX)
        comp = 'radar'
    else:
        hrefs, comp = _chip_hrefs(collection, scene, mode)
        arr, _crs, _tr = landsat.read_window(hrefs, lon, lat, half, max_px=CHIP_MAX_PX)
        valid = arr[-1] > 0
    frac = float(valid.mean())
    rgb = np.zeros((3,) + arr.shape[1:], 'uint8')
    if mode in ('vv', 'vh') and comp != 'radar':
        mode = 'colour'
    if frac > 0.02 and comp == 'radar' and mode in ('vv', 'vh'):
        # One polarisation alone, in grey, at its fixed range. A slide can show
        # in the cross-polarised band and not the co-polarised one, or the
        # reverse, and the colour composite mixes them.
        i = 0 if mode == 'vv' else 1
        lo, hi = sentinel1.RANGES[i]
        g = np.where(valid, 1 + 254 * np.clip((arr[i] - lo) / (hi - lo), 0, 1), 0).astype('uint8')
        rgb = np.stack([g, g, g])
    elif frac > 0.02 and comp == 'radar' and mode == 'colour':
        rgb = sentinel1.composite(arr, valid)
    elif frac > 0.02 and mode == 'ice':
        rgb = _render_ice(arr, valid)
    elif frac > 0.02 and mode == 'dark':
        rgb = _render_dark(arr, valid)
    elif frac > 0.02:
        for i in range(3):
            v = arr[i][valid].astype('f4')
            lo, hi = np.percentile(v, 1), np.percentile(v, 99.5)
            s = np.clip((arr[i].astype('f4') - lo) / max(hi - lo, 1.0), 0, 1) ** 0.7
            rgb[i] = np.where(valid, s * 255, 0)
    with MemoryFile() as mem:
        with mem.open(driver='PNG', count=3, dtype='uint8',
                      height=rgb.shape[1], width=rgb.shape[2]) as d:
            d.write(rgb)
        png = mem.read()
    return png, {'valid': round(frac, 3), 'px': int(rgb.shape[1]), 'composite': comp}


def _chip_path(collection, scene, lat, lon, half, mode='colour'):
    tag = f'|{mode}|px{CHIP_MAX_PX}' + ('|eq' if mode in ('ice', 'dark') else '')
    key = hashlib.sha1(f'{collection}|{scene}|{lat:.5f}|{lon:.5f}|{half:.0f}{tag}'.encode()).hexdigest()[:20]
    return CHIP_DIR / f'{key}.png'


def _prune():
    files = sorted(CHIP_DIR.glob('*.png'), key=lambda p: p.stat().st_mtime)
    for p in files[:max(0, len(files) - CHIP_KEEP)]:
        for q in (p, p.with_suffix('.json')):
            q.unlink(missing_ok=True)


def _chip_job(path, collection, scene, lat, lon, half, mode='colour'):
    job, err = path.with_suffix('.job'), path.with_suffix('.err')
    try:
        png, stats = _render_chip(collection, scene, lat, lon, half, mode)
        path.with_suffix('.json').write_text(json.dumps(stats))
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(png)
        tmp.replace(path)
        err.unlink(missing_ok=True)
        _prune()
    except Exception as exc:                                   # noqa: BLE001
        err.write_text(str(exc)[:300])
    finally:
        job.unlink(missing_ok=True)
        with _lock:
            _inflight.discard(path.name)


def _fresh(p, seconds):
    try:
        return time.time() - p.stat().st_mtime < seconds
    except OSError:
        return False


@inventory_editor_required
@require_safe
def chip(request):
    """?c=<collection>&s=<scene>&lat=&lon=&half=&m=colour|ice  ->  the PNG, or 202 while it
    is being made, or 502 with the reason it could not be."""
    try:
        collection, scene = request.GET['c'], request.GET['s']
        lat, lon = _point(request.GET)
        half = float(request.GET.get('half') or 3000)
        mode = request.GET.get('m') or 'colour'
    except (KeyError, TypeError, ValueError):
        return _bad('c, s, lat and lon are required.')
    if mode not in CHIP_MODES:
        return _bad('Unknown chip mode.')
    if collection not in landsat.COLLECTIONS + (S2_COLLECTION, S1_COLLECTION) or not landsat.SCENE_RE.match(scene):
        return _bad('Unknown scene.')
    if not CHIP_HALF_RANGE[0] <= half <= CHIP_HALF_RANGE[1]:
        return _bad('Half-width out of range.')
    path = _chip_path(collection, scene, lat, lon, half, mode)
    if path.exists():
        resp = HttpResponse(path.read_bytes(), content_type='image/png')
        resp['Cache-Control'] = 'private, max-age=86400'
        try:
            resp['X-Chip-Valid'] = str(json.loads(path.with_suffix('.json').read_text())['valid'])
        except (OSError, ValueError, KeyError):
            pass
        return resp
    err = path.with_suffix('.err')
    if _fresh(err, ERR_FRESH_S):
        return JsonResponse({'ok': False, 'error': err.read_text()}, status=502)
    job = path.with_suffix('.job')
    with _lock:
        if path.name not in _inflight and not _fresh(job, JOB_FRESH_S):
            CHIP_DIR.mkdir(parents=True, exist_ok=True)
            job.touch()
            _inflight.add(path.name)
            _pool.submit(_chip_job, path, collection, scene, lat, lon, half, mode)
    return JsonResponse({'ok': True, 'pending': True}, status=202)


# --- the automatic first pass (bracket_survey.py) ----------------------------

SURVEY_FRESH_S = 7 * 86400


def _survey_folder(key):
    return CHIP_DIR / f'survey_{key}'


@inventory_editor_required
@require_POST
def survey(request):
    """Body: {"lat":, "lon":, "start":, "end":,
    "refine": ["YYYY-MM-DD", "YYYY-MM-DD"]?}. Starts the background pass (or
    the scoring of one interval) and returns its key; status is polled.
    start/end are the range the editor gave: where to read first, not a limit.
    The pass always covers the whole record, because the search may leave it."""
    from . import bracket_survey
    try:
        p = json.loads(request.body.decode('utf-8'))
        lat, lon = _point(p)
        start = datetime.date.fromisoformat(str(p['start'])[:10])
        end = datetime.date.fromisoformat(str(p['end'])[:10])
        m0, m1 = str(p.get('m0') or '0615'), str(p.get('m1') or '1005')
        if not (m0.isdigit() and m1.isdigit() and len(m0) == 4 and len(m1) == 4):
            raise ValueError
        refine = p.get('refine')
        if refine:
            refine = tuple(datetime.date.fromisoformat(str(d)[:10]).isoformat() for d in refine[:2])
    except (KeyError, TypeError, ValueError, UnicodeDecodeError):
        return _bad('lat, lon, start and end are required.')
    # v2: the scene list is the whole record; start/end are only the focus
    key = hashlib.sha1(f'v2|{lat}|{lon}|{start}|{end}'.encode()).hexdigest()[:16]
    folder = _survey_folder(key)
    status, job = folder / 'status.json', folder / '.job'
    if _fresh(job, 20 * 60):
        return JsonResponse({'ok': True, 'key': key, 'running': True})
    if refine and not (folder / 'ref.npy').exists():
        return _bad('Run the survey first.', status=409)
    if not refine and _fresh(status, SURVEY_FRESH_S):
        try:
            if json.loads(status.read_text()).get('state') == 'done':
                return JsonResponse({'ok': True, 'key': key, 'running': False})
        except ValueError:
            pass
    folder.mkdir(parents=True, exist_ok=True)
    job.touch()

    def work():
        try:
            cache = folder / 'scenes.json'
            if cache.exists():
                rows = json.loads(cache.read_text())
            else:
                today = datetime.date.today()
                rows = landsat.scenes(lon, lat, RECORD_START, today)
                rows += landsat.scene_rows(landsat.stac_search(S2_STAC + '/search', {
                    'collections': [S2_COLLECTION],
                    'intersects': {'type': 'Point', 'coordinates': [lon, lat]},
                    'datetime': f'{S2_FIRST}T00:00:00Z/{today}T23:59:59Z',
                    'limit': 500, 'fields': landsat._FIELDS}))
                cache.write_text(json.dumps(rows))
        except Exception as exc:                               # noqa: BLE001
            status.write_text(json.dumps({'state': 'error', 'message': f'scene search failed: {exc}'[:300]}))
            job.unlink(missing_ok=True)
            return
        bracket_survey.run(folder, lat, lon, rows, refine=refine,
                           focus=(start.isoformat(), end.isoformat()))

    threading.Thread(target=work, daemon=True, name=f'bracket-survey-{key}').start()
    return JsonResponse({'ok': True, 'key': key, 'running': True})


@inventory_editor_required
@require_safe
def survey_status(request):
    key = request.GET.get('key') or ''
    if not (len(key) == 16 and key.isalnum()):
        return _bad('Unknown survey.')
    status = _survey_folder(key) / 'status.json'
    if not status.exists():
        return JsonResponse({'ok': True, 'state': 'running', 'done': 0, 'total': 0,
                             'message': 'listing scenes', 'q': {}, 'suggestions': []})
    try:
        doc = json.loads(status.read_text())
    except ValueError:
        return JsonResponse({'ok': True, 'state': 'running', 'done': 0, 'total': 0,
                             'message': '', 'q': {}, 'suggestions': []})
    # a thread that died with its worker leaves "running" behind for good
    if doc.get('state') == 'running' and not _fresh(_survey_folder(key) / '.job', 20 * 60) \
            and not _fresh(status, 120):
        doc = {**doc, 'state': 'error', 'message': 'The survey stopped (server restart?). Find scenes again.'}
    return JsonResponse({'ok': True, **doc})


def bracket_note(pair):
    """["YYYY-MM-DD", "YYYY-MM-DD"] from the panel -> text for a layer's source
    note, so the pair is kept with either image. Anything else -> ''."""
    try:
        a, b = (datetime.date.fromisoformat(str(d)[:10]) for d in pair[:2])
    except (TypeError, ValueError):
        return ''
    return f' · event bracketed {a} to {b}'


# --- add a Landsat window to the map ----------------------------------------

@inventory_editor_required
@require_POST
def landsat_add(request):
    """Body: {"lat":, "lon":, "scene":, "collection":, "half":, "composite":,
    "title":}. The Landsat twin of trace_views.sentinel_add: the row comes
    back 'processing' and the usual status poll follows the bake. Public, for
    the same reason a Sentinel-2 window is: Landsat is in the public domain
    and the row is a rendering that can be rebuilt from its linkage."""
    from . import sentinel
    from .trace_views import SENTINEL_MAX_HALF_M, _row_json
    try:
        p = json.loads(request.body.decode('utf-8'))
        lat, lon = _point(p)
        scene, collection = str(p['scene']), str(p['collection'])
        half = float(p.get('half') or 6000)
    except (KeyError, TypeError, ValueError, UnicodeDecodeError):
        return _bad('lat, lon, scene and collection are required.')
    if not 500 <= half <= SENTINEL_MAX_HALF_M:
        return _bad(f'Half-width must be between 500 m and {SENTINEL_MAX_HALF_M:.0f} m.')
    radar = collection == S1_COLLECTION
    try:
        it = sentinel1.item(scene) if radar else landsat.item(collection, scene)
    except ValueError:
        return _bad('Unknown scene.')
    except Exception as exc:                                   # noqa: BLE001
        return _bad(f'Scene lookup failed: {exc}', status=502)
    if radar:
        note = bracket_note(p.get('bracket'))
        orbit = f" ({it['orbit']})" if it.get('orbit') else ''
        row = TraceRaster.objects.create(
            title=((p.get('title') or '').strip() or f"Sentinel-1 {it['date']}{orbit}")[:200],
            image_date=datetime.date.fromisoformat(it['date']), render='rgb',
            public=True, uploaded_by=request.user, status=TraceRaster.STATUS_PROCESSING,
            source_note=(f"Copernicus Sentinel-1 RTC · {it['scene']}{orbit} · VV, VH, VV−VH" + note)[:300],
            source_ref={'kind': S1_COLLECTION, 'scene': it['scene'], 'datetime': it['datetime'],
                        'centre': [lon, lat], 'half_m': half, 'orbit': it.get('orbit'),
                        'bands': sentinel1.band_names(it['assets']), 'assets': it['assets']})
        threading.Thread(target=sentinel.process, args=(row.pk,), daemon=True,
                         name=f'sentinel1-{row.pk}').start()
        return JsonResponse({'ok': True, 'id': row.pk, 'raster': _row_json(row)})
    bands, comp = landsat.bands_for(it['assets'], p.get('composite') or 'swir')
    if len(bands) < 3:
        return _bad('That scene is missing bands.')
    cc = it['cloud_cover']
    note = bracket_note(p.get('bracket'))
    title = (p.get('title') or '').strip() or landsat.title_for(it)
    row = TraceRaster.objects.create(
        title=title[:200], image_date=datetime.date.fromisoformat(it['date']),
        # the SWIR stack is three bands shown as they are; the baker's "rgb"
        render='nrg' if comp == 'nrg' else 'rgb',
        public=True, uploaded_by=request.user, status=TraceRaster.STATUS_PROCESSING,
        source_note=(f"USGS Landsat Collection 2 · {it['scene']}"
                     + (' · SWIR–NIR–red' if comp == 'swir' else '')
                     + (f' · cloud {cc:.0f}%' if cc is not None else '') + note)[:300],
        source_ref={'kind': collection, 'scene': it['scene'], 'datetime': it['datetime'],
                    'centre': [lon, lat], 'half_m': half, 'cloud_cover': cc,
                    'composite': comp, 'bands': bands,
                    'assets': {b: it['assets'][b] for b in bands}})
    threading.Thread(target=sentinel.process, args=(row.pk,), daemon=True,
                     name=f'landsat-{row.pk}').start()
    return JsonResponse({'ok': True, 'id': row.pk, 'raster': _row_json(row)})
