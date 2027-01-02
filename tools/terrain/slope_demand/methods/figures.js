/* Figures of the slope-demand methods page. Data: data.js (export_page.py). No dependencies. */
(function () {
'use strict';
var D = window.SD, G = 26, TH = 2.58;                      // kN/m3; mean normal thickness of the best cap = D / 2.58
var INK = '#191919', INK2 = '#666', GRID = '#e7e7e0', AX = '#c2c2b8', S1 = '#257de0', S2 = '#f47230', S3 = '#00b894';
var NS = 'http://www.w3.org/2000/svg', rad = Math.PI / 180, SUP = '⁰¹²³⁴⁵⁶⁷⁸⁹';
function $(id) { return document.getElementById(id); }
function el(p, t, a, txt) { var e = document.createElementNS(NS, t); for (var k in a) e.setAttribute(k, a[k]); if (txt != null) e.textContent = txt; p.appendChild(e); return e; }
function clear(s) { while (s.firstChild) s.removeChild(s.firstChild); }
function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
var tip = document.createElement('div'); tip.className = 'tip'; document.body.appendChild(tip);
function showTip(ev, lines) { tip.textContent = ''; lines.forEach(function (l, i) { var d = document.createElement('div'); d.textContent = l; if (!i) d.style.fontWeight = 600; tip.appendChild(d); }); tip.style.display = 'block'; tip.style.left = Math.min(ev.clientX + 14, window.innerWidth - 230) + 'px'; tip.style.top = (ev.clientY + 14) + 'px'; }
function hideTip() { tip.style.display = 'none'; }
function pow10(e) { return '10' + String(e).split('').map(function (c) { return SUP[+c]; }).join(''); }
function fmtV(v) { var e = Math.floor(Math.log10(v) + 1e-9); return (v / Math.pow(10, e)).toFixed(1) + ' × ' + pow10(e) + ' m³'; }
function fmtC(c) { return c >= 1000 ? (c / 1000).toFixed(2) + ' MPa' : Math.round(c) + ' kPa'; }

/* The solver's best cap on a plane, by slope and friction: c/(gamma r0), depth D/r0, footprint radius a/r0.
   Between friction angles, interpolate at equal (slope - friction). */
function one(t, key, x) {
    var b = t.beta, v = t[key]; x += t.phi;
    if (x <= t.phi) return key === 'c' ? 0 : v[0];
    if (x <= b[0]) return key === 'c' ? v[0] * (x - t.phi) / (b[0] - t.phi) : v[0];
    for (var i = 1; i < b.length; i++) if (x <= b[i]) return v[i - 1] + (v[i] - v[i - 1]) * (x - b[i - 1]) / (b[i] - b[i - 1]);
    return v[v.length - 1];
}
function cap(key, beta, phi) {
    var T = D.tabs, i = 0; while (i < T.length - 2 && phi > T[i + 1].phi) i++;
    var u = clamp((phi - T[i].phi) / (T[i + 1].phi - T[i].phi), 0, 1), x = beta - phi;
    return (1 - u) * one(T[i], key, x) + u * one(T[i + 1], key, x);
}
function r0V(r) { return Math.pow(r / 1.36, 3); }

/* A plot frame: returns scales. */
function frame(svg, o) {
    var W = o.w, H = o.h, m = o.m || [12, 14, 38, 54];
    var X = function (v) { return m[3] + (v - o.x[0]) / (o.x[1] - o.x[0]) * (W - m[1] - m[3]); };
    var Y = function (v) { return H - m[2] - (v - o.y[0]) / (o.y[1] - o.y[0]) * (H - m[0] - m[2]); };
    (o.yt || []).forEach(function (t) { el(svg, 'line', { x1: m[3], x2: W - m[1], y1: Y(t), y2: Y(t), stroke: GRID }); el(svg, 'text', { x: m[3] - 7, y: Y(t) + 4, 'text-anchor': 'end', 'class': 'tk' }, o.yf ? o.yf(t) : t); });
    (o.xt || []).forEach(function (t) { el(svg, 'line', { x1: X(t), x2: X(t), y1: H - m[2], y2: H - m[2] + 4, stroke: AX }); el(svg, 'text', { x: X(t), y: H - m[2] + 17, 'text-anchor': 'middle', 'class': 'tk' }, o.xf ? o.xf(t) : t); });
    el(svg, 'line', { x1: m[3], x2: W - m[1], y1: H - m[2], y2: H - m[2], stroke: AX });
    if (o.xl) el(svg, 'text', { x: (m[3] + W - m[1]) / 2, y: H - 4, 'text-anchor': 'middle', 'class': 'lb' }, o.xl);
    if (o.yl) el(svg, 'text', { x: m[3], y: m[0] - 9, 'class': 'lb' }, o.yl);
    return { X: X, Y: Y, m: m, W: W, H: H };
}
function path(pts, X, Y) { var s = '', up = true; pts.forEach(function (p) { if (p[1] == null || !isFinite(p[1])) { up = true; return; } s += (up ? 'M' : 'L') + X(p[0]).toFixed(1) + ',' + Y(p[1]).toFixed(1); up = false; }); return s; }
function nice(max, n) { var r = max / n, p = Math.pow(10, Math.floor(Math.log10(r))), q = r / p; q = q > 5 ? 10 : q > 2 ? 5 : q > 1 ? 2 : 1; var o = []; for (var v = 0; v <= max * 1.0001; v += q * p) o.push(+v.toPrecision(6)); return o; }

/* ---- Figure 1: the size that fails first ------------------------------------------------------ */
var f1 = { hover: null };
/* A circular arc through two points with a given depth below the straight line between them: what a sphere looks like in section. */
function arc(xa, za, xb, zb, d) {
    var L = Math.sqrt((xb - xa) * (xb - xa) + (zb - za) * (zb - za)), k = Math.abs(zb - za) * L / (2 * (xb - xa));
    d = clamp(d, 1e-3, .98 * (Math.sqrt(k * k + L * L / 4) - k));       // no deeper than keeps the arc from overhanging its upper end
    arc.depth = d;
    var R = (L * L / 4 + d * d) / (2 * d), cx = (xa + xb) / 2 - (zb - za) / L * (R - d), cz = (za + zb) / 2 + (xb - xa) / L * (R - d);
    return function (x) { var q = R * R - (x - cx) * (x - cx); return q > 0 ? cz - Math.sqrt(q) : null; };
}
function f1calc() {
    var form = $('f1form').value, H = +$('f1h').value, t = Math.tan(+$('f1s').value * rad), w = +$('f1w').value, phi = +$('f1p').value;
    var z = function (x, y) { var d = form === 'round' ? Math.sqrt(x * x + y * y) : form === 'long' ? Math.abs(x) : x; return clamp(H - t * (d - w), 0, H); };
    var L = H / t, rows = [], face = +$('f1s').value, al = cap('a', face, phi), dp = cap('D', face, phi);   // one shape of bowl, the best for the face
    for (var a = 90; a < 4500 && r0V(a / al) < 1.5e10; a *= 1.13) {
        var best = null;
        for (var i = 0; i <= 44; i++) {
            var x0 = w - .3 * a + i / 44 * (L + .6 * a), sxz = 0, sxx = 0;
            for (var j = -8; j <= 8; j++) for (var k = -8; k <= 8; k++) { var u = j / 8.5, v = k / 8.5, q = 1 - u * u - v * v; if (q <= 0) continue; sxz += q * u * z(x0 + u * a, v * a); sxx += q * u * u; }
            var s = -sxz / sxx / a; if (!best || s > best.s) best = { s: s, x0: x0 };
        }
        var be = Math.atan(best.s) / rad, r = a / al, Dn = dp * r, h = Dn / TH, sb = Math.sin(be * rad), cb = Math.cos(be * rad);
        rows.push({ a: a, be: be, x0: best.x0, V: r0V(r), D: Dn, tau: G * h * sb, sig: G * h * cb, creq: G * h * (sb - cb * Math.tan(phi * rad)) });
    }
    return { rows: rows, z: z, L: L, H: H, w: w, phi: phi, form: form };
}
function f1draw(recalc) {
    if (recalc || !f1.m) f1.m = f1calc();
    var M = f1.m, R = M.rows, pk = R.reduce(function (p, q) { return q.creq > p.creq ? q : p; }), c = +$('f1c').value, tp = Math.tan(M.phi * rad);
    R.forEach(function (r) { r.F = (c + r.sig * tp) / r.tau; });
    var mn = R.reduce(function (p, q) { return q.F < p.F ? q : p; }), s = f1.hover == null ? pk : R[f1.hover];
    ['f1h', 'f1s', 'f1w', 'f1p', 'f1c'].forEach(function (i) { $(i + 'v').textContent = $(i).value; });
    var g = $('f1sec'); clear(g); var ext = M.w + M.L + 900, W = 712, x0 = M.form === 'edge' ? -Math.min(ext, 2600) : -ext, sc = Math.min(W / (ext - x0), 190 / (M.H + 150)), X = function (x) { return W / 2 + (x - (x0 + ext) / 2) * sc; }, Y = function (z) { return 222 - z * sc; };
    var pts = [], i; for (i = 0; i <= 300; i++) { var x = x0 + (ext - x0) * i / 300; pts.push([x, M.z(x, 0)]); }
    el(g, 'path', { d: path(pts, X, Y) + 'L' + X(ext) + ',240L' + X(x0) + ',240Z', fill: '#e9e6da', stroke: 'none' });
    var sl = -Math.tan(s.be * rad), za = 0, n = 0, slip = [], top = [], zl = M.z(s.x0 - s.a, 0), zr = M.z(s.x0 + s.a, 0);
    for (i = -20; i <= 20; i++) { var q = 1 - i * i / 400; za += q * M.z(s.x0 + i / 20 * s.a, 0); n += q; } za /= n;
    for (i = 0; i <= 60; i++) { var u = i / 30 - 1, xx = s.x0 + u * s.a, zz = (zl + zr) / 2 + (zr - zl) / 2 * u - s.D / Math.cos(s.be * rad) * (1 - u * u), zg = M.z(xx, 0); slip.push([xx, Math.min(zz, zg)]); top.push([xx, zg]); }
    el(g, 'path', { d: path(slip, X, Y) + path(top.reverse(), X, Y).replace('M', 'L') + 'Z', fill: S1, 'fill-opacity': .22 });
    el(g, 'path', { d: path(pts, X, Y), fill: 'none', stroke: INK, 'stroke-width': 1.5 });
    el(g, 'path', { d: path(slip, X, Y), fill: 'none', stroke: S1, 'stroke-width': 2 });
    var sph = arc(s.x0 - s.a, zl, s.x0 + s.a, zr, s.D), ball = [];
    for (i = 0; i <= 60; i++) { var xb = s.x0 + (i / 30 - 1) * s.a, zb = sph(xb); if (zb != null) ball.push([xb, Math.min(zb, M.z(xb, 0))]); }
    el(g, 'path', { d: path(ball, X, Y), fill: 'none', stroke: S2, 'stroke-width': 1.5, 'stroke-dasharray': '6 3' });
    el(g, 'text', { x: 4, y: 30, 'class': 'tk', style: 'fill:' + S1 }, '— the bowl this method assumes under the footprint');
    el(g, 'text', { x: 4, y: 44, 'class': 'tk', style: 'fill:' + S2 }, '- - a sphere of the same width and depth, as SCOOPS would try');
    el(g, 'text', { x: 4, y: 58, 'class': 'tk' }, '· · mean slope of the ground over the footprint');
    el(g, 'line', { x1: X(s.x0 - s.a), y1: Y(za - sl * s.a), x2: X(s.x0 + s.a), y2: Y(za + sl * s.a), stroke: INK2, 'stroke-dasharray': '4 3' });
    el(g, 'text', { x: 4, y: 14, 'class': 'lb' }, (f1.hover == null ? 'The size with the highest demand: ' : 'Selected size: ') + fmtV(s.V) + ', footprint radius ' + Math.round(s.a) + ' m, mean slope over it ' + s.be.toFixed(1) + '°');
    var lx = [5.4, 10.2], xt = [6, 7, 8, 9, 10], cm = Math.max(pk.creq * 1.15, 20), A = $('f1a'), B = $('f1b'); clear(A); clear(B);
    var a1 = frame(A, { w: 356, h: 220, m: [26, 14, 38, 50], x: lx, y: [0, cm], xt: xt, xf: pow10, yt: nice(cm, 4), xl: 'volume, m³', yl: 'cohesion demanded, kPa' });
    el(A, 'path', { d: path(R.map(function (r) { return [Math.log10(r.V), r.creq > 0 ? r.creq : null]; }), a1.X, a1.Y), fill: 'none', stroke: S1, 'stroke-width': 2 });
    if (c < cm) { el(A, 'line', { x1: 50, x2: 342, y1: a1.Y(c), y2: a1.Y(c), stroke: S2, 'stroke-width': 2, 'stroke-dasharray': '5 3' }); el(A, 'text', { x: 54, y: a1.Y(c) - 5, 'class': 'tk' }, 'cohesion supplied'); }
    if (pk.creq > 0) el(A, 'circle', { cx: a1.X(Math.log10(pk.V)), cy: a1.Y(pk.creq), r: 5, fill: S1, stroke: '#fffff8', 'stroke-width': 2 });
    var fm = 3, b1 = frame(B, { w: 356, h: 220, m: [26, 14, 38, 40], x: lx, y: [0, fm], xt: xt, xf: pow10, yt: [0, 1, 2, 3], xl: 'volume, m³', yl: 'strength ÷ driving stress, F' });
    el(B, 'line', { x1: 40, x2: 342, y1: b1.Y(1), y2: b1.Y(1), stroke: INK2 });
    var cut = function (f) { return function (r) { var v = f(r); return [Math.log10(r.V), v <= fm ? v : null]; }; };
    el(B, 'path', { d: path(R.map(cut(function (r) { return c / r.tau; })), b1.X, b1.Y), fill: 'none', stroke: S2, 'stroke-width': 2 });
    el(B, 'path', { d: path(R.map(cut(function (r) { return tp * r.sig / r.tau; })), b1.X, b1.Y), fill: 'none', stroke: S3, 'stroke-width': 2 });
    el(B, 'path', { d: path(R.map(cut(function (r) { return r.F; })), b1.X, b1.Y), fill: 'none', stroke: INK, 'stroke-width': 2 });
    if (mn.F <= fm) el(B, 'circle', { cx: b1.X(Math.log10(mn.V)), cy: b1.Y(mn.F), r: 5, fill: INK, stroke: '#fffff8', 'stroke-width': 2 });
    [[A, a1], [B, b1]].forEach(function (q) {
        if (f1.hover != null) el(q[0], 'line', { x1: q[1].X(Math.log10(s.V)), x2: q[1].X(Math.log10(s.V)), y1: 24, y2: 182, stroke: AX });
        var o = el(q[0], 'rect', { x: 40, y: 20, width: 306, height: 164, fill: 'transparent' });
        o.addEventListener('mousemove', function (ev) { var bb = q[0].getBoundingClientRect(), px = (ev.clientX - bb.left) / bb.width * 356, bi = 0, bd = 1e9; R.forEach(function (r, i) { var d = Math.abs(q[1].X(Math.log10(r.V)) - px); if (d < bd) { bd = d; bi = i; } }); var r = R[bi]; showTip(ev, [fmtV(r.V), 'mean slope ' + r.be.toFixed(1) + '°', 'demands ' + fmtC(Math.max(r.creq, 0)), 'F = ' + r.F.toFixed(2)]); if (f1.hover !== bi) { f1.hover = bi; f1draw(); } });
        o.addEventListener('mouseleave', function () { hideTip(); f1.hover = null; f1draw(); });
    });
    $('f1read').textContent = pk.creq > 0 ? 'Highest demand ' + fmtC(pk.creq) + ' at ' + fmtV(pk.V) + '. With ' + c + ' kPa supplied, F is lowest (' + mn.F.toFixed(2) + ') at ' + fmtV(mn.V) + '.' : 'Nothing here needs cohesion at this friction angle: friction alone holds every size.';
    f1.peak = pk.creq;
}
['f1form', 'f1h', 'f1s', 'f1w', 'f1p'].forEach(function (i) { $(i).addEventListener('input', function () { f1draw(true); }); });
$('f1c').addEventListener('input', function () { f1draw(); });
$('f1set').addEventListener('click', function () { $('f1c').value = Math.round(Math.max(f1.peak, 0)); f1draw(); });

/* ---- Figure 2: the thickness-weighted identity ------------------------------------------------ */
function f2draw() {
    var xc = +$('f2x').value, a = +$('f2a').value, d = +$('f2d').value, wv = +$('f2w').value, N = 2000;
    var z = function (x) { return 260 + 620 * Math.exp(-Math.pow((x - 900) / 420, 2)) + 40 * Math.sin(x / 130) + 25 * Math.sin(x / 57 + 1) - .05 * x; };
    var xa = xc - a, xb = xc + a, za = z(xa), zb = z(xb), cs = 2 * a / Math.sqrt(4 * a * a + (zb - za) * (zb - za)), ball = arc(xa, za, xb, zb, d), dball = arc.depth, dask = d; d = dball;      // all three get the depth the sphere can have, so they compare like with like
    var line = function (x) { return za + (zb - za) * (x - xa) / (2 * a); };
    // Three surfaces through the same two points. None may rise above the ground: where it would, it follows the ground and holds no rock.
    var S = [{ n: 'Sphere, as in SCOOPS', c: S2, dash: '6 3', f: function (x) { var v = ball(x); return v == null ? line(x) : v; } },
             { n: 'Bowl, as assumed here', c: S1, f: function (x) { var u = (x - xc) / a; return line(x) - d / cs * (1 - u * u); } },
             { n: 'Bumpy, set by the slider', c: S3, f: function (x) { var u = (x - xc) / a; return line(x) - d / cs * (1 - u * u) * (1 + wv * Math.sin(5 * u + 1)); } }];
    var g = $('f2s'); clear(g); var K = 712 / 2400, X = function (x) { return x * K; }, Y = function (v) { return 292 - v * K; }, p = [], i, x;      // one scale both ways: no vertical exaggeration
    for (i = 0; i <= 400; i++) { x = i * 6; p.push([x, z(x)]); }
    el(g, 'path', { d: path(p, X, Y) + 'L712,300L0,300Z', fill: '#e9e6da' });
    var out = S.map(function (s, k) {
        var surf = function (x) { return Math.min(s.f(x), z(x)); }, pts = [], sz = 0, ss = 0, st = 0;
        for (i = 0; i <= 160; i++) { x = xa + 2 * a * i / 160; pts.push([x, surf(x)]); }
        for (i = 0; i < N; i++) { var x1 = xa + 2 * a * i / N, x2 = xa + 2 * a * (i + 1) / N, t = (z(x1) - surf(x1) + z(x2) - surf(x2)) / 2; sz += t * (z(x1) - z(x2)); ss += t * (surf(x1) - surf(x2)); st += t * (x2 - x1); }
        if (k === 1) el(g, 'path', { d: path(pts, X, Y) + path(p.filter(function (q) { return Math.abs(q[0] - xc) < a; }).reverse(), X, Y).replace('M', 'L') + 'Z', fill: S1, 'fill-opacity': .16 });
        return { s: s, pts: pts, zg: sz / st, sg: ss / st };
    });
    el(g, 'path', { d: path(p, X, Y), fill: 'none', stroke: INK, 'stroke-width': 1.5 });
    el(g, 'line', { x1: X(xa), y1: Y(za), x2: X(xb), y2: Y(zb), stroke: INK2, 'stroke-dasharray': '2 3' });
    out.forEach(function (o, k) { var at = { d: path(o.pts, X, Y), fill: 'none', stroke: o.s.c, 'stroke-width': 2 }; if (o.s.dash) at['stroke-dasharray'] = o.s.dash; el(g, 'path', at); el(g, 'text', { x: 470, y: 16 + 14 * k, 'class': 'tk', style: 'fill:' + o.s.c }, (o.s.dash ? '- - ' : '— ') + o.s.n); });
    $('f2read').innerHTML = 'Mean gradient, weighted by the thickness of rock above each surface (ground, then surface): ' + out.map(function (o) { return o.s.n.split(',')[0].toLowerCase() + ' <b>' + o.zg.toFixed(3) + '</b> and <b>' + o.sg.toFixed(3) + '</b>'; }).join('; ') + '. Straight from end to end the ground drops ' + ((za - zb) / (2 * a)).toFixed(3) + '.' + (dball < dask - 1 ? ' All three are drawn ' + Math.round(dball) + ' m deep, not ' + dask + ': any deeper and the sphere would overhang its upper end.' : '');
}
['f2x', 'f2a', 'f2d', 'f2w'].forEach(function (i) { $(i).addEventListener('input', f2draw); });

/* ---- Figure 3: curvature ---------------------------------------------------------------------- */
function mix(a, b, t) { return 'rgb(' + a.map(function (v, i) { return Math.round(v + (b[i] - v) * t); }).join(',') + ')'; }
function f3draw() {
    var C = D.curv, bi = +$('f3b').value, g = $('f3s'), n = C.k.length, i0 = C.k.indexOf(0), pl = C.c[bi][i0][i0]; clear(g); $('f3bv').textContent = C.beta[bi];
    var cs = 34, ox = 92, oy = 8;
    for (var i = 0; i < n; i++) {
        el(g, 'text', { x: ox - 8, y: oy + (n - 1 - i + .5) * cs + 4, 'text-anchor': 'end', 'class': 'tk' }, C.k[i]); el(g, 'text', { x: ox + (i + .5) * cs, y: oy + n * cs + 16, 'text-anchor': 'middle', 'class': 'tk' }, C.k[i]);
        for (var j = 0; j < n; j++) (function (i, j) {
            var v = C.c[bi][i][j], q = v / pl, l = Math.log2(Math.max(q, .3)), col = v < 0 ? '#fffff8' : l >= 0 ? mix([239, 239, 239], [236, 70, 71], clamp(l, 0, 1)) : mix([239, 239, 239], [37, 125, 224], clamp(-l, 0, 1));
            var r = el(g, 'rect', { x: ox + j * cs + 1, y: oy + (n - 1 - i) * cs + 1, width: cs - 2, height: cs - 2, fill: col, stroke: v < 0 ? AX : 'none' });
            if (v >= 0) el(g, 'text', { x: ox + (j + .5) * cs, y: oy + (n - 1 - i + .5) * cs + 4, 'text-anchor': 'middle', 'class': 'tk', style: 'pointer-events:none;fill:' + (Math.abs(l) > .85 ? '#fff' : INK) }, q.toFixed(2));
            r.addEventListener('mousemove', function (ev) { showTip(ev, v < 0 ? ['No closed cap'] : [q.toFixed(2) + ' × the plane', 'down-slope curvature ' + C.k[i] + ' / r₀', 'across-slope curvature ' + C.k[j] + ' / r₀']); }); r.addEventListener('mouseleave', hideTip);
        })(i, j);
    }
    el(g, 'text', { x: ox + n * cs / 2, y: oy + n * cs + 34, 'text-anchor': 'middle', 'class': 'lb' }, 'across-slope curvature × r₀  (hollow ←  → nose)');
    el(g, 'text', { transform: 'translate(16,' + (oy + n * cs / 2) + ') rotate(-90)', 'text-anchor': 'middle', 'class': 'lb' }, 'down-slope curvature × r₀');
    [['half the plane’s demand', [37, 125, 224]], ['same as a plane', [239, 239, 239]], ['double', [236, 70, 71]]].forEach(function (q, i) { el(g, 'rect', { x: 470, y: 40 + i * 24, width: 16, height: 16, fill: 'rgb(' + q[1].join(',') + ')' }); el(g, 'text', { x: 494, y: 53 + i * 24, 'class': 'tk' }, q[0]); });
}
$('f3b').max = D.curv.beta.length - 1; $('f3b').value = D.curv.beta.indexOf(35); $('f3b').addEventListener('input', f3draw);

/* ---- Figure 4: real terrain -------------------------------------------------------------------- */
function bytes(s) { var b = atob(s), n = b.length, a = new Uint8Array(n); for (var i = 0; i < n; i++) a[i] = b.charCodeAt(i); return a; }
var RAMP = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e'].map(function (h) { return [1, 3, 5].map(function (i) { return parseInt(h.substr(i, 2), 16); }); });
/* The statewide map's own classes (color_demand.txt): lower bound in kPa, colour, opacity. Drawn at the map's default 85% over the hillshade. */
var CLS = [[1, 240, 232, 244, 90], [100, 226, 210, 232, 150], [250, 205, 178, 217, 195], [500, 178, 140, 196, 215], [1000, 150, 104, 174, 230], [1500, 122, 66, 150, 240], [2000, 92, 30, 122, 248], [3000, 50, 4, 74, 255]];
function mapRGB(c, h) {            // h: hillshade 0..1
    var g = 120 + 135 * h, k = -1; for (var i = 0; i < CLS.length; i++) if (c >= CLS[i][0]) k = i;
    if (k < 0) return [g, g, g]; var a = CLS[k][4] / 255 * .85; return [g * (1 - a) + CLS[k][1] * a, g * (1 - a) + CLS[k][2] * a, g * (1 - a) + CLS[k][3] * a];
}
function mapLegend(L) {
    clear(L); CLS.forEach(function (c, i) { var col = mapRGB(c[0], .75); el(L, 'rect', { x: 20 + i * 66, y: 4, width: 66, height: 10, fill: 'rgb(' + col.map(Math.round).join(',') + ')' }); el(L, 'text', { x: 20 + i * 66, y: 28, 'text-anchor': 'middle', 'class': 'tk' }, c[0]); });
    el(L, 'text', { x: 20 + 8 * 66 + 6, y: 28, 'class': 'tk' }, 'kPa'); var g0 = mapRGB(0, .75); el(L, 'rect', { x: 600, y: 4, width: 20, height: 10, fill: 'rgb(' + g0.map(Math.round).join(',') + ')' }); el(L, 'text', { x: 626, y: 13, 'class': 'tk' }, 'none needed');
}
var f4 = { pin: null };
D.sites.forEach(function (s, i) { var o = document.createElement('option'); o.value = i; o.textContent = s.name; $('f4site').appendChild(o); });
function f4site() { var s = D.sites[+$('f4site').value]; if (!s.S) { s.S = bytes(s.slope); s.H = bytes(s.hs); s.Rs = s.scoops.map(function (b) { return new Uint16Array(bytes(b).buffer); }); s.SVs = s.svol.map(bytes); } var i = clamp(Math.round(+$('f4p').value) - D.phis[0], 0, D.phis.length - 1); s.R = s.Rs[i]; s.SV = s.SVs[i]; return s; }   // SCOOPS was run at every stop of the friction slider
function f4calc() {
    var s = f4site(), n = s.n, N = n * n, phi = +$('f4p').value, vf = Math.pow(10, +$('f4v').value), out = new Float32Array(N), sz = new Uint8Array(N);
    var lutA = [], lutC = [], q; for (q = 0; q < 256; q++) { lutA.push(cap('a', q / 4, phi)); lutC.push(cap('c', q / 4, phi)); }
    D.A.forEach(function (a, k) {
        var rc = a / s.cell, m = Math.floor(rc), off = []; for (var y = -m; y <= m; y++) for (var x = -m; x <= m; x++) if (x * x + y * y <= rc * rc) off.push([x, y]);
        for (var j = 0; j < n; j++) for (var i = 0; i < n; i++) { var u = s.S[k * N + j * n + i], r = a / lutA[u], V = r0V(r); if (V < vf || V > 1e10) continue; var c = G * r * lutC[u]; if (c <= 0) continue;
            for (var o = 0; o < off.length; o++) { var ii = i + off[o][0], jj = j + off[o][1]; if (ii < 0 || jj < 0 || ii >= n || jj >= n) continue; var p = jj * n + ii; if (c > out[p]) { out[p] = c; sz[p] = k; } } }
    });
    f4.g = out; f4.sz = sz; f4.s = s; f4.phi = phi; f4.vf = vf;
}
function f4map(cv, get, cmax) {
    var s = f4.s, m = s.margin, k = s.n - 2 * m; cv.width = k; cv.height = k; var x = cv.getContext('2d'), im = x.createImageData(k, k);
    for (var j = 0; j < k; j++) for (var i = 0; i < k; i++) { var c = get(i, j), col = mapRGB(c, Math.min(s.H[(j + m) * s.n + i + m] / 255 / .707 * .75, 1)); for (var b = 0; b < 3; b++) im.data[(j * k + i) * 4 + b] = col[b]; im.data[(j * k + i) * 4 + 3] = 255; }
    x.putImageData(im, 0, 0);
}
function f4draw(recalc) {
    if (recalc || !f4.g) f4calc();
    var s = f4.s, m = s.margin, k = s.n - 2 * m, R = Array.prototype.slice.call(s.R).sort(function (a, b) { return a - b; }), cm = Math.ceil(Math.max(100, R[Math.floor(R.length * .98)]) / 100) * 100;
    $('f4pv').textContent = f4.phi; $('f4vv').textContent = fmtV(f4.vf);
    f4map($('f4g'), function (i, j) { return f4.g[(j + m) * s.n + i + m]; }, cm); f4map($('f4r'), function (i, j) { return s.R[j * k + i]; }, cm);
    mapLegend($('f4leg'));
    var st = 'Both maps follow the friction angle. The SCOOPS map keeps every volume above 10⁷ m³; only the geometric map follows the volume slider.'; $('f4rp').textContent = f4.phi;
    if (+$('f4v').value <= 7.05) { var n = 0, sx = 0, sy = 0, xx = 0, yy = 0, xy = 0, qs = []; for (var j = 0; j < k; j++) for (var i = 0; i < k; i++) { var a = f4.g[(j + m) * s.n + i + m], b = s.R[j * k + i]; if (b <= 50) continue; n++; sx += a; sy += b; xx += a * a; yy += b * b; xy += a * b; qs.push(a / b); } qs.sort(function (a, b) { return a - b; }); st = n < 3 ? 'At this friction angle SCOOPS demands more than 50 kPa almost nowhere on this square.' : 'Where SCOOPS demands more than 50 kPa: median ratio ' + qs[qs.length >> 1].toFixed(2) + ', r = ' + ((xy - sx * sy / n) / Math.sqrt((xx - sx * sx / n) * (yy - sy * sy / n))).toFixed(2) + ' (200 m cells).'; }
    $('f4read').textContent = st; f4cell(f4.pin);
}
function f4cell(p) {
    var g = $('f4c'), s = f4.s, m = s.margin, N = s.n * s.n, k = s.n - 2 * m; clear(g);
    ['f4gx', 'f4rx'].forEach(function (i) { $(i).style.display = p ? 'block' : 'none'; if (p) { $(i).style.left = (p[0] + .5) / k * 100 + '%'; $(i).style.top = (p[1] + .5) / k * 100 + '%'; } });
    var lx = [2.1, 3.6], xt = [Math.log10(200), Math.log10(500), 3, Math.log10(2000)], xf = function (t) { return Math.round(Math.pow(10, t)); };
    var a1 = frame(g, { w: 356, h: 200, m: [26, 10, 38, 44], x: lx, y: [0, 60], xt: xt, xf: xf, yt: [0, 20, 40, 60], xl: 'footprint radius, m', yl: 'mean slope, degrees' });
    el(g, 'line', { x1: 44, x2: 346, y1: a1.Y(f4.phi), y2: a1.Y(f4.phi), stroke: S3, 'stroke-width': 2, 'stroke-dasharray': '5 3' }); el(g, 'text', { x: 48, y: a1.Y(f4.phi) + 14, 'class': 'tk' }, 'friction angle');
    var g2 = el(g, 'g', { transform: 'translate(356,0)' });
    if (!p) { el(g2, 'text', { x: 30, y: 100, 'class': 'lb' }, 'Point at either map to see that place across scale.'); return; }
    var idx = (p[1] + m) * s.n + p[0] + m, rows = D.A.map(function (a, i) { var be = s.S[i * N + idx] / 4, r = a / cap('a', be, f4.phi), V = r0V(r); return { a: a, be: be, V: V, c: G * r * cap('c', be, f4.phi), ok: V >= f4.vf && V <= 1e10 }; });
    var gm = f4.g[idx], ga = D.A[f4.sz[idx]], sc = s.R[p[1] * k + p[0]], sv = s.SV[p[1] * k + p[0]] / 20, sa = null;
    if (sc > 0 && sv > 0) { var nr = rows.reduce(function (q, r) { return Math.abs(Math.log10(r.V) - sv) < Math.abs(Math.log10(q.V) - sv) ? r : q; }); sa = nr.a * Math.pow(Math.pow(10, sv) / nr.V, 1 / 3); }   // SCOOPS's winning volume as a footprint radius
    var showS = !!sa;
    var cm = Math.max(50, 1.15 * Math.max.apply(0, rows.map(function (r) { return r.c; }).concat([gm, showS ? sc : 0]))), b1 = frame(g2, { w: 356, h: 200, m: [26, 10, 38, 50], x: lx, y: [0, cm], xt: xt, xf: xf, yt: nice(cm, 4), xl: 'footprint radius, m', yl: 'cohesion demanded, centred here, kPa' });
    el(g, 'path', { d: path(rows.map(function (r) { return [Math.log10(r.a), Math.min(r.be, 60)]; }), a1.X, a1.Y), fill: 'none', stroke: INK, 'stroke-width': 2 });
    el(g2, 'path', { d: path(rows.map(function (r) { return [Math.log10(r.a), r.c]; }), b1.X, b1.Y), fill: 'none', stroke: AX, 'stroke-width': 2 });
    el(g2, 'path', { d: path(rows.map(function (r) { return [Math.log10(r.a), r.ok ? r.c : null]; }), b1.X, b1.Y), fill: 'none', stroke: S1, 'stroke-width': 2 });
    var pk = rows.filter(function (r) { return r.ok; }).reduce(function (q, r) { return !q || r.c > q.c ? r : q; }, null);
    // The value each map shows here is the largest over every surface that covers this place, wherever it is centred.
    var inx = function (a) { return clamp(Math.log10(a), lx[0], lx[1]); };
    if (gm > 0) el(g2, 'circle', { cx: b1.X(inx(ga)), cy: b1.Y(gm), r: 5, fill: '#fffff8', stroke: S1, 'stroke-width': 2 });
    if (showS) el(g2, 'rect', { x: b1.X(inx(sa)) - 5, y: b1.Y(sc) - 5, width: 10, height: 10, fill: S2, stroke: '#fffff8', 'stroke-width': 2, transform: 'rotate(45 ' + b1.X(inx(sa)) + ' ' + b1.Y(sc) + ')' });
    if (pk && pk.c > 0) { el(g2, 'circle', { cx: b1.X(Math.log10(pk.a)), cy: b1.Y(pk.c), r: 5, fill: S1, stroke: '#fffff8', 'stroke-width': 2 }); el(g, 'circle', { cx: a1.X(Math.log10(pk.a)), cy: a1.Y(Math.min(pk.be, 60)), r: 5, fill: INK, stroke: '#fffff8', 'stroke-width': 2 }); }
}
['f4g', 'f4r'].forEach(function (id) {
    var c = $(id), at = function (ev) { var b = c.getBoundingClientRect(), k = c.width; return [clamp(Math.floor((ev.clientX - b.left) / b.width * k), 0, k - 1), clamp(Math.floor((ev.clientY - b.top) / b.height * k), 0, k - 1)]; };
    c.addEventListener('mousemove', function (ev) { var p = at(ev), s = f4.s, k = s.n - 2 * s.margin, i = (p[1] + s.margin) * s.n + p[0] + s.margin; showTip(ev, ['geometry ' + fmtC(f4.g[i]), 'SCOOPS ' + fmtC(s.R[p[1] * k + p[0]]), f4.g[i] > 0 ? 'set by a footprint of ' + Math.round(D.A[f4.sz[i]]) + ' m radius' : '']); f4cell(p); });
    c.addEventListener('mouseleave', function () { hideTip(); f4cell(f4.pin); }); c.addEventListener('click', function (ev) { f4.pin = at(ev); f4cell(f4.pin); });
});
function f4top() { var s = f4site(), k = s.n - 2 * s.margin, b = 0, R20 = s.Rs[20 - D.phis[0]]; for (var i = 0; i < k * k; i++) if (R20[i] > R20[b]) b = i; f4.pin = [b % k, Math.floor(b / k)]; }
$('f4site').addEventListener('input', function () { f4top(); f4draw(true); }); var tm; ['f4p', 'f4v'].forEach(function (i) { $(i).addEventListener('input', function () { clearTimeout(tm); tm = setTimeout(function () { f4draw(true); }, 60); }); });

/* ---- Figure 5: all patches --------------------------------------------------------------------- */
function f5draw() {
    var V = [['slope at 100 m', 'Slope at 100 m'], ['slope at 300 m', 'Slope at 300 m'], ['slope at 1000 m', 'Slope at 1,000 m'], ['footprint, slope', 'Slope, best scale'], ['footprint, +across', '+ across-slope curvature'], ['footprint, +both', '+ both curvatures']];
    var sites = []; Object.keys(D.scores).forEach(function (k) { var s = k.split('|')[0]; if (sites.indexOf(s) < 0) sites.push(s); });
    var g = $('f5s'); clear(g); var rh = 34, H = 30 + V.length * rh + 40, col = function (s) { return s.indexOf('spire') === 0 ? S2 : s.indexOf('mesa') === 0 ? S3 : S1; };
    [{ k: 'r', x: 175, w: 245, d: [0.3, 1], t: [.4, .6, .8, 1], l: 'correlation with SCOOPS', f: function (v) { return v; } }, { k: 'ratio', x: 450, w: 250, d: [-3.4, 1], t: [-3, -2, -1, 0, 1], l: 'median ratio to SCOOPS', f: function (v) { return Math.log2(v); }, tf: function (t) { return ['⅛', '¼', '½', '1', '2'][t + 3]; } }].forEach(function (P) {
        var X = function (v) { return P.x + (clamp(v, P.d[0], P.d[1]) - P.d[0]) / (P.d[1] - P.d[0]) * P.w; };
        P.t.forEach(function (t) { el(g, 'line', { x1: X(t), x2: X(t), y1: 22, y2: 30 + V.length * rh, stroke: (P.k === 'ratio' && t === 0) || (P.k === 'r' && t === 1) ? INK2 : GRID }); el(g, 'text', { x: X(t), y: H - 24, 'text-anchor': 'middle', 'class': 'tk' }, P.tf ? P.tf(t) : t); });
        el(g, 'text', { x: P.x + P.w / 2, y: H - 6, 'text-anchor': 'middle', 'class': 'lb' }, P.l);
        V.forEach(function (v, i) { var y = 30 + (i + .5) * rh; if (P.k === 'r') el(g, 'text', { x: 165, y: y + 4, 'text-anchor': 'end', 'class': 'lb' }, v[1]);
            sites.forEach(function (s, j) { var o = D.scores[s + '|' + v[0]]; if (!o || o[P.k] == null || !isFinite(o[P.k])) return; var c = el(g, 'circle', { cx: X(P.f(o[P.k])), cy: y + (j % 5 - 2) * 3.4, r: 4.5, fill: col(s), stroke: '#fffff8', 'stroke-width': 1 }); c.addEventListener('mousemove', function (ev) { showTip(ev, [s.replace('spire_', 'spires: ').replace('mesa_', 'flat tops: '), v[1], 'r ' + o.r + ', median ratio ' + o.ratio]); }); c.addEventListener('mouseleave', hideTip); }); });
    });
    var h = '<tr><th>patch</th><th>r, 300 m slope</th><th>r, best scale</th><th>median ratio</th><th>spread, ±%</th><th>peak, SCOOPS</th><th>peak, geometry</th></tr>';
    sites.forEach(function (s) { var a = D.scores[s + '|slope at 300 m'], b = D.scores[s + '|footprint, slope']; h += '<tr><td>' + s.replace('_', ' ') + '</td><td>' + a.r.toFixed(2) + '</td><td>' + b.r.toFixed(2) + '</td><td>' + b.ratio.toFixed(2) + '</td><td>' + Math.round((Math.pow(10, b.sd_dex) - 1) * 100) + '</td><td>' + fmtC(b.max_s) + '</td><td>' + fmtC(b.max_g) + '</td></tr>'; }); $('f5t').innerHTML = h;
    var nm = { 'cone': 'spire (cone)', 'back slope -0.5 t': 'ridge, back half as steep', 'back slope -0.25 t': 'ridge, back a quarter as steep', 'back slope +0.25 t': 'ground rising behind, a quarter as steep', 'back slope +0.5 t': 'ground rising behind, half as steep', 'amphitheatre': 'amphitheatre (inside of a bowl)' };
    h = '<tr><th>form, 1 km high</th><th>face</th><th>SCOOPS</th><th>critical volume</th><th>slope only ÷ SCOOPS</th><th>+ curvature ÷ SCOOPS</th></tr>';
    Object.keys(D.landforms).forEach(function (k) { var o = D.landforms[k], q = k.split('|'), t = nm[q[0]] || q[0].replace(/^mesa (\d+)$/, 'mesa, top radius $1 m').replace(/^flat-topped ridge (\d+)$/, 'flat-topped ridge, half-width $1 m'); h += '<tr><td>' + t + '</td><td>' + q[1] + '°</td><td>' + fmtC(o.scoops) + '</td><td>' + fmtV(Math.pow(10, o.logV)) + '</td><td>' + (o.slope / o.scoops).toFixed(2) + '</td><td>' + (o.both / o.scoops).toFixed(2) + '</td></tr>'; }); $('lft').innerHTML = h;
}
f1draw(true); f2draw(); f3draw(); f4top(); f4draw(true); f5draw();
})();

/* ---- Figure 6: the statewide map's own cells beside SCOOPS on the same ground ----------------- */
var f6 = { list: null, cur: null, pin: null };
function f6img(src) { return new Promise(function (ok, no) { var im = new Image(); im.onload = function () { var c = document.createElement('canvas'); c.width = im.width; c.height = im.height; var x = c.getContext('2d'); x.drawImage(im, 0, 0); ok(x.getImageData(0, 0, im.width, im.height).data); }; im.onerror = no; im.src = src; }); }
function f6kpa(v) { return v ? (v / 3.5) * (v / 3.5) : 0; }
function f6ll(o, i, j) { var u = (i + .5) / 400, v = (j + .5) / 400, c = o.corners, f = function (k) { return (c[0][k] * (1 - u) + c[1][k] * u) * (1 - v) + (c[2][k] * (1 - u) + c[3][k] * u) * v; }; return [f(0), f(1)]; }   // lat, lon
function f6link(o, p) { var ll = p ? f6ll(o, p[0], p[1]) : [o.lat, o.lon]; return '/inventory/#map=' + (p ? 13 : 11) + '/' + ll[0].toFixed(4) + '/' + ll[1].toFixed(4) + '&ov=sd-demand.l85'; }
function f6draw() {
    var o = f6.cur; if (!o || !o.A) return;
    [['f6g', 0], ['f6r', 1]].forEach(function (q) { var cv = $(q[0]); cv.width = cv.height = 400; var x = cv.getContext('2d'), im = x.createImageData(400, 400);
        for (var i = 0; i < 160000; i++) { var land = o.B[i * 4 + 2] > 0, col = land ? mapRGB(f6kpa(o.A[i * 4 + q[1]]), o.A[i * 4 + 2] / 255 / .707 * .75 > 1 ? 1 : o.A[i * 4 + 2] / 255 / .707 * .75) : [198, 214, 226]; im.data[i * 4] = col[0]; im.data[i * 4 + 1] = col[1]; im.data[i * 4 + 2] = col[2]; im.data[i * 4 + 3] = 255; }
        x.putImageData(im, 0, 0); });
    mapLegend($('f6leg'));
    ['f6gx', 'f6rx'].forEach(function (i) { $(i).style.display = f6.pin ? 'block' : 'none'; if (f6.pin) { $(i).style.left = (f6.pin[0] + .5) / 4 + '%'; $(i).style.top = (f6.pin[1] + .5) / 4 + '%'; } });
    $('f6go').href = f6link(o, f6.pin); $('f6go').textContent = f6.pin ? 'Open the marked place on the map' : 'Open this square on the map';
    $('f6read').textContent = 'This square: ' + Math.round(o.needs * 100) + '% of the land demands cohesion by SCOOPS. Where both demand over 50 kPa the map is a median of ' + o.ratio.toFixed(2) + ' times SCOOPS, correlation ' + o.r.toFixed(2) + ', and ' + Math.round(o.within30 * 100) + '% of cells are within 30%. The two agree on which land demands any for ' + Math.round(o.iou * 100) + '% of it.';
}
function f6pick() {
    var o = f6.cur = f6.list[+$('f6site').value]; f6.pin = null;
    if (o.A) return f6draw();
    Promise.all([f6img('audit/' + o.id + '_a.png'), f6img('audit/' + o.id + '_b.png')]).then(function (d) { o.A = d[0]; o.B = d[1]; if (f6.cur === o) f6draw(); }, function () { $('f6read').textContent = 'The images for this square did not load (the page needs to be opened from the site, not from a file).'; });
}
if ($('f6site')) fetch('audit/index.json').then(function (r) { return r.json(); }).then(function (L) {
    f6.list = L; L.forEach(function (o, i) { var e = document.createElement('option'); e.value = i; e.textContent = o.name + ' (' + o.lat.toFixed(2) + '°N, ' + (-o.lon).toFixed(2) + '°W)'; $('f6site').appendChild(e); });
    $('f6site').addEventListener('input', f6pick);
    ['f6g', 'f6r'].forEach(function (id) {
        var c = $(id), at = function (ev) { var b = c.getBoundingClientRect(); return [clamp(Math.floor((ev.clientX - b.left) / b.width * 400), 0, 399), clamp(Math.floor((ev.clientY - b.top) / b.height * 400), 0, 399)]; };
        c.addEventListener('mousemove', function (ev) { var o = f6.cur; if (!o || !o.A) return; var p = at(ev), i = p[1] * 400 + p[0]; if (!o.B[i * 4 + 2]) return showTip(ev, ['sea']);
            var g = f6kpa(o.A[i * 4]), s = f6kpa(o.A[i * 4 + 1]), vg = o.B[i * 4] / 20, vs = o.B[i * 4 + 1] / 20; showTip(ev, ['map ' + fmtC(g) + (vg ? ', worst size ' + fmtV(Math.pow(10, vg)) : ''), 'SCOOPS ' + fmtC(s) + (vs ? ', worst size ' + fmtV(Math.pow(10, vs)) : '')]); });
        c.addEventListener('mouseleave', hideTip); c.addEventListener('click', function (ev) { f6.pin = at(ev); f6draw(); });
    });
    f6pick();
}, function () { $('f6read').textContent = 'This figure needs the page to be opened from the site, not from a file.'; });
