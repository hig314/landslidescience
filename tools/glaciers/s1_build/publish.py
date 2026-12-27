"""Publish chosen timelapse builds to production's own tile folder on R2.

    publish.py NAME [NAME ...]        stage only: says what would go
    publish.py NAME [NAME ...] --push stage, then upload (tiles first, manifest last)

NAME is a build ('amalia_desc') or a job's name ('amalia' = both directions).
Names add to those already published (data/glaciers/s1_tiles_src/published.json).

Production reads glaciers/s1_tiles_pub/ (GLACIER_TILES_URL in its .env), which
holds only what was chosen here. The full set (glaciers/s1_tiles/, r2_tiles.sh)
waits on Hig's review. A tile that also shows an unpublished build is refused.
The page rereads the manifest within 5 minutes; no deploy is needed.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = '/Volumes/Nunatak/glacier_s1_tiles/out_anchor'
STAGE = '/Volumes/Nunatak/glacier_s1_tiles/out_pub'
LIST = '/Users/Hig/Claude_projects/landslidescience/data/glaciers/s1_tiles_src/published.json'


def main():
    push = '--push' in sys.argv
    names = [a for a in sys.argv[1:] if not a.startswith('--')]
    man = json.load(open(SRC + '/manifest.json'))
    pub = set(json.load(open(LIST))) if os.path.exists(LIST) else set()
    for n in names:
        hit = [s for s in man['scenes'] if s in (n, n + '_asc', n + '_desc')]
        if not hit:
            sys.exit('no tiles for ' + n)
        pub.update(hit)
    if not pub:
        sys.exit(__doc__)
    tiles = {k: t for k, t in man['tiles'].items() if pub & set(t['scenes'])}
    mixed = {k: t['scenes'] for k, t in tiles.items() if set(t['scenes']) - pub}
    if mixed:
        sys.exit('these tiles also show unpublished builds: %s' % mixed)
    shutil.rmtree(STAGE, ignore_errors=True)
    size = 0
    for t in tiles.values():
        q = os.path.join(STAGE, t['src'])
        os.makedirs(os.path.dirname(q), exist_ok=True)
        os.link(os.path.join(SRC, t['src']), q)
        size += os.path.getsize(q)
    out = dict(man, tiles=tiles, scenes={s: man['scenes'][s] for s in sorted(pub)})
    json.dump(out, open(STAGE + '/manifest.json', 'w'))
    print('%d tiles, %.0f MB: %s' % (len(tiles), size / 1e6, ', '.join(sorted(pub))))
    if push:
        subprocess.run(['sh', HERE + '/r2_tiles.sh'], check=True,
                       env=dict(os.environ, S1_TILES_OUT=STAGE, S1_TILES_DEST='glaciers/s1_tiles_pub'))
        json.dump(sorted(pub), open(LIST, 'w'), indent=1)


main()
