/* bracket.js — "Bracket in time": find the latest image WITHOUT a feature and the earliest image WITH it,
 * across Landsat (1972 on) and Sentinel-2 (2015 on). Global `window.LSBracket`.
 *
 * A person does the judging. The panel shows one candidate scene as a false-colour chip between
 * the two current bounds, the editor answers on a five-step scale from "definitely not there" to
 * "definitely there", and the open interval halves (inventory/bracket.py serves the scene list
 * and the chips). Definite answers fix the bracket; "probably" answers steer the search and are
 * reported as the likely pair beside the definite one. "Ice detail" redraws the chips in grey
 * with the whole scale spent on snow and ice, for relief and shadow in near-white.
 *
 * An automatic pass runs first (inventory/bracket_survey.py): it reads a sample of every year and
 * scores each scene's clarity against a cloud-free reference. Clear scenes are then offered before
 * unclear ones, so the confusing cases come only at the end, when the interval is already short.
 * Each time the interval narrows, the scenes inside it are scored too. The pass also lists up to
 * three gaps where it saw a darkening; that detector is weak, so they are links to look at and
 * the search never acts on them. Until a scene has a score, its scene cloud cover nudges the
 * order instead (Landsat's cloud flag calls clean glacier ice cloud, so nothing is rejected on it).
 *
 * Sentinel-1 radar (2014 on, inventory/sentinel1.py) is in the same list: never cloudy, usable in
 * winter, drawn in fixed colours. Scenes of different orbits are not comparable; the orbit is shown.
 *
 * Debris on a glacier moves. Clicking a chip where the debris is seen records "it was here on
 * this date"; chips for earlier dates are then framed on the stretch between the point the
 * search started from and that mark, which is where the debris has to be.
 *
 * trace_rasters.js opens this from the Traced imagery section and passes
 *   map, API_BASE, onAdded(json)   (onAdded: a row was created; show it and follow its bake).
 * Needs ls_float.js. All clicks here are inside the panel, so nothing is registered with LSTools.
 */
(function () {
    'use strict';

    var S2 = 'sentinel-2-l1c';
    var S1 = 'sentinel-1-rtc';       // radar: no cloud, no season, but only comparable within one orbit
    var HALVES = [750, 1500, 3000, 6000, 12000];
    var SEASONS = [
        ['0615', '1005', 'Jun 15 – Oct 5 (least snow)'],
        ['0501', '1031', 'May – Oct'],
        ['0101', '1231', 'All year']
    ];
    var CHIP_MIN = 260;      // a chip never gets smaller than this; it grows with the panel
    // The certainty scale. Definite answers bound the event for good; "probably" answers steer
    // the search and are reported as the likely pair beside the definite one.
    var SCALE = [
        ['no',   'Definitely not there', '#2166ac', '#fff'],
        ['pno',  'Probably not',         '#92c5de', '#000'],
        ['cant', 'Can\'t tell',          '#eee',    '#000'],
        ['pyes', 'Probably there',       '#f4a582', '#000'],
        ['yes',  'Definitely there',     '#b2182b', '#fff']
    ];
    var STORE = 'ls_bracket_v1';
    var RECORD_START = '1972-07-01';      // the first Landsat
    // A year estimate -> the range to start in: a year either side for a recent
    // event, wider the older it is, because old estimates are rougher and old
    // scenes are fewer (1 yr now, 2 at 8 years back, 4 at 24, 6 at 40).
    function yearRange(y) {
        var now = new Date().getFullYear();
        var half = Math.max(1, Math.round(1 + (now - y) / 8));
        var a = (y - half) + '-01-01', b = (y + half) + '-12-31', today = new Date().toISOString().slice(0, 10);
        return [a < RECORD_START ? RECORD_START : a, b > today ? today : b];
    }

    window.LSBracket = { init: function (ctx) {
        var map = ctx.map, API_BASE = ctx.API_BASE, onAdded = ctx.onAdded;

        var st = { pt: null, half: 3000, season: 0, scenes: [], lo: null, hi: null,
                   cur: null, marks: [], history: [], start: '', end: '',
                   queue: [], survey: null, hints: [], refined: {}, run: 0,
                   flo: null, fhi: null, contra: false, mode: 'colour', record: null, sources: 'both',
                   show: null, prev: null, frame: null, tlYears: {} };
        var Q_CLEAR = 0.6, Q_FAIR = 0.4;
        var panel = null, fp = null, el = {};
        var chipCache = {};      // url -> {state:'pending'|'ok'|'err', url, valid, error, waiters:[]}

        // ---- small helpers ------------------------------------------------------
        function mk(tag, css, text) {
            var e = document.createElement(tag);
            if (css) e.style.cssText = css;
            if (text != null) e.textContent = text;
            return e;
        }
        function btn(text, title, fn) {
            var b = mk('button', 'font-size:12px;padding:3px 9px;border:1px solid #bbb;border-radius:3px;background:#fff;cursor:pointer;', text);
            b.type = 'button'; if (title) b.title = title;
            b.addEventListener('click', fn);
            return b;
        }
        function days(a, b) { return Math.round((Date.parse(b) - Date.parse(a)) / 864e5); }
        function sensor(s) {
            if (s.c === S2) return 'Sentinel-2';
            if (s.c === S1) return 'Sentinel-1 radar' + (s.o ? ' · orbit ' + s.o : '');
            var n = (s.p || '').split('-').pop();
            return 'Landsat ' + n + (s.c === 'landsat-c2-l1' ? ' MSS (60 m)' : '');
        }
        function sourceOK(s) {
            return st.sources === 'both' || (st.sources === 'radar') === (s.c === S1);
        }
        // Eligible to be offered: of a chosen source, and (optical only) in the
        // chosen months. Radar has no season: it works in the dark and through
        // dry snow, which is much of why it is here.
        function inSeason(s) {
            if (!sourceOK(s)) return false;
            if (s.c === S1) return true;
            var md = s.d.slice(5, 7) + s.d.slice(8, 10), w = SEASONS[st.season];
            return md >= w[0] && md <= w[1];
        }
        function span(lo, hi) {
            var n = days(lo, hi);
            return n > 730 ? (n / 365.25).toFixed(1) + ' years' : n + ' days';
        }

        // ---- which scene next ---------------------------------------------------
        // Unjudged scenes strictly inside the open interval.
        // The season is a filter, not a preference: a summer search offers
        // summer scenes only, and going to "All year" is a step the editor takes
        // (the select, or the button that appears when summer runs out).
        function pool() {
            return st.scenes.filter(function (s) {
                return !s.label && inSeason(s) && (!st.lo || s.d > st.lo.d) && (!st.hi || s.d < st.hi.d);
            });
        }
        // unjudged scenes of the rest of the year, between the widest pair there is
        function offSeason() {
            var a = st.flo || st.lo, b = st.fhi || st.hi;
            if (!a || !b) return [];
            return st.scenes.filter(function (s) { return !s.label && sourceOK(s) && !inSeason(s) && s.d > a.d && s.d < b.d; });
        }
        function cloud(s) { return s.cc == null ? 50 : s.cc; }
        // 0 clear, 1 fair, 2 not scored yet, 3 scored and poor
        // A radar scene is never cloudy, so it ranks with the clear ones; it is
        // given a little doubt so that a clear optical scene of about the same
        // date, which is easier to read, is asked first.
        function tier(s) { return s.c === S1 ? 0 : (s.q == null ? 2 : (s.q >= Q_CLEAR ? 0 : (s.q >= Q_FAIR ? 1 : 3))); }
        function grade(s) { return s.c === S1 ? 'no cloud' : (s.q == null ? '' : ['clear', 'fair', '', 'unclear'][tier(s)]); }
        function doubt(s) { return s.c === S1 ? 0.2 : (s.q == null ? 0.3 * cloud(s) / 100 : 0.5 * (1 - Math.max(s.q, 0))); }
        function pick(lo, hi) {
            var all = st.scenes.filter(function (s) {
                return !s.label && inSeason(s) && (!lo || s.d > lo.d) && (!hi || s.d < hi.d);
            });
            if (!all.length) return null;
            // the best tier that has anything; among unscored scenes, a lit one
            var best = Math.min.apply(null, all.map(tier));
            var p = all.filter(function (s) { return tier(s) === best; });
            if (best >= 2) {
                var lit = p.filter(function (s) { return s.sun == null || s.sun >= 12; });
                if (lit.length) p = lit;
            }
            // One side still open: aim at that end of the range the editor gave.
            // If the answers have already reached it (not there at the late end,
            // or already there at the early end) the event is outside the range,
            // so keep going: a year past the last answer, then twice as far each
            // time, to the end of the record. The scene list is always the whole
            // record; the range only says where to start.
            if (!hi || !lo) {
                var YEAR = 365.25 * 864e5, t, w = YEAR;
                if (!hi) {
                    t = Date.parse(st.end);
                    if (lo && Date.parse(lo.d) > t - 30 * 864e5) { w = Math.max(YEAR, 2 * (Date.parse(lo.d) - t)); t = Date.parse(lo.d) + w; }
                } else {
                    t = Date.parse(st.start);
                    if (hi && Date.parse(hi.d) < t + 30 * 864e5) { w = Math.max(YEAR, 2 * (t - Date.parse(hi.d))); t = Date.parse(hi.d) - w; }
                }
                // Years from the target, plus what a worse scene costs in years:
                // a clear scene three years off is a better question than a
                // fair one at the target (1988-91 has almost nothing clear in
                // Alaska, and aiming at it cost eight "can't tell"s in a row).
                var COST = [0, 3, 5, 10], pickT = null, pickS = Infinity;
                all.forEach(function (s) {
                    var tr = tier(s);
                    var sc2 = Math.abs(Date.parse(s.d) - t) / YEAR + COST[tr] + doubt(s);
                    if (sc2 < pickS) { pickS = sc2; pickT = s; }
                });
                return pickT;
            }
            var t0 = Date.parse(lo.d), t1 = Date.parse(hi.d), mid = (t0 + t1) / 2, w = Math.max(t1 - t0, 1);
            var best = null, bs = Infinity;
            p.forEach(function (s) {
                var sc = Math.abs(Date.parse(s.d) - mid) / w + doubt(s);
                if (sc < bs) { bs = sc; best = s; }
            });
            return best;
        }

        // ---- where a chip looks -------------------------------------------------
        var M_LAT = 111320;
        function mLon(lat) { return 111320 * Math.cos(lat * Math.PI / 180); }
        function viewFor(s) {
            var v = { lat: st.pt.lat, lon: st.pt.lon, half: st.half };
            if (!st.marks.length) return v;
            var ms = st.marks.slice().sort(function (a, b) { return a.d < b.d ? -1 : 1; });
            var m = ms[ms.length - 1];
            for (var i = 0; i < ms.length; i++) if (ms[i].d >= s.d) { m = ms[i]; break; }
            var dx = (m.lon - st.pt.lon) * mLon(st.pt.lat), dy = (m.lat - st.pt.lat) * M_LAT;
            var need = Math.sqrt(dx * dx + dy * dy) / 2 + 0.5 * st.half;
            while (v.half < need && v.half < 12000) v.half *= 2;
            v.lat = +((st.pt.lat + m.lat) / 2).toFixed(4);
            v.lon = +((st.pt.lon + m.lon) / 2).toFixed(4);
            return v;
        }
        // VV and VH are radar-only renderings: an optical scene stays in colour
        function chipMode(s) {
            var m = st.mode;
            if ((m === 'vv' || m === 'vh') && s.c !== S1) m = 'colour';
            return m !== 'colour' ? '&m=' + m : '';
        }
        function chipUrl(s, v) {
            return API_BASE + 'api/bracket/chip/?c=' + encodeURIComponent(s.c) + '&s=' + encodeURIComponent(s.s) +
                   '&lat=' + v.lat + '&lon=' + v.lon + '&half=' + v.half + chipMode(s);
        }
        // The server answers 202 until its background read has finished.
        function loadChip(url, cb) {
            var c = chipCache[url];
            if (c) { if (c.state === 'pending') { if (cb) c.waiters.push(cb); } else if (cb) cb(c); return; }
            c = chipCache[url] = { state: 'pending', waiters: cb ? [cb] : [] };
            var tries = 0;
            function done(state, extra) {
                c.state = state; for (var k in extra) c[k] = extra[k];
                var w = c.waiters; c.waiters = [];
                w.forEach(function (f) { f(c); });
            }
            (function ask() {
                fetch(url).then(function (res) {
                    if (res.status === 202) {
                        if (++tries > 90) return done('err', { error: 'timed out' });
                        return void setTimeout(ask, 1300);
                    }
                    if (!res.ok) {
                        return res.json().then(function (j) { done('err', { error: j.error || 'failed' }); },
                                               function () { done('err', { error: 'failed' }); });
                    }
                    var valid = parseFloat(res.headers.get('X-Chip-Valid'));
                    return res.blob().then(function (b) {
                        done('ok', { url: URL.createObjectURL(b), valid: isNaN(valid) ? 1 : valid });
                    });
                }).catch(function () { done('err', { error: 'network error' }); });
            })();
        }

        // ---- a card: one scene's chip with its marks ----------------------------
        function fillCard(card, s, opts) {
            opts = opts || {};
            card.head.textContent = opts.title;
            card.box.innerHTML = '';
            card.foot.innerHTML = '';
            card.sub.textContent = '';
            card.date.textContent = s ? s.d : '';
            if (!s) {
                card.showing = null;
                card.box.appendChild(mk('div', 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#999;font-size:12px;text-align:center;padding:12px;', opts.empty || ''));
                return;
            }
            card.sub.textContent = sensor(s) + (grade(s) ? ' · ' + grade(s) : (s.cc != null ? ' · scene cloud ' + s.cc + '%' : ''));
            card.sub.title = s.s + (s.q != null ? ' · clarity ' + s.q.toFixed(2) : '');
            card.showing = s;
            var v = opts.view || viewFor(s), url = chipUrl(s, v);
            var wait = mk('div', 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#1a73e8;font-size:12px;', 'reading the scene…');
            card.box.appendChild(wait);
            loadChip(url, function (c) {
                if (card.showing !== s || !card.box.contains(wait)) return;
                card.box.innerHTML = '';
                if (c.state !== 'ok') {
                    card.box.appendChild(mk('div', 'position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#c00;font-size:12px;text-align:center;padding:12px;', 'Could not read this scene: ' + c.error));
                    if (opts.onBlank) setTimeout(function () { opts.onBlank(s, 'unreadable'); }, 0);
                    return;
                }
                // off the swath edge, or a Landsat 7 gap: nothing to judge
                if (c.valid < 0.5 && opts.onBlank) { setTimeout(function () { opts.onBlank(s, 'mostly outside the scene'); }, 0); return; }
                var img = mk('img', 'position:absolute;inset:0;width:100%;height:100%;image-rendering:pixelated;' + (opts.markable ? 'cursor:crosshair;' : ''));
                img.src = c.url; img.draggable = false;
                card.box.appendChild(img);
                function at(lat, lon, css, title) {
                    var x = 0.5 + (lon - v.lon) * mLon(v.lat) / (2 * v.half),
                        y = 0.5 - (lat - v.lat) * M_LAT / (2 * v.half);
                    if (x < 0 || x > 1 || y < 0 || y > 1) return;
                    var d = mk('div', 'position:absolute;pointer-events:none;transform:translate(-50%,-50%);left:' + (x * 100) + '%;top:' + (y * 100) + '%;' + css);
                    if (title) d.title = title;
                    card.box.appendChild(d);
                }
                // the point the search started from: a small open cross
                at(st.pt.lat, st.pt.lon, 'width:15px;height:15px;background:linear-gradient(#ff0,#ff0) center/1px 100% no-repeat,linear-gradient(#ff0,#ff0) center/100% 1px no-repeat;mix-blend-mode:difference;');
                st.marks.forEach(function (m) {
                    at(m.lat, m.lon, 'width:16px;height:16px;border:1.5px solid ' + (m.d === s.d ? '#ff0' : 'rgba(255,255,0,0.55)') + ';border-radius:50%;');
                });
                card.box.appendChild(mk('div', 'position:absolute;right:3px;bottom:2px;font-size:10px;color:#fff;text-shadow:0 0 2px #000,0 0 2px #000;pointer-events:none;', (2 * v.half / 1000) + ' km'));
                if (opts.markable) {
                    img.title = 'Click where you see the debris: later views are framed on the path from the starting point to here.';
                    img.addEventListener('click', function (e) {
                        var r = img.getBoundingClientRect();
                        var fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
                        st.marks = st.marks.filter(function (m) { return m.d !== s.d; });
                        st.marks.push({ d: s.d,
                                        lat: +(v.lat + (0.5 - fy) * 2 * v.half / M_LAT).toFixed(5),
                                        lon: +(v.lon + (fx - 0.5) * 2 * v.half / mLon(v.lat)).toFixed(5) });
                        save(); render();
                    });
                }
            });
            if (opts.addable) {
                card.foot.appendChild(btn('Add to map', 'Fetch a 12 km window of this scene as an imagery layer', function () { addToMap([s]); }));
            }
        }
        function card() {
            var c = { el: mk('div', 'display:flex;flex-direction:column;gap:3px;flex:1 1 0;min-width:' + CHIP_MIN + 'px;') };
            c.head = mk('div', 'font-size:12px;font-weight:600;color:#5D4037;');
            // the date on its own line: it is what gets written down, and it was
            // being cut off when it shared a line with the sensor and the grade
            c.date = mk('div', 'font-size:15px;font-weight:700;color:#222;font-variant-numeric:tabular-nums;min-height:19px;');
            c.sub = mk('div', 'font-size:11px;color:#555;min-height:14px;line-height:1.3;');
            c.box = mk('div', 'position:relative;width:100%;aspect-ratio:1/1;background:#222;overflow:hidden;');
            c.foot = mk('div', 'display:flex;gap:5px;flex-wrap:wrap;min-height:24px;');
            c.pair = mk('div', 'display:flex;align-items:center;min-height:0;');
            c.el.appendChild(c.head); c.el.appendChild(c.date); c.el.appendChild(c.sub); c.el.appendChild(c.pair); c.el.appendChild(c.box); c.el.appendChild(c.foot);
            return c;
        }

        // ---- judging ------------------------------------------------------------
        // Where the answers put the event. Definite answers give the firm pair
        // (flo, fhi). Between those, the "probably" answers are fitted with one
        // step, not-there before it and there after it, breaking as few of them
        // as possible; where several steps tie, the pair spans all of them. That
        // likely pair (lo, hi) is what the search narrows.
        function bounds() {
            var flo = null, fhi = null;
            st.scenes.forEach(function (s) {
                if (s.label === 'no' && (!flo || s.d > flo.d)) flo = s;
                if (s.label === 'yes' && (!fhi || s.d < fhi.d)) fhi = s;
            });
            var b = { flo: flo, fhi: fhi, lo: flo, hi: fhi, contra: !!(flo && fhi && flo.d >= fhi.d) };
            if (b.contra) return b;
            var p = st.scenes.filter(function (s) {
                return (s.label === 'pno' || s.label === 'pyes') && (!flo || s.d > flo.d) && (!fhi || s.d < fhi.d);
            });
            if (!p.length) return b;
            var best = Infinity, first = 0, last = 0, k, i, cost;
            for (k = 0; k <= p.length; k++) {
                cost = 0;
                for (i = 0; i < p.length; i++) if ((i < k) === (p[i].label === 'pyes')) cost++;
                if (cost < best) { best = cost; first = last = k; } else if (cost === best) last = k;
            }
            for (i = first - 1; i >= 0; i--) if (p[i].label === 'pno') { b.lo = p[i]; break; }
            for (i = last; i < p.length; i++) if (p[i].label === 'pyes') { b.hi = p[i]; break; }
            return b;
        }
        function rebound() {
            var b = bounds();
            st.lo = b.lo; st.hi = b.hi; st.flo = b.flo; st.fhi = b.fhi; st.contra = b.contra;
        }
        // Judging the candidate moves the search on. Judging a scene that is
        // being reviewed (one already answered, shown again in the middle)
        // changes its answer and stays on it, so "probably" can become
        // "definitely" after a toggle against its neighbour, or be withdrawn.
        function judge(s, label, silent) {
            st.history.push({ s: s, was: s.label });
            if (label) s.label = label; else delete s.label;
            rebound();
            if (s === st.cur || !label) { st.cur = null; st.show = null; st.prev = null; }
            save();
            if (!silent) render();
        }
        function undo() {
            var h = st.history.pop();
            if (!h) return;
            if (h.was) h.s.label = h.was; else delete h.s.label;
            rebound(); st.cur = h.was ? null : h.s; st.show = h.was ? h.s : null; st.prev = null;
            save(); render();
        }
        // What the middle card shows: a judged scene under review, else the candidate.
        function centre() { return st.show || st.cur; }
        function showScene(s) {
            if (!s || s === centre()) return;
            st.prev = centre(); st.show = (s === st.cur ? null : s);
            if (!st.frame) st.frame = s;
            st.wasAuto = false;
            render();
        }
        // Swap the middle image with the one shown before it, in the same frame:
        // a change that is hard to find glancing between two cards jumps out
        // when the picture flips in place.
        function flip() {
            var p = st.prev;
            if (!p) return;
            st.prev = centre(); st.show = (p === st.cur ? null : p);
            render();
        }
        function labelText(s) {
            for (var i = 0; i < SCALE.length; i++) if (SCALE[i][0] === s.label) return SCALE[i][1].toLowerCase();
            return 'not judged';
        }
        // The nearest clear scene before or after the one showing, judged or
        // not inside the interval or outside it: for choosing where to start.
        function jumpClear(dir) {
            var from = st.cur ? st.cur.d : (dir < 0 ? '9999' : '0000');
            var c = st.scenes.filter(function (s) {
                return !s.label && sourceOK(s) && tier(s) === 0 && (dir < 0 ? s.d < from : s.d > from);
            });
            if (!c.length) { el.note.style.color = '#777'; el.note.textContent = 'No clear unjudged scene ' + (dir < 0 ? 'before' : 'after') + ' this one' + (st.survey && st.survey.busy ? ' yet: the automatic pass is still running.' : '.'); return; }
            st.cur = dir < 0 ? c[c.length - 1] : c[0];
            st.show = null; st.prev = null;
            render();
        }
        function step(dir) {
            var p = st.scenes.filter(function (s) { return !s.label && (dir < 0 ? s.d < st.cur.d : s.d > st.cur.d); });
            if (!p.length) return;
            st.cur = dir < 0 ? p[p.length - 1] : p[0];
            st.show = null; st.prev = null;
            render();
        }

        // ---- the timeline: every scene as a mark, a row per decade ---------------
        // Colour is the answer (or, unjudged, whether the scene is clear); the
        // pale band is the range the search was given, the outlined band the
        // bracket so far. A click shows a scene in the middle; a drag from one
        // mark to another makes those two the toggle pair.
        var TL = { row: 34, yrow: 50, lab: 44, r: 5 };
        var TLC = { no: '#2166ac', pno: '#92c5de', cant: '#e2e2e2', pyes: '#f4a582', yes: '#b2182b' };
        var MONTHS = 'JFMAMJJASOND';
        var tlItems = [];        // what was drawn, for hit-testing: {x, y, r, scene, n} or {year, x0, x1, y0, y1}
        function tlRows() {
            var a = 1970, b = Math.floor(new Date().getFullYear() / 10) * 10, out = [];
            for (var d = a; d <= b; d += 10) out.push(d);
            return out;
        }
        function tlRank(x) {
            return !x.label ? (tier(x) === 0 ? 1 : 0) : (x.label === 'cant' ? 2 : (x.label.charAt(0) === 'p' ? 3 : 4));
        }
        function tlCol(x) { return x.label ? TLC[x.label] : '#fff'; }
        function tlDot(x, y, sc, col2) {
            // not judged: an open circle (larger, heavier line when the scene is
            // clear); can't tell: very pale grey with no outline, so it cannot be
            // taken for a "probably"; an answer: its colour, outlined
            var rk = tlRank(sc), r = rk === 0 ? 2.8 : (rk === 1 ? 4 : TL.r);
            var line = rk === 0 ? 'stroke="#111" stroke-width="0.5"' : (rk === 1 ? 'stroke="#111" stroke-width="1.1"'
                     : (rk === 2 ? '' : 'stroke="#222" stroke-width="0.8"'));
            var out = '<circle cx="' + x.toFixed(1) + '" cy="' + y + '" r="' + r + '" fill="' + tlCol(sc) + '" ' + line + '/>';
            // a month that holds both a "not there" and a "there": the right half takes the later answer
            if (col2) out += '<path d="M' + x.toFixed(1) + ' ' + (y - r) + ' A' + r + ' ' + r + ' 0 0 1 ' + x.toFixed(1) + ' ' + (y + r) + ' Z" fill="' + col2 + '" stroke="#222" stroke-width="0.8"/>';
            return out;
        }
        // Which years are opened out into a row of their own: the ones the
        // editor clicked, and by default the years of a bracket two years long or less.
        function tlOpen(yr) {
            if (st.tlYears[yr] != null) return st.tlYears[yr];
            // The year of the scene in the middle is always open. A month dot
            // shows only its strongest answer, so judging a second or third scene
            // of one month changed nothing on the decade row and the timeline
            // seemed not to respond; in the open year every scene has its own dot.
            var c = centre();
            if (c && +c.d.slice(0, 4) === yr) return true;
            if (st.lo && st.hi && !st.contra && st.hi.t - st.lo.t < 2.2 * 365.25 * 864e5) {
                return yr >= +st.lo.d.slice(0, 4) && yr <= +st.hi.d.slice(0, 4);
            }
            return false;
        }
        function drawTimeline(mid) {
            var w = el.tl.clientWidth || 900, rows = tlRows(), s = '', y = 0;
            var x0 = TL.lab, xw = w - TL.lab - 8;
            tlItems = [];
            var byMonth = {}, byYear = {};
            st.scenes.forEach(function (x) {
                (byMonth[x.d.slice(0, 7)] = byMonth[x.d.slice(0, 7)] || []).push(x);
                (byYear[x.d.slice(0, 4)] = byYear[x.d.slice(0, 4)] || []).push(x);
            });
            function bands(t0, t1, ytop, hh) {
                function one(a, b, attrs) {
                    var p = Math.max(a, t0), q = Math.min(b, t1);
                    if (q <= p) return;
                    s += '<rect x="' + (x0 + (p - t0) / (t1 - t0) * xw).toFixed(1) + '" y="' + ytop + '" width="' +
                         Math.max(2, (q - p) / (t1 - t0) * xw).toFixed(1) + '" height="' + hh + '" ' + attrs + '/>';
                }
                if (st.start && st.end) one(Date.parse(st.start), Date.parse(st.end), 'fill="#fff3bf" opacity="0.8"');
                if (st.flo && st.fhi && !st.contra) one(st.flo.t, st.fhi.t, 'fill="none" stroke="#888" stroke-dasharray="3,2"');
                if (st.lo && st.hi && !st.contra) one(st.lo.t, st.hi.t, 'fill="#d3f9d8" stroke="#2b8a3e" stroke-width="1.5" opacity="0.9"');
            }
            function pointer(cx, cy, filled) {
                return '<path d="M' + (cx - 6).toFixed(1) + ' ' + (cy - 8) + ' L' + (cx + 6).toFixed(1) + ' ' + (cy - 8) + ' L' + cx.toFixed(1) + ' ' + cy +
                       ' Z" fill="' + (filled ? '#111' : '#fff') + '" stroke="#111" stroke-width="1.4"/>';
            }
            var marks = '';
            rows.forEach(function (dec) {
                // ---- the decade: at most one dot a month
                var t0 = Date.UTC(dec, 0, 1), t1 = Date.UTC(dec + 10, 0, 1), cy = y + 15;
                bands(t0, t1, y + 4, 22);
                s += '<text x="2" y="' + (cy + 4) + '" font-size="12" fill="#444">' + dec + 's</text>';
                for (var yr = dec; yr < dec + 10; yr++) {
                    var gx = x0 + (Date.UTC(yr, 0, 1) - t0) / (t1 - t0) * xw, gx1 = x0 + (Date.UTC(yr + 1, 0, 1) - t0) / (t1 - t0) * xw;
                    var open = tlOpen(yr), has = !!byYear[yr];
                    s += '<line x1="' + gx.toFixed(1) + '" x2="' + gx.toFixed(1) + '" y1="' + (y + 4) + '" y2="' + (y + 26) + '" stroke="#ddd"/>';
                    if (has) {
                        s += '<text x="' + (gx + 3).toFixed(1) + '" y="' + (y + 33) + '" font-size="10" fill="#1a5fb4"' + (open ? ' font-weight="700"' : '') + '>' +
                             (open ? '▾ ' : '▸ ') + yr + '</text>';
                        tlItems.push({ year: yr, x0: gx, x1: gx1, y0: y + 25, y1: y + 35 });
                    }
                    for (var m = 0; m < 12; m++) {
                        var list = byMonth[yr + '-' + ('0' + (m + 1)).slice(-2)];
                        if (!list) continue;
                        var rep = null, no = null, yes = null;
                        list.forEach(function (x) {
                            if (!rep || tlRank(x) > tlRank(rep)) rep = x;
                            if (x.label === 'no' || x.label === 'pno') { if (!no || tlRank(x) > tlRank(no)) no = x; }
                            if (x.label === 'yes' || x.label === 'pyes') { if (!yes || tlRank(x) >= tlRank(yes)) yes = yes && tlRank(yes) > tlRank(x) ? yes : (yes || x); }
                        });
                        // the scene showing, or its partner, stands for its month
                        if (list.indexOf(st.prev) >= 0) rep = st.prev;
                        if (list.indexOf(mid) >= 0) rep = mid;
                        var mx = x0 + (Date.UTC(yr, m, 15) - t0) / (t1 - t0) * xw;
                        var split = no && yes;
                        s += split ? tlDot(mx, cy, no, tlCol(yes)) : tlDot(mx, cy, rep);
                        // a pip on an answered month that still has scenes nobody has looked at
                        var todo = list.filter(function (x) { return !x.label; }).length;
                        if (todo && tlRank(rep) >= 2) {
                            s += '<circle cx="' + (mx + TL.r - 0.5).toFixed(1) + '" cy="' + (cy - TL.r + 0.5) + '" r="2.2" fill="#fff" stroke="#111" stroke-width="0.6"/>';
                        }
                        tlItems.push({ x: mx, y: cy, r: 6, scene: split && rep !== mid && rep !== st.prev ? no : rep, n: list.length, todo: todo });
                        if (list.indexOf(mid) >= 0) marks += pointer(mx, cy - TL.r - 1, true);
                        else if (list.indexOf(st.prev) >= 0) marks += pointer(mx, cy - TL.r - 1, false);
                    }
                }
                y += TL.row;
                // ---- any year of it opened out: every scene, stacked where they crowd
                for (var oy = dec; oy < dec + 10; oy++) {
                    if (!tlOpen(oy) || !byYear[oy]) continue;
                    var a0 = Date.UTC(oy, 0, 1), a1 = Date.UTC(oy + 1, 0, 1), base = y + TL.yrow - 16;
                    s += '<rect x="' + x0 + '" y="' + (y + 1) + '" width="' + xw + '" height="' + (TL.yrow - 4) + '" fill="#f7f7f7" stroke="#ddd"/>';
                    bands(a0, a1, y + 3, TL.yrow - 18);
                    s += '<text x="2" y="' + (base + 4) + '" font-size="12" font-weight="700" fill="#1a5fb4">▾ ' + oy + '</text>';
                    tlItems.push({ year: oy, x0: 0, x1: x0 - 2, y0: y, y1: y + TL.yrow });
                    for (var mm = 0; mm < 12; mm++) {
                        var px = x0 + (Date.UTC(oy, mm, 1) - a0) / (a1 - a0) * xw;
                        s += '<line x1="' + px.toFixed(1) + '" x2="' + px.toFixed(1) + '" y1="' + (y + 2) + '" y2="' + (y + TL.yrow - 4) + '" stroke="#e2e2e2"/>';
                        s += '<text x="' + (px + 3).toFixed(1) + '" y="' + (y + TL.yrow - 6) + '" font-size="9" fill="#999">' + MONTHS.charAt(mm) + '</text>';
                    }
                    var lastX = [-99, -99, -99];
                    byYear[oy].forEach(function (x) {
                        var dx = x0 + (x.t - a0) / (a1 - a0) * xw, lv = 0;
                        while (lv < 2 && dx - lastX[lv] < 2 * TL.r + 1) lv++;
                        lastX[lv] = dx;
                        var dy = base - lv * (2 * TL.r + 1);
                        s += tlDot(dx, dy, x);
                        tlItems.push({ x: dx, y: dy, r: 6, scene: x, n: 1 });
                        if (x === mid) marks += pointer(dx, dy - TL.r - 1, true);
                        else if (x === st.prev) marks += pointer(dx, dy - TL.r - 1, false);
                    });
                    y += TL.yrow;
                }
            });
            // the ring that follows the pointer is moved, not redrawn (see tlHover)
            el.tl.innerHTML = '<svg width="' + w + '" height="' + (y + 4) + '" style="display:block;cursor:pointer;user-select:none;">' + s + marks +
                              '<circle class="tl-hover" r="8" fill="none" stroke="#111" stroke-width="1.6" visibility="hidden"/></svg>';
        }
        function tlHover(it) {
            var c = el.tl.querySelector && el.tl.querySelector('.tl-hover');
            if (!c) return;
            if (!it || it.year != null) { c.setAttribute('visibility', 'hidden'); return; }
            c.setAttribute('cx', it.x); c.setAttribute('cy', it.y); c.setAttribute('visibility', 'visible');
        }
        // What is under the pointer: a year label, else the nearest dot within a
        // generous reach. The dots are small and a click that lands a few pixels
        // off one used to do nothing, which read as the timeline not responding.
        function tlHit(e) {
            var r = el.tl.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top, best = null, bs = Infinity, yr = null;
            tlItems.forEach(function (it) {
                if (it.year != null) {
                    if (!yr && px >= it.x0 && px <= it.x1 && py >= it.y0 && py <= it.y1) yr = it;
                    return;
                }
                var dx = it.x - px, dy = it.y - py;
                if (Math.abs(dy) > 16) return;
                var d = Math.sqrt(dx * dx + dy * dy * 0.5);
                if (d <= 18 && d < bs) { bs = d; best = it; }
            });
            return (best && bs <= 7) ? best : (yr || best);
        }
        function tlDescribe(x) {
            return x.d + ' · ' + sensor(x) + (grade(x) ? ' · ' + grade(x) : '') + ' · ' + labelText(x);
        }
        // Show any scene in the middle. An unjudged one becomes the candidate,
        // so answering it moves the search on as usual.
        function lookAt(x) {
            if (!x.label) { st.prev = centre() === x ? st.prev : centre(); st.cur = x; st.show = null; st.wasAuto = false; render(); }
            else showScene(x);
        }
        function setPair(a, b) {
            if (!a.label) { st.cur = a; st.show = null; } else { st.show = a; }
            st.prev = b; st.frame = a; st.wasAuto = false;
            render();
        }

        function render() {
            if (!st.scenes.length) return;
            var contradiction = st.contra;
            while (!st.cur && st.queue.length) {      // a hint the editor asked to look at
                var qd = st.queue.shift();
                if (!qd.label && (!st.lo || qd.d > st.lo.d) && (!st.hi || qd.d < st.hi.d)) st.cur = qd;
            }
            if (st.cur && st.cur.label) st.cur = null;
            if (!st.cur && !contradiction) {
                st.cur = pick(st.lo, st.hi);
                // nothing left inside the likely pair: what is unjudged between
                // the definite pair can still firm up a "probably", or overturn it
                if (!st.cur && st.flo && st.fhi && (st.flo !== st.lo || st.fhi !== st.hi)) st.cur = pick(st.flo, st.fhi);
            }
            refine();
            var off = offSeason();
            el.widen.style.display = (!st.cur && off.length && st.season !== SEASONS.length - 1 && !st.contra) ? '' : 'none';
            el.widen.textContent = 'Continue with all-year scenes (' + off.length + ')';
            var left = pool(), cant = st.scenes.filter(function (s) {
                return s.label === 'cant' && (!st.lo || s.d > st.lo.d) && (!st.hi || s.d < st.hi.d);
            }).length;

            fillCard(el.lo, st.lo, { title: 'Latest without it' + (st.lo && st.lo.label === 'pno' ? ' (probably)' : ''), addable: true,
                                     empty: 'No scene judged "not there" yet.' });
            fillCard(el.hi, st.hi, { title: 'Earliest with it' + (st.hi && st.hi.label === 'pyes' ? ' (probably)' : ''), addable: true, markable: true,
                                     empty: 'No scene judged "there" yet.' });
            if (st.lo) el.lo.foot.appendChild(btn('Review', 'Show this scene in the middle, to toggle it against another or change its answer', function () { showScene(st.lo); }));
            if (st.hi) el.hi.foot.appendChild(btn('Review', 'Show this scene in the middle, to toggle it against another or change its answer', function () { showScene(st.hi); }));

            // ---- the middle card: the candidate, or a judged scene under review
            var cand = st.cur;
            if (st.show && st.show === cand) st.show = null;
            var done = !cand && !contradiction && st.lo && st.hi;       // nothing left to ask
            // the before / after shown when there is nothing to ask gives way as
            // soon as there is (the season widened, an answer withdrawn)
            if (cand && st.auto) { st.show = null; st.prev = null; }
            st.auto = false;
            if (done && !st.show) { st.show = st.hi; st.prev = st.lo; st.frame = st.hi; st.auto = true; }   // before / after
            else if (done && st.show && st.wasAuto) st.auto = true;
            st.wasAuto = st.auto;
            var mid = st.show || cand;
            if (!st.show) st.frame = cand;
            if (!st.frame) st.frame = mid;
            if (!st.prev || st.prev === mid) st.prev = (mid === st.lo ? st.hi : st.lo) || null;
            if (st.prev === mid) st.prev = null;
            var q = !st.hi ? 'Looking for an image with it: is it there?' : (!st.lo ? 'Looking for an image without it: is it there?' : 'Is it there?');
            var title = !mid ? 'Nothing left to look at'
                      : (mid === cand ? q : (done && mid.label ? 'Before / after' : 'Looking at') + ': ' + labelText(mid));
            fillCard(el.mid, mid, { title: title, markable: true, view: mid ? viewFor(st.frame) : null,
                empty: contradiction ? '' : (!st.hi ? 'No later scene to look at: it is not there in the latest image of this place.'
                                               : (!st.lo ? 'No earlier scene to look at: it is already there in the earliest image, so the event is older than the record.'
                                                         : 'Every scene between the two has been judged.')),
                onBlank: function (s, why) { if (st.cur === s && centre() === s) { judge(s, 'cant', true); el.note.textContent = s.d + ' skipped (' + why + ').'; render(); } } });
            if (mid) {
                var scale = mk('div', 'display:flex;width:100%;border:1px solid #999;border-radius:3px;overflow:hidden;');
                SCALE.forEach(function (o) {
                    var on = mid.label === o[0];
                    var b = mk('button', 'flex:1 1 0;font-size:11px;line-height:1.2;padding:5px 2px;border:none;border-right:1px solid rgba(0,0,0,0.15);cursor:pointer;background:' + o[2] + ';color:' + o[3] + ';' +
                               (on ? 'box-shadow:inset 0 0 0 3px #111;font-weight:700;' : ''), o[1]);
                    b.type = 'button';
                    b.title = o[0] === 'cant' ? 'Cloud, snow, shadow or a gap: set this scene aside'
                            : (o[0].charAt(0) === 'p' ? 'Steers the search and is reported as the likely date, without fixing the bound'
                                                      : 'Fixes this side of the bracket');
                    b.addEventListener('click', function () { if (!on) judge(mid, o[0]); });
                    scale.appendChild(b);
                });
                el.mid.foot.appendChild(scale);
                // any scene can go on the map, not only the two that bracket: the
                // clearest image for tracing is often some way after the event
                el.mid.foot.appendChild(btn('Add to map', 'Fetch a 12 km window of this scene as an imagery layer, whatever its answer: for tracing', function () { addToMap([mid]); }));
                if (st.modesUsed) {
                    var vv = viewFor(st.frame), keep = st.mode;
                    (mid.c === S1 ? ['colour', 'vv', 'vh'] : ['colour', 'ice', 'dark']).forEach(function (m) { st.mode = m; loadChip(chipUrl(mid, vv)); });
                    st.mode = keep;
                }
                if (st.prev) {
                    el.mid.foot.appendChild(btn('⇄ Toggle with ' + st.prev.d, 'Swap this image in place with ' + st.prev.d + ' (' + labelText(st.prev) + '), same frame. Pick another scene below to toggle against it instead.', flip));
                    loadChip(chipUrl(st.prev, viewFor(st.frame)));
                }
                if (mid === cand) {
                    el.mid.foot.appendChild(btn('« clear', 'Jump to the nearest clear scene before this one', function () { jumpClear(-1); }));
                    el.mid.foot.appendChild(btn('‹', 'The unjudged scene just before this one', function () { step(-1); }));
                    el.mid.foot.appendChild(btn('›', 'The unjudged scene just after this one', function () { step(1); }));
                    el.mid.foot.appendChild(btn('clear »', 'Jump to the nearest clear scene after this one', function () { jumpClear(1); }));
                    // have the two possible next chips on their way before the answer
                    [pickAfter(cand, 'no'), pickAfter(cand, 'yes')].forEach(function (n) {
                        if (n) loadChip(chipUrl(n, viewFor(n)));
                    });
                } else {
                    if (mid.label) el.mid.foot.appendChild(btn('Clear answer', 'Withdraw this scene\'s answer; it goes back among the unjudged', function () { judge(mid, null); }));
                    if (cand) el.mid.foot.appendChild(btn('Back to the search', 'Return to the scene the search wants judged next', function () { st.show = null; st.prev = null; render(); }));
                }
            }
            // which of the toggle pair is showing: the two dates, the one on screen filled in
            el.pair.innerHTML = '';
            if (mid && st.prev) {
                [mid, st.prev].sort(function (a, b) { return a.d < b.d ? -1 : 1; }).forEach(function (s, i) {
                    var on = s === mid;
                    var pb = mk('button', 'font-size:12px;padding:2px 9px;cursor:pointer;font-variant-numeric:tabular-nums;border:1px solid #111;' +
                                (i ? 'border-left:none;border-radius:0 10px 10px 0;' : 'border-radius:10px 0 0 10px;') +
                                (on ? 'background:#111;color:#fff;font-weight:700;' : 'background:#fff;color:#111;'), (on ? '● ' : '○ ') + s.d);
                    pb.type = 'button';
                    pb.title = on ? 'Showing now' : 'Toggle to this image';
                    if (!on) pb.addEventListener('click', flip);
                    el.pair.appendChild(pb);
                });
                el.pair.appendChild(mk('span', 'font-size:11px;color:#777;margin-left:6px;', 'toggle pair (drag between two marks on the timeline to set it)'));
            }
            drawTimeline(mid);
            // ---- the scenes that carry the result, as pills: click one to show
            // it in the middle; the toggle then swaps it with what was there
            el.pills.innerHTML = '';
            var keyS = [], colour = {};
            SCALE.forEach(function (o) { colour[o[0]] = [o[2], o[3]]; });
            st.scenes.forEach(function (s) {
                var inner = (!st.flo || s.d >= st.flo.d) && (!st.fhi || s.d <= st.fhi.d);
                if (s === cand || s === st.flo || s === st.fhi || s === st.lo || s === st.hi ||
                    ((s.label === 'pno' || s.label === 'pyes') && inner)) keyS.push(s);
            });
            if (keyS.length > 1) {
                el.pills.appendChild(mk('span', 'font-size:11px;color:#777;', 'Show in the middle:'));
                keyS.forEach(function (s) {
                    var c = colour[s.label] || ['#fff', '#000'];
                    var pl = mk('button', 'font-size:11px;padding:2px 7px;border-radius:10px;cursor:pointer;font-variant-numeric:tabular-nums;border:' +
                                (s === mid ? '2px solid #111' : '1px solid #999') + ';background:' + c[0] + ';color:' + c[1] + ';', s.d + (s === cand ? ' ?' : ''));
                    pl.type = 'button';
                    pl.title = s === cand ? 'The scene the search wants judged next' : labelText(s);
                    pl.addEventListener('click', function () { showScene(s); });
                    el.pills.appendChild(pl);
                });
            }

            var txt;
            if (contradiction) {
                txt = 'These answers disagree: "definitely not there" on ' + st.flo.d + ' is later than "definitely there" on ' + st.fhi.d + '. Undo one of them.';
            } else if (st.lo && st.hi) {
                var soft = st.lo !== st.flo || st.hi !== st.fhi;
                txt = (soft ? 'Probably between ' : 'Between ') + st.lo.d + ' and ' + st.hi.d + ' (' + span(st.lo.d, st.hi.d) + '). ' +
                      (soft ? (st.flo && st.fhi ? 'Definitely between ' + st.flo.d + ' and ' + st.fhi.d + ' (' + span(st.flo.d, st.fhi.d) + '). '
                                                : 'No definite answer yet on ' + (!st.flo && !st.fhi ? 'either side' : (!st.flo ? 'the early side' : 'the late side')) + '. ') : '') +
                      (left.length ? left.length + ' scene' + (left.length > 1 ? 's' : '') + ' in between not yet looked at' +
                                     (left.some(function (s) { return tier(s) < 2; }) ? '.'
                                        : (left.some(function (s) { return s.q == null; }) && st.survey && st.survey.busy
                                            ? '; scoring them…'
                                            : ', none of them clear: thumb through them, or stop here with this pair.'))
                                   : (off.length && st.season !== SEASONS.length - 1
                                        ? 'No scene of the chosen season is left in between. ' + off.length + ' from the rest of the year lie between ' +
                                          (st.flo || st.lo).d + ' and ' + (st.fhi || st.hi).d + '.'
                                        : 'No scene in between is left' + (cant ? ' (' + cant + ' set aside as can\'t tell)' : '') + ': this is the provisional pair.'));
            } else if (st.lo && st.lo.d > st.end) {
                txt = 'Not there as late as ' + st.lo.d + ', past the range you gave: looking later.';
            } else if (st.hi && st.hi.d < st.start) {
                txt = 'Already there on ' + st.hi.d + ', before the range you gave: looking earlier.';
            } else {
                txt = st.scenes.length + ' scenes over this point, ' + st.scenes.filter(inSeason).length + ' in season. Starting in ' +
                      st.start.slice(0, 4) + (st.end.slice(0, 4) !== st.start.slice(0, 4) ? '–' + st.end.slice(0, 4) : '') + '; the search leaves that range if the answers say so.';
            }
            el.result.textContent = txt;
            el.result.style.color = contradiction ? '#c00' : '#333';
            el.both.disabled = !(st.lo && st.hi) || contradiction;
            el.undo.disabled = !st.history.length;
            el.marks.textContent = st.marks.length ? st.marks.length + ' debris mark' + (st.marks.length > 1 ? 's' : '') + ' · clear' : '';
            var rec = [];
            if (st.lo && st.hi && !contradiction) {
                if (st.flo) rec.push('Definitely not present ' + st.flo.d + ' (' + st.flo.s + ')');
                if (st.lo !== st.flo) rec.push('probably not present ' + st.lo.d + ' (' + st.lo.s + ')');
                if (st.hi !== st.fhi) rec.push('probably present ' + st.hi.d + ' (' + st.hi.s + ')');
                if (st.fhi) rec.push('definitely present ' + st.fhi.d + ' (' + st.fhi.s + ')');
            }
            el.record.value = rec.length ? rec.join('; ').replace(/^p/, 'P') + '.' : '';
            var have = st.lo && st.hi && !contradiction;
            var soft2 = have && (st.lo !== st.flo || st.hi !== st.fhi);
            el.dates.value = have ? st.lo.d + ' to ' + st.hi.d : '';
            // worth saving only once it differs from what the record holds
            var tighter = have && st.record && (st.lo.d !== st.record.start || st.hi.d !== st.record.end);
            el.saveRec.style.display = st.record ? '' : 'none';
            el.saveRec.disabled = !tighter;
            el.saveRec.textContent = st.record ? 'Save these dates to #' + st.record.id : '';
            el.datesLab.textContent = soft2 ? 'Likely dates' : 'Dates';
            el.copy.disabled = !have;
            el.firmBox.style.display = (soft2 && st.flo && st.fhi) ? 'flex' : 'none';
            el.firm.value = (st.flo && st.fhi) ? st.flo.d + ' to ' + st.fhi.d : '';
        }
        function pickAfter(s, label) {
            var was = s.label, b, n;
            s.label = label;
            b = bounds();
            n = b.contra ? null : pick(b.lo, b.hi);
            if (was) s.label = was; else delete s.label;
            return n;
        }

        // ---- the automatic pass --------------------------------------------------
        function surveyBody(extra) {
            var b = { lat: st.pt.lat, lon: st.pt.lon, start: st.start, end: st.end };
            for (var k in extra) b[k] = extra[k];
            return b;
        }
        function surveyStart(extra, onDone) {
            var run = st.run;
            st.survey = st.survey || {};
            st.survey.busy = true;
            fetch(API_BASE + 'api/bracket/survey/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
                body: JSON.stringify(surveyBody(extra))
            }).then(function (res) { return res.json(); }).then(function (j) {
                if (run !== st.run) return;
                if (!j.ok) { st.survey.busy = false; el.auto.style.color = '#c00'; el.auto.textContent = 'Automatic pass: ' + (j.error || 'could not start'); return; }
                st.survey.key = j.key;
                (function poll() {
                    if (run !== st.run) return;
                    fetch(API_BASE + 'api/bracket/survey/status/?key=' + j.key)
                        .then(function (res) { return res.json(); }).then(function (s) {
                            if (run !== st.run) return;
                            if (s.state === 'running') {
                                // scores arrive in stages (the range given is read first)
                                var got = 0, sq = s.q || {};
                                st.scenes.forEach(function (x) { if (x.q == null && sq[x.s] != null) { x.q = sq[x.s]; got++; } });
                                if (got) { if (st.cur && tier(st.cur) > 0) st.cur = null; render(); }
                                el.auto.style.color = '#1a73e8';
                                el.auto.textContent = 'Scoring image clarity (background): ' + (s.message || 'starting') + (s.total ? ' ' + s.done + '/' + s.total : '') +
                                    '. You can judge meanwhile; clear scenes are offered first as their scores arrive.';
                                return void setTimeout(poll, 3000);
                            }
                            st.survey.busy = false;
                            if (s.state !== 'done') { el.auto.style.color = '#c00'; el.auto.textContent = 'Automatic pass failed: ' + (s.message || ''); return; }
                            var q = s.q || {}, n = 0;
                            st.scenes.forEach(function (x) { if (q[x.s] != null) { x.q = q[x.s]; if (x.q >= Q_CLEAR) n++; } });
                            st.hints = s.suggestions || [];
                            el.auto.style.color = '#777';
                            el.auto.textContent = 'Clarity scored: ' + n + ' clear scenes across the record; they are offered first.';
                            onDone();
                        }).catch(function () { setTimeout(poll, 5000); });
                })();
            }).catch(function () { st.survey.busy = false; });
        }
        // Once both ends are set, score every scene between them (a few dozen
        // reads), so the best of what is left is offered next.
        function refine() {
            if (!st.lo || !st.hi || st.lo.d >= st.hi.d || !st.survey || !st.survey.key || st.survey.busy) return;
            var k = st.lo.d + '|' + st.hi.d;
            if (st.refined[k]) return;
            var un = pool().filter(function (s) { return s.c !== S1 && s.q == null && (s.sun == null || s.sun >= 8); });
            if (!un.length || un.length > 160) return;
            st.refined[k] = true;
            surveyStart({ refine: [st.lo.d, st.hi.d] }, function () {
                // a candidate picked before its rivals were scored may no longer be the best
                if (st.cur && tier(st.cur) >= 2) st.cur = null;
                render();
            });
        }
        function showHints() {
            el.hints.innerHTML = '';
            var byId = {};
            st.scenes.forEach(function (s) { byId[s.s] = s; });
            var hs = st.hints.filter(function (h) { return byId[h.lo] && byId[h.hi]; });
            if (!hs.length) return;
            el.hints.appendChild(mk('span', '', 'Weak hints of a darkening (often wrong): '));
            hs.forEach(function (h, i) {
                var a = mk('a', 'color:#1a5fb4;cursor:pointer;', byId[h.lo].d + ' → ' + byId[h.hi].d);
                a.title = 'Look at these two scenes next';
                a.addEventListener('click', function () {
                    st.queue = [byId[h.hi], byId[h.lo]]; st.cur = null; render();
                });
                if (i) el.hints.appendChild(mk('span', '', ' · '));
                el.hints.appendChild(a);
            });
        }

        // ---- add a scene to the map as an imagery layer --------------------------
        function addToMap(list) {
            el.note.style.color = '#1a73e8';
            el.note.textContent = 'fetching ' + list.length + ' window' + (list.length > 1 ? 's' : '') + ' and baking…';
            list.forEach(function (s) {
                var body = { lat: st.pt.lat, lon: st.pt.lon, scene: s.s, half: 6000 }, url;
                // the pair travels with the layer, so the "before" date is not lost with the panel
                if (st.lo && st.hi && !st.contra) body.bracket = [st.lo.d, st.hi.d];
                if (s.c === S2) { url = 'api/sentinel/add/'; body.date = s.d; body.level = 'l1c'; body.render = 'nrg'; }
                else { url = 'api/bracket/add/'; body.collection = s.c; if (s.c !== S1) body.composite = 'swir'; }
                fetch(API_BASE + url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
                    body: JSON.stringify(body)
                }).then(function (res) { return res.json().then(function (j) { return { ok: res.ok, j: j }; }); })
                  .then(function (res) {
                    if (!(res.ok && res.j.ok)) {
                        el.note.style.color = '#c00';
                        el.note.textContent = s.d + ': ' + ((res.j && res.j.error) || 'could not add that scene');
                        return;
                    }
                    el.note.style.color = '#1b7a3d';
                    el.note.textContent = '✓ ' + res.j.raster.title + ' is baking; it appears under Traced imagery when ready.';
                    if (onAdded) onAdded(res.j);
                }).catch(function () {
                    el.note.style.color = '#c00'; el.note.textContent = s.d + ': could not add that scene';
                });
            });
        }

        // Write the pair into the record the search started from, through the
        // form's own per-field endpoint.
        function saveToRecord() {
            var rec = st.record, a = st.lo.d, b = st.hi.d;
            function put(name, value) {
                return fetch(API_BASE + 'manage/' + rec.id + '/field/', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
                    body: JSON.stringify({ name: name, value: value })
                }).then(function (res) { return res.json().then(function (j) {
                    if (!(res.ok && j.ok)) throw new Error(j.error || 'save failed');
                }); });
            }
            el.note.style.color = '#1a73e8'; el.note.textContent = 'saving…';
            // each field is checked against the other as stored, so the order
            // matters once the pair can lie outside the record's old dates
            var order = a <= rec.end ? [['date_min', a], ['date_max', b]] : [['date_max', b], ['date_min', a]];
            put(order[0][0], order[0][1]).then(function () { return put(order[1][0], order[1][1]); }).then(function () {
                rec.start = a; rec.end = b;
                el.note.style.color = '#1b7a3d';
                el.note.textContent = '✓ ' + rec.name + ' (#' + rec.id + ') now reads ' + a + ' to ' + b + '. Reopen its info panel to see it.';
                render();
            }).catch(function (err) {
                el.note.style.color = '#c00'; el.note.textContent = 'Not saved: ' + err.message;
            });
        }

        // ---- search -------------------------------------------------------------
        function save() {
            try {
                var labels = {};
                st.scenes.forEach(function (s) { if (s.label) labels[s.s] = s.label; });
                localStorage.setItem(STORE, JSON.stringify({ pt: st.pt, start: st.start, end: st.end,
                    half: st.half, season: st.season, labels: labels, marks: st.marks }));
            } catch (e) { /* storage full or off: the search still works */ }
        }
        function saved() {
            try { return JSON.parse(localStorage.getItem(STORE) || 'null'); } catch (e) { return null; }
        }
        // `preset`: a landslide record's place and dates (the info panel's
        // "refine this bracketing"); the result can then be saved back to it.
        function find(resume, preset) {
            var old = resume ? saved() : null;
            st.record = preset ? { id: preset.id, name: preset.name, start: preset.start, end: preset.end } : null;
            if (preset) {
                st.pt = { lat: preset.lat, lon: preset.lon };
            } else if (old && old.pt) {
                st.pt = old.pt; el.start.value = old.start; el.end.value = old.end;
                el.half.value = String(old.half); el.season.value = String(old.season);
            } else {
                var c = map.getCenter();
                st.pt = { lat: +c.lat.toFixed(5), lon: +c.lng.toFixed(5) };
            }
            st.start = el.start.value; st.end = el.end.value;
            st.half = +el.half.value || 1500; st.season = +el.season.value || 0;
            if (!st.start || !st.end || st.end <= st.start) {
                el.note.style.color = '#c00'; el.note.textContent = 'Give a start date and a later end date.'; return;
            }
            st.scenes = []; st.lo = st.hi = st.flo = st.fhi = st.cur = null; st.contra = false; st.history = [];
            st.queue = []; st.survey = null; st.hints = []; st.refined = {}; st.run++; st.tlYears = {};
            el.auto.textContent = ''; el.hints.innerHTML = '';
            st.marks = (old && old.marks) || [];
            el.where.textContent = st.record ? st.record.name + ' (#' + st.record.id + ')' : st.pt.lat.toFixed(5) + ', ' + st.pt.lon.toFixed(5);
            el.go.disabled = true;
            el.note.style.color = '#1a73e8';
            el.note.textContent = 'listing the scenes over the point (about 15 s). The search starts in ' + st.start.slice(0, 4) + '–' + st.end.slice(0, 4) +
                                  '; the list covers the whole record only so it can leave that range if the answers say so.';
            fetch(API_BASE + 'api/bracket/scenes/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
                body: JSON.stringify({ lat: st.pt.lat, lon: st.pt.lon, start: RECORD_START, end: new Date().toISOString().slice(0, 10) })
            }).then(function (res) { return res.json().then(function (j) { return { ok: res.ok, j: j }; }); })
              .then(function (res) {
                el.go.disabled = false;
                if (!(res.ok && res.j.ok)) {
                    el.note.style.color = '#c00'; el.note.textContent = (res.j && res.j.error) || 'search failed'; return;
                }
                st.scenes = res.j.scenes || [];
                st.scenes.forEach(function (x) { x.t = Date.parse(x.d); });
                el.note.style.color = (res.j.warnings || []).length ? '#c00' : '#777';
                el.note.textContent = (res.j.warnings || []).join(' ');
                if (!st.scenes.length) { el.note.style.color = '#c00'; el.note.textContent = 'No scene covers this point in those dates.'; return; }
                if (old && old.labels) {
                    st.scenes.forEach(function (s) { if (old.labels[s.s]) s.label = old.labels[s.s]; });
                }
                // Refining a record: its two dates are images someone already
                // judged, so the scenes of those dates go straight into the side
                // cards as the definite before and after, and the search works
                // inside them. A date with no Landsat or Sentinel-2 scene (it came
                // from other imagery) is left for the search to establish.
                if (preset) {
                    var miss = [];
                    [[preset.start, 'no'], [preset.end, 'yes']].forEach(function (p) {
                        var same = st.scenes.filter(function (s) { return s.d === p[0]; });
                        if (!same.length) { miss.push(p[0]); return; }
                        same.sort(function (a, b) { return cloud(a) - cloud(b); })[0].label = p[1];
                    });
                    if (miss.length) {
                        el.note.style.color = '#b26a00';
                        el.note.textContent = 'No Landsat or Sentinel-2 scene on ' + miss.join(' or ') +
                            ' (that date came from other imagery), so that side starts open.';
                    }
                }
                rebound();
                el.body.style.display = 'flex';
                save(); render();
                surveyStart({}, function () {
                    // re-pick unless the editor is already looking at a clear scene
                    if (st.cur && tier(st.cur) > 0) st.cur = null;
                    showHints(); render();
                });
            }).catch(function () {
                el.go.disabled = false; el.note.style.color = '#c00'; el.note.textContent = 'search failed';
            });
        }

        // ---- the panel ----------------------------------------------------------
        function build() {
            var W = Math.max(3 * CHIP_MIN + 56, Math.min((window.innerWidth || 1400) - 90, 1500));
            // tall enough for square chips at that width, as far as the window allows
            var H = Math.max(520, Math.min((window.innerHeight || 900) - 90, Math.round((W - 44) / 3) + 480));
            panel = mk('div', 'left:45px;top:45px;width:' + W + 'px;height:' + H + 'px;');
            panel.id = 'bracket-box';
            panel.className = 'float-panel hidden';
            var head = mk('div', 'display:flex;align-items:center;gap:8px;padding:7px 10px;background:#f0ebe9;border-bottom:1px solid #ddd;');
            head.className = 'float-header';
            head.appendChild(mk('span', 'font-weight:600;font-size:13px;color:#5D4037;', 'Bracket in time — Landsat + Sentinel-2'));
            var x = mk('button', 'margin-left:auto;border:none;background:none;font-size:18px;line-height:1;color:#666;cursor:pointer;', '×');
            x.title = 'Close';
            head.appendChild(x);
            panel.appendChild(head);

            var inp = 'font-size:12px;padding:3px 4px;border:1px solid #ccc;border-radius:3px;';
            var bar = mk('div', 'display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:8px 10px 4px;font-size:12px;color:#555;');
            el.where = mk('span', 'font-variant-numeric:tabular-nums;', 'map centre');
            el.where.title = 'The search is centred on the map centre at the moment you press Find scenes';
            el.start = mk('input', inp); el.start.type = 'date'; el.start.value = '1972-07-01';
            el.start.title = 'Where to start looking: a date you think it was NOT there. Not a limit: the search goes earlier if it is already there.';
            el.year = mk('input', inp + 'width:64px;'); el.year.type = 'number'; el.year.placeholder = 'year';
            el.year.min = 1972; el.year.max = new Date().getFullYear();
            el.year.title = 'Your best guess at the year. Fills the two dates with a range around it: a year either side if recent, wider the older it is.';
            el.year.addEventListener('input', function () {
                var y = +el.year.value;
                if (!(y >= 1972 && y <= new Date().getFullYear())) return;
                var r = yearRange(y);
                el.start.value = r[0]; el.end.value = r[1];
            });
            el.end = mk('input', inp); el.end.type = 'date'; el.end.value = new Date().toISOString().slice(0, 10);
            el.end.title = 'Where to start looking: a date you think it WAS there. Not a limit: the search goes later if it is still not there.';
            el.season = mk('select', inp);
            SEASONS.forEach(function (w, i) { var o = mk('option', '', w[2]); o.value = i; el.season.appendChild(o); });
            el.season.title = 'Only scenes in these months are offered. Change it at any point in a search: the answers so far are kept.';
            el.season.addEventListener('change', function () {
                st.season = +el.season.value || 0;
                if (st.cur && !inSeason(st.cur)) st.cur = null;
                if (st.scenes.length) { save(); render(); }
            });
            el.half = mk('select', inp);
            [[750, '1.5 km view'], [1500, '3 km view'], [3000, '6 km view'], [6000, '12 km view'], [12000, '24 km view']].forEach(function (o) {
                var op = mk('option', '', o[1]); op.value = o[0]; el.half.appendChild(op);
            });
            el.half.value = '1500';
            el.half.title = 'Ground width of each image; changes take effect at once';
            el.half.addEventListener('change', function () { st.half = +el.half.value; if (st.scenes.length) { save(); render(); } });
            // Step the view out or in by a factor of two; it stays there for
            // every image until changed again.
            function zoom(dir) {
                var i = HALVES.indexOf(+el.half.value) + dir;
                if (i < 0 || i >= HALVES.length) return;
                el.half.value = String(HALVES[i]); st.half = HALVES[i];
                if (st.scenes.length) { save(); render(); }
            }
            el.zoomOut = btn('− Zoom out', 'Twice the ground width, for every image, until changed again (up to 24 km)', function () { zoom(1); });
            el.zoomIn = btn('+ Zoom in', 'Half the ground width (down to 1.5 km)', function () { zoom(-1); });
            el.sources = mk('select', inp);
            [['both', 'Optical + radar'], ['optical', 'Optical only'], ['radar', 'Radar only']].forEach(function (o) {
                var op = mk('option', '', o[1]); op.value = o[0]; el.sources.appendChild(op);
            });
            el.sources.title = 'Optical: Landsat and Sentinel-2. Radar: Sentinel-1 (2014 on), which sees through cloud, darkness and dry snow; compare radar scenes of the same orbit only.';
            el.sources.addEventListener('change', function () {
                st.sources = el.sources.value;
                if (st.cur && !inSeason(st.cur)) st.cur = null;
                if (st.scenes.length) render();
            });
            // Three renderings of the same pixels, one click apart. Each is a
            // local stretch (fitted to what is in view): colour over everything,
            // "Bright" over the snow and ice only, "Shadow" over the dark part only.
            el.mode = mk('span', 'display:inline-flex;border:1px solid #999;border-radius:3px;overflow:hidden;');
            var MODES = [['colour', 'Colour', 'False colour stretched over everything in view'],
                         ['ice', 'Bright', 'Grey, with the whole scale spent on the bright snow and ice: relief and faint shadow in near-white'],
                         ['dark', 'Shadow', 'False colour with the whole scale spent on the darkest third of the view: what is hidden in cast shadow. Lit snow and ice go white.'],
                         ['vv', 'VV', 'Radar scenes only: the co-polarised band alone, in grey (optical scenes stay in colour). A slide can show in one polarisation and not the other.'],
                         ['vh', 'VH', 'Radar scenes only: the cross-polarised band alone, in grey (optical scenes stay in colour). Rough debris often stands out more here.']];
            function paintModes() {
                Array.prototype.forEach.call(el.mode.children, function (b, i) {
                    var on = MODES[i][0] === st.mode;
                    b.style.background = on ? '#333' : '#fff'; b.style.color = on ? '#fff' : '#222';
                });
            }
            MODES.forEach(function (o) {
                var b = mk('button', 'font-size:12px;padding:3px 9px;border:none;border-right:1px solid #ccc;cursor:pointer;', o[1]);
                b.type = 'button'; b.title = o[2];
                b.addEventListener('click', function () {
                    st.mode = o[0]; st.modesUsed = true; paintModes();
                    if (st.scenes.length) render();
                });
                el.mode.appendChild(b);
            });
            paintModes();
            el.go = btn('Find scenes', 'List every scene over the map centre and start looking in the range given', function () { find(false); });
            bar.appendChild(mk('span', '', 'At')); bar.appendChild(el.where);
            bar.appendChild(mk('span', '', 'about')); bar.appendChild(el.year);
            bar.appendChild(mk('span', '', 'or from')); bar.appendChild(el.start);
            bar.appendChild(mk('span', '', 'to')); bar.appendChild(el.end);
            bar.appendChild(el.season); bar.appendChild(el.sources); bar.appendChild(el.half); bar.appendChild(el.zoomOut); bar.appendChild(el.zoomIn);
            bar.appendChild(el.mode); bar.appendChild(el.go);
            if (saved() && saved().pt) {
                bar.appendChild(btn('Resume last', 'Carry on the last search, with its answers', function () { find(true); }));
            }
            panel.appendChild(bar);
            el.note = mk('div', 'padding:0 10px;font-size:11px;min-height:14px;color:#777;',
                'Centre the map on the feature, give a year estimate or a range to start in, then Find scenes. The search leaves the range if it has to.');
            panel.appendChild(el.note);

            el.auto = mk('div', 'padding:0 10px;font-size:11px;min-height:14px;color:#777;');
            el.auto.title = 'Reads a sample of every year and scores how clearly each scene shows the ground';
            panel.appendChild(el.auto);
            el.hints = mk('div', 'padding:0 10px;font-size:11px;min-height:14px;color:#777;');
            panel.appendChild(el.hints);
            el.body = mk('div', 'display:none;flex-direction:column;gap:6px;padding:6px 10px 10px;overflow:auto;flex:1;min-height:0;');
            var row = mk('div', 'display:flex;gap:12px;');
            el.lo = card(); el.mid = card(); el.hi = card();
            row.appendChild(el.lo.el); row.appendChild(el.mid.el); row.appendChild(el.hi.el);
            el.body.appendChild(row);
            el.pair = el.mid.pair;
            el.pills = mk('div', 'display:flex;align-items:center;gap:5px;flex-wrap:wrap;min-height:20px;');
            el.body.appendChild(el.pills);
            el.result = mk('div', 'font-size:12px;color:#333;line-height:1.4;');
            el.body.appendChild(el.result);
            var act = mk('div', 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;');
            el.both = btn('Add both to map', 'Fetch 12 km windows of the two bracketing scenes (the likely pair) as imagery layers', function () { addToMap([st.lo, st.hi]); });
            el.undo = btn('Undo', 'Take back the last answer', undo);
            // Summer first, then the rest of the year inside what summer settled:
            // one click, with every answer kept.
            el.widen = btn('', 'Switch the season to All year and carry on with the scenes between the bracket already found', function () {
                st.season = SEASONS.length - 1; el.season.value = String(st.season);
                save(); render();
            });
            el.widen.style.cssText += 'background:#fff8e1;border-color:#c9a227;font-weight:600;';
            el.marks = mk('a', 'font-size:11px;color:#1a5fb4;cursor:pointer;');
            el.marks.title = 'Forget the debris positions clicked on the chips';
            el.marks.addEventListener('click', function () { st.marks = []; save(); render(); });
            el.record = mk('input', inp + 'flex:1;min-width:200px;color:#555;');
            el.record.readOnly = true; el.record.title = 'The pair with its scene ids, to copy into a record';
            el.record.addEventListener('focus', function () { el.record.select(); });
            act.appendChild(el.widen); act.appendChild(el.both); act.appendChild(el.undo); act.appendChild(el.marks); act.appendChild(el.record);
            // The pair as one string, "1982-08-27 to 1983-07-15": pasted into either
            // date field of a record's edit form it fills both (autosave.js).
            function copyRow(label, key) {
                var box = mk('div', 'display:flex;align-items:center;gap:6px;');
                var lab = mk('span', 'font-size:12px;color:#555;', label);
                var inpEl = mk('input', inp + 'width:190px;font-weight:600;font-variant-numeric:tabular-nums;');
                inpEl.readOnly = true;
                inpEl.addEventListener('focus', function () { inpEl.select(); });
                var b = btn('Copy', 'Copy, then paste into either date field of the record\'s edit form: both dates are filled', function () {
                    function done() { b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy'; }, 1500); }
                    if (navigator.clipboard && navigator.clipboard.writeText) {
                        navigator.clipboard.writeText(inpEl.value).then(done, function () { inpEl.focus(); inpEl.select(); });
                    } else { inpEl.focus(); inpEl.select(); try { document.execCommand('copy'); done(); } catch (e) { /* selected: copy by hand */ } }
                });
                box.appendChild(lab); box.appendChild(inpEl); box.appendChild(b);
                el[key] = inpEl; el[key + 'Lab'] = lab; el[key + 'Box'] = box;
                return { box: box, btn: b };
            }
            var dr = mk('div', 'display:flex;align-items:center;gap:18px;flex-wrap:wrap;');
            var c1 = copyRow('Dates', 'dates'); el.copy = c1.btn;
            var c2 = copyRow('Definite dates', 'firm');
            el.saveRec = btn('', 'Write the pair above into this landslide\'s date fields', saveToRecord);
            dr.appendChild(c1.box); dr.appendChild(c2.box); dr.appendChild(el.saveRec);
            el.body.appendChild(dr);
            el.body.appendChild(act);
            var leg = mk('div', 'display:flex;flex-wrap:wrap;gap:10px;font-size:11px;color:#555;align-items:center;margin-top:4px;');
            [['#2166ac', 'definitely not there'], ['#92c5de', 'probably not'], ['#f4a582', 'probably there'], ['#b2182b', 'definitely there'],
             ['#ececec', 'can\'t tell', '1px solid #bdbdbd'], ['#fff', 'not judged, clear', '1.5px solid #111'], ['#fff', 'not judged', '1px solid #777', 7]].forEach(function (o) {
                var it = mk('span', 'display:inline-flex;align-items:center;gap:3px;');
                var sz = o[3] || 10;
                it.appendChild(mk('span', 'display:inline-block;box-sizing:border-box;width:' + sz + 'px;height:' + sz + 'px;border-radius:50%;background:' + o[0] + ';border:' + (o[2] || '1px solid #222') + ';'));
                it.appendChild(mk('span', '', o[1]));
                leg.appendChild(it);
            });
            var it2 = mk('span', 'display:inline-flex;align-items:center;gap:3px;');
            it2.appendChild(mk('span', 'display:inline-block;width:14px;height:11px;background:#fff3bf;border:1px solid #e6d37a;'));
            it2.appendChild(mk('span', '', 'range given'));
            leg.appendChild(it2);
            var it3 = mk('span', 'display:inline-flex;align-items:center;gap:3px;');
            it3.appendChild(mk('span', 'display:inline-block;width:14px;height:11px;background:#d3f9d8;border:1.5px solid #2b8a3e;'));
            it3.appendChild(mk('span', '', 'bracket so far (dashed: definite)'));
            leg.appendChild(it3);
            el.body.appendChild(leg);
            // The readout has a line of its own at a fixed height, one line with
            // an ellipsis. It used to share the legend's wrapping row: a long
            // description wrapped, the row grew, and the timeline jumped under
            // the pointer as it moved.
            el.tlInfo = mk('div', 'flex:none;height:16px;line-height:16px;font-size:11px;color:#222;font-variant-numeric:tabular-nums;' +
                                  'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;');
            el.body.appendChild(el.tlInfo);
            el.tl = mk('div', 'width:100%;flex:none;');
            el.tl.title = 'Click a dot to show that scene in the middle. Drag from one dot to another to toggle between the two. Click a year to open it out.';
            el.body.appendChild(el.tl);
            var tlDown = null;
            el.tl.addEventListener('mousedown', function (e) { tlDown = tlHit(e); e.preventDefault(); });
            el.tl.addEventListener('mousemove', function (e) {
                var it = tlHit(e);
                tlHover(it);
                if (!it) { el.tlInfo.textContent = ''; return; }
                if (it.year != null) { el.tlInfo.textContent = (tlOpen(it.year) ? 'Close ' : 'Open out ') + it.year + (tlOpen(it.year) ? '' : ': one dot for every scene'); return; }
                el.tlInfo.textContent = (tlDown && tlDown.scene && it.scene !== tlDown.scene ? tlDown.scene.d + '  ⇄  ' : '') + tlDescribe(it.scene) +
                    (it.n > 1 ? ' · ' + it.n + ' scenes this month, ' + it.todo + ' not judged (open the year to see each)' : '');
            });
            el.tl.addEventListener('mouseleave', function () { el.tlInfo.textContent = ''; tlDown = null; tlHover(null); });
            el.tl.addEventListener('mouseup', function (e) {
                var a = tlDown, b = tlHit(e) || tlDown;      // released off any dot: a click on the one pressed
                tlDown = null;
                if (!a || !b) return;
                if (a.year != null) {
                    if (b.year === a.year) { st.tlYears[a.year] = !tlOpen(a.year); drawTimeline(centre()); }
                    return;
                }
                if (b.year != null) return;
                if (a.scene === b.scene) lookAt(a.scene); else setPair(a.scene, b.scene);
            });
            panel.appendChild(el.body);

            var mapEl = document.getElementById('map');
            ((mapEl && mapEl.parentNode) || document.body).appendChild(panel);
            fp = window.LSFloat.make(panel, { handle: head, close: x,
                onResize: function () { if (st.scenes.length) drawTimeline(centre()); } });
        }

        return { open: function (preset) {
            if (!panel) build();
            fp.open();
            if (!preset) return;
            // a record's own bracket: every scene between its two dates, winter
            // included, since inside a short interval those are most of what there is
            el.start.value = preset.start; el.end.value = preset.end;
            el.season.value = String(SEASONS.length - 1);
            find(false, preset);
        } };
    } };
})();
