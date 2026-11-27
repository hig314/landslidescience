// Tiled timelapse player — ROUGH-OUT (2026-11-27, docs/GLACIERS.md "Tiled
// timelapse"). Video tiles on the web map's own grid (tools/glaciers/
// s1_build/tiles.py): every tile holds one frame per calendar month from the
// manifest's epoch, so one frame number means the same month everywhere.
//
// How the tiles are kept in step: nothing ever plays. One clock holds the
// frame number; a step sets every tile's video to that frame by seeking, and
// the clock does not move on until every tile has landed. A slow tile slows
// the animation; it never shows a different month from its neighbours.
//
// Zooming: the level whose pixels are nearest the screen's is shown. The
// level being left stays underneath until every tile of the new level has
// its frame, so a zoom never flashes to the basemap.
(function () {
    'use strict';
    var CFG = window.TL_CONFIG;
    var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    function $(id) { return document.getElementById(id); }

    var basemaps = window.LSBasemaps.DEFAULTS.slice();
    function findBasemap(id) { return basemaps.filter(function (b) { return b.id === id; })[0] || null; }
    if (window.LSBasemaps.registerProtocols) window.LSBasemaps.registerProtocols();
    var baseId = 'esri-img';
    var map = new maplibregl.Map({
        container: 'tl-map', style: window.LSBasemaps.styleFor(findBasemap(baseId)),
        center: [-146.99, 61.17], zoom: 11.5, hash: true,
        transformRequest: window.LSBasemaps.transformRequest, attributionControl: { compact: true }
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');
    window.__tlMap = map;

    var M = null;               // manifest
    var byLevel = {};           // z -> [tile]
    var levels = [];
    var T = {};                 // key -> {key, z, m, video, landed (frame number on the texture), asked}
    var S = { frame: 0, first: 0, last: 0, playing: false, level: null, opacity: 1, edges: false, rate: 10, due: 0 };

    function monthOf(i) {
        var y0 = +M.epoch.slice(0, 4), m0 = +M.epoch.slice(5, 7) - 1 + i;
        return MON[m0 % 12] + ' ' + (y0 + Math.floor(m0 / 12));
    }
    function bbox(t) {
        var c = t.coords; return [c[0][0], c[2][1], c[2][0], c[0][1]];
    }
    function wantLevel() {
        // MapLibre's zoom counts 512 px tiles, as the manifest's levels do
        var z = Math.round(map.getZoom() + 0.25), best = levels[0];
        levels.forEach(function (l) { if (Math.abs(l - z) < Math.abs(best - z)) best = l; });
        return best;
    }
    function inView(z) {
        var b = map.getBounds(), w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
        return (byLevel[z] || []).filter(function (t) {
            var q = bbox(t.m); return q[0] < e && q[2] > w && q[1] < n && q[3] > s;
        });
    }
    function firstVector() {
        var ls = map.getStyle().layers;
        for (var i = 0; i < ls.length; i++) if (ls[i].type !== 'raster' && ls[i].type !== 'background') return ls[i].id;
        return undefined;
    }
    function above(z) {
        // finer levels sit above coarser ones
        var ids = Object.keys(T).filter(function (k) { return T[k].z > z && map.getLayer('tl-' + k); });
        return ids.length ? 'tl-' + ids[0] : (map.getLayer('tl-edges') ? 'tl-edges' : firstVector());
    }
    function add(t) {
        var k = t.key;
        if (T[k]) return;
        var e = T[k] = { key: k, z: t.z, m: t.m, video: null, landed: -1, asked: -1, painted: -1 };
        map.addSource('tl-' + k, { type: 'video', urls: [CFG.base + 't/' + k + '.mp4'], coordinates: t.m.coords });
        map.addLayer({ id: 'tl-' + k, type: 'raster', source: 'tl-' + k,
                       paint: { 'raster-opacity': S.opacity, 'raster-fade-duration': 0 } }, above(t.z));
        (function hook(tries) {
            if (T[k] !== e) return;
            var src = map.getSource('tl-' + k), v = src && src.getVideo && src.getVideo();
            if (!v) { if (tries < 300) setTimeout(function () { hook(tries + 1); }, 50); return; }
            e.video = v; v.loop = false; v.muted = true; v.pause();
            v.addEventListener('play', function () { v.pause(); });      // the source starts it on load
            v.addEventListener('seeked', function () { landed(e); });
            seek(e);
        })(0);
    }
    function drop(k) {
        if (map.getLayer('tl-' + k)) map.removeLayer('tl-' + k);
        if (map.getSource('tl-' + k)) map.removeSource('tl-' + k);
        delete T[k];
    }
    function seek(e) {
        if (!e.video || e.asked === S.frame) return;
        e.asked = S.frame;
        // mid-frame, so a rounding error cannot land on the neighbour
        e.video.currentTime = (S.frame + 0.5) / M.fps;
    }
    function paint(e) {
        // VideoSource.prepare copies a frame to the texture only while the
        // video plays (gl_videos.js found this): copy the landed frame ourselves
        var src = map.getSource('tl-' + e.key);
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
        // A level's tiles change month together: nothing is copied to the
        // map until every one of them holds the frame. (A tile that is new
        // to the map is painted at once, there being nothing to tear.)
        var mates = Object.keys(T).map(function (k) { return T[k]; }).filter(function (x) { return x.z === e.z; });
        if (e.painted === -1) paint(e);
        if (mates.every(function (x) { return x.landed === S.frame; })) {
            mates.forEach(function (x) { if (x.painted !== x.landed) paint(x); });
        }
        map.triggerRepaint();
        settle();
    }
    function allLanded(z) {
        var ks = Object.keys(T).filter(function (k) { return T[k].z === z; });
        return ks.length > 0 && ks.every(function (k) { return T[k].landed === S.frame; });
    }
    // Which tiles should exist for this view; the level being left is
    // dropped once the new one is complete.
    function sync() {
        if (!M) return;
        var z = wantLevel(), want = {};
        S.level = z;
        inView(z).forEach(function (t) { want[t.key] = 1; add(t); });
        Object.keys(T).forEach(function (k) { if (T[k].z === z && !want[k]) drop(k); });
        settle();
        range();
        edges();
    }
    function settle() {
        if (S.level == null || !allLanded(S.level)) return info();
        Object.keys(T).forEach(function (k) { if (T[k].z !== S.level) drop(k); });
        info();
    }
    function range() {
        var ts = Object.keys(T).filter(function (k) { return T[k].z === S.level; }).map(function (k) { return T[k].m; });
        if (!ts.length) ts = Object.keys(M.tiles).map(function (k) { return M.tiles[k]; });
        S.first = Math.min.apply(null, ts.map(function (t) { return t.first; }));
        S.last = Math.max.apply(null, ts.map(function (t) { return t.last; }));
        var sk = $('tl-seek'); sk.min = S.first; sk.max = S.last;
        if (S.frame < S.first || S.frame > S.last) go(S.first);
    }
    function go(f) {
        S.frame = Math.max(S.first, Math.min(S.last, f));
        Object.keys(T).forEach(function (k) { seek(T[k]); });
        $('tl-seek').value = S.frame;
        $('tl-month').textContent = monthOf(S.frame);
    }
    function info() {
        var ks = Object.keys(T), n = ks.filter(function (k) { return T[k].landed === S.frame; }).length;
        $('tl-info').textContent = 'zoom ' + map.getZoom().toFixed(1) + ' · level ' + S.level + ' · ' + n + '/' + ks.length + ' tiles';
    }
    function edges() {
        var fc = { type: 'FeatureCollection', features: !S.edges ? [] : Object.keys(T).map(function (k) {
            var c = T[k].m.coords; return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: c.concat([c[0]]) } };
        }) };
        if (map.getSource('tl-edges')) map.getSource('tl-edges').setData(fc);
        else {
            map.addSource('tl-edges', { type: 'geojson', data: fc });
            map.addLayer({ id: 'tl-edges', type: 'line', source: 'tl-edges', paint: { 'line-color': '#00e5ff', 'line-width': 1 } });
        }
    }
    function tick(now) {
        requestAnimationFrame(tick);
        if (!S.playing || !M || now < S.due) return;
        // every tile of the level on screen must hold the current frame first
        var ks = Object.keys(T).filter(function (k) { return T[k].z === S.level; });
        if (!ks.every(function (k) { return T[k].landed === S.frame; })) return;
        S.due = now + 1000 / S.rate;
        go(S.frame >= S.last ? S.first : S.frame + 1);
    }
    function play(on) {
        S.playing = on; $('tl-play').textContent = on ? '❚❚' : '▶';
    }

    function start() {
        Object.keys(T).forEach(drop);
        sync();
    }
    map.on('load', function () {
        fetch(CFG.base + 'manifest.json').then(function (r) { return r.json(); }).then(function (m) {
            M = m;
            Object.keys(m.tiles).forEach(function (k) {
                var z = +k.split('/')[0];
                (byLevel[z] = byLevel[z] || []).push({ key: k, z: z, m: m.tiles[k] });
            });
            levels = Object.keys(byLevel).map(Number).sort(function (a, b) { return a - b; });
            sync();
            go(S.last);
            requestAnimationFrame(tick);
        });
    });
    map.on('moveend', sync);

    basemaps.forEach(function (b) {
        var o = document.createElement('option'); o.value = b.id; o.textContent = b.label || b.name || b.id; $('tl-base').appendChild(o);
    });
    $('tl-base').value = baseId;
    $('tl-base').addEventListener('change', function () {
        map.setStyle(window.LSBasemaps.styleFor(findBasemap(this.value)), { diff: false });
        map.once('styledata', function () { setTimeout(start, 0); });
    });
    $('tl-op').addEventListener('input', function () {
        S.opacity = +this.value;
        Object.keys(T).forEach(function (k) { map.setPaintProperty('tl-' + k, 'raster-opacity', S.opacity); });
    });
    $('tl-edges').addEventListener('change', function () { S.edges = this.checked; edges(); });
    $('tl-play').addEventListener('click', function () { play(!S.playing); });
    $('tl-back').addEventListener('click', function () { play(false); go(S.frame - 1); });
    $('tl-fwd').addEventListener('click', function () { play(false); go(S.frame + 1); });
    $('tl-speed').addEventListener('change', function () { S.rate = +this.value; });
    $('tl-seek').addEventListener('input', function () { play(false); go(+this.value); });
    document.addEventListener('keydown', function (e) {
        if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
        if (e.key === ' ') { e.preventDefault(); play(!S.playing); }
        else if (e.key === 'ArrowLeft') { play(false); go(S.frame - 1); }
        else if (e.key === 'ArrowRight') { play(false); go(S.frame + 1); }
    });
    window.__tl = { S: S, T: T };
})();
