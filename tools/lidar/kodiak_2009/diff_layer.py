#!/opt/anaconda3/bin/python3
"""Difference layer for the DEV /lidar/ viewer: a re-classified Kodiak surface minus the delivered DTM.

    PATH=/opt/homebrew/bin:$PATH env -u PROJ_LIB -u PROJ_DATA /opt/anaconda3/bin/python3 \
        tools/lidar/kodiak_2009/diff_layer.py [--over kodiak_2009_reclass_s10ob]

Ours (1 m) minus the delivered 2 m DTM (the archive COG of kodiak_2009, bilinear to
our 1 m lattice), coloured in bands and tiled as RGBA PNG PMTiles into
data/lidar_dev/pmtiles/. --over's own catalogue entry gets `veg_url`, so the viewer
draws the bands over that surface with its coloured-overlay control (the slot
tools/lidar/topobathy/noaa_diff.py's render uses), and the delivered DTM is added to
the dev catalogue as kodiak_2009 so the viewer's Difference control has it to offer. Dev only: nothing
here is under data/lidar/. Also writes the float difference beside the surface.
"""
import argparse, json, os, shutil, sys
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

REPO = Path(os.environ.get("LS_REPO", "/Users/Hig/Claude_projects/landslidescience"))
W = Path("/Volumes/Nunatak/lidar_build/kodiak_2009/reclass")
VENDOR = "/Volumes/Nunatak/lidar_build/cog/kodiak_2009.tif"
SURFACES = {"kodiak_2009_reclass_s10ob": W / "kodiak_2009_reclass_s10ob_1m.tif",
            "kodiak_2009_reclass_s10obc": W / "kodiak_2009_reclass_s10obc_1m.tif",
            "kodiak_2009_reclass_s10obd": W / "kodiak_2009_reclass_s10obd_1m.tif",
            "kodiak_2009_reclass_s10obe": W / "kodiak_2009_reclass_s10obe_1m.tif",
            "kodiak_2009_reclass_s10obf": W / "kodiak_2009_reclass_s10obf_1m.tif",
            "kodiak_2009_reclass_a10obf": W / "kodiak_2009_reclass_a10obf_1m.tif",
            "kodiak_2009_reclass_a10obh": W / "kodiak_2009_reclass_a10obh_1m.tif"}

# ours - delivered.  Red: ours HIGHER; blue: ours LOWER; clear within 0.25 m (the spread of the two is 0.07 m)
BANDS = [(-1e9, -5, "#08306b", "over 5 m lower"), (-5, -2, "#2171b5", "2-5 m lower"), (-2, -1, "#6baed6", "1-2 m lower"),
         (-1, -0.5, "#9ecae1", "0.5-1 m lower"), (-0.5, -0.25, "#deebf7", "0.25-0.5 m lower"),
         (0.25, 0.5, "#fee0d2", "0.25-0.5 m higher"), (0.5, 1, "#fcae91", "0.5-1 m higher"), (1, 2, "#fb6a4a", "1-2 m higher"),
         (2, 5, "#cb181d", "2-5 m higher"), (5, 1e9, "#67000d", "over 5 m higher")]
ONLY_OURS = ("#e6c700", "only in ours")
ONLY_THEIRS = ("#8c8c8c", "only in the delivered DTM")
ND = -9999.0


def rgb(col): return [int(col[1 + 2 * k:3 + 2 * k], 16) for k in range(3)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--over", default="kodiak_2009_reclass_s10ob"); ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    sys.path.insert(0, str(REPO / "tools" / "lidar")); import build_lidar as BL
    did = f"{a.over}_diff"; work = W / "diff" / a.over; work.mkdir(parents=True, exist_ok=True)
    dif_p = W / f"{did}_1m.tif"; rgba_p = work / "rgba.tif"
    counts = np.zeros(len(BANDS), np.int64); n_both = n_ours = n_theirs = 0
    with rasterio.open(SURFACES[a.over]) as o, rasterio.open(VENDOR) as v0:
        v = WarpedVRT(v0, crs=o.crs, transform=o.transform, width=o.width, height=o.height, resampling=Resampling.bilinear)
        prof = dict(driver="GTiff", width=o.width, height=o.height, crs=o.crs, transform=o.transform, tiled=True, blockxsize=512, blockysize=512)
        with rasterio.open(dif_p, "w", count=1, dtype="float32", nodata=ND, compress="zstd", predictor=3, **prof) as dd, \
             rasterio.open(rgba_p, "w", count=4, dtype="uint8", compress="deflate", photometric="RGB", alpha="YES", **prof) as dr:
            for r0 in range(0, o.height, 2048):
                win = Window(0, r0, o.width, min(2048, o.height - r0))
                zo = o.read(1, window=win); zv = v.read(1, window=win)
                ho = zo != o.nodata; hv = zv != v0.nodata
                both = ho & hv
                d = np.where(both, zo - zv, np.float32(ND)).astype(np.float32)
                dd.write(d, 1, window=win)
                out = np.zeros((4,) + d.shape, np.uint8)
                for i, (lo, hi, col, _) in enumerate(BANDS):
                    m = both & (d >= lo) & (d < hi); counts[i] += int(m.sum())
                    for k, c in enumerate(rgb(col)): out[k][m] = c
                    out[3][m] = 255
                for m, (col, _) in ((ho & ~hv, ONLY_OURS), (hv & ~ho, ONLY_THEIRS)):
                    for k, c in enumerate(rgb(col)): out[k][m] = c
                    out[3][m] = 255
                dr.write(out, window=win)
                n_both += int(both.sum()); n_ours += int((ho & ~hv).sum()); n_theirs += int((hv & ~ho).sum())
    print(f"both {n_both / 1e6:.2f} km2, only ours {n_ours / 1e6:.2f}, only delivered {n_theirs / 1e6:.2f}")
    for (lo, hi, _, lab), c in zip(BANDS, counts): print(f"  {lab:20s} {c / 1e6:7.3f} km2  {c / n_both * 100:6.2f} %")
    within = n_both - int(counts.sum()); print(f"  {'within 0.25 m':20s} {within / 1e6:7.3f} km2  {within / n_both * 100:6.2f} %")

    cat_p = REPO / "data" / "lidar_dev" / "catalog.geojson"; cat = json.load(open(cat_p))
    base = next(f for f in cat["features"] if f["properties"]["id"] == a.over)
    props = base["properties"]; zmin, zmax = props["min_zoom"], props["max_zoom"]
    title = f"{did} — ours minus the delivered 2 m DTM"
    tiles = work / "tiles"; shutil.rmtree(tiles, ignore_errors=True)
    BL.run([str(BL.GDAL_BIN / "gdal"), "raster", "tile", "--min-zoom", str(zmin), "--max-zoom", str(zmax), "-r", "nearest", "--convention", "xyz",
            "--skip-blank", "--webviewer", "none", "-j", str(a.jobs), "--no-intersection-ok", "-f", "PNG", str(rgba_p), str(tiles)], env=BL.clean_env())
    mb = work / f"{did}.mbtiles"; mb.unlink(missing_ok=True)
    BL.dir_to_mbtiles(tiles, mb, dict(id=did, title=title, min_zoom=zmin, max_zoom=zmax), "png", description=title)
    pm = REPO / "data" / "lidar_dev" / "pmtiles" / f"{did}_veg.pmtiles"
    BL.run([BL.PMTILES, "convert", str(mb), str(pm)]); mb.unlink(missing_ok=True); shutil.rmtree(tiles, ignore_errors=True)

    # The overlay rides on --over's OWN entry, and the delivered DTM gets an entry beside it. A separate "_diff" entry
    # (first version, 2026-12-21) shared --over's elevation pyramid, so the viewer's Difference control offered it and
    # drew zero everywhere (Hig).
    legend = [[c, l] for _, _, c, l in BANDS] + [list(ONLY_OURS), list(ONLY_THEIRS)]
    mark = " || Banded overlay: "
    props.update(region="Kodiak", veg_url=f"/lidar/dev/pmtiles/{pm.name}", veg_legend=legend,
                 notes=props.get("notes", "").split(mark)[0] + mark + (
                     f"this surface minus the delivered 2 m DTM (bilinear to the 1 m lattice), under the control headed 'Vegetation height'. Red: ours is "
                     f"HIGHER; blue: LOWER; clear within 0.25 m ({within / n_both * 100:.0f} % of the {n_both / 1e6:.1f} km2 both cover). Yellow: only ours has "
                     f"a value ({n_ours / 1e6:.2f} km2); grey: only the delivered DTM ({n_theirs / 1e6:.2f} km2, mostly water it fills). For a continuous "
                     f"ramp use Difference against kodiak_2009 (heights in the tiles are stored to 0.1 m, so that view steps in decimetres). Float "
                     f"difference: {dif_p}. tools/lidar/kodiak_2009/diff_layer.py."))
    pub = json.load(open(REPO / "data" / "lidar" / "catalog.geojson"))
    ref = json.loads(json.dumps(next(g for g in pub["features"] if g["properties"]["id"] == "kodiak_2009")))
    ref["properties"].update(title="kodiak_2009 — delivered 2 m DTM (as published; here to difference against)",
                             pmtiles_url="/lidar/pmtiles/kodiak_2009.pmtiles", slope_url="/lidar/pmtiles/kodiak_2009_slope.pmtiles",
                             tiles_url=None, slope_tiles_url=None, published=datetime.now().astimezone().isoformat(timespec="seconds"))
    cat["features"] = [g for g in cat["features"] if g["properties"]["id"] not in (did, "kodiak_2009")] + [ref]
    shutil.copy(cat_p, cat_p.with_name(f"catalog.geojson.bak_{datetime.now():%Y%m%d%H%M}"))
    tmp = cat_p.with_suffix(".tmp"); json.dump(cat, open(tmp, "w")); tmp.replace(cat_p)
    print(f"{did}: {pm} ({pm.stat().st_size / 1e6:.1f} MB); catalogue {cat_p} ({len(cat['features'])} surveys)")


if __name__ == "__main__":
    main()
