"""Landsat by date and place, 1972 onward, without downloading a scene.

The Sentinel-2 fetch (sentinel.py) starts in 2015. Landsat reaches back to
1972, which is what dating an older event needs. The archive is public domain
(USGS), and Microsoft's Planetary Computer serves Collection 2 as tiled
GeoTIFFs that a window can be read out of over range requests, with a free
token that needs no account. The USGS bucket on AWS is requester-pays, which
is why this does not read from there.

Two collections:
  landsat-c2-l2   TM / ETM+ / OLI, 30 m, surface reflectance (1982 onward)
  landsat-c2-l1   MSS, 60 m, digital numbers (1972 to 1992 or so)
Planetary Computer does not hold the TM-era Level-1, so there is no choice of
processing level here the way there is for Sentinel-2.

WHAT IS STORED is the linkage, as for Sentinel-2: scene id, centre, window
size, band list and asset URLs in `TraceRaster.source_ref`. sentinel.build()
sends a row whose kind starts with "landsat" here for its window.

SHORTWAVE INFRARED FIRST. On a glacier the composite that separates rock
debris from ice is SWIR / NIR / red: ice and snow absorb at 1.6 um and come
out cyan, debris stays brown. MSS has no such band and falls back to
NIR / red / green.

Alaska has holes that no setting fixes: almost nothing in 1988-91 and 1996-98
(no ground station in view), and Landsat 7 is striped after May 2003.
"""
import json
import re
import threading
import time
import urllib.request

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{account}/{container}"
COLLECTIONS = ("landsat-c2-l2", "landsat-c2-l1")
UA = "landslidescience/1 (+https://landslidescience.org)"
SCENE_RE = re.compile(r"^[A-Za-z0-9_]{6,80}$")
_BLOB_RE = re.compile(r"^https://([a-z0-9]+)\.blob\.core\.windows\.net/([a-z0-9-]+)/")

SENSOR = {"landsat-1": "MSS", "landsat-2": "MSS", "landsat-3": "MSS",
          "landsat-4": "TM", "landsat-5": "TM", "landsat-7": "ETM+",
          "landsat-8": "OLI", "landsat-9": "OLI"}

# composite -> band names in file order. "nrg" for the TM family is written
# R, G, B, NIR with the colour interpretation set, which is what the baker's
# false colour keys off; MSS is written red, green, NIR, NIR and read by
# position (see raster_tiles._bake).
COMPOSITES = {
    "swir": ["swir16", "nir08", "red"],
    "nrg": ["red", "green", "blue", "nir08"],
}
MSS_BANDS = ["red", "green", "nir08", "nir09"]


def _get(url, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method="POST" if data else "GET",
        headers={"Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def stac_search(url, body, max_pages=12):
    """Every feature of a STAC search, following its "next" links."""
    out = []
    for _ in range(max_pages):
        doc = _get(url, body, timeout=90)
        feats = doc.get("features") or []
        out += feats
        nxt = next((l for l in doc.get("links", []) if l.get("rel") == "next"), None)
        if not nxt or not feats:
            break
        nb = nxt.get("body") or {}
        body = {**body, **nb} if nxt.get("merge") else (nb or body)
        url = nxt.get("href") or url
    return out


_FIELDS = {"include": ["id", "collection", "properties.datetime",
                       "properties.eo:cloud_cover", "properties.platform",
                       "properties.view:sun_elevation",
                       "properties.sat:orbit_state", "properties.sat:relative_orbit"],
           "exclude": ["assets", "links", "geometry", "bbox", "stac_extensions"]}


def orbit_label(p):
    """Radar only: "desc 131". Scenes of one relative orbit share a viewing
    geometry and can be compared; others cannot."""
    state, rel = p.get("sat:orbit_state"), p.get("sat:relative_orbit")
    if not state or rel is None:
        return None
    return f"{'asc' if str(state).startswith('asc') else 'desc'} {rel}"


def scene_rows(features):
    out = []
    for f in features:
        p = f.get("properties", {})
        dt = p.get("datetime") or ""
        if len(dt) < 10:
            continue
        out.append({"scene": f["id"], "collection": f.get("collection"),
                    "date": dt[:10], "datetime": dt,
                    "cloud_cover": p.get("eo:cloud_cover"),
                    "sun": p.get("view:sun_elevation"),
                    "platform": p.get("platform"), "orbit": orbit_label(p)})
    return out


def scenes(lon, lat, start, end):
    """Every Landsat scene over a point between two dates, oldest first.
    Light rows only (no asset URLs): about ten seconds for the whole archive."""
    feats = stac_search(STAC + "/search", {
        "collections": list(COLLECTIONS),
        "intersects": {"type": "Point", "coordinates": [float(lon), float(lat)]},
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": 1000, "fields": _FIELDS})
    return sorted(scene_rows(feats), key=lambda s: s["datetime"])


def item(collection, scene):
    """One scene's bands, looked up by id. The asset URLs always come from
    here, never from a caller, because they are what the server reads."""
    if collection not in COLLECTIONS or not SCENE_RE.match(scene or ""):
        raise ValueError("not a Landsat scene id")
    f = _get(f"{STAC}/collections/{collection}/items/{scene}")
    p = f.get("properties", {})
    a = f.get("assets", {})
    names = ("red", "green", "blue", "nir08", "nir09", "swir16")
    return {"scene": f["id"], "collection": collection,
            "datetime": p.get("datetime", ""), "date": (p.get("datetime") or "")[:10],
            "cloud_cover": p.get("eo:cloud_cover"), "platform": p.get("platform"),
            "assets": {n: a[n]["href"] for n in names if n in a and a[n].get("href")}}


def bands_for(assets, composite):
    """The band list a composite means for this scene: MSS has one answer."""
    if "swir16" not in assets:
        return [b for b in MSS_BANDS if b in assets], "nrg"
    composite = composite if composite in COMPOSITES else "swir"
    return list(COMPOSITES[composite]), composite


def title_for(it):
    # Landsats 4 and 5 carried both instruments: the collection says which.
    plat = it.get("platform") or ""
    n = plat.rsplit("-", 1)[-1]
    sensor = "MSS" if it.get("collection") == "landsat-c2-l1" else SENSOR.get(plat, "")
    return f"Landsat {n} {sensor}".strip() + f" {it['date']}"


# --- reading -----------------------------------------------------------------

_tokens = {}
_tok_lock = threading.Lock()


def sign(href):
    """Append Planetary Computer's read token. Anything that is not one of
    its blob URLs is refused: this is the only place a URL becomes a read."""
    m = _BLOB_RE.match(href or "")
    if not m:
        raise ValueError("not a Planetary Computer asset")
    key = (m.group(1), m.group(2))
    with _tok_lock:
        tok, until = _tokens.get(key, (None, 0))
        if not tok or until < time.time():
            tok = _get(SAS.format(account=key[0], container=key[1]))["token"]
            _tokens[key] = (tok, time.time() + 30 * 60)
    return href.split("?")[0] + "?" + tok


def read_window(hrefs, lon, lat, half_m, max_px=None):
    """The same square, centred on a point, out of several remote rasters.

    -> (array[band, y, x], crs, transform). Bands of different pixel size
    (Sentinel-2's 20 m SWIR beside its 10 m red) come back on one grid, at the
    coarsest of them, or coarser still when `max_px` caps the side: a
    decimated read takes the file's own overviews, so a small preview costs a
    small read.
    """
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import transform
    from rasterio.windows import from_bounds

    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_TIMEOUT="60",
               GDAL_HTTP_MAX_RETRY="3", GDAL_HTTP_RETRY_DELAY="2")
    half_m = float(half_m)
    with rasterio.Env(**env):
        srcs = [rasterio.open(h) for h in hrefs]
        try:
            crs = srcs[0].crs
            xs, ys = transform("EPSG:4326", crs, [float(lon)], [float(lat)])
            res = max(abs(s.transform.a) for s in srcs)
            if max_px:
                res = max(res, 2 * half_m / max_px)
            n = max(2, int(round(2 * half_m / res)))
            # snapped to the first band's grid so repeat reads line up
            t0 = srcs[0].transform
            x0 = t0.c + round((xs[0] - half_m - t0.c) / abs(t0.a)) * abs(t0.a)
            y1 = t0.f - round((t0.f - (ys[0] + half_m)) / abs(t0.e)) * abs(t0.e)
            stack = []
            for s in srcs:
                win = from_bounds(x0, y1 - 2 * half_m, x0 + 2 * half_m, y1, s.transform)
                stack.append(s.read(1, window=win, out_shape=(n, n),
                                    boundless=True, fill_value=0))
        finally:
            for s in srcs:
                s.close()
    return np.stack(stack), crs, from_origin(x0, y1, 2 * half_m / n, 2 * half_m / n)


def fetch_window(ref, lon, lat, half_m, out_tif):
    """A row's linkage -> the GeoTIFF the baker takes. Called by
    sentinel.build() for rows whose kind starts with "landsat"."""
    import rasterio
    from rasterio.enums import ColorInterp

    bands = ref["bands"]
    arr, crs, tr = read_window([sign(ref["assets"][b]) for b in bands], lon, lat, half_m)
    if not arr.any():
        raise ValueError("window is entirely empty -- off the scene edge?")
    prof = dict(driver="GTiff", count=len(bands), height=arr.shape[1],
                width=arr.shape[2], transform=tr, crs=crs, dtype=arr.dtype,
                compress="deflate", nodata=0, photometric="MINISBLACK")
    ci = {"red": ColorInterp.red, "green": ColorInterp.green, "blue": ColorInterp.blue}
    with rasterio.open(out_tif, "w", **prof) as d:
        d.write(arr)
        if bands == COMPOSITES["nrg"]:
            d.colorinterp = [ci.get(b, ColorInterp.undefined) for b in bands]
        else:
            # read by position: no band may be taken for alpha or for a colour
            d.colorinterp = [ColorInterp.gray] + [ColorInterp.undefined] * (len(bands) - 1)
    return out_tif
