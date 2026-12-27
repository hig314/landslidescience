"""Video tiles of every placed Sentinel-1 timelapse, on the one shared grid.

    tiles.py --sources data/glaciers/s1_tiles_src/sources.json [--near NAME ...] [--jobs 4]

To add a build to an existing set use --near, not --only: --only draws the
tiles it cuts from the named sources alone, so a coarse tile shared with a
neighbour loses the neighbour.

docs/GLACIERS.md "Tiled timelapse". The grid is the web map's own: 512 px
tiles at zoom 12 are 19.1 Web-Mercator m per pixel, which is 9.2 m on the
ground at 61 N, the radar's 10 m. Each tile is a small mp4 holding one frame
per calendar month from EPOCH to the newest month of any source, so every
tile plays against one clock. Coarser levels are the zoom-12 pixels averaged.

Two layers, one per look direction: `a/{z}/{x}/{y}.mp4` (ascending) and
`d/...` (descending). A place seen both ways has a tile in each; the
manifest marks the one not shown by default (`alt`).

The sources (`manage.py s1_videos tilesrc FILE` lists them) are of two kinds:
our own builds (stack.npz under SRC, rendered here) and the Earth Engine
exports (the mp4 as placed: its frame's Web-Mercator bounds and the month
of each frame). The builder works per TILE: every source of one direction
that reaches a tile is drawn into it, the surest on top (a build over an
export, a good placement over a fair one). A tile's video covers the box
round its sources; ground inside the box that no source covers is black
(mp4 has no transparency).

Nothing is stored between the sources and the tiles except the builds'
rendered zoom-12 frames (CACHE, about 8 GB, safe to delete).
"""
import argparse, hashlib, json, os, subprocess, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

EPOCH = '2014-10'            # Sentinel-1A's first full month
Z0 = 12                      # native level
TS = 512
R = 6378137.0
HALF = np.pi * R
FPS = 10
OUT = '/Volumes/Nunatak/glacier_s1_tiles/out'
CACHE = '/Volumes/Nunatak/glacier_s1_tiles/cache'
SRC = '/Volumes/Nunatak/glacier_s1_build'
VIDEOS = '/Users/Hig/Claude_projects/landslidescience/data/glacier_videos'
FFMPEG = '/opt/homebrew/bin/ffmpeg'
FFPROBE = '/opt/homebrew/bin/ffprobe'
BATCH = 24                   # tiles encoded at once (one ffmpeg each)
AUDIT = json.load(open(os.path.join(CACHE, 'audit.json'))) if os.path.exists(os.path.join(CACHE, 'audit.json')) else {}
VERSION = 2                  # of the tile scheme; part of every tile's signature
ANCHOR = os.environ.get('S1_ANCHOR', '/Volumes/Nunatak/glacier_s1_anchor')    # anchor.py results; '' = ignore


def _anchor(vid):
    """anchor.py's agreed shift for export `vid` (export px), or None."""
    p = os.path.join(ANCHOR, str(vid), 'result.json')
    if not os.path.exists(p):
        return None
    r = json.load(open(p))
    if 'decision' not in r:                 # written before anchor.py decided; decide from its months now
        import anchor
        anchor.decide(r, r['ground_px_m'])
    if r.get('decision') not in ('confirmed', 'tiebreak'):
        return None
    if r.get('weak') and len(r.get('votes') or []) < 3:      # two weak months: wait for Hig's look
        return None
    return r.get('shift')


def mi(m):
    return (int(m[:4]) - int(EPOCH[:4])) * 12 + int(m[5:7]) - int(EPOCH[5:7])


def month_of(i):
    y, m = divmod(int(EPOCH[5:7]) - 1 + i, 12)
    return '%04d-%02d' % (int(EPOCH[:4]) + y, m + 1)


def res(z):
    return 2 * HALF / (TS * 2 ** z)


def lonlat(x, y):
    return [round(float(np.degrees(x / R)), 7), round(float(np.degrees(2 * np.arctan(np.exp(y / R)) - np.pi / 2)), 7)]


def even_in(lo, hi):
    """Whole even pixel edges inside [lo, hi]: every piece of a tile then has even sides (h264 needs them)."""
    return int(np.ceil(lo / 2.0)) * 2, int(np.floor(hi / 2.0)) * 2


# ---------------------------------------------------------------- sources
class Source:
    """One placed video. geo = (x of the west edge, y of the north edge, pixel width, pixel height) in
    Web-Mercator m; months[k] = calendar index of frame k."""

    def __init__(self, row):
        self.id = row['id']
        self.dir = row['dir'][0]                     # 'a' | 'd'
        self.grade = row.get('grade') or ''
        self.build = row.get('build')
        self.caption = row.get('caption') or ''
        if self.build:
            self.name = self.build
            self.path = os.path.join(SRC, self.build, 'stack.npz')
            self.ok = os.path.exists(self.path)
            if self.ok:
                z = np.load(self.path)
                T = [float(v) for v in z['transform']]
                self.months = [mi(str(m)) for m in z['months']]
                self.h, self.w = [int(v) for v in z['vv'].shape[1:]]
                self.geo = (T[2], T[5], T[0], -T[4])
        else:
            self.name = 'v' + os.path.splitext(row['file'])[0]
            self.path = os.path.join(VIDEOS, row['file'])
            self.ok = os.path.exists(self.path) and bool(row.get('bounds_3857')) and bool(row.get('months'))
            if self.ok:
                o = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                                    '-of', 'csv=p=0', self.path], capture_output=True, text=True).stdout.strip().split(',')
                self.w, self.h = int(o[0]), int(o[1])
                w_, s_, e_, n_ = row['bounds_3857']
                self.geo = (w_, n_, (e_ - w_) / self.w, (n_ - s_) / self.h)
                # tile_audit.py: where a build of ours shows the same ground the same way, the export is
                # moved onto it (a clear match only; the placements were within 100 m on 21 of 24)
                # anchor.py: the export matched on the archive itself, two or more months agreeing
                # (decision confirmed | tiebreak); its shift is in the export's own pixels. Else tile_audit.py
                # where a clear match to a build exists. Else the placement as it stands.
                an = ANCHOR and _anchor(self.id)
                au = AUDIT.get(str(self.id))
                self.fix = 'placed'
                if an:
                    self.geo = (w_ + an['dx'] * self.geo[2], n_ - an['dy'] * self.geo[3]) + self.geo[2:]
                    self.fix = 'anchor'
                elif au and au['ncc'] >= 0.4:
                    self.geo = (w_ + au['dx'] * res(Z0), n_ - au['dy'] * res(Z0)) + self.geo[2:]
                    self.fix = 'audit'
                self.months = [mi(m) if m else None for m in row['months']]      # None: a frame whose label was not read
        if self.ok:
            self.real = sorted(set(m for m in self.months if m is not None))
            # the surest on top: a build over an export, a good placement over a fair one, then the longer record
            self.prio = (2 if self.build else 1 if self.grade == 'good' else 0, len(self.real), self.id)
            st = os.stat(self.path)
            self.sig = '%s:%d:%d:%s' % (self.name, st.st_size, int(st.st_mtime), ','.join('%.1f' % v for v in self.geo))
            r = res(Z0)
            x0, x1 = even_in((self.geo[0] + HALF) / r, (self.geo[0] + self.geo[2] * self.w + HALF) / r)
            y0, y1 = even_in((HALF - self.geo[1]) / r, (HALF - self.geo[1] + self.geo[3] * self.h) / r)
            self.box = (x0, y0, x1, y1)                # zoom-12 pixels, whole and even, inside the frame

    def level_box(self, z):
        """The source's pixels at level z (whole, even, inside its zoom-12 box), or None when under 64 px."""
        f = 2 ** (Z0 - z)
        x0, x1 = even_in(self.box[0] / f, self.box[2] / f)
        y0, y1 = even_in(self.box[1] / f, self.box[3] / f)
        return (x0, y0, x1, y1) if x1 - x0 >= 64 and y1 - y0 >= 64 else None

    def _warp(self, rgb):
        """A frame on the source's own grid -> its zoom-12 box."""
        import cv2
        r = res(Z0)
        gx0, gy0, gx1, gy1 = self.box
        xw, yn, sx, sy = self.geo
        M = np.array([[r / sx, 0, ((gx0 + 0.5) * r - HALF - xw) / sx - 0.5],
                      [0, r / sy, (yn - HALF + (gy0 + 0.5) * r) / sy - 0.5]], np.float64)
        s = r / sx
        if s > 1.2:
            rgb = cv2.GaussianBlur(rgb, (0, 0), 0.45 * s)
        return cv2.warpAffine(rgb, M, (gx1 - gx0, gy1 - gy0), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REPLICATE)

    def cache_path(self):
        return os.path.join(CACHE, '%s_%s.npy' % (self.name, hashlib.md5(self.sig.encode()).hexdigest()[:8]))

    def make_cache(self):
        """A build's rendered zoom-12 frames, one per real month (rendering is the slow part, and every
        level and batch needs them)."""
        import build
        fp = self.cache_path()
        if os.path.exists(fp):
            return
        os.makedirs(CACHE, exist_ok=True)
        z = np.load(self.path)
        vv, vh = z['vv'], z['vh']
        a = np.lib.format.open_memmap(fp + '.part', mode='w+', dtype=np.uint8,
                                      shape=(len(self.months), self.box[3] - self.box[1], self.box[2] - self.box[0], 3))
        for k in range(len(self.months)):
            a[k] = self._warp(build.render(vv[k], vh[k]))
        a.flush(); del a
        os.replace(fp + '.part', fp)

    def frames(self):
        """(calendar index, zoom-12 frame), in the order of the calendar; a month given twice keeps its last frame."""
        if self.build:
            last = {m: k for k, m in enumerate(self.months) if m is not None}
            a = np.load(self.cache_path(), mmap_mode='r')
            for m in sorted(last):
                yield m, np.asarray(a[last[m]])
            return
        p = subprocess.Popen([FFMPEG, '-loglevel', 'error', '-i', self.path, '-fps_mode', 'passthrough', '-f', 'rawvideo',
                              '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        nb = self.w * self.h * 3
        # one frame at a time, as decoded (holding a whole export's frames in each of five workers took
        # 15 GB and filled the swap, 2026-11-28). An export's months run forwards; a month given twice
        # comes out twice and the later frame replaces the earlier in the tile.
        try:
            for k in range(len(self.months)):
                b = p.stdout.read(nb)
                if len(b) < nb:
                    break
                if self.months[k] is not None:
                    yield self.months[k], self._warp(np.frombuffer(b, np.uint8).reshape(self.h, self.w, 3))
        finally:
            p.stdout.close(); p.kill(); p.wait()


def reduce_to(frame12, box12, boxz, z):
    """A zoom-12 frame -> the level's pixels boxz, by averaging whole blocks."""
    import cv2
    f = 2 ** (Z0 - z)
    if f == 1:
        return frame12
    c = frame12[boxz[1] * f - box12[1]:boxz[3] * f - box12[1], boxz[0] * f - box12[0]:boxz[2] * f - box12[0]]
    return cv2.resize(c, (boxz[2] - boxz[0], boxz[3] - boxz[1]), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- the plan
def plan(sources, min_z):
    """Every tile to cut: {key: {'d', 'z', 'tx', 'ty', 'box' (level px), 'parts': [(source index, rect)]}}."""
    tiles = {}
    for si, s in enumerate(sources):
        for z in range(Z0, min_z - 1, -1):
            b = s.level_box(z)
            if b is None:
                break
            for ty in range(b[1] // TS, (b[3] - 1) // TS + 1):
                for tx in range(b[0] // TS, (b[2] - 1) // TS + 1):
                    rect = (max(b[0], tx * TS), max(b[1], ty * TS), min(b[2], (tx + 1) * TS), min(b[3], (ty + 1) * TS))
                    if rect[2] - rect[0] < 2 or rect[3] - rect[1] < 2:
                        continue
                    key = '%s/%d/%d/%d' % (s.dir, z, tx, ty)
                    t = tiles.setdefault(key, {'key': key, 'd': s.dir, 'z': z, 'tx': tx, 'ty': ty, 'parts': []})
                    t['parts'].append((si, rect))
    # Sources that do not touch inside a tile each get their own piece (key, key-1, ...): one box round
    # them all was mostly black where several scenes share a tile (Icy Bay, 2026-11-28).
    pieces = {}
    for key, t in tiles.items():
        groups = []
        for part in sorted(t['parts'], key=lambda p: p[1]):
            r = part[1]
            hit = [g for g in groups if any(r[0] <= q[2] and q[0] <= r[2] and r[1] <= q[3] and q[1] <= r[3] for _, q in g)]
            for g in hit:
                groups.remove(g)
            groups.append(sum(hit, []) + [part])
        groups.sort(key=lambda g: min(q for _, q in g))
        for i, g in enumerate(groups):
            k = key if i == 0 else '%s-%d' % (key, i)
            pieces[k] = dict(t, key=k, parts=g)
    tiles = pieces
    out = {}
    for key, t in tiles.items():
        rs = [r for _, r in t['parts']]
        box = (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))
        if box[2] - box[0] < 32 or box[3] - box[1] < 32:
            continue
        t['box'] = box
        t['parts'].sort(key=lambda p: sources[p[0]].prio)            # drawn in this order: the surest last
        t['sig'] = hashlib.md5(('%d|%d|' % (VERSION, FPS) + '|'.join('%s@%s' % (sources[si].sig, r) for si, r in t['parts'])).encode()).hexdigest()[:10]
        out[key] = t
    return out


def entry(t, sources, n):
    r = res(t['z'])
    px0, py0, px1, py1 = t['box']
    xa, xb = px0 * r - HALF, px1 * r - HALF
    ya, yb = HALF - py0 * r, HALF - py1 * r
    ss = [sources[si] for si, _ in t['parts']]
    real = sorted(set().union(*[s.real for s in ss]))
    return {'src': t['key'] + '.mp4', 'scenes': [s.name for s in ss], 'first': real[0], 'last': real[-1], 'nreal': len(real),
            'w': px1 - px0, 'h': py1 - py0, 'v': t['sig'],
            'coords': [lonlat(xa, ya), lonlat(xb, ya), lonlat(xb, yb), lonlat(xa, yb)]}


def prefer(man):
    """Where both directions have a tile, which is shown by default: decided per patch of touching
    zoom-12 tiles (the direction with more ground x months), and carried down to the coarser levels so a
    zoom does not change the look. The other direction's tile gets alt = 1."""
    T = man['tiles']
    loc = lambda k: tuple(int(v) for v in k.split('-')[0].split('/')[1:])
    both = {}
    for k in T:
        d, l = k[0], loc(k)
        both.setdefault(l, {}).setdefault(d, []).append(k)          # a place can hold several pieces a direction
    both = {l: v for l, v in both.items() if len(v) == 2}
    wt = lambda ks: sum(T[k]['w'] * T[k]['h'] * T[k]['nreal'] for k in ks)
    pref = {}
    todo = {l for l in both if l[0] == Z0}
    while todo:
        seed = todo.pop(); comp = [seed]; q = [seed]
        while q:
            z, x, y = q.pop()
            for nb in ((z, x + 1, y), (z, x - 1, y), (z, x, y + 1), (z, x, y - 1)):
                if nb in todo:
                    todo.remove(nb); comp.append(nb); q.append(nb)
        a = sum(wt(both[l]['a']) for l in comp); d = sum(wt(both[l]['d']) for l in comp)
        for l in comp:
            pref[l] = 'a' if a > d else 'd'
    for l in sorted((l for l in both if l[0] < Z0), key=lambda l: -l[0]):
        z, x, y = l; f = 2 ** (Z0 - z)
        v = {'a': 0, 'd': 0}
        for (z2, x2, y2), p in pref.items():
            if z2 == Z0 and x2 // f == x and y2 // f == y:
                v[p] += wt(both[(z2, x2, y2)][p])
        if v['a'] == v['d']:
            v = {'a': wt(both[l]['a']), 'd': wt(both[l]['d'])}
        pref[l] = 'a' if v['a'] > v['d'] else 'd'
    for k in T:
        T[k].pop('alt', None)
    for l, v in both.items():
        for k in v['d' if pref[l] == 'a' else 'a']:
            T[k]['alt'] = 1
    return len(both)


def near_rows(rows, names, min_z):
    """The source rows that could share a tile with the named builds: those in the same coarsest tile, the
    same way round. Judged from the rows' bounds, padded 1 km (an export can be moved by its anchor)."""
    def cells(r):
        b = r.get('bounds_3857')
        if not b:
            w, s, e, n = r['bounds']
            my = lambda la: R * np.log(np.tan(np.pi / 4 + np.radians(la) / 2))
            b = (np.radians(w) * R, my(s), np.radians(e) * R, my(n))
        size = TS * res(min_z)
        xs = range(int((b[0] - 1000 + HALF) // size), int((b[2] + 1000 + HALF) // size) + 1)
        ys = range(int((HALF - b[3] - 1000) // size), int((HALF - b[1] + 1000) // size) + 1)
        return {(r['dir'][0], x, y) for x in xs for y in ys}
    rows = [r for r in rows if r.get('dir') and (r.get('bounds_3857') or r.get('bounds'))]
    want = set().union(*[cells(r) for r in rows if r.get('build') in names] or [set()])
    return [r for r in rows if cells(r) & want]


# ---------------------------------------------------------------- cutting
def cut_batch(job):
    """Encode one batch of tiles. job = (out dir, [tile], {source index: Source}, n frames)."""
    out, tiles, srcs, n, crf = job
    enc = {}
    for t in tiles:
        fp = os.path.join(out, t['key'] + '.mp4'); os.makedirs(os.path.dirname(fp), exist_ok=True)
        w, h = t['box'][2] - t['box'][0], t['box'][3] - t['box'][1]
        # every 5th frame a key frame: the player steps by seeking, and a seek decodes from the key frame before it
        enc[t['key']] = subprocess.Popen([FFMPEG, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                          '-s', '%dx%d' % (w, h), '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-threads', '1',
                                          '-pix_fmt', 'yuv420p', '-crf', str(crf), '-g', '5', '-bf', '0',
                                          '-movflags', '+faststart', '-f', 'mp4', fp + '.part'], stdin=subprocess.PIPE)
        t['canvas'] = np.zeros((h, w, 3), np.uint8); t['bytes'] = t['canvas'].tobytes()
    gens = {si: s.frames() for si, s in srcs.items()}
    nxt = {si: next(g, None) for si, g in gens.items()}
    held = {}                                   # (source index, level) -> the frame showing
    lv = {}
    for t in tiles:
        for si, _ in t['parts']:
            lv.setdefault(si, set()).add(t['z'])
    for i in range(n):
        new = set()
        for si in srcs:
            while nxt[si] is not None and nxt[si][0] <= i:
                s = srcs[si]
                for z in lv.get(si, ()):
                    held[(si, z)] = reduce_to(nxt[si][1], s.box, s.level_box(z), z)
                new.add(si); nxt[si] = next(gens[si], None)
        for t in tiles:
            if any(si in new for si, _ in t['parts']):
                c = t['canvas']
                for si, r in t['parts']:
                    f = held.get((si, t['z']))
                    if f is None:
                        continue
                    b = srcs[si].level_box(t['z'])
                    c[r[1] - t['box'][1]:r[3] - t['box'][1], r[0] - t['box'][0]:r[2] - t['box'][0]] = \
                        f[r[1] - b[1]:r[3] - b[1], r[0] - b[0]:r[2] - b[0]]
                t['bytes'] = c.tobytes()
            enc[t['key']].stdin.write(t['bytes'])
    size = 0
    for t in tiles:
        p = enc[t['key']]; p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError('ffmpeg failed on ' + t['key'])
        fp = os.path.join(out, t['key'] + '.mp4')
        os.replace(fp + '.part', fp); size += os.path.getsize(fp)
    return [t['key'] for t in tiles], size


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--sources', required=True, help='from `manage.py s1_videos tilesrc`')
    ap.add_argument('--only', nargs='*', help='sources (build name, or v<file stem>, or video id) to limit the run to')
    ap.add_argument('--near', nargs='*', help='add these builds to the set in --out: every source sharing a tile with them is drawn '
                    'too, only those tiles are cut, and the rest of the manifest is left alone (worker.py)')
    ap.add_argument('--changed', help='with --near: write {"src": [files cut], "removed": [keys]} here')
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--min-z', type=int, default=8)
    ap.add_argument('--crf', type=int, default=20)
    ap.add_argument('--jobs', type=int, default=4)
    ap.add_argument('--plan', action='store_true', help='say what would be cut, and stop')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rows = json.load(open(a.sources))
    # builds that are not glacier_videos rows (outside Alaska, or made from the page: worker.py) are listed
    # beside the database's list, so a full run keeps them
    ex = os.path.join(os.path.dirname(os.path.abspath(a.sources)), 'extra.json')
    if os.path.exists(ex) and os.path.abspath(a.sources) != ex:
        have = {r.get('build') for r in rows if r.get('build')}
        rows += [r for r in json.load(open(ex)) if r['build'] not in have]
    man0 = None
    if a.near:
        man0 = json.load(open(os.path.join(a.out, 'manifest.json')))
        rows = near_rows(rows, a.near, a.min_z)

    if a.only:
        rows = [r for r in rows if str(r['id']) in a.only or r.get('build') in a.only
                or 'v' + os.path.splitext(r['file'])[0] in a.only]
    sources = [Source(r) for r in rows]
    for s in sources:
        if not s.ok:
            print('  skipped (no file, bounds or months): %s %s' % (s.id, s.name))
    sources = [s for s in sources if s.ok]
    n = max(s.real[-1] for s in sources) + 1
    tiles = plan(sources, a.min_z)
    bases = set()
    if a.near:
        if n > man0['n']:
            raise SystemExit('a month past the set\'s clock (%s): build with --end %s, or recut everything' % (
                month_of(n - 1), month_of(man0['n'] - 1)))
        n = man0['n']
        base = lambda k: k.split('-')[0]                 # all the pieces of a tile go together: their numbers can shift
        named = {s.name for s in sources if s.build in a.near}
        if named != set(a.near):
            raise SystemExit('not among the sources, or no stack.npz: %s' % ', '.join(sorted(set(a.near) - named)))
        bases = {base(k) for k, t in tiles.items() if any(sources[si].name in named for si, _ in t['parts'])}
        tiles = {k: t for k, t in tiles.items() if base(k) in bases}
        lost = {s for k, t in man0['tiles'].items() if base(k) in bases for s in t['scenes']} - {s.name for s in sources}
        if lost:
            raise SystemExit('these scenes are in the tiles to be recut but not among the usable sources '
                             '(rerun tilesrc?): %s' % ', '.join(sorted(lost)))
    dp = os.path.join(a.out, 'done.json')
    done = json.load(open(dp)) if os.path.exists(dp) else {}
    todo = [t for k, t in tiles.items() if done.get(k) != '%s:%d' % (t['sig'], n) or not os.path.exists(os.path.join(a.out, k + '.mp4'))]
    print('%d sources (%d builds, %d exports; %d ascending, %d descending), %d frames (%s to %s)' % (
        len(sources), sum(1 for s in sources if s.build), sum(1 for s in sources if not s.build),
        sum(1 for s in sources if s.dir == 'a'), sum(1 for s in sources if s.dir == 'd'), n, EPOCH, month_of(n - 1)))
    print('%d tiles, %d to cut' % (len(tiles), len(todo)), flush=True)
    if a.plan:
        return
    from multiprocessing import Pool
    need = sorted({si for t in todo for si, _ in t['parts'] if sources[si].build})
    t0 = time.time()
    with Pool(min(3, a.jobs)) as pool:
        for _ in pool.imap_unordered(_cache, [sources[si] for si in need]):
            pass
    if need:
        print('rendered %d builds in %.0f s' % (len(need), time.time() - t0), flush=True)
    # neighbours together, so a batch draws on few sources
    todo.sort(key=lambda t: (t['d'], t['z'], t['tx'] >> 3, t['ty'] >> 3, t['tx'], t['ty']))
    jobs = []
    for i in range(0, len(todo), BATCH):
        ts = todo[i:i + BATCH]
        jobs.append((a.out, ts, {si: sources[si] for t in ts for si, _ in t['parts']}, n, a.crf))
    total = 0; cut = 0
    with Pool(a.jobs) as pool:
        for keys, size in pool.imap_unordered(cut_batch, jobs):
            for k in keys:
                done[k] = '%s:%d' % (tiles[k]['sig'], n)
            total += size; cut += len(keys)
            json.dump(done, open(dp + '.part', 'w')); os.replace(dp + '.part', dp)
            print('  %d / %d tiles, %.0f MB, %.0f s' % (cut, len(todo), total / 1e6, time.time() - t0), flush=True)
    # the manifest describes every tile the sources given make; with --only it is merged into the one there
    mp = os.path.join(a.out, 'manifest.json')
    man = json.load(open(mp)) if (a.only or a.near) and os.path.exists(mp) else {'tiles': {}, 'scenes': {}}
    old = [k for k in man['tiles'] if k.split('-')[0] in bases]
    for k in old:
        del man['tiles'][k]
    man.update({'epoch': EPOCH, 'fps': FPS, 'tile': TS, 'z0': Z0, 'version': VERSION, 'built': time.strftime('%Y-%m-%dT%H:%M:%S')})
    man['n'] = max(n, man.get('n', 0))
    for s in sources:
        man['scenes'][s.name] = {'dir': s.dir, 'id': s.id, 'kind': 'build' if s.build else 'export', 'grade': s.grade, 'months': s.real,
                                 'fix': getattr(s, 'fix', 'exact' if s.build else 'placed')}
    for k, t in tiles.items():
        man['tiles'][k] = entry(t, sources, n)
    nb = prefer(man)
    json.dump(man, open(mp + '.part', 'w')); os.replace(mp + '.part', mp)
    if a.near and a.changed:
        json.dump({'src': [man['tiles'][k]['src'] for k in tiles], 'removed': [k for k in old if k not in tiles]}, open(a.changed, 'w'))
    print('manifest: %d tiles (%d places seen both ways), %d frames' % (len(man['tiles']), nb, man['n']))


def _cache(s):
    s.make_cache()


if __name__ == '__main__':
    main()
