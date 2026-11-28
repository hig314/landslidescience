// /glaciers/timelapse/ — the bare tiled-timelapse page (rough-out,
// 2026-11-27). The engine is gl_tiles.js; this file is the page's map and
// controls only.
(function () {
    'use strict';
    var CFG = window.TL_CONFIG;
    function $(id) { return document.getElementById(id); }

    var basemaps = window.LSBasemaps.DEFAULTS.slice();
    function findBasemap(id) { return basemaps.filter(function (b) { return b.id === id; })[0] || null; }
    if (window.LSBasemaps.registerProtocols) window.LSBasemaps.registerProtocols();
    var baseId = 'esri-img';
    var map = new maplibregl.Map({
        container: 'tl-map', style: window.LSBasemaps.styleFor(findBasemap(baseId)),
        center: [-146.93, 61.21], zoom: 11, hash: true,
        transformRequest: window.LSBasemaps.transformRequest, attributionControl: { compact: true }
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');
    window.__tlMap = map;

    function firstVector() {
        var ls = map.getStyle().layers;
        for (var i = 0; i < ls.length; i++) if (ls[i].type !== 'raster' && ls[i].type !== 'background') return ls[i].id;
        return undefined;
    }
    var tl = window.GLTiles.create(map, { base: CFG.base, before: firstVector });
    window.__tl = tl;
    tl.on.frame = function (f, label, held) {
        var sk = $('tl-seek'); sk.min = tl.first(); sk.max = tl.last(); sk.value = f;
        $('tl-month').textContent = label + (held ? ' (no image)' : '');
        $('tl-month').style.color = held ? '#b26a00' : '';
    };
    tl.on.state = function () {
        var s = tl.status();
        $('tl-play').textContent = tl.playing() ? '❚❚' : '▶';
        $('tl-seek').min = tl.first(); $('tl-seek').max = tl.last();
        $('tl-info').textContent = 'zoom ' + map.getZoom().toFixed(1) + ' · level ' + s.level + ' · ' + s.landed + '/' + s.tiles + ' tiles · ' +
            tl.dirs().map(function (d) { return d === 'a' ? 'ascending' : 'descending'; }).join(' + ');
        $('tl-altrow').style.display = tl.hasAlt() ? '' : 'none';
    };
    map.on('load', function () { tl.ready.then(function (ok) { if (ok) tl.attach(); }); });

    basemaps.forEach(function (b) {
        var o = document.createElement('option'); o.value = b.id; o.textContent = b.label || b.id; $('tl-base').appendChild(o);
    });
    $('tl-base').value = baseId;
    $('tl-base').addEventListener('change', function () {
        var f = tl.frame(), playing = tl.playing();
        tl.detach();
        map.setStyle(window.LSBasemaps.styleFor(findBasemap(this.value)), { diff: false });
        map.once('styledata', function () { setTimeout(function () { tl.attach(); tl.go(f); tl.play(playing); }, 0); });
    });
    $('tl-op').addEventListener('input', function () { tl.setOpacity(+this.value); });
    $('tl-alt').addEventListener('change', function () { tl.setAlt(this.checked); });
    $('tl-edges').addEventListener('change', function () { tl.setEdges(this.checked); });
    $('tl-play').addEventListener('click', function () { tl.play(!tl.playing()); });
    $('tl-back').addEventListener('click', function () { tl.step(-1); });
    $('tl-fwd').addEventListener('click', function () { tl.step(1); });
    $('tl-speed').addEventListener('change', function () { tl.setRate(+this.value); });
    $('tl-seek').addEventListener('input', function () { tl.play(false); tl.go(+this.value); });
    document.addEventListener('keydown', function (e) {
        if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
        if (e.key === ' ') { e.preventDefault(); tl.play(!tl.playing()); }
        else if (e.key === 'ArrowLeft') tl.step(-1);
        else if (e.key === 'ArrowRight') tl.step(1);
    });
})();
