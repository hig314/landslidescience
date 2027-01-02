"""Inventory app views.

Ported from the Tethys landslides app's controllers.py. All public views (map,
methods, API endpoints, slug deep-links) are unauthenticated; only the admin
list and admin settings POST require staff.

The PostGIS database lives in the Tethys monitoring stack's `tethys_db`
container, reached over the shared `monitoring_internal` Docker network. We
use raw psycopg2 (not Django ORM) so no migrations are needed for landslide
data — Django doesn't need to know about these tables at all.
"""
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

import psycopg2
import psycopg2.pool
from django.conf import settings
from django.http import FileResponse, HttpResponse, HttpResponseNotFound, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from . import planet
from .derived import split_features as _split_features
from . import cache_stamp
from .auth import inventory_editor_required

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level response cache
# All landslide data is static between DB reloads, so we cache aggressively.
# The cache is populated on first request and lives for the worker lifetime.
# Restart the gunicorn workers to flush.
# ---------------------------------------------------------------------------
_cache = {}
# Stamp changes each time the worker starts (or data is reloaded).
# The home template embeds this into the page so JS can cache-bust API URLs.
_data_version = str(int(time.time()))


# The explorer's columnar payloads (table_data.py) are a projection of the
# whole landslides table, so *any* invalidation implies they are stale too.
# Dropped unconditionally rather than added to each caller's key list: there
# are a dozen call sites and one forgetting the key would serve an editor a
# silently out-of-date table. Rebuilding them after a settings-only
# invalidation costs one query.
_ALWAYS_INVALIDATE = ('table_public', 'table_editor')


# The polygons of one landslide as GeoJSON, each feature carrying its db id
# and role. Defined once because two callers need exactly the same answer:
# the edit form's preview map, and the live map's revise tool. Two copies
# would drift, and the drift would surface as an editor saving a polygon
# against the wrong row.
LANDSLIDE_POLYGONS_SQL = """
            SELECT json_build_object(
                'type', 'FeatureCollection',
                'features', COALESCE(json_agg(
                    json_build_object(
                        'type', 'Feature',
                        'geometry', ST_AsGeoJSON(p.geom, 15)::json,
                        'properties', json_build_object('db_id', p.id,
                                                        'role', p.role,
                                                        'is_primary', p.is_primary,
                                                        -- so the preview map colors polygons
                                                        -- by the same attributes as the main
                                                        -- map (ls_colors.js): type + creep +
                                                        -- age. landslide_class kept for ref.
                                                        'landslide_class', l.landslide_class,
                                                        'landslide_type', l.landslide_type,
                                                        'creep_behavior', l.creep_behavior,
                                                        'year_num', CASE
                                                            WHEN l.seismic_datetime IS NOT NULL THEN EXTRACT(YEAR FROM l.seismic_datetime)::int
                                                            WHEN l.year_text ~ '^[0-9]{4}$' THEN l.year_text::int
                                                            WHEN l.year_text ILIKE '%%holocene%%' THEN -1
                                                            WHEN l.year_text ILIKE '%%modern%%'   THEN 0
                                                            WHEN l.landslide_class LIKE '%%Holocene%%' THEN -1
                                                            WHEN l.landslide_class LIKE '%%Modern%%'   THEN 0
                                                            WHEN l.date_min IS NOT NULL THEN EXTRACT(YEAR FROM l.date_min)::int
                                                            ELSE NULL
                                                        END)
                    )
                ), '[]'::json)
            )::text
            FROM landslide_polygons p
            JOIN landslides l ON l.id = p.landslide_id
            WHERE p.landslide_id = %s
"""


def _invalidate(*keys):
    global _data_version, _stamp_seen
    for k in keys + _ALWAYS_INVALIDATE:
        _cache.pop(k, None)
    _data_version = str(int(time.time()))
    # Tell the OTHER workers (see cache_stamp.py); record the value so this
    # one does not clear itself again on its next request.
    _stamp_seen = cache_stamp.bump() or _stamp_seen


_stamp_seen = cache_stamp.current()


def _sync_cache_stamp():
    """Called by CacheStampMiddleware on every request: drop this process's
    cache if another process invalidated since we last looked."""
    global _data_version, _stamp_seen
    s = cache_stamp.current()
    if s != _stamp_seen:
        _cache.clear()
        _data_version = str(int(time.time()))
        _stamp_seen = s


# ---------------------------------------------------------------------------
# Activity-gradient class metadata
# ---------------------------------------------------------------------------
_SLOW_ACTIVE_ORDER = [
    'Slow Obvious creep',
    'Slow Patchy obvious creep',
]
_SLOW_OTHER_ORDER = [
    'Slow Subtle creep',
    'Slow Geomorph creep',
    'Small slow landslide',
]
_CAT_RECENT_ORDER = [
    'Catastrophic Obvious creep',
    'Catastrophic Patchy obvious creep',
    'Catastrophic Subtle creep',
    'Catastrophic Geomorph creep',
    'Catastrophic Cryptic',
]
_CAT_OTHER_ORDER = [
    'Catastrophic Modern',
    'Catastrophic Holocene',
    'Small catastrophic landslide',
]
# Palette — MUST stay in sync with ls_colors.js (DEFAULTS). Slow color = creep
# style; catastrophic color = age band; magenta = "incomplete" (missing the
# dimension display rests on). The two "Small …" legend rows render as a little
# row of dots (the styles members can take), not one color — see home.html.
_C_OBVIOUS    = '#f69fa1'   # slow obvious creep (red)
_C_SUBTLE     = '#faf075'   # slow subtle / patchy-obvious base (yellow)
_C_GEOMORPH   = '#d3e9cf'   # slow geomorph creep (green)
_C_RECENT     = '#2b368f'   # catastrophic ≥2012 (deep saturated blue)
_C_MODERN     = '#5479bd'   # catastrophic Modern (medium blue)
_C_HOLOCENE   = '#aecbe9'   # catastrophic Holocene (pale blue)
_C_INCOMPLETE = '#d11fa0'   # no creep (slow) / no age (catastrophic)
_C_PATCHY_DOT = '#d62728'   # red center over the yellow patchy-obvious dot

_SMALL_SLOW_SWATCH = [_C_OBVIOUS, _C_SUBTLE, _C_GEOMORPH]
_SMALL_CAT_SWATCH  = [_C_RECENT, _C_MODERN, _C_HOLOCENE]

_CLASS_COLOR = {
    'Slow Obvious creep':                _C_OBVIOUS,
    'Slow Patchy obvious creep':         _C_SUBTLE,   # yellow base; red center added in template
    'Slow Subtle creep':                 _C_SUBTLE,
    'Slow Geomorph creep':               _C_GEOMORPH,
    'Small slow landslide':              _C_GEOMORPH,  # row of dots in template
    'Catastrophic Cryptic':              _C_RECENT,
    'Small catastrophic landslide':      _C_MODERN,    # row of dots in template
    'Catastrophic Holocene':             _C_HOLOCENE,
    'Catastrophic Modern':               _C_MODERN,
    'Catastrophic Obvious creep':        _C_RECENT,
    'Catastrophic Patchy obvious creep': _C_RECENT,
    'Catastrophic Subtle creep':         _C_RECENT,
    'Catastrophic Geomorph creep':       _C_RECENT,
}
# Halo color for catastrophic landslides with precursory creep
_HALO_COLOR = {
    'Catastrophic Obvious creep':        _C_OBVIOUS,
    'Catastrophic Patchy obvious creep': _C_OBVIOUS,
    'Catastrophic Subtle creep':         _C_SUBTLE,
    'Catastrophic Geomorph creep':       _C_GEOMORPH,
}

# ---------------------------------------------------------------------------
# Connection pool
# ---------------------------------------------------------------------------
_pool = None
_pool_lock = threading.Lock()


def _get_pool():
    """One pool per process, created on first use. The creation is locked:
    under the threaded dev runserver two simultaneous first requests each
    built a pool, the second overwrote `_pool`, and the first request then
    returned its connection to a pool that never issued it -- psycopg2's
    "trying to put unkeyed connection" 500 (dev, 2026-09-13, seconds after a
    restart). gunicorn's sync workers are single-threaded, so prod never
    raced, but the same code must be safe under both."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = psycopg2.pool.ThreadedConnectionPool(
                    minconn=1,
                    maxconn=8,
                    host=os.environ.get("TETHYS_DB_HOST", "tethys_db"),
                    port=int(os.environ.get("TETHYS_DB_PORT", "5432")),
                    dbname=os.environ.get("LANDSLIDE_DB_NAME", "landslides"),
                    user=os.environ.get("TETHYS_DB_USERNAME", "tethys"),
                    password=os.environ.get("TETHYS_DB_PASSWORD", "tethys_pass"),
                )
    return _pool


def _get_conn(timeout=5.0):
    """A pooled connection, waiting up to `timeout` seconds for one to come
    free. psycopg2's pool raises "connection pool exhausted" the instant all
    `maxconn` are out; a page load fires several API requests at once, and
    under the threaded dev runserver that turned a busy moment into 500s.
    Views hold connections for milliseconds, so a brief wait is the right
    answer; a genuine leak still surfaces as the timeout."""
    pool = _get_pool()
    deadline = time.monotonic() + timeout
    while True:
        try:
            return pool.getconn()
        except psycopg2.pool.PoolError as exc:
            if 'exhausted' not in str(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def _put_conn(conn):
    """Return a connection to the pool. A connection the pool does not
    recognise (double return, or a stray from before a pool swap) is closed
    rather than raised on: by the time a view reaches its `finally`, its
    response is already decided, and pool bookkeeping must never turn that
    into a 500."""
    try:
        _get_pool().putconn(conn, close=bool(conn.closed))
    except psycopg2.pool.PoolError:
        try:
            conn.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Slug deep-links: /inventory/<slug>/  -> 302 to home with map+id hash.
# Slug map cached for the worker lifetime; rebuilt on worker restart.
# ---------------------------------------------------------------------------
_SLUG_NON_ALNUM_RE = re.compile(r'[^A-Za-z0-9]+')

# Reserved tokens that resolve to existing routes — slugs collapsing to these
# never resolve as deep-links even if a future name happens to slugify to one.
_RESERVED_SLUGS = {'api', 'admin', 'methods', 'static', 'accounts',
                   'table', 'archive', 'rules', 'manage', 'export',
                   'howto', 'naming', 'preview', 'login', 'logout', ''}

# Constant target zoom for slug deep-links — at AK latitudes, ~10 km wide.
# Overridden per-landslide by a stored default_map_view (see below).
_SLUG_ZOOM = 13

# Per-landslide curated default view (landslides.default_map_view, added by
# migrate_default_view): a URL-hash view-state string with no leading '#' —
#     map=<zoom>/<lat>/<lon>&base=<id>[&swipe=<id>&sx=<pct>][&ov=…][&tab=…][&an=…]
#     [&li=…][&ext=…][&im=…][&ref=…]   (the grammar is specified once, above
#     parseHashState in map.js; ov/li/ext/im/ref may be present and EMPTY,
#     which means "none of these" rather than "leave alone")
# Set by editors from the map's detail panel; consumed by slug deep-links and
# snapshot slug stubs. Conservative charset because the value is emitted into
# a redirect Location header and a snapshot HTML attribute — anything that
# fails validation is ignored in favor of the centroid fallback. Comma is a
# RFC 3986 sub-delim (legal in a fragment) — the ov=/an= params comma-join
# their lists.
_VIEW_STATE_RE = re.compile(r'^[A-Za-z0-9_.\-/&=~%,]+$')


def valid_view_state(v):
    return bool(v) and bool(_VIEW_STATE_RE.match(v)) and 'map=' in v


# A default view is served to every visitor (slug redirects, permalinks,
# snapshots), but it may name layers only some of them can see: an admin-only
# QMS basemap, a gated lidar survey, an editor-only upload. It is stored as the
# editor set it (Hig, 2026-10-30: refusing such a view was wrong when the layer
# was nowhere near the frame), and each visitor is served it minus what they
# may not see (`view_state_for_user`). The editor is warned only about the
# restricted layers inside the frame; that test needs the viewport, so it is
# the client's, from the list `view_state_private_layers` returns.
_VIEW_BASE_RE = re.compile(r'(?:^|&)(base|swipe)=([^&]*)')
_VIEW_LI_RE = re.compile(r'(?:^|&)li=([^&]*)')
_VIEW_IM_RE = re.compile(r'(?:^|&)im=([^&]*)')


def _public_lidar_ids():
    """Survey ids in the PUBLIC lidar catalog (gated surveys are not in it)."""
    from landslidescience.lidar_serve import LIDAR_DIR
    try:
        fc = json.loads((LIDAR_DIR / 'catalog.geojson').read_text())
    except (OSError, ValueError):
        return set()
    return {f.get('properties', {}).get('id') for f in fc.get('features', [])}


def view_state_private_layers(v):
    """Layers in a view-state string that not every visitor can see.

    One dict per layer: `kind` (base | swipe | lidar | imagery), `id` (as
    written in the string), `who` -- who CAN see it: 'restricted' (data users
    and editors), 'editors', 'owner' (superusers), or 'nobody' (a browser-local QMS layer, a layer
    that no longer exists) -- and `why`, a phrase for the editor. Empty list =
    everyone sees the whole view."""
    from .models import QmsLayer
    out = []
    for key, bid in _VIEW_BASE_RE.findall(v or ''):
        if bid.startswith('qms-'):
            out.append({'kind': key, 'id': bid, 'who': 'nobody',
                        'why': f'"{bid}" is a browser-local QMS layer'})
        elif bid.startswith('qmsshared-'):
            try:
                qid = int(bid.split('-', 1)[1])
            except ValueError:
                out.append({'kind': key, 'id': bid, 'who': 'nobody',
                            'why': f'bad layer id "{bid}"'})
                continue
            lay = QmsLayer.objects.filter(qms_id=qid).first()
            if lay is None:
                out.append({'kind': key, 'id': bid, 'who': 'nobody',
                            'why': f'QMS layer #{qid} is no longer shared'})
            elif not lay.public:
                out.append({'kind': key, 'id': bid, 'who': 'editors',
                            'why': f'"{lay.name}" is shared with data admins only'})
    m = _VIEW_LI_RE.search(v or '')
    if m and m.group(1):
        from landslidescience.lidar_serve import gated_ids, owner_only_ids
        public_ids, gated = _public_lidar_ids(), gated_ids()
        owner_only = owner_only_ids()
        for ent in m.group(1).split(','):
            lid = ent.split('.', 1)[0]
            if lid and lid not in public_ids:
                if lid in gated:
                    out.append({'kind': 'lidar', 'id': lid,
                                'who': 'owner' if lid in owner_only else 'restricted',
                                'why': f'lidar "{lid}" is restricted'})
                else:
                    out.append({'kind': 'lidar', 'id': lid, 'who': 'nobody',
                                'why': f'lidar "{lid}" is not in the catalog'})
    # Imagery overlays. An uploaded scene is usually licensed and is served to
    # editors only. A Sentinel-2 window is openly licensed and public, so it is
    # exactly what a default view should be able to open on.
    m = _VIEW_IM_RE.search(v or '')
    if m and m.group(1):
        from .models import TraceRaster
        want = []
        for ent in m.group(1).split(','):
            head = ent.split('.', 1)[0]
            if head.isdigit():
                want.append(int(head))
        if want:
            rows = {r.pk: r for r in TraceRaster.objects.filter(pk__in=want)}
            for pk in want:
                r = rows.get(pk)
                if r is None:
                    out.append({'kind': 'imagery', 'id': str(pk), 'who': 'nobody',
                                'why': f'imagery #{pk} no longer exists'})
                elif not r.public:
                    out.append({'kind': 'imagery', 'id': str(pk), 'who': 'editors',
                                'why': f'imagery "{r.title}" is an editor-only upload'})
    return out


def _may_see(who, user):
    from .auth import can_view_restricted, is_inventory_editor
    if who == 'restricted':
        return can_view_restricted(user)
    if who == 'editors':
        return is_inventory_editor(user)
    if who == 'owner':
        return user.is_superuser
    return False


def view_state_for_user(v, user):
    """The stored view as this user should receive it: lidar and imagery
    entries they may not see are dropped from `li=`/`im=` (a gated survey's
    id is not public, so it must not reach them even unused). An unseeable
    `base=`/`swipe=` is left for the client to ignore: the map keeps its
    current basemap, or opens no wiper. A list left empty stays present and
    empty, which still means "none of these"."""
    if not v:
        return v
    hidden = {(p['kind'], p['id']) for p in view_state_private_layers(v)
              if p['kind'] in ('lidar', 'imagery') and not _may_see(p['who'], user)}
    if not hidden:
        return v
    parts = []
    for part in v.split('&'):
        key, eq, val = part.partition('=')
        if eq and key in ('li', 'im') and val:
            kind = 'lidar' if key == 'li' else 'imagery'
            val = ','.join(e for e in val.split(',')
                           if (kind, e.split('.', 1)[0]) not in hidden)
            part = key + '=' + val
        parts.append(part)
    return '&'.join(parts)


def _slugify(name):
    return _SLUG_NON_ALNUM_RE.sub('-', name).strip('-').lower()


# ---------------------------------------------------------------------------
# ESRI Wayback historical-imagery links.
#
# ESRI replaced the old hash format that framed a view by bounding box
#     .../wayback/#ext=<lonW>,<latS>,<lonE>,<latN>[&active=<release>]
# with a center+zoom format
#     .../wayback/#mapCenter=<lon>%2C<lat>%2C<zoom>&mode=explore[&active=<release>]
# The new app ignores #ext=, so legacy links open to the whole world. Both the
# auto-seeded suggestions below and the stored inventory links are generated /
# normalized through these helpers. `active` is the Wayback release id (which
# historical capture is shown) and is preserved verbatim when present.
# ---------------------------------------------------------------------------

# Default zoom for a freshly-seeded suggestion: ~1.5 km wide at AK latitudes,
# matching the framing the old #ext= seed used (half_m = 750 m).
_WAYBACK_SEED_ZOOM = 16


def _wayback_zoom_for_bbox(lon_w, lat_s, lon_e, lat_n):
    """Slippy-map zoom that frames a lon/lat bounding box in the Wayback app.
    Picks the zoom at which the box fits a reference viewport in both axes."""
    import math
    lat_mid = (lat_s + lat_n) / 2.0
    cos_lat = max(0.01, math.cos(math.radians(lat_mid)))
    # Reference viewport (px) used to translate an extent into a zoom level.
    vw, vh = 1280.0, 900.0
    # metres-per-pixel at zoom z is 156543.034 * cos(lat) / 2**z; solve for the
    # largest z whose pixel size still spans each edge inside the viewport.
    z_lon = math.log2(156543.03392 * vw / (max(1e-9, abs(lon_e - lon_w)) * 111320.0))
    z_lat = math.log2(156543.03392 * cos_lat * vh
                      / (max(1e-9, abs(lat_n - lat_s)) * 111320.0))
    return max(10, min(19, int(round(min(z_lon, z_lat)))))


def _wayback_url(lon, lat, zoom=_WAYBACK_SEED_ZOOM, active=None, mode='explore',
                 extra=None):
    """Build a current-format ESRI Wayback URL centered on lon/lat."""
    from urllib.parse import quote
    parts = [f"mapCenter={quote(f'{lon:.5f},{lat:.5f},{int(round(zoom))}')}"]
    if mode:
        parts.append(f"mode={mode}")
    if active not in (None, ''):
        parts.append(f"active={active}")
    for k, v in (extra or []):
        parts.append(f"{k}={quote(v)}" if v != '' else k)
    return "https://livingatlas.arcgis.com/wayback/#" + "&".join(parts)


def _convert_wayback_ext_url(url):
    """Convert a legacy bbox Wayback URL to the current #mapCenter= form,
    preserving any `active` release and other hash params. Handles `ext` at any
    position in the hash (#ext=..., #active=N&ext=...). Returns (url, changed);
    already-converted (has mapCenter) / non-ext / unparseable URLs come back
    unchanged."""
    from urllib.parse import parse_qsl
    frag = url.partition('#')[2] if url else ''
    if 'ext=' not in frag:
        return url, False
    pairs = parse_qsl(frag, keep_blank_values=True)
    keys = {k for k, _ in pairs}
    ext = next((v for k, v in pairs if k == 'ext'), None)
    if not ext or 'mapCenter' in keys:
        # No bbox to convert, or the hash already carries a center the app reads.
        return url, False
    try:
        lon_w, lat_s, lon_e, lat_n = (float(x) for x in ext.split(','))
    except ValueError:
        return url, False
    active = next((v for k, v in pairs if k == 'active'), None)
    mode = next((v for k, v in pairs if k == 'mode'), None) or 'explore'
    extra = [(k, v) for k, v in pairs if k not in ('ext', 'active', 'mode')]
    new = _wayback_url((lon_w + lon_e) / 2.0, (lat_s + lat_n) / 2.0,
                       _wayback_zoom_for_bbox(lon_w, lat_s, lon_e, lat_n),
                       active=active, mode=mode, extra=extra)
    return new, (new != url)


def _imagery_suggestions(lat, lon):
    """Pre-built imagery-browser URLs centered on a landslide's centroid, to
    seed the esri_wayback_link / google_images_link fields. The editor opens
    one, pans/zooms to frame the landslide, then copies the final URL back into
    the field. Formats match what's already in the inventory (ESRI Wayback
    #mapCenter center+zoom; Google Maps satellite @lat,lon,<alt>m)."""
    if lat is None or lon is None:
        return {}
    opera = (f"https://displacement.asf.alaska.edu/#/?dispOverview=VEL&zoom=14.5"
             f"&center={lon:.4f},{lat:.4f}&flightDirs=")
    return {
        'esri_wayback_link':  _wayback_url(lon, lat),
        'google_images_link': f"https://www.google.com/maps/@{lat:.6f},{lon:.6f},1500m/data=!3m1!1e3",
        'opera_asc':  opera + 'ASCENDING',
        'opera_desc': opera + 'DESCENDING',
        'topoview':   f"https://ngmdb.usgs.gov/topoview/viewer/#13/{lat:.4f}/{lon:.4f}",
    }


def public_landslide_filter(alias='l'):
    """SQL predicate for the publicly/active-visible landslides: reviewed
    (inducted) and not deprecated (superseded). Applied to every public surface
    — home counts, features/polygons APIs, chart data, slug map, snapshot — so
    pending uploads and superseded originals never leak to the public map.
    Keep all public queries in sync via this one helper.
    """
    a = (alias + '.') if alias else ''
    return f"{a}reviewed_at IS NOT NULL AND {a}deprecated_at IS NULL"


def _slug_map():
    if 'slug_map' in _cache:
        return _cache['slug_map']
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT id, unique_name FROM landslides l "
                    f"WHERE {public_landslide_filter('l')} ORDER BY id")
        rows = cur.fetchall()
        conn.rollback()
    finally:
        _put_conn(conn)
    smap = {}
    inv = {}
    for id_, name in rows:
        s = _slugify(name)
        if not s:
            continue
        # Earliest id keeps the bare slug; collisions get -<id> appended
        if s in smap:
            s = '{}-{}'.format(s, id_)
        smap[s] = id_
        inv[id_] = s
    _cache['slug_map'] = smap
    _cache['slug_for_id'] = inv
    return smap


def _slug_for_id(landslide_id):
    if 'slug_for_id' not in _cache:
        _slug_map()  # populates both caches
    return _cache['slug_for_id'].get(landslide_id)


def slug_redirect(request, slug):
    slug = slug.lower()
    if slug in _RESERVED_SLUGS:
        return redirect('/inventory/')
    landslide_id = _slug_map().get(slug)
    if not landslide_id:
        return redirect('/inventory/')
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT centroid_lon, centroid_lat, default_map_view "
            "FROM landslides WHERE id = %s",
            (landslide_id,),
        )
        row = cur.fetchone()
        conn.rollback()
    finally:
        _put_conn(conn)
    if not row:
        return redirect('/inventory/#id={}'.format(landslide_id))
    lon, lat, dview = row
    dview = (dview or '').strip()
    if valid_view_state(dview):
        dview = view_state_for_user(dview, request.user)
        return redirect('/inventory/#{}&id={}'.format(dview, landslide_id))
    if lon is None:
        return redirect('/inventory/#id={}'.format(landslide_id))
    return redirect(
        '/inventory/#map={zoom}/{lat:.4f}/{lon:.4f}&id={id}'.format(
            zoom=_SLUG_ZOOM, lat=lat, lon=lon, id=landslide_id,
        )
    )


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------

def _home_counts(subset):
    """Compute (class_counts, unclassified_count) for the sidebar.

    subset: slug of a subset to filter by, or None for the full inventory.
    The unfiltered case is cached for the worker lifetime (hot path);
    filtered cases hit the DB each time (rare).
    """
    if (subset is None and 'home_counts' in _cache and 'unclassified_count' in _cache
            and 'flagged_count' in _cache):
        return _cache['home_counts'], _cache['unclassified_count'], _cache['flagged_count']

    join = ""
    where_class = [public_landslide_filter('l'), "l.landslide_class IS NOT NULL", "l.landslide_class != ''"]
    where_null  = [public_landslide_filter('l'), "(l.landslide_class IS NULL OR l.landslide_class = '')"]
    where_flag  = [public_landslide_filter('l'), "l.flagged"]
    params      = []
    if subset:
        join = ("JOIN landslide_subsets lps ON lps.landslide_id = l.id "
                "JOIN subsets s ON s.id = lps.subset_id")
        where_class.append("s.slug = %s")
        where_null.append("s.slug = %s")
        where_flag.append("s.slug = %s")
        params.append(subset)

    counts_sql = f"""
        SELECT l.landslide_type, l.landslide_class, COUNT(*) AS cnt
        FROM landslides l {join}
        WHERE {' AND '.join(where_class)}
        GROUP BY l.landslide_type, l.landslide_class
        ORDER BY l.landslide_type, cnt DESC
    """
    null_sql = f"SELECT COUNT(*) FROM landslides l {join} WHERE {' AND '.join(where_null)}"
    flag_sql = f"SELECT COUNT(*) FROM landslides l {join} WHERE {' AND '.join(where_flag)}"

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(counts_sql, params)
        counts = {(r[0], r[1]): r[2] for r in cur.fetchall()}
        cur.execute(null_sql, params)
        unclassified = cur.fetchone()[0]
        cur.execute(flag_sql, params)
        flagged = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)

    if subset is None:
        _cache['home_counts']        = counts
        _cache['unclassified_count'] = unclassified
        _cache['flagged_count']      = flagged
    return counts, unclassified, flagged


def home(request):
    # The sidebar's class checkboxes show member counts. When the page is
    # accessed with ?subset=<slug>, the counts reflect just that subset's
    # members so users see what's actually visible after filtering. The
    # unfiltered case is hot and cached; the filtered case is rare (mostly
    # exercised by snapshot builds) so we don't cache it.
    subset = (request.GET.get('subset') or '').strip() or None
    # Embed mode (?embed=1; docs/MAP_UI.md): the one response of this site's
    # map that may be framed. It is rendered as a signed-out visitor whoever
    # is signed in (a deck is projected and published; a frame on the same
    # site would carry the editor's session), which the context processors
    # and the template then follow without knowing about embeds.
    embed = request.GET.get('embed') == '1'
    if embed:
        from django.contrib.auth.models import AnonymousUser
        request.user = AnonymousUser()
    counts, unclassified, flagged = _home_counts(subset)

    def make_class_list(type_key, order):
        # Always include every known class — count=0 entries render as a
        # disabled checkbox so future data gaps are visible rather than hidden.
        return [(cls,
                 counts.get((type_key, cls), 0),
                 _CLASS_COLOR.get(cls, '#888'),
                 _HALO_COLOR.get(cls))
                for cls in order]

    resp = render(request, "inventory/home.html", {
        "embed":              embed,
        "slow_active":        make_class_list('slow', _SLOW_ACTIVE_ORDER),
        "slow_other":         make_class_list('slow', _SLOW_OTHER_ORDER),
        "cat_recent":         make_class_list('catastrophic', _CAT_RECENT_ORDER),
        "cat_other":          make_class_list('catastrophic', _CAT_OTHER_ORDER),
        "unclassified_count": unclassified,
        "flagged_count":      flagged,
        "data_version":       _data_version,
        # Legend swatches for the two size-only "Small …" rows (members vary in
        # color) + the patchy-obvious red center + the "incomplete" magenta.
        "small_slow_swatch":  _SMALL_SLOW_SWATCH,
        "small_cat_swatch":   _SMALL_CAT_SWATCH,
        "patchy_center":      _C_PATCHY_DOT,
        "incomplete_color":   _C_INCOMPLETE,
        # The three-way feature filter mirrors the edit form's picker: every
        # value in the vocabulary, grouped by which type it applies to.
        "feature_groups":     _feature_filter_groups(),
        # The Inventory tab's "Showing" switch: our records, or one of the
        # mirrored outside inventories (external.py `explore`; ext_explore.js).
        "explore_sources":    _explore_sources(),
    })
    if embed:
        resp.xframe_options_exempt = True
        resp['Content-Security-Policy'] = 'frame-ancestors ' + settings.EMBED_FRAME_ANCESTORS
    return resp


def _explore_sources():
    from . import external
    return [{'id': sid, 'label': f"{s['short']}: {s['title']}"}
            for sid, s in external.SOURCES.items() if s.get('explore')]


def _feature_filter_groups():
    vocab = _value_vocab('features')
    groups = [('catastrophic', 'Catastrophic'), ('slow', 'Slow'), ('both', 'Either type')]
    out = []
    for key, title in groups:
        items = [v for v in vocab if v['applies'] == key]
        if items:
            out.append({'key': key, 'title': title, 'items': items})
    return out


def methods(request):
    return render(request, "inventory/methods.html")


def methods_global(request):
    return render(request, "inventory/methods_global.html")


def methods_slope_demand(request, name='index.html'):
    """tools/terrain/slope_demand/methods/: index.html, data.js, figures.js and audit/*.png|json (the URL pattern allows no other name)."""
    from django.http import FileResponse, Http404
    p = Path(settings.BASE_DIR) / 'tools' / 'terrain' / 'slope_demand' / 'methods' / name
    if not p.is_file():
        raise Http404
    return FileResponse(open(p, 'rb'), content_type={'html': 'text/html; charset=utf-8', 'js': 'application/javascript; charset=utf-8', 'png': 'image/png', 'json': 'application/json'}[name.rsplit('.', 1)[1]])


def howto(request):
    # Public page; the admin section inside the template is gated on the
    # is_inventory_editor context-processor flag.
    return render(request, "inventory/howto.html")


def naming(request):
    return render(request, "inventory/naming.html")


# ---------------------------------------------------------------------------
# GeoJSON API
# ---------------------------------------------------------------------------

# Landslide-level properties consumed by the shared MapLibre filter (`buildFilter`
# in map.js). SINGLE SOURCE OF TRUTH: spliced into BOTH api_features (centroid
# points) and api_polygons so one filter expression hides/shows points and
# polygons identically. Add a filterable field here ONCE — never hand-mirror it
# into just one query: a property absent from the other source silently drops
# every feature there whenever that filter is active (exactly how `flagged`
# regressed for polygons). Both queries alias the landslides table as `l`; the
# `%%` escapes survive psycopg2 parameter substitution.
_FILTER_PROPS_SQL = """
                        'volume_preferred', l.volume_preferred,
                        'area_src', CASE WHEN l.landslide_type = 'slow'
                                         THEN l.area_body ELSE l.area_source END,
                        'area_dep', CASE WHEN l.landslide_type = 'catastrophic'
                                         THEN l.area_deposit ELSE NULL END,
                        -- Age band for the map (catastrophic color) + age slider.
                        -- Mirrors derived._resolve_event_era so SMALL catastrophic
                        -- records (whose landslide_class is "Small …", carrying no
                        -- era token) still resolve their age from year_text/seismic.
                        'year_num', CASE
                            WHEN l.seismic_datetime IS NOT NULL THEN EXTRACT(YEAR FROM l.seismic_datetime)::int
                            WHEN l.year_text ~ '^[0-9]{4}$' THEN l.year_text::int
                            WHEN l.year_text ILIKE '%%holocene%%' THEN -1
                            WHEN l.year_text ILIKE '%%modern%%'   THEN 0
                            WHEN l.landslide_class LIKE '%%Holocene%%' THEN -1
                            WHEN l.landslide_class LIKE '%%Modern%%'   THEN 0
                            WHEN l.date_min IS NOT NULL THEN EXTRACT(YEAR FROM l.date_min)::int
                            ELSE NULL
                        END,
                        'stream_damming',              l.stream_damming,
                        'has_site_specific_volume',   (l.volume_site_specific IS NOT NULL),
                        'has_seismic',                (l.seismic_datetime IS NOT NULL),
                        'has_time_bracket',           (l.date_min IS NOT NULL AND l.date_max IS NOT NULL),
                        'flagged',                     COALESCE(l.flagged, false),
                        -- Landslide features as a JSON array of values, for the
                        -- three-way feature filter (must / neutral / exclude).
                        'features', COALESCE((SELECT json_agg(btrim(x))
                                              FROM unnest(string_to_array(l.features, ',')) x
                                              WHERE btrim(x) <> ''), '[]'::json)"""

def api_features(request):
    """
    Return all landslide centroids as GeoJSON.
    Filters: ?type=slow|catastrophic  ?subset=Kim|Schaefer|Alaska  ?class=...
    The unfiltered response (no query params) is cached in memory.
    """
    # Serve from cache for the common unfiltered case
    if not request.GET and 'features' in _cache:
        resp = HttpResponse(_cache['features'], content_type='application/json')
        resp['Cache-Control'] = 'no-cache'
        return resp

    conditions = [public_landslide_filter('l')]
    params = []

    ls_type = request.GET.get("type")
    if ls_type in ("slow", "catastrophic"):
        conditions.append("l.landslide_type = %s")
        params.append(ls_type)

    # ?subset=<slug> filters via the N:M join table. The legacy
    # inventory_subset text column is no longer the source of truth.
    subset = request.GET.get("subset")
    if subset:
        conditions.append("""EXISTS (
            SELECT 1 FROM landslide_subsets lps
            JOIN subsets s ON s.id = lps.subset_id
            WHERE lps.landslide_id = l.id AND s.slug = %s
        )""")
        params.append(subset)

    ls_class = request.GET.get("class")
    if ls_class:
        conditions.append("l.landslide_class = %s")
        params.append(ls_class)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    sql = f"""
        SELECT json_build_object(
            'type', 'FeatureCollection',
            'features', COALESCE(json_agg(
                json_build_object(
                    'type', 'Feature',
                    'id', l.id,
                    'geometry', CASE WHEN l.centroid_lat IS NOT NULL AND l.centroid_lon IS NOT NULL
                                     THEN json_build_object(
                                            'type', 'Point',
                                            'coordinates', json_build_array(l.centroid_lon, l.centroid_lat))
                                     ELSE NULL END,
                    'properties', json_build_object(
                        'id', l.id,
                        'unique_name', l.unique_name,
                        'landslide_type', l.landslide_type,
                        'landslide_class', l.landslide_class,
                        'subsets', COALESCE(
                            (SELECT json_agg(s.slug ORDER BY s.slug)
                             FROM landslide_subsets lps
                             JOIN subsets s ON s.id = lps.subset_id
                             WHERE lps.landslide_id = l.id),
                            '[]'::json),
                        'description', l.description,
                        'volume_method', l.volume_method,
                        'display_area', COALESCE(l.area_body, l.area_deposit),
                        -- display-only extras (labels / info-box); not filter inputs
                        'flag_reason',  l.flag_reason,
                        'owner',        l.owner,
                        'noted_by',     l.noted_by,
                        'year_text',    l.year_text,
                        'creep_behavior', l.creep_behavior,
                        'size_inclusion', l.size_inclusion,   -- drives dot size (full vs half)
                        -- shared filter properties (mirror of api_polygons) →
                        {_FILTER_PROPS_SQL}
                    )
                )
            ), '[]'::json)
        )
        FROM landslides l
        {where}
    """

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)

    body = json.dumps(result)
    if not request.GET:
        _cache['features'] = body
    resp = HttpResponse(body, content_type='application/json')
    resp['Cache-Control'] = 'no-cache'
    return resp


def api_survey_circles(request):
    """Full FeatureCollection of survey circles (525 multipolygons).

    Independent of landslide tables. Cached in memory; cache invalidates
    only on rebuild.
    """
    if 'survey_circles' in _cache:
        resp = HttpResponse(_cache['survey_circles'], content_type='application/json')
        resp['Cache-Control'] = 'no-cache'
        return resp
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT json_build_object(
                'type', 'FeatureCollection',
                'features', COALESCE(json_agg(
                    json_build_object(
                        'type', 'Feature',
                        'id',   sc.id,
                        'geometry', ST_AsGeoJSON(sc.geom)::json,
                        'properties', json_build_object(
                            'id',                  sc.id,
                            'reviewed',            sc.reviewed,
                            'notes',               sc.notes,
                            'recent_catastrophic', sc.recent_catastrophic,
                            'obvious_creep',       sc.obvious_creep,
                            'update_total',        sc.update_total
                        )
                    )
                ), '[]'::json)
            )
            FROM survey_circles sc
        """)
        body = json.dumps(cur.fetchone()[0])
        conn.rollback()
    finally:
        _put_conn(conn)
    _cache['survey_circles'] = body
    resp = HttpResponse(body, content_type='application/json')
    resp['Cache-Control'] = 'no-cache'
    return resp


def api_polygons(request):
    """
    Return landslide polygons intersecting a bounding box.
    Required: ?bbox=minLon,minLat,maxLon,maxLat
    Optional: ?type=slow|catastrophic
    """
    bbox_str = request.GET.get("bbox", "")
    try:
        min_lon, min_lat, max_lon, max_lat = [float(v) for v in bbox_str.split(",")]
    except (ValueError, AttributeError):
        return JsonResponse({"error": "bbox required: minLon,minLat,maxLon,maxLat"}, status=400)

    conditions = ["ST_Intersects(p.geom, ST_MakeEnvelope(%s, %s, %s, %s, 4326))",
                  public_landslide_filter('l')]
    params = [min_lon, min_lat, max_lon, max_lat]

    ls_type = request.GET.get("type")
    if ls_type in ("slow", "catastrophic"):
        conditions.append("l.landslide_type = %s")
        params.append(ls_type)

    where = "WHERE " + " AND ".join(conditions)

    sql = f"""
        SELECT json_build_object(
            'type', 'FeatureCollection',
            'features', COALESCE(json_agg(
                json_build_object(
                    'type', 'Feature',
                    'id', p.id,
                    'geometry', ST_AsGeoJSON(p.geom)::json,
                    'properties', json_build_object(
                        'landslide_id', p.landslide_id,
                        'unique_name', l.unique_name,
                        'landslide_type', l.landslide_type,
                        'landslide_class', l.landslide_class,
                        'creep_behavior', l.creep_behavior,   -- polygon fill = creep (slow) / age (cat)
                        'role', p.role,
                        'area', p.area,
                        'thickness', p.thickness,
                        'polygon_volume', p.polygon_volume,
                        -- shared filter properties (same fragment as api_features)
                        -- so one map filter hides/shows points and polygons
                        -- identically. n10/lw are merged client-side (by
                        -- landslide_id), as for points.
                        {_FILTER_PROPS_SQL}
                    )
                )
            ), '[]'::json)
        )
        FROM landslide_polygons p
        JOIN landslides l ON l.id = p.landslide_id
        {where}
    """

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)

    return HttpResponse(json.dumps(result), content_type="application/json")


@inventory_editor_required
@require_safe
def api_provisional(request):
    """Editor-only: pending (provisional) landslides — not yet reviewed, hidden
    from the public map. Returned so editors can see what they've added while
    mapping a series (rendered in a distinct colour). Points sit at the centroid
    (falling back to the polygon union for records the cascade hasn't run on)."""
    sql = """
        SELECT json_build_object(
            'points', json_build_object('type', 'FeatureCollection', 'features', (
                SELECT COALESCE(json_agg(json_build_object(
                    'type', 'Feature',
                    'geometry', json_build_object('type', 'Point',
                        'coordinates', json_build_array(pt_lon, pt_lat)),
                    'properties', json_build_object('id', id, 'unique_name', unique_name,
                                                    'landslide_type', landslide_type)
                )), '[]'::json)
                FROM (
                    SELECT l.id, l.unique_name, l.landslide_type,
                           COALESCE(l.centroid_lon, ST_X(ST_Centroid(ST_Collect(p.geom)))) AS pt_lon,
                           COALESCE(l.centroid_lat, ST_Y(ST_Centroid(ST_Collect(p.geom)))) AS pt_lat
                    FROM landslides l LEFT JOIN landslide_polygons p ON p.landslide_id = l.id
                    WHERE l.reviewed_at IS NULL AND l.deprecated_at IS NULL
                    GROUP BY l.id
                ) s WHERE pt_lon IS NOT NULL
            )),
            'polygons', json_build_object('type', 'FeatureCollection', 'features', (
                SELECT COALESCE(json_agg(json_build_object(
                    'type', 'Feature',
                    'geometry', ST_AsGeoJSON(p.geom)::json,
                    'properties', json_build_object('landslide_id', p.landslide_id,
                                                    'unique_name', l.unique_name, 'role', p.role)
                )), '[]'::json)
                FROM landslide_polygons p JOIN landslides l ON l.id = p.landslide_id
                WHERE l.reviewed_at IS NULL AND l.deprecated_at IS NULL
            ))
        )
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        result = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)
    resp = HttpResponse(json.dumps(result), content_type="application/json")
    resp['Cache-Control'] = 'no-store'   # editor-specific + changes as they map
    return resp


def api_detail(request, landslide_id):
    """Return full attributes for a single landslide as JSON.

    Computes per-landslide OPERA InSAR display links from the same centroid
    used for the map marker (slow=body; catastrophic=source, deposit fallback).
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT row_to_json(l)
            FROM (
                SELECT ls.*,
                    (SELECT COALESCE(json_agg(s.slug ORDER BY s.slug), '[]'::json)
                     FROM landslide_subsets lps
                     JOIN subsets s ON s.id = lps.subset_id
                     WHERE lps.landslide_id = ls.id
                    ) AS subsets,
                    (SELECT json_agg(json_build_object(
                        'id', p.id,
                        'role', p.role,
                        'is_primary', p.is_primary,
                        'area', p.area,
                        'thickness', p.thickness,
                        'polygon_volume', p.polygon_volume
                    ))
                    FROM landslide_polygons p WHERE p.landslide_id = ls.id
                    ) AS polygons,
                    (SELECT json_agg(json_build_object(
                        'slug',       ps.slug,
                        'story_type', ps.story_type,
                        'planet_url', 'https://www.planet.com/stories/' || ps.slug,
                        'mp4_url',    CASE WHEN ps.story_type = 'timelapse'
                                            AND ps.mp4_archived_at IS NOT NULL
                                       THEN '/inventory/planet/' || ps.slug || '.mp4'
                                       ELSE NULL END,
                        'sort_order', lps.sort_order
                    ) ORDER BY lps.sort_order, ps.slug)
                    FROM landslide_planet_stories lps
                    JOIN planet_stories ps ON ps.slug = lps.slug
                    WHERE lps.landslide_id = ls.id
                    ) AS planet_stories,
                    -- Field photos: featured (sort_order set) first in curated
                    -- order, then uncurated chronologically — mirrors
                    -- photos.photos_for_landslide.
                    (SELECT json_agg(json_build_object(
                        'id',           ph.id,
                        'thumb_url',    '/inventory/photo/' || ph.id || '/thumb.jpg',
                        'web_url',      '/inventory/photo/' || ph.id || '/web.jpg',
                        'orig_url',     '/inventory/photo/' || ph.id || '/original.' || ph.ext,
                        'caption',      ph.caption,
                        'photographer', ph.photographer,
                        'license',      ph.license,
                        'taken_at',     ph.taken_at,
                        'lat',          ST_Y(ph.geom),
                        'lon',          ST_X(ph.geom),
                        'azimuth_deg',  ph.azimuth_deg,
                        'width',        ph.width,
                        'height',       ph.height,
                        'sort_order',   lph.sort_order
                    ) ORDER BY (lph.sort_order IS NULL), lph.sort_order,
                               COALESCE(ph.taken_at, ph.uploaded_at), ph.id)
                    FROM landslide_photos lph
                    JOIN photos ph ON ph.id = lph.photo_id
                    WHERE lph.landslide_id = ls.id
                    ) AS photos,
                    CASE WHEN ctr.pt IS NULL THEN NULL ELSE
                        'https://displacement.asf.alaska.edu/#/?dispOverview=VEL&zoom=14.5&center='
                        || ROUND(ST_X(ctr.pt)::numeric, 4) || ',' || ROUND(ST_Y(ctr.pt)::numeric, 4)
                        || '&flightDirs=ASCENDING'
                    END AS opera_asc_link,
                    CASE WHEN ctr.pt IS NULL THEN NULL ELSE
                        'https://displacement.asf.alaska.edu/#/?dispOverview=VEL&zoom=14.5&center='
                        || ROUND(ST_X(ctr.pt)::numeric, 4) || ',' || ROUND(ST_Y(ctr.pt)::numeric, 4)
                        || '&flightDirs=DESCENDING'
                    END AS opera_desc_link,
                    CASE WHEN ctr.pt IS NULL THEN NULL ELSE
                        'https://ngmdb.usgs.gov/topoview/viewer/#13/'
                        || ROUND(ST_Y(ctr.pt)::numeric, 4) || '/' || ROUND(ST_X(ctr.pt)::numeric, 4)
                    END AS topoview_link
                FROM landslides ls
                LEFT JOIN LATERAL (
                    SELECT ST_Centroid(lp.geom) AS pt
                    FROM landslide_polygons lp
                    WHERE lp.landslide_id = ls.id
                      AND ((ls.landslide_type = 'catastrophic' AND lp.role IN ('source', 'deposit'))
                           OR (ls.landslide_type = 'slow' AND lp.role = 'body'))
                    ORDER BY
                        CASE lp.role WHEN 'source' THEN 0 WHEN 'body' THEN 0 ELSE 1 END,
                        lp.is_primary DESC NULLS LAST,
                        lp.id
                    LIMIT 1
                ) ctr ON true
                WHERE ls.id = %s
                  -- public-only (keep in sync with public_landslide_filter('ls')):
                  AND ls.reviewed_at IS NOT NULL AND ls.deprecated_at IS NULL
            ) l
            """,
            (landslide_id,),
        )
        row = cur.fetchone()
        conn.rollback()
    finally:
        _put_conn(conn)

    if row is None:
        return JsonResponse({"error": "not found"}, status=404)
    data = row[0]
    data['slug'] = _slug_for_id(data['id'])
    if data.get('default_map_view'):
        data['default_map_view'] = view_state_for_user(data['default_map_view'], request.user)
    return HttpResponse(json.dumps(data, default=str), content_type="application/json")


def api_timed_events(request):
    """
    Return all events with seismic datetime or a valid date range,
    with compact fields needed for the histogram. Cached in memory.
    """
    if 'timed_events' in _cache:
        resp = JsonResponse({'events': _cache['timed_events']})
        resp['Cache-Control'] = 'no-cache'
        return resp

    sql = """
        SELECT
            l.id,
            l.landslide_type,
            l.landslide_class,
            l.volume_preferred,
            l.stream_damming,
            l.centroid_lat AS lat,
            l.centroid_lon AS lon,
            CASE
                WHEN l.seismic_datetime IS NOT NULL        THEN EXTRACT(YEAR FROM l.seismic_datetime)::int
                WHEN l.year_text ~ '^[0-9]{4}$'           THEN l.year_text::int
                WHEN l.year_text ILIKE '%%holocene%%'      THEN -1
                WHEN l.year_text ILIKE '%%modern%%'        THEN 0
                WHEN l.landslide_class LIKE '%%Holocene%%' THEN -1
                WHEN l.landslide_class LIKE '%%Modern%%'   THEN 0
                WHEN l.date_min IS NOT NULL                THEN EXTRACT(YEAR FROM l.date_min)::int
                ELSE NULL
            END AS year_num,
            CASE WHEN l.seismic_datetime IS NOT NULL THEN 'point' ELSE 'range' END AS timing,
            CASE WHEN l.seismic_datetime IS NOT NULL
                 THEN EXTRACT(DOY FROM l.seismic_datetime)::int
                 ELSE EXTRACT(DOY FROM l.date_min)::int
            END AS doy,
            CASE WHEN l.seismic_datetime IS NOT NULL THEN NULL
                 ELSE EXTRACT(DOY FROM l.date_max)::int
            END AS doy_end,
            CASE WHEN l.seismic_datetime IS NOT NULL THEN 1
                 ELSE (l.date_max - l.date_min) + 1
            END AS span,
            CASE WHEN l.seismic_datetime IS NOT NULL
                 THEN EXTRACT(YEAR FROM l.seismic_datetime)::int
                 ELSE EXTRACT(YEAR FROM l.date_min)::int
            END AS event_year,
            CASE WHEN l.landslide_type = 'slow' THEN l.area_body ELSE l.area_source END AS area_src,
            CASE WHEN l.landslide_type = 'catastrophic' THEN l.area_deposit ELSE NULL END AS area_dep,
            (l.volume_site_specific IS NOT NULL) AS has_site_specific_volume,
            l.features
        FROM landslides l
        WHERE (l.seismic_datetime IS NOT NULL
               OR (l.date_min IS NOT NULL AND l.date_max IS NOT NULL
                   AND l.date_max >= l.date_min))
          AND l.centroid_lat IS NOT NULL
          -- public-only (keep in sync with public_landslide_filter('l')):
          AND l.reviewed_at IS NOT NULL AND l.deprecated_at IS NULL
        ORDER BY l.id
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        conn.rollback()
    finally:
        _put_conn(conn)

    events = []
    for r in rows:
        events.append({
            'id': r[0], 'ls_type': r[1], 'cls': r[2],
            'vol': r[3],
            'stream_dam':   r[4] or '',
            'lat': float(r[5]), 'lon': float(r[6]),
            'year_num': r[7],
            'timing': r[8],
            'doy':     int(r[9]) if r[9] is not None else None,
            'doy_end': int(r[10]) if r[10] is not None else None,
            'span':    int(r[11]) if r[11] is not None else 1,
            'year':    int(r[12]) if r[12] is not None else 2000,
            'area_src': float(r[13]) if r[13] is not None else None,
            'area_dep': float(r[14]) if r[14] is not None else None,
            'has_site_volume': bool(r[15]) if r[15] is not None else False,
            'features': _split_features(r[16]),   # the three-way feature filter reads these
        })
    _cache['timed_events'] = events
    resp = JsonResponse({'events': events})
    resp['Cache-Control'] = 'no-cache'
    return resp


def api_timeline_events(request):
    """
    Return all events that have resolvable temporal information (year_num not null),
    with lat/lon and filter attributes for the timeline histogram. Cached in memory.
    """
    if 'timeline_events' in _cache:
        resp = JsonResponse({'events': _cache['timeline_events']})
        resp['Cache-Control'] = 'no-cache'
        return resp

    sql = """
        SELECT
            l.id,
            l.landslide_type,
            l.landslide_class,
            l.volume_preferred,
            l.stream_damming,
            (l.seismic_datetime IS NOT NULL) AS has_seismic,
            l.centroid_lat AS lat,
            l.centroid_lon AS lon,
            CASE
                WHEN l.seismic_datetime IS NOT NULL        THEN EXTRACT(YEAR FROM l.seismic_datetime)::int
                WHEN l.year_text ~ '^[0-9]{4}$'           THEN l.year_text::int
                WHEN l.year_text ILIKE '%%holocene%%'      THEN -1
                WHEN l.year_text ILIKE '%%modern%%'        THEN 0
                WHEN l.landslide_class LIKE '%%Holocene%%' THEN -1
                WHEN l.landslide_class LIKE '%%Modern%%'   THEN 0
                WHEN l.date_min IS NOT NULL                THEN EXTRACT(YEAR FROM l.date_min)::int
                ELSE NULL
            END AS year_num,
            -- Precise date fields for monthly binning (2012+)
            CASE WHEN l.seismic_datetime IS NOT NULL
                 THEN to_char(l.seismic_datetime, 'YYYY-MM-DD') ELSE NULL END AS tl_pt,
            to_char(l.date_min, 'YYYY-MM-DD') AS tl_d0,
            to_char(l.date_max, 'YYYY-MM-DD') AS tl_d1,
            CASE WHEN l.landslide_type = 'slow' THEN l.area_body ELSE l.area_source END AS area_src,
            CASE WHEN l.landslide_type = 'catastrophic' THEN l.area_deposit ELSE NULL END AS area_dep,
            (l.volume_site_specific IS NOT NULL) AS has_site_specific_volume,
            l.features
        FROM landslides l
        WHERE l.centroid_lat IS NOT NULL
          -- public-only (keep in sync with public_landslide_filter('l')):
          AND l.reviewed_at IS NOT NULL AND l.deprecated_at IS NULL
        ORDER BY l.id
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        conn.rollback()
    finally:
        _put_conn(conn)

    events = []
    for r in rows:
        yn = r[8]
        if yn is None:
            continue
        events.append({
            'id':          r[0],
            'ls_type':     r[1],
            'cls':         r[2],
            'vol':         r[3],
            'stream_dam':  r[4] or '',
            'has_seismic': bool(r[5]),
            'lat':         float(r[6]),
            'lon':         float(r[7]),
            'year_num':    int(yn),
            'tl_pt':    r[9],
            'tl_d0':    r[10],
            'tl_d1':    r[11],
            'area_src': float(r[12]) if r[12] is not None else None,
            'area_dep': float(r[13]) if r[13] is not None else None,
            'has_site_volume': bool(r[14]) if r[14] is not None else False,
            'features': _split_features(r[15]),   # the three-way feature filter reads these
        })
    _cache['timeline_events'] = events
    resp = JsonResponse({'events': events})
    resp['Cache-Control'] = 'no-cache'
    return resp


# Legend ramps for the PNG export. The COLOURS are read from the same
# tools/*color*.txt files that `gdaldem color-relief` bakes into the tiles —
# a hand-copied ramp in JS would silently drift from the pixels it claims to
# describe the first time a ramp is retuned. Only the labelling (units, and
# the class names the numeric breaks stand for) lives here, because the .txt
# files carry it in comments the parser can't rely on.
# OPERA DIST status codes -> legend labels. Class 0 ("no disturbance") is
# deliberately absent: it is transparent in the ramp, so it describes nothing
# the reader can see. Order here is the order on the legend.
_DIST_CLASSES = [
    ('First detection <50%', 1),
    ('Provisional <50%', 2),
    ('Confirmed <50%', 3),
    ('First detection \u226550%', 4),
    ('Provisional \u226550%', 5),
    ('Confirmed \u226550%', 6),
    ('Confirmed <50%, finished', 7),
    ('Confirmed \u226550%, finished', 8),
]

_RAMP_SPECS = {
    'susc-lw':   {'file': 'susc_color_lw.txt',  'label': 'Landslide susceptibility (lw)',
                  'units': 'frequency-ratio class', 'kind': 'classes',
                  'classes': [('Low', 1), ('High', 75), ('Very high', 81)]},
    'susc-n10':  {'file': 'susc_color_n10.txt', 'label': 'Landslide susceptibility (n10)',
                  'units': 'frequency-ratio class', 'kind': 'classes',
                  'classes': [('Low', 1), ('High', 63), ('Very high', 81)]},
    # Erosion rates (tools/erosion/): one log scale in mm/yr for Herman's
    # exhumation rates and OCTOPUS's 10Be denudation rates. The values are
    # class lower bounds; map.js builds its step expression from this response.
    # The rows are switched off (map.js EROSION_ACTIVE, 2026-11-05); the keys
    # stay, like dist-alert's, so switching them on is one line.
    **{oid: {'file': 'erosion_color_rate.txt', 'label': lab, 'units': 'mm/yr', 'kind': 'classes',
             'classes': [('under 0.003 mm/yr', 0), ('0.003 – 0.01', 0.003), ('0.01 – 0.03', 0.01),
                         ('0.03 – 0.1', 0.03), ('0.1 – 0.3', 0.1), ('0.3 – 1', 0.3),
                         ('1 – 3', 1), ('over 3 mm/yr', 3)]}
       for oid, lab in (('exh-2-0', 'Exhumation rate, 2–0 Ma (Herman et al. 2013)'),
                        ('exh-4-2', 'Exhumation rate, 4–2 Ma (Herman et al. 2013)'),
                        ('exh-6-4', 'Exhumation rate, 6–4 Ma (Herman et al. 2013)'),
                        ('exh-8-6', 'Exhumation rate, 8–6 Ma (Herman et al. 2013)'),
                        ('den-be10', '¹⁰Be denudation rate (OCTOPUS)'))},
    # DGGS: rock strength x slope class gives classes 3 and 5-10 (no 4);
    # 200 is their lake / river / glacier class, kept pale blue.
    'susc-dggs': {'file': 'dggs_susc_color.txt', 'label': 'Deep-seated landslide susceptibility (Alaska DGGS)',
                  'units': 'class · 20 m', 'kind': 'classes',
                  'classes': [('Class 3 (lowest)', 3), ('Class 5', 5), ('Class 6', 6), ('Class 7', 7),
                              ('Class 8', 8), ('Class 9', 9), ('Class 10 (highest)', 10),
                              ('Lake, river or glacier: not assessed', 200)]},
    'susc-nasa': {'file': 'nasa_susc_color.txt', 'label': 'Landslide susceptibility (NASA global)',
                  'units': 'class · ~1 km', 'kind': 'classes',
                  'classes': [('Very low', 1), ('Low', 2), ('Moderate', 3), ('High', 4), ('Very high', 5)]},
    # OPERA velocity: the only ramp whose tiles are coloured in the browser
    # rather than baked, so its .txt is written in real units (mm/yr) instead
    # of the 1-255 tile code. See the header of the file.
    'opera-asc':  {'file': 'opera_color_vel.txt',
                   'label': 'InSAR velocity — ascending', 'units': 'mm/yr, line of sight'},
    'opera-desc': {'file': 'opera_color_vel.txt',
                   'label': 'InSAR velocity — descending', 'units': 'mm/yr, line of sight'},
    # NRCan Sentinel-1 deformation (pre-coloured WMS; this file is NRCan's
    # legend written down, see its header).
    'nrcan-asc':  {'file': 'nrcan_insar_color_vel.txt',
                   'label': 'InSAR velocity — NRCan ascending', 'units': 'mm/yr, line of sight'},
    'ice-v':     {'file': 'itslive_color_v.txt',    'label': 'Glacier speed', 'units': 'm/yr'},
    'ice-amp':   {'file': 'itslive_color_vamp.txt', 'label': 'Seasonal amplitude', 'units': 'm/yr'},
    'ice-dvdt':  {'file': 'itslive_color_dvdt.txt', 'label': 'Speed trend', 'units': 'm/yr per yr'},
    'ice-dhdt':  {'file': 'hugonnet_color_dhdt.txt', 'label': 'Glacier thinning', 'units': 'm/yr'},
    'ice-dhdt~s': {'file': 'hugonnet_color_dhdt_smooth.txt',
                   'label': 'Glacier thinning (smoothed)', 'units': 'm/yr'},
    # Permafrost (tools/permafrost/, 2026-10-09): three products, three
    # quantities, three hues -- PZI, probability and near-surface probability
    # are not the same thing and must not share a ramp.
    # Surface properties (2026-10-09): the 60 m terrain grids the permafrost
    # downscale used, as overlays in their own right -- the axes most analyses
    # want (ANALYSIS_TOOL_PLAN.md).
    'sp-elev':   {'file': 'permafrost/sp_color_elev.txt',   'label': 'Elevation', 'units': 'm · 3DEP via Mapterhorn, 60 m'},
    'sp-slope-local': {'file': 'permafrost/sp_color_slope.txt', 'label': 'Slope — local', 'units': 'degrees · ordinary slope, ~9 m'},
    'sp-slope':  {'file': 'permafrost/sp_color_slope.txt',  'label': 'Slope — 60 m', 'units': 'degrees · steepest 60 m line centred on the pixel'},
    'sp-slope-200': {'file': 'permafrost/sp_color_slope.txt', 'label': 'Slope — 200 m', 'units': 'degrees · steepest 200 m line centred on the pixel'},
    'sp-slope-500': {'file': 'permafrost/sp_color_slope.txt', 'label': 'Slope — 500 m', 'units': 'degrees · steepest 500 m line centred on the pixel'},
    'sp-slope-1k':  {'file': 'permafrost/sp_color_slope.txt', 'label': 'Slope — 1 km', 'units': 'degrees · steepest 1 km line centred on the pixel'},
    'sp-slope-2k':  {'file': 'permafrost/sp_color_slope.txt', 'label': 'Slope — 2 km', 'units': 'degrees · steepest 2 km line centred on the pixel'},
    'sp-aspect': {'file': 'permafrost/sp_color_aspect.txt', 'label': 'Aspect', 'units': 'degrees clockwise from north · 60 m (flat reads as north)'},
    'sp-north':  {'file': 'permafrost/sp_color_north.txt',  'label': 'Northness', 'units': 'cos(aspect)·sin(slope): −1 steep south face … +1 steep north face'},
    'sp-creq-20-200': {'file': 'terrain/scoops/color_creq.txt', 'label': 'Required cohesion, φ 20°, 10⁹–10¹⁰ m³', 'units': 'kPa · 200 m grid, γ 26 kN/m³', 'kind': 'classes',
                       'classes': [('1–25', 1), ('25–50', 25), ('50–100', 50), ('100–200', 100), ('200–400', 200), ('400–800', 400), ('800–1600', 800), ('over 1600', 1600)]},
    'sd-demand': {'file': 'terrain/slope_demand/color_demand.txt', 'label': 'Minimum required strength, φ 15°, over 10⁷ m³', 'units': 'kPa of cohesion, γ 26 kN/m³ · 50 m grid', 'kind': 'classes',
                  'classes': [('1–100', 1), ('100–250', 100), ('250–500', 250), ('500–1000', 500), ('1000–1500', 1000), ('1500–2000', 1500), ('2000–3000', 2000), ('over 3000', 3000)]},
    'sd-size':   {'file': 'terrain/slope_demand/color_size.txt', 'label': 'Critical size', 'units': 'log₁₀ m³: 7 = 10 million, 9 = 1 km³'},
    'sd20-demand': {'file': 'terrain/slope_demand/color_demand.txt', 'label': 'Minimum required strength, φ 20°, over 10⁷ m³', 'units': 'kPa of cohesion, γ 26 kN/m³ · 50 m grid', 'kind': 'classes',
                    'classes': [('1–100', 1), ('100–250', 100), ('250–500', 250), ('500–1000', 500), ('1000–1500', 1000), ('1500–2000', 1500), ('2000–3000', 2000), ('over 3000', 3000)]},
    'sd20-size':   {'file': 'terrain/slope_demand/color_size.txt', 'label': 'Critical size, φ 20°', 'units': 'log₁₀ m³: 7 = 10 million, 9 = 1 km³'},
    'sd-slope':  {'file': 'permafrost/sp_color_slope.txt', 'label': 'Mean slope at the critical size', 'units': 'degrees, over the footprint that sets the required strength'},
    'sd-kappa':  {'file': 'terrain/slope_demand/color_kappa.txt', 'label': 'Cone or bowl, κ', 'units': 'across-slope curvature × footprint radius: + cone, − bowl'},
    'sd-contact': {'file': 'terrain/slope_demand/color_contact.txt', 'label': 'Glacier buttressing (upper bound): ice off minus ice as rock', 'units': 'kPa · 50 m grid', 'kind': 'classes',
                   'classes': [('under −500', -32000), ('−500 to −250', -500), ('−250 to −100', -250), ('−100 to −25', -100), ('25–100', 25), ('100–250', 100), ('250–500', 250), ('500–1000', 500), ('over 1000', 1000)]},
    'lf-ridge-r500': {'file': 'terrain/landform/color_ridge_R.txt', 'label': 'Ridge radius, 500 m disc', 'units': 'm · 1 km blur'},
    'lf-ridge-n500': {'file': 'terrain/landform/color_ridge_n.txt', 'label': 'Ridge scale exponent n', 'units': 'log2 of the radius ratio, 1 km over 500 m disc'},
    'lf-valley-f': {'file': 'terrain/landform/color_valley_F.txt', 'label': 'Valley fall across the floor', 'units': 'm · gradient × floor width, 1 km blur'},
    'glac-outline-2020': {'file': 'permafrost/glac_color_outline.txt', 'label': 'Glacier covered area, Alaska 2020', 'units': 'ice (fill) · outline · NSIDC G10040, Landsat, 30 m'},
    'cl-daymet-prcp':  {'file': 'climate/cl_color_prcp.txt', 'label': 'Mean annual precipitation (Daymet V4 R1, 1991–2020)', 'units': 'mm per year · 1 km'},
    'cl-gpex-10d-t10':   {'file': 'climate/cl_color_p10d.txt', 'label': '10-day precipitation, 10-year return level (GPEX v4)', 'units': 'mm in 10 days · 0.1°'},
    'cl-gpex-10d-t500':  {'file': 'climate/cl_color_p10d.txt', 'label': '10-day precipitation, 500-year return level (GPEX v4 fit)', 'units': 'mm in 10 days · extrapolated cell by cell'},
    'cl-gpex-10d-t500g': {'file': 'climate/cl_color_p10d.txt', 'label': '10-day precipitation, 500-year (pooled tail)', 'units': 'mm in 10 days · 10-year level × growth from a tail shape pooled over 100 km'},
    'cl-pxr-10d-t10':  {'file': 'climate/cl_color_p10d.txt', 'label': '10-day precipitation, 10-year return level (PXR-2, ERA5)', 'units': 'mm in 10 days · 0.25°'},
    'cl-pxr-10d-t500': {'file': 'climate/cl_color_p10d.txt', 'label': '10-day precipitation, 500-year return level (PXR-2, ERA5)', 'units': 'mm in 10 days · 0.25°'},
    'cl-daymet-tmean': {'file': 'permafrost/pf_color_maat.txt', 'label': 'Mean annual air temperature (Daymet V4 R1, 1991–2020)', 'units': '°C · 1 km'},
    'pf-gruber-maat':   {'file': 'permafrost/pf_color_maat_global.txt', 'label': 'Mean annual air temperature (Gruber 2012)', 'units': '°C · 1 km'},
    'pf-gruber-maat60': {'file': 'permafrost/pf_color_maat_global.txt', 'label': 'Mean annual air temperature, terrain-downscaled', 'units': '°C · fine terrain'},
    'pf-gruber-pzi':   {'file': 'permafrost/pf_color_pzi.txt', 'label': 'Permafrost zonation index (Gruber 2012)', 'units': 'PZI, 0-1 · 1 km'},
    'pf-gruber-pzi60': {'file': 'permafrost/pf_color_pzi.txt', 'label': 'Permafrost zonation index, terrain-downscaled', 'units': 'PZI, 0-1 · fine terrain, from Gruber MAAT + elevation'},
    'pf-obu-prob':     {'file': 'permafrost/pf_color_prob.txt', 'label': 'Permafrost probability (Obu 2019)', 'units': 'probability, 0-1 · 1 km'},
    'pf-obu-prob60':   {'file': 'permafrost/pf_color_prob.txt', 'label': 'Permafrost probability, terrain-downscaled', 'units': 'probability, 0-1 · 60 m, from Obu MAGT + elevation + aspect'},
    'pf-obu-magt':     {'file': 'permafrost/pf_color_magt.txt', 'label': 'Ground temperature at permafrost top (Obu 2019)', 'units': '°C · 1 km'},
    'pf-obu-magt60':   {'file': 'permafrost/pf_color_magt.txt', 'label': 'Ground temperature, terrain-downscaled', 'units': '°C · 60 m'},
    'pf-pastick-nsp':  {'file': 'permafrost/pf_color_nsp.txt', 'label': 'Near-surface permafrost probability (Pastick 2015)', 'units': 'probability of permafrost within 1 m, 0-1 · 30 m, Alaska'},
    'coh-summer': {'file': 'coherence_color_coh.txt',
                   'label': 'Radar coherence (summer)', 'units': '% (12-day, VV)'},
    'ice-thick': {'file': 'iceboost_color_thickness.txt',
                  'label': 'Ice thickness (IceBoost)', 'units': 'm'},
    'ice-bed':   {'file': 'iceboost_color_bed.txt',
                  'label': 'Bed elevation', 'units': 'm a.s.l.'},
    'ice-over':  {'file': 'iceboost_color_overdeep.txt',
                  'label': 'Bed overdeepening depth', 'units': 'm'},
    # OPERA DIST status classes. Both layers share one code space and one
    # colour table, so they share one ramp file; the labels differ only in
    # what the alert/annual distinction means, which the map row already says.
    'dist-alert': {'file': 'dist_color_status.txt',
                   'label': 'Surface disturbance (DIST-ALERT)',
                   'units': 'alert class', 'kind': 'classes',
                   'classes': _DIST_CLASSES},
    'dist-ann':   {'file': 'dist_color_status.txt',
                   'label': 'Surface disturbance (annual)',
                   'units': 'alert class', 'kind': 'classes',
                   'classes': _DIST_CLASSES},
}


def _parse_ramp(path):
    """gdaldem color-relief table -> [{'v': float, 'rgba': [r,g,b,a]}, …].

    Skips comments and the `nv` (no-data) row — no-data is transparent and
    has no place on a legend. Fully transparent interior stops ARE kept:
    the diverging ramps use them as a dead-band, and dropping them would
    draw a gradient straight through a band the tiles leave empty."""
    stops = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split()
            if len(parts) < 4 or parts[0] == 'nv':
                continue
            try:
                v = float(parts[0])
                rgba = [int(x) for x in parts[1:5]] if len(parts) >= 5 else \
                       [int(x) for x in parts[1:4]] + [255]
            except ValueError:
                continue
            stops.append({'v': v, 'rgba': rgba})
    return stops


@require_safe
def api_ramps(request):
    """Colour ramps for the export legend, keyed by overlay id."""
    if 'ramps' not in _cache:
        tools = Path(settings.BASE_DIR) / 'tools'
        out = {}
        for oid, spec in _RAMP_SPECS.items():
            p = tools / spec['file']
            if not p.is_file():
                continue
            stops = _parse_ramp(p)
            if not stops:
                continue
            entry = {'label': spec['label'], 'units': spec['units'],
                     'kind': spec.get('kind', 'ramp'), 'stops': stops}
            if entry['kind'] == 'classes':
                by_v = {s['v']: s['rgba'] for s in stops}
                entry['classes'] = [
                    {'label': name, 'rgba': by_v.get(float(v), [0, 0, 0, 0])}
                    for name, v in spec['classes']]
            out[oid] = entry
        _cache['ramps'] = out
    resp = JsonResponse(_cache['ramps'])
    resp['Cache-Control'] = 'public, max-age=3600'
    return resp


def api_settings(request):
    """Return all map_settings as a flat JSON object."""
    if 'settings' not in _cache:
        conn = _get_conn()
        try:
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM map_settings ORDER BY key")
            _cache['settings'] = {r[0]: r[1] for r in cur.fetchall()}
            conn.rollback()
        finally:
            _put_conn(conn)
    resp = JsonResponse(_cache['settings'])
    resp['Cache-Control'] = 'public, max-age=60'
    return resp


# ---------------------------------------------------------------------------
# QuickMapServices (QMS) catalog proxy — editor-only basemap browser.
# The QMS catalog API (qms.nextgis.com) is fetched server-side so the browser
# isn't blocked by CORS, and so we can normalize each service for MapLibre:
# only EPSG:3857 raster tiles align on a Web-Mercator map (Yandex etc. are
# EPSG:3395 and misregister, badly at Alaska latitudes), and TMS vs XYZ tile
# origin maps to the raster source `scheme`. The actual tiles load straight from
# the origin (raster image tiles need no CORS); only the catalog needs proxying.
# ---------------------------------------------------------------------------
_QMS_BASE = 'https://qms.nextgis.com/api/v1/geoservices/'
_QMS_COMPAT_EPSG = {3857, 900913, 102100, 102113}   # all == spherical Web Mercator
# Tile-URL placeholders the client can resolve: {x}/{y}/{z} native; {-y} → tms
# scheme; and {q}/{quadkey}/{s}/{subdomain}/{switch:…} via the map's
# transformRequest (Bing-style quadkey + subdomain rotation). Anything else
# (e.g. WMS {bbox}) is genuinely unsupported.
_QMS_KNOWN_PH = {'{x}', '{y}', '{z}', '{-y}', '{q}', '{quadkey}', '{s}', '{subdomain}'}


def _qms_unsupported_placeholders(url):
    bad = []
    for tok in re.findall(r'\{[^}]+\}', url):
        if tok in _QMS_KNOWN_PH or tok.startswith('{switch:'):
            continue
        bad.append(tok)
    return bad


def _qms_fetch(url):
    import urllib.request
    req = urllib.request.Request(url, headers={'User-Agent': 'landslidescience.org QMS browser'})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode('utf-8'))


@inventory_editor_required
@require_safe
def api_qms_search(request):
    """Search the QMS catalog (raster/TMS services only). Returns trimmed rows
    with a `compatible` flag (EPSG:3857 + currently working)."""
    import urllib.parse
    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'results': []})
    url = _QMS_BASE + '?' + urllib.parse.urlencode({'search': q, 'type': 'tms', 'limit': 25})
    try:
        data = _qms_fetch(url)
    except Exception as exc:
        return JsonResponse({'error': f'QMS unreachable: {exc}'}, status=502)
    results = [{
        'id': r['id'], 'name': r['name'], 'epsg': r.get('epsg'),
        'status': r.get('cumulative_status'),
        # short description + submitter help tell apart near-identical names
        # ("Yandex Satellite" vs "Yandex Satellite 26" vs "… renew").
        'desc': ((r.get('desc') or '').strip().replace('\r', ' ').replace('\n', ' ')[:90]) or None,
        'submitter': r.get('submitter_name'),
        'compatible': (r.get('epsg') in _QMS_COMPAT_EPSG
                       or (r.get('epsg') == 3395 and r.get('cors_status') == 'enabled'))
                      and r.get('cumulative_status') == 'works',
    } for r in data.get('results', [])]
    return JsonResponse({'results': results, 'count': data.get('count')})


def _qms_resolve(qms_id):
    """Fetch one QMS service and normalize it into a MapLibre raster descriptor.
    Shared by the detail endpoint and the promote endpoint. Raises on fetch
    failure (caller handles)."""
    d = _qms_fetch(_QMS_BASE + f'{int(qms_id)}/')
    tile = d.get('url') or ''
    scheme = 'xyz' if d.get('y_origin_top', True) else 'tms'
    if '{-y}' in tile:                 # OSGeo-TMS bottom origin written as {-y}
        tile = tile.replace('{-y}', '{y}')
        scheme = 'tms'
    unsupported = _qms_unsupported_placeholders(tile)   # {q}/{switch}/{s} are now resolved client-side
    epsg = d.get('epsg')
    # EPSG:3395 (ellipsoidal Mercator, e.g. Yandex) can be reprojected to 3857
    # client-side (1-D vertical warp) — but the warp fetches + canvas-reads tiles,
    # so it needs CORS. Only then is it "compatible".
    reproject = 'epsg3395' if (epsg == 3395 and d.get('cors_status') == 'enabled') else None
    return {
        'id': d['id'], 'name': d['name'], 'url': tile, 'epsg': epsg,
        'z_min': d.get('z_min') or 0, 'z_max': d.get('z_max') or 19, 'scheme': scheme,
        'reproject': reproject,
        'copyright_text': (d.get('copyright_text') or d.get('license_name') or ''),
        'license_url': d.get('license_url') or d.get('copyright_url'),
        'compatible': (epsg in _QMS_COMPAT_EPSG or bool(reproject)) and not unsupported,
        'unsupported': unsupported,
    }


def _qms_layer_descriptor(layer):
    """A promoted QmsLayer row → the basemap descriptor the map consumes."""
    return {
        'id': f'qmsshared-{layer.qms_id}', 'qms_id': layer.qms_id,
        'label': layer.name, 'category': 'Shared',
        'tiles': layer.tile_url, 'scheme': layer.scheme,
        'minzoom': layer.z_min, 'maxzoom': layer.z_max,
        'reproject': 'epsg3395' if layer.epsg == 3395 else None,
        # Many QMS records carry no copyright_text at all (id 678, "Google
        # Satellite", has every attribution field empty upstream), so the
        # fallback is what actually gets printed under exported figures.
        # The layer NAME is the one piece of provenance we always have and
        # usually names the imagery owner; "QMS #678" credits nobody.
        'attr': layer.attribution or f'{layer.name} (via NextGIS QMS)',
        'epsg': layer.epsg, 'public': layer.public,
    }


@inventory_editor_required
@require_safe
def api_qms_detail(request, qms_id):
    """Resolve one QMS service into a MapLibre-ready raster descriptor (+ the
    `compatible`/`unsupported` flags so the client can warn before adding)."""
    try:
        return JsonResponse(_qms_resolve(qms_id))
    except Exception as exc:
        return JsonResponse({'error': f'QMS unreachable: {exc}'}, status=502)


@require_safe
def api_qms_promoted(request):
    """Admin-curated QMS layers visible to the requester: everyone sees the
    `public` ones; viewers and editors also see the restricted ones. Public
    endpoint (no auth required) — the public set is intentionally world-visible."""
    from .models import QmsLayer
    from .auth import can_view_restricted
    qs = QmsLayer.objects.all() if can_view_restricted(request.user) \
        else QmsLayer.objects.filter(public=True)
    return JsonResponse({'layers': [_qms_layer_descriptor(l) for l in qs]})


@inventory_editor_required
@require_POST
def api_qms_promote(request):
    """Promote a QMS service to the shared set (editors only). Body: {qms_id,
    public}. Resolves + stores it; re-promoting updates its scope."""
    from .models import QmsLayer
    try:
        payload = json.loads(request.body.decode('utf-8'))
        qms_id = int(payload['qms_id'])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'error': 'qms_id required'}, status=400)
    public = bool(payload.get('public'))
    try:
        det = _qms_resolve(qms_id)
    except Exception as exc:
        return JsonResponse({'error': f'QMS unreachable: {exc}'}, status=502)
    if det['unsupported'] or not det['url']:
        return JsonResponse({'error': 'Layer uses tile placeholders this map cannot use.'}, status=400)
    layer, _ = QmsLayer.objects.update_or_create(
        qms_id=qms_id,
        defaults={'name': det['name'], 'tile_url': det['url'], 'epsg': det['epsg'],
                  'scheme': det['scheme'], 'z_min': det['z_min'], 'z_max': det['z_max'],
                  'attribution': det['copyright_text'], 'public': public,
                  'added_by': request.user},
    )
    return JsonResponse({'ok': True, 'layer': _qms_layer_descriptor(layer)})


@inventory_editor_required
@require_POST
def api_qms_set_scope(request, qms_id):
    """Change who sees an already-shared QMS layer. Body: {public: bool}.
    Default stays admin-only (QmsLayer.public=False); an editor widens a layer
    to everyone deliberately, per layer, and can narrow it again. No QMS
    round-trip — the stored tiles/attribution are untouched."""
    from .models import QmsLayer
    try:
        public = bool(json.loads(request.body.decode('utf-8')).get('public'))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return JsonResponse({'error': 'public required'}, status=400)
    layer = QmsLayer.objects.filter(qms_id=int(qms_id)).first()
    if layer is None:
        return JsonResponse({'error': 'not a shared layer'}, status=404)
    layer.public = public
    layer.save(update_fields=['public'])
    return JsonResponse({'ok': True, 'layer': _qms_layer_descriptor(layer)})


@inventory_editor_required
@require_POST
def api_qms_unpromote(request, qms_id):
    """Remove a QMS layer from the shared set (editors only)."""
    from .models import QmsLayer
    QmsLayer.objects.filter(qms_id=int(qms_id)).delete()
    return JsonResponse({'ok': True})


# ---------------------------------------------------------------------------
# Editor UI — /inventory/manage/* (inventory_editors group)
# ---------------------------------------------------------------------------

# Columns that are auto-managed by Postgres / not user-editable.
_FORM_EXCLUDED_COLS = (
    'id', 'created_at', 'updated_at',
    # State column managed by the review workflow — never set by the form
    # directly; it gets set to NOW() when a pending record completes review.
    'reviewed_at',
    # Supersede/merge state — managed by the merge flow, never the edit form.
    # (If editable, a normal save would write NULL and silently un-deprecate.)
    'deprecated_at', 'superseded_by',
    # Legacy column — superseded by the landslide_subsets M:N join. The
    # subset-membership UI on the edit form writes the new table; the
    # legacy column will be dropped after the rest of the transition lands.
    'inventory_subset',
    # Superseded by landslide_external_links (several sources per record,
    # 2026-11-24); kept in the table, no longer read or written.
    'external_source', 'external_id',
)


def _discover_editable_columns(cur):
    """Return ordered metadata for every editable column on the landslides table.

    Reads information_schema so adding a column to Postgres makes it appear in
    the editor automatically. Excludes `id` and the auto-managed timestamps.
    """
    cur.execute("""
        SELECT column_name, udt_name, is_nullable, character_maximum_length
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'landslides'
        ORDER BY ordinal_position
    """)
    return [
        {'name': r[0], 'udt': r[1], 'nullable': r[2] == 'YES', 'max_length': r[3]}
        for r in cur.fetchall()
        if r[0] not in _FORM_EXCLUDED_COLS
    ]

_LIST_PAGE_SIZE = 50


@inventory_editor_required
def manage_list(request):
    """List view of all landslide records, with search + filter + pagination."""
    q          = request.GET.get('q', '').strip()
    type_f     = request.GET.get('type', '')
    class_f    = request.GET.get('class', '')
    subset_f   = request.GET.get('subset', '')
    try:
        page = max(1, int(request.GET.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    offset = (page - 1) * _LIST_PAGE_SIZE

    where, params = ['1=1'], []
    if q:
        where.append("l.unique_name ILIKE %s")
        params.append(f'%{q}%')
    if type_f in ('slow', 'catastrophic'):
        where.append("l.landslide_type = %s")
        params.append(type_f)
    if class_f:
        where.append("l.landslide_class = %s")
        params.append(class_f)
    if subset_f:
        # subset_f is a subsets.slug (selected from the facet dropdown,
        # which lists slug→name pairs).
        where.append("""EXISTS (
            SELECT 1 FROM landslide_subsets lps
            JOIN subsets s ON s.id = lps.subset_id
            WHERE lps.landslide_id = l.id AND s.slug = %s
        )""")
        params.append(subset_f)
    # Induction status filter. Default hides deprecated (superseded) records;
    # 'all' shows everything; explicit values isolate one bucket.
    status_f = request.GET.get('status', '')
    if status_f == 'pending':
        where.append("l.reviewed_at IS NULL AND l.deprecated_at IS NULL")
    elif status_f == 'active':
        where.append("l.reviewed_at IS NOT NULL AND l.deprecated_at IS NULL")
    elif status_f == 'deprecated':
        where.append("l.deprecated_at IS NOT NULL")
    elif status_f != 'all':
        where.append("l.deprecated_at IS NULL")   # default: hide deprecated
    where_clause = ' AND '.join(where)

    list_sql = f"""
        SELECT l.id, l.unique_name, l.landslide_type, l.landslide_class,
               l.reviewed_at, l.deprecated_at, l.superseded_by,
               COALESCE(
                   (SELECT array_agg(s.slug ORDER BY s.slug)
                    FROM landslide_subsets lps
                    JOIN subsets s ON s.id = lps.subset_id
                    WHERE lps.landslide_id = l.id),
                   ARRAY[]::text[]
               ) AS subset_slugs,
               l.size_inclusion,
               COUNT(p.id) AS polygon_count
        FROM landslides l
        LEFT JOIN landslide_polygons p ON p.landslide_id = l.id
        WHERE {where_clause}
        GROUP BY l.id
        ORDER BY l.landslide_type, l.unique_name
        LIMIT %s OFFSET %s
    """
    count_sql = f"SELECT COUNT(*) FROM landslides l WHERE {where_clause}"

    # Filter-dropdown facets. Subsets come from the subsets table directly
    # (slug + name pairs); classes still come from distinct landslides values.
    facet_sql = """
        SELECT
            ARRAY(SELECT DISTINCT landslide_class FROM landslides
                  WHERE landslide_class IS NOT NULL AND landslide_class != ''
                  ORDER BY landslide_class)
    """
    subsets_sql = "SELECT slug, name FROM subsets ORDER BY name"

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(list_sql, params + [_LIST_PAGE_SIZE, offset])
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
        records = [dict(zip(cols, r)) for r in rows]

        cur.execute(count_sql, params)
        total = cur.fetchone()[0]

        # Pending-review queue summary (independent of the active filters) so the
        # header can offer a one-click jump straight into the review flow.
        cur.execute("""
            SELECT COUNT(*) AS n,
                   (SELECT id FROM landslides
                    WHERE reviewed_at IS NULL AND deprecated_at IS NULL
                    ORDER BY created_at DESC LIMIT 1) AS first_id
            FROM landslides
            WHERE reviewed_at IS NULL AND deprecated_at IS NULL
        """)
        prow = cur.fetchone()
        pending_count, pending_first_id = prow[0], prow[1]

        cur.execute(facet_sql)
        all_classes = cur.fetchone()[0]
        cur.execute(subsets_sql)
        all_subsets = [{'slug': r[0], 'name': r[1]} for r in cur.fetchall()]
        conn.rollback()
    finally:
        _put_conn(conn)

    # Attach last-edited info from SQLite (one query for the visible page)
    from .models import LandslideEditMeta
    ids = [r['id'] for r in records]
    meta = {m.landslide_id: m for m in LandslideEditMeta.objects.filter(landslide_id__in=ids).select_related('last_edited_by')}
    for r in records:
        m = meta.get(r['id'])
        r['last_edited_by'] = m.last_edited_by.username if m and m.last_edited_by else None
        r['last_edited_at'] = m.last_edited_at if m else None

    total_pages = (total + _LIST_PAGE_SIZE - 1) // _LIST_PAGE_SIZE
    return render(request, "inventory/manage_list.html", {
        'records':     records,
        'total':       total,
        'page':        page,
        'total_pages': total_pages,
        'q':           q,
        'type_f':      type_f,
        'class_f':     class_f,
        'subset_f':    subset_f,
        'status_f':    status_f,
        'all_classes': all_classes or [],
        'all_subsets': all_subsets or [],
        'pending_count':    pending_count,
        'pending_first_id': pending_first_id,
        'deleted_name':     request.GET.get('deleted', ''),
    })


@inventory_editor_required
@require_POST
def manage_delete(request, landslide_id):
    """Permanently delete a landslide and everything keyed to it — polygons,
    polygon edit-history, subset memberships, Planet-Story links, and edit
    metadata — in one transaction. Irreversible; distinct from deprecation
    (the soft, non-destructive retire). Restricted to superusers.
    """
    if not request.user.is_superuser:
        return HttpResponse(
            'Permanently deleting a landslide is restricted to superusers. '
            'Use Deprecate to retire a record non-destructively.', status=403)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT unique_name FROM landslides WHERE id = %s", (landslide_id,))
        row = cur.fetchone()
        if not row:
            conn.rollback()
            return redirect('inventory:manage_list')
        name = row[0] or f'id {landslide_id}'
        # Children first, then clear inbound supersede pointers, then the row.
        cur.execute("DELETE FROM landslide_polygons_history WHERE landslide_id = %s", (landslide_id,))
        cur.execute("DELETE FROM landslide_polygons WHERE landslide_id = %s", (landslide_id,))
        cur.execute("DELETE FROM landslide_subsets WHERE landslide_id = %s", (landslide_id,))
        cur.execute("DELETE FROM landslide_planet_stories WHERE landslide_id = %s", (landslide_id,))
        cur.execute("UPDATE landslides SET superseded_by = NULL WHERE superseded_by = %s", (landslide_id,))
        cur.execute("DELETE FROM landslides WHERE id = %s", (landslide_id,))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return HttpResponse(f'Delete failed: {exc}', status=500)
    finally:
        _put_conn(conn)

    # SQLite-side edit metadata (separate DB, outside the PostGIS transaction).
    from .models import LandslideEditMeta
    LandslideEditMeta.objects.filter(landslide_id=landslide_id).delete()

    _invalidate('features', 'home_counts', 'unclassified_count', 'flagged_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    from urllib.parse import quote
    return redirect(f"{reverse('inventory:manage_list')}?deleted={quote(name)}")


@inventory_editor_required
def manage_review(request, landslide_id):
    """Two-stage induction: edit pending-review records before they
    join gen pop. Delegates to manage_edit with review_mode=True so the
    save handler can also set reviewed_at, apply the rule cascade, and
    advance to the next pending record."""
    return manage_edit(request, landslide_id, review_mode=True)


# Edit-form field grouping (manage_edit.html). Drives the section layout and
# the slow/catastrophic show-hide that streamlines data entry. Fields not listed
# here fall into a trailing "Other" group so a newly-added column still surfaces.
# Rule-derived columns live in 'computed' (rendered collapsed). Per-type
# visibility is applied client-side by manage_edit.html using the `vis` class
# computed in _group_edit_fields().
#
# A group's 'fields' list may contain either a plain column name or a
# CHECKBOX BLOCK — {'block': 'Title', 'fields': [...]} — which renders its
# fields as a titled two-column grid instead of a stack of full-width rows.
# Blocks exist because the boolean flags dominate this form by count while
# being the least individually important, so stacking them buried the text
# fields that actually need reading. The grid fills ROW-major (left to right,
# then down), so consecutive pairs share a row — keep related flags adjacent.
_EDIT_FIELD_GROUPS = [
    {'key': 'core', 'title': '', 'fields': [
        'unique_name', 'landslide_type', 'description', 'notes',
        'noted_by', 'owner', 'country', 'ongoing_work']},
    # Landslide features (2026-10-06): one multi-valued picker in place of
    # the eight booleans that used to be scattered as "Failure & deposit
    # character" and "Slow-mass attributes" (molards, tsunamigenic, creeping
    # permafrost mass, …). The picker shows the values that apply to the
    # record's type (FeatureVocab.applies_to) and lets an editor add one.
    # The eight booleans were dropped on 2026-10-07 (drop_feature_mirrors).
    # Stream damming rides here rather than in the catastrophic event group:
    # a slow landslide dams and diverts streams too (27 slow records carried a
    # value with no form field to show it, 2026-10-06).
    {'key': 'features', 'title': 'Landslide features', 'fields': ['features', 'stream_damming']},
    {'key': 'event', 'title': 'Catastrophic event & timing', 'fields': [
        'year_text', 'date_min', 'date_max',
        'seismic_datetime', 'seismic_note', 'seismic_credit']},
    # The creep blocks run weakest evidence to strongest, the order of the
    # creep_behavior rule ladder read upwards (Hig, 2026-10-06). Inside a
    # block: a {'field', 'sub'} entry renders its sub-boxes indented under
    # the parent and enabled only while the parent is ticked (Planet creep is
    # read as landslide-wide unless "Patchy only" says otherwise); a
    # {'group', 'fields'} entry is a titled box inside the block, taking one
    # grid cell; a {'field', 'cell': True} entry keeps a non-checkbox field
    # in one cell instead of spanning the row, so the subtle-evidence picker
    # sits beside the InSAR box (_field_groups.html, _edit_check.html).
    {'key': 'creep', 'title': 'Creep / slow-movement detection', 'fields': [
        'creep_evaluated',
        {'block': 'Geomorphic creep evidence', 'fields': ['geomorph_creep']},
        {'block': 'Subtle creep evidence', 'fields': [
            {'group': 'InSAR', 'fields': [
                'insar_schaefer', 'insar_kim', 'insar_opera', 'insar_other']},
            {'field': 'other_subtle_creep', 'cell': True}]},
        {'block': 'Obvious creep evidence', 'fields': [
            'its_live_creep',
            {'field': 'planet_labs_creep', 'sub': ['planet_labs_patchy_creep']}]},
        ]},
    {'key': 'extent', 'title': 'Volume & site history', 'fields': [
        'volume_site_specific',
        # a slow landslide's history of catastrophic failures — relevant to both
        # types, so it stays visible in the slow form (not hidden with 'event').
        'catastrophic_failure_years']},
    {'key': 'imagery', 'title': 'Imagery & external links', 'fields': [
        'planet_story_link', 'esri_wayback_link', 'google_images_link',
        'sentinel2_link', 'sentinel1_link',
        # Normally set from the map's "set default view" control rather than
        # typed here, but listed so it isn't stranded in the 'Other' catchall.
        'default_map_view']},
    # Collapsed by default: the flag is mainly a scan/filter triage tool and is
    # cleared from the map info-box, not normally edited here — but kept reachable.
    {'key': 'review', 'title': 'Review flag', 'collapsed': True,
     'fields': ['flagged', 'flag_reason']},
    {'key': 'computed', 'title': 'Computed (auto-filled — override only if needed)',
     'collapsed': True, 'fields': [
        'landslide_class', 'size_inclusion', 'creep_behavior', 'insar_creep',
        'volume_preferred', 'volume_method', 'volume_estimated',
        'area_body', 'area_source', 'area_deposit',
        'volume_body', 'volume_source', 'volume_deposit',
        'centroid_albers_x', 'centroid_albers_y', 'centroid_lat', 'centroid_lon']},
]
# Within the creep group, these are slow-only (hidden for catastrophic even
# when creep is being evaluated). creep_evaluated is the gate; the remaining
# creep fields show for slow, or for catastrophic only once the gate is checked.
# glacier_contact rides here for its slow-only visibility (it's a slow-mass
# attribute, not creep evidence — its catastrophic counterpart is the
# tsunamigenic flag in the event group).
_CREEP_SLOW_ONLY = set()   # the slow-mass attributes moved into `features` (2026-10-06)


def group_field_names(entries):
    """Every column name in an _EDIT_FIELD_GROUPS field list, in order, through
    every nesting the list allows: a plain name; a block or group
    ({'block'|'group', 'fields': [...]}); a parent with sub-boxes
    ({'field', 'sub': [...]}); a one-cell field ({'field', 'cell'}). The
    explorer's column grouping (table_data) reads the same list through
    this, so a new nesting form must be added here, not there."""
    out = []
    for e in entries:
        if isinstance(e, str):
            out.append(e)
        elif 'fields' in e:
            out.extend(group_field_names(e['fields']))
        else:
            out.append(e['field'])
            out.extend(e.get('sub', []))
    return out


# Vocabulary columns: free text holding one or more values from a short
# controlled vocabulary, ", "-joined. The edit form renders each as a
# multi-select of the values in use (most common first) with "add a value"
# (_vocab_picker.html). The vocabulary IS the data, so a value added on one
# record is offered on the next and nothing has to be registered; spellings
# were unified by merge_vocab_values (2026-10-06). Everything downstream --
# rules, explorer, export -- still sees the plain string. Add a column here
# and in merge_vocab_values.CANON to give it the same treatment.
VOCAB_COLUMNS = ('other_subtle_creep', 'stream_damming', 'features')


def _value_vocab(column):
    """[{value, n, applies, tip}] for one VOCAB_COLUMNS column, most common
    first. `features` also carries each value's FeatureVocab metadata (which
    type it applies to, its tooltip), and lists vocabulary rows not yet used
    by any record (n = 0) so a freshly added value is offered everywhere."""
    assert column in VOCAB_COLUMNS, column
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT btrim(t) AS v, count(*) AS n
            FROM landslides, unnest(string_to_array({column}, ',')) AS t
            WHERE deprecated_at IS NULL AND btrim(t) <> ''
            GROUP BY 1 ORDER BY 2 DESC, 1
        """)
        out = [{'value': v, 'n': n, 'applies': 'both', 'tip': ''} for v, n in cur.fetchall()]
    except Exception:
        conn.rollback()
        out = []
    finally:
        _put_conn(conn)
    if column == 'features':
        from .models import FeatureVocab
        meta = {r.value: r for r in FeatureVocab.objects.all()}
        seen = set()
        for o in out:
            seen.add(o['value'])
            m = meta.get(o['value'])
            if m:
                o['applies'] = m.applies_to
                o['tip'] = m.description
        for v, m in meta.items():
            if v not in seen:
                out.append({'value': v, 'n': 0, 'applies': m.applies_to, 'tip': m.description})
    return out


@inventory_editor_required
@require_POST
def api_feature_vocab_add(request):
    """The picker's "add a value" for `features`: register a new vocabulary
    value with the editor's applies-to choice (slow | catastrophic | both).
    Body: {value, applies_to}. Returns the row; an existing value (compared
    case-insensitively) is returned rather than duplicated, so a retyped
    value never becomes a second spelling."""
    from .models import FeatureVocab
    try:
        payload = json.loads(request.body.decode('utf-8'))
        value = ' '.join(str(payload.get('value', '')).replace(',', ' ').split())
        applies = str(payload.get('applies_to', 'both'))
    except (ValueError, AttributeError):
        return JsonResponse({'error': 'bad request'}, status=400)
    if not value or len(value) > 120:
        return JsonResponse({'error': 'value required (max 120 chars)'}, status=400)
    if applies not in ('slow', 'catastrophic', 'both'):
        return JsonResponse({'error': 'applies_to must be slow, catastrophic or both'}, status=400)
    row = FeatureVocab.objects.filter(value__iexact=value).first()
    if row is None:
        row = FeatureVocab.objects.create(value=value, applies_to=applies,
                                          created_by=request.user)
    return JsonResponse({'ok': True, 'value': row.value, 'applies': row.applies_to,
                         'tip': row.description})


def _group_edit_fields(form):
    """Bucket a LandslideEditForm's bound fields into _EDIT_FIELD_GROUPS, tagging
    each with a `vis` class the template/JS use for per-type visibility. Returns
    a list of {'meta', 'items': [...]}; unlisted columns trail in an 'Other'
    group so the form never silently drops a field.

    An item is either a field — {'field', 'vis'} — or a checkbox block —
    {'block': title, 'items': [{'field','vis'}, ...]}. The template renders a
    block as a two-column grid; the `vis` classes stay on the individual
    fields so the per-type show/hide keeps working inside a block (a hidden
    grid item just leaves the grid, which is what we want)."""
    seen = set()
    grouped = []

    def vis_for(g, name):
        if g['key'] == 'event':
            return 'grp-event'
        if g['key'] == 'creep':
            if name == 'creep_evaluated':
                return 'creep-gate'
            if name in _CREEP_SLOW_ONLY:
                return 'creep-slow-only'
            return 'creep-detail'
        return ''

    for g in _EDIT_FIELD_GROUPS:
        items = []
        for entry in g['fields']:
            if isinstance(entry, dict):          # checkbox block
                sub = []
                for name in entry['fields']:
                    kids, cell = [], False
                    if isinstance(name, dict) and 'group' in name:   # titled box in a cell
                        inner = [{'field': form[k], 'vis': vis_for(g, k)}
                                 for k in name['fields'] if k in form.fields]
                        seen.update(k for k in name['fields'] if k in form.fields)
                        if inner:
                            sub.append({'group': name['group'], 'items': inner,
                                        'vis': inner[0]['vis']})
                        continue
                    if isinstance(name, dict):      # a parent box with sub-boxes / a cell
                        for k in name.get('sub', []):
                            if k in form.fields:
                                seen.add(k)
                                kids.append({'field': form[k], 'vis': vis_for(g, k)})
                        cell = bool(name.get('cell'))
                        name = name['field']
                    if name not in form.fields:
                        continue
                    seen.add(name)
                    sub.append({'field': form[name], 'vis': vis_for(g, name), 'sub': kids,
                                'cell': cell})
                if sub:
                    items.append({'block': entry.get('block', ''), 'items': sub})
                continue
            if entry not in form.fields:
                continue
            seen.add(entry)
            items.append({'field': form[entry], 'vis': vis_for(g, entry)})
        if items:
            grouped.append({'meta': g, 'items': items})
    rest = [{'field': form[n], 'vis': ''} for n in form.fields if n not in seen]
    if rest:
        grouped.append({'meta': {'key': 'other', 'title': 'Other'}, 'items': rest})
    return grouped


@inventory_editor_required
def manage_edit(request, landslide_id, review_mode=False):
    """Edit a single landslide record. GET = form; POST = validate + UPDATE.

    Form fields and the UPDATE column list are both derived from
    `_discover_editable_columns()` so this view auto-tracks schema changes.

    review_mode=True: the form excludes rule-populated columns (those get
    computed at the end of the review), shows a mini-map of the polygon,
    and on save sets reviewed_at + redirects to the next pending record.
    Records that have already been reviewed bounce back to the regular
    edit form.
    """
    from . import derived
    from .forms import build_landslide_form_class, COMMON_CLASS_VALUES
    from .models import LandslideEditMeta

    rule_targets = {fn.target_column for fn in derived.RULES.values()}

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cols_meta = _discover_editable_columns(cur)
        # In review mode, drop rule-populated columns from the editable
        # form — they get computed at the end of the review, not set by
        # the editor.
        if review_mode:
            cols_meta = [c for c in cols_meta if c['name'] not in rule_targets]
        col_names = [c['name'] for c in cols_meta]
        cols_csv = ', '.join(col_names)
        cur.execute(f"SELECT id, reviewed_at, {cols_csv} FROM landslides WHERE id = %s",
                    (landslide_id,))
        row = cur.fetchone()
        conn.rollback()
    finally:
        _put_conn(conn)
    if not row:
        return JsonResponse({'error': 'not found'}, status=404)

    already_reviewed = row[1] is not None
    if review_mode and already_reviewed:
        # Nothing to do — kick to the regular edit form.
        return redirect('inventory:manage_edit', landslide_id=landslide_id)

    LandslideEditForm = build_landslide_form_class(cols_meta)
    initial = {f: row[i + 2] for i, f in enumerate(col_names)}
    unique_name = initial.get('unique_name', '')
    # Auto-fill the editor's identity into a blank owner / noted_by (same default
    # the file-import preview applies), so a record they touch is credited to
    # them by default. They can override before saving.
    if 'owner' in col_names and not initial.get('owner') and request.user.username:
        initial['owner'] = request.user.username
    # NOT for a promoted record. Everywhere else a blank noted_by fills with
    # the person at the keyboard, because they are the one who noticed it. On a
    # record promoted out of somebody else's inventory they are not, and a
    # blank there is a deliberate answer set by inventory/external.py's
    # promotion rules -- re-suggesting the editor would quietly undo it every
    # time they opened the form.
    _promoted = False
    try:
        from . import external as _ext
        _c = _get_conn()
        try:
            _cur = _c.cursor()
            _promoted = _ext.links_ready(_cur) and bool(_ext.links_of(_cur, landslide_id))
            _c.rollback()
        finally:
            _put_conn(_c)
    except Exception:
        _promoted = False
    if 'noted_by' in col_names and not initial.get('noted_by') and not _promoted:
        _full = (request.user.get_full_name() or '').strip()
        if _full:
            initial['noted_by'] = _full

    error_msg = None
    if request.method == 'POST':
        form = LandslideEditForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            type_changed = ('landslide_type' in col_names
                            and data.get('landslide_type') != initial.get('landslide_type'))
            roles_changed = False
            new_story_slug = None   # set by the planet sync below; archived post-commit

            # Subset memberships submitted as checkboxes named "subset_<id>".
            posted_subset_ids = set()
            for key in request.POST.keys():
                if key.startswith('subset_'):
                    try:
                        posted_subset_ids.add(int(key[len('subset_'):]))
                    except ValueError:
                        pass

            set_clause = ', '.join(f"{f} = %s" for f in col_names)
            values = [data.get(f) for f in col_names]
            values.append(landslide_id)
            # updated_at is server-managed (excluded from the form) and was never
            # stamped by the editor until 2026-10-07; LandslideEditMeta was the
            # only record of an edit.
            update_sql = f"UPDATE landslides SET {set_clause}, updated_at = NOW() WHERE id = %s"

            conn = _get_conn()
            try:
                cur = conn.cursor()
                cur.execute(update_sql, values)
                # Mirror a planet_story_link change into the N:M tables so
                # api_detail (which reads from the join) reflects it
                # immediately; a newly-linked story is probed + archived in
                # the background after commit.
                new_story_slug = planet.sync_story_link(
                    cur, landslide_id,
                    initial.get('planet_story_link'), data.get('planet_story_link'))

                # Sync subset memberships to the checkbox state. Frozen
                # (snapshotted) subsets are excluded from both directions
                # of the diff — their membership can't be changed once a
                # snapshot has captured them, so any attempt to add/remove
                # via a crafted POST is silently dropped. Region-kind
                # subsets are excluded the same way: their membership is
                # computed from the centroid, and a form save must never
                # fight the automation.
                cur.execute("""
                    SELECT DISTINCT subset_id FROM snapshots WHERE subset_id IS NOT NULL
                    UNION
                    SELECT id FROM subsets WHERE kind = 'region'
                """)
                frozen_ids = {r[0] for r in cur.fetchall()}
                cur.execute(
                    "SELECT subset_id FROM landslide_subsets WHERE landslide_id = %s",
                    (landslide_id,),
                )
                current_subset_ids = {r[0] for r in cur.fetchall()}
                to_add    = (posted_subset_ids - current_subset_ids) - frozen_ids
                to_remove = (current_subset_ids - posted_subset_ids) - frozen_ids
                if to_remove:
                    cur.execute(
                        "DELETE FROM landslide_subsets "
                        "WHERE landslide_id = %s AND subset_id = ANY(%s::int[])",
                        (landslide_id, list(to_remove)),
                    )
                if to_add:
                    cur.executemany(
                        "INSERT INTO landslide_subsets (landslide_id, subset_id) "
                        "VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        [(landslide_id, sid) for sid in to_add],
                    )

                # Polygon role edits (source/body/deposit), submitted as
                # polygon_role_<id>. Exposed so a mis-typed landslide can be
                # fully corrected: switching landslide_type also needs the role
                # to match (slow→body; catastrophic→source/deposit) or the
                # centroid rule won't resolve. The cascade below recomputes.
                cur.execute("SELECT id, role FROM landslide_polygons WHERE landslide_id = %s",
                            (landslide_id,))
                poly_ids = []
                for pid, cur_role in cur.fetchall():
                    poly_ids.append(pid)
                    posted = request.POST.get(f'polygon_role_{pid}')
                    if posted in ('source', 'body', 'deposit') and posted != cur_role:
                        cur.execute(
                            "UPDATE landslide_polygons SET role = %s WHERE id = %s AND landslide_id = %s",
                            (posted, pid, landslide_id),
                        )
                        roles_changed = True

                # Primary polygon (the one that defines the centroid), submitted
                # as polygon_primary. Set is_primary on the chosen polygon and
                # clear it on the rest — lets the editor fix a wrong primary
                # (e.g. a deposit marked primary). The cascade recomputes the
                # centroid from the new primary.
                try:
                    posted_primary = int(request.POST.get('polygon_primary') or 0)
                except (TypeError, ValueError):
                    posted_primary = 0
                if posted_primary and posted_primary in poly_ids:
                    cur.execute(
                        "UPDATE landslide_polygons SET is_primary = (id = %s) "
                        "WHERE landslide_id = %s", (posted_primary, landslide_id))
                    roles_changed = True

                conn.commit()
            except Exception as exc:
                conn.rollback()
                error_msg = f'Update failed: {exc}'
            finally:
                _put_conn(conn)

            if not error_msg and (review_mode or roles_changed or type_changed):
                # Apply the per-record rule cascade (centroids, areas, volumes,
                # class — same as the batch rule-apply) so computed columns stay
                # consistent. Runs on induction (review) and whenever a
                # geometry-affecting field changed (landslide_type / polygon
                # role). On review it also stamps reviewed_at. One transaction;
                # failure leaves the record unreviewed/unchanged.
                from .derived import apply_rules_for_landslide
                conn = _get_conn()
                try:
                    cur = conn.cursor()
                    apply_rules_for_landslide(cur, landslide_id)
                    if review_mode:
                        cur.execute(
                            "UPDATE landslides SET reviewed_at = NOW() WHERE id = %s",
                            (landslide_id,),
                        )
                    conn.commit()
                except Exception as exc:
                    conn.rollback()
                    error_msg = f'Rule cascade failed: {exc}'
                finally:
                    _put_conn(conn)

            if not error_msg:
                planet.ensure_archived_async(new_story_slug)
                LandslideEditMeta.objects.update_or_create(
                    landslide_id=landslide_id,
                    defaults={'last_edited_by': request.user},
                )
                _invalidate('features', 'home_counts', 'unclassified_count',
                            'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

                if review_mode:
                    # Find the next pending record (recent-upload first).
                    next_id = _first_pending_landslide()
                    if next_id is not None:
                        return redirect('inventory:manage_review', landslide_id=next_id)
                    # Queue empty: back to the map (it restores the view the
                    # editor left, which is where they were drawing), not
                    # the records list (Hig, 2026-12-17).
                    return redirect('inventory:home')
                return redirect('inventory:manage_edit', landslide_id=landslide_id)
    else:
        form = LandslideEditForm(initial=initial)

    # Planet Stories + subset memberships for the template. Single conn,
    # two queries.
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT ps.slug, ps.story_type, ps.mp4_archived_at, ps.mp4_size_bytes
            FROM landslide_planet_stories lps
            JOIN planet_stories ps ON ps.slug = lps.slug
            WHERE lps.landslide_id = %s
            ORDER BY lps.sort_order, ps.slug
        """, (landslide_id,))
        story_rows = cur.fetchall()

        cur.execute("""
            SELECT s.id, s.slug, s.name, s.is_publication,
                   EXISTS (
                       SELECT 1 FROM landslide_subsets lps
                       WHERE lps.subset_id = s.id AND lps.landslide_id = %s
                   ) AS is_member,
                   EXISTS (
                       SELECT 1 FROM snapshots sn WHERE sn.subset_id = s.id
                   ) AS is_frozen,
                   s.kind = 'region' AS is_region
            FROM subsets s
            ORDER BY s.is_publication DESC, s.name
        """, (landslide_id,))
        subset_rows = cur.fetchall()

        from . import photos as _photos
        photos_json = json.dumps(_photos.photos_for_landslide(cur, landslide_id))
        conn.rollback()
    finally:
        _put_conn(conn)
    # Tag subsets → checkbox group; region subsets → read-only chips (their
    # membership is computed from the centroid and refreshed by the cascade).
    all_subsets_for_form = [
        {'id': r[0], 'slug': r[1], 'name': r[2],
         'is_publication': r[3], 'is_member': r[4], 'is_frozen': r[5]}
        for r in subset_rows if not r[6]
    ]
    region_memberships = [
        {'slug': r[1], 'name': r[2]}
        for r in subset_rows if r[6] and r[4]
    ]
    planet_stories = [{
        'slug':        r[0],
        'story_type':  r[1],
        'is_archived': r[1] == 'timelapse' and r[2] is not None,
        'planet_url':  f'https://www.planet.com/stories/{r[0]}',
        'mp4_url':     f'/inventory/planet/{r[0]}.mp4'
                       if r[1] == 'timelapse' and r[2] is not None else None,
        'mp4_size_kb': (r[3] // 1024) if r[3] else None,
    } for r in story_rows]

    # Review-mode extras: polygon GeoJSON for the mini-map, plus the
    # remaining-pending count so the editor knows how far along they are.
    # Polygon GeoJSON for the preview mini-map — built in BOTH modes now (the
    # edit form gets the same imagery-switchable map as review, for slow-change
    # comparison via AHAP). ::text yields JSON-encoded text we embed via |safe.
    polygons_geojson = None
    pending_remaining = None
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(LANDSLIDE_POLYGONS_SQL, (landslide_id,))
        polygons_geojson = cur.fetchone()[0]
        if review_mode:
            cur.execute("SELECT COUNT(*) FROM landslides WHERE reviewed_at IS NULL")
            pending_remaining = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)

    # Imagery-link suggestions seeded from the centroid (ESRI Wayback + Google).
    # Pending records haven't run the rule cascade yet (centroid_lat/lon NULL),
    # so fall back to the centroid of the polygons' union.
    imagery_suggestions = {}
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT COALESCE(l.centroid_lat, ST_Y(ST_Centroid(ST_Collect(p.geom)))),
                   COALESCE(l.centroid_lon, ST_X(ST_Centroid(ST_Collect(p.geom))))
            FROM landslides l
            LEFT JOIN landslide_polygons p ON p.landslide_id = l.id
            WHERE l.id = %s
            GROUP BY l.id, l.centroid_lat, l.centroid_lon
        """, (landslide_id,))
        crow = cur.fetchone()
        conn.rollback()
    finally:
        _put_conn(conn)
    if crow:
        imagery_suggestions = _imagery_suggestions(crow[0], crow[1])

    # Polygons (id, role) so the form can expose role editing — needed to fully
    # correct a mis-typed landslide (type switch + matching role).
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, role, is_primary FROM landslide_polygons "
            "WHERE landslide_id = %s ORDER BY id", (landslide_id,))
        polygons = [{'id': r[0], 'role': r[1], 'is_primary': r[2]} for r in cur.fetchall()]
        conn.rollback()
    finally:
        _put_conn(conn)

    # Hard-delete impact summary (superusers only) — itemizes what a permanent
    # delete would remove, for the danger-zone warning.
    delete_impact = None
    if request.user.is_superuser:
        conn = _get_conn()
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT (SELECT COUNT(*) FROM landslide_polygons         WHERE landslide_id = %s),
                       (SELECT COUNT(*) FROM landslide_polygons_history  WHERE landslide_id = %s),
                       (SELECT COUNT(*) FROM landslide_subsets           WHERE landslide_id = %s),
                       (SELECT COUNT(*) FROM landslide_planet_stories    WHERE landslide_id = %s),
                       (SELECT COUNT(*) FROM landslides                  WHERE superseded_by = %s)
            """, (landslide_id,) * 5)
            pc, hc, sc, plc, supc = cur.fetchone()
            conn.rollback()
        finally:
            _put_conn(conn)
        delete_impact = {'polygons': pc, 'history': hc, 'subsets': sc,
                         'planet_stories': plc, 'superseding_ptrs': supc}

    # Vocabulary columns render as a multi-select; the list rides on the
    # field object (read in _edit_field.html as field.field.picker).
    for col in VOCAB_COLUMNS:
        if col in form.fields:
            form.fields[col].picker = _value_vocab(col)
    template = 'inventory/manage_review.html' if review_mode else 'inventory/manage_edit.html'
    return render(request, template, {
        'form':              form,
        # Grouped bound-fields for the sectioned, type-aware layout — used by
        # both the edit and review forms. In review mode the form already
        # excludes rule-target columns, so the 'computed' group is empty and
        # simply doesn't render.
        'field_groups':      _group_edit_fields(form),
        'landslide_id':      landslide_id,
        'unique_name':       unique_name,
        'landslide_type':    initial.get('landslide_type', ''),
        'imagery_suggestions': imagery_suggestions,
        'polygons':          polygons,
        'slug':              _slug_for_id(landslide_id),
        'editable_fields':   col_names,
        'common_classes':    COMMON_CLASS_VALUES,
        'error_msg':         error_msg,
        'planet_stories':    planet_stories,
        'all_subsets':       all_subsets_for_form,
        'region_memberships': region_memberships,
        'planet_msg':        request.GET.get('planet_msg', ''),
        'photos_json':       photos_json,
        'review_mode':       review_mode,
        'polygons_geojson':  polygons_geojson,
        'pending_remaining': pending_remaining,
        'delete_impact':     delete_impact,
        'can_hard_delete':   request.user.is_superuser,
    })


def _first_pending_landslide():
    """Return the id of the most-recently-created pending-review record,
    or None if everything's been inducted. Recent-upload-first ordering
    means freshly uploaded batches get reviewed before any older
    pending records that may have accumulated."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id FROM landslides
            WHERE reviewed_at IS NULL
            ORDER BY created_at DESC
            LIMIT 1
        """)
        row = cur.fetchone()
        return row[0] if row else None
    finally:
        _put_conn(conn)


# Planet Stories archive helpers — mirror the management command's logic.
_PLANET_STORY_PREFIX = 'https://www.planet.com/stories/'
_GCS_MP4_URL_TEMPLATE = 'https://storage.googleapis.com/planet-t2/{slug}/movie.mp4'


def _planet_slug_from_url(url):
    from pathlib import Path
    u = (url or '').strip()
    if not u.startswith(_PLANET_STORY_PREFIX):
        return None
    rest = u[len(_PLANET_STORY_PREFIX):].split('?', 1)[0].split('#', 1)[0]
    return rest.rstrip('/') or None


def _planet_mp4_path(slug):
    from pathlib import Path
    from django.conf import settings
    return Path(settings.BASE_DIR) / 'data' / 'planet_stories' / f'{slug}.mp4'


# Slug shape allowed by the serving URL — must match the regex in urls.py.
# Planet's slugs are [A-Za-z0-9_-]+ in practice.
_PLANET_SLUG_RE = re.compile(r'^[A-Za-z0-9_-]+$')

# Snapshot slug shape — lower-only by convention (we control these); the regex
# in urls.py is stricter than this. Used to validate the slug at the view
# layer as a defense-in-depth check before filesystem access.
_SNAPSHOT_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]*$')


def snapshot_index(request):
    """Public listing of all published snapshots.

    Pulled from the snapshots table. Order is most-recent first so the
    list reflects current publication state.
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT s.slug, s.name, s.description, s.created_at, s.created_by,
                   s.n_landslides, s.n_polygons, s.citation_info,
                   sub.slug, sub.name
            FROM snapshots s
            LEFT JOIN subsets sub ON sub.id = s.subset_id
            ORDER BY s.created_at DESC
        """)
        rows = cur.fetchall()
        conn.rollback()
    finally:
        _put_conn(conn)
    snapshots = [{
        'slug':          r[0],
        'name':          r[1],
        'description':   r[2],
        'created_at':    r[3],
        'created_by':    r[4],
        'n_landslides':  r[5],
        'n_polygons':    r[6],
        'citation_info': r[7],
        'subset_slug':   r[8],
        'subset_name':   r[9],
    } for r in rows]
    return render(request, 'inventory/snapshots_index.html',
                  {'snapshots': snapshots})


@require_safe
def snapshot_serve(request, slug, rest=''):
    """Serve a file inside a published snapshot bundle.

    Maps /inventory/archive/<slug>/<rest> to data/snapshots/<slug>/<rest>,
    with two conveniences:
      * empty <rest> (i.e. /archive/<slug>/) → index.html
      * <rest> ending with `/` → look for index.json or index.html inside

    Static (immutable-ish) content with a 1-day cache lifetime — long enough
    to be cheap, short enough that future surgical fixes (e.g. patching an
    EOX basemap URL in an old snapshot) propagate to readers within 24 hours.
    """
    import mimetypes
    if not _SNAPSHOT_SLUG_RE.match(slug or ''):
        return HttpResponseNotFound()
    base = (Path(settings.BASE_DIR) / 'data' / 'snapshots' / slug).resolve()
    if not base.is_dir():
        return HttpResponseNotFound()

    rest = rest or ''
    if rest in ('', '/'):
        candidate = base / 'index.html'
    elif rest.endswith('/'):
        # Try JSON first (API path), then HTML.
        json_path = base / rest / 'index.json'
        html_path = base / rest / 'index.html'
        candidate = json_path if json_path.is_file() else html_path
    else:
        # Directory-style URL without a trailing slash (e.g. `rules` or
        # `rules/area_body`) — redirect to the slashed form so the HTML's
        # relative paths resolve from the correct base. Django's
        # APPEND_SLASH middleware doesn't fire here because the URL
        # pattern itself matched; the view has to do the redirect.
        if (base / rest).is_dir() and not (base / rest).is_file():
            return redirect(request.path + '/', permanent=True)
        candidate = base / rest

    try:
        candidate = candidate.resolve()
    except (OSError, ValueError):
        return HttpResponseNotFound()

    # Stay inside the snapshot dir — no traversal.
    try:
        candidate.relative_to(base)
    except ValueError:
        return HttpResponseNotFound()

    if not candidate.is_file():
        return HttpResponseNotFound()

    ctype, _enc = mimetypes.guess_type(str(candidate))
    if ctype is None:
        ctype = 'application/octet-stream'
    resp = FileResponse(candidate.open('rb'), content_type=ctype)
    resp['Content-Length'] = str(candidate.stat().st_size)
    resp['Cache-Control'] = 'public, max-age=86400'
    return resp


@require_safe
def serve_planet_mp4(request, slug):
    """Stable serving URL for archived Planet Story MP4s.

    Load-bearing: snapshot bundles embed this URL. The storage backend can
    change over time, but the URL pattern must not. The slug regex prevents
    path traversal; the file existence check provides the 404.
    """
    if not _PLANET_SLUG_RE.match(slug or ''):
        return HttpResponseNotFound()
    path = _planet_mp4_path(slug)
    if not path.is_file():
        return HttpResponseNotFound()
    resp = FileResponse(path.open('rb'), content_type='video/mp4')
    resp['Content-Length'] = str(path.stat().st_size)
    # Slugs are immutable identifiers, so we can cache aggressively. If we
    # ever re-encode an MP4 under the same slug, bump the slug or invalidate
    # via a query string from the page that embeds it.
    resp['Cache-Control'] = 'public, max-age=31536000, immutable'
    resp['Accept-Ranges'] = 'bytes'
    return resp


@inventory_editor_required
def manage_edit_fetch_planet(request, landslide_id):
    """Download the Planet Story MP4 referenced by this landslide.

    POST-only. Reads `planet_story_link` from the DB, derives the GCS asset
    URL, streams it to `data/planet_stories/<slug>.mp4`, and redirects back
    to the edit page with a `planet_msg=` flag for a flash-style banner.
    Skips silently (no-op) if the slug is already cached.
    """
    import urllib.request
    if request.method != 'POST':
        return redirect('inventory:manage_edit', landslide_id=landslide_id)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT planet_story_link FROM landslides WHERE id = %s",
                    (landslide_id,))
        row = cur.fetchone()
        conn.rollback()
    finally:
        _put_conn(conn)
    if not row:
        return redirect('inventory:manage_edit', landslide_id=landslide_id)

    slug = _planet_slug_from_url(row[0])
    if not slug:
        return redirect(f"{reverse('inventory:manage_edit', kwargs={'landslide_id': landslide_id})}"
                        f"?planet_msg=no_slug")
    dest = _planet_mp4_path(slug)
    if dest.exists():
        return redirect(f"{reverse('inventory:manage_edit', kwargs={'landslide_id': landslide_id})}"
                        f"?planet_msg=already_cached")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix('.mp4.part')
    msg = 'ok'
    try:
        req = urllib.request.Request(
            _GCS_MP4_URL_TEMPLATE.format(slug=slug),
            headers={'User-Agent': 'landslidescience-archive/1'},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            with open(tmp, 'wb') as f:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk: break
                    f.write(chunk)
        tmp.rename(dest)
    except Exception as exc:
        if tmp.exists(): tmp.unlink()
        msg = f'error:{exc.__class__.__name__}'

    return redirect(f"{reverse('inventory:manage_edit', kwargs={'landslide_id': landslide_id})}"
                    f"?planet_msg={msg}")


def export_download(request):
    """Download a zip of the inventory as GeoJSON + QGIS .qml styles.

    Public — same data the map already serves via /api/features and
    /api/polygons, bundled into a single QGIS-ready archive.
    """
    from .io_geojson import build_export_bundle
    urls = {
        'map':     request.build_absolute_uri(reverse('inventory:home')),
        'methods': request.build_absolute_uri(reverse('inventory:methods')),
    }
    body, fname = build_export_bundle(urls=urls)
    resp = HttpResponse(body, content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="{fname}"'
    return resp


_IMPORT_STAGE_DIR = '/tmp/landslidescience_imports'


@inventory_editor_required
def manage_import(request):
    """GET = upload form; POST = parse, stage, render diff preview."""
    from .io_geojson import parse_upload, compute_diff, ImportError_
    import os as _os
    import uuid as _uuid

    if request.method == 'POST' and 'upload' in request.FILES:
        f = request.FILES['upload']
        try:
            ls_fc, po_fc, manifest = parse_upload(f.read(), filename=f.name)
        except ImportError_ as e:
            return render(request, 'inventory/manage_import.html', {'error': str(e)})

        diff = compute_diff(ls_fc, po_fc)

        # Stash for the apply step. /tmp is acceptable; large enough for ~10MB JSON.
        _os.makedirs(_IMPORT_STAGE_DIR, exist_ok=True)
        token = _uuid.uuid4().hex
        path = _os.path.join(_IMPORT_STAGE_DIR, f'{token}.json')
        with open(path, 'w') as f:
            json.dump({'landslides': ls_fc, 'landslide_polygons': po_fc}, f)

        # Subsets dropdown: exclude any subset that's already been
        # snapshotted — those are frozen artifacts and shouldn't grow
        # silently after a publication. (The check is by FK from
        # snapshots.subset_id; a snapshot for the full inventory has
        # NULL subset_id so it doesn't freeze any specific subset.)
        # Region-kind subsets are excluded too: their membership is computed
        # from the centroid (inventory/regions.py), never assigned.
        from .forms import build_landslide_form_class
        conn = _get_conn()
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT s.slug, s.name
                FROM subsets s
                WHERE s.kind != 'region'
                  AND NOT EXISTS (
                    SELECT 1 FROM snapshots sn WHERE sn.subset_id = s.id
                )
                ORDER BY s.is_publication DESC, s.name
            """)
            subsets = [{'slug': r[0], 'name': r[1]} for r in cur.fetchall()]
            cols_meta = _discover_editable_columns(cur)
            conn.rollback()
        finally:
            _put_conn(conn)

        # Common-fields form: editor fills whatever should apply uniformly
        # to every new record in this upload; blanks pass through. Exclude
        # rule-populated columns (centroid_lat, area_*, volume_*, etc. —
        # these get re-derived from polygons after import) and unique_name
        # (must be unique per record, so it makes no sense as a batch value).
        from . import derived
        rule_targets = {fn.target_column for fn in derived.RULES.values()}
        common_exclude = rule_targets | {'unique_name'}
        CommonForm = build_landslide_form_class(cols_meta, all_optional=True,
                                                 exclude=common_exclude)
        # Defaults from the editor's user record. `owner` uses the short
        # username (canonical identifier across the system); `noted_by`
        # uses the editor's full name (the display credit on map detail
        # popups). Editor can override either before applying.
        initial = {}
        if request.user.username:
            initial['owner'] = request.user.username
        full_name = (request.user.get_full_name() or '').strip()
        if full_name:
            initial['noted_by'] = full_name
        common_form = CommonForm(initial=initial or None)

        from . import io_geojson as _iog
        return render(request, 'inventory/manage_import_preview.html', {
            'diff':            diff,
            'manifest':        manifest,
            'token':           token,
            'filename':        request.FILES['upload'].name,
            'subsets':         subsets,
            'common_form':     common_form,
            'COLLISION_IOU':   _iog.COLLISION_IOU,
            'COLLISION_NEAR_M': _iog.COLLISION_NEAR_M,
        })

    return render(request, 'inventory/manage_import.html', {})


@inventory_editor_required
def manage_import_apply(request):
    """POST: apply a previously-staged import by token."""
    from .io_geojson import apply_import, ImportError_

    import os as _os

    if request.method != 'POST' or not request.POST.get('token'):
        return redirect('inventory:manage_import')
    token = request.POST['token']
    if not token.replace('-', '').isalnum():
        return redirect('inventory:manage_import')
    path = _os.path.join(_IMPORT_STAGE_DIR, f'{token}.json')
    if not _os.path.exists(path):
        return render(request, 'inventory/manage_import.html', {
            'error': 'Staged import expired or not found. Please re-upload.',
        })

    with open(path) as f:
        staged = json.load(f)
    ls_fc = staged['landslides']
    po_fc = staged['landslide_polygons']
    subset_slug = (request.POST.get('subset_slug') or '').strip() or None

    # Common fields the editor wants applied to all new landslides in this
    # upload. The form factory parses + coerces them by column type; we
    # only keep the entries the editor actually filled in (non-blank).
    from .forms import build_landslide_form_class
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cols_meta = _discover_editable_columns(cur)
        conn.rollback()
    finally:
        _put_conn(conn)
    from . import derived
    rule_targets = {fn.target_column for fn in derived.RULES.values()}
    common_exclude = rule_targets | {'unique_name'}
    CommonForm = build_landslide_form_class(cols_meta, all_optional=True,
                                             exclude=common_exclude)
    common_form = CommonForm(request.POST)
    common_fields = {}
    if common_form.is_valid():
        for k, v in common_form.cleaned_data.items():
            # Blank string / unticked checkbox / unset field → don't impose
            # on the import. Anything else overrides per-record values.
            if v in (None, '', False):
                continue
            common_fields[k] = v

    try:
        summary = apply_import(
            ls_fc, po_fc, request.user,
            subset_slug=subset_slug,
            common_fields=common_fields,
        )
    except ImportError_ as e:
        return render(request, 'inventory/manage_import.html', {'error': str(e)})

    # Cache invalidation — landslide data changed.
    _invalidate('features', 'home_counts', 'unclassified_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    # Cleanup the stage file
    try:
        _os.remove(path)
    except OSError:
        pass

    # If new landslides were inserted, send the editor straight into the
    # review queue (most-recent-upload first). Pure UPDATE flows fall back
    # to the done page since no records need induction.
    if summary.get('landslides_inserted'):
        next_id = _first_pending_landslide()
        if next_id is not None:
            return redirect('inventory:manage_review', landslide_id=next_id)

    return render(request, 'inventory/manage_import_done.html', {'summary': summary})


# Geometry written from Terra Draw (simple WGS84 Polygon) coerced to the
# landslide_polygons MULTIPOLYGON/4326 column: set SRID explicitly, make valid,
# force polygonal output (drop stray points/lines a self-touch can produce),
# then promote to MultiPolygon.
_GEOM_WRITE_EXPR = ("ST_Multi(ST_CollectionExtract("
                    "ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)), 3))")
_POLY_MIN_AREA_M2 = 1.0          # reject degenerate / collapsed polygons
_POLY_ROLES = ('source', 'body', 'deposit')


def _snapshot_polygon(cur, polygon_id, landslide_id, operation, user):
    """Copy a polygon's CURRENT row into landslide_polygons_history before an
    UPDATE/DELETE overwrites or removes it. Runs inside the caller's
    transaction so the snapshot and the write commit (or roll back) together."""
    uid = getattr(user, 'id', None)
    cur.execute("""
        INSERT INTO landslide_polygons_history
            (polygon_id, landslide_id, role, area, geom, operation, edited_by_id)
        SELECT id, landslide_id, role, area, geom, %s, %s
        FROM landslide_polygons WHERE id = %s
    """, (operation, uid, polygon_id))


@inventory_editor_required
@require_POST
def manage_polygon_detach(request, landslide_id):
    """Move ONE polygon off this landslide and back into the caller's draw
    staging, so it re-enters the normal name → preview → commit flow.

    The usual cause is a name collision: a polygon drawn for a genuinely new
    landslide got absorbed into an existing same-named one (see the attach
    opt-in in manage_draw_commit). Deleting and redrawing loses the geometry;
    this keeps it. `provisional_polygons` needs only (editor, name, role,
    geom), so the round trip reuses every existing screen rather than adding
    a second "create a landslide" form.

    JSON body: {polygon_id, unique_name}. The pre-detach row is snapshotted to
    landslide_polygons_history (operation='delete') exactly as a delete would
    be, so the audit trail is unbroken and it stays recoverable.
    Returns {ok, staged_name} or {ok:false, error}."""
    from . import derived

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Bad JSON body.'}, status=400)

    try:
        polygon_id = int(payload.get('polygon_id'))
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'polygon_id is required.'}, status=400)
    new_name = (payload.get('unique_name') or '').strip()
    if not new_name:
        return JsonResponse({'ok': False, 'error':
                             'A name for the detached landslide is required.'}, status=400)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT role, landslide_id FROM landslide_polygons WHERE id = %s",
                    (polygon_id,))
        row = cur.fetchone()
        if not row or row[1] != int(landslide_id):
            conn.rollback()
            return JsonResponse({'ok': False, 'error':
                                 'That polygon is not on this landslide.'}, status=404)
        role = row[0]

        # Refuse to strand a landslide with no geometry — deprecate the whole
        # record instead if that is really what's wanted.
        cur.execute("SELECT count(*) FROM landslide_polygons WHERE landslide_id = %s",
                    (landslide_id,))
        if (cur.fetchone()[0] or 0) <= 1:
            conn.rollback()
            return JsonResponse({'ok': False, 'error':
                                 'This is the landslide\'s only polygon — detaching it '
                                 'would leave an empty record. Deprecate the landslide '
                                 'instead.'}, status=409)

        # A staged name that already exists would just be re-absorbed on commit.
        cur.execute("SELECT 1 FROM landslides WHERE lower(unique_name) = lower(%s) "
                    "AND deprecated_at IS NULL", (new_name,))
        if cur.fetchone():
            conn.rollback()
            return JsonResponse({'ok': False, 'error':
                                 f'"{new_name}" already exists — pick a distinct name, '
                                 f'or this would merge straight back in.'}, status=409)

        _snapshot_polygon(cur, polygon_id, landslide_id, 'delete', request.user)
        cur.execute("""
            INSERT INTO provisional_polygons (editor_id, unique_name, role, geom)
            SELECT %s, %s, role, geom FROM landslide_polygons WHERE id = %s
        """, (request.user.id, new_name, polygon_id))
        cur.execute("DELETE FROM landslide_polygons WHERE id = %s", (polygon_id,))

        # The source landslide just lost geometry: re-assert the is_primary
        # convention and recompute area/centroid/size/class.
        derived.normalize_primary(cur, landslide_id)
        derived.apply_rules_for_landslide(cur, landslide_id)
        conn.commit()
    except Exception as exc:                                    # noqa: BLE001
        conn.rollback()
        return JsonResponse({'ok': False, 'error':
                             f'Detach failed — nothing changed. {exc}'}, status=500)
    finally:
        _put_conn(conn)

    from .models import LandslideEditMeta
    LandslideEditMeta.objects.update_or_create(
        landslide_id=landslide_id, defaults={'last_edited_by': request.user})
    _invalidate('features', 'home_counts', 'unclassified_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')
    return JsonResponse({'ok': True, 'staged_name': new_name, 'role': role})


@inventory_editor_required
@require_POST
def manage_polygons_save(request, landslide_id):
    """Persist in-app polygon geometry edits for one landslide.

    JSON body: {updates:[{db_id, geometry}], inserts:[{role, geometry}],
    deletes:[db_id, ...]} where geometry is a GeoJSON Polygon (WGS84) from
    Terra Draw. Pre-edit rows are snapshotted to landslide_polygons_history;
    all writes run in one transaction, then the rule cascade recomputes
    area/centroid/size/class, the edit is audited, and caches are invalidated.
    Returns {ok, summary} or {ok:false, error}."""
    from . import derived

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)

    updates = payload.get('updates') or []
    inserts = payload.get('inserts') or []
    deletes = payload.get('deletes') or []

    conn = _get_conn()
    try:
        cur = conn.cursor()

        cur.execute("SELECT landslide_type FROM landslides WHERE id = %s", (landslide_id,))
        row = cur.fetchone()
        if not row:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Landslide not found.'}, status=404)
        cur.execute("SELECT id FROM landslide_polygons WHERE landslide_id = %s",
                    (landslide_id,))
        current_ids = {r[0] for r in cur.fetchall()}

        try:
            del_ids = {int(d) for d in deletes}
            upd_ids = {int(u['db_id']) for u in updates}
        except (TypeError, ValueError, KeyError):
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Malformed update/delete ids.'}, status=400)

        bad = (del_ids | upd_ids) - current_ids
        if bad:
            conn.rollback()
            return JsonResponse(
                {'ok': False, 'error': f'Polygon id(s) {sorted(bad)} are not on this landslide.'},
                status=400)

        # A landslide must retain at least one polygon.
        if not (current_ids - del_ids) and not inserts:
            conn.rollback()
            return JsonResponse(
                {'ok': False, 'error': 'A landslide must keep at least one polygon. '
                                       'Deprecate the record instead of deleting all geometry.'},
                status=400)

        def _area_m2(geojson_str):
            cur.execute(f"SELECT ST_Area(ST_Transform({_GEOM_WRITE_EXPR}, 3338))",
                        (geojson_str,))
            return cur.fetchone()[0] or 0.0

        n_upd = n_ins = n_del = 0

        # ---- DELETE (snapshot first) ----
        for did in del_ids:
            _snapshot_polygon(cur, did, landslide_id, 'delete', request.user)
            cur.execute("DELETE FROM landslide_polygons WHERE id = %s", (did,))
            n_del += 1

        # ---- UPDATE geometry (skip true no-ops; snapshot before rewrite) ----
        for u in updates:
            did = int(u['db_id'])
            gj = json.dumps(u['geometry'])
            cur.execute(f"SELECT ST_Equals(geom, {_GEOM_WRITE_EXPR}) "
                        f"FROM landslide_polygons WHERE id = %s", (gj, did))
            if cur.fetchone()[0]:
                continue  # unchanged — never rewrite (keeps round-trip pristine)
            if _area_m2(gj) < _POLY_MIN_AREA_M2:
                conn.rollback()
                return JsonResponse(
                    {'ok': False, 'error': f'Polygon {did} collapsed to near-zero area.'},
                    status=400)
            _snapshot_polygon(cur, did, landslide_id, 'update', request.user)
            cur.execute(f"UPDATE landslide_polygons SET geom = {_GEOM_WRITE_EXPR} "
                        f"WHERE id = %s", (gj, did))
            n_upd += 1

        # ---- INSERT new polygons (role required) ----
        for ins in inserts:
            role = (ins.get('role') or '').strip().lower()
            if role not in _POLY_ROLES:
                conn.rollback()
                return JsonResponse(
                    {'ok': False, 'error': f'Invalid role "{role}". Use source / body / deposit.'},
                    status=400)
            gj = json.dumps(ins.get('geometry'))
            if _area_m2(gj) < _POLY_MIN_AREA_M2:
                conn.rollback()
                return JsonResponse(
                    {'ok': False, 'error': 'A drawn polygon has near-zero area.'}, status=400)
            cur.execute(
                f"INSERT INTO landslide_polygons (landslide_id, role, geom) "
                f"VALUES (%s, %s, {_GEOM_WRITE_EXPR})",
                (landslide_id, role, gj))
            n_ins += 1

        # Re-assert the primary convention over the changed polygon set (adds
        # AND deletes — deleting the primary source must promote another), then
        # recompute area/centroid/size_inclusion/class from the new geometry.
        derived.normalize_primary(cur, landslide_id)
        derived.apply_rules_for_landslide(cur, landslide_id)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse(
            {'ok': False, 'error': f'Save failed — no changes were saved. {exc}'},
            status=500)
    finally:
        _put_conn(conn)

    from .models import LandslideEditMeta
    LandslideEditMeta.objects.update_or_create(
        landslide_id=landslide_id, defaults={'last_edited_by': request.user})
    _invalidate('features', 'home_counts', 'unclassified_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    # Return the recomputed geometry-derived fields + the current polygons so the
    # editor can refresh them in place WITHOUT a page reload — a reload would
    # discard any unsaved edits the user has in the form (e.g. description).
    _DERIVED_COLS = ['area_body', 'area_source', 'area_deposit',
                     'centroid_lat', 'centroid_lon', 'centroid_albers_x', 'centroid_albers_y',
                     'volume_body', 'volume_source', 'volume_deposit',
                     'volume_estimated', 'volume_preferred', 'size_inclusion', 'landslide_class']
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT {', '.join(_DERIVED_COLS)} FROM landslides WHERE id = %s",
                    (landslide_id,))
        row = cur.fetchone()
        derived_vals = dict(zip(_DERIVED_COLS, row)) if row else {}
        cur.execute("""
            SELECT json_build_object('type', 'FeatureCollection', 'features',
                COALESCE(json_agg(json_build_object(
                    'type', 'Feature', 'geometry', ST_AsGeoJSON(geom, 15)::json,
                    'properties', json_build_object('db_id', id, 'role', role, 'is_primary', is_primary)
                )), '[]'::json))
            FROM landslide_polygons WHERE landslide_id = %s
        """, (landslide_id,))
        polygons = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)

    return JsonResponse({'ok': True,
                         'summary': {'updated': n_upd, 'inserted': n_ins, 'deleted': n_del},
                         'derived': derived_vals, 'polygons': polygons})


# ---------------------------------------------------------------------------
# Per-field autosave (edit/review form). Each scalar field saves on blur via
# manage_edit_field; rule-input fields re-run the cascade and return the
# updated derived columns so the form refreshes in place.
# ---------------------------------------------------------------------------
_HUMAN_DATE_FORMATS = ('%Y-%m-%d', '%d-%b-%Y', '%d %b %Y', '%d-%B-%Y',
                       '%d %B %Y', '%m/%d/%Y')


def _parse_human_date(s):
    import datetime as _dt
    s = (s or '').strip()
    if not s:
        return None
    for fmt in _HUMAN_DATE_FORMATS:
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    # Anything else people write (September 14, 2010; 14Sep2010): the
    # site-wide reader, which must come back with a single day.
    from landslidescience.dates import parse_day
    try:
        return parse_day(s)
    except ValueError:
        raise ValueError(f'Unrecognized date "{s}" — try 14-Sep-2010.')


def _coerce_field_value(udt, value):
    """Coerce a JSON value to the column's Python type for a single-field save.
    Raises ValueError with an editor-friendly message on bad input."""
    import datetime as _dt
    if value is None:
        return None
    if udt == 'bool':
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ('true', 't', 'yes', 'y', '1', 'on'):
            return True
        if s in ('false', 'f', 'no', 'n', '0', '', 'off'):
            return False
        raise ValueError(f'Expected yes/no, got "{value}".')
    if udt == 'date':
        return _parse_human_date(value) if isinstance(value, str) else value
    if udt == 'timestamptz':
        s = str(value).strip()
        return _dt.datetime.fromisoformat(s) if s else None
    if udt in ('int4', 'int8'):
        s = str(value).strip()
        return int(s) if s else None
    if udt == 'float8':
        s = str(value).strip()
        return float(s) if s else None
    s = value if isinstance(value, str) else str(value)
    s = s.strip()
    return s or None


@inventory_editor_required
@require_POST
def manage_edit_field(request, landslide_id):
    """Autosave a single editable field. Body: {name, value}. Returns
    {ok, derived?} or {ok:false, error}. Re-runs the rule cascade (and returns
    the refreshed derived columns) when the saved field feeds a rule."""
    from . import derived as _derived
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)
    name = (payload.get('name') or '').strip()

    # Columns that feed a rule (cascade on edit) vs columns a rule writes
    # (editing one is a manual override — don't cascade and clobber it).
    rule_inputs, rule_targets = set(), set()
    for fn in _derived.RULES.values():
        rule_targets.add(fn.target_column)
        for inp in getattr(fn, 'inputs', ()):
            col = inp.split('.', 1)[1] if '.' in inp else inp
            if '.' not in inp or inp.startswith('landslides.'):
                rule_inputs.add(col)

    conn = _get_conn()
    derived_vals = None
    new_story_slug = None
    try:
        cur = conn.cursor()
        cols = _discover_editable_columns(cur)
        col = next((c for c in cols if c['name'] == name), None)
        if not col:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Field is not editable.'}, status=400)
        try:
            val = _coerce_field_value(col['udt'], payload.get('value'))
        except ValueError as e:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': str(e)}, status=400)
        if col.get('max_length') and isinstance(val, str) and len(val) > col['max_length']:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': f'Too long (max {col["max_length"]}).'}, status=400)

        # Names must be unique (the disambiguation standard guarantees it): block
        # a rename that collides with another non-deprecated record, comparing on
        # the same normalized key as the import/draw paths (case + whitespace
        # insensitive). This is the rename-side counterpart to the draw-commit
        # attach hard-block — manage_edit_field is a generic per-field UPDATE, so
        # without this a rename to an existing name slips through silently.
        if name == 'unique_name' and isinstance(val, str) and val.strip():
            cur.execute(
                "SELECT id, unique_name FROM landslides "
                "WHERE id != %s AND deprecated_at IS NULL "
                "AND regexp_replace(lower(btrim(unique_name)), '\\s+', ' ', 'g') "
                "  = regexp_replace(lower(btrim(%s)), '\\s+', ' ', 'g')",
                (landslide_id, val))
            dup = cur.fetchone()
            if dup:
                conn.rollback()
                return JsonResponse({'ok': False, 'error': (
                    f'"{val}" is already used by landslide #{dup[0]} — names must be '
                    f'unique. Add a disambiguator per the naming standard '
                    f'(e.g. "{val} 2", or a letter/year).')}, status=409)

        # A default map view must be a well-formed hash view-state string —
        # slug_redirect emits it into a Location header, so anything else is
        # rejected here rather than silently ignored at serve time.
        if name == 'default_map_view' and val is not None and not valid_view_state(val):
            conn.rollback()
            return JsonResponse({'ok': False, 'error': (
                'Not a valid map-view string (expected '
                '"map=zoom/lat/lon&base=…[&swipe=…&sx=…][&ov=…][&li=…][&tab=…][&an=…]").')}, status=400)
        # Layers some visitors cannot see do not block the save (each visitor
        # is served the view minus those); the response lists them so the
        # editor can be warned about the ones inside the frame.
        private_layers = (view_state_private_layers(val)
                          if name == 'default_map_view' and val else None)

        # The date bracket must stay in order. The full form checks it
        # (_LandslideEditFormBase.clean), but each field autosaves alone, so a
        # reversed pair was stored here and then blocked every review save
        # (record 1626, 2026-11-11).
        if name in ('date_min', 'date_max') and val is not None:
            other = 'date_max' if name == 'date_min' else 'date_min'
            cur.execute(f"SELECT {other} FROM landslides WHERE id = %s", (landslide_id,))
            r0 = cur.fetchone()
            ov = r0[0] if r0 else None
            if ov is not None and (val > ov if name == 'date_min' else val < ov):
                conn.rollback()
                ov_s = ov.strftime('%d-%b-%Y')
                return JsonResponse({'ok': False, 'error': (
                    f'Must be on or {"before" if name == "date_min" else "after"} '
                    f'{other} ({ov_s}). To move the whole bracket, change '
                    f'{other} first.')}, status=400)

        # year_text follows the bracket (forms.check_year_text): checked when it
        # is typed, refilled when a date changes. A changed year_text re-runs the
        # cascade below (it feeds the class rule).
        from .forms import check_year_text, year_text_auto
        warning = None
        year_text_set = None          # new year_text written beside a date edit
        if name in ('year_text', 'date_min', 'date_max'):
            cur.execute("SELECT date_min, date_max, year_text FROM landslides WHERE id = %s",
                        (landslide_id,))
            r0 = cur.fetchone()
            if r0:
                d_min, d_max, cur_yt = r0
                if name == 'date_min':
                    d_min = val
                elif name == 'date_max':
                    d_max = val
                if name == 'year_text':
                    v, err, warning = check_year_text(val, d_min, d_max)
                    if err:
                        conn.rollback()
                        return JsonResponse({'ok': False, 'error': err}, status=400)
                    val = v or None
                else:
                    auto, binding = year_text_auto(d_min, d_max)
                    yt = (cur_yt or '').strip()
                    new_yt = yt
                    if binding or (auto and not yt):
                        new_yt = auto
                    elif yt == 'Modern' and d_min and d_min.year >= 2012:
                        new_yt = ''          # post-2012: "Modern" would misclass it
                    if new_yt != yt:
                        year_text_set = new_yt
                    else:
                        _v, err, warning = check_year_text(yt, d_min, d_max)
                        if err:
                            warning = f'Year text now conflicts: {err}'

        # planet_story_link keeps the N:M story tables in step (this autosave
        # endpoint is the main path scalar fields save through — without the
        # sync a review-form link never reached planet_stories, so nothing
        # archived and nothing embedded). Newly-linked story → probed +
        # archived in the background after commit.
        old_story_url = None
        if name == 'planet_story_link':
            cur.execute("SELECT planet_story_link FROM landslides WHERE id = %s",
                        (landslide_id,))
            r0 = cur.fetchone()
            old_story_url = r0[0] if r0 else None

        # name is whitelisted from information_schema (not user-supplied SQL).
        cur.execute(f"UPDATE landslides SET {name} = %s, updated_at = NOW() WHERE id = %s", (val, landslide_id))
        if cur.rowcount == 0:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Record not found.'}, status=404)

        if name == 'planet_story_link':
            new_story_slug = planet.sync_story_link(cur, landslide_id, old_story_url, val)

        if year_text_set is not None:
            cur.execute("UPDATE landslides SET year_text = %s WHERE id = %s",
                        (year_text_set or None, landslide_id))

        cascaded = ((name in rule_inputs) and (name not in rule_targets)) \
            or year_text_set is not None
        if cascaded:
            _derived.apply_rules_for_landslide(cur, landslide_id)
            derived_vals = _read_derived_cols(cur, landslide_id)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        # Logged with the traceback: the response alone reaches only the
        # editor's field status, so a 500 here used to leave no record of
        # which field or why (dev record 1490, 2026-11-11).
        logger.exception('manage_edit_field failed: landslide %s, field %r, user %s',
                         landslide_id, name, request.user.get_username())
        return JsonResponse({'ok': False, 'error': f'Save failed: {exc}'}, status=500)
    finally:
        _put_conn(conn)

    planet.ensure_archived_async(new_story_slug)

    from .models import LandslideEditMeta
    LandslideEditMeta.objects.update_or_create(
        landslide_id=landslide_id, defaults={'last_edited_by': request.user})
    _invalidate('features', 'home_counts', 'unclassified_count', 'flagged_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    # Render dates back in the human format for the field's own display refresh.
    out_val = val.strftime('%d-%b-%Y') if hasattr(val, 'strftime') and col['udt'] == 'date' else None
    if name == 'year_text':
        out_val = val or ''          # may have been filled from the bracket
    resp = {'ok': True, 'derived': derived_vals, 'value': out_val}
    if year_text_set is not None:
        resp['fields'] = {'year_text': year_text_set}
    if warning:
        resp['warning'] = warning
    if private_layers:
        resp['private_layers'] = private_layers
    return JsonResponse(resp)


# Rule-written columns the edit form shows, sent back after an autosave that
# re-ran the cascade so the form can refresh them in place.
_AUTOSAVE_DERIVED_COLS = ['area_body', 'area_source', 'area_deposit', 'size_inclusion',
                          'landslide_class', 'creep_behavior', 'insar_creep',
                          'volume_estimated', 'volume_preferred', 'volume_method',
                          'centroid_lat', 'centroid_lon']


def _read_derived_cols(cur, landslide_id):
    cur.execute(f"SELECT {', '.join(_AUTOSAVE_DERIVED_COLS)} FROM landslides WHERE id = %s",
                (landslide_id,))
    row = cur.fetchone()
    return dict(zip(_AUTOSAVE_DERIVED_COLS, row)) if row else None


@inventory_editor_required
@require_POST
def manage_polygon_role(request, landslide_id):
    """Autosave one change from the form's polygon role/primary table.
    Body: {polygon_id, role} or {primary: polygon_id}.

    The counterpart of manage_edit_field for the two inputs that are not
    landslide columns. A role change also runs derived.normalize_primary, like
    every other automatic geometry path (switching a catastrophic's body to
    source should make it the primary); an explicit primary pick does not --
    the radio stays the manual escape hatch, as in the full-form save. Then
    the rule cascade. Returns {ok, derived, primary, polygons} -- polygons is
    the preview map's FeatureCollection, so it recolours without a reload."""
    from . import derived as _derived
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)
    try:
        pid = int(payload.get('primary') or payload.get('polygon_id') or 0)
    except (TypeError, ValueError):
        pid = 0
    role = payload.get('role')
    is_primary_pick = payload.get('primary') is not None
    if not pid or (not is_primary_pick and role not in ('source', 'body', 'deposit')):
        return JsonResponse({'ok': False, 'error': 'Expected {polygon_id, role} or {primary}.'},
                            status=400)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM landslide_polygons WHERE id = %s AND landslide_id = %s",
                    (pid, landslide_id))
        if not cur.fetchone():
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Polygon not found on this landslide.'},
                                status=404)
        if is_primary_pick:
            cur.execute("UPDATE landslide_polygons SET is_primary = (id = %s) "
                        "WHERE landslide_id = %s", (pid, landslide_id))
        else:
            cur.execute("UPDATE landslide_polygons SET role = %s WHERE id = %s",
                        (role, pid))
            _derived.normalize_primary(cur, landslide_id)
        cur.execute("UPDATE landslides SET updated_at = NOW() WHERE id = %s", (landslide_id,))
        _derived.apply_rules_for_landslide(cur, landslide_id)
        derived_vals = _read_derived_cols(cur, landslide_id)
        cur.execute("SELECT id FROM landslide_polygons WHERE landslide_id = %s AND is_primary",
                    (landslide_id,))
        r = cur.fetchone()
        primary = r[0] if r else None
        cur.execute(LANDSLIDE_POLYGONS_SQL, (landslide_id,))
        polygons = cur.fetchone()[0]
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse({'ok': False, 'error': f'Save failed: {exc}'}, status=500)
    finally:
        _put_conn(conn)

    from .models import LandslideEditMeta
    LandslideEditMeta.objects.update_or_create(
        landslide_id=landslide_id, defaults={'last_edited_by': request.user})
    _invalidate('features', 'home_counts', 'unclassified_count', 'flagged_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')
    if isinstance(polygons, str):
        polygons = json.loads(polygons)
    return JsonResponse({'ok': True, 'derived': derived_vals, 'primary': primary,
                         'polygons': polygons})


@inventory_editor_required
def manage_new(request):
    """Retired 2026-11-14. The standalone draw page was superseded by the
    main map's draw tool (the pencil: manage/draw/*); the address is kept as
    a redirect so an old bookmark lands on the map rather than a 404."""
    return redirect('/inventory/')


# ---------------------------------------------------------------------------
# Draw-on-the-main-map: provisional landslide components, staged server-side.
#
# Editors draw polygons on the inventory map and assign each a name + role.
# Finished components are staged in `provisional_polygons` (per editor) so a
# reload/crash doesn't lose work. Polygons sharing a unique_name become one
# landslide on commit (reusing the import synthesize-by-name path). See the
# migrate_provisional_polygons command.
# ---------------------------------------------------------------------------
_PROV_DISPERSED_M = 5000.0   # same-name components farther apart than this → warn


def _draw_geom_to_multi(geom):
    """A drawn GeoJSON Polygon → MultiPolygon (the landslide_polygons typmod).
    MultiPolygon passes through unchanged. Returns None on anything else."""
    if not isinstance(geom, dict):
        return None
    if geom.get('type') == 'MultiPolygon':
        return geom
    if geom.get('type') == 'Polygon':
        return {'type': 'MultiPolygon', 'coordinates': [geom.get('coordinates')]}
    return None


def _provisional_rows(cur, editor_id):
    """This editor's staged components, geometry as GeoJSON."""
    cur.execute("""
        SELECT id, unique_name, role, ST_AsGeoJSON(geom)::json AS geom, created_at,
               promote
        FROM provisional_polygons WHERE editor_id = %s
        ORDER BY unique_name, created_at
    """, (editor_id,))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _provisional_fcs(rows):
    """Build the (empty landslides_fc, polygons_fc) the import pipeline expects.
    Each polygon is an orphan (landslide_id=None) carrying unique_name + role,
    so `_synthesize_landslides_from_flat_polygons` groups them by name and
    infers landslide_type from the roles."""
    poly_feats = [{
        'type': 'Feature', 'geometry': r['geom'],
        'properties': {'id': f'prov-{r["id"]}', 'landslide_id': None,
                       'unique_name': r['unique_name'], 'role': r['role']},
    } for r in rows]
    return ({'type': 'FeatureCollection', 'features': []},
            {'type': 'FeatureCollection', 'features': poly_feats})


def _draw_promote_of(payload):
    """The outside record a staged polygon is being promoted from, as the
    {sid, layer, ext_id} stored on its provisional_polygons row, or None.

    It is stored with the polygon because the browser page is not a safe
    place for it: held there, a reload, a closed draw tool or a pressed
    Cancel between staging and commit dropped the provenance without a word,
    and the record was committed as if the editor had found it (Hig,
    2026-12-17). Anything not in the registry is dropped, not stored."""
    from . import external
    p = payload.get('promote')
    if not isinstance(p, dict):
        return None
    sid, layer, ext_id = p.get('sid'), p.get('layer'), str(p.get('ext_id') or '').strip()
    S = external.SOURCES.get(sid)
    if not S or layer not in S['fetch']['layers'] or not ext_id:
        return None
    return {'sid': sid, 'layer': layer, 'ext_id': ext_id}


def _draw_promote_label(p):
    """'USGS Schaefer 2026 · their id 2' for the queue, or None."""
    from . import external
    if not p or p.get('sid') not in external.SOURCES:
        return None
    return f"{external.SOURCES[p['sid']]['short']} · their id {p['ext_id']}"


def _draw_apply_promotions(cur, rows, id_of, fresh_names, who):
    """Apply the promotion each staged row carries to the landslide its name
    became (id_of: lower(name) -> id), inside the commit's transaction. A new
    record is a fresh promotion (noted_by is theirs); polygons added to an
    existing record link it (noted_by kept). Each runs in a savepoint: a rule
    that fails must not lose the polygons, so it is reported instead.
    Returns the list of failures as text."""
    from . import external
    failed, seen = [], set()
    for r in rows:
        p = r.get('promote')
        lid = id_of.get(r['unique_name'].lower())
        if not p or lid is None or (lid, p['sid'], p['ext_id']) in seen:
            continue
        seen.add((lid, p['sid'], p['ext_id']))
        cur.execute('SAVEPOINT draw_promote')
        try:
            external.apply_promotion(cur, lid, p['sid'], p['layer'], p['ext_id'],
                                     fresh=r['unique_name'].lower() in fresh_names, who=who)
            cur.execute('RELEASE SAVEPOINT draw_promote')
        except Exception as exc:
            cur.execute('ROLLBACK TO SAVEPOINT draw_promote')
            failed.append(f'{r["unique_name"]}: {exc}')
    return failed


def _draw_existing_landslides(cur, names):
    """{lower(name): (id, landslide_type)} for non-deprecated landslides whose
    unique_name matches any of `names`. A staged group whose name already exists
    is *attached* to that landslide (e.g. drawing a source for a committed
    deposit) rather than creating a duplicate. unique_name is unique, so at most
    one match per name."""
    if not names:
        return {}
    cur.execute("SELECT id, unique_name, landslide_type FROM landslides "
                "WHERE lower(unique_name) = ANY(%s) AND deprecated_at IS NULL",
                ([n.lower() for n in names],))
    return {r[1].lower(): (r[0], r[2]) for r in cur.fetchall()}


def _editor_identity_fields(user):
    """Defaults stamped onto records an editor creates, matching the file-import
    preview's auto-fill: `owner` = username (canonical id), `noted_by` = full
    name (display credit). Applied via apply_import's common_fields."""
    fields = {}
    if getattr(user, 'username', None):
        fields['owner'] = user.username
    full = (user.get_full_name() or '').strip() if hasattr(user, 'get_full_name') else ''
    if full:
        fields['noted_by'] = full
    return fields


@inventory_editor_required
@require_POST
def manage_draw_stage(request):
    """Stage one finished drawn polygon. Body: {unique_name, role, geometry}."""
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)

    name = (payload.get('unique_name') or '').strip()
    role = (payload.get('role') or '').strip().lower()
    multi = _draw_geom_to_multi(payload.get('geometry'))
    if not name:
        return JsonResponse({'ok': False, 'error': 'A name is required.'}, status=400)
    if role not in _POLY_ROLES:
        return JsonResponse({'ok': False, 'error': 'Role must be source / body / deposit.'}, status=400)
    if multi is None:
        return JsonResponse({'ok': False, 'error': 'Polygon geometry required.'}, status=400)
    promote = _draw_promote_of(payload)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"""
            INSERT INTO provisional_polygons (editor_id, unique_name, role, geom, promote)
            VALUES (%s, %s, %s, {_GEOM_WRITE_EXPR}, %s)
            RETURNING id, ST_AsGeoJSON(geom)::json
        """, (request.user.id, name, role, json.dumps(multi),
              json.dumps(promote) if promote else None))
        new_id, geom = cur.fetchone()
        # Warn if the name already belongs to an active landslide.
        cur.execute("SELECT 1 FROM landslides WHERE lower(unique_name) = lower(%s) "
                    "AND deprecated_at IS NULL LIMIT 1", (name,))
        name_in_db = cur.fetchone() is not None
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse({'ok': False, 'error': f'Stage failed: {exc}'}, status=500)
    finally:
        _put_conn(conn)

    return JsonResponse({'ok': True, 'name_in_db': name_in_db, 'component': {
        'id': new_id, 'unique_name': name, 'role': role, 'geometry': geom,
        'promoted_from': _draw_promote_label(promote)}})


@inventory_editor_required
@require_safe
def manage_draw_list(request):
    """This editor's staged components (for resume-on-load + the queue panel)."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        rows = _provisional_rows(cur, request.user.id)
        conn.rollback()
    finally:
        _put_conn(conn)
    return JsonResponse({'ok': True, 'components': [
        {'id': r['id'], 'unique_name': r['unique_name'], 'role': r['role'],
         'geometry': r['geom'],
         'promoted_from': _draw_promote_label(r.get('promote'))} for r in rows]})


@inventory_editor_required
@require_POST
def manage_draw_delete(request):
    """Delete staged components. Body: {ids:[...]} or {all:true}."""
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)
    conn = _get_conn()
    try:
        cur = conn.cursor()
        if payload.get('all'):
            cur.execute("DELETE FROM provisional_polygons WHERE editor_id = %s",
                        (request.user.id,))
        else:
            ids = payload.get('ids') or []
            try:
                ids = [int(i) for i in ids]
            except (TypeError, ValueError):
                conn.rollback()
                return JsonResponse({'ok': False, 'error': 'Bad ids.'}, status=400)
            if ids:
                cur.execute("DELETE FROM provisional_polygons "
                            "WHERE editor_id = %s AND id = ANY(%s)", (request.user.id, ids))
        n = cur.rowcount
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse({'ok': False, 'error': f'Delete failed: {exc}'}, status=500)
    finally:
        _put_conn(conn)
    return JsonResponse({'ok': True, 'deleted': n})


@inventory_editor_required
@require_POST
def manage_draw_rename(request):
    """Rename a staged name-group (all this editor's components under it) —
    the recovery path for a name collision surfaced in the queue preview or a
    blocked commit. Body: {from_name, to_name}."""
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON body.'}, status=400)
    old = (payload.get('from_name') or '').strip()
    new = (payload.get('to_name') or '').strip()
    if not old or not new:
        return JsonResponse({'ok': False, 'error': 'Both the current and the new name are required.'},
                            status=400)
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE provisional_polygons SET unique_name = %s "
                    "WHERE editor_id = %s AND unique_name = %s",
                    (new, request.user.id, old))
        n = cur.rowcount
        # Same heads-up as stage/: does the new name belong to an active landslide?
        cur.execute("SELECT 1 FROM landslides WHERE lower(unique_name) = lower(%s) "
                    "AND deprecated_at IS NULL LIMIT 1", (new,))
        name_in_db = cur.fetchone() is not None
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse({'ok': False, 'error': f'Rename failed: {exc}'}, status=500)
    finally:
        _put_conn(conn)
    if not n:
        return JsonResponse({'ok': False, 'error': 'No staged components with that name.'}, status=404)
    return JsonResponse({'ok': True, 'renamed': n, 'name_in_db': name_in_db})


@inventory_editor_required
@require_safe
def manage_draw_preview(request):
    """Pre-commit report: how the staged components group into landslides, plus
    warnings (so the editor isn't surprised by a block at commit time)."""
    from .io_geojson import compute_diff

    conn = _get_conn()
    try:
        cur = conn.cursor()
        rows = _provisional_rows(cur, request.user.id)
        # How far apart are the COMPONENTS sharing a name? The question is
        # "are these two different sites typed with one name?", so measure the
        # greatest distance between component centroids — and only when there
        # is more than one component. The old bounding-box diagonal measured
        # the group's own extent, so a single large landslide reported a huge
        # "span" and tripped the warning on its own size.
        cur.execute("""
            SELECT a.unique_name, MAX(ST_Distance(a.c, b.c))
            FROM (SELECT unique_name, id,
                         ST_Centroid(ST_Transform(geom, 3338)) AS c
                  FROM provisional_polygons WHERE editor_id = %s) a
            JOIN (SELECT unique_name, id,
                         ST_Centroid(ST_Transform(geom, 3338)) AS c
                  FROM provisional_polygons WHERE editor_id = %s) b
              ON a.unique_name = b.unique_name AND a.id < b.id
            GROUP BY a.unique_name
        """, (request.user.id, request.user.id))
        spread = {n: (d or 0.0) for n, d in cur.fetchall()}
        names = sorted({r['unique_name'] for r in rows})
        existing = _draw_existing_landslides(cur, names)   # lower(name) -> (id, type)
        # Distance (m, 3338) from each attach group's staged polygons to the
        # existing landslide it would join — a far one is likely a name reuse.
        attach_dist = {}
        attach_names = [n for n in names if n.lower() in existing]
        if attach_names:
            cur.execute("""
                SELECT pp.unique_name,
                       ST_Distance(ST_Transform(ST_Centroid(ST_Collect(pp.geom)), 3338),
                                   ST_Transform(le.geom, 3338))
                FROM provisional_polygons pp
                JOIN LATERAL (
                    SELECT ST_Centroid(ST_Collect(lp.geom)) AS geom
                    FROM landslide_polygons lp JOIN landslides l ON l.id = lp.landslide_id
                    WHERE lower(l.unique_name) = lower(pp.unique_name) AND l.deprecated_at IS NULL
                ) le ON true
                WHERE pp.editor_id = %s AND lower(pp.unique_name) = ANY(%s)
                GROUP BY pp.unique_name, le.geom
            """, (request.user.id, [n.lower() for n in attach_names]))
            for nm, d in cur.fetchall():
                attach_dist[nm.lower()] = d or 0.0
        conn.rollback()
    finally:
        _put_conn(conn)

    if not rows:
        return JsonResponse({'ok': True, 'groups': [], 'has_block': False})

    # Group by name (preserve role multiset) for the display.
    by_name = {}
    for r in rows:
        by_name.setdefault(r['unique_name'], []).append(r['role'])

    # The import collision/block check only applies to NEW names; existing names
    # attach to their landslide and never block.
    create_rows = [r for r in rows if r['unique_name'].lower() not in existing]
    inferred, coll_by_name, has_block = {}, {}, False
    if create_rows:
        landslides_fc, polygons_fc = _provisional_fcs(create_rows)
        diff = compute_diff(landslides_fc, polygons_fc)
        for a in diff['landslides']['would_add']:
            props = (a.get('properties') or a)
            nm = props.get('unique_name')
            if nm:
                inferred[nm] = props.get('landslide_type')
        for c in diff.get('collisions', []):
            coll_by_name.setdefault(c.get('unique_name'), []).append(c)
        has_block = bool(diff.get('has_block'))

    groups = []
    for name, roles in by_name.items():
        warnings = []
        ex = existing.get(name.lower())
        if ex:
            warnings.append(f'→ adds to existing landslide #{ex[0]} ({ex[1] or "?"})')
            if attach_dist.get(name.lower(), 0) > _PROV_DISPERSED_M:
                warnings.append(f'but {attach_dist[name.lower()]/1000:.1f} km away — same name, different place?')
        else:
            if spread.get(name, 0) > _PROV_DISPERSED_M:
                warnings.append(f'components span {spread[name]/1000:.1f} km — same name, far apart?')
            cols = coll_by_name.get(name, [])
            if any(c.get('resolution') == 'block' for c in cols):
                warnings.append('NAME ALREADY EXISTS — will block commit; rename')
            elif cols:
                # Say WHICH record and whether the name or the outline is the
                # match: the bare "possible duplicate" read as a name collision
                # on a correctly distinct name (Hig, 2026-12-17, Humpy Creek 2).
                sm = [m for c in cols for m in c.get('spatial_matches', [])]
                nmm = [m for c in cols for m in c.get('name_matches', [])]
                if sm:
                    m = max(sm, key=lambda x: x['iou'])
                    warnings.append(
                        f'outline overlaps #{m["id"]} "{m["unique_name"]}" '
                        f'({m["iou"] * 100:.0f}% shared area) — the same landslide? '
                        'The name is fine.')
                if nmm:
                    warnings.append(
                        f'name differs only in case or spacing from #{nmm[0]["id"]} '
                        f'"{nmm[0]["stored_name"]}"')
        if len(roles) > 4:
            warnings.append(f'{len(roles)} polygons under one name')
        dup = {x for x in roles if roles.count(x) > 1}
        if dup:
            warnings.append('duplicate role(s): ' + ', '.join(sorted(dup)))
        groups.append({'unique_name': name, 'roles': roles,
                       'attach_to': (ex[0] if ex else None),
                       'attach_distance_km': (round(attach_dist.get(name.lower(), 0) / 1000, 1)
                                              if ex else None),
                       'landslide_type': inferred.get(name) or (ex[1] if ex else None),
                       'warnings': warnings})

    return JsonResponse({'ok': True, 'groups': groups, 'has_block': has_block})


@inventory_editor_required
@require_POST
def manage_draw_commit(request):
    """Commit this editor's staged components, then open the review queue.

    A staged name that does NOT exist yet → a new pending landslide (one per
    name, via the import synthesize path). A staged name that ALREADY exists
    (non-deprecated) → its polygons are *attached* to that landslide (e.g. a
    source drawn for an already-committed deposit), with is_primary inferred —
    so "same name = same landslide" holds across commits."""
    from . import derived
    from .io_geojson import apply_import, ImportError_

    conn = _get_conn()
    far = []
    attach_dist = {}
    try:
        cur = conn.cursor()
        rows = _provisional_rows(cur, request.user.id)
        names = sorted({r['unique_name'] for r in rows})
        existing = _draw_existing_landslides(cur, names)
        # How far is each attach group from the existing same-named landslide?
        # A large gap means it's a *different* site sharing a name (the Moose
        # Creek case) — block rather than silently merge.
        attach_names = [n for n in names if n.lower() in existing]
        if attach_names:
            cur.execute("""
                SELECT pp.unique_name,
                       ST_Distance(ST_Transform(ST_Centroid(ST_Collect(pp.geom)), 3338),
                                   ST_Transform(le.geom, 3338))
                FROM provisional_polygons pp
                JOIN LATERAL (
                    SELECT ST_Centroid(ST_Collect(lp.geom)) AS geom
                    FROM landslide_polygons lp JOIN landslides l ON l.id = lp.landslide_id
                    WHERE lower(l.unique_name) = lower(pp.unique_name) AND l.deprecated_at IS NULL
                ) le ON true
                WHERE pp.editor_id = %s AND lower(pp.unique_name) = ANY(%s)
                GROUP BY pp.unique_name, le.geom
            """, (request.user.id, [n.lower() for n in attach_names]))
            _dists = cur.fetchall()
            attach_dist = {nm.lower(): (d or 0.0) for nm, d in _dists}
            far = [(nm, d) for nm, d in _dists if (d or 0) > _PROV_DISPERSED_M]
        conn.rollback()
    finally:
        _put_conn(conn)
    if not rows:
        return JsonResponse({'ok': False, 'error': 'Nothing staged to commit.'}, status=400)
    if far:
        nm, d = far[0]
        return JsonResponse({'ok': False, 'error':
            f'"{nm}" already exists ~{d/1000:.0f} km away — that looks like a different '
            f'landslide sharing a name. Give this one a distinct name (e.g. "{nm} 2") '
            f'before committing.'}, status=409)

    create_rows = [r for r in rows if r['unique_name'].lower() not in existing]
    attach_rows = [r for r in rows if r['unique_name'].lower() in existing]

    # Attaching to an existing landslide is a real workflow (drawing a source
    # for a committed deposit) but it is ALSO what an accidental name reuse
    # looks like, and the merged polygon is tedious to unpick afterwards. The
    # preview screen said so in passing; that was too quiet to stop anyone.
    # Require an explicit opt-in naming the landslides that would absorb these
    # polygons. The distance block above still catches the far case outright.
    if attach_rows:
        try:
            body = json.loads(request.body.decode('utf-8')) if request.body else {}
        except (ValueError, UnicodeDecodeError):
            body = {}
        confirmed = {str(n).lower() for n in (body.get('confirm_attach') or [])}
        pending = sorted({r['unique_name'] for r in attach_rows
                          if r['unique_name'].lower() not in confirmed})
        if pending:
            return JsonResponse({
                'ok': False,
                'needs_confirm': 'attach',
                'attach': [{
                    'unique_name': nm,
                    'landslide_id': existing[nm.lower()][0],
                    'landslide_type': existing[nm.lower()][1],
                    'distance_km': round((attach_dist.get(nm.lower()) or 0) / 1000, 1),
                    'n_polygons': sum(1 for r in attach_rows if r['unique_name'] == nm),
                } for nm in pending],
                'error': ('These names already exist — committing will ADD the drawn '
                          'polygons to those landslides, not create new ones.'),
            }, status=409)
    created_names = sorted({r['unique_name'] for r in create_rows})

    affected_ids = set()

    # 1) New names → create pending landslides via the import pipeline.
    if create_rows:
        landslides_fc, polygons_fc = _provisional_fcs(create_rows)
        try:
            # Landslides are synthesized from the polygons inside apply_import,
            # so common_fields wouldn't reach them; owner/noted_by are stamped
            # post-insert below instead.
            apply_import(landslides_fc, polygons_fc, request.user)
        except ImportError_ as e:
            return JsonResponse({'ok': False, 'error': str(e)}, status=409)
        except Exception as exc:
            return JsonResponse({'ok': False, 'error': f'Commit failed — nothing saved. {exc}'}, status=500)
        # Clear the created rows immediately (apply_import committed the records),
        # so a retry after a later failure can't double-insert them.
        conn = _get_conn()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM provisional_polygons WHERE editor_id = %s AND id = ANY(%s)",
                        (request.user.id, [r['id'] for r in create_rows]))
            conn.commit()
        finally:
            _put_conn(conn)

    # 2) Existing names → attach their polygons to that landslide; cascade all
    #    touched records (new + attached); clear the attached staged rows.
    conn = _get_conn()
    try:
        cur = conn.cursor()
        created_ids = []
        if created_names:
            cur.execute("SELECT id FROM landslides WHERE unique_name = ANY(%s)", (created_names,))
            created_ids = [r[0] for r in cur.fetchall()]
            affected_ids.update(created_ids)
        # Stamp the editor's identity on the new records (only where unset), the
        # same auto-fill the file-import preview applies.
        identity = _editor_identity_fields(request.user)
        if created_ids and identity.get('owner'):
            cur.execute("UPDATE landslides SET owner = %s WHERE id = ANY(%s) AND owner IS NULL",
                        (identity['owner'], created_ids))
        if created_ids and identity.get('noted_by'):
            cur.execute("UPDATE landslides SET noted_by = %s WHERE id = ANY(%s) AND noted_by IS NULL",
                        (identity['noted_by'], created_ids))
        for r in attach_rows:
            ex_id, ex_type = existing[r['unique_name'].lower()]
            # Copy the staged geometry straight over (already MultiPolygon/4326).
            cur.execute("""
                INSERT INTO landslide_polygons (landslide_id, role, geom)
                SELECT %s, %s, geom FROM provisional_polygons WHERE id = %s
            """, (ex_id, r['role'], r['id']))
            affected_ids.add(ex_id)
        # Promotions the staged rows carry (see _draw_promote_of): after the
        # identity stamp above, because a fresh promotion replaces noted_by.
        id_of = {nm.lower(): v[0] for nm, v in existing.items()}
        if created_names:
            cur.execute("SELECT unique_name, id FROM landslides WHERE unique_name = ANY(%s)",
                        (created_names,))
            id_of.update({nm.lower(): lid for nm, lid in cur.fetchall()})
        promote_failed = _draw_apply_promotions(
            cur, rows, id_of, {n.lower() for n in created_names},
            request.user.get_username())
        # Normalise is_primary to the role convention (catastrophic→ONE source,
        # deposits never primary; slow→body) on every touched record — both
        # freshly created and attached-to — so adding e.g. a source to a
        # deposit-only record makes the source primary and demotes the deposit
        # (the centroid follows), and a draw-created record never leaves here
        # with no primary at all.
        for lid in affected_ids:
            derived.normalize_primary(cur, lid)
            derived.apply_rules_for_landslide(cur, lid)
        if attach_rows:
            cur.execute("DELETE FROM provisional_polygons WHERE editor_id = %s AND id = ANY(%s)",
                        (request.user.id, [r['id'] for r in attach_rows]))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        return JsonResponse({'ok': False, 'error': f'Commit failed attaching polygons — {exc}'}, status=500)
    finally:
        _put_conn(conn)

    _invalidate('features', 'home_counts', 'unclassified_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    # Prefer a freshly-created pending record for review; else an attached one.
    next_id = _first_pending_landslide() or (sorted(affected_ids)[0] if affected_ids else None)
    redirect_url = (reverse('inventory:manage_review', kwargs={'landslide_id': next_id})
                    if next_id else reverse('inventory:manage_list'))
    return JsonResponse({'ok': True, 'created': created_names,
                         'attached': sorted({r['unique_name'] for r in attach_rows}),
                         'promote_failed': promote_failed,
                         'redirect': redirect_url})


_SUBSET_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]*$')


def _read_subset_form(request):
    """Pull subset fields from a POST request. Returns (data, error)."""
    slug = (request.POST.get('slug') or '').strip().lower()
    name = (request.POST.get('name') or '').strip()
    description   = (request.POST.get('description')   or '').strip() or None
    default_owner = (request.POST.get('default_owner') or '').strip() or None
    citation_info = (request.POST.get('citation_info') or '').strip() or None
    is_publication = bool(request.POST.get('is_publication'))
    if not slug:
        return None, "Slug is required."
    if not _SUBSET_SLUG_RE.match(slug):
        return None, "Slug must be lowercase alphanumeric + hyphens, starting with alphanumeric."
    if not name:
        return None, "Name is required."
    return {
        'slug': slug, 'name': name,
        'description': description, 'default_owner': default_owner,
        'is_publication': is_publication, 'citation_info': citation_info,
    }, None


@inventory_editor_required
def manage_subsets(request):
    """List + create. POST creates a new subset; GET shows the list + new-form."""
    error_msg = None
    if request.method == 'POST':
        data, error_msg = _read_subset_form(request)
        if data:
            conn = _get_conn()
            try:
                cur = conn.cursor()
                try:
                    cur.execute("""
                        INSERT INTO subsets (slug, name, description, default_owner,
                                              is_publication, citation_info)
                        VALUES (%(slug)s, %(name)s, %(description)s, %(default_owner)s,
                                %(is_publication)s, %(citation_info)s)
                    """, data)
                    conn.commit()
                    return redirect('inventory:manage_subsets')
                except psycopg2.IntegrityError as exc:
                    conn.rollback()
                    error_msg = f"Could not create subset: {exc}"
            finally:
                _put_conn(conn)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT s.id, s.slug, s.name, s.description, s.default_owner,
                   s.is_publication, s.citation_info, s.created_at,
                   COUNT(lps.landslide_id) AS member_count
            FROM subsets s
            LEFT JOIN landslide_subsets lps ON lps.subset_id = s.id
            GROUP BY s.id
            ORDER BY s.is_publication DESC, s.name
        """)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
        subsets = [dict(zip(cols, r)) for r in rows]
        conn.rollback()
    finally:
        _put_conn(conn)
    return render(request, 'inventory/manage_subsets.html', {
        'subsets':   subsets,
        'error_msg': error_msg,
        'form':      request.POST if request.method == 'POST' else {},
    })


@inventory_editor_required
def manage_subset_edit(request, slug):
    """Edit one subset's metadata (not memberships — those happen via the
    per-landslide edit form)."""
    error_msg = None
    subset   = None
    new_slug = None
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM subsets WHERE slug = %s", (slug,))
        row = cur.fetchone()
        if not row:
            return redirect('inventory:manage_subsets')
        subset_id = row[0]

        if request.method == 'POST':
            data, error_msg = _read_subset_form(request)
            if data:
                try:
                    cur.execute("""
                        UPDATE subsets SET
                            slug=%(slug)s, name=%(name)s, description=%(description)s,
                            default_owner=%(default_owner)s,
                            is_publication=%(is_publication)s,
                            citation_info=%(citation_info)s
                        WHERE id=%(id)s
                    """, {**data, 'id': subset_id})
                    conn.commit()
                    new_slug = data['slug']
                except psycopg2.IntegrityError as exc:
                    conn.rollback()
                    error_msg = f"Could not update: {exc}"

        if new_slug is None:
            cur.execute("""
                SELECT s.id, s.slug, s.name, s.description, s.default_owner,
                       s.is_publication, s.citation_info,
                       COUNT(lps.landslide_id) AS member_count
                FROM subsets s
                LEFT JOIN landslide_subsets lps ON lps.subset_id = s.id
                WHERE s.id = %s GROUP BY s.id
            """, (subset_id,))
            row = cur.fetchone()
            cols = [d[0] for d in cur.description]
            subset = dict(zip(cols, row))
            conn.rollback()
    finally:
        _put_conn(conn)

    if new_slug is not None:
        _invalidate('features')
        return redirect('inventory:manage_subset_edit', slug=new_slug)
    return render(request, 'inventory/manage_subset_edit.html', {
        'subset':    subset,
        'error_msg': error_msg,
    })


@inventory_editor_required
def manage_subset_delete(request, slug):
    """POST-only: drop a subset. Membership rows cascade. Records survive."""
    if request.method != 'POST':
        return redirect('inventory:manage_subsets')
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM subsets WHERE slug = %s", (slug,))
        conn.commit()
    finally:
        _put_conn(conn)
    _invalidate('features')
    return redirect('inventory:manage_subsets')


@inventory_editor_required
def manage_settings(request):
    """Map display settings (colors, point sizes). Renamed from admin_settings."""
    conn = _get_conn()
    if request.method == 'POST':
        try:
            cur = conn.cursor()
            for key, val in request.POST.items():
                if key == 'csrfmiddlewaretoken':
                    continue
                cur.execute(
                    "UPDATE map_settings SET value = %s WHERE key = %s",
                    (val, key),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            _put_conn(conn)
        _invalidate('settings')
        return redirect('inventory:manage_settings')

    try:
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM map_settings ORDER BY key")
        rows = cur.fetchall()
        settings_map = {r[0]: r[1] for r in rows}
        conn.rollback()
    finally:
        _put_conn(conn)
    return render(request, 'inventory/manage_settings.html', {'settings': settings_map})


# ---------------------------------------------------------------------------
# Rules — auto-classification logic exposed for review + bulk apply.
# ---------------------------------------------------------------------------

def manage_rules(request):
    """Index page: list each registered rule with a disagreement count.
    Public — view-only. Apply requires editor permissions (separate view)."""
    from . import derived
    conn = _get_conn()
    try:
        cur = conn.cursor()
        rules = []
        for name, fn in derived.RULES.items():
            d = derived.diff_against_db(cur, name)
            rules.append({
                'name':          name,
                'target_table':  getattr(fn, 'target_table', 'landslides'),
                'target_column': fn.target_column,
                'is_sql':        getattr(fn, 'is_sql', False),
                'inputs':        fn.inputs,
                'summary':       getattr(fn, 'summary', ''),
                'agreements':    d['agreements'],
                'disagreements': len(d['changes']),
            })
        conn.rollback()
    finally:
        _put_conn(conn)
    return render(request, 'inventory/manage_rules.html', {'rules': rules})


def manage_rule_detail(request, name):
    """Detail view: function source, agree/disagree counts, full change preview.
    Public — view-only. The Apply button is hidden for non-editors via the template."""
    from . import derived
    import inspect
    if name not in derived.RULES:
        return redirect('inventory:rules')
    fn = derived.RULES[name]
    conn = _get_conn()
    try:
        cur = conn.cursor()
        d = derived.diff_against_db(cur, name)
        conn.rollback()
    finally:
        _put_conn(conn)
    return render(request, 'inventory/manage_rule_detail.html', {
        'name':          name,
        'target_column': fn.target_column,
        'inputs':        fn.inputs,
        'summary':       getattr(fn, 'summary', ''),
        'docstring':     (fn.__doc__ or '').strip(),
        'source':        inspect.getsource(fn),
        'agreements':    d['agreements'],
        'changes':       d['changes'],
    })


@inventory_editor_required
def manage_rule_apply(request, name):
    """POST-only: UPDATE the target column on every row where computed != stored.

    Handles both `landslides` and `landslide_polygons` as target tables.
    Audit entries always point to the parent landslide id.
    """
    from . import derived
    if request.method != 'POST' or name not in derived.RULES:
        return redirect('inventory:rules')
    fn = derived.RULES[name]
    target_table  = getattr(fn, 'target_table', 'landslides')
    target_column = fn.target_column

    conn = _get_conn()
    try:
        cur = conn.cursor()
        d = derived.diff_against_db(cur, name)
        touched_row_ids = []
        for ch in d['changes']:
            cur.execute(
                f"UPDATE {target_table} SET {target_column} = %s WHERE id = %s",
                (ch['new'], ch['id']),
            )
            touched_row_ids.append(ch['id'])

        # Resolve to parent landslide ids for the audit log.
        if target_table == 'landslides':
            affected_landslide_ids = list(touched_row_ids)
        elif touched_row_ids:
            cur.execute(
                "SELECT DISTINCT landslide_id FROM landslide_polygons WHERE id = ANY(%s)",
                (touched_row_ids,),
            )
            affected_landslide_ids = [r[0] for r in cur.fetchall()]
        else:
            affected_landslide_ids = []

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _put_conn(conn)

    from .models import LandslideEditMeta
    for ls_id in affected_landslide_ids:
        LandslideEditMeta.objects.update_or_create(
            landslide_id=ls_id,
            defaults={'last_edited_by': request.user},
        )

    _invalidate('features', 'home_counts', 'unclassified_count',
                'timed_events', 'timeline_events', 'slug_map', 'slug_for_id')

    return redirect('inventory:rule_detail', name=name)


# ---------------------------------------------------------------------------
# Sign-in. ONE door for collaborators: /inventory/login/ (this view). Django's
# /admin/login/ is a second door for site administrators only — it rejects any
# account without is_staff, which is why it cannot be the general one.
#
# There used to be a THIRD: a shared "preview password" gate over all of
# /inventory/* and /glaciers/*, removed 2026-09-10. It was the pre-launch
# barrier, already switched off in production, and it had a nasty failure
# mode: when a real login lapsed, the middleware bounced you to the PREVIEW
# form rather than this one, the shared password was accepted, and you landed
# in an anonymous session that looked normal but silently lacked every editor
# control. Hig hit exactly that. Two password prompts where the weaker one
# satisfies the gate is a trap; now a lapsed session just shows the public map
# with "Log in" in the header.
# ---------------------------------------------------------------------------

def site_login(request):
    """Sign-in for collaborator accounts (viewers and editors).

    The inventory had no login page at all until 2026-09-08: the only form was
    Django's /admin/login/, which rejects any account without is_staff, so an
    ordinary active user could not sign in anywhere. Editors happened to work
    because they were also staff. This view is the ordinary way in; /admin/ is
    for site administrators only.

    Deliberately minimal: no signup, no password reset, no email. Accounts are
    issued by hand.
    """
    from django.contrib.auth import authenticate, login as auth_login
    next_url = request.GET.get('next') or request.POST.get('next') or ''
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = reverse('inventory:home')          # no open redirects
    if request.user.is_authenticated:
        return redirect(next_url)
    error = None
    if request.method == 'POST':
        user = authenticate(request,
                            username=(request.POST.get('username') or '').strip(),
                            password=request.POST.get('password') or '')
        if user is not None:
            auth_login(request, user)
            return redirect(next_url)
        error = 'That username and password do not match an account.'
    return render(request, 'inventory/login.html',
                  {'next': next_url, 'error': error})


@require_POST
def site_logout(request):
    """Sign out and return to the public map. POST only, like Django's own."""
    from django.contrib.auth import logout as auth_logout
    auth_logout(request)
    return redirect(reverse('inventory:home'))




@inventory_editor_required
@require_safe
def api_landslide_polygons(request, landslide_id):
    """One landslide's polygons, with db ids and roles, for the live-map reviser.

    The same query the edit form's preview map uses, so what you drag on the
    big map is keyed to the same rows the form would have written. Editor-only:
    db ids are an editing handle, not public information.
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT unique_name FROM landslides WHERE id = %s", (landslide_id,))
        row = cur.fetchone()
        if not row:
            conn.rollback()
            return JsonResponse({'ok': False, 'error': 'Landslide not found.'}, status=404)
        cur.execute(LANDSLIDE_POLYGONS_SQL, (landslide_id,))
        fc = cur.fetchone()[0]
        conn.rollback()
    finally:
        _put_conn(conn)
    return JsonResponse({'ok': True, 'id': landslide_id, 'unique_name': row[0],
                         'polygons': json.loads(fc)})
