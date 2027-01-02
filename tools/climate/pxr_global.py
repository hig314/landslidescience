#!/opt/anaconda3/bin/python3
"""PXR-2 10-day return levels for the globe, land only, on the grid of the GPEX file, so the two can be set side by side.

PXR-2: Courty et al. 2019 (ERA5 1979-2018, GEV with the shape fixed at 0.114, 0.25 degree, whole globe); levels from pxr_eval.py levels.
    -> /Volumes/Nunatak/climate_build/pxr/pxr_10d.tif    0.1 degree, EPSG:4326, 1800 x 3600 from 90 N, float32 mm in 10 days
         1 ten-year   2 hundred-year   3 five-hundred-year   4 land class: 1 land of the GPEX file, 2 land south of 58 S (ETOPO 2022 surface above 0)
Bilinear between PXR's nodes and nothing else: no fine pattern, no fill (PXR has a value everywhere), no desert floor (its own low values stand).
Land north of 58 S is the land of gpex_10d.tif (band 7 > 0: GPEX cells, filled cells, desert floor), so both products cover the same cells there;
south of it GPEX has nothing and land is where more than half the cell's ETOPO 2022 surface is above sea level (ice sheets and shelves included).
No landslide data enters this."""
import json
from pathlib import Path
import numpy as np, rasterio
from rasterio.transform import from_origin
from scipy import ndimage as ndi
OUT = Path('/Volumes/Nunatak/climate_build/pxr'); GP = '/Volumes/Nunatak/climate_build/gpex_global/gpex_10d.tif'; ETOPO = '/Volumes/Nunatak/terrain_src/etopo2022/ETOPO_2022_v1_30s_N90W180_surface.tif'
def main():
    L = np.load(OUT / 'pxr_10d.npy').astype('f8'); lat = 90 - (np.arange(1800) + .5) / 10; lon = -180 + (np.arange(3600) + .5) / 10; LO, LA = np.meshgrid(lon, lat)
    cls = np.zeros((1800, 3600), 'u1')
    with rasterio.open(GP) as g: c = g.read(7); cls[:c.shape[0]] = np.where(c > 0, 1, 0)
    r0 = c.shape[0]                                                    # first row south of the GPEX file (58 S)
    with rasterio.open(ETOPO) as d:
        for r in range(r0, 1800, 40):
            n = min(40, 1800 - r); z = d.read(1, window=((r * 12, (r + n) * 12), (0, 43200))).reshape(n, 12, 3600, 12); cls[r:r + n] = np.where((z > 0).mean((1, 3)) > .5, 2, 0)
    B = []
    for b in range(3):
        a = np.concatenate([L[b], L[b][:, :1]], 1); v = ndi.map_coordinates(a, [(90 - LA) / .25, (LO + 180) / .25], order=1, mode='nearest'); B.append(np.where(cls > 0, v, -9999).astype('f4'))
    with rasterio.open(OUT / 'pxr_10d.tmp.tif', 'w', driver='GTiff', height=1800, width=3600, count=4, dtype='float32', crs='EPSG:4326', transform=from_origin(-180, 90, 0.1, 0.1), nodata=-9999, compress='deflate', tiled=True) as o:
        for i, v in enumerate(B): o.write(v, i + 1)
        o.write(np.where(cls > 0, cls, -9999).astype('f4'), 4)
    (OUT / 'pxr_10d.tmp.tif').rename(OUT / 'pxr_10d.tif')
    w = np.cos(np.radians(LA)); st = dict(cells_class1=int((cls == 1).sum()), cells_class2=int((cls == 2).sum()))
    for k, m in (('north_of_58S', cls == 1), ('south_of_58S', cls == 2)):
        st[k] = {n: [float(x) for x in np.percentile(B[i][m], [1, 5, 50, 95, 99, 100])] for i, n in ((0, 't10'), (2, 't500'))}
    json.dump(st, open(OUT / 'pxr_global.json', 'w'), indent=1); print(json.dumps(st))
if __name__ == '__main__': main()
