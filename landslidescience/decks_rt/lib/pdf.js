/*
 * lib/pdf.js — the talk as a PDF, for the day nothing else works. Loaded by lib/deck.js when
 * it is asked for (DECK_RT.pdf(); on the site, ☰ ▸ Export PDF…).
 *
 * One page per click: every slide as it arrives and after each of its clicks, as a picture of
 * what the browser showed. Not a second layout of the slides: Chrome is asked to share this
 * tab (its own prompt, every time; nothing leaves the computer), the talk is walked from the
 * first slide to the last, and at each stop a frame of the tab is cut to the slide and kept as
 * a JPEG. A live map is taken once its view has had time to load, an animated figure at the
 * end of its stage, a movie a moment after it starts. What is lost: dissolves, motion, and
 * anything interactive; the text is not text.
 *
 * How long to wait at a stop (wait()):
 *   - the slide being left has gone (the copy that deck.js holds over a slide whose pictures
 *     are not painted yet, and a dissolve), and no picture of the slide is still on its way;
 *   - the builds of the click have played (the rows' delays and durations, as apply() in
 *     deck.js runs them);
 *   - a live page has loaded and said it is ready (its fallback picture gone; 30 s at most),
 *     then MAP s for a map's view (there is no message yet that says a map has settled), or
 *     for a figure with stages the stage's play time: the row's, else drawTime in the
 *     figure's address, else FIGURE s;
 *   - a pan/zoom has run.
 * Then everything on the page but the slides is hidden (body.kn-pdf), a pixel is changed so
 * that Chrome sends a new frame of the tab, and that frame is the page.
 *
 * The file is written here (write()): a PDF of JPEG pictures needs no library. Esc stops the
 * walk and keeps the pages so far. The tab has to stay in front while it runs.
 *
 * DECK_RT.pdf({ fake: true }) runs the walk and writes the file without capturing (each page
 * a grey card with its slide and click): for testing where the browser's prompt cannot be
 * answered.
 */
(function () {
  "use strict";
  var RT = window.DECK_RT, MAP = 6, FIGURE = 15, MOVIE = 1.5, SETTLE = 0.6, QUALITY = 0.88;
  var running = false;

  function sleep(s) { return new Promise(function (r) { setTimeout(r, s * 1000); }); }
  function until(test, max) {              // true when test() holds; false after max seconds
    var t0 = performance.now();
    return new Promise(function (res) {
      (function look() {
        if (test()) res(true);
        else if (performance.now() - t0 > max * 1000) res(false);
        else setTimeout(look, 100);
      })();
    });
  }
  function mk(tag, css, parent, text) { var n = document.createElement(tag); if (css) n.style.cssText = css; if (text != null) n.textContent = text; if (parent) parent.appendChild(n); return n; }

  // ---- the panel: before, and after ----
  var panel = null;
  function show(title, lines, buttons) {
    if (panel) panel.remove();
    panel = mk("div", "position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:3000;max-width:560px;padding:20px 24px;border-radius:10px;" +
      "background:#1f1f24;color:#eee;font:15px/1.45 -apple-system,'Helvetica Neue',Arial,sans-serif;box-shadow:0 8px 40px rgba(0,0,0,.6)", document.body);
    panel.id = "kn-pdf-panel";
    mk("div", "font-weight:600;font-size:18px;margin-bottom:8px", panel, title);
    lines.forEach(function (l) { mk("div", "margin:6px 0;color:#ccc", panel, l); });
    var row = mk("div", "margin-top:14px;display:flex;gap:10px;justify-content:flex-end", panel);
    buttons.forEach(function (b) {
      var n = mk("button", "font:inherit;padding:6px 16px;border-radius:6px;cursor:pointer;border:1px solid " + (b[2] ? "#2f6fd6;background:#2f6fd6;color:#fff" : "#666;background:#2c2c31;color:#eee"), row, b[0]);
      n.onclick = b[1];
    });
  }
  function hide() { if (panel) { panel.remove(); panel = null; } }

  // ---- how long a stop takes ----
  function liveOf(s) { return (s.elements || []).filter(function (e) { return e.type === "live"; })[0]; }
  function stageTime(e, dur) {             // a figure's stage: the time it was given, else its own drawing time
    if (dur > 0) return dur;
    var m = /[?&]drawTime=([\d.]+)/.exec(e.src || "");
    return m ? +m[1] : FIGURE;
  }
  function clickTime(s, c) {               // seconds the rows of click c take (0: those that run on arrival), as apply() plays them
    var g = [[]], live = liveOf(s), t0 = 0, t1 = 0, end = 0, map = false;
    RT.plan(s).forEach(function (r) { if (r.start === "click") g.push([r]); else g[g.length - 1].push(r); });
    (g[c] || []).forEach(function (r, j) {
      var at = (j === 0 ? 0 : r.start === "after" ? t1 : t0) + r.delay, dur;
      if (r.do === "step") { if (live && live.states) { map = true; dur = r.dur; } else dur = stageTime(live || {}, r.dur); }
      else dur = r.fx === "dissolve" ? (r.dur || 1) : 0;
      t0 = at; t1 = at + dur; end = Math.max(end, t1);
    });
    if (c === 0 && live) { if (live.states) map = true; else end = Math.max(end, stageTime(live, +live.dur || 0)); }
    return end + (map ? MAP : 0);
  }
  function wait(sec, s, what, notes, label) {
    var ov = document.getElementById("kn-dissolve"), fr = sec.querySelector("iframe.kn-live"), t = 0;
    return until(function () { return !ov || ov.style.display === "none" || ov.style.display === ""; }, 8).then(function () {
      return until(function () { return !Array.prototype.some.call(sec.querySelectorAll("img"), function (n) { return n.knPending; }); }, 20);
    }).then(function (ok) {
      if (!ok) notes.push(label + ": a picture had not arrived");
      if (!fr) return;
      return until(function () { return fr.knLoaded && !sec.querySelector(".kn-fallback"); }, 30).then(function (ready) {
        if (!ready) notes.push(label + ": the live figure had not reported ready after 30 s");
      });
    }).then(function () {
      if (what === "pz") t = (s.panzoom && +s.panzoom.dur || 3);
      else {
        t = clickTime(s, what);
        if (what === 0 && s.panzoom && s.panzoom.on !== "click") t = Math.max(t, +s.panzoom.dur || 3);
        if (what === 0 && sec.querySelector("video")) t = Math.max(t, MOVIE);
      }
      return sleep(t + SETTLE);
    });
  }

  // ---- the frame ----
  function capture() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) return Promise.reject(new Error("This browser cannot share a tab with its own page (Chrome can)."));
    return navigator.mediaDevices.getDisplayMedia({
      video: { cursor: "never", frameRate: 30 }, audio: false,
      preferCurrentTab: true, selfBrowserSurface: "include", surfaceSwitching: "exclude"
    }).then(function (stream) {
      var track = stream.getVideoTracks()[0], set = track.getSettings ? track.getSettings() : {};
      if (set.displaySurface && set.displaySurface !== "browser") {
        track.stop();
        throw new Error("That shared a " + (set.displaySurface === "monitor" ? "whole screen" : "window") + ", not this tab. Choose “This tab” in Chrome’s prompt.");
      }
      var v = document.createElement("video");
      v.muted = true; v.srcObject = stream;
      return v.play().then(function () { return { video: v, stop: function () { stream.getTracks().forEach(function (t) { t.stop(); }); } }; });
    });
  }
  function grabber(cap, W, H) {            // → function () → Promise<ArrayBuffer of a JPEG, W × H>
    var cv = document.createElement("canvas"), cx = cv.getContext("2d"), slides = document.querySelector(".reveal .slides");
    cv.width = W; cv.height = H;
    // Chrome sends a frame of a tab only when something in it changed: one pixel, nearly black on black
    var dot = mk("div", "position:fixed;right:0;bottom:0;width:1px;height:1px;z-index:2999;background:#000", document.body), flip = 0;
    dot.id = "kn-pdf-dot";
    function fresh() {
      return new Promise(function (res) {
        var done = false, fin = function () { if (!done) { done = true; res(); } };
        if (cap.video.requestVideoFrameCallback) cap.video.requestVideoFrameCallback(fin);
        setTimeout(fin, 700);
        dot.style.background = (flip = !flip) ? "#010101" : "#000";
      });
    }
    var grab = function () {
      return fresh().then(fresh).then(function () {
        var v = cap.video, r = slides.getBoundingClientRect();
        var kx = v.videoWidth / window.innerWidth, ky = v.videoHeight / window.innerHeight;
        cx.fillStyle = "#000"; cx.fillRect(0, 0, W, H);
        cx.imageSmoothingQuality = "high";
        cx.drawImage(v, r.left * kx, r.top * ky, r.width * kx, r.height * ky, 0, 0, W, H);
        grab.shown = Math.round(r.width * kx);
        return new Promise(function (res) { cv.toBlob(function (b) { res(b.arrayBuffer()); }, "image/jpeg", QUALITY); });
      });
    };
    grab.end = function () { dot.remove(); };
    return grab;
  }
  function faker(W, H) {                   // for testing: a card in place of the frame
    var cv = document.createElement("canvas"), cx = cv.getContext("2d"), n = 0;
    cv.width = W / 4; cv.height = H / 4;
    var grab = function () {
      var p = Reveal.getIndices();
      cx.fillStyle = "#777"; cx.fillRect(0, 0, cv.width, cv.height);
      cx.fillStyle = "#fff"; cx.font = "40px Helvetica, Arial, sans-serif";
      cx.fillText("page " + (++n) + ": slide " + (p.h + 1) + ", fragment " + (p.f == null ? -1 : p.f), 30, 80);
      return new Promise(function (res) { cv.toBlob(function (b) { res(b.arrayBuffer()); }, "image/jpeg", 0.8); });
    };
    grab.end = function () {}; grab.w = cv.width; grab.h = cv.height;
    return grab;
  }

  // ---- the file: one JPEG per page ----
  function write(pages, iw, ih, title) {
    var enc = new TextEncoder(), parts = [], at = 0, offs = [];
    function put(x) { var b = typeof x === "string" ? enc.encode(x) : new Uint8Array(x); parts.push(b); at += b.length; }
    function obj(n, body) { offs[n] = at; put(n + " 0 obj\n" + body + "\nendobj\n"); }
    var PW = 960, PH = Math.round(960 * ih / iw * 100) / 100, n = pages.length;
    put("%PDF-1.4\n%âãÏÓ\n");
    obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
    obj(2, "<< /Type /Pages /Count " + n + " /Kids [" + pages.map(function (p, k) { return (4 + 3 * k) + " 0 R"; }).join(" ") + "] >>");
    obj(3, "<< /Title (" + String(title || "Slides").replace(/[^\x20-\x7e]/g, "?").replace(/([()\\])/g, "\\$1") + ") /Producer (lib/pdf.js) >>");
    pages.forEach(function (jpg, k) {
      var pg = 4 + 3 * k, ct = pg + 1, im = pg + 2, draw = "q " + PW + " 0 0 " + PH + " 0 0 cm /Im0 Do Q";
      obj(pg, "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 " + PW + " " + PH + "] /Resources << /XObject << /Im0 " + im + " 0 R >> >> /Contents " + ct + " 0 R >>");
      obj(ct, "<< /Length " + draw.length + " >>\nstream\n" + draw + "\nendstream");
      offs[im] = at;
      put(im + " 0 obj\n<< /Type /XObject /Subtype /Image /Width " + iw + " /Height " + ih + " /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length " + jpg.byteLength + " >>\nstream\n");
      put(jpg); put("\nendstream\nendobj\n");
    });
    var count = 4 + 3 * n, xref = at, t = "xref\n0 " + count + "\n0000000000 65535 f \n";
    for (var i = 1; i < count; i++) t += ("0000000000" + offs[i]).slice(-10) + " 00000 n \n";
    put(t + "trailer\n<< /Size " + count + " /Root 1 0 R /Info 3 0 R >>\nstartxref\n" + xref + "\n%%EOF\n");
    return new Blob(parts, { type: "application/pdf" });
  }
  function save(blob, name) {
    var a = mk("a", "display:none", document.body);
    a.href = URL.createObjectURL(blob); a.download = name;
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 60000);
  }

  // ---- the walk ----
  function run(o) {
    var deck = window.DECK, W = deck.width || 1920, H = deck.height || 1080, total = deck.slides.length;
    var back = Reveal.getIndices(), title0 = document.title, pages = [], notes = [], stopped = false, away = false, grab, cap = null;
    var secs = document.querySelectorAll(".reveal .slides > section");
    var css = mk("style", "", document.head, "body.kn-pdf > *:not(.reveal):not(#kn-pdf-dot) { visibility: hidden !important; } body.kn-pdf, body.kn-pdf * { cursor: none !important; }");
    function keys(ev) {                    // nothing but Esc reaches the slides while they are walked
      ev.stopPropagation(); ev.preventDefault();
      if (ev.key === "Escape" && ev.type === "keydown") stopped = true;
    }
    function vis() { if (document.hidden) away = true; }
    function page(label) {
      document.title = "PDF " + label + " of " + total + " · Esc stops";
      return grab().then(function (jpg) { pages.push(jpg); });
    }
    function slide(i) {
      if (i >= total || stopped) return Promise.resolve();
      var s = deck.slides[i], sec = secs[i], label = "slide " + (i + 1);
      Reveal.slide(i, 0, -1);
      return wait(sec, s, 0, notes, label).then(function () { return page(i + 1); }).then(function click() {
        if (stopped || !Reveal.availableFragments().next) return;
        Reveal.nextFragment();
        var f = sec.querySelectorAll(".fragment.visible"), last = f[f.length - 1], pz = last && last.classList.contains("kn-pz");
        return wait(sec, s, pz ? "pz" : RT.clicksOf(sec), notes, label).then(function () { return page(i + 1); }).then(click);
      }).then(function () { return slide(i + 1); });
    }
    running = true;
    return (o.fake ? Promise.resolve(null) : capture()).then(function (c) {
      cap = c;
      grab = c ? grabber(c, W, H) : faker(W, H);
      hide();
      document.body.classList.add("kn-pdf");
      ["keydown", "keyup", "keypress"].forEach(function (k) { window.addEventListener(k, keys, true); });
      document.addEventListener("visibilitychange", vis);
      return sleep(c ? 1.2 : 0.1);         // Chrome's "sharing this tab" bar has changed the page's size
    }).then(function () { return slide(0); }).then(function () {
      var blob = write(pages, grab.w || W, grab.h || H, deck.title), name = ((deck.site && deck.site.name) || deck.title || "slides").replace(/[^A-Za-z0-9_-]+/g, "_") + ".pdf";
      if (pages.length && !o.fake) save(blob, name);
      var lines = [pages.length + " pages, " + (blob.size / 1e6).toFixed(1) + " MB" + (o.fake ? " (a test: not saved; DECK_RT.pdfLast.blob)." : ", saved to this browser’s downloads as " + name + ".")];
      if (stopped) lines.push("Stopped early: the file has the pages up to there.");
      if (away) lines.push("This tab was not in front for part of the walk: Chrome does not draw a hidden tab, so some pages may be wrong.");
      if (grab.shown && grab.shown < W * 0.75) lines.push("The slides were " + grab.shown + " pixels wide in this window, less than the deck’s " + W + ": a larger window gives a sharper PDF.");
      notes.forEach(function (x) { lines.push(x + "."); });
      lines.push("Page through it once: a map that was slow to load is the likeliest thing to be wrong.");
      return { title: stopped ? "PDF stopped" : "PDF written", lines: lines, blob: blob, pages: pages.length, notes: notes };
    }).catch(function (e) {
      return { title: "No PDF", lines: [e && e.name === "NotAllowedError" ? "The tab was not shared, so nothing was captured." : (e && e.message) || String(e)], pages: 0, notes: notes };
    }).then(function (res) {
      running = false;
      if (cap) cap.stop();
      if (grab) grab.end();
      document.body.classList.remove("kn-pdf");
      css.remove();
      ["keydown", "keyup", "keypress"].forEach(function (k) { window.removeEventListener(k, keys, true); });
      document.removeEventListener("visibilitychange", vis);
      document.title = title0;
      Reveal.slide(back.h, 0, back.f == null ? -1 : back.f);
      show(res.title, res.lines, [["Close", hide, true]]);
      RT.pdfLast = res;
      return res;
    });
  }

  RT.pdfStart = function (o) {
    o = o || {};
    if (running) return;
    if (RT.editing) { RT.say("Close the editor (Done) before exporting a PDF."); return; }
    if (o.fake) return run(o);
    var n = window.DECK.slides.length;
    show("Export the talk as a PDF", [
      "One page per click, as pictures of these slides: the last resort if the talk cannot be given from the browser.",
      "Chrome will ask what to share: choose “This tab”. Nothing is sent anywhere; the pictures are made on this computer.",
      "Then the talk plays itself from slide 1 to " + n + ", waiting for each map and figure. Expect several minutes. Keep this tab in front and the window large; Esc stops it.",
      "The file arrives in this browser’s downloads."
    ], [["Cancel", hide], ["Share this tab and start", function () { run(o); }, true]]);
  };
  RT.pdfStart(RT.pdfAsked);
})();
