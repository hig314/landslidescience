#!/opt/anaconda3/bin/python3
"""Mapterhorn's planet file, z10-z11 only, as one local PMTiles archive: a download that can be paused.

    fetch_planet.py start      fetch, or carry on (run it in the background)
    fetch_planet.py pause      stop it; at most the few 32 MB pieces in hand are lost
    fetch_planet.py status

`pmtiles extract` does the same but starts over after any interruption, which on a slow line means a lost night.
Here the pieces are written straight into their place in the final file (.part), and each finished piece is listed in
pieces.txt; when all are in, the directories are written and the file is renamed. See KEEP_THIS.md beside it."""
import gzip, json, os, signal, subprocess, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from pmtiles.tile import deserialize_header, deserialize_directory, serialize_header, serialize_directory, zxy_to_tileid, Compression, Entry
URL = 'https://download.mapterhorn.com/planet.pmtiles'; D = Path('/Volumes/Nunatak/terrain_src/mapterhorn_planet'); OUT = D / 'planet_z10_11.pmtiles'
PART, DONE, PLAN, PID, LOG = (D / n for n in ('planet_z10_11.pmtiles.part', 'pieces.txt', 'plan.json', 'fetch.pid', 'fetch.log'))
Z0, Z1, PIECE, FRONT, THREADS = 10, 11, 32 * 2 ** 20, 128 * 2 ** 20, 8
def get(a, n, etag=None):
    r = urllib.request.Request(URL, headers={'Range': f'bytes={a}-{a + n - 1}', 'User-Agent': 'curl/8'})
    with urllib.request.urlopen(r, timeout=60) as q:
        if q.status != 206 or (etag and q.headers['ETag'] != etag): raise SystemExit(f'the source file changed or ignores ranges: {q.status} {q.headers["ETag"]}')
        b = q.read(); assert len(b) == n, 'short read'; return b, q.headers['ETag']
def directory(h, off, n, etag): return deserialize_directory(get(h['leaf_directory_offset'] + off, n, etag)[0])
def entries():
    import numpy as np
    c = D / 'entries.npz'; b, etag = get(0, 16384); h = deserialize_header(b[:127])
    if c.exists() and str(np.load(c)['etag']) == etag: return h, etag, [tuple(int(v) for v in r) for r in np.load(c)['E']]   # the walk takes minutes: kept for a resume
    E = _walk(h, b, etag); np.savez(c, etag=etag, E=np.array(E, np.int64)); return h, etag, E
def _walk(h, b, etag):
    """the planet's directory entries that touch z10-z11, cut to those zooms"""
    root = deserialize_directory(b[h['root_offset']:h['root_offset'] + h['root_length']]); lo, hi = zxy_to_tileid(Z0, 0, 0), zxy_to_tileid(Z1 + 1, 0, 0); E = []; todo = [root]
    while todo:
        d = todo.pop(); leaves = []
        for i, e in enumerate(d):
            nxt = d[i + 1].tile_id if i + 1 < len(d) else 1 << 62
            if e.run_length == 0:
                if e.tile_id < hi and nxt > lo: leaves.append(e)
            elif e.tile_id < hi and e.tile_id + e.run_length > lo:
                s = max(e.tile_id, lo); E.append((s, e.offset, e.length, min(e.tile_id + e.run_length, hi) - s))
        with ThreadPoolExecutor(8) as ex: todo += list(ex.map(lambda e: directory(h, e.offset, e.length, etag), leaves))
    return sorted(E)
def finish(h, E, base, meta, T0):
    ent = [Entry(t, o - base, n, r) for t, o, n, r in E]; size = 4096
    while True:
        leaves, root = [], []; pos = 0
        for i in range(0, len(ent), size): s = serialize_directory(ent[i:i + size]); root.append(Entry(ent[i].tile_id, pos, len(s), 0)); leaves.append(s); pos += len(s)
        r = serialize_directory(root)
        if len(r) < 16384 - 127: break
        size *= 2
    lv = b''.join(leaves); H = dict(h); H.update(root_offset=127, root_length=len(r), metadata_offset=16384, metadata_length=len(meta), leaf_directory_offset=16384 + len(meta), leaf_directory_length=len(lv), tile_data_offset=FRONT + T0,
             tile_data_length=max(o + n for _, o, n, _ in E) - base, addressed_tiles_count=sum(x[3] for x in E), tile_entries_count=len(E), tile_contents_count=len({x[1] for x in E}), min_zoom=Z0, max_zoom=Z1, clustered=True, internal_compression=Compression.GZIP)
    if 'center_zoom' in H: H['center_zoom'] = Z0
    assert 16384 + len(meta) + len(lv) < FRONT, 'front too small'
    with open(PART, 'r+b') as f: f.write(serialize_header(H)); f.write(r); f.seek(16384); f.write(meta); f.write(lv); f.flush(); os.fsync(f.fileno())
def start():
    if OUT.exists(): return print('already complete')
    if alive(): return print('already running')
    PID.write_text(str(os.getpid())); t = time.time(); h, etag, E = entries(); base = min(e[1] for e in E); end = max(e[1] + e[2] for e in E); used = sum({e[1]: e[2] for e in E}.values()); T0 = h['tile_data_offset']; n = (T0 + end - base + PIECE - 1) // PIECE
    # Directory offsets count from the start of the source's tile data (T0), not of the file. Piece i holds source bytes
    # base + i*PIECE onward, written at FRONT + i*PIECE, so a tile at directory offset o sits at FRONT + T0 + (o - base).
    # (Until 2026-12-29 this forgot T0 and built an archive of displaced tiles; the first run's pieces were kept.)
    plan = dict(etag=etag, base=base, end=end, pieces=n, piece=PIECE, wanted=None, t0=T0)
    print(f'{len(E)} entries; span {(end - base) / 1e9:.1f} GB, of which {used / 1e9:.1f} GB is wanted; {n} pieces', flush=True)
    import numpy as np
    o = np.array(sorted({(e[1], e[2]) for e in E})); want = np.zeros(n, bool)
    for a, b in zip((T0 + o[:, 0] - base) // PIECE, (T0 + o[:, 0] + o[:, 1] - 1 - base) // PIECE): want[a:b + 1] = True
    print(f'{int(want.sum())} of them hold wanted tiles ({want.sum() * PIECE / 1e9:.1f} GB)', flush=True)
    plan['wanted'] = int(want.sum())
    if PLAN.exists() and json.loads(PLAN.read_text()) != plan: sys.exit('plan.json disagrees with the source: it changed upstream. Remove .part, pieces.txt and plan.json to start over')
    PLAN.write_text(json.dumps(plan))
    if not PART.exists(): open(PART, 'wb').close()
    done = {int(x) for x in DONE.read_text().split()} if DONE.exists() else set(); fd = os.open(PART, os.O_RDWR); lock = threading.Lock(); t0 = time.time(); got = [0]
    def one(i):
        a = base + i * PIECE; m = min(PIECE, T0 + end - a)
        for k in range(200):
            try: b, _ = get(a, m, etag); break
            except SystemExit as e: print(e, flush=True); os._exit(3)
            except Exception as e: time.sleep(min(60, 2 + k * 3))
        else: raise RuntimeError(f'piece {i} failed')
        with lock:
            os.pwrite(fd, b, FRONT + i * PIECE); os.fsync(fd); open(DONE, 'a').write(f'{i}\n'); done.add(i); got[0] += m; v = got[0] / (time.time() - t0)
            print(f'{len(done)}/{int(want.sum())} pieces, {v / 1e6:.1f} MB/s, {(want.sum() - len(done)) * PIECE / v / 3600:.1f} h left', flush=True)
    with ThreadPoolExecutor(THREADS) as ex: list(ex.map(one, [i for i in range(n) if want[i] and i not in done]))
    os.close(fd); finish(h, E, base, get(h['metadata_offset'], h['metadata_length'], etag)[0], T0); PART.rename(OUT); PID.unlink(); print('COMPLETE', OUT.stat().st_size, flush=True)
def alive():
    try: p = int(PID.read_text()); os.kill(p, 0); return p if 'fetch_planet' in subprocess.run(['ps', '-o', 'command=', '-p', str(p)], capture_output=True, text=True).stdout and p != os.getpid() else 0
    except Exception: return 0
if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else ''
    if c == 'start': start()
    elif c == 'pause':
        p = alive()
        if p: os.kill(p, signal.SIGTERM); time.sleep(2)
        PID.unlink(missing_ok=True); print('paused' if p else 'not running')
    elif c == 'status': print('complete' if OUT.exists() else 'running' if alive() else 'not running', len(DONE.read_text().split()) if DONE.exists() else 0, 'of', json.loads(PLAN.read_text())['wanted'] if PLAN.exists() else '?', 'pieces')
    else: print(__doc__)
