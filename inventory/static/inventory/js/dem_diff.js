/* dem_diff.js — ArcticDEM minus Mapterhorn (USGS 3DEP in Alaska), computed
 * in the page. Global `window.LSDemDiff`. The row the site ships reads the
 * statewide bake (`bake` below); the two live variants are the prototypes it
 * came from (2026-12-17), kept on the dev machine: every tile of theirs is
 * two live reads and a subtraction.
 *
 *   lsdemdiff://adem-mt/{z}/{x}/{y}      LSDemDiff.register(maplibregl)
 *   lsdemdiff://adem-mt-fit/{z}/{x}/{y}  the same after removing the horizontal
 *                                        shift between the two, fitted per tile
 *   lsdemdiff://bake/{z}/{x}/{y}         the statewide bake's value tiles,
 *                                        coloured here (z3-z12; see bakedTile)
 *
 * Both DEMs come through dem_read.js, so the heights are the ones the profile
 * and the probe show: ArcticDEM as PGC's orthometric heights moved to NAVD88
 * inside Alaska, Mapterhorn as published (NAVD88 in Alaska). A 512 px tile at
 * zoom z is one Mapterhorn tile and one 512 px export of the same square from
 * PGC's image service, so the two grids share pixel centres and nothing is
 * resampled here. Deepest zoom 13 (about 4.8 m a pixel at 60°N), Mapterhorn's
 * deepest in Alaska; where it stops at z12 (Yukon) the z12 parent is enlarged.
 *
 * Clear where either DEM has no data, and where Mapterhorn is at or below
 * 0 m (its sea). What the live service cannot give, and a bake could:
 * ArcticDEM's data mask (its fill over lakes reads as data here) and the
 * dates of the strips behind each pixel.
 *
 * Colour: ColorBrewer PRGn as the lidar viewer's difference uses it, green =
 * ArcticDEM higher, purple = ArcticDEM lower. The scale is square-root, to
 * RANGE_M (50 m; 20 m with the shift removed), so small and large steps are
 * both visible; opacity rises with the size of the difference, so agreement
 * lets the map show through. Grey: land where ArcticDEM has no data.
 *
 * Zooms 11 to 13 only. The subtraction is done at 13 and coarser tiles are
 * its mean (see diffTile), so what shows zoomed out is what shows zoomed in.
 */
window.LSDemDiff = (function () {
  'use strict';

  var TILE = 512, Z_MAX = 13, Z_MIN = 11, CACHE_TILES = 48, MADE_TILES = 96;
  // Metres at which the colour saturates. With the shift removed the slopes
  // go quiet, so that row can afford a scale that shows smaller changes.
  var RANGE_M = { 'adem-mt': 50, 'adem-mt-fit': 20, 'bake': 20 };
  // PRGn, 11 classes, purple (negative) to green (positive).
  var PRGN = [[64, 0, 75], [118, 42, 131], [153, 112, 171], [194, 165, 207], [231, 212, 232], [247, 247, 247],
              [217, 240, 211], [166, 219, 160], [90, 174, 97], [27, 120, 55], [0, 68, 27]];

  var LUT = null;                         // 1001 entries over t = -1 .. 1
  function lut() {
    if (LUT) return LUT;
    LUT = new Uint8ClampedArray(1001 * 4);
    for (var i = 0; i <= 1000; i++) {
      var t = i / 500 - 1, f = (t + 1) / 2 * (PRGN.length - 1);
      var k = Math.min(PRGN.length - 2, Math.floor(f)), u = f - k, a = PRGN[k], b = PRGN[k + 1];
      for (var c = 0; c < 3; c++) LUT[i * 4 + c] = a[c] + (b[c] - a[c]) * u + 0.5;
      LUT[i * 4 + 3] = Math.min(255, 50 + 330 * Math.abs(t));
    }
    return LUT;
  }

  // dem_read.js keeps every tile it has decoded (right for a profile, which
  // asks for a handful). An overlay pans through hundreds of megabyte-sized
  // tiles, so the ones asked for here are handed back once they are old.
  var held = [];
  function read(source, z, x, y) {
    var p = LSDemRead.tileFor(source, z, x, y), key = source.id + '/' + z + '/' + x + '/' + y;
    var at = -1;
    for (var i = 0; i < held.length; i++) if (held[i].key === key) { at = i; break; }
    if (at >= 0) held.splice(at, 1);
    held.push({ key: key, source: source, z: z, x: x, y: y });
    while (held.length > CACHE_TILES) {
      var old = held.shift();
      LSDemRead.dropTile(old.source, old.z, old.x, old.y);
    }
    return p;
  }

  // Mapterhorn at z/x/y as TILE x TILE heights; the parent enlarged (bilinear)
  // where the publisher's depth stops one level short.
  function reference(z, x, y) {
    var MT = LSDemRead.MAPTERHORN;
    return read(MT, z, x, y).then(function (t) {
      if (t && t.w === TILE) return t.data;
      if (z < 1) return null;
      return read(MT, z - 1, x >> 1, y >> 1).then(function (p) {
        if (!p || p.w !== TILE) return null;
        var out = new Float32Array(TILE * TILE), half = TILE / 2, ox = (x & 1) * half, oy = (y & 1) * half, d = p.data;
        for (var j = 0; j < TILE; j++) {
          var fy = oy + (j + 0.5) / 2 - 0.5, y0 = Math.max(0, Math.min(TILE - 2, Math.floor(fy))), wy = fy - y0;
          for (var i = 0; i < TILE; i++) {
            var fx = ox + (i + 0.5) / 2 - 0.5, x0 = Math.max(0, Math.min(TILE - 2, Math.floor(fx))), wx = fx - x0;
            var q = y0 * TILE + x0;
            out[j * TILE + i] = (d[q] * (1 - wx) + d[q + 1] * wx) * (1 - wy) +
                                (d[q + TILE] * (1 - wx) + d[q + TILE + 1] * wx) * wy;
          }
        }
        return out;
      });
    });
  }

  function tileNorthLat(z, y) {
    return Math.atan(Math.sinh(Math.PI * (1 - 2 * y / Math.pow(2, z)))) * 180 / Math.PI;
  }

  // ---- horizontal shift between two grids ----------------------------------
  // Where A is R moved sideways by a little, A(c, r) = R(c + sx, r + sy), the
  // difference is the shift times R's gradient: A - R = sx dR/dc + sy dR/dr + k.
  // One least-squares fit per block gives (sx, sy, k), in pixels and metres.
  // Robust by repetition: fit, drop what sits beyond three scaled median
  // deviations of the residual, fit again; so ice that has thinned, trees and
  // ridge errors do not steer it. Ground flatter than 12 degrees is left out:
  // it says little about a shift, and it is where glacier tongues are. On
  // ice, thinning that grows down-glacier looks to this fit like a shift (at
  // 5 degrees it moved whole quarters of Grewingk Glacier, 2026-12-17, and
  // the quarters showed as blocks). `sea`: R at or below 0 is not ground.
  function gradients(R, n) {
    var gx = new Float32Array(n * n), gy = new Float32Array(n * n);
    for (var r = 1; r < n - 1; r++) for (var c = 1, k = r * n + 1; c < n - 1; c++, k++) {
      gx[k] = (R[k + 1] - R[k - 1]) / 2; gy[k] = (R[k + n] - R[k - n]) / 2;
    }
    return { gx: gx, gy: gy };
  }
  function solve3(m, v) {                 // symmetric 3x3, Cramer; null if singular
    var a = m[0], b = m[1], c = m[2], d = m[3], e = m[4], f = m[5];   // [a b c; b d e; c e f]
    var det = a * (d * f - e * e) - b * (b * f - e * c) + c * (b * e - d * c);
    if (!(Math.abs(det) > 1e-9)) return null;
    return [(v[0] * (d * f - e * e) - b * (v[1] * f - e * v[2]) + c * (v[1] * e - d * v[2])) / det,
            (a * (v[1] * f - e * v[2]) - v[0] * (b * f - e * c) + c * (b * v[2] - v[1] * c)) / det,
            (a * (d * v[2] - v[1] * e) - b * (b * v[2] - v[1] * c) + v[0] * (b * e - d * c)) / det];
  }
  // One block [c0, c1) x [r0, r1) of an n x n pair. pxM: metres a pixel.
  // -> {sx, sy, k, n, nmad} (sx, sy in pixels) or null when there is too
  // little sloping ground to say.
  function fitBlock(A, R, g, n, c0, r0, c1, r1, pxM, sea) {
    var minSlope = 0.2126 * pxM, clip = Infinity, p = null, used = 0, nmad = NaN;
    c0 = Math.max(1, c0); r0 = Math.max(1, r0); c1 = Math.min(n - 1, c1); r1 = Math.min(n - 1, r1);
    for (var it = 0; it < 5; it++) {
      var m = [0, 0, 0, 0, 0, 0], v = [0, 0, 0], res = [], cnt = 0;
      for (var r = r0; r < r1; r++) for (var c = c0, k = r * n + c0; c < c1; c++, k++) {
        var a = A[k], gx = g.gx[k], gy = g.gy[k], d = a - R[k];
        if (!(d === d) || !(gx === gx) || !(gy === gy) || (sea && !(R[k] > 0))) continue;
        if (gx * gx + gy * gy < minSlope * minSlope) continue;
        var e = p ? d - p[0] * gx - p[1] * gy - p[2] : 0;
        if (e > clip || e < -clip) continue;
        m[0] += gx * gx; m[1] += gx * gy; m[2] += gx; m[3] += gy * gy; m[4] += gy; m[5] += 1;
        v[0] += gx * d; v[1] += gy * d; v[2] += d; cnt++;
        if (p && ((k * 7) & 3) === 0) res.push(e);
      }
      if (cnt < 0.1 * (c1 - c0) * (r1 - r0)) return null;
      if (p) {                              // residual spread of the fit just used -> the next clip
        res.sort(function (x, y) { return x - y; });
        var med = res[res.length >> 1] || 0;
        for (var i = 0; i < res.length; i++) res[i] = Math.abs(res[i] - med);
        res.sort(function (x, y) { return x - y; });
        nmad = 1.4826 * (res[res.length >> 1] || 0);
        clip = 3 * Math.max(nmad, 0.3);
      }
      var q = solve3(m, v);
      if (!q) return null;
      p = q; used = cnt;
    }
    if (Math.abs(p[0]) > 4 || Math.abs(p[1]) > 4) return null;     // not a small shift: do not trust it
    return { sx: p[0], sy: p[1], k: p[2], n: used, nmad: nmad };
  }
  // Shifts for the four quarters of a tile; a quarter that cannot be fitted
  // takes the whole tile's, and a tile that cannot be fitted is left alone.
  function fitTile(A, R, n, pxM, sea) {
    var g = gradients(R, n), h = n / 2;
    var whole = fitBlock(A, R, g, n, 0, 0, n, n, pxM, sea) || { sx: 0, sy: 0, k: 0, n: 0, nmad: NaN, none: true };
    var q = [];
    for (var j = 0; j < 2; j++) for (var i = 0; i < 2; i++) {
      q.push(fitBlock(A, R, g, n, i * h, j * h, (i + 1) * h, (j + 1) * h, pxM, sea) || whole);
    }
    return { whole: whole, q: q };
  }
  // R read at (c + sx, r + sy), the shift running smoothly between the four
  // quarter centres. Edges repeat; a sample touching sea or a void is NaN.
  function resample(R, n, f, sea) {
    var out = new Float32Array(n * n), h = n / 2, q = f.q;
    for (var r = 0; r < n; r++) {
      var wy = Math.max(0, Math.min(1, (r + 0.5 - h / 2) / h));
      for (var c = 0; c < n; c++) {
        var wx = Math.max(0, Math.min(1, (c + 0.5 - h / 2) / h));
        var sx = (q[0].sx * (1 - wx) + q[1].sx * wx) * (1 - wy) + (q[2].sx * (1 - wx) + q[3].sx * wx) * wy;
        var sy = (q[0].sy * (1 - wx) + q[1].sy * wx) * (1 - wy) + (q[2].sy * (1 - wx) + q[3].sy * wx) * wy;
        var fx = Math.max(0, Math.min(n - 1, c + sx)), fy = Math.max(0, Math.min(n - 1, r + sy));
        var x0 = Math.min(n - 2, Math.floor(fx)), y0 = Math.min(n - 2, Math.floor(fy)), u = fx - x0, w = fy - y0;
        var k = y0 * n + x0, v00 = R[k], v10 = R[k + 1], v01 = R[k + n], v11 = R[k + n + 1];
        out[r * n + c] = (sea && !(v00 > 0 && v10 > 0 && v01 > 0 && v11 > 0)) ? NaN
          : (v00 * (1 - u) + v10 * u) * (1 - w) + (v01 * (1 - u) + v11 * u) * w;
      }
    }
    return out;
  }
  // Fit, move R, fit what is left, add: the second pass matters because the
  // shifts found are over a pixel, past where the straight-line rule is exact.
  function register2(A, R, n, pxM, sea) {
    var f1 = fitTile(A, R, n, pxM, sea);
    var f2 = fitTile(A, resample(R, n, f1, sea), n, pxM, sea);
    var add = function (a, b) { return { sx: a.sx + b.sx, sy: a.sy + b.sy, k: b.k, n: b.n, nmad: b.nmad, none: a.none && b.none }; };
    var f = { whole: add(f1.whole, f2.whole), q: f1.q.map(function (a, i) { return add(a, f2.q[i]); }) };
    return { fit: f, moved: resample(R, n, f, sea) };
  }
  function pixelMetres(z, y) {              // ground metres a pixel at the tile's middle row
    var lat = tileNorthLat(z + 1, 2 * y + 1) * Math.PI / 180;
    return 2 * Math.PI * 6378137 * Math.cos(lat) / (TILE * Math.pow(2, z));
  }

  // ArcticDEM − Mapterhorn for one tile, metres; NaN where there is nothing
  // to show. null when the whole tile is empty. `fit`: first move Mapterhorn
  // by the horizontal shift fitted within this tile.
  function baseTile(z, x, y, fit) {
    if (!LSDemRead.arcticCovers(tileNorthLat(z, y))) return Promise.resolve(null);
    return reference(z, x, y).then(function (ref) {
      if (!ref) return null;
      var land = false;
      for (var i = 0; i < ref.length; i++) if (ref[i] > 0) { land = true; break; }
      if (!land) return null;                         // open sea: PGC is not asked
      return read(LSDemRead.ARCTICDEM_512, z, x, y).then(function (a) {
        if (!a || a.w !== TILE || a.h !== TILE) return null;
        return run({ A: a.data, R: ref, n: TILE, pxM: pixelMetres(z, y), fit: !!fit });
      });
    });
  }
  // One tile's arithmetic: (fit and move R,) subtract. Runs in a worker; the
  // fit is a few hundred milliseconds a tile, and a z11 tile is sixteen.
  // -> Float32Array, or null when nothing in it shows.
  function subtract(m) {
    var A = m.A, R0 = m.R, n = m.n, R = m.fit ? register2(A, R0, n, m.pxM, true).moved : R0;
    var out = new Float32Array(n * n), any = false;
    for (var k = 0; k < out.length; k++) {
      var r = R[k], v = A[k];
      if (r > 0 && v === v) { out[k] = v - r; any = true; }
      else if (R0[k] > 0 && !(v === v)) { out[k] = -Infinity; any = true; }   // VOID: land, ArcticDEM has nothing
      else out[k] = NaN;
    }
    return any ? out : null;
  }
  // The pool. A and R are COPIED to the worker, not transferred: they are
  // dem_read.js's cached tiles, and the profile may be reading them.
  var pool = null, waiting = [], jobs = {}, jobId = 0;
  function workers() {
    if (pool !== null) return pool;
    pool = [];
    try {
      var src = [gradients, solve3, fitBlock, fitTile, resample, register2, subtract].map(String).join('\n') +
        '\nonmessage=function(e){var o=subtract(e.data.m);postMessage({id:e.data.id,o:o},o?[o.buffer]:[]);};';
      var url = URL.createObjectURL(new Blob([src], { type: 'text/javascript' }));
      var cnt = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1));
      for (var i = 0; i < cnt; i++) {
        var wk = new Worker(url);
        wk.idle = true;
        wk.onmessage = (function (w) {
          return function (e) {
            w.idle = true;
            var res = jobs[e.data.id]; delete jobs[e.data.id];
            if (res) res(e.data.o);
            next();
          };
        })(wk);
        pool.push(wk);
      }
    } catch (err) { pool = []; }
    return pool;
  }
  function next() {
    var free = pool.filter(function (w) { return w.idle; })[0];
    if (!free || !waiting.length) return;
    var job = waiting.shift();
    free.idle = false;
    jobs[job.id] = job.res;
    free.postMessage({ id: job.id, m: job.m });
    next();
  }
  function run(m) {
    if (!workers().length) return Promise.resolve(subtract(m));
    return new Promise(function (res) { waiting.push({ id: ++jobId, m: m, res: res }); next(); });
  }

  // Every tile shown is the full-resolution difference, averaged. PGC's
  // service does not average when asked for a coarse tile (it samples: its z9
  // tile sat 12 m, scaled median deviation, from the mean of its own z11 data
  // at 68.3N 149.6W, 2026-12-17) while Mapterhorn's pyramid does, so a
  // difference of two coarse tiles shows discrepancies that are not in the
  // data. So the subtraction, and the shift fit, happen only at Z_MAX; a tile
  // above it is the mean of its four children. That is 4 PGC exports for a
  // z12 tile and 16 for z11, which is as far as a live read can go (Z_MIN);
  // anything coarser needs the bake.
  var VOID = -Infinity;                   // land where ArcticDEM is void: drawn grey, never averaged
  var made = new Map();                   // variant/z/x/y -> Promise<Float32Array | null>
  function diffTile(z, x, y, fit) {
    var key = (fit ? 'f/' : 'r/') + z + '/' + x + '/' + y, p = made.get(key);
    if (p) { made.delete(key); made.set(key, p); return p; }
    if (z >= Z_MAX) p = baseTile(z, x, y, fit);
    else if (z < Z_MIN) p = Promise.resolve(null);
    else {
      p = Promise.all([[0, 0], [1, 0], [0, 1], [1, 1]].map(function (k) {
        return diffTile(z + 1, 2 * x + k[0], 2 * y + k[1], fit);
      })).then(function (kids) {
        var out = new Float32Array(TILE * TILE).fill(NaN), h = TILE / 2, any = false;
        kids.forEach(function (d, q) {
          if (!d) return;
          var ox = (q & 1) * h, oy = (q >> 1) * h;
          for (var r = 0; r < h; r++) for (var c = 0; c < h; c++) {
            var i = 2 * r * TILE + 2 * c, sum = 0, n = 0, voids = 0;
            for (var t = 0; t < 4; t++) {
              var v = d[i + (t & 1) + (t >> 1) * TILE];
              if (v === VOID) voids++; else if (v === v) { sum += v; n++; }
            }
            if (n >= 2) { out[(oy + r) * TILE + ox + c] = sum / n; any = true; }
            else if (voids) { out[(oy + r) * TILE + ox + c] = VOID; any = true; }
          }
        });
        return any ? out : null;
      });
    }
    p = p.catch(function () { made.delete(key); return null; });
    made.set(key, p);
    while (made.size > MADE_TILES) made.delete(made.keys().next().value);
    return p;
  }

  // ---- the statewide bake (tools/terrain/demdiff/bake_demdiff.py) ---------------
  // Value tiles, z5-z12: R,G = round(metres * 10) + 32768; alpha 0 = no data;
  // blue 255 = land where ArcticDEM is void. Coloured here like the live rows.
  var bakeArchive = null;
  function bakedTile(z, x, y) {
    if (!bakeArchive) bakeArchive = new pmtiles.PMTiles(location.origin + '/overlays/dem_diff_adem_3dep.pmtiles');
    return bakeArchive.getZxy(z, x, y).then(function (res) {
      if (!res || !res.data) return null;
      return createImageBitmap(new Blob([res.data], { type: 'image/png' }),
                               { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }).then(function (bm) {
        var c = document.createElement('canvas');
        c.width = bm.width; c.height = bm.height;
        var ctx = c.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(bm, 0, 0);
        var px = ctx.getImageData(0, 0, c.width, c.height).data, out = new Float32Array(c.width * c.height);
        for (var i = 0, j = 0; j < out.length; i += 4, j++) {
          out[j] = px[i + 3] < 255 ? NaN : px[i + 2] === 255 ? VOID : (px[i] * 256 + px[i + 1] - 32768) / 10;
        }
        return out;
      });
    });
  }

  function colour(d, range) {
    var l = lut(), rgba = new Uint8ClampedArray(TILE * TILE * 4);
    for (var k = 0; k < d.length; k++) {
      var v = d[k], o = k * 4;
      if (v !== v) continue;
      if (v === VOID) { rgba[o] = rgba[o + 1] = rgba[o + 2] = 120; rgba[o + 3] = 120; continue; }
      var t = Math.sqrt(Math.min(1, Math.abs(v) / range));
      var i = Math.round((v < 0 ? -t : t) * 500 + 500) * 4;
      rgba[o] = l[i]; rgba[o + 1] = l[i + 1]; rgba[o + 2] = l[i + 2]; rgba[o + 3] = l[i + 3];
    }
    return rgba;
  }

  function encode(rgba) {
    var c = document.createElement('canvas');
    c.width = c.height = TILE;
    c.getContext('2d').putImageData(new ImageData(rgba, TILE, TILE), 0, 0);
    return new Promise(function (resolve, reject) {
      c.toBlob(function (b) { b ? b.arrayBuffer().then(resolve, reject) : reject(new Error('lsdemdiff toBlob')); }, 'image/png');
    });
  }

  var blank = null;
  function loader(params, abortController) {
    var p = params.url.replace('lsdemdiff://', '').split('/');
    var z = +p[1], x = +p[2], y = +p[3];
    if (!(p[0] in RANGE_M) || z > Z_MAX) return Promise.reject(new Error('lsdemdiff: no such tile ' + params.url));
    return (p[0] === 'bake' ? bakedTile(z, x, y) : diffTile(z, x, y, p[0] === 'adem-mt-fit')).then(function (d) {
      if (abortController && abortController.signal && abortController.signal.aborted) return { data: null };
      // No tile there (sea, or outside the bake): a clear tile, so the map
      // counts it loaded. With { data: null } it stays "loading" for good.
      if (!d) return (blank = blank || encode(new Uint8ClampedArray(TILE * TILE * 4))).then(function (buf) { return { data: buf.slice(0) }; });
      return encode(colour(d, RANGE_M[p[0]])).then(function (buf) { return { data: buf }; });
    });
  }

  function register(gl) { if (gl.addProtocol) gl.addProtocol('lsdemdiff', loader); }

  // Console check: the difference at one point, and the numbers behind it.
  function _at(lon, lat, z) {
    z = z || Z_MAX;
    var n = Math.pow(2, z), la = lat * Math.PI / 180;
    var fx = (lon + 180) / 360 * n, fy = (1 - Math.log(Math.tan(la) + 1 / Math.cos(la)) / Math.PI) / 2 * n;
    var x = Math.floor(fx), y = Math.floor(fy);
    return diffTile(z, x, y, false).then(function (d) {
      var k = Math.floor((fy - y) * TILE) * TILE + Math.floor((fx - x) * TILE);
      return { tile: [z, x, y], diff_m: d ? d[k] : null };
    });
  }

  // Console checks for the shift. Any source dem_read.js knows, as a TILE px
  // grid of tile z/x/y (a 256 px pyramid is read one level down).
  function _grid(source, z, x, y) {
    return LSDemRead.tileFor(source, z, x, y).then(function (t) {
      if (t && t.w === TILE) return t.data;
      var kids = [[0, 0], [1, 0], [0, 1], [1, 1]];
      return Promise.all(kids.map(function (k) { return LSDemRead.tileFor(source, z + 1, 2 * x + k[0], 2 * y + k[1]); }))
        .then(function (ts) {
          var out = new Float32Array(TILE * TILE).fill(NaN), h = TILE / 2, any = false;
          ts.forEach(function (tt, i) {
            if (!tt || tt.w !== h) return;
            any = true;
            for (var r = 0; r < h; r++) out.set(tt.data.subarray(r * h, (r + 1) * h), (kids[i][1] * h + r) * TILE + kids[i][0] * h);
          });
          return any ? out : null;
        });
    });
  }
  // Where `moving` sits relative to `fixed` over one tile, in metres east and
  // north: {east: 5} means the moving DEM's terrain is 5 m EAST of the fixed
  // one's. (A(c, r) = R(c + sx, r + sy) puts R's features at -s in A; here A is
  // `moving` and R is `fixed`, and rows count southward.)
  function _offset(moving, fixed, z, x, y) {
    return Promise.all([_grid(moving, z, x, y), _grid(fixed, z, x, y)]).then(function (g) {
      if (!g[0] || !g[1]) return null;
      var pxM = pixelMetres(z, y), sea = fixed.sea !== undefined;
      var f = register2(g[0], g[1], TILE, pxM, sea).fit;
      var m = function (b) { return b.none ? null : { east: -b.sx * pxM, north: b.sy * pxM, up: b.k, n: b.n, nmad: b.nmad }; };
      return { whole: m(f.whole), quarters: f.q.map(m), pixel_m: pxM };
    });
  }

  // CSS for a key: the ramp at these differences (metres).
  function keyStops(variant) {
    var range = RANGE_M[variant || 'adem-mt'];
    return [-1, -0.4, -0.1, -0.02, 0, 0.02, 0.1, 0.4, 1].map(function (f) {
      var m = f * range, t = Math.sqrt(Math.abs(f)) * (f < 0 ? -1 : 1), i = Math.round(t * 500 + 500) * 4, l = lut();
      return { m: m, rgb: [l[i], l[i + 1], l[i + 2]] };
    });
  }

  return { register: register, diffTile: diffTile, keyStops: keyStops, RANGE_M: RANGE_M, Z_MAX: Z_MAX, Z_MIN: Z_MIN, TILE: TILE, _at: _at, _offset: _offset, _grid: _grid, bakedTile: bakedTile };
})();
