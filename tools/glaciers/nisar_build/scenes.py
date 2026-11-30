"""Pick one NISAR GCOV pass per month for an area and track (NISAR timelapse, step 1).

    scenes.py NAME --bbox W S E N --track 164 --dir A [--frame 32]

A pass can reach the area in two consecutive frames (Kachemak Bay, track 78:
frames 31 and 32): the frames of one pass (same track, same day) are taken
together, and their union must cover the area. Without --frame, every frame.

ASF lists an acquisition once per release (BETA, PROVISIONAL, validated V1; the
urgent-response 'UR' products are left out). Per acquisition the latest release is
kept; per month the pass nearest the 15th whose frame covers the whole area.
Writes OUT/NAME/scenes.json: area, track, and per month the chosen pass (url,
release, date) with the month's other passes listed, for editing by hand.
docs/GLACIERS.md "NISAR timelapse".
"""
import argparse, collections, datetime as dt, json, os, urllib.parse, urllib.request

OUT = '/Volumes/Nunatak/glacier_nisar'
RANK = {'NISAR_L2_GCOV_V1': 3, 'NISAR_L2_GCOV_PROVISIONAL_V1': 2, 'NISAR_L2_GCOV_BETA_V1': 1}

ap = argparse.ArgumentParser()
ap.add_argument('name')
ap.add_argument('--bbox', nargs=4, type=float, required=True, metavar=('W', 'S', 'E', 'N'))
ap.add_argument('--track', type=int, required=True)
ap.add_argument('--dir', choices=['A', 'D'], required=True)
ap.add_argument('--frame', type=int)
a = ap.parse_args()
W, S, E, N = a.bbox
poly = f'POLYGON(({W} {S},{E} {S},{E} {N},{W} {N},{W} {S}))'
q = urllib.parse.urlencode({'dataset': 'NISAR', 'processingLevel': 'GCOV', 'intersectsWith': poly,
                            'flightDirection': 'ASCENDING' if a.dir == 'A' else 'DESCENDING',
                            'relativeOrbit': a.track, 'maxResults': 2000, 'output': 'geojson'})
F = json.load(urllib.request.urlopen('https://api.daac.asf.alaska.edu/services/search/param?' + q, timeout=120))['features']
from shapely.geometry import shape, box
from shapely.ops import unary_union
area = box(W, S, E, N)
frames = {}                                       # (day, frame) -> the latest release of that frame
for f in F:
    p = f['properties']
    if p['collectionName'] not in RANK or (a.frame and p['frameNumber'] != a.frame):
        continue
    key = (p['startTime'][:10], p['frameNumber'])
    c = {'start': p['startTime'], 'rank': RANK[p['collectionName']],
         'release': p['collectionName'].replace('NISAR_L2_GCOV_', '') or 'V1',
         'url': p['url'], 'file': p['fileName'], 'frame': p['frameNumber'], 'geom': shape(f['geometry']),
         'crid': p.get('crid'), 'pge': p.get('pgeVersion')}
    if key not in frames or c['rank'] > frames[key]['rank']:
        frames[key] = c
passes = collections.defaultdict(list)            # day -> its frames
for (day, _), c in frames.items():
    passes[day].append(c)
by_month = collections.defaultdict(list)
for day, fs in passes.items():
    fs.sort(key=lambda c: c['frame'])
    cover = unary_union([c['geom'] for c in fs]).intersection(area).area / area.area
    # only the frames that reach the area
    fs = [c for c in fs if c['geom'].intersects(area)]
    by_month[day[:7]].append({'start': fs[0]['start'], 'release': min((c['release'] for c in fs), key=len),
                              'url': fs[0]['url'], 'urls': [c['url'] for c in fs], 'frames': [c['frame'] for c in fs],
                              'releases': [c['release'] for c in fs], 'cover': round(cover, 3)})
months = {}
for m in sorted(by_month):
    full = [c for c in by_month[m] if c['cover'] >= 0.995]
    if not full:
        print(m, 'no pass covers the whole area:', [(c['start'][:10], c['cover']) for c in by_month[m]])
        continue
    mid = dt.datetime.strptime(m + '-15', '%Y-%m-%d')
    full.sort(key=lambda c: abs(dt.datetime.strptime(c['start'][:10], '%Y-%m-%d') - mid))
    months[m] = {'pick': full[0], 'others': [{'start': c['start'], 'release': c['release']} for c in full[1:]]}
    print(m, full[0]['start'][:10], full[0]['release'], f"({len(full) - 1} other)")
od = os.path.join(OUT, a.name); os.makedirs(od, exist_ok=True)
json.dump({'name': a.name, 'bbox': a.bbox, 'track': a.track, 'dir': a.dir, 'frame': a.frame,
           'made': dt.datetime.now().isoformat(timespec='seconds'), 'months': months},
          open(os.path.join(od, f'scenes_{a.dir}{a.track}.json'), 'w'), indent=1)
print(len(months), 'months ->', os.path.join(od, f'scenes_{a.dir}{a.track}.json'))
