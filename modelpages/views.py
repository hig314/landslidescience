"""/models/: interactive models hosted as frozen folders (docs/MODELS.md).

A model is a folder of static files, modelpages/site/<name>/ (index.html, methods.html, its
scripts), copied in by the publish script of the project it is built in and committed here.
It is served by this view rather than as Django static files, so it needs no collectstatic
(HAZARDS.md: collected static is cached at startup) and keeps its own relative paths.

  /models/                  the index (registry.MODELS, listed ones)
  /models/<name>            redirect to /models/<name>/ (the page's relative links need the slash)
  /models/<name>/           index.html
  /models/<name>/<path>     a file of the folder

HTML pages get the site's analytics tag. A page asked for with ?embed=1 may be framed by
anyone (settings.EMBED_FRAME_ANCESTORS, as /inventory/ and /lidar/compare/): that is how a
deck at /decks/ shows a model on a slide. Everything else keeps X-Frame-Options: DENY.
Responses revalidate (Last-Modified, no-cache); the pages version their own scripts.
"""
import json
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponsePermanentRedirect
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.static import serve as static_serve

from .registry import MODELS

SITE = Path(settings.BASE_DIR) / 'modelpages' / 'site'


def _source(name):
    try:
        return json.loads((SITE / name / 'SOURCE.json').read_text())
    except (OSError, ValueError):
        return {}


def index(request):
    rows = []
    for k, m in MODELS.items():
        if not m.get('listed', True) or not (SITE / k / 'index.html').is_file():
            continue
        s = _source(k)
        rows.append(dict(m, id=k, commit=s.get('commit', ''), repo=s.get('repo', '')))
    return render(request, 'modelpages/index.html', {'models': rows})


def slash(request, name):
    if name not in MODELS:
        raise Http404(name)
    q = request.META.get('QUERY_STRING', '')
    return HttpResponsePermanentRedirect(f'/models/{name}/' + (f'?{q}' if q else ''))


def serve(request, name, rest=''):
    if name not in MODELS:
        raise Http404(name)
    root = SITE / name
    rest = rest or 'index.html'
    if rest.endswith('/'):
        raise Http404(rest)
    # static_serve resolves the path safely inside root (no '..' out of it) and answers
    # If-Modified-Since; it 404s anything that is not a file there.
    resp = static_serve(request, rest, document_root=str(root))
    resp['Cache-Control'] = 'public, no-cache'
    if rest.endswith('.html'):
        body = b''.join(resp.streaming_content) if resp.streaming else resp.content
        tag = render_to_string('_analytics.html', request=request).encode()
        body = body.replace(b'</head>', tag + b'</head>', 1)
        out = HttpResponse(body, content_type='text/html; charset=utf-8')
        out['Cache-Control'] = 'public, no-cache'
        if resp.has_header('Last-Modified'):
            out['Last-Modified'] = resp['Last-Modified']
        if request.GET.get('embed') == '1':
            out.xframe_options_exempt = True
            out['Content-Security-Policy'] = 'frame-ancestors ' + settings.EMBED_FRAME_ANCESTORS
        return out
    return resp
