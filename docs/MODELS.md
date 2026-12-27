# `/models/`: interactive models

*Added 2026-11-28. First model: `/models/buttressed-failure-style/` (glacial buttressing of a
valley wall against toppling, rotational and translational failure).*

A home on the site for interactive models that illustrate a geomorphic hypothesis, built in
another repository and hosted here as frozen folders of static files. The first source is the
**geomorph sandbox** (`github.com/hig314/geomorph_sandbox`, `~/Claude_projects/geomorph_sandbox`),
where each model's numerics are validated in Python; this app only hosts them. Hig chose the
path (`/models/`) and the first name, 2026-11-28.

## What lives where

| Thing | Where | How it gets there |
|---|---|---|
| Registry (title, blurb, source, listed) | `modelpages/registry.py` | edited here |
| A model's files: `index.html`, `methods.html`, scripts, its own `ui/` | `modelpages/site/<name>/` (committed; small, code only) | **copied** by the source's publish script; edit in the source |
| Where it came from | `modelpages/site/<name>/SOURCE.json` (repo, commit, file map) | written by the publish script; the page links the commit |
| Index page | `modelpages/templates/modelpages/index.html` | edited here |

The sandbox's script is `publish/to_site.py <name>` there. It copies from the sandbox's git HEAD
(it refuses uncommitted files), so a published model is always a commit anyone can check out.
Each model carries its own copy of the shared `ui/` files, so models never share a file and
one can be updated without touching another.

## Routes

| Path | Audience |
|---|---|
| `/models/` | public; lists the registry entries with `listed: True` that have a folder |
| `/models/<name>` | 301 to `/models/<name>/` (the pages' relative links need the slash) |
| `/models/<name>/` and `/models/<name>/<file>` | public; files of the folder only, path resolved inside it (Django's `static.serve`); a name not in the registry is 404 |

## Rules

- **A model's name is its address and is permanent once shared** (a deck, a talk, a paper may
  hold it): redirect, never rename. Its query-string parameters are the source's URL state;
  additive only once shared, as for the other pages here.
- **Not Django static files.** Served by `modelpages/views.py` from the folder, so a model needs
  no `collectstatic` (HAZARDS.md: collected static is cached at startup) and keeps its own
  relative paths. Every response revalidates (`no-cache`); the pages version their scripts
  (`?v=`), so a browser cannot pair a new page with an old script.
- **HTML gets the site's analytics tag** (`_analytics.html`, before `</head>`).
- **Framing:** a page asked for with `?embed=1` may be framed by anyone
  (`settings.EMBED_FRAME_ANCESTORS`, as `/inventory/` and `/lidar/compare/`); everything else
  keeps `X-Frame-Options: DENY`. That is how a deck at `/decks/` shows a model on a slide: the
  page speaks the deck protocol (its `ui/deck-embed.js`, a copy of `decks_rt`'s), and its
  "Copy for a deck" button gives a live element with this site's address. One copy here
  serves every deck, public, instead of a copy inside each deck's folder.
- `check_invariants` (6d) checks every registry entry has a folder with `index.html` and
  `SOURCE.json`, and every folder is registered.
- Indexed by search engines (not in `robots.txt`): the models are public work. Set
  `listed: False` to serve one only to whoever has the link.

## Updating a model

    cd ~/Claude_projects/geomorph_sandbox && git commit ... && git push      # the change, committed in the source
    publish/to_site.py buttressed-failure-style                             # into this checkout
    # test at http://localhost:8001/models/buttressed-failure-style/ (dev mounts ./modelpages; no restart)
    # commit here; after Hig's go-ahead, the ordinary push + deploy

A new model: an entry in `registry.py`, an entry in the source's publish script, publish, test,
deploy. Nothing else on the site changes.
