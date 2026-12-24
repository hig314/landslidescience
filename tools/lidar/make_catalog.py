#!/usr/bin/env python3
"""make_catalog.py -- build data/lidar/catalog.geojson.

This is the piece that answers "what lidar exists, where, from when, and how do
I actually get it" -- the question the public sources answer badly. One feature
per hosted dataset, carrying the real data footprint plus the URLs of both
products.

The footprint is a REAL footprint, not a bounding box. These surveys are flight
strips and coastal ribbons: Homer's data covers ~95 km2 inside a 600 km2
bounding box, so a bbox would overstate coverage roughly six-fold and send
people looking for data that isn't there. gdal_footprint traces the actual
valid-data boundary; we run it against a coarse overview level so it costs
seconds rather than a full pass over 80 GB.

Usage:  tools/lidar/make_catalog.py [--out PATH]
"""

import argparse
import datetime
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

for _var in ("PROJ_LIB", "PROJ_DATA"):
    os.environ.pop(_var, None)

import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from rasterio import features  # noqa: E402
from rasterio.enums import Resampling  # noqa: E402
from rasterio.transform import Affine  # noqa: E402
from rasterio.warp import transform_geom  # noqa: E402
from shapely.geometry import MultiPolygon, mapping, shape  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GDAL_BIN = Path(os.environ.get("GDAL_BIN", "/opt/homebrew/bin"))

BUILD = Path(os.environ.get("LIDAR_BUILD", "/Volumes/Nunatak/lidar_build"))
COG_DIR = Path(os.environ.get("LIDAR_COG_OUT", BUILD / "cog"))
PM_DIR = Path(os.environ.get("LIDAR_PM_OUT", ROOT / "data" / "lidar" / "pmtiles"))
# Where the archive COGs are served from. They live in Cloudflare R2 behind the
# bucket's custom domain (CDN-cached, CORS for Range/ETag), not on the droplet:
# 38 GB does not fit there and a 12 GB download must never pass through the two
# gunicorn workers. Pushed by tools/lidar/r2_sync.sh into <bucket>/cog/.
COG_PUBLIC_BASE = os.environ.get("LIDAR_COG_PUBLIC_BASE",
                                 "https://lidar.landslidescience.org/cog")
# The web pyramids moved to R2 too (2026-09-11): 7.3 GB that no longer needs
# droplet disk, and every range read now comes off Cloudflare instead of two
# gunicorn workers. The bucket's CORS allowlist must include every origin that
# reads them (landslidescience.org and the dev origin do).
PMTILES_PUBLIC_BASE = os.environ.get(
    "LIDAR_PMTILES_PUBLIC_BASE", "https://lidar.landslidescience.org/pmtiles")
# Per-tile URLs through the tile Worker (workers/lidar-tiles, 2026-09-14): each
# tile is cached at the Cloudflare edge instead of every view paying an R2 range
# read plus directory lookups. Empty = no tile URLs in the catalog, and clients
# read the archives directly via pmtiles_url; set it once the Worker is live.
# The ?v= token is the archive's ETag as R2 serves it right now, so it changes
# exactly when the bytes on R2 change -- which is what lets the Worker cache
# every tile as immutable. (A local mtime would not do: the catalog can be
# regenerated before an upload finishes, and tiles of the old archive would be
# cached for a year under the new token.) No ETag = not on R2 = no tile URL.
TILES_PUBLIC_BASE = os.environ.get("LIDAR_TILES_PUBLIC_BASE", "").rstrip("/")
# The bucket itself, whatever base this catalogue's URLs use. Local pyramids and
# COGs are optional (2026-11-05): the bytes of a published survey live on R2, and
# 270 GB of local copies should not be what keeps it in the catalogue.
R2_BASE = os.environ.get("LIDAR_R2_BASE", "https://lidar.landslidescience.org").rstrip("/")
# Baked terrain context under the surveys (bake_context.py); advertised as the
# catalog's top-level "context" member once the archive exists.
CONTEXT_ID = "ctx_3dep"

# Footprint detail. 0.0001 deg is ~11 m of latitude -- finer than anyone needs
# for "does this survey cover my slope?", and keeps the whole catalog small
# enough to ship as one eagerly-loaded GeoJSON.
SIMPLIFY_DEG = 0.0004
# 40 m: footprints are a where-is-there-data cue at z8-12, not a boundary
# product (the archive carries the exact edge). At 11 m the 25-survey catalog
# was 5.4 MB / 94k vertices (Glacier Bay alone 58k) and took a visitor on a
# slow link 25 s to load before the raster panel could work (2026-09-13);
# at 40 m it is 0.3 MB / 13k vertices with the same areas to 0.1 km2.
SIMPLIFY_M = 40.0
MIN_PART_KM2 = 0.02   # islands smaller than this add vertices, not information
# Trace against the coarsest overview still >= this on its long side.
FOOTPRINT_TARGET_PX = 4000


def _open(req, timeout):
    """urlopen, tried three times unless the server ANSWERS no (an HTTP error is an answer; a timeout or a reset is not).
    Every caller reads a failure as "not on the bucket", so one dropped connection used to take a survey, a slope layer
    or a tile URL out of the catalogue: on 2026-11-24 a build beside an upload lost two surveys and a slope pyramid, and
    the rebuild on an idle link still lost one tile URL."""
    import time, urllib.error, urllib.request
    for attempt in range(3):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 + 4 * attempt)


def _on_bucket(url):
    """Is this object actually served? HEAD only -- nothing is downloaded."""
    import urllib.request
    if not url.startswith("http"):
        return True          # a local-base catalogue: nothing to verify
    req = urllib.request.Request(url, method="HEAD")
    # A User-Agent is not optional here. Cloudflare answers 403 to urllib's
    # default "Python-urllib/3.x", so without this every probe fails and the
    # check reports that NOTHING is on the bucket -- which, for a guard whose
    # job is to withhold anything unverified, means it withholds the entire
    # catalogue. Verified: 403 with the default agent, 200 with this one.
    req.add_header("User-Agent", "landslidescience-catalog/1 (+https://landslidescience.org)")
    try:
        with _open(req, 15) as r:
            return r.status == 200
    except Exception:
        return False


def _r2_size(key):
    """Size of <bucket>/<key> as R2 reports it, or None if it is not there."""
    import urllib.request
    req = urllib.request.Request(f"{R2_BASE}/{key}", method="HEAD",
                                 headers={"User-Agent": "landslidescience-catalog/1 (+https://landslidescience.org)"})
    try:
        with _open(req, 30) as r:
            return int(r.headers.get("Content-Length") or 0) or None
    except Exception:
        return None


def _pyramid(name, on_r2_ok):
    """(bytes, url base) of a pyramid, or (None, None) if there is none to list.

    A survey with no local copy is read from R2. So is one whose local copy
    matches R2, when this catalogue's own base is a local route: a dev catalogue
    then reads the bucket and does not depend on the local file. A local copy
    that differs from R2 is a rebuild not uploaded yet, so it keeps the route.
    A gated or dev_only survey never asks the bucket (on_r2_ok False)."""
    pm = PM_DIR / f"{name}.pmtiles"
    local = pm.stat().st_size if pm.exists() else None
    remote = _r2_size(f"pmtiles/{name}.pmtiles") if on_r2_ok else None
    if local is None and remote is None:
        return None, None
    if remote is not None and local in (None, remote):
        base = PMTILES_PUBLIC_BASE if PMTILES_PUBLIC_BASE.startswith("http") else f"{R2_BASE}/pmtiles"
        return remote, base
    return local, PMTILES_PUBLIC_BASE


def footprint(path):
    """Trace where the archive actually has data, as a 4326 MultiPolygon.

    Reads the coarsest overview still >= FOOTPRINT_TARGET_PX on its long
    side, masks nodata, polygonises the mask and simplifies it. The nodata
    comparison is done at float32 on purpose: vendor GeoTIFFs kept in
    translate mode carry a decimal tag such as "-3.402823e+38" whose double
    value is not the float32 pixel written from it, so a double comparison
    can miss the sentinel. (Checked 2026-09-11: gdal_footprint, which this
    replaces, was in fact handling it -- the few box-shaped footprints, Glen
    Alps, Eagle River and Ketchikan 2024, are rectangular deliveries filled
    edge to edge. Areas agree to 0.1 km2 on every dataset.) A guard on
    anything below -1e30 covers a file whose tag was dropped altogether.
    """
    with rasterio.open(path) as src:
        long_side = max(src.width, src.height)
        factor = 1
        for f in src.overviews(1):
            if long_side / f >= FOOTPRINT_TARGET_PX:
                factor = f
        out_h = max(1, round(src.height / factor))
        out_w = max(1, round(src.width / factor))
        # Nearest keeps the overview's own values; the COG overviews were built
        # with AVERAGE, which already ignores nodata, so no sentinel bleeds in.
        a = src.read(1, out_shape=(out_h, out_w), resampling=Resampling.nearest)
        valid = np.isfinite(a)
        if src.nodata is not None:
            valid &= a != np.float32(src.nodata)
        valid &= a > -1e30
        if not valid.any():
            return None
        # The elevation range, free: the valid mask is already in hand. The
        # viewer needs the MINIMUM for 3D terrain -- MapLibre sets its far
        # clip plane from the minimum of the tile under the map centre alone,
        # and reports 0 when that tile has no data, so a deep survey with a
        # lot of nodata gets a clip plane computed as if the seabed were at
        # sea level and everything deeper is clipped away.
        v = a[valid]
        footprint.z_range = (float(v.min()), float(v.max()))
        del v
        transform = src.transform * Affine.scale(src.width / out_w, src.height / out_h)
        polys = [shape(g) for g, v in features.shapes(valid.astype("uint8"), mask=valid,
                                                        transform=transform, connectivity=8)
                 if v == 1]
        geom = unary_union(polys)
        # Simplify in the source's own units; every archive is projected UTM,
        # where SIMPLIFY_M matches the old 0.0001 deg of latitude.
        tol = SIMPLIFY_M if src.crs.is_projected else SIMPLIFY_DEG
        geom = geom.simplify(tol, preserve_topology=True)
        # Drop specks smaller than a few overview cells: stray returns and
        # single-pixel islands add vertices, not information.
        cell = abs(transform.a * transform.e)
        parts = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
        parts = [g for g in parts if g.area >= max(4 * cell, MIN_PART_KM2 * 1e6 if src.crs.is_projected else 0)]
        if not parts:
            return None
        gj = transform_geom(src.crs, "EPSG:4326", mapping(MultiPolygon(parts)), precision=5)
        if gj["type"] == "Polygon":
            gj = {"type": "MultiPolygon", "coordinates": [gj["coordinates"]]}
        return gj


def geom_area_km2(geom):
    """Spherical-excess-free approximation: good enough for a coverage number."""
    def ring_area(ring):
        # equirectangular projection about the ring's own mean latitude
        lat0 = sum(p[1] for p in ring) / len(ring)
        k = math.cos(math.radians(lat0))
        s = 0.0
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            s += (x1 * k) * y2 - (x2 * k) * y1
        return abs(s) / 2 * (111320.0 ** 2) / 1e6

    polys = ([geom["coordinates"]] if geom["type"] == "Polygon"
             else geom["coordinates"])
    total = 0.0
    for poly in polys:
        if not poly:
            continue
        total += ring_area(poly[0])
        for hole in poly[1:]:
            total -= ring_area(hole)
    return total


def r2_etag(name):
    """ETag of pmtiles/<name>.pmtiles on R2, normalised (no W/, no quotes), or None."""
    import urllib.request
    # Cloudflare's bot protection answers Python's default User-Agent with 403.
    req = urllib.request.Request(f"{R2_BASE}/pmtiles/{name}.pmtiles", method="HEAD",
                                 headers={"User-Agent": "landslidescience-make_catalog/1"})
    try:
        with _open(req, 30) as r:
            tag = r.headers.get("ETag") or ""
    except Exception:
        return None
    tag = tag.strip()
    if tag.startswith("W/"):
        tag = tag[2:]
    return tag.strip('"') or None


def tiles_url(name):
    if not TILES_PUBLIC_BASE:
        return None
    v = r2_etag(name)
    if not v:
        print(f"  {name}: not on R2 yet, no tile URL", file=sys.stderr)
        return None
    return f"{TILES_PUBLIC_BASE}/{name}/{{z}}/{{x}}/{{y}}.png?v={v}"


def geom_bounds(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    xs = [p[0] for poly in polys for r in poly for p in r]
    ys = [p[1] for poly in polys for r in poly for p in r]
    return [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "lidar" / "catalog.geojson"))
    ap.add_argument("--no-context", action="store_true", help="omit the baked terrain context member")
    ap.add_argument("--include-gated", action="store_true", help="include gated surveys (admin catalog)")
    ap.add_argument("--gated-only", action="store_true",
                    help="write ONLY the gated surveys (the admin companion catalogue)")
    ap.add_argument("--verify-r2", action="store_true",
                    help="before listing a survey, check its pyramid is actually on the "
                         "bucket; skip it if not")
    ap.add_argument("--include-dev", action="store_true",
                    help="include datasets marked dev_only (method tests, never published)")
    args = ap.parse_args()

    sys.path.insert(0, str(HERE))
    import lidar_manifest          # datasets.json + the gitignored datasets.local.json
    manifest = lidar_manifest.load()
    points_path = HERE / "points.json"
    points_ids = ({s["id"] for s in json.loads(points_path.read_text())["surveys"]}
                  if points_path.exists() else set())
    features = []
    # What the last dev catalogue measured, so a survey with no local COG need
    # not read its overview over the network again (33 s against 3 s on one of
    # the smallest). Trusted only while the COG's size on R2 is unchanged.
    prior_path = ROOT / "data" / "lidar" / "catalog.geojson"
    prior = ({f["properties"]["id"]: f for f in json.loads(prior_path.read_text())["features"]}
             if prior_path.exists() else {})

    include_gated = "--include-gated" in sys.argv
    include_dev = "--include-dev" in sys.argv
    # --gated-only writes the companion catalogue that the server serves to
    # signed-in data admins and to nobody else. It is a SEPARATE file rather
    # than a flag inside the public one, because the public catalogue is
    # world-readable: anything in it is disclosed, including the existence,
    # title, footprint and notes of a survey we are not ready to publish.
    gated_only = "--gated-only" in sys.argv
    verify_r2 = "--verify-r2" in sys.argv
    if gated_only:
        include_gated = True

    # A dev_only survey is never uploaded to R2 -- that is what dev_only means
    # -- so a dev catalogue that carries the R2 base writes URLs which are all
    # guaranteed 404s, and the dataset silently shows nothing on the map while
    # every other layer behaves. Cost an afternoon on 2026-09-17: the Kenai
    # 2008 rebuild was complete and correct and simply could not be seen.
    if (include_dev or gated_only) and PMTILES_PUBLIC_BASE.startswith("http"):
        print("\n  ERROR: --include-dev with the public R2 base "
              f"({PMTILES_PUBLIC_BASE}).\n"
              "  A dev_only dataset is not on R2, so every URL for it would 404 and the\n"
              "  layer would appear to be broken rather than missing. Point the catalogue\n"
              "  at the dev server's own routes:\n\n"
              "    LIDAR_PMTILES_PUBLIC_BASE=/lidar/pmtiles \\\n"
              "    LIDAR_COG_PUBLIC_BASE=/lidar/cog \\\n"
              "      python3 make_catalog.py --include-dev\n\n"
              "  Those routes serve a local copy where one is mounted and redirect to R2\n"
              "  otherwise, so published surveys keep working too.\n", file=sys.stderr)
        return 2
    for ds in manifest["datasets"]:
        # dev_only: a surface built to compare methods against each other, not a
        # survey. It must never reach the public catalog by default -- these are
        # several renderings of the SAME ground, and a reader who met two of them
        # in the survey list would reasonably think they were two surveys.
        if ds.get("dev_only") and not include_dev:
            continue
        # retired: superseded by a better surface over the same ground. The
        # entry stays in the manifest because it carries what was learned
        # about that delivery, and because a bare deletion invites the next
        # person to rebuild it from the source file they just found.
        if ds.get("retired"):
            print(f"  skip {ds['id']}: retired -- {ds['retired'][:80]}", file=sys.stderr)
            continue
        if ds.get("owner_only") and not ds.get("gated"):
            sys.exit(f"{ds['id']}: owner_only without gated would publish it")
        if gated_only and not ds.get("gated"):
            continue
        # Listing a survey whose tiles are not there yet is the one failure
        # that looks like a broken layer rather than a missing one: the entry
        # resolves, the map asks for tiles, and the reader gets nothing with
        # no way to tell that publication is simply mid-flight. Checked here
        # so it cannot depend on whoever runs this remembering the order.
        verify_here = verify_r2 and not ds.get("gated") and not ds.get("dev_only")
        if verify_here:
            url = f"{PMTILES_PUBLIC_BASE}/{ds['id']}.pmtiles"
            if not _on_bucket(url):
                print(f"  SKIP {ds['id']}: pyramid not on the bucket yet ({url})",
                      file=sys.stderr)
                continue
        if ds.get("gated") and not include_gated:
            print(f"  skip {ds['id']}: gated (pass --include-gated for the admin catalog)", file=sys.stderr)
            continue
        did = ds["id"]
        on_r2_ok = not ds.get("gated") and not ds.get("dev_only")
        cog = COG_DIR / f"{did}.tif"
        cog_bytes = cog.stat().st_size if cog.exists() else (_r2_size(f"cog/{did}.tif") if on_r2_ok else None)
        if not cog_bytes:
            print(f"  skip {did}: no archive COG yet", file=sys.stderr)
            continue
        # Smaller copies of the archive offered for download (manifest key
        # "downloads": [{"res_m": 8, "resampling": "average"}], built by
        # make_downloads.py as cog/<id>_<res>m.tif). Listed only when the file
        # is there -- on the bucket for a production catalogue -- so that a
        # manifest key alone cannot produce a link that 404s.
        downloads = []
        for dl in ds.get("downloads") or []:
            name = f"{did}_{dl['res_m']:g}m.tif" if dl.get("res_m") else f"{did}_{dl['name']}.tif"   # a coarser copy, or a named companion (water)
            local = COG_DIR / name
            if on_r2_ok and (verify_here or not local.exists()):
                dl_bytes = _r2_size(f"cog/{name}")
            else:
                dl_bytes = local.stat().st_size if local.exists() else None
            if dl_bytes:
                downloads.append({"res_m": dl.get("res_m"), "resampling": dl.get("resampling"), "name": dl.get("name"),
                                  "label": dl.get("label"), "about": dl.get("about"),
                                  "url": f"{COG_PUBLIC_BASE}/{name}", "bytes": dl_bytes})
            else:
                print(f"  note {did}: download copy {name} not there; not listed", file=sys.stderr)
        # Linked surfaces the viewer draws see-through over the bed (ls_water.js:
        # manifest "surfaces": [{"kind": "water", "encoding": "terrarium"},
        # {"kind": "sea", "encoding": "mapbox"}] -> pmtiles/<id>_wsurf.pmtiles and
        # pmtiles/<id>_sea.pmtiles, built by the topobathy stream). All or none:
        # the water without its sea, or a URL that 404s, is a broken layer.
        SURF_FILE = {"water": "wsurf", "sea": "sea"}
        surfaces = []
        for sf in ds.get("surfaces") or []:
            sb, sbase = _pyramid(f"{did}_{SURF_FILE[sf['kind']]}", on_r2_ok)
            if verify_here and not _r2_size(f"pmtiles/{did}_{SURF_FILE[sf['kind']]}.pmtiles"):
                sb = None
            if not sb:
                print(f"  note {did}: surface '{sf['kind']}' not there; no surfaces listed", file=sys.stderr)
                surfaces = []
                break
            surfaces.append({"kind": sf["kind"], "encoding": sf.get("encoding", "mapbox"),
                             "url": f"{sbase}/{did}_{SURF_FILE[sf['kind']]}.pmtiles", "bytes": sb})
        # The pyramid is what the viewer actually draws. A survey whose archive
        # exists but whose tiles do not is mid-build: listing it advertises a
        # pmtiles_url that 404s, and the viewer shows an entry that renders
        # nothing. Caught the first time on pow_2018, catalogued from a build
        # still running in another terminal.
        pm_bytes, pm_base = _pyramid(did, on_r2_ok)
        if pm_bytes is None:
            print(f"  skip {did}: no tile pyramid yet (still building?)",
                  file=sys.stderr)
            continue

        print(f"  footprint: {did}", file=sys.stderr)
        footprint.z_range = None
        # No local COG: read its overview off the bucket, as any /vsicurl client does.
        cog_path = cog if cog.exists() else f"/vsicurl/{R2_BASE}/cog/{did}.tif"
        was = prior.get(did)
        if was and not cog.exists() and was["properties"].get("cog_bytes") == cog_bytes:
            geom = was["geometry"]
            z_range = (was["properties"]["z_min"], was["properties"]["z_max"])
        else:
            was = None
            geom = footprint(cog_path)
            z_range = footprint.z_range
        if geom is None:
            print(f"  skip {did}: empty footprint", file=sys.stderr)
            continue
        area = geom_area_km2(geom)

        if was:
            width, height = (int(v) for v in was["properties"]["grid"].split(" x "))
        else:
            with rasterio.open(cog_path) as src:
                width, height = src.width, src.height

        slope_bytes, slope_base = _pyramid(f"{did}_slope", on_r2_ok)
        ortho_bytes, ortho_base = _pyramid(f"{did}_ortho", on_r2_ok)
        # The companion products were decided by the LOCAL file alone, so a
        # survey whose main pyramid had reached the bucket but whose slope or
        # ortho had not was listed advertising a URL that 404s -- the exact
        # thing the main-pyramid check above exists to prevent, just applied
        # to one of three products. pow_2018 sat in that state for 31 hours
        # while its slope pyramid failed to upload. Drop only the URL: the
        # client falls back to its in-browser gradient with no slope_url, and
        # simply offers no ortho option without ortho_url, so a survey missing
        # a companion degrades instead of breaking.
        if verify_here:
            if slope_bytes and not _on_bucket(f"{PMTILES_PUBLIC_BASE}/{did}_slope.pmtiles"):
                print(f"  {did}: slope pyramid not on the bucket yet -- omitting slope_url",
                      file=sys.stderr)
                slope_bytes = None
            if ortho_bytes and not _on_bucket(f"{PMTILES_PUBLIC_BASE}/{did}_ortho.pmtiles"):
                print(f"  {did}: ortho not on the bucket yet -- omitting ortho_url",
                      file=sys.stderr)
                ortho_bytes = None
        features.append({
            "type": "Feature",
            "geometry": geom,
            "properties": {
                "id": did,
                "title": ds["title"],
                "region": ds.get("region", "Other"),
                "year": ds["year"],
                "product": ds["product"],
                "native_res_m": round(ds["native_res_m"], 4),
                "horizontal_crs": f"EPSG:{ds['target_epsg']}",
                "vertical_datum": ds.get("vertical_datum"),
                # Gated surveys only: served to superusers, not all data users.
                "owner_only": bool(ds.get("owner_only")) or None,
                "min_zoom": ds["min_zoom"],
                "max_zoom": ds["max_zoom"],
                "grid": f"{width} x {height}",
                "coverage_km2": round(area, 1),
                "bounds": geom_bounds(geom),
                "pmtiles_url": f"{pm_base}/{did}.pmtiles",
                "pmtiles_bytes": pm_bytes,
                "tiles_url": tiles_url(did),
                "slope_tiles_url": tiles_url(f"{did}_slope") if slope_bytes else None,
                # Companion slope pyramid (build_lidar.py --stage slope): 8-bit
                # degrees in slope_step steps, 255 = nodata. Absent until built;
                # the client then falls back to its in-browser gradient.
                "slope_url": f"{slope_base}/{did}_slope.pmtiles" if slope_bytes else None,
                "slope_bytes": slope_bytes,
                "slope_step": 0.5 if slope_bytes else None,
                # How the viewer treats nodata inside a tile this survey
                # touches. Default 'missing' keeps it a void, which is right
                # where a void is water the sensor could not see. 'holes'
                # fills from the regional DEM, which is right where a void is
                # simply outside a small survey's flight polygon.
                "fill_mode": ds.get("fill_mode") or None,
                # Who produced the survey, for the credits table. Deliberately
                # null rather than guessed where it has not been established:
                # a blank in the table is a question to answer, a wrong credit
                # is worse than none.
                "source": ds.get("source") or None,
                # Where that credit can be checked: a DOI for the
                # published deliveries, a landing page otherwise.
                "source_url": ds.get("source_url") or None,
                "z_min": z_range[0] if z_range else None,
                "z_max": z_range[1] if z_range else None,
                # The orthomosaic from the same flight, for the viewer to
                # drape over this surface. Only advertised when the pyramid is
                # actually built, so a manifest flag alone cannot produce a
                # layer that 404s.
                "ortho_url": (f"{ortho_base}/{did}_ortho.pmtiles"
                              if ortho_bytes else None),
                "ortho_bytes": ortho_bytes or None,
                "cog_url": f"{COG_PUBLIC_BASE}/{did}.tif",
                "cog_bytes": cog_bytes,
                "downloads": downloads or None,
                "surfaces": surfaces or None,
                # Tidal datums in the survey's vertical datum: the viewer's
                # sea-level buttons. Only with surfaces to flood.
                "tide_levels": (ds.get("tide_levels") or None) if surfaces else None,
                # The survey's point cloud page (tools/lidar/points.json,
                # points_publish.py): its revisions, ours and the surveyor's.
                # Listed only once the survey's index is on the bucket.
                # "points_survey" in the manifest names the survey whose
                # page it is, for a DEM gridded from another survey's points
                # (kodiak_2009_reclass: revision r1 of kodiak_2009).
                "points_url": (f"{R2_BASE}/points/{ds.get('points_survey', did)}/index.html"
                               if ds.get("points_survey", did) in points_ids and on_r2_ok
                               and _r2_size(f"points/{ds.get('points_survey', did)}/index.json") else None),
                "notes": ds.get("notes", ""),
            },
        })

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # What this catalogue IS, recorded in the catalogue. Several are produced
    # from one manifest -- public, dev, gated-only -- and they are otherwise
    # indistinguishable once written, so anything reading one has to guess
    # whether a dev-only survey appearing in it is correct or a leak. It is
    # not guesswork if the file says.
    fc = {"type": "FeatureCollection",
          "build": {"include_dev": include_dev, "include_gated": include_gated,
                    "gated_only": gated_only,
                    "generated": datetime.datetime.now(datetime.timezone.utc)
                                 .replace(microsecond=0).isoformat()},
          "features": features}
    ctx_bytes, ctx_base = _pyramid(CONTEXT_ID, True)
    # --no-context: leave the baked context out (e.g. a production catalog
    # switched to the tile Worker before the context has been reviewed on dev).
    if ctx_bytes and "--no-context" not in sys.argv:
        # A GeoJSON foreign member: the terrain context every survey composites
        # over in 3D (USGS 3DEP 1/3 arc-second, baked; the client over-zooms it
        # past max_zoom and falls back to the live service outside it).
        fc["context"] = {"id": CONTEXT_ID, "title": "USGS 3DEP 1/3 arc-second context",
                         "min_zoom": 5, "max_zoom": 13,
                         "pmtiles_url": f"{ctx_base}/{CONTEXT_ID}.pmtiles",
                         "pmtiles_bytes": ctx_bytes,
                         "tiles_url": tiles_url(CONTEXT_ID)}
    # Compact: every visitor to /inventory/ and /lidar/ downloads this first.
    out.write_text(json.dumps(fc, separators=(",", ":")))

    print(f"\nwrote {out}  ({len(features)} datasets)")
    for f in features:
        p = f["properties"]
        mb = (p["pmtiles_bytes"] or 0) / 2 ** 20
        per = mb / p["coverage_km2"] if p["coverage_km2"] else 0
        print(f"  {p['id']:14s} {p['coverage_km2']:8.1f} km2  "
              f"pmtiles {mb:7.1f} MB ({per:.2f} MB/km2)  "
              f"cog {p['cog_bytes'] / 2**30:5.2f} GB")


if __name__ == "__main__":
    sys.exit(main() or 0)
