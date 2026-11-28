"""tile_audit.py SOURCES.json [id ...]: how far each Earth Engine export sits from a build of ours that
covers the same ground in the same look direction (the builds' georeference is exact). Median image of
each, edges, normalised cross-correlation over +-60 zoom-12 px. Prints the shift that would move the
export onto the build."""
import json, sys, os, numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tiles as tl


def med(s, box, step=8):
    fr = [f for _, f in s.frames()][::step]
    c = [f[box[1] - s.box[1]:box[3] - s.box[1], box[0] - s.box[0]:box[2] - s.box[0]].astype(np.float32).mean(-1) for f in fr]
    return np.median(c, 0)


def edge(a):
    return cv2.GaussianBlur(a, (0, 0), 1.5) - cv2.GaussianBlur(a, (0, 0), 10)


def main():
    rows = json.load(open(sys.argv[1]))
    only = set(sys.argv[2:])
    S = [tl.Source(r) for r in rows]
    S = [s for s in S if s.ok]
    builds = [s for s in S if s.build]
    for b in builds:
        b.make_cache()
    out = {}
    for g in S:
        if g.build or (only and str(g.id) not in only):
            continue
        best = None
        for b in builds:
            if b.dir != g.dir:
                continue
            box = (max(g.box[0], b.box[0]), max(g.box[1], b.box[1]), min(g.box[2], b.box[2]), min(g.box[3], b.box[3]))
            if box[2] - box[0] < 300 or box[3] - box[1] < 300:
                continue
            a = (box[2] - box[0]) * (box[3] - box[1])
            if best is None or a > best[0]:
                best = (a, b, box)
        if best is None:
            continue
        _, b, box = best
        R = 60
        A = edge(med(g, box)); B = edge(med(b, box))
        res = cv2.matchTemplate(B, A[R:-R, R:-R], cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        dx, dy = loc[0] - R, loc[1] - R
        out[g.id] = {'build': b.name, 'dx': dx, 'dy': dy, 'ncc': round(float(mx), 3), 'at0': round(float(res[R, R]), 3)}
        print('%4d %-22s vs %-18s shift %+4d %+4d px (%4.0f m)  ncc %.2f (%.2f unshifted)  %s' % (
            g.id, g.caption[:22], b.name, dx, dy, np.hypot(dx, dy) * 9.2, mx, res[R, R], g.grade), flush=True)
    json.dump(out, open(os.path.join(tl.CACHE, 'audit.json'), 'w'))


if __name__ == '__main__':
    main()
