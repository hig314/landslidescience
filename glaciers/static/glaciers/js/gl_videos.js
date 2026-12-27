/* gl_videos.js — timelapse videos linked to segments of the flow network.
 *
 * A video (a Planet story, or an uploaded Sentinel-1 animation) is attached
 * to one or more SEGMENTS, the stretch of a flow line between two junctions;
 * the server works the segments out from stored anchor points
 * (glaciers/videos.py, which says why). This module:
 *   - draws each linked segment as a coloured band with a round marker at
 *     its middle, and plays the video in a popup when one is clicked;
 *   - for editors, the "Link a video" panel: choose the kind, give the link
 *     or the file, then click every segment the video shows. Editing an
 *     existing video adds or removes segments without the file being sent
 *     again;
 *   - GLVideos.show(id, lngLat) for the distance plot's video marks and a
 *     face's popup: on the map if the video is placed, else a popup box;
 *   - for a video PLACED from its content (v.georef: tools/glaciers/
 *     s1_georef/, docs/GLACIERS.md), a faint box where the frame lies, with
 *     a corner dot; hovering the edge lights it, clicking the edge or dot
 *     offers the video or one of its static products (median, brightness
 *     range, variability, sign persistence, edge strength) drawn in place on
 *     the map, and zooms to it. One overlay at a time, with a small panel
 *     (product, opacity, play/pause and a time slider for the video; with
 *     the panel focused, Left / Right step one frame);
 *   - a BUILT timelapse (tools/glaciers/s1_build/, `manage.py s1_videos
 *     built`) has no date burned in: georef.months names frame k, at
 *     georef.fps, and the month is drawn over the video as it plays, on the
 *     map (a label at the frame's NW corner) and in the panel and popup;
 *   - a placed video framed like a better one (v.hidden_by, decided by the
 *     server: videos.py, SIMILAR FRAMES) has no box; the menu of the video
 *     shown in its place lists it under "Similar framing".
 *
 * Clicks go through LSTools: a 'reference' entry above the network's own
 * (so a marker click plays the video rather than plotting the path), and,
 * while picking, an 'action' entry owned by the 'glvideo' hold.
 */
window.GLVideos = (function () {
    'use strict';

    var GL, map, CFG, API = '/glaciers/lines/';
    var D = { videos: [], kinds: [], segments: null, points: null }, byId = {};
    var S = { open: false, editId: null, picks: [] };       // picks: [{key, anchor, name, length_m, geometry}]
    var el = {};
    var EMPTY = { type: 'FeatureCollection', features: [] };

    function $(id) { return document.getElementById(id); }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function visible() { return GL.tab() !== 'flow'; }
    // A built timelapse's month at time t (georef.months[k] is frame k).
    var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    function frameMonth(v, t) {
        var g = v && v.georef;
        if (!g || !g.months || !g.months.length) return null;
        var i = Math.max(0, Math.min(g.months.length - 1, Math.floor(t * (g.fps || 10) + 1e-3)));
        var m = g.months[i];
        if (!m) return null;                 // a frame whose burned-in label could not be read
        return MON[+m.slice(5, 7) - 1] + ' ' + m.slice(0, 4);
    }
    // Follow a video's frames until alive() says stop. A frame loop rather
    // than 'timeupdate' (about 4 a second, behind a 10 fps video).
    function followMonths(v, vid, alive, show) {
        var last = null;
        (function tick() {
            if (!alive()) return;
            var s = frameMonth(v, vid.currentTime);
            if (s !== last) { last = s; show(s || ''); }
            requestAnimationFrame(tick);
        })();
    }
    function say(msg, bad) {
        if (!el.msg) return;
        el.msg.textContent = msg || '';
        el.msg.style.color = bad ? '#b71c1c' : '#2e7d32';
    }

    // ------------------------------------------------------------------
    // Map layers
    // ------------------------------------------------------------------
    function addLayers() {
        if (!map.getSource('gv-seg')) {
            map.addSource('gv-seg', { type: 'geojson', data: unplaced(D.segments) });
            map.addLayer({ id: 'gv-seg', type: 'line', source: 'gv-seg',
                           layout: { 'line-cap': 'round', 'line-join': 'round' },
                           paint: { 'line-color': ['get', 'color'], 'line-width': 11, 'line-opacity': 0.32 } });
        }
        if (!map.getSource('gv-pick')) {
            map.addSource('gv-pick', { type: 'geojson', data: pickData() });
            map.addLayer({ id: 'gv-pick', type: 'line', source: 'gv-pick',
                           layout: { 'line-cap': 'round', 'line-join': 'round' },
                           paint: { 'line-color': '#ff4081', 'line-width': 9, 'line-opacity': 0.75 } });
        }
        if (!map.getSource('gv-pt')) {
            map.addSource('gv-pt', { type: 'geojson', data: unplaced(D.points) });
            map.addLayer({ id: 'gv-pt', type: 'circle', source: 'gv-pt',
                           paint: { 'circle-radius': 7, 'circle-color': ['get', 'color'],
                                    'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
            map.on('mouseenter', 'gv-pt', function () { window.LSTools.cursor.set('hover', 'pointer'); });
            map.on('mouseleave', 'gv-pt', function () { window.LSTools.cursor.clear('hover'); });
        }
        if (!map.getSource('gv-foot')) {
            map.addSource('gv-foot', { type: 'geojson', data: footData() });
            map.addSource('gv-corner', { type: 'geojson', data: cornerData() });
            map.addLayer({ id: 'gv-foot', type: 'line', source: 'gv-foot',
                           paint: { 'line-color': '#00897b', 'line-width': 1.2, 'line-opacity': 0.5, 'line-dasharray': [3, 2] } });
            map.addLayer({ id: 'gv-foot-hi', type: 'line', source: 'gv-foot', filter: ['==', ['get', 'video_id'], -1],
                           paint: { 'line-color': '#00bfa5', 'line-width': 3, 'line-opacity': 0.95 } });
            // the clickable edge: wider than the drawn one, all but invisible
            map.addLayer({ id: 'gv-foot-hit', type: 'line', source: 'gv-foot',
                           paint: { 'line-color': '#000', 'line-width': 12, 'line-opacity': 0.004 } });
            map.addLayer({ id: 'gv-corner', type: 'circle', source: 'gv-corner',
                           paint: { 'circle-radius': 4.5, 'circle-color': '#00897b', 'circle-opacity': 0.8,
                                    'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5 } });
            // handlers belong to the map and outlive a style change: once only
            if (!hoverWired) ['gv-foot-hit', 'gv-corner'].forEach(function (id) {
                map.on('mousemove', id, function (e) {
                    window.LSTools.cursor.set('hover', 'pointer');
                    hover(e.features && e.features[0] ? e.features[0].properties.video_id : null);
                });
                map.on('mouseleave', id, function () { window.LSTools.cursor.clear('hover'); hover(null); });
            });
            hoverWired = true;
        }
        if (OV.id != null && !map.getSource('gv-ov') && !tilesOnMap()) showOverlay(OV.id, OV.product, false);
        else if (OV.map && !tilesOnMap()) showTimelapse();
        if (map.getLayer('gv-pt')) map.moveLayer('gv-pt');
        applyVis();
    }
    function applyVis() {
        var v = visible();
        ['gv-seg', 'gv-pt', 'gv-pick', 'gv-foot', 'gv-foot-hi', 'gv-foot-hit', 'gv-corner', 'gv-ov'].forEach(function (id) {
            if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', v ? 'visible' : 'none');
        });
        // the network segments a video is linked to go with the centrelines switch
        var lines = !window.GLNetwork || !window.GLNetwork.linesOn || window.GLNetwork.linesOn();
        if (map.getLayer('gv-seg') && v && !lines) map.setLayoutProperty('gv-seg', 'visibility', 'none');
        if (ovDate) ovDate.getElement().style.display = v ? '' : 'none';
        if (TL) TL.setVisible(v);
        mapBtn();
        hlApply();
    }
    // A video placed from its content (georef) is reached from its footprint
    // box; its dot and segment on the glacier path are left off, so there is
    // one way in per video (Hig, 2026-11-22). Unplaced videos keep the dot.
    function unplaced(fc) {
        if (!fc) return EMPTY;
        return { type: 'FeatureCollection', features: fc.features.filter(function (f) {
            var v = byId[f.properties.video_id];
            return !(v && v.georef && v.media === 'video');
        }) };
    }
    function pickData() {
        return { type: 'FeatureCollection', features: S.picks.map(function (p) {
            return { type: 'Feature', geometry: p.geometry, properties: {} };
        }) };
    }
    function redraw() {
        if (map.getSource('gv-seg')) map.getSource('gv-seg').setData(unplaced(D.segments));
        if (map.getSource('gv-pt')) map.getSource('gv-pt').setData(unplaced(D.points));
        if (map.getSource('gv-pick')) map.getSource('gv-pick').setData(pickData());
        if (map.getSource('gv-foot')) map.getSource('gv-foot').setData(footData());
        if (map.getSource('gv-corner')) map.getSource('gv-corner').setData(cornerData());
    }

    // ------------------------------------------------------------------
    // Placed videos: the footprint boxes, and one overlay drawn in place
    // ------------------------------------------------------------------
    var OV = { id: null, product: null, opacity: 0.9, tiles: false, hl: false, ym: null, map: false, sensor: 's1', skip: true }, ovEl = null, hoverId = null, hoverWired = false;
    // The tiled timelapse (gl_tiles.js): a built video whose scene has been
    // cut into tiles plays from them, in step with every other scene in view,
    // at any zoom. Where there are no tiles (production, today) TL.M stays
    // unset and the single video plays as before.
    // Two tile sets, each its own engine and clock (Hig, 2026-11-29): TLS
    // Sentinel-1, TLN NISAR (L-band, tools/glaciers/nisar_build/, 4 frames a
    // second). TL is whichever is in use; a placed video is always Sentinel-1.
    var TL = null, TLS = null, TLN = null;
    function useEngine(e) {
        if (TL && TL !== e) TL.detach();
        TL = e;
    }
    // A scene is named for its build, or 'v' + the file's stem for an Earth
    // Engine export (tools/glaciers/s1_build/tiles.py).
    function tiled(v) {
        if (!(TLS && TLS.M && v && v.georef)) return false;
        if (v.georef.build && TLS.has(v.georef.build)) return true;
        var f = (v.src || '').split('/').pop().replace(/\.[^.]+$/, '');
        return !!f && TLS.has('v' + f);
    }
    // "Highlight faces" (Hig, 2026-11-27): while a dated video plays, the
    // terminus lines of every source whose dates include the month on screen
    // are drawn heavy, so a face can be checked against its own image. The
    // obs tiles carry ym0 / ym1 (year * 12 + month of date_min / date_max);
    // a face dated only to a year lights for the whole year.
    function hlFilter() {
        var m = OV.hl && OV.ym != null ? OV.ym : -1;
        return ['all', ['==', ['get', 'kind'], 'terminus'], ['<=', ['get', 'ym0'], m], ['>=', ['get', 'ym1'], m]];
    }
    function hlApply() {
        var on = OV.hl && (OV.id != null || OV.map) && OV.product === 'video' && visible();
        if (on && map.getSource('gx') && !map.getLayer('gv-hl')) {
            map.addLayer({ id: 'gv-hl-casing', type: 'line', source: 'gx', 'source-layer': 'obs', filter: hlFilter(),
                           layout: { 'line-cap': 'round', 'line-join': 'round' },
                           paint: { 'line-color': '#101820', 'line-opacity': 0.8, 'line-width': 6 } });
            map.addLayer({ id: 'gv-hl', type: 'line', source: 'gx', 'source-layer': 'obs', filter: hlFilter(),
                           layout: { 'line-cap': 'round', 'line-join': 'round' },
                           paint: { 'line-color': '#00e5ff', 'line-width': 3 } });
        }
        ['gv-hl-casing', 'gv-hl'].forEach(function (id) {
            if (!map.getLayer(id)) return;
            if (!on) map.removeLayer(id); else map.setFilter(id, hlFilter());
        });
    }
    function hlMonth(ym) { if (ym !== OV.ym) { OV.ym = ym; if (OV.hl) hlApply(); } }
    function ymOfLabel(s) {             // 'Mar 2022' -> 2022 * 12 + 3
        var i = s ? MON.indexOf(s.slice(0, 3)) : -1;
        return i < 0 ? null : (+s.slice(4)) * 12 + i + 1;
    }
    function tilesOnMap() {
        return OV.tiles && TL.attached() && Object.keys(TL.T).some(function (k) { return map.getLayer(TL.P + k); });
    }
    var ovDate = null, frameTok = 0;        // the month label on the map; the frame loop's ticket
    function placed() { return D.videos.filter(function (v) { return v.georef && v.media === 'video' && !v.hidden_by; }); }
    function hiddenBy(id) { return D.videos.filter(function (v) { return v.hidden_by === id && v.georef && v.media === 'video'; }); }
    // "Mar 2015 to Nov 2026, 120 months": what tells similar videos apart
    function monthSpan(v) {
        var m = ((v.georef && v.georef.months) || []).filter(Boolean);
        if (!m.length) return '';
        function t(x) { return MON[+x.slice(5, 7) - 1] + ' ' + x.slice(0, 4); }
        return t(m[0]) + ' to ' + t(m[m.length - 1]) + ', ' + m.length + ' months';
    }
    function corners(b) { return [[b[0], b[3]], [b[2], b[3]], [b[2], b[1]], [b[0], b[1]]]; }
    function footData() {
        return { type: 'FeatureCollection', features: placed().map(function (v) {
            var c = corners(v.georef.bounds);
            return { type: 'Feature', geometry: { type: 'Polygon', coordinates: [c.concat([c[0]])] },
                     properties: { video_id: v.id } };
        }) };
    }
    function cornerData() {
        return { type: 'FeatureCollection', features: placed().map(function (v) {
            var b = v.georef.bounds;
            return { type: 'Feature', geometry: { type: 'Point', coordinates: [b[0], b[3]] }, properties: { video_id: v.id } };
        }) };
    }
    function hover(id) {
        if (id === hoverId) return;
        hoverId = id;
        if (map.getLayer('gv-foot-hi')) map.setFilter('gv-foot-hi', ['==', ['get', 'video_id'], id == null ? -1 : id]);
    }
    function fitTo(v) {
        var b = v.georef.bounds;
        map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, duration: 600 });
    }
    // Directly above the topmost raster (basemap, relief, ice cover and the
    // other overlays, which are rasters with see-through parts), so lines,
    // dots and labels above it (outlines, flow lines, faces) stay on top.
    function beforeVector() {
        var L = map.getStyle().layers, last = -1;
        for (var i = 0; i < L.length; i++) {
            if (L[i].id !== 'gv-ov' && ['raster', 'background', 'hillshade', 'color-relief'].indexOf(L[i].type) >= 0) last = i;
        }
        for (var j = last + 1; j < L.length; j++) if (L[j].id !== 'gv-ov') return L[j].id;
        return undefined;
    }
    function dropDate() {
        frameTok++;
        if (ovDate) { ovDate.remove(); ovDate = null; }
    }
    function clearOverlay() {
        dropDate();
        if (map.getLayer('gv-ov')) map.removeLayer('gv-ov');
        if (map.getSource('gv-ov')) map.removeSource('gv-ov');
        if (TLS) TLS.detach();
        if (TLN) TLN.detach();
        OV.id = null; OV.product = null; OV.tiles = false; OV.ym = null; OV.map = false;
        hlApply();
        ovPanel();
    }
    // product: 'video' or a georef product id
    function showOverlay(id, product, fit) {
        var v = byId[id];
        if (!v || !v.georef) return;
        dropDate();
        if (map.getLayer('gv-ov')) map.removeLayer('gv-ov');
        if (map.getSource('gv-ov')) map.removeSource('gv-ov');
        // the same tiled video put back after a basemap change keeps its month
        var keep = (OV.tiles && OV.id === id && product === 'video' && TL === TLS) ? { f: TL.frame(), playing: TL.playing() } : null;
        if (TL) TL.detach();
        if (TLS) useEngine(TLS);
        OV.id = id; OV.product = product; OV.tiles = product === 'video' && tiled(v); OV.map = false;
        var coords = corners(v.georef.bounds);
        if (OV.tiles) {
            TL.setOpacity(OV.opacity); TL.setVisible(visible());
            TL.attach();
            if (keep) TL.go(keep.f);
            TL.play(keep ? keep.playing : true);
        } else if (product === 'video') {
            map.addSource('gv-ov', { type: 'video', urls: [v.src], coordinates: coords });
        }
        if (product === 'video') {
            if (v.georef.months) {
                var lab = document.createElement('div');
                lab.className = 'gv-date-map';
                lab.style.display = visible() ? '' : 'none';
                ovDate = new maplibregl.Marker({ element: lab, anchor: 'top-left', offset: [6, 6] })
                    .setLngLat(coords[0]).addTo(map);
            }
        } else {
            var p = v.georef.products.filter(function (x) { return x.id === product; })[0];
            if (!p) { clearOverlay(); return; }
            map.addSource('gv-ov', { type: 'image', url: p.src, coordinates: coords });
        }
        if (!OV.tiles) map.addLayer({ id: 'gv-ov', type: 'raster', source: 'gv-ov',
                       layout: { visibility: visible() ? 'visible' : 'none' },
                       paint: { 'raster-opacity': OV.opacity, 'raster-fade-duration': 0 } }, beforeVector());
        if (fit) fitTo(v);
        ovPanel();
    }
    // The timelapse as a property of the MAP (Hig, 2026-11-27): one button on
    // the map plays whatever Sentinel-1 timelapse covers the view, and is
    // greyed out where none does. Tiles if the view has any (every scene in
    // view, one clock); else the placed video nearest the middle of the view.
    var tlBtn = null;
    function videoInView() {
        var b = map.getBounds(), c = map.getCenter(), best = null, bd = Infinity;
        placed().forEach(function (v) {
            var q = v.georef.bounds;
            if (!(q[0] < b.getEast() && q[2] > b.getWest() && q[1] < b.getNorth() && q[3] > b.getSouth())) return;
            var d = Math.pow((q[0] + q[2]) / 2 - c.lng, 2) + Math.pow(((q[1] + q[3]) / 2 - c.lat) * 2, 2);
            if (d < bd) { bd = d; best = v; }
        });
        return best;
    }
    function showTimelapse() {
        dropDate();
        if (map.getLayer('gv-ov')) map.removeLayer('gv-ov');
        if (map.getSource('gv-ov')) map.removeSource('gv-ov');
        // put back after a basemap change, or taken over from a tiled video: the
        // month is kept (not across sensors: each has its own clock)
        var want = OV.sensor === 'nisar' && TLN && TLN.M ? TLN : TLS;
        var keep = OV.tiles && TL === want ? { f: TL.frame(), playing: TL.playing() } : null;
        TL.detach();
        useEngine(want);
        OV.id = null; OV.product = 'video'; OV.tiles = true; OV.map = true;
        TL.setOpacity(OV.opacity); TL.setVisible(visible());
        TL.attach();
        if (keep) TL.go(keep.f);
        TL.play(keep ? keep.playing : true);
        ovPanel();
    }
    var known = false;                      // the tile manifests and the video list have answered
    function mapBtn() {
        if (!map) return;
        if (!tlBtn) {
            tlBtn = document.createElement('button');
            tlBtn.type = 'button'; tlBtn.className = 'gv-tlbtn'; tlBtn.textContent = '▶ Timelapse';
            map.getContainer().appendChild(tlBtn);
            tlBtn.addEventListener('click', function () {
                if (TLS && TLS.M && TLS.covers()) { OV.sensor = 's1'; return showTimelapse(); }
                if (TLN && TLN.M && TLN.covers()) { OV.sensor = 'nisar'; return showTimelapse(); }
                var v = videoInView();
                if (v) return showOverlay(v.id, 'video', false);
                if (window.GLCreate && window.GLCreate.enabled()) window.GLCreate.open();
            });
            map.on('moveend', mapBtn);
        }
        var open = OV.id != null || OV.map;
        var can = (TLS && TLS.M && TLS.covers()) || (TLN && TLN.M && TLN.covers()) || !!videoInView();
        // Nothing here to play: an editor can have one built (gl_create.js; Hig,
        // 2026-12-26). Not until what exists is known, or the button would
        // offer to build what is there.
        var gc = window.GLCreate, make = !can && known && !!gc && gc.enabled(), job = make ? gc.jobInView() : null;
        if (gc && gc.isOpen() && (open || !visible())) gc.close();
        tlBtn.style.display = (open || !visible() || (gc && gc.isOpen())) ? 'none' : '';
        tlBtn.disabled = !can && !make;
        tlBtn.textContent = job ? (job.state === 'running' ? 'Building timelapse… ' + Math.round((job.progress || 0) * 100) + '%' : 'Timelapse queued')
                          : make ? '＋ Create timelapse' : '▶ Timelapse';
        tlBtn.title = can ? 'Play the satellite radar timelapse of this view on the map'
                    : job ? 'A timelapse of this view is being built: see how it is going'
                    : make ? 'No radar timelapse covers this view: build one'
                          : 'No radar timelapse covers this view';
    }
    // One frame on or back, paused, landing mid-frame. Earth Engine exports
    // (and build.py) run at 10 fps; a built video says so in georef.fps.
    function stepFrame(vid, d) {
        var v = byId[OV.id], fps = (v && v.georef && v.georef.fps) || 10;
        var n = Math.max(1, Math.round(vid.duration * fps));
        var k = Math.min(n - 1, Math.floor(vid.currentTime * fps + 1e-3)) + d;
        k = ((k % n) + n) % n;              // wraps both ways: first ← goes to last
        vid.pause();
        vid.currentTime = Math.min(vid.duration - 0.001, (k + 0.5) / fps);
        var seek = ovEl && ovEl.querySelector('[data-a=seek]');
        if (seek) seek.value = vid.currentTime / vid.duration;
    }
    function ovVideo() {
        var src = map.getSource('gv-ov');
        return src && src.getVideo ? src.getVideo() : null;
    }
    var MAPV = { caption: 'Sentinel-1 timelapse', georef: { months: true, products: [] } };
    function ovPanel() {
        if (!ovEl) {
            ovEl = document.createElement('div');
            ovEl.className = 'gv-ovp';
            ovEl.tabIndex = -1;
            map.getContainer().appendChild(ovEl);
            // Left / Right step one frame while the panel has the focus
            // (the opacity slider keeps its own arrows)
            ovEl.addEventListener('keydown', function (e) {
                if ((e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') || OV.product !== 'video') return;
                if (e.target && e.target.getAttribute && e.target.getAttribute('data-a') === 'op') return;
                if (OV.tiles) { e.preventDefault(); e.stopPropagation(); TL.step(e.key === 'ArrowRight' ? 1 : -1); return; }
                var vid = ovVideo();
                if (!vid || !vid.duration) return;
                e.preventDefault(); e.stopPropagation();
                stepFrame(vid, e.key === 'ArrowRight' ? 1 : -1);
            });
            // Safari leaves a clicked button unfocused: focus the panel so
            // the arrows reach it after any click inside
            ovEl.addEventListener('pointerup', function () {
                if (!ovEl.contains(document.activeElement)) ovEl.focus({ preventScroll: true });
            });
        }
        var v = OV.id != null ? byId[OV.id] : null;
        mapBtn();
        if (!v && OV.map) v = MAPV;          // the map's own timelapse: no one video, so no products and no frame to zoom to
        MAPV.caption = OV.sensor === 'nisar' ? 'NISAR timelapse (L-band)' : 'Sentinel-1 timelapse';
        // the sensor choice: on the map's timelapse, where NISAR covers the view
        var sensorRow = v === MAPV && TLN && TLN.M && (OV.sensor === 'nisar' || TLN.covers());
        if (!v || !visible()) { ovEl.style.display = 'none'; ovEl.innerHTML = ''; return; }
        ovEl.style.display = '';
        // a placed video's own panel offers its products; the playing is the map timelapse's
        var opts = v === MAPV ? [] : (OV.tiles || !(TLS && TLS.M) ? [{ id: 'video', label: 'Video', title: 'The timelapse itself, playing in place' }] : [])
            .concat(v.georef.products);
        ovEl.innerHTML =
            '<div class="gv-ovh"><b title="' + esc(v.caption || '') + '">' + esc((v.caption || v.kind_label).slice(0, 40)) + '</b>' +
            '<button type="button" data-a="close" title="Remove from the map">×</button></div>' +
            '<div class="gv-ovb">' + opts.map(function (o) {
                return '<button type="button" data-p="' + o.id + '" title="' + esc(o.title || '') + '"' +
                    (o.id === OV.product ? ' class="on"' : '') + '>' + esc(o.label) + '</button>';
            }).join('') + '</div>' +
            (OV.product === 'video'
                ? '<div class="gv-ovv"><button type="button" data-a="play" title="Play or pause">❚❚</button>' +
                  '<input type="range" data-a="seek" min="0" max="1" step="0.001" value="0" title="Position in the series (with this panel focused, ← → step one frame)">' +
                  (v.georef.months ? '<span class="gv-date" data-a="date" title="The month this frame shows"></span>' : '') + '</div>' +
                  (OV.tiles ? '<div class="gv-ovv"><label title="Play and the arrow keys pass over months with no image on screen (the slider still reaches them)"><input type="checkbox" data-a="skip"' + (OV.skip ? ' checked' : '') + '> Skip missing scenes</label></div>' : '') +
                  (sensorRow ? '<div class="gv-ovv"><span>Sensor</span><select data-a="sensor" title="Sentinel-1: C-band, 2014 on. NISAR: L-band (sees further into snow and vegetation), from late 2025, one pass a month">' +
                   '<option value="s1"' + (OV.sensor !== 'nisar' ? ' selected' : '') + '>Sentinel-1 (C-band)</option>' +
                   '<option value="nisar"' + (OV.sensor === 'nisar' ? ' selected' : '') + '>NISAR (L-band)</option></select></div>' : '') +
                  (OV.tiles ? '<div class="gv-ovv" data-a="altrow" style="display:none"><label title="This view is covered from both sides (ascending and descending passes): show the other one"><input type="checkbox" data-a="alt"' + (TL.alt() ? ' checked' : '') + '> Alt look direction</label> <span class="rt-sub" data-a="dir"></span></div>' : '') +
                  (v.georef.months ? '<div class="gv-ovv"><label title="Draw heavy the ice faces, from every source, whose dates include the month on screen"><input type="checkbox" data-a="hl"' + (OV.hl ? ' checked' : '') + '> Highlight this month\'s faces</label></div>' : '')
                : '') +
            '<div class="gv-ovv"><span>Opacity</span><input type="range" data-a="op" min="0.1" max="1" step="0.05" value="' + OV.opacity + '">' +
            (v === MAPV ? '' : '<button type="button" data-a="zoom" title="Zoom to the video">Zoom</button>') + '</div>' +
            (v.georef.grade && v.georef.grade !== 'good'
                ? '<div class="rt-sub">Placed from its content, ' + esc(v.georef.grade) + ' match: check the fit against the outlines.</div>' : '');
        Array.prototype.forEach.call(ovEl.querySelectorAll('[data-p]'), function (b) {
            b.addEventListener('click', function () { showOverlay(OV.id, b.getAttribute('data-p'), false); });
        });
        ovEl.querySelector('[data-a=close]').addEventListener('click', clearOverlay);
        if (v !== MAPV) ovEl.querySelector('[data-a=zoom]').addEventListener('click', function () { fitTo(v); });
        ovEl.querySelector('[data-a=op]').addEventListener('input', function (e) {
            OV.opacity = +e.target.value;
            if (map.getLayer('gv-ov')) map.setPaintProperty('gv-ov', 'raster-opacity', OV.opacity);
            if (OV.tiles) TL.setOpacity(OV.opacity);
        });
        var play = ovEl.querySelector('[data-a=play]'), seek = ovEl.querySelector('[data-a=seek]');
        var hl = ovEl.querySelector('[data-a=hl]');
        if (hl) hl.addEventListener('change', function () { OV.hl = hl.checked; hlApply(); });
        hlApply();
        if (play && OV.tiles) {
            // tiles: the slider counts months of the shared calendar
            var dEl = ovEl.querySelector('[data-a=date]');
            seek.step = 1;
            TL.on.frame = function (f, label, held) {
                if (!ovEl.contains(seek)) return;
                seek.min = TL.first(); seek.max = TL.last(); seek.value = f;
                // held: the satellite has no image this month; the month before is on screen.
                // The pass's own date where the tiles know it (NISAR): one, or the range on screen.
                var ds = TL.dates(f).map(function (d) { return +d.slice(8, 10) + ' ' + MON[+d.slice(5, 7) - 1] + ' ' + d.slice(0, 4); });
                var t = label + (held ? ' (no image)' : '') +
                    (ds.length ? ' · ' + (held ? 'showing ' : '') + (ds.length > 1 ? ds[0] + ' – ' + ds[ds.length - 1] : ds[0]) : '');
                if (dEl) { dEl.textContent = t; dEl.style.color = held ? '#b26a00' : ''; }
                if (ovDate) ovDate.getElement().textContent = t;
                hlMonth(TL.ym(f));
            };
            TL.on.state = function () {
                if (!ovEl.contains(play)) return;
                play.textContent = TL.playing() ? '❚❚' : '▶';
                seek.min = TL.first(); seek.max = TL.last();
                // the look-direction toggle shows only where the view is seen both ways
                var row = ovEl.querySelector('[data-a=altrow]');
                if (row) {
                    row.style.display = TL.hasAlt() ? '' : 'none';
                    row.querySelector('[data-a=dir]').textContent =
                        TL.dirs().map(function (d) { return d === 'a' ? 'ascending' : 'descending'; }).join(' + ');
                }
            };
            var skipEl = ovEl.querySelector('[data-a=skip]');
            if (skipEl) skipEl.addEventListener('change', function () { OV.skip = skipEl.checked; TL.setSkip(OV.skip); });
            TL.setSkip(OV.skip);
            var senEl = ovEl.querySelector('[data-a=sensor]');
            if (senEl) senEl.addEventListener('change', function () { OV.sensor = senEl.value; showTimelapse(); });
            var altEl = ovEl.querySelector('[data-a=alt]');
            if (altEl) altEl.addEventListener('change', function () { TL.setAlt(altEl.checked); });
            play.addEventListener('click', function () { TL.play(!TL.playing()); });
            seek.addEventListener('input', function () { TL.play(false); TL.go(+seek.value); });
            TL.on.state(); TL.on.frame(TL.frame(), TL.label(), TL.held());
        } else if (play) {
            play.addEventListener('click', function () {
                var vid = ovVideo(); if (!vid) return;
                if (vid.paused) { vid.play(); } else { vid.pause(); }
            });
            seek.addEventListener('input', function () {
                var vid = ovVideo(); if (!vid || !vid.duration) return;
                vid.pause(); vid.currentTime = (+seek.value) * vid.duration;
                map.triggerRepaint();
            });
            // the video element exists once the source has loaded it
            (function hook(tries) {
                var vid = ovVideo();
                if (!vid) { if (tries < 50 && OV.product === 'video') setTimeout(function () { hook(tries + 1); }, 200); return; }
                vid.muted = true; vid.loop = true;
                var p = vid.play(); if (p && p.catch) p.catch(function () {});
                function upd() {
                    if (!ovEl.contains(play)) return;
                    play.textContent = vid.paused ? '▶' : '❚❚';
                    if (vid.duration && !vid.paused) seek.value = vid.currentTime / vid.duration;
                }
                vid.addEventListener('timeupdate', upd); vid.addEventListener('play', upd); vid.addEventListener('pause', upd);
                if (v.georef.months) {
                    var tok = ++frameTok, dateEl = ovEl.querySelector('[data-a=date]');
                    followMonths(v, vid, function () { return tok === frameTok && ovVideo() === vid; }, function (s) {
                        if (dateEl) dateEl.textContent = s;
                        if (ovDate) ovDate.getElement().textContent = s;
                        hlMonth(ymOfLabel(s));
                    });
                }
                // MapLibre's video source (5.5 VideoSource.prepare) copies a
                // frame to its texture only while the video plays, so a seek
                // while paused left the old frame on the map: copy the frame
                // the seek landed on ourselves, the same way prepare() does.
                vid.addEventListener('seeked', function () {
                    if (!vid.paused) return;
                    var src = map.getSource('gv-ov');
                    try {
                        if (src && src.texture && src.getVideo && src.getVideo() === vid) {
                            var gl = map.painter.context.gl;
                            src.texture.bind(gl.LINEAR, gl.CLAMP_TO_EDGE);
                            gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, vid);
                        }
                    } catch (e) { /* internals changed: the frame updates on the next play */ }
                    map.triggerRepaint();
                });
                upd();
            })(0);
        }
    }
    // The menu a footprint's edge or corner opens: the map timelapse there, or
    // one of the video's still products. (Hig, 2026-11-29: the single videos
    // gave way to the map timelapse; the products stay, reached from here.)
    function menu(ids, lngLat) {
        ids = ids.filter(function (i) { return byId[i] && byId[i].georef; });
        if (!ids.length) return;
        var box = document.createElement('div');
        box.className = 'gv-pop';
        // each video shown, then the similar ones it stands for
        var rows = [];
        ids.forEach(function (id) {
            rows.push({ id: id });
            hiddenBy(id).forEach(function (h, i) { rows.push({ id: h.id, sim: true, first: i === 0 }); });
        });
        box.innerHTML = rows.map(function (r) {
            var id = r.id, v = byId[id], span = monthSpan(v);
            return (r.first ? '<div class="gv-sim rt-sub" title="Videos of nearly the same frame that end earlier or have fewer months; left off the map">Similar framing, not drawn on the map:</div>' : '') +
                '<div class="gv-menu' + (r.sim ? ' gv-menu-sim' : '') + '"><b>' + esc(v.caption || v.kind_label) + '</b>' +
                '<div class="rt-sub">' + esc(v.kind_label) + (v.date ? ' · ' + esc(v.date) : '') + (span ? ' · ' + span : '') + '</div>' +
                '<div class="gv-ovb">' + [{ id: 'video', label: '▶ Timelapse', title: 'Play the map timelapse here, this video\'s look direction on top' }].concat(v.georef.products).map(function (o) {
                    return '<button type="button" data-v="' + id + '" data-p="' + o.id + '" title="' + esc(o.title || '') + '">' + esc(o.label) + '</button>';
                }).join('') + '</div></div>';
        }).join('');
        var pop = new maplibregl.Popup({ maxWidth: '360px' }).setLngLat(lngLat).setDOMContent(box).addTo(map);
        Array.prototype.forEach.call(box.querySelectorAll('[data-p]'), function (b) {
            b.addEventListener('click', function () {
                var id = +b.getAttribute('data-v'), p = b.getAttribute('data-p');
                pop.remove();
                if (p === 'video') playHere(id);
                else showOverlay(id, p, true);
            });
        });
        window.LSTools.popup.show(pop);
    }
    function load() {
        return fetch(API + 'api/videos/').then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        }).then(function (d) {
            var was = {};
            Object.keys(byId).forEach(function (k) { was[k] = byId[k].state; });
            D = d; byId = {};
            d.videos.forEach(function (v) { byId[v.id] = v; });
            redraw();
            // A video that was still being copied here has arrived (or
            // failed): show it in the popup that was waiting for it.
            if (shown && byId[shown.id] && was[shown.id] === 'archiving' && byId[shown.id].state !== 'archiving') {
                open(shown.ids, shown.lngLat, shown.id);
            }
            watch();
            return d;
        }).catch(function (e) { console.error('videos failed to load:', e); });
    }

    // While any video is still being copied here (a Planet story being
    // archived, a Drive link being fetched), ask again every few seconds, so
    // it becomes playable without a reload. Gives up after ten minutes.
    var shown = null, watchT = null, watchUntil = 0;
    function watch() {
        var pending = D.videos.some(function (v) { return v.state === 'archiving'; });
        if (!pending) { watchUntil = 0; return; }
        if (!watchUntil) watchUntil = Date.now() + 600000;
        if (watchT || Date.now() > watchUntil) return;
        watchT = setTimeout(function () { watchT = null; load(); }, 4000);
    }

    // ------------------------------------------------------------------
    // Playing one
    // ------------------------------------------------------------------
    function player(v) {
        var h = '<div class="gv-pop"><b>' + esc(v.caption || v.kind_label) + '</b>' +
            '<div class="rt-sub">' + esc(v.kind_label) + (v.date ? ' · ' + esc(v.date) : '') + '</div>';
        if (v.media === 'video') {
            var dated = v.georef && v.georef.months;
            h += (dated ? '<div class="gv-vwrap">' : '') +
                '<video src="' + esc(v.src) + '" controls loop muted autoplay playsinline></video>' +
                (dated ? '<span class="gv-date-map"></span></div>' : '');
        } else if (v.media === 'image') {
            h += '<img src="' + esc(v.src) + '" alt="">';
        } else if (v.state === 'comparison') {
            h += '<div class="rt-sub">A before/after comparison, which Planet does not offer as a file.</div>';
        } else if (v.state === 'failed') {
            h += '<div class="rt-sub" style="color:#b71c1c">The video could not be copied here: ' + esc(v.error) +
                ' Delete this entry and link it again.</div>';
        } else {
            h += '<div class="rt-sub">The video is being copied here; it will appear in this box when it is ready.</div>';
        }
        if (v.georef && v.media === 'video') {
            h += '<div class="gv-ovb"><span class="rt-sub">On the map:</span>' +
                [{ id: 'video', label: '▶ Timelapse' }].concat(v.georef.products).map(function (o) {
                    return '<button type="button" class="gv-onmap" data-v="' + v.id + '" data-p="' + o.id + '" title="' + esc(o.title || 'Play it in place on the map') + '">' + esc(o.label) + '</button>';
                }).join('') + '</div>';
        }
        if (v.link) h += '<div><a href="' + esc(v.link) + '" target="_blank" rel="noopener">Open on planet.com</a></div>';
        h += '<div class="rt-sub">Shows: ' + v.segments.map(function (s) {
            return esc(s.name || ('line ' + s.line_id)) + ' (' + (s.length_m / 1000).toFixed(1) + ' km)';
        }).join(', ') + '</div>';
        if (CFG.editor) h += '<div><button type="button" class="gv-edit" data-v="' + v.id + '">Edit segments or details</button></div>';
        return h + '</div>';
    }
    function open(ids, lngLat, first) {
        ids = [].concat(ids).filter(function (i) { return byId[i]; });
        if (!ids.length) return;
        var box = document.createElement('div');
        function show(id) {
            if (shown) shown.id = id;
            var tabs = ids.length > 1 ? '<div class="gv-tabs">' + ids.map(function (i) {
                return '<button type="button" data-t="' + i + '"' + (i === id ? ' class="on"' : '') + '>' +
                    esc((byId[i].caption || byId[i].kind_label).slice(0, 28)) + '</button>';
            }).join('') + '</div>' : '';
            box.innerHTML = tabs + player(byId[id]);
            var bv = box.querySelector('.gv-vwrap video'), bd = box.querySelector('.gv-vwrap .gv-date-map');
            if (bv && bd) {
                var seen = false;           // runs until this video leaves the page (tab change, popup closed)
                followMonths(byId[id], bv, function () { if (bv.isConnected) seen = true; return !seen || bv.isConnected; },
                             function (s) { bd.textContent = s; });
            }
            Array.prototype.forEach.call(box.querySelectorAll('[data-t]'), function (b) {
                b.addEventListener('click', function () { show(+b.getAttribute('data-t')); });
            });
            Array.prototype.forEach.call(box.querySelectorAll('.gv-onmap'), function (b) {
                b.addEventListener('click', function () {
                    window.LSTools.popup.close();
                    var p = b.getAttribute('data-p');
                    if (p === 'video') playHere(+b.getAttribute('data-v'));
                    else showOverlay(+b.getAttribute('data-v'), p, true);
                });
            });
            var ed = box.querySelector('.gv-edit');
            if (ed) ed.addEventListener('click', function () { window.LSTools.popup.close(); start(id); });
        }
        if (!lngLat) { var m = byId[ids[0]].segments[0].mid; lngLat = { lng: m[0], lat: m[1] }; }
        var me = shown = { ids: ids, lngLat: lngLat, id: null };
        show(first != null && ids.indexOf(first) >= 0 ? first : ids[0]);
        var pop = new maplibregl.Popup({ maxWidth: '440px' }).setLngLat(lngLat).setDOMContent(box).addTo(map);
        pop.on('close', function () { if (shown === me) shown = null; });
        window.LSTools.popup.show(pop);
    }

    // ------------------------------------------------------------------
    // The editor's panel: one video, and the segments it shows
    // ------------------------------------------------------------------
    function kind() {
        var id = S.editId ? byId[S.editId].kind : el.kind.value;
        return D.kinds.filter(function (k) { return k.id === id; })[0] || { upload: false };
    }
    function sync() {
        if (!el.panel) return;
        el.panel.style.display = S.open ? '' : 'none';
        if (!S.open) return;
        var editing = S.editId != null, k = kind();
        el.title.textContent = editing ? 'Video #' + S.editId + ' (' + byId[S.editId].kind_label + ')' : 'Link a video to the network';
        el.kindRow.style.display = editing ? 'none' : '';
        el.urlRow.style.display = (!editing && !k.upload) ? '' : 'none';
        el.fileRow.style.display = (!editing && k.upload) ? '' : 'none';
        el.del.style.display = editing ? '' : 'none';
        el.segs.innerHTML = S.picks.length
            ? S.picks.map(function (p, i) {
                return '<div class="gv-seg"><span>' + esc(p.name || 'flow line') + ' · ' + (p.length_m / 1000).toFixed(1) +
                    ' km</span><button type="button" data-i="' + i + '" title="Remove this segment">×</button></div>';
            }).join('')
            : '<div class="rt-none">No segment chosen yet.</div>';
        Array.prototype.forEach.call(el.segs.querySelectorAll('button'), function (b) {
            b.addEventListener('click', function () { S.picks.splice(+b.getAttribute('data-i'), 1); sync(); redraw(); });
        });
    }
    function segmentAt(lngLat) {
        return fetch(API + 'api/segment/?lon=' + lngLat.lng.toFixed(6) + '&lat=' + lngLat.lat.toFixed(6))
            .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || 'HTTP ' + r.status); return d; }); });
    }
    function onPickClick(e) {
        if (!S.open) return;
        segmentAt(e.lngLat).then(function (s) {
            var at = -1;
            S.picks.forEach(function (p, i) { if (p.key === s.key) at = i; });
            if (at >= 0) { S.picks.splice(at, 1); say('Removed ' + (s.name || 'that segment') + '.'); }
            else { S.picks.push(s); say('Added ' + (s.name || 'a segment') + ', ' + (s.length_m / 1000).toFixed(1) + ' km between junctions.'); }
            sync(); redraw();
        }).catch(function (err) { say(err.message + '. Click on a flow line.', true); });
    }
    function start(id) {
        if (!CFG.editor || !el.panel) return;
        if (!window.LSTools.claim('glvideo')) return;
        if (GL.tab() === 'flow') GL.showTab('retreat', true);
        S.open = true; S.editId = id || null; S.picks = [];
        el.url.value = ''; el.file.value = ''; el.drive.value = ''; el.cap.value = ''; el.date.value = '';
        el.del.textContent = 'Delete video'; el.del.dataset.sure = '';
        say('Click each segment of the network this video shows; click one again to remove it. Esc cancels.');
        if (id) {
            var v = byId[id];
            el.cap.value = v.caption; el.date.value = v.date;
            // the stored segments, with their geometry, from the anchors
            Promise.all(v.segments.map(function (s) { return segmentAt({ lng: s.anchor[0], lat: s.anchor[1] }); }))
                .then(function (segs) { if (S.editId === id) { S.picks = segs; sync(); redraw(); } })
                .catch(function (e) { say(e.message, true); });
        }
        window.LSTools.cursor.set('tool', 'crosshair');
        sync(); redraw();
    }
    function stop() {
        if (!S.open) return;
        S.open = false; S.editId = null; S.picks = [];
        window.LSTools.cursor.clear('tool');
        window.LSTools.release('glvideo');
        sync(); redraw();
    }
    function send(fd) {
        return fetch(API + 'api/videos/save/', { method: 'POST', headers: { 'X-CSRFToken': CFG.csrf }, body: fd })
            .then(function (r) {
                return r.json().catch(function () { throw new Error('HTTP ' + r.status + ' (signed in? file too large?)'); })
                    .then(function (d) { if (!r.ok || d.error) throw new Error(d.error || ('HTTP ' + r.status)); return d; });
            });
    }
    function changed() {
        return load().then(function () { if (window.GLNetwork && window.GLNetwork.refresh) window.GLNetwork.refresh(); });
    }
    function save() {
        if (!S.picks.length) { say('Choose at least one segment: click a flow line on the map.', true); return; }
        var fd = new FormData(), k = kind();
        if (S.editId) fd.append('id', S.editId);
        else {
            fd.append('kind', el.kind.value);
            if (k.upload) {
                if (el.file.files.length) fd.append('file', el.file.files[0]);
                else if (el.drive.value.trim()) fd.append('url', el.drive.value.trim());
                else { say('Choose the video file, or paste its Google Drive share link.', true); return; }
            } else fd.append('url', el.url.value.trim());
        }
        fd.append('caption', el.cap.value.trim());
        fd.append('date', el.date.value.trim());
        fd.append('points', JSON.stringify(S.picks.map(function (p) { return p.anchor; })));
        el.save.disabled = true;
        say(k.upload && !S.editId ? 'Uploading…' : 'Saving…');
        send(fd).then(function (d) {
            el.save.disabled = false;
            var id = d.id;
            stop();
            return changed().then(function () { open(id); });
        }).catch(function (e) { el.save.disabled = false; say(e.message, true); });
    }
    function del() {
        if (!S.editId) return;
        if (!el.del.dataset.sure) {                 // two presses, no browser dialog
            el.del.dataset.sure = '1'; el.del.textContent = 'Press again to delete for good';
            return;
        }
        var fd = new FormData();
        fd.append('id', S.editId); fd.append('delete', '1');
        send(fd).then(function () { stop(); return changed(); }).catch(function (e) { say(e.message, true); });
    }
    function wireEditor() {
        ['panel', 'title', 'kind', 'kindRow', 'url', 'urlRow', 'file', 'drive', 'fileRow', 'cap', 'date', 'segs', 'msg', 'save', 'cancel', 'del']
            .forEach(function (k) { el[k] = $('nv-' + k); });
        window.LSTools.hold({ id: 'glvideo', onRelease: stop, cancel: stop });
        window.LSTools.clicks.register({ id: 'gl-video-pick', kind: 'action', holders: ['glvideo'],
                                         handler: function (f, e) { onPickClick(e); } });
        el.kind.addEventListener('change', sync);
        el.save.addEventListener('click', save);
        el.cancel.addEventListener('click', stop);
        el.del.addEventListener('click', del);
        Array.prototype.forEach.call(document.querySelectorAll('.nv-open'), function (b) {
            b.addEventListener('click', function () { start(null); });
        });
    }

    function init(gl) {
        GL = gl; map = gl.map; CFG = gl.CFG;
        if (window.GLTiles) {
            TL = TLS = window.GLTiles.create(map, { base: '/glaciers/timelapse/', before: beforeVector });
            TLN = window.GLTiles.create(map, { base: '/glaciers/timelapse/nisar/', before: beforeVector, id: 'tn-' });
            TLN.setRate(4);                 // Hig, 2026-11-29: 4 frames a second for the NISAR timelapse
            TLN.ready.then(function () { mapBtn(); });
        }
        (GL.layerHooks = GL.layerHooks || []).push(addLayers);
        GL.onTab(function () { if (S.open && GL.tab() === 'flow') stop(); applyVis(); ovPanel(); });
        window.LSTools.clicks.register({
            id: 'gl-video', kind: 'reference', layers: ['gv-pt'], priority: 50,
            handler: function (f, e, hits) {
                var ids = [];
                (hits || []).forEach(function (h) { if (ids.indexOf(h.properties.video_id) < 0) ids.push(h.properties.video_id); });
                open(ids, e.lngLat);
            }
        });
        // a footprint's edge or corner dot; below the segment markers (50),
        // above the network's own lines (40)
        window.LSTools.clicks.register({
            id: 'gl-video-foot', kind: 'reference', layers: ['gv-corner', 'gv-foot-hit'], priority: 45,
            handler: function (f, e, hits) {
                var ids = [];
                (hits || []).forEach(function (h) { if (ids.indexOf(h.properties.video_id) < 0) ids.push(h.properties.video_id); });
                menu(ids, e.lngLat);
            }
        });
        if (CFG.editor && $('nv-panel')) wireEditor();
        var listed = load();
        Promise.all([TLS && TLS.ready, TLN && TLN.ready, listed]).then(function () { known = true; mapBtn(); });
        if (window.GLCreate) window.GLCreate.init({ GL: GL, map: map, onChange: mapBtn, onPlay: playJob,
                                                    onDone: function () { return TLS ? TLS.reload() : Promise.resolve(false); } });
        listed.then(function (d) {
            if (d && el.kind) {
                el.kind.innerHTML = d.kinds.map(function (k) { return '<option value="' + k.id + '">' + esc(k.label) + '</option>'; }).join('');
            }
            if (map.isStyleLoaded()) addLayers();
            mapBtn();
            if (TL) TL.ready.then(mapBtn);
        });
    }

    // Play one video from elsewhere on the page (the distance plot's video
    // boxes and list, a face's popup): a placed video's ground plays in the
    // map timelapse, from `month` ('YYYY-MM', a face's) where given; an
    // unplaced one in a popup box.
    function show(id, lngLat, month) {
        var v = byId[id];
        if (!v) return;
        if (v.georef && v.media === 'video') { window.LSTools.popup.close(); playHere(id, month); }
        else open(id, lngLat);
    }
    // The map timelapse over a placed video's ground (Hig, 2026-11-29: one
    // playback tool, not a player per video): the view fitted to it,
    // Sentinel-1, its look direction on top where the place is seen both
    // ways. Where the server has no tiles (production until the tiles are
    // switched on there) the single video plays as before.
    function sceneOf(v) {
        if (v.georef.build) return v.georef.build;
        return 'v' + (v.src || '').split('/').pop().replace(/\.[^.]+$/, '');
    }
    // The same over a build that is no video's (gl_create.js: a job of the
    // queue). Its tiles may be newer than the manifest in hand: read it again
    // then. Resolves false, and plays nothing, where they are still not there.
    function playJob(j) {
        function there() { return !!(TLS && TLS.M) && (j.builds || []).some(function (n) { return TLS.has(n); }); }
        if (!TLS) return Promise.resolve(false);
        return (there() ? Promise.resolve(true) : TLS.reload()).then(function () {
            if (!there()) return false;
            playArea(j.frame.bounds);
            return true;
        });
    }
    function playArea(q) {
        var done = false;
        function go() {
            if (done) return;
            done = true;
            OV.sensor = 's1';
            if (TLS && TLS.M) showTimelapse();
        }
        map.once('moveend', go);
        setTimeout(go, 1200);
        map.fitBounds([[q[0], q[1]], [q[2], q[3]]], { padding: 30, duration: 800 });
    }
    function playHere(id, month) {
        var v = byId[id];
        if (!v || !v.georef) return;
        if (!(TLS && TLS.M && tiled(v))) return showOverlay(id, 'video', true);
        var n = sceneOf(v), alt = false;
        Object.keys(TLS.M.tiles).some(function (k) {
            var t = TLS.M.tiles[k];
            if (t.scenes.indexOf(n) >= 0 && t.alt) { alt = true; return true; }
            return false;
        });
        var done = false;
        function go() {
            if (done) return;
            done = true;
            OV.sensor = 's1';
            if (TLS.alt() !== alt) TLS.setAlt(alt);
            showTimelapse();
            if (month) { TL.play(false); TL.go(TL.frameOf(month)); }
        }
        // after the view has moved; a view already in place may not fire moveend
        map.once('moveend', go);
        setTimeout(go, 900);
        fitTo(v);
    }

    return { init: init, open: open, show: show, reload: load, overlay: showOverlay, clearOverlay: clearOverlay,
             applyVis: function () { if (map && GL) applyVis(); } };
})();
