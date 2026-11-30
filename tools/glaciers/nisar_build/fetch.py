"""Read each chosen NISAR pass over the area onto the timelapse tiles' zoom-12 grid
(NISAR timelapse, step 3).

    fetch.py NAME --scenes scenes_A164.json [--months 2026-08 ...]

Only the window is read from each GCOV .h5 (HTTP range requests through h5py:
the file is chunked 512x512, gzip). The download link is ASF's, followed with the
Earthdata login in ~/.netrc to a short-lived signed address, fetched anew per pass.
HHHH and HVHV (gamma0, linear power) are warped in linear power to Web Mercator on
the zoom-12 grid (512 px tiles, 19.109 m Mercator px), snapped to whole tiles round
the area, then stored as dB float16: OUT/NAME/<dir><track>/<month>.npz (hh, hv,
the pass's start time, release). Temporary GeoTIFFs live on Nunatak, never the
boot disk. A month already stored is skipped.
"""
import argparse, json, math, os, subprocess, sys, tempfile, time
import numpy as np

OUT = '/Volumes/Nunatak/glacier_nisar'
GDALWARP = '/opt/homebrew/bin/gdalwarp'
GDALTRANSFORM = '/opt/homebrew/bin/gdaltransform'
R = 6378137.0
HALF = math.pi * R
Z0, TS = 12, 512
PX = 2 * HALF / (2 ** Z0 * TS)


def merc(lon, lat):
    return lon * math.pi / 180 * R, R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def tile_grid(bbox):
    """Whole zoom-12 tiles round the area: (x0, y1 in Mercator m, width px, height px, tile range)."""
    W, S, E, N = bbox
    x0, y0 = merc(W, S); x1, y1 = merc(E, N)
    span = 2 * HALF / 2 ** Z0
    tx0 = int((x0 + HALF) // span); tx1 = int((x1 + HALF) // span)
    ty0 = int((HALF - y1) // span); ty1 = int((HALF - y0) // span)
    gx0 = -HALF + tx0 * span; gy1 = HALF - ty0 * span
    return gx0, gy1, (tx1 - tx0 + 1) * TS, (ty1 - ty0 + 1) * TS, (tx0, ty0, tx1, ty1)


def signed_url(url, cookie):
    out = subprocess.run(['curl', '-s', '-n', '-L', '-c', cookie, '-b', cookie, '-r', '0-0', '-o', '/dev/null',
                          '-w', '%{http_code} %{url_effective}', url], capture_output=True, text=True, timeout=120).stdout
    code, eff = out.split(' ', 1)
    if code not in ('200', '206'):
        raise RuntimeError(f'ASF answered {code} for {url}')
    return eff


def read_pass(url, grid, tmpdir, cookie):
    import fsspec, h5py, rasterio
    from rasterio.transform import from_origin
    gx0, gy1, gw, gh, _ = grid
    f = fsspec.filesystem('http').open(signed_url(url, cookie), 'rb', block_size=8 * 2 ** 20, cache_type='blockcache')
    h = h5py.File(f, 'r')
    g = h['science/LSAR/GCOV/grids/frequencyA']
    epsg = int(g['projection'][()])
    x = g['xCoordinates'][:]; y = g['yCoordinates'][:]
    # the grid's outline (edges sampled, not only corners) in the pass's projection, 1 km margin
    xs = np.linspace(gx0, gx0 + gw * PX, 9); ys = np.linspace(gy1 - gh * PX, gy1, 9)
    pts = [(a, b) for a in xs for b in (ys[0], ys[-1])] + [(a, b) for a in (xs[0], xs[-1]) for b in ys]
    txt = subprocess.run([GDALTRANSFORM, '-s_srs', 'EPSG:3857', '-t_srs', f'EPSG:{epsg}'],
                         input='\n'.join(f'{a} {b}' for a, b in pts), capture_output=True, text=True).stdout
    P = np.array([[float(v) for v in l.split()[:2]] for l in txt.strip().split('\n')])
    m = 1000
    ci = np.where((x >= P[:, 0].min() - m) & (x <= P[:, 0].max() + m))[0]
    ri = np.where((y >= P[:, 1].min() - m) & (y <= P[:, 1].max() + m))[0]
    if len(ci) < 2 or len(ri) < 2:                  # this frame does not reach the grid
        h.close(); f.close()
        return None
    dx = float(x[1] - x[0]); dy = float(y[1] - y[0])
    tr = from_origin(x[ci[0]] - dx / 2, y[ri[0]] - dy / 2, dx, -dy)
    out = {}
    for k in ('HHHH', 'HVHV'):
        a = g[k][ri[0]:ri[-1] + 1, ci[0]:ci[-1] + 1].astype(np.float32)
        a[~np.isfinite(a) | (a <= 0)] = np.nan
        src = os.path.join(tmpdir, k + '_src.tif'); dst = os.path.join(tmpdir, k + '_3857.tif')
        with rasterio.open(src, 'w', driver='GTiff', width=a.shape[1], height=a.shape[0], count=1, dtype='float32',
                           crs=f'EPSG:{epsg}', transform=tr, nodata=np.nan, tiled=True, compress='deflate') as o:
            o.write(a, 1)
        del a
        subprocess.run([GDALWARP, '-q', '-overwrite', '-t_srs', 'EPSG:3857', '-te', str(gx0), str(gy1 - gh * PX),
                        str(gx0 + gw * PX), str(gy1), '-ts', str(gw), str(gh), '-r', 'bilinear', '-srcnodata', 'nan',
                        '-dstnodata', 'nan', '-wm', '2048', '-co', 'TILED=YES', '-co', 'COMPRESS=DEFLATE', src, dst],
                       check=True)
        b = rasterio.open(dst).read(1)
        out[k] = (10 * np.log10(np.where(b > 0, b, np.nan))).astype(np.float16)
        os.remove(src); os.remove(dst)
    meta = {'epsg': epsg, 'window_rows': [int(ri[0]), int(ri[-1])], 'window_cols': [int(ci[0]), int(ci[-1])]}
    h.close(); f.close()
    return out, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('--scenes', required=True)
    ap.add_argument('--months', nargs='*')
    a = ap.parse_args()
    od = os.path.join(OUT, a.name)
    sc = json.load(open(os.path.join(od, a.scenes)))
    grid = tile_grid(sc['bbox'])
    gx0, gy1, gw, gh, tiles = grid
    sd = os.path.join(od, f"{sc['dir']}{sc['track']}"); os.makedirs(sd, exist_ok=True)
    json.dump({'x0': gx0, 'y1': gy1, 'w': gw, 'h': gh, 'px': PX, 'z': Z0, 'tiles_x0y0x1y1': tiles, 'crs': 'EPSG:3857'},
              open(os.path.join(od, 'grid.json'), 'w'), indent=1)
    print(f'grid {gw} x {gh} px ({(tiles[2] - tiles[0] + 1) * (tiles[3] - tiles[1] + 1)} zoom-12 tiles)', flush=True)
    tmp = tempfile.mkdtemp(prefix='tmp_', dir=od)
    cookie = os.path.join(tmp, 'cookie')
    for mo, e in sc['months'].items():
        if a.months and mo not in a.months:
            continue
        fp = os.path.join(sd, mo + '.npz')
        if os.path.exists(fp):
            print(mo, 'have'); continue
        t0 = time.time()
        for attempt in range(3):
            try:
                # a pass in two frames: the second fills what the first lacks
                img, meta = None, []
                for u in e['pick'].get('urls') or [e['pick']['url']]:
                    got = read_pass(u, grid, tmp, cookie)
                    if got is None:
                        continue
                    part, m_ = got; meta.append(m_)
                    if img is None:
                        img = part
                    else:
                        for k in img:
                            img[k] = np.where(np.isfinite(img[k]), img[k], part[k])
                if img is None:
                    raise RuntimeError('no frame reaches the grid')
                break
            except Exception as ex:                       # noqa: BLE001
                print(mo, 'attempt', attempt + 1, 'failed:', str(ex)[:200], flush=True); time.sleep(30)
        else:
            continue
        part = fp[:-4] + '.part.npz'
        np.savez(part, hh=img['HHHH'], hv=img['HVHV'], start=e['pick']['start'], release=e['pick']['release'],
                 meta=json.dumps(meta), frames=json.dumps(e['pick'].get('frames', [])))
        os.replace(part, fp)
        ok = np.isfinite(img['HHHH']).mean()
        print(f"{mo} {e['pick']['start'][:10]} {e['pick']['release']}: {time.time() - t0:.0f} s, {ok:.0%} of grid filled",
              flush=True)
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
