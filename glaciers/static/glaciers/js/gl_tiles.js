// Tiled timelapse engine (2026-11-27, docs/GLACIERS.md "Tiled timelapse").
// Video tiles on the web map's own grid (tools/glaciers/s1_build/tiles.py):
// every tile holds one frame per calendar month from the manifest's epoch,
// so one frame number means the same month everywhere.
//
// How the tiles are kept in step: nothing ever plays. One clock holds the
// frame number; a step sets every tile's video to that frame by seeking, and
// no tile's frame is copied to the map until every tile of the level has
// landed. A slow tile slows the animation; it never shows a different month
// from its neighbours.
//
// Zooming: the level whose pixels are nearest the screen's is shown. The
// level being left stays underneath until every tile of the new level has
// its frame, so a zoom never flashes to the basemap.
//
// Two layers, one per look direction (2026-11-28): a tile's key is
// 'a/12/x/y' (ascending) or 'd/12/x/y'. Every tile in view is on the map,
// one direction per place. Where a place is seen both ways the manifest marks
// one tile `alt`: it is not loaded at all, and setAlt(true) swaps which of the
// two is (Hig, 2026-11-29: switch, not overlay; no video playing unseen under
// the visible one. Until that day the alt tile lay underneath, which hid the
// seam where a scene is only partly seen both ways; now the seam shows).
// hasAlt() says whether the view has such a place (the page shows its toggle
// only then).
//
// Used by /glaciers/timelapse/ (gl_timelapse.js) and by the placed videos of
// /glaciers/ (gl_videos.js). One engine per map:
//   var tl = GLTiles.create(map, { base: '/glaciers/timelapse/', before: fn -> layer id, id: 'tl-' });
//   (base '/glaciers/timelapse/nisar/', id 'tn-': the NISAR tile set, its own clock)
//   tl.ready.then(...)   manifest loaded (resolves false where there is none)
//   tl.attach() / tl.detach()      on the map or off it
//   tl.play(bool), tl.go(frame), tl.step(±1), tl.frameOf('2024-03')
//   tl.setSkip(bool): play and step pass over months no scene on screen has
//   tl.dates(frame): the acquisition dates on screen, where the manifest has them
//   tl.on.frame = function (frame, label, held) {}; tl.on.state = function () {}
//   (held: no scene on screen has that month; the month before is showing)
window.GLTiles = (function () {
    'use strict';
    var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    function create(map, opts) {
        // map layer and source ids are P + tile key: a second engine on the same
        // map (NISAR beside Sentinel-1, whose keys look alike) passes its own id
        var P = opts.id || 'tl-';
        var M = null, byLevel = {}, levels = [], scenes = {}, both = {}, tbase = '';
        var T = {};             // key -> {key, z, m, video, landed, asked, painted}
        var S = { frame: -1, first: 0, last: 0, playing: false, level: null, opacity: 1, visible: true, rate: 10, due: 0,
                  attached: false, edges: false, alt: false, skip: false };
        var api = { on: { frame: null, state: null }, S: S, T: T, P: P };

        function label(i) {
            var y0 = +M.epoch.slice(0, 4), m0 = +M.epoch.slice(5, 7) - 1 + i;
            return MON[m0 % 12] + ' ' + (y0 + Math.floor(m0 / 12));
        }
        function frameOf(month) {
            return (+month.slice(0, 4) - +M.epoch.slice(0, 4)) * 12 + (+month.slice(5, 7)) - (+M.epoch.slice(5, 7));
        }
        // No scene on screen has an image for this month: the tiles are
        // holding the month before (the satellite did not pass, or the
        // provider has no scene).
        function held(f) {
            var ms = mates(S.level);
            if (!ms.length || !M.scenes) return false;
            return ms.every(function (x) {
                return x.m.scenes.every(function (n) { var a = M.scenes[n]; return a && a.months.indexOf(f) < 0; });
            });
        }
        // The acquisition dates behind frame f, from the scenes on screen that
        // carry them (manifest scenes[n].dates, frame -> 'YYYY-MM-DD': NISAR,
        // one pass a month). A month a scene lacks gives the date of the image
        // it is holding. [] where no scene in view says.
        function dates(f) {
            var ms = mates(S.level), seen = {}, out = [];
            if (!ms.length || !M.scenes) return out;
            ms.forEach(function (x) {
                x.m.scenes.forEach(function (n) {
                    var sc = M.scenes[n];
                    if (!sc || !sc.dates || seen[n]) return;
                    seen[n] = 1;
                    for (var g = f; g >= 0; g--) if (sc.dates[g]) { if (out.indexOf(sc.dates[g]) < 0) out.push(sc.dates[g]); break; }
                });
            });
            return out.sort();
        }
        function ym(f) { return (+M.epoch.slice(0, 4)) * 12 + (+M.epoch.slice(5, 7)) + f; }
        function bbox(m) { var c = m.coords; return [c[0][0], c[2][1], c[2][0], c[0][1]]; }
        function wantLevel() {
            // MapLibre's zoom counts 512 px tiles, as the manifest's levels do
            var z = Math.round(map.getZoom() + 0.25), best = levels[0];
            levels.forEach(function (l) { if (Math.abs(l - z) < Math.abs(best - z)) best = l; });
            return best;
        }
        // every tile of the level that reaches the view, both directions
        function reach(z) {
            var b = map.getBounds(), w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
            return (byLevel[z] || []).filter(function (t) {
                var q = bbox(t.m); return q[0] < e && q[2] > w && q[1] < n && q[3] > s;
            });
        }
        // the tiles to load: not the direction switched off where a place is seen both ways
        function inView(z) { return reach(z).filter(function (t) { return !under(t); }); }
        // where a place is seen both ways: is this the tile switched off
        function under(t) { return !!both[t.loc] && (!!t.m.alt !== S.alt); }
        function mates(z) { return Object.keys(T).map(function (k) { return T[k]; }).filter(function (x) { return x.z === z; }); }
        function above(z, t) {
            // finer levels sit above coarser ones; within a level, the direction not chosen lies beneath the other
            if (t && under(t)) {
                var tops = Object.keys(T).filter(function (k) { return T[k].z === z && !T[k].under && map.getLayer(P + k); });
                if (tops.length) return P + tops[0];
            }
            var ids = Object.keys(T).filter(function (k) { return T[k].z > z && map.getLayer(P + k); });
            if (ids.length) return P + ids[0];
            if (map.getLayer(P + 'edges')) return P + 'edges';
            return opts.before ? opts.before() : undefined;
        }
        function add(t) {
            var k = t.key;
            if (T[k]) return;
            var e = T[k] = { key: k, z: t.z, m: t.m, dir: t.dir, under: under(t), video: null, landed: -1, asked: -1, painted: -1 };
            map.addSource(P + k, { type: 'video', urls: [tbase + t.m.src + (t.m.v ? '?v=' + t.m.v : '')], coordinates: t.m.coords });
            map.addLayer({ id: P + k, type: 'raster', source: P + k,
                           layout: { visibility: S.visible ? 'visible' : 'none' },
                           paint: { 'raster-opacity': S.opacity, 'raster-fade-duration': 0 } }, above(t.z, t));
            (function hook(tries) {
                if (T[k] !== e) return;
                var src = map.getSource(P + k), v = src && src.getVideo && src.getVideo();
                if (!v) { if (tries < 300) setTimeout(function () { hook(tries + 1); }, 50); return; }
                e.video = v; v.loop = false; v.muted = true; v.pause();
                v.addEventListener('play', function () { v.pause(); });      // the source starts it on load
                v.addEventListener('seeked', function () { if (T[k] === e) landed(e); });
                seek(e);
            })(0);
        }
        function drop(k) {
            if (map.getLayer(P + k)) map.removeLayer(P + k);
            if (map.getSource(P + k)) map.removeSource(P + k);
            delete T[k];
        }
        function seek(e) {
            if (!e.video || e.asked === S.frame) return;
            e.asked = S.frame;
            // mid-frame, so a rounding error cannot land on the neighbour
            e.video.currentTime = (S.frame + 0.5) / M.fps;
        }
        function paint(e) {
            // VideoSource.prepare copies a frame to the texture only while
            // the video plays (gl_videos.js found this): copy it ourselves
            var src = map.getSource(P + e.key);
            try {
                if (src && src.texture) {
                    var gl = map.painter.context.gl;
                    src.texture.bind(gl.LINEAR, gl.CLAMP_TO_EDGE);
                    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, e.video);
                }
            } catch (err) { /* internals changed */ }
            e.painted = e.landed;
        }
        function landed(e) {
            e.landed = Math.floor(e.video.currentTime * M.fps + 1e-3);
            if (e.landed !== S.frame) return seek(e);        // the clock moved while this one was seeking
            // A level's tiles change month together. (A tile that is new to
            // the map is painted at once, there being nothing to tear.)
            var ms = mates(e.z);
            if (e.painted === -1) paint(e);
            if (ms.every(function (x) { return x.landed === S.frame; })) {
                ms.forEach(function (x) { if (x.painted !== x.landed) paint(x); });
            }
            map.triggerRepaint();
            settle();
        }
        function settle() {
            if (S.level != null) {
                var ms = mates(S.level);
                if (ms.length && ms.every(function (x) { return x.landed === S.frame; })) {
                    Object.keys(T).forEach(function (k) { if (T[k].z !== S.level) drop(k); });
                }
            }
            if (api.on.state) api.on.state();
        }
        function range() {
            var ts = mates(S.level).map(function (x) { return x.m; });
            if (!ts.length) ts = Object.keys(M.tiles).map(function (k) { return M.tiles[k]; });
            S.first = Math.min.apply(null, ts.map(function (t) { return t.first; }));
            S.last = Math.max.apply(null, ts.map(function (t) { return t.last; }));
            if (S.frame < S.first || S.frame > S.last) go(S.frame < 0 ? S.last : Math.max(S.first, Math.min(S.last, S.frame)));
        }
        // Which tiles should exist for this view.
        function sync() {
            if (!M || !S.attached) return;
            var z = wantLevel(), want = {};
            S.level = z;
            inView(z).forEach(function (t) { want[t.key] = 1; add(t); });
            Object.keys(T).forEach(function (k) { if (T[k].z === z && !want[k]) drop(k); });
            range();
            settle();
            edges();
        }
        function go(f) {
            S.frame = Math.max(S.first, Math.min(S.last, f));
            Object.keys(T).forEach(function (k) { seek(T[k]); });
            if (api.on.frame) api.on.frame(S.frame, label(S.frame), held(S.frame));
        }
        function edges() {
            if (!S.edges && !map.getSource(P + 'edges')) return;
            var fc = { type: 'FeatureCollection', features: !S.edges ? [] : Object.keys(T).map(function (k) {
                var c = T[k].m.coords;
                return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: c.concat([c[0]]) } };
            }) };
            if (map.getSource(P + 'edges')) map.getSource(P + 'edges').setData(fc);
            else {
                map.addSource(P + 'edges', { type: 'geojson', data: fc });
                map.addLayer({ id: P + 'edges', type: 'line', source: P + 'edges', paint: { 'line-color': '#00e5ff', 'line-width': 1 } });
            }
        }
        // the frame d (+1 or -1) on from f, wrapping; with skip on, past the
        // months no scene on screen has (Hig, 2026-11-29: "skip missing scenes")
        function next(f, d) {
            var n = S.last - S.first + 1, g = f;
            for (var i = 0; i < n; i++) {
                g = S.first + (((g - S.first + d) % n) + n) % n;
                if (!S.skip || !held(g)) return g;
            }
            return S.first + (((f - S.first + d) % n) + n) % n;      // every month held: plain step
        }
        function tick(now) {
            if (!S.attached) return;
            requestAnimationFrame(tick);
            if (!S.playing || !M || now < S.due) return;
            // every tile of the level on screen must hold the current frame first
            if (!mates(S.level).every(function (x) { return x.landed === S.frame; })) return;
            S.due = now + 1000 / S.rate;
            go(next(S.frame, 1));
        }

        function load() { return fetch(opts.base + 'manifest.json').then(function (r) { return r.ok ? r.json() : null; }).then(function (m) {
            if (!m || !m.tiles) return false;
            M = api.M = m;
            byLevel = {}; scenes = {}; both = {};
            tbase = m.tile_base || (opts.base + 't/');
            var seen = {};
            Object.keys(m.tiles).forEach(function (k) {
                // 'd/12/x/y', or 'd/12/x/y-1' for a second piece of the same tile
                var q = k.split('-')[0].split('/'), z = +q[1], loc = q.slice(1).join('/');
                (byLevel[z] = byLevel[z] || []).push({ key: k, z: z, dir: q[0], loc: loc, m: m.tiles[k] });
                m.tiles[k].scenes.forEach(function (n) { scenes[n] = 1; });
                if (seen[loc] && seen[loc] !== q[0]) both[loc] = 1;
                seen[loc] = q[0];
            });
            levels = Object.keys(byLevel).map(Number).sort(function (a, b) { return a - b; });
            return true;
        }).catch(function () { return false; }); }
        api.ready = load();
        // the manifest again, after a build added tiles; what is playing goes on from its month
        api.reload = function () {
            return load().then(function (ok) {
                if (ok && S.attached) {
                    var f = S.frame, p = S.playing;
                    api.detach(); api.attach(); go(f); api.play(p);
                }
                return ok;
            });
        };
        api.has = function (scene) { return !!scenes[scene]; };
        api.attach = function () {
            if (!M || S.attached) return;
            S.attached = true;
            map.on('moveend', sync);
            sync();
            requestAnimationFrame(tick);
        };
        api.detach = function () {
            S.attached = false; S.playing = false;
            map.off('moveend', sync);
            Object.keys(T).forEach(drop);
            if (map.getLayer(P + 'edges')) map.removeLayer(P + 'edges');
            if (map.getSource(P + 'edges')) map.removeSource(P + 'edges');
        };
        api.attached = function () { return S.attached; };
        // is any tile in the map's view (whether attached or not)
        api.covers = function () { return !!M && inView(levels[levels.length - 1]).length > 0; };
        // is any place in view seen both ways; which directions are on screen ('a', 'd')
        api.hasAlt = function () { return !!M && S.level != null && reach(S.level).some(function (t) { return both[t.loc]; }); };
        api.alt = function () { return S.alt; };
        api.setAlt = function (on) {
            S.alt = !!on;
            // swap the tiles of both-way places for the other direction's
            Object.keys(T).forEach(function (k) { if (both[k.split('-')[0].split('/').slice(1).join('/')]) drop(k); });
            sync();
        };
        api.dirs = function () {
            var d = {};
            if (M && S.level != null) inView(S.level).forEach(function (t) { if (!under(t)) d[t.dir] = 1; });
            return Object.keys(d).sort();
        };
        api.play = function (on) { S.playing = !!on; if (api.on.state) api.on.state(); };
        api.playing = function () { return S.playing; };
        api.go = function (f) { if (M) go(f); };
        api.step = function (d) {                    // wraps both ways
            if (!M) return;
            S.playing = false;
            go(next(S.frame, d));
            if (api.on.state) api.on.state();
        };
        api.frame = function () { return S.frame; };
        api.first = function () { return S.first; };
        api.last = function () { return S.last; };
        api.label = function (i) { return M ? label(i == null ? S.frame : i) : ''; };
        api.held = function (f) { return M ? held(f == null ? S.frame : f) : false; };
        api.dates = function (f) { return M ? dates(f == null ? S.frame : f) : []; };
        api.ym = function (f) { return M ? ym(f == null ? S.frame : f) : null; };      // year * 12 + month, as the obs tiles' ym0 / ym1
        api.frameOf = function (month) { return M ? frameOf(month) : -1; };
        api.setRate = function (r) { S.rate = r; };
        api.setSkip = function (on) { S.skip = !!on; };
        api.skip = function () { return S.skip; };
        api.setOpacity = function (o) {
            S.opacity = o;
            Object.keys(T).forEach(function (k) { if (map.getLayer(P + k)) map.setPaintProperty(P + k, 'raster-opacity', o); });
        };
        api.setVisible = function (v) {
            S.visible = v;
            Object.keys(T).forEach(function (k) { if (map.getLayer(P + k)) map.setLayoutProperty(P + k, 'visibility', v ? 'visible' : 'none'); });
        };
        api.setEdges = function (on) { S.edges = on; edges(); };
        api.status = function () {
            var ks = Object.keys(T);
            return { level: S.level, tiles: ks.length, landed: ks.filter(function (k) { return T[k].landed === S.frame; }).length };
        };
        return api;
    }
    return { create: create };
})();
