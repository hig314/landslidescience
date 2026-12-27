/* sb_sections.js — folding sections of the /inventory/ sidebar and its pane
 * panels (2026-12-15).
 *
 * One remembered state (localStorage 'ls_sb_sections', per browser; never
 * read or written in embed mode) and one piece of code for three things:
 *
 *   Sections       <details class="sb-sec" data-sec="KEY">, either written in
 *                  home.html (the sections every pane shares: other
 *                  inventories, reference layers, the wiper) or made by
 *                  LSSections.make() (the per-pane ones: base maps, overlays,
 *                  elevation & imagery, built by map.js _paneSections for the
 *                  sidebar, the wiper's right-pane panel and the analysis
 *                  left-pane panel alike). Each summary carries a .sb-status
 *                  that says what is on inside, so a folded section still
 *                  reports itself: the basemap's name, or "N on". Counted by
 *                  the section's own _sbCount where its builder set one (the
 *                  overlay and lidar state), else from its ticked boxes (a
 *                  box marked data-nocount is a show-all switch, not a layer).
 *   Inventory tab  an <li data-fold="..."> heading folds the list items after
 *                  it, up to the next such heading. Folding hides controls,
 *                  never changes a filter; the pinned FILTERED note still
 *                  says when one is in force.
 *
 * map.js calls LSSections.init({map}) once; make() and sync() work before it.
 */
(function () {
    'use strict';
    var KEY = 'ls_sb_sections';
    var EMBED = !!window.LS_EMBED;
    var state = {};
    if (!EMBED) try { state = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) {}
    function save() {
        if (!EMBED) try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {}
    }

    // Open as remembered (else as written / as `defOpen`), and remember.
    function adopt(d) {
        if (d._sbAdopted) return;
        d._sbAdopted = true;
        var k = d.getAttribute('data-sec');
        if (state[k] !== undefined) d.open = !!state[k];
        d.addEventListener('toggle', function () { state[k] = d.open; save(); });
    }

    // A section made in code: {el, body}. Same markup as home.html's.
    function make(key, title, defOpen) {
        var d = document.createElement('details');
        d.className = 'sb-sec';
        d.setAttribute('data-sec', key);
        d.open = !!defOpen;
        var s = document.createElement('summary');
        var t = document.createElement('span'); t.className = 'sb-title'; t.textContent = title;
        var st = document.createElement('span'); st.className = 'sb-status';
        s.appendChild(t); s.appendChild(st);
        var body = document.createElement('div'); body.className = 'sb-body';
        d.appendChild(s); d.appendChild(body);
        adopt(d);
        return { el: d, body: body };
    }

    function statusOf(d) {
        var k = d.getAttribute('data-sec');
        if (/(^|:)base$/.test(k)) {
            var c = d.querySelector('.refmap-option.active');
            var t = c && (c.getAttribute('title') || c.textContent || '');
            // No card lit: the header's switch is off, and says so itself.
            return { text: t ? t.split('\n')[0] : '', on: false };
        }
        // A section may say it in its own words (d._sbText -> {text, on}; the
        // /lidar/ panel's: the survey's name, the shading in force).
        if (typeof d._sbText === 'function') return d._sbText() || { text: '', on: false };
        // A section may count for itself (d._sbCount, set by its builder);
        // otherwise its ticked boxes are the count.
        var n = typeof d._sbCount === 'function' ? d._sbCount()
              : d.querySelectorAll('input[type=checkbox]:checked:not([data-nocount])').length;
        return { text: n ? n + ' on' : '', on: n > 0 };
    }
    function sync() {
        [].forEach.call(document.querySelectorAll('details.sb-sec'), function (d) {
            var el = d.querySelector('summary .sb-status');
            if (!el) return;
            var s = statusOf(d);
            if (el.textContent !== s.text) el.textContent = s.text;
            el.classList.toggle('on', s.on);
        });
    }
    var timer = null;
    function soon() { if (timer) clearTimeout(timer); timer = setTimeout(sync, 80); }

    function init(ctx) {
        var map = ctx.map;
        [].forEach.call(document.querySelectorAll('details.sb-sec'), adopt);
        // A box ticked by hand, anywhere (sidebar or a pane panel).
        document.addEventListener('change', soon);
        document.addEventListener('click', soon);
        // The bodies are rebuilt by map.js (a basemap pick, the lidar list on
        // a pan, a link applied); a box ticked by code fires no event, so the
        // map coming to rest is the other cue.
        var panel = document.querySelector('.inv-panel[data-panel="refmaps"]');
        if (panel) new MutationObserver(soon).observe(panel, { childList: true, subtree: true,
            attributes: true, attributeFilter: ['class'] });
        if (map && map.on) map.on('idle', soon);
        window.addEventListener('hashchange', soon);
        soon();

        // ---- Inventory tab ----
        var heads = [].slice.call(document.querySelectorAll('.inv-nav > li[data-fold]'));
        function group(h) {
            var out = [], n = h.nextElementSibling;
            while (n && !n.hasAttribute('data-fold')) { out.push(n); n = n.nextElementSibling; }
            return out;
        }
        function setFold(h, folded) {
            h.classList.toggle('folded', folded);
            group(h).forEach(function (li) { li.classList.toggle('sb-folded-item', folded); });
        }
        heads.forEach(function (h) {
            var k = 'inv:' + h.getAttribute('data-fold');
            if (state[k]) setFold(h, true);
            if (!h.title) h.title = 'Click to fold or unfold';
            h.addEventListener('click', function (e) {
                if (e.target.closest('a, input, button, label')) return;   // the all / none links
                var f = !h.classList.contains('folded');
                setFold(h, f);
                state[k] = f; save();
            });
        });
    }

    window.LSSections = { init: init, make: make, sync: soon };
})();
