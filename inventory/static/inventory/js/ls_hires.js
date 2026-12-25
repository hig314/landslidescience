/* ls_hires.js -- "Full screen resolution": raster layers at the display's
 * own pixels (window.LSHiRes). Shared by /inventory/ and /lidar/.
 *
 * WHY. MapLibre draws its canvas at the device pixel ratio, so lines, dots
 * and labels are already sharp on a 2x ("retina") screen. Raster tiles are
 * not: the tile zoom comes from the map zoom and the source's declared
 * tileSize in CSS pixels, so a 256 px tile is stretched over 512 screen
 * pixels. Declaring half the tileSize asks for one zoom deeper and packs
 * the same images into a quarter of the area: the move ls_export.js makes
 * for a PNG (its header has the arithmetic), here on the live map.
 *
 * COST. Four times the tiles for every raster layer on screen, and four
 * times the in-browser shading. Off by default; kept per browser in
 * localStorage (ls_hires), never in the URL, since it is about the reader's
 * screen and not about the view. No gain once a layer is at its deepest zoom.
 *
 * LEFT ALONE. raster-dem sources (the 3D mesh, not a picture), and any
 * source whose tiles are a WMS request ({bbox-epsg-3857}): those are other
 * people's map servers, several of them slow already, and each tile is a
 * rendering job for them.
 *
 * HOW. attach(map) wraps that map's addSource and setStyle, and style() does
 * the same for the style handed to the constructor; the switch reloads the
 * page, which restores its own view. Nothing on the live maps feeds
 * getStyle() back in, so a source is never halved twice; the export does read
 * getStyle(), and calls restore() first.
 */
window.LSHiRes = (function () {
  'use strict';
  var KEY = 'ls_hires';
  function on() {
    try { return localStorage.getItem(KEY) === '1'; } catch (e) { return false; }
  }
  function eligible(src) {
    if (!src || src.type !== 'raster') return false;
    var t = src.tiles || [];
    for (var i = 0; i < t.length; i++) if (String(t[i]).indexOf('{bbox-epsg-3857}') >= 0) return false;
    return true;
  }
  function scaled(src, f) {
    if (!eligible(src)) return src;
    var out = {};
    Object.keys(src).forEach(function (k) { out[k] = src[k]; });
    out.tileSize = Math.max(64, Math.round((src.tileSize || 512) * f));
    return out;
  }
  function mapStyle(style, f) {
    if (!style || typeof style !== 'object' || !style.sources) return style;
    var out = {};
    Object.keys(style).forEach(function (k) { out[k] = style[k]; });
    out.sources = {};
    Object.keys(style.sources).forEach(function (id) { out.sources[id] = scaled(style.sources[id], f); });
    return out;
  }
  /** A source spec as the map should get it. */
  function source(src) { return on() ? scaled(src, 0.5) : src; }
  /** A style object as the map should get it (URL styles pass through). */
  function style(s) { return on() ? mapStyle(s, 0.5) : s; }
  /** Undo style() on what getStyle() returned (for the export's own sums). */
  function restore(s) { return on() ? mapStyle(s, 2) : s; }
  function attach(map) {
    if (!on() || !map || map.__lsHiRes) return map;
    map.__lsHiRes = true;
    var add = map.addSource, set = map.setStyle;
    map.addSource = function (id, src) { return add.call(this, id, scaled(src, 0.5)); };
    map.setStyle = function (s) {
      var a = Array.prototype.slice.call(arguments);
      a[0] = mapStyle(s, 0.5);
      return set.apply(this, a);
    };
    return map;
  }
  /** Wire a checkbox: shows the state, stores a change and reloads. */
  function bind(box) {
    if (!box) return;
    box.checked = on();
    box.addEventListener('change', function () {
      try {
        if (box.checked) localStorage.setItem(KEY, '1'); else localStorage.removeItem(KEY);
      } catch (e) { return; }
      location.reload();
    });
  }
  return { on: on, source: source, style: style, restore: restore, attach: attach, bind: bind };
})();
