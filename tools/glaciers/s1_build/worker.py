#!/opt/anaconda3/bin/python
"""Builds the timelapses asked for on /glaciers/ ("Create timelapse").

    caffeinate -i -s /opt/anaconda3/bin/python tools/glaciers/s1_build/worker.py [--once]

Runs on the workstation, beside the dev server: the queue is the directory
glaciers/timelapse_jobs.py writes to (its docstring has the contract). One job
at a time, oldest first:

  1. passes: every relative orbit over the frame is scored (build.choose). For
     each look direction the one with the most months in years when it covers
     70 % of the frame; where that gives under MIN_MONTHS, 50 % will do. A
     direction with too few either way is left out.
  2. build.py for each, ending at the last month of the tile set's clock (a
     later month would mean recutting every tile).
  3. the builds go into s1_tiles_src/extra.json, tiles.py --near cuts the
     tiles they touch (neighbours included), and those are copied to the dev
     site's data/glaciers/s1_tiles/, manifest last. Not to R2.

Everything fetched is kept in /Volumes/Nunatak/glacier_s1_build/NAME_asc|desc,
so a job that was interrupted picks up where it was. A job found 'running' at
start-up was interrupted: it is put back in the queue.
"""
import argparse, fcntl, json, os, re, shutil, signal, subprocess, sys, threading, time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build as B
import tiles as T

DATA = '/Users/Hig/Claude_projects/landslidescience/data/glaciers'
JOBS = DATA + '/s1_jobs'
SRCS = DATA + '/s1_tiles_src'
DEV = DATA + '/s1_tiles'
TILES = '/Volumes/Nunatak/glacier_s1_tiles/out_anchor'
MIN_MONTHS = 12
MAX_KM2 = 400                   # as timelapse_jobs.LIMITS: a hand-edited job file is held to it too
FREE_WORK, FREE_BOOT = 25, 8    # GB that must be free on Nunatak and on the boot disk
_ID = re.compile(r'^\d{14}_[0-9a-f]{4}$')


class Stop(Exception):
    """The job ends here, with this message for the page."""


class Cancelled(Exception):
    pass


def save(path, obj):
    with open(path + '.part', 'w') as f:
        json.dump(obj, f, indent=1)
    os.replace(path + '.part', path)


class Job:
    def __init__(self, path):
        self.path = path
        self.d = json.load(open(path))

    def set(self, **k):
        self.d.update(k)
        save(self.path, self.d)

    def cancelled(self):
        return os.path.exists(self.path[:-5] + '.cancel')

    def check(self):
        if self.cancelled():
            raise Cancelled


def run(job, cmd, log, on_line=None, can_cancel=True):
    """A tool, its output to `log` and line by line to on_line; killed with its children on a cancel."""
    with open(log, 'a') as lf:
        lf.write('$ %s\n' % ' '.join(cmd)); lf.flush()
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        stopped = threading.Event()

        def watch():
            while p.poll() is None:
                if can_cancel and job.cancelled():
                    stopped.set()
                    os.killpg(p.pid, signal.SIGTERM)
                    return
                time.sleep(2)
        threading.Thread(target=watch, daemon=True).start()
        tail = []
        try:
            for line in p.stdout:
                lf.write(line); lf.flush()
                tail = (tail + [line.strip()])[-4:]
                if on_line:
                    on_line(line)
            code = p.wait()
        except BaseException:           # Ctrl-C on the worker takes the tool with it
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            raise
    if stopped.is_set():
        raise Cancelled
    if code:
        raise Stop('%s failed: %s' % (os.path.basename(cmd[2]), ' / '.join(t for t in tail if t)[-300:]))


def passes(job, end):
    """[(orbit 'asc'|'desc', relative orbit, least cover, scenes, months)], best first."""
    f = job.d['frame']
    G, w, h = B.grid(f['lat'], f['lon'], f['w_km'], f['h_km'])
    x0, y1 = G.c, G.f
    x1, y0 = x0 + w * G.a, y1 + h * G.e
    lo0, la0 = B.unmerc(x0, y0); lo1, la1 = B.unmerc(x1, y1)
    y, m = map(int, end.split('-'))
    last = '%04d-%02d-01' % ((y + 1, 1) if m == 12 else (y, m + 1))
    items = [i for i in B.search([lo0, la0, lo1, la1], T.EPOCH + '-01', last)
             if 'vv' in i['assets'] and 'vh' in i['assets'] and i['properties']['datetime'][:7] <= end]
    if not items:
        raise Stop('The archive has no Sentinel-1 images here (it leaves out open sea).')
    _, table = B.choose(items, (x0, y0, x1, y1), B.Signer(), 0.7, 'auto', None, 8)
    out = []
    for orbit, state in (('desc', 'descending'), ('asc', 'ascending')):
        for least in (0.7, 0.5):
            best = None
            for r in table:
                if r['orbit'] != state:
                    continue
                ok = {y for y, c in r['cover_by_year'].items() if c is not None and c >= least}
                mos = {i['properties']['datetime'][:7] for i in items if i['properties'].get('sat:orbit_state') == state
                       and str(i['properties'].get('sat:relative_orbit')) == r['rel'] and i['properties']['datetime'][:4] in ok}
                if not best or len(mos) > best[4]:
                    best = (orbit, r['rel'], least, r['scenes'], len(mos))
            if best and best[4] >= MIN_MONTHS:
                out.append(best)
                break
    out.sort(key=lambda p: (-p[2], -p[4]))
    if not out:
        raise Stop('No satellite track covers enough of this view for %d months or more. A smaller view may do better.' % MIN_MONTHS)
    return out if job.d.get('both', True) else out[:1]


def register(job, builds):
    """The builds into extra.json, which tiles.py reads with the database's list."""
    p = SRCS + '/extra.json'
    rows = json.load(open(p)) if os.path.exists(p) else []
    rows = [r for r in rows if r['build'] not in builds]
    for b in builds:
        m = json.load(open('%s/%s/meta.json' % (B.OUT, b)))
        rows.append({'id': 0, 'file': m['video'], 'caption': '%s · Sentinel-1 %s, monthly' % (job.d['label'] or job.d['name'], m['orbit']),
                     'dir': m['orbit'], 'build': b, 'grade': 'good', 'months': [], 'bounds': m['bounds'],
                     'bounds_3857': m['bounds_3857'], 'job': job.d['id']})
    save(p, rows)


def install(changed):
    """The recut tiles to the dev site, manifest last."""
    new = json.load(open(TILES + '/manifest.json'))
    dev = json.load(open(DEV + '/manifest.json'))
    lost = set(dev['scenes']) - set(new['scenes'])
    if lost:
        raise Stop('The dev site has scenes the tile set lacks (%s): not installing over it.' % ', '.join(sorted(lost))[:200])
    for s in changed['src']:
        d = os.path.join(DEV, s)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(os.path.join(TILES, s), d + '.part'); os.replace(d + '.part', d)
    shutil.copy2(TILES + '/manifest.json', DEV + '/manifest.json.part')
    os.replace(DEV + '/manifest.json.part', DEV + '/manifest.json')


def work(job):
    d = job.d; f = d['frame']
    if not re.fullmatch(r'[a-z0-9_]{1,40}', d['name']) or f['w_km'] * f['h_km'] > MAX_KM2 * 1.01:
        raise Stop('The job file is not one the page would write.')
    if not os.path.isdir(B.OUT) or not os.path.exists(TILES + '/manifest.json'):
        raise Stop('The work disk (Nunatak) is not attached.')
    for path, need in ((B.OUT, FREE_WORK), (DATA, FREE_BOOT)):
        free = shutil.disk_usage(path).free / 1e9
        if free < need:
            raise Stop('Only %.0f GB free on the disk holding %s; %d GB are needed.' % (free, path, need))
    log = '%s/logs/job_%s.log' % (B.OUT, d['id'])
    end = T.month_of(json.load(open(TILES + '/manifest.json'))['n'] - 1)
    job.set(stage='Looking for satellite passes', progress=0.01)
    ps = passes(job, end)
    job.set(passes=[dict(zip(('orbit', 'rel', 'least', 'scenes', 'months'), p)) for p in ps])
    job.check()
    total = sum(p[3] for p in ps); before = 0; builds = []
    word = {'asc': 'ascending', 'desc': 'descending'}
    for orbit, rel, least, scenes, _ in ps:
        name = '%s_%s' % (d['name'], orbit)

        def line(s, before=before, scenes=scenes, orbit=orbit):
            m = re.match(r'\s*(\d+)/(\d+) scenes', s)
            if m:
                job.set(stage='Reading %s images, %s of %s' % (word[orbit], m[1], m[2]),
                        progress=round(0.03 + 0.92 * (before + 0.85 * int(m[1])) / total, 3))
            elif re.match(r'\d+ months \(', s):
                job.set(stage='Drawing %s frames' % word[orbit], progress=round(0.03 + 0.92 * (before + 0.88 * scenes) / total, 3))
        job.set(stage='Reading %s images' % word[orbit])
        run(job, [sys.executable, '-u', HERE + '/build.py', name, str(f['lat']), str(f['lon']), '--w-km', str(f['w_km']),
                  '--h-km', str(f['h_km']), '--orbit', orbit, '--rel', rel, '--min-valid', str(least), '--end', end], log, line)
        before += scenes; builds.append(name)
    job.check()
    job.set(stage='Cutting map tiles', progress=0.96)
    register(job, builds)
    ch = '%s/logs/job_%s_changed.json' % (B.OUT, d['id'])
    # not to be stopped half way: a minute or so
    run(job, [sys.executable, '-u', HERE + '/tiles.py', '--sources', SRCS + '/sources.json', '--near', *builds,
              '--out', TILES, '--jobs', '2', '--changed', ch], log, can_cancel=False)
    install(json.load(open(ch)))
    job.set(builds=builds)


def pending():
    out = []
    for n in sorted(os.listdir(JOBS)):
        if n.endswith('.json') and _ID.match(n[:-5]):
            try:
                out.append(Job(os.path.join(JOBS, n)))
            except ValueError:
                print('unreadable:', n, flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--once', action='store_true', help='do what is queued, then stop')
    a = ap.parse_args()
    os.makedirs(JOBS, exist_ok=True)
    lock = open(JOBS + '/worker.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('a worker is already running')

    def beat():
        while True:
            save(JOBS + '/worker.json', {'t': time.time(), 'pid': os.getpid()})
            time.sleep(15)
    threading.Thread(target=beat, daemon=True).start()
    for j in pending():
        if j.d['state'] == 'running':
            j.set(state='queued', stage='Interrupted: waiting to go on')
    print('watching', JOBS, flush=True)
    try:
        while True:
            q = [j for j in pending() if j.d['state'] == 'queued']
            if not q:
                if a.once:
                    return
                time.sleep(3)
                continue
            job = q[0]
            print(datetime.now().strftime('%F %T'), job.d['id'], job.d['name'], '%.0f km2' % job.d['frame']['km2'], flush=True)
            try:
                job.check()
                job.set(state='running', started=time.time())
                work(job)
                job.set(state='done', stage='Ready', progress=1, ended=time.time())
            except Cancelled:
                job.set(state='cancelled', stage='Cancelled', ended=time.time())
            except (Stop, Exception) as e:
                if not isinstance(e, Stop):
                    import traceback
                    traceback.print_exc()
                job.set(state='failed', stage='Failed', error=str(e)[:400] or type(e).__name__, ended=time.time())
            print('  ', job.d['state'], job.d.get('error', ''), flush=True)
    except KeyboardInterrupt:
        print('stopped')
    finally:
        try:
            os.remove(JOBS + '/worker.json')
        except OSError:
            pass


if __name__ == '__main__':
    main()
