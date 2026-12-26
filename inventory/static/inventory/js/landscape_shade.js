/* landscape_shade.js — the Preset, retuned for country seen from far off.
 * Global `window.LSLandscape`. First try, 2026-12-24 (Hig).
 *
 * The lidar Preset is hillshade in Hard light over the slope ramp (60 %) over
 * colour bands that repeat every 5 m. At the scale of a mountain range the 5 m
 * bands are noise and the slope of one ~10 m pixel is too. Here the same
 * stack, the same colours and the same blend, with two changes:
 *
 *   bands   repeat every 100 m (the same cyclic ramp, stretched 20 x)
 *   slope   the 60 m slope statistic (steepest diameter of a 60 m circle,
 *           tools/terrain/chord_slope.py), not the gradient of the DEM tile;
 *           baked for the whole planet (tools/terrain/bake_slope_global.py)
 *
 * NOTHING IS COMPUTED TWICE. Bands and hillshade come from a second instance
 * of the shading package (protocol `demshade100`, band interval 100 m), which
 * reads any DEM source the first instance knows (dem_shade_bridge.js keeps the
 * specs). Slope comes from LSSlope.tile('60g'): the global archive
 * `sp_slope_60_global_v2`, z0-z10. This file only puts the three together:
 *
 *     base = bands;  base = mix(base, slopeRGB, 0.6) where the slope has data
 *     out  = hardLight(base, hillshade normalised so flat ground is neutral)
 *
 * which is shade.ts's own order and arithmetic (hillshade read back from an
 * 8-bit grey tile, so it agrees to 1/255).
 *
 * WHAT THE SLOPE PICTURE IS. The bake colours the slope with the ramp, weights
 * each pixel by the ramp's alpha and averages down the pyramid, so a coarse
 * pixel's colour is the mean of the 60 m slope COLOURS under it leaning toward
 * the steep ones (weight 35 on 10 degree ground, 255 from 45 degrees up). The
 * global tiles store that colour opaque; alpha > 0 is the land mask. It is
 * mixed in here at a flat 60 %. The statistic is always from Mapterhorn
 * (3DEP in the US, Copernicus 30 m elsewhere), whatever DEM draws the bands
 * and the shade, on a grid of 38 m or finer, stored to z10 (76 m x cos lat)
 * and enlarged past that. (The first day's version read Alaska's finer
 * `sp_slope_60`, z11 + the in-page z12: SID '60', Z_SLOPE 12 brings it back.)
 * If the archive cannot be read the tile is drawn without slope.
 *
 *   lsland://<source id>/{z}/{x}/{y}?az=315&alt=45&ve=1&hs=1
 *   LSLandscape.register(maplibregl);  LSLandscape.url(id, { az, alt, ve, hs })
 */
window.LSLandscape = (function () {
  'use strict';

  var TILE = 256, STILE = 512, SLOPE_MIX = 0.6, INTERVAL = 100, SID = '60g', Z_SLOPE = 10;
  var PROTO = 'demshade100';
  var DEF = { az: 315, alt: 45, ve: 1, hs: 1 };

  // ---- the 100 m instance of the shading package ---------------------------
  var inst = null, added = {};
  function P() { return window.MapLibreGlDemShade; }
  function instance() {
    if (!inst) inst = new (P().DemShade)({ protocol: PROTO, ramps: { bandInterval: INTERVAL }, tileCacheSize: 160 });
    return inst;
  }
  // A source is registered here the first time it is drawn, from the spec the
  // bridge kept, its `fill` chain first (a survey or the 3DEP bake over
  // Mapterhorn). The promise is held so tiles wait for the registration.
  function ensure(id) {
    if (added[id]) return added[id];
    var spec = window.DemShade && DemShade.sourceSpec && DemShade.sourceSpec(id);
    if (!spec) return Promise.reject(new Error('lsland: no DEM source "' + id + '"'));
    var p = (spec.fill ? ensure(spec.fill) : Promise.resolve()).then(function () {
      return instance().addSource(id, spec);
    });
    added[id] = p;
    p.catch(function () { delete added[id]; });
    return p;
  }

  function url(id, o) {
    o = o || {};
    var q = Object.keys(DEF).map(function (k) { return k + '=' + (o[k] === undefined ? DEF[k] : o[k]); });
    return 'lsland://' + id + '/{z}/{x}/{y}?' + q.join('&');
  }

  // ---- slope colour for one 256 px tile -------------------------------------
  // A 256 px tile at zoom z is one quarter of the 512 px slope tile at z - 1,
  // pixel for pixel. Past the slope's own depth (Z_SLOPE) its last tile is
  // enlarged, bilinear, over land samples only.
  // -> Uint8ClampedArray RGBA (alpha = how strongly the slope applies, 0 = no
  // slope there), or null.
  var slopeWarned = false;
  function slopeFor(z, x, y) {
    if (!window.LSSlope || !LSSlope.tile || z < 1) return Promise.resolve(null);
    var d = Math.max(1, z - Z_SLOPE), n = 1 << d;
    return LSSlope.tile(SID, z - d, x >> d, y >> d).catch(function (e) {
      if (!slopeWarned) { slopeWarned = true; console.warn('lsland: slope archive unreadable, drawing without it', e); }
      return null;
    }).then(function (s) { return s ? enlarge(s, STILE, n, x, y) : null; });
  }
  // The part of tile `s` (S px square, an ancestor n times the width of the
  // tile wanted) that is tile (x, y), as 256 px RGBA; bilinear over the
  // samples that have data.
  function enlarge(s, STILE, n, x, y) {
    {
      var out = new Uint8ClampedArray(TILE * TILE * 4);
      var size = STILE / n, ox = (x & (n - 1)) * size, oy = (y & (n - 1)) * size;
      var i, j, o;
      if (size === TILE) {
        for (j = 0; j < TILE; j++) {
          o = ((oy + j) * STILE + ox) * 4;
          out.set(s.subarray(o, o + TILE * 4), j * TILE * 4);
        }
        return out;
      }
      var k = size / TILE;
      for (j = 0; j < TILE; j++) {
        var v = oy + (j + 0.5) * k - 0.5;
        v = v < 0 ? 0 : v > STILE - 1 ? STILE - 1 : v;
        var j0 = Math.floor(v), j1 = Math.min(STILE - 1, j0 + 1), fv = v - j0;
        for (i = 0; i < TILE; i++) {
          var u = ox + (i + 0.5) * k - 0.5;
          u = u < 0 ? 0 : u > STILE - 1 ? STILE - 1 : u;
          var i0 = Math.floor(u), i1 = Math.min(STILE - 1, i0 + 1), fu = u - i0;
          var a = (j0 * STILE + i0) * 4, b = (j0 * STILE + i1) * 4,
              c = (j1 * STILE + i0) * 4, e = (j1 * STILE + i1) * 4;
          var wa = s[a + 3] ? (1 - fv) * (1 - fu) : 0, wb = s[b + 3] ? (1 - fv) * fu : 0,
              wc = s[c + 3] ? fv * (1 - fu) : 0, we = s[e + 3] ? fv * fu : 0;
          var w = wa + wb + wc + we;
          if (!w) continue;
          o = (j * TILE + i) * 4;
          out[o] = (s[a] * wa + s[b] * wb + s[c] * wc + s[e] * we) / w;
          out[o + 1] = (s[a + 1] * wa + s[b + 1] * wb + s[c + 1] * wc + s[e + 1] * we) / w;
          out[o + 2] = (s[a + 2] * wa + s[b + 2] * wb + s[c + 2] * wc + s[e + 2] * we) / w;
          // Alpha is how much of this pixel the slope's land samples cover,
          // so the colour tapers off across one source pixel at the shore
          // instead of stopping on the enlarged pixel grid (a hard blocky
          // line over a topobathy survey; Hig, 2026-12-25).
          out[o + 3] = Math.round(255 * w);
        }
      }
      return out;
    }
  }

  // ---- a survey's slope, from the survey itself ------------------------------
  // The global slope is land only and ends at Mapterhorn's shoreline, a
  // blocky line across a topobathy survey whose seabed then had no slope
  // colour (Hig, 2026-12-25). So a survey (a PMTiles DEM that is not the
  // context bake) supplies its own: the package's slope of the survey's
  // pyramid at the zoom where a pixel is about 30 m, so the centred
  // difference spans about 60 m, enlarged to the tile wanted. The pyramid's
  // levels are averages, so this is slope at that scale, under water too. It
  // is not the chord statistic of the global layer, but it reads the same on
  // the ramp. Closer in than that zoom it is enlarged; further out it is the
  // slope at the tile's own (coarser) scale. A twin registration without the
  // pre-baked full-resolution slope keeps that from being used here.
  // Where the survey gives nothing (zoomed out past its pyramid), the global
  // layer is used after all.
  var ownTiles = {}, ownOrder = [];
  function ownsSlope(id) {
    var spec = window.DemShade && DemShade.sourceSpec && DemShade.sourceSpec(id);
    return !!(spec && spec.pmtiles && !/^ctx_/.test(id));
  }
  function ensureTwin(id) {
    var tid = id + '~s';
    if (added[tid]) return added[tid];
    var spec = DemShade.sourceSpec(id), copy = {};
    Object.keys(spec).forEach(function (k) { if (k !== 'slope' && k !== 'slopeTiles') copy[k] = spec[k]; });
    var p = ensure(id).then(function () { return instance().addSource(tid, copy); });
    added[tid] = p;
    p.catch(function () { delete added[tid]; });
    return p;
  }
  var canvas1 = null, ctx1 = null;
  function readOne(t) {
    var bmP = (typeof ImageBitmap !== 'undefined' && t instanceof ImageBitmap) ? Promise.resolve(t)
            : createImageBitmap(new Blob([t], { type: 'image/png' }));
    return bmP.then(function (bm) {
      if (!canvas1) {
        canvas1 = document.createElement('canvas');
        canvas1.width = TILE; canvas1.height = TILE;
        ctx1 = canvas1.getContext('2d', { willReadFrequently: true });
      }
      ctx1.clearRect(0, 0, TILE, TILE);
      ctx1.drawImage(bm, 0, 0);
      bm.close && bm.close();
      return new Uint8ClampedArray(ctx1.getImageData(0, 0, TILE, TILE).data);
    });
  }
  function ownSlopeTile(id, z, x, y) {
    var key = id + '/' + z + '/' + x + '/' + y;
    if (ownTiles[key]) return ownTiles[key];
    var p = ensureTwin(id).then(function () {
      var o = P().toOptions({ az: DEF.az, alt: DEF.alt, ve: 1, hs: 0, md: 0, sl: 1, as: 0, bl: 1 });
      var u = inst.tileUrl(id + '~s', o).replace('{z}', z).replace('{x}', x).replace('{y}', y);
      return inst.loadTile(u, new AbortController().signal);     // shared by many tiles: never aborted
    }).then(function (t) { return t ? readOne(t) : null; });
    ownTiles[key] = p;
    ownOrder.push(key);
    if (ownOrder.length > 48) delete ownTiles[ownOrder.shift()];
    p.catch(function () { delete ownTiles[key]; });
    return p;
  }
  function ownSlope(id, z, x, y) {
    var lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * (y + 0.5) / Math.pow(2, z))));
    var zs = Math.max(0, Math.round(Math.log(156543.03 * Math.cos(lat) / 30) / Math.LN2));
    var d = Math.max(0, z - zs), n = 1 << d;
    return ownSlopeTile(id, z - d, x >> d, y >> d).then(function (s) {
      if (!s) return null;
      var any = false;
      for (var q = 3; q < s.length && !any; q += 4) if (s[q]) any = true;
      if (!any) return null;
      return d ? enlarge(s, TILE, n, x, y) : s;
    }).catch(function () { return null; }).then(function (r) {
      return r || slopeFor(z, x, y);
    });
  }

  // ---- compositing -----------------------------------------------------------
  // bands, shade: RGBA 256 x 256 from the package (alpha 0 = no DEM data);
  // slope: RGBA or null. Same order and formulae as the package's shade.ts.
  // Flat ground (2026-12-25, Hig: the bands already show flats, so the ramp's
  // green may not earn its place). 'white' reads 0 to 10 degrees as the ramp's
  // 10 degree white; 'clear' fades the slope colour out to nothing at 0;
  // 'green' is the ramp as baked. Worked from the colour, so no re-bake.
  // localStorage lsland_flat overrides, for comparing (reload after setting).
  var FLAT = 'clear';
  try { var _f = localStorage.getItem('lsland_flat'); if (_f === 'green' || _f === 'clear' || _f === 'white') FLAT = _f; } catch (e) {}

  function composite(bands, shade, slope, o) {
    var out = new Uint8ClampedArray(TILE * TILE * 4);
    var cosZen = Math.sin(o.alt * Math.PI / 180), hs = o.hs;
    for (var q = 0; q < out.length; q += 4) {
      if (!bands[q + 3] || !shade[q + 3]) continue;
      var r = bands[q], g = bands[q + 1], b = bands[q + 2];
      if (slope && slope[q + 3]) {
        var sr = slope[q], sg = slope[q + 1], sb = slope[q + 2], w = SLOPE_MIX * slope[q + 3] / 255;
        if (FLAT !== 'green') {
          // How much of the ramp's flat-ground green (0,151,8) is in this
          // colour: 1 at 0 degrees, 0 from 10 degrees (white) up. Linear, so
          // it also holds for the averaged pixels of the low zooms.
          var gf = (sg - Math.max(sr, sb)) / 143;
          if (gf > 0) {
            if (gf > 1) gf = 1;
            sr += gf * 255; sg += gf * 104; sb += gf * 247;   // green -> white
            if (FLAT === 'clear') w *= 1 - gf;
          }
        }
        r += (sr - r) * w; g += (sg - g) * w; b += (sb - b) * w;
      }
      if (hs > 0) {
        var t = 0.5 * (shade[q] / 255) / cosZen;
        if (t > 1) t = 1;
        r += (hard(r, t) - r) * hs; g += (hard(g, t) - g) * hs; b += (hard(b, t) - b) * hs;
      }
      out[q] = r; out[q + 1] = g; out[q + 2] = b; out[q + 3] = 255;
    }
    return out;
  }
  function hard(base, top) {
    var v = base / 255;
    return 255 * (top <= 0.5 ? 2 * v * top : 1 - 2 * (1 - v) * (1 - top));
  }

  // Two package tiles side by side on one canvas, read back in one go.
  var canvas = null, ctx = null;
  function readPair(a, b) {
    var toBitmap = function (t) {
      return (typeof ImageBitmap !== 'undefined' && t instanceof ImageBitmap) ? Promise.resolve(t)
           : createImageBitmap(new Blob([t], { type: 'image/png' }));
    };
    return Promise.all([toBitmap(a), toBitmap(b)]).then(function (bm) {
      if (!canvas) {
        canvas = document.createElement('canvas');
        canvas.width = TILE * 2; canvas.height = TILE;
        ctx = canvas.getContext('2d', { willReadFrequently: true });
      }
      ctx.clearRect(0, 0, TILE * 2, TILE);
      ctx.drawImage(bm[0], 0, 0); ctx.drawImage(bm[1], TILE, 0);
      // The package makes a new bitmap for every answer, so these are ours.
      bm[0].close && bm[0].close(); bm[1].close && bm[1].close();
      var d = ctx.getImageData(0, 0, TILE * 2, TILE).data;
      var A = new Uint8ClampedArray(TILE * TILE * 4), B = new Uint8ClampedArray(TILE * TILE * 4);
      for (var j = 0; j < TILE; j++) {
        var row = j * TILE * 8;
        A.set(d.subarray(row, row + TILE * 4), j * TILE * 4);
        B.set(d.subarray(row + TILE * 4, row + TILE * 8), j * TILE * 4);
      }
      return [A, B];
    });
  }

  function parse(u) {
    var m = /^lsland:\/\/([^/?#]+)\/(\d+)\/(\d+)\/(\d+)(?:\?([^#]*))?$/.exec(u);
    if (!m) return null;
    var o = { az: DEF.az, alt: DEF.alt, ve: DEF.ve, hs: DEF.hs };
    (m[5] || '').split('&').forEach(function (kv) {
      var p = kv.split('='), v = +p[1];
      if (p[0] in DEF && p[1] !== undefined && p[1] !== '' && isFinite(v)) o[p[0]] = v;
    });
    return { id: decodeURIComponent(m[1]), z: +m[2], x: +m[3], y: +m[4], o: o };
  }

  // The RGBA of one tile, or null where the DEM has nothing.
  function render(u, signal) {
    var t = parse(u);
    if (!t) return Promise.reject(new Error('lsland: bad url ' + u));
    return ensure(t.id).then(function () {
      var zxy = function (s) { return s.replace('{z}', t.z).replace('{x}', t.x).replace('{y}', t.y); };
      var opt = function (hs, md) {
        return P().toOptions({ az: t.o.az, alt: t.o.alt, ve: t.o.ve, hs: hs, md: md, sl: 0, as: 0, bl: 1 });
      };
      return Promise.all([
        inst.loadTile(zxy(inst.tileUrl(t.id, opt(0, 1))), signal),       // bands alone
        inst.loadTile(zxy(inst.tileUrl(t.id, opt(1, 0))), signal),       // grey hillshade alone
        ownsSlope(t.id) ? ownSlope(t.id, t.z, t.x, t.y) : slopeFor(t.z, t.x, t.y)
      ]);
    }).then(function (r) {
      if (!r[0] || !r[1]) return null;
      return readPair(r[0], r[1]).then(function (px) { return composite(px[0], px[1], r[2], t.o); });
    });
  }

  function loader(params, abortController) {
    return render(params.url, abortController && abortController.signal).then(function (rgba) {
      if (!rgba) return { data: null };
      return createImageBitmap(new ImageData(rgba, TILE, TILE)).then(function (bm) { return { data: bm }; });
    });
  }

  var registered = false;
  function register(gl) {
    if (registered || !gl.addProtocol || !P()) return;
    registered = true;
    gl.addProtocol('lsland', loader);
  }

  return { register: register, url: url, interval: INTERVAL,
           // For the console or a headless probe: one tile's RGBA, and the pieces.
           _render: render, _composite: composite, _slopeFor: slopeFor, _instance: instance };
})();
