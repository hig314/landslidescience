// "Create timelapse" on /glaciers/ (docs/GLACIERS.md "Create timelapse").
// Where no radar timelapse covers the view, the map's Timelapse button
// (gl_videos.js mapBtn) becomes this: a panel that asks for a build of the
// view, warns or refuses by size, and follows the builds in hand. The
// building is done by tools/glaciers/s1_build/worker.py on the workstation;
// this only writes to and reads its queue (glaciers/timelapse_jobs.py, which
// also holds the size limits). Editors only, and only where the server says
// builds are on.
//
//   GLCreate.init({GL, map, onDone: fn() -> promise, onPlay: fn(job) -> promise of false if its tiles cannot be read, onChange: fn()})
//   GLCreate.enabled(), .open(), .close(), .isOpen(), .jobInView()
window.GLCreate = (function () {
    'use strict';
    var GL, map, CFG, H, panel = null, timer = null;
    var S = { open: false, jobs: [], worker: null, limits: null, both: true, name: '', big: false, busy: false, msg: '', seen: null };
    var INSET = 0.03;               // the frame is the view less this much at each edge, so its outline can be seen
    var EMPTY = { type: 'FeatureCollection', features: [] };

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function active(j) { return j.state === 'queued' || j.state === 'running'; }
    function enabled() { return !!(CFG && CFG.editor && CFG.timelapseBuild); }

    // The view as the frame that would be built, [w, s, e, n] and its size.
    // The server works it out again; this is for the reader.
    function frame() {
        var b = map.getBounds(), w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
        var dx = (e - w) * INSET, dy = (n - s) * INSET, k = Math.cos((s + n) / 2 * Math.PI / 180), mn = S.limits ? S.limits.min_km : [5, 4];
        var q = [w + dx, s + dy, e - dx, n - dy];
        var wk = (q[2] - q[0]) * 111.32 * k, hk = (q[3] - q[1]) * 111.32;
        if (wk < mn[0]) { var a = mn[0] / 111.32 / k / 2, cx = (w + e) / 2; q[0] = cx - a; q[2] = cx + a; wk = mn[0]; }
        if (hk < mn[1]) { var c = mn[1] / 111.32 / 2, cy = (s + n) / 2; q[1] = cy - c; q[3] = cy + c; hk = mn[1]; }
        return { bounds: q, w: wk, h: hk, km2: wk * hk };
    }
    function minutes(km2) {
        var t = S.limits.est, one = t.scenes * (t.a + t.b * km2) / 60 + t.c, lo = one * (S.both ? 2 : 1);
        return [Math.max(1, Math.round(lo)), Math.round(lo * t.slow)];
    }
    function num(v) { return v >= 100 ? Math.round(v).toLocaleString('en-US') : v.toFixed(1); }

    // ---- the frame, and the builds in hand, on the map
    function box(q, kind) {
        return { type: 'Feature', properties: { kind: kind },
                 geometry: { type: 'LineString', coordinates: [[q[0], q[1]], [q[2], q[1]], [q[2], q[3]], [q[0], q[3]], [q[0], q[1]]] } };
    }
    function draw() {
        if (!map.getSource('gc-box')) {
            if (!S.open) return;
            // (isStyleLoaded() is false whenever tiles are loading, so just try)
            try { map.addSource('gc-box', { type: 'geojson', data: EMPTY }); } catch (e) { return; }
            map.addLayer({ id: 'gc-box', type: 'line', source: 'gc-box',
                           paint: { 'line-width': 2.5, 'line-color': ['match', ['get', 'kind'], 'ok', '#00e5b0', 'warn', '#ffb300', 'bad', '#ff3d2e', '#ffffff'],
                                    'line-dasharray': [2, 1.5] } });
        }
        var fs = [];
        if (S.open && S.limits) {
            var f = frame();
            fs = S.jobs.filter(active).map(function (j) { return box(j.frame.bounds, 'job'); });
            fs.push(box(f.bounds, size(f.km2)));
        }
        map.getSource('gc-box').setData({ type: 'FeatureCollection', features: fs });
    }
    function size(km2) { return km2 > S.limits.max_km2 ? 'bad' : km2 > S.limits.warn_km2 ? 'warn' : 'ok'; }

    // ---- the server
    function call(url, body) {
        var o = { credentials: 'same-origin' };
        if (body !== undefined) {
            o.method = 'POST'; o.body = JSON.stringify(body);
            o.headers = { 'Content-Type': 'application/json', 'X-CSRFToken': CFG.csrf };
        }
        return fetch('/glaciers/timelapse/jobs/' + url, o).then(function (r) {
            return r.json().catch(function () { return { error: 'The server answered ' + r.status + '.' }; });
        });
    }
    function take(d) {
        if (!d || !d.jobs) return;
        var was = S.seen, fresh = [];
        S.jobs = d.jobs; S.worker = d.worker; S.limits = d.limits; S.seen = {};
        d.jobs.forEach(function (j) {
            S.seen[j.id] = j.state;
            if (was && j.state === 'done' && was[j.id] !== 'done') fresh.push(j);
        });
        if (fresh.length) H.onDone().then(changed, changed);
        changed();
    }
    function changed() { if (H.onChange) H.onChange(); live(); list(); draw(); }
    function poll() {
        clearTimeout(timer);
        return call('').then(take, function () {}).then(function () {
            clearTimeout(timer);
            if (S.open || S.jobs.some(active)) timer = setTimeout(poll, 5000);
        });
    }

    // ---- the panel. Its form is built once an opening; live() and list()
    // refresh the parts that change, so typing is never interrupted.
    function q(a) { return panel.querySelector('[data-c=' + a + ']'); }
    function open() {
        if (!enabled()) return;
        S.open = true; S.big = false; S.msg = '';
        if (!panel) {
            panel = document.createElement('div');
            panel.className = 'gv-ovp gc-panel';
            map.getContainer().appendChild(panel);
        }
        panel.style.display = '';
        panel.innerHTML =
            '<div class="gv-ovh"><b>Create a radar timelapse</b><button type="button" data-c="close" title="Close">×</button></div>' +
            '<div class="gc-note">One Sentinel-1 image a month since 2014, for the dashed box. Move or zoom the map to set it.</div>' +
            '<div class="gc-size" data-c="size"></div>' +
            '<input type="text" data-c="name" maxlength="80" placeholder="Name (e.g. the glacier)">' +
            '<label title="Ascending and descending passes see different slopes, and often have images in different years. One direction takes half the time."><input type="checkbox" data-c="both"> Both look directions</label>' +
            '<div class="gc-warn" data-c="warn" style="display:none"></div>' +
            '<div class="gc-go"><button type="button" data-c="go">Create timelapse</button></div>' +
            '<div class="gc-msg" data-c="msg"></div><div data-c="worker"></div><div data-c="list"></div>';
        q('name').value = S.name; q('both').checked = S.both;
        q('name').addEventListener('input', function () { S.name = this.value; });
        q('both').addEventListener('change', function () { S.both = this.checked; live(); });
        q('close').addEventListener('click', close);
        q('go').addEventListener('click', go);
        q('warn').addEventListener('change', function (e) { if (e.target.type === 'checkbox') { S.big = e.target.checked; live(); } });
        q('list').addEventListener('click', function (e) {
            var b = e.target.closest('button'), j = b && S.jobs.filter(function (x) { return x.id === b.getAttribute('data-j'); })[0];
            if (!j) return;
            b.disabled = true;
            if (b.getAttribute('data-do') === 'play') {
                H.onPlay(j).then(function (ok) {
                    b.disabled = false;
                    S.msg = ok ? '' : 'It is built, but its map tiles could not be read. Reload the page and try again.';
                    if (ok) close(); else live();
                });
                return;
            }
            call(j.id + '/cancel/', {}).then(function (d) { if (d.error) { S.msg = d.error; } take(d); live(); });
        });
        live(); list(); draw(); poll();
        if (H.onChange) H.onChange();
    }
    function close() {
        S.open = false;
        if (panel) panel.style.display = 'none';
        if (map.getLayer('gc-box')) map.removeLayer('gc-box');
        if (map.getSource('gc-box')) map.removeSource('gc-box');
        if (H.onChange) H.onChange();
    }
    var warnKind = '', workerHtml = '';
    function live() {
        if (!S.open || !panel) return;
        q('msg').textContent = S.msg;
        if (!S.limits) { q('size').textContent = '…'; q('go').disabled = true; return; }
        var f = frame(), k = size(f.km2), m = minutes(f.km2), L = S.limits, gb = f.km2 * L.gb_per_km2 * (S.both ? 2 : 1);
        if (k !== 'warn') S.big = false;
        q('size').innerHTML = '<b>' + num(f.w) + ' × ' + num(f.h) + ' km</b> · ' + num(f.km2) + ' km²' +
            (k === 'bad' ? '' : '<br>Roughly ' + m[0] + ' to ' + m[1] + ' minutes, ' + (gb < 1 ? 'under 1' : 'about ' + Math.round(gb)) + ' GB of working files');
        var w = q('warn');
        if (k !== warnKind || !w.innerHTML) {
            w.innerHTML = k === 'bad' ? '<b>Too large.</b> The limit is ' + L.max_km2 + ' km² (' + Math.round(Math.sqrt(L.max_km2)) + ' km square). Zoom in.'
                : k === 'warn' ? '<b>This is a large area</b>: <span data-c="times"></span> times a usual frame. It will take long and use a lot of disk and memory.' +
                  '<label><input type="checkbox" data-c="big"> Build it anyway</label>' : '';
            warnKind = k;
        }
        w.className = 'gc-warn' + (k === 'bad' ? ' gc-bad' : '');
        w.style.display = k === 'ok' ? 'none' : '';
        if (k === 'warn') { q('times').textContent = (f.km2 / L.usual_km2).toFixed(1); q('big').checked = S.big; }
        q('go').disabled = S.busy || k === 'bad' || (k === 'warn' && !S.big);
        var wh = S.worker === false ? '<div class="gc-warn">The builder is not running, so this will wait in the queue. Start it on the workstation:' +
            '<code>caffeinate -i -s /opt/anaconda3/bin/python tools/glaciers/s1_build/worker.py</code></div>' : '';
        if (wh !== workerHtml || !q('worker').innerHTML) q('worker').innerHTML = workerHtml = wh;    // rewritten only on a change: it is there to be copied
    }
    function list() {
        if (!S.open || !panel) return;
        q('list').innerHTML = S.jobs.map(function (j) {
            var pc = Math.round((j.progress || 0) * 100), on = active(j);
            return '<div class="gc-job"><div><b>' + esc(j.label || j.name) + '</b> · ' + Math.round(j.frame.km2) + ' km²' +
                (on ? ' <button type="button" data-do="cancel" data-j="' + esc(j.id) + '"' + (j.cancelling ? ' disabled' : '') + '>' + (j.cancelling ? 'Cancelling' : 'Cancel') + '</button>'
                    : j.state === 'done' ? ' <button type="button" data-do="play" data-j="' + esc(j.id) + '">▶ Play</button>' : '') + '</div>' +
                (j.state === 'running' ? '<div class="gc-bar"><i style="width:' + pc + '%"></i></div>' : '') +
                '<div class="gc-note">' + esc(j.state === 'failed' ? 'Failed: ' + (j.error || '') : j.state === 'cancelled' ? 'Cancelled' : j.stage) + '</div></div>';
        }).join('');
    }
    function go() {
        var f = frame();
        S.busy = true; S.msg = ''; live();
        call('create/', { bounds: f.bounds, name: S.name, both: S.both, big: S.big }).then(function (d) {
            S.busy = false;
            if (d.error) S.msg = d.error;
            else { S.name = ''; q('name').value = ''; S.big = false; }
            take(d); live(); poll();
        }, function () { S.busy = false; S.msg = 'The server did not answer.'; live(); });
    }

    function jobInView() {
        var b = map.getBounds();
        return S.jobs.filter(function (j) {
            var r = j.frame.bounds;
            return active(j) && !j.cancelling && r[0] < b.getEast() && r[2] > b.getWest() && r[1] < b.getNorth() && r[3] > b.getSouth();
        })[0] || null;
    }
    function init(h) {
        H = h; GL = h.GL; map = h.map; CFG = GL.CFG;
        if (!enabled()) return;
        map.on('move', function () { if (S.open) { live(); draw(); } });
        (GL.layerHooks = GL.layerHooks || []).push(draw);           // back after a basemap change
        poll();
    }
    return { init: init, enabled: enabled, open: open, close: close, isOpen: function () { return S.open; }, jobInView: jobInView };
})();
