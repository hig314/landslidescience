"""Timelapse builds asked for from the map ("Create timelapse" on /glaciers/).

The container cannot build: no ffmpeg, no OpenCV, and the work disk is not
mounted. So a request is only a file in the shared data/ directory:

    data/glaciers/s1_jobs/<id>.json     written once here, then only by the worker
    data/glaciers/s1_jobs/<id>.cancel   written here, read by the worker
    data/glaciers/s1_jobs/worker.json   the worker's heartbeat

and tools/glaciers/s1_build/worker.py, running on the workstation, does the
rest (finds the passes, builds, cuts the tiles, installs them). States:
queued, running, done, failed, cancelled.

Editors only, and only where BUILD_ON: default on in dev, off in production,
which has no worker and no room for one.

THE SIZE LIMITS live here and ride to the page with the job list. The usual
hand-made frame is 70 km2 and the largest so far 252. The cost grows with the
area: working files (about 3 GB for each look direction at 250 km2) and
memory (about 2 GB per 100 km2 while the months are stacked).
"""
import json
import math
import os
import re
import secrets
import time
from pathlib import Path

from django.conf import settings
from django.http import HttpResponseNotFound, JsonResponse
from django.views.decorators.http import require_POST, require_safe

from inventory.auth import inventory_editor_required

from .videos import on_disk

BUILD_ON = os.environ.get('GLACIER_BUILD_ON', 'true' if settings.DEBUG else 'false').lower() == 'true'
JOB_DIR = Path(settings.BASE_DIR) / 'data' / 'glaciers' / 's1_jobs'
R = 6378137.0
MIN_KM = (5.0, 4.0)             # a smaller view is widened to this about its centre
LIMITS = {
    'warn_km2': 200,            # above: a warning, and a box to tick
    'max_km2': 400,             # above: refused
    'usual_km2': 70,
    'min_km': MIN_KM,
    'max_queue': 5,
    # minutes for one look direction = scenes * (a + b * km2) / 60 + c, measured on Amalia
    # (2026-12-26); the page shows it as a range up to `slow` times that, the archive's speed varying
    'est': {'scenes': 230, 'a': 0.1, 'b': 0.0072, 'c': 1.5, 'slow': 3},
    'gb_per_km2': 0.017,        # working files, one look direction
}
ACTIVE = ('queued', 'running')
_ID = re.compile(r'^\d{14}_[0-9a-f]{4}$')


def frame(bounds):
    """{lat, lon, w_km, h_km, km2, bounds} for a [w, s, e, n] view, or ValueError with a message."""
    try:
        w, s, e, n = (float(v) for v in bounds)
    except (TypeError, ValueError):
        raise ValueError('the view\'s bounds are missing')
    if not all(math.isfinite(v) for v in (w, s, e, n)) or e <= w or n <= s:
        raise ValueError('the view\'s bounds make no sense')
    if s < -84 or n > 84:
        raise ValueError('too close to the pole')
    turn = 360 * math.floor(((w + e) / 2 + 180) / 360)          # the map can be panned round the world
    w, e = w - turn, e - turn
    my = lambda la: R * math.log(math.tan(math.pi / 4 + math.radians(la) / 2))
    un = lambda y: math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)
    cx, cy = math.radians((w + e) / 2) * R, (my(s) + my(n)) / 2
    lat = un(cy); k = math.cos(math.radians(lat))
    wk = max(MIN_KM[0], math.radians(e - w) * R * k / 1000)
    hk = max(MIN_KM[1], (my(n) - my(s)) * k / 1000)
    dx, dy = wk * 500 / k, hk * 500 / k
    b = [math.degrees((cx - dx) / R), un(cy - dy), math.degrees((cx + dx) / R), un(cy + dy)]
    if b[0] < -180 or b[2] > 180:
        raise ValueError('the view crosses the 180° meridian, which the builder cannot do')
    return {'lat': round(lat, 5), 'lon': round((w + e) / 2, 5), 'w_km': round(wk, 2), 'h_km': round(hk, 2),
            'km2': round(wk * hk, 1), 'bounds': [round(v, 5) for v in b]}


def build_name(name, fr):
    """A directory-safe name nothing else has: the typed one, else the position."""
    s = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')[:32].strip('_')
    if not s:
        s = '%s%04d%s%05d' % ('s' if fr['lat'] < 0 else 'n', round(abs(fr['lat']) * 100),
                              'w' if fr['lon'] < 0 else 'e', round(abs(fr['lon']) * 100))
    return '%s_%s' % (s, secrets.token_hex(2))


def _read(p):
    try:
        return json.loads(p.read_text()) if on_disk(p) else None
    except (OSError, ValueError):
        return None


def jobs():
    """Every job, oldest first. A queued job with a cancel file is cancelled, worker or no worker."""
    out = []
    for p in sorted(JOB_DIR.glob('*.json')) if JOB_DIR.is_dir() else []:
        j = _read(p) if _ID.match(p.stem) else None
        if not j:
            continue
        if j['state'] in ACTIVE and (JOB_DIR / (p.stem + '.cancel')).exists():
            j['state'] = 'cancelled' if j['state'] == 'queued' else j['state']
            j['cancelling'] = True
        out.append(j)
    return out


def _payload():
    js = jobs()
    hb = _read(JOB_DIR / 'worker.json') or {}
    now = time.time()
    recent = [j for j in js if j['state'] not in ACTIVE and now - (j.get('ended') or j['created']) < 14 * 86400][-5:]
    return {'jobs': [j for j in js if j['state'] in ACTIVE] + recent[::-1],
            'worker': now - hb.get('t', 0) < 60, 'limits': LIMITS}


def _gate(view):
    """BUILD_ON, and an answer in JSON for an ended session (the decorator's redirect is for pages)."""
    def wrapped(request, *a, **k):
        if not BUILD_ON:
            return HttpResponseNotFound()
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'Your session has ended: sign in again.'}, status=401)
        return inventory_editor_required(view)(request, *a, **k)
    return wrapped


@_gate
@require_safe
def api_jobs(request):
    r = JsonResponse(_payload())
    r['Cache-Control'] = 'no-store'
    return r


@_gate
@require_POST
def api_create(request):
    bad = lambda m, **k: JsonResponse(dict({'error': m}, **k), status=400)
    try:
        d = json.loads(request.body)
        fr = frame(d.get('bounds'))
    except ValueError as e:
        return bad(str(e) if not isinstance(e, json.JSONDecodeError) else 'not JSON')
    except AttributeError:
        return bad('not JSON')
    if fr['km2'] > LIMITS['max_km2']:
        return bad('%.0f km² is too large: the limit is %d km². Zoom in.' % (fr['km2'], LIMITS['max_km2']))
    if fr['km2'] > LIMITS['warn_km2'] and d.get('big') is not True:
        return bad('%.0f km² is a large area: confirm it first.' % fr['km2'], confirm=True)
    active = [j for j in jobs() if j['state'] in ACTIVE]
    if len(active) >= LIMITS['max_queue']:
        return bad('%d builds are already waiting: let some finish first.' % len(active))
    for j in active:
        if all(abs(p - q) < 0.002 for p, q in zip(j['frame']['bounds'], fr['bounds'])):
            return bad('This view is already being built.')
    label = ' '.join(str(d.get('name') or '').split())[:80]
    jid = '%s_%s' % (time.strftime('%Y%m%d%H%M%S', time.gmtime()), secrets.token_hex(2))
    job = {'id': jid, 'state': 'queued', 'created': time.time(), 'by': request.user.get_username(), 'label': label,
           'name': build_name(label, fr), 'both': d.get('both') is not False, 'frame': fr,
           'stage': 'Waiting for the builder', 'progress': 0}
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    tmp = JOB_DIR / (jid + '.part')
    tmp.write_text(json.dumps(job, indent=1))
    tmp.rename(JOB_DIR / (jid + '.json'))
    return JsonResponse(dict(_payload(), created=jid))


@_gate
@require_POST
def api_cancel(request, jid):
    j = _read(JOB_DIR / (jid + '.json')) if _ID.match(jid) else None
    if not j:
        return JsonResponse({'error': 'no such build'}, status=404)
    if j['state'] in ACTIVE:
        (JOB_DIR / (jid + '.cancel')).touch()
    return JsonResponse(_payload())
