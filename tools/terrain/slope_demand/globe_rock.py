#!/opt/anaconda3/bin/python3
"""Third pass of the global run, for glacier contact: the blocks whose ice the FIRST pass took off (IceBoost regions 01 and 02,
Alaska and western Canada, status 'ice'), done again with the ice counted as rock.

globe_rock.py --out DIR [--workers 7]    DIR is the first pass's folder; writes DIR/rock/blocks/..., resumes from DIR/rock/done.txt
globe_rock.py --out DIR --at lon,lat     one block, printed

With globe_ice.py this gives every glacierised block both ways; globe_contact.py takes the difference."""
import argparse, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import globe as G
from globe import DX, CORE, MARGIN, crs_of
_real = G.thickness
def run(job):
    g, i, j, out = job; t = time.time(); m = int(MARGIN / DX); n = int(CORE / DX) + 2 * m
    try:
        th, _ = _real(crs_of(g), i * CORE - MARGIN, (j + 1) * CORE + MARGIN, n, DX)
        if th.max() <= 1: return g, i, j, 'same', time.time() - t
    except Exception as e: return g, i, j, f'FAILED thickness {e!r}'[:300], time.time() - t
    G.thickness = lambda crs, x0, y1, nn, dx: (np.zeros((nn, nn), np.float32), False)      # globe.run reads the name at call time
    r = G.run(job); return r[0], r[1], r[2], r[3], time.time() - t
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out'); ap.add_argument('--workers', type=int, default=7); ap.add_argument('--at'); a = ap.parse_args()
    out = Path(a.out) / 'rock'; (out / 'blocks').mkdir(parents=True, exist_ok=True)
    if a.at: lo, la = map(float, a.at.split(',')); print(run((*G.block_at(lo, la), out))); sys.exit()
    first = [l.split() for l in (Path(a.out) / 'done.txt').read_text().splitlines()]; todo = [(l[0], int(l[1]), int(l[2])) for l in first if l[3] in ('ok', 'none', 'flat') and l[-2].startswith('ice')]
    df = out / 'done.txt'; done = {(l.split()[0], int(l.split()[1]), int(l.split()[2])) for l in df.read_text().splitlines()} if df.exists() else set()
    jobs = [(g, i, j, out) for g, i, j in todo if (g, i, j) not in done]; print(len(todo), 'blocks had their ice taken off', len(jobs), 'to look at', flush=True); t0 = time.time()
    with Pool(a.workers, maxtasksperchild=20) as P:
        for k, (g, i, j, msg, dt) in enumerate(P.imap_unordered(run, jobs, chunksize=1), 1):
            print(f'{k}/{len(jobs)} {g} {i}_{j} {msg} ({dt:.0f}s, {(time.time() - t0) / 60:.0f} min)', flush=True)
            if not msg.startswith('FAILED'): open(df, 'a').write(f'{g} {i} {j} {msg} {dt:.0f}\n')
