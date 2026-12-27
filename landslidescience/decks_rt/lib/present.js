/*
 * lib/present.js — what only the presenter sees. Loaded by lib/deck.js the first time P or T
 * is pressed (a local deck, or the owner's on the site), or at once when this tab had either
 * showing before a reload.
 *
 *   P        the presenter window: a second window for the laptop's screen while the slides
 *            are on the projector. Clock, time left, the slide showing and what the next
 *            click brings, the notes. The clicker's keys work in it (← → PageUp PageDown
 *            Space; B or . blanks the slides; F puts the slides full screen).
 *            The notes can be retyped there, for practising: a click on them or Edit notes
 *            makes them a text field that follows the slides (PageUp / PageDown and the ◀ ▶
 *            buttons still move the talk; Esc or Done ends it). What is typed is saved a
 *            moment after typing stops, by the editor's own saving (RT.note in deck.js),
 *            and the bar says whether it was.
 *   T        a small dim clock at the lower right of the slides themselves, for when the
 *            projector mirrors the laptop and a second window would be seen by everyone.
 *            A click on it asks for the talk's length and offers to set the clock back to zero.
 *   Capitals (Shift held, Caps Lock) are the same keys.
 *
 * The presenter window has no page of its own: it is an empty window that this page fills
 * and keeps up to date, so there is no second copy of the deck, no second live map, and
 * nothing in it that the talk depends on. If it is closed, or never opens, the slides go on
 * as before. Its two pictures are drawn from the slide's data as the sorter's are
 * (RT.fillStack), put in the state of a click by RT.apply; a live figure or a movie is a
 * labelled box. They are redrawn a moment after a change, so that drawing them never
 * competes with a dissolve.
 *
 * The clock starts by itself at the first move forwards after it was at zero, and is kept
 * with the tab (sessionStorage), so a reload does not lose it. After a reload the presenter
 * window is taken up again at the first key or click in the slides (a browser lets a page
 * reach another window only then). The talk's length is kept per deck in localStorage.
 *
 * Full screen (F, RT.full in deck.js): with the presenter window open, two screens, and the
 * slides on the laptop's own, the slides go full screen on the other one (Chrome's window
 * management, asked for when the presenter window opens; RT.projector). F in the presenter
 * window hands its key press to the slides window (postMessage with delegate: "fullscreen").
 * If any of that is refused the slides say so, and the way that needs none of it is to drag
 * the slides window to the projector and press F there.
 */
(function () {
  "use strict";
  var RT = window.DECK_RT, deck = window.DECK;
  if (!RT || !deck || RT.present) return;
  var KEY = "kn-present:" + location.pathname, LEN = "kn-talk-min:" + location.pathname, NAME = "kn-console";
  var slidesEl = RT.slidesEl;

  // ---- the clock ----
  // run: the moment (ms) at which a running clock read zero, or null when stopped; held: what a stopped clock reads
  var st = { run: null, held: 0, mark: false, con: false }, len = 0;
  try { var kept = JSON.parse(sessionStorage.getItem(KEY) || "null"); if (kept) st = kept; } catch (e) {}
  try { len = +localStorage.getItem(LEN) || 0; } catch (e) {}
  function keep() { try { sessionStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  function elapsed() { return st.run != null ? Date.now() - st.run : st.held || 0; }
  function go() { if (st.run == null) { st.run = Date.now() - (st.held || 0); keep(); tick(); } }
  function pause() { if (st.run != null) { st.held = elapsed(); st.run = null; keep(); tick(); } }
  function reset() { st.run = null; st.held = 0; keep(); tick(); }
  function setLen(v) {
    var m = parseFloat(v);
    len = m > 0 && m < 1000 ? m : 0;
    try { if (len) localStorage.setItem(LEN, String(len)); else localStorage.removeItem(LEN); } catch (e) {}
    tick();
  }
  function fmt(ms) {
    var s = Math.floor(Math.abs(ms) / 1000), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, ss = ("0" + s % 60).slice(-2);
    return h ? h + ":" + ("0" + m).slice(-2) + ":" + ss : m + ":" + ss;
  }
  function left() {                        // {text, cls} for the time left, or null when the talk has no length
    if (!len) return null;
    var r = len * 60000 - elapsed();
    return { ms: r, cls: r < 0 ? "over" : r < 5 * 60000 ? "warn" : "" };
  }
  function forwards() { if (st.run == null && !(st.held > 0) && !RT.editing) go(); }      // at zero: the first move forwards starts it

  // ---- T: the clock on the slides ----
  var mark = null;
  var css = document.createElement("style");
  css.textContent =
    ".kn-clock{position:fixed;right:12px;bottom:34px;z-index:1400;padding:1px 6px;border-radius:4px;cursor:default;user-select:none;" +
    "font:600 22px/1.3 -apple-system,'Helvetica Neue',Arial,sans-serif;font-variant-numeric:tabular-nums;color:rgba(255,255,255,.5);text-shadow:0 0 4px #000,0 0 2px #000}" +
    ".kn-clock.warn{color:rgba(255,196,80,.8)}.kn-clock.over{color:rgba(255,110,95,.9)}" +
    ".kn-clock input{width:70px;font:inherit;font-weight:400;color:#fff;background:rgba(0,0,0,.7);border:1px solid #888;border-radius:4px;padding:0 5px}" +
    "body.kn-editing .kn-clock{display:none}";
  document.head.appendChild(css);
  function showMark(yes) {
    st.mark = !!yes; keep();
    if (!yes) { if (mark) mark.remove(); mark = null; return; }
    if (mark) return;
    mark = document.createElement("div");
    mark.className = "kn-clock";
    mark.title = "Click: the talk's length, or back to zero.  T hides it.";
    mark.addEventListener("click", askLen);
    document.body.appendChild(mark);
    tick();
  }
  function askLen() {
    if (!mark || mark.querySelector("input")) return;
    var f = document.createElement("input");
    f.placeholder = "minutes"; f.value = len || "";
    mark.textContent = ""; mark.appendChild(f);
    var z = document.createElement("button");
    z.textContent = "Zero"; z.title = "Set the clock back to zero; it starts at the next move forwards";
    z.style.cssText = "font:inherit;font-weight:400;margin-left:6px;padding:0 8px;border-radius:4px;border:1px solid #888;background:rgba(0,0,0,.7);color:#fff;cursor:pointer";
    z.addEventListener("mousedown", function (ev) { ev.preventDefault(); reset(); done(false); });      // before the field's blur
    mark.appendChild(z);
    f.focus(); f.select();
    function done(set) { if (!f.parentNode) return; if (set) setLen(f.value); mark.textContent = ""; tick(); }
    f.addEventListener("keydown", function (ev) {
      ev.stopPropagation();
      if (ev.key === "Enter") done(true); else if (ev.key === "Escape") done(false);
    });
    f.addEventListener("blur", function () { done(false); });
  }

  // ---- P: the presenter window ----
  var pop = null, ui = null, screens = null, due = 0, wasEditing = false, size = 24;
  try { size = +localStorage.getItem("kn-notes-size") || 24; } catch (e) {}
  var PAGE =
    "<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>Presenter</title>__LINKS__<style>" +
    "html,body{height:100%}body{margin:0;background:#16161a;color:#ddd;font:15px/1.4 -apple-system,'Helvetica Neue',Arial,sans-serif;display:flex;flex-direction:column;overflow:hidden}" +
    "#top{display:flex;align-items:baseline;gap:22px;padding:8px 16px 6px;flex:none;white-space:nowrap}" +
    "#el{font-weight:600;font-size:56px;line-height:1;color:#fff;font-variant-numeric:tabular-nums}" +
    "#left,#wall{font-size:26px;font-variant-numeric:tabular-nums}#wall{color:#999}#left.warn{color:#ffc450}#left.over{color:#ff6e5f}" +
    ".sp{flex:1}button{font:inherit;padding:4px 12px;border-radius:5px;border:1px solid #555;background:#2c2c31;color:#eee;cursor:pointer}button:hover{background:#3a3a40}" +
    "#len{width:44px;font:inherit;padding:3px 5px;border-radius:4px;border:1px solid #555;background:#0e0e10;color:#eee;text-align:right}label{color:#aaa}" +
    "#views{display:flex;gap:16px;padding:0 16px;flex:none;align-items:flex-start}.cap{font-size:13px;color:#aaa;margin:0 0 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".reveal.pv{position:relative;overflow:hidden;background:#000;outline:1px solid #444;pointer-events:none}.pv .lab{background:#dfe6ee;color:#456;font:600 90px/1 -apple-system,Helvetica,Arial,sans-serif;display:flex;align-items:center;justify-content:center}" +
    ".pv .end{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#777;font-size:18px}" +
    "#notes{flex:1;overflow:auto;padding:12px 18px 6px;line-height:1.35;color:#f0f0f0}#notes p{margin:0 0 .6em}#notes .none{color:#666;font-size:15px}" +
    "#notes.can{cursor:text}#notes textarea{display:block;box-sizing:border-box;width:100%;height:100%;resize:none;margin:0;padding:8px 10px;border:1px solid #4a78c0;border-radius:5px;background:#0e0e10;color:#f0f0f0;font:inherit;line-height:inherit;outline:none}" +
    "#nst{font-size:13px;color:#8c8}#nst.bad{color:#ff6e5f}" +
    "#bar{display:flex;gap:8px;padding:6px 16px 10px;flex:none;align-items:center}#bar .wide{padding:6px 30px;font-size:17px}" +
    "#lost{display:none;position:fixed;left:0;right:0;top:0;padding:8px 16px;background:#8a2a20;color:#fff;font-size:15px;z-index:9}" +
    "</style></head><body>" +
    "<div id=lost>The slides window was reloaded or closed. Press a key or click in the slides to take this window up again.</div>" +
    "<div id=top><span id=el></span><span id=left></span><span id=wall></span><span class=sp></span>" +
    "<button id=go></button><button id=zero title='Back to zero; it starts again at the next move forwards'>Reset</button>" +
    "<label>Talk <input id=len inputmode=decimal> min</label></div>" +
    "<div id=views><div id=vc><div class=cap id=capc></div><div class='reveal pv' id=cur></div></div>" +
    "<div id=vn><div class=cap id=capn></div><div class='reveal pv' id=nxt></div></div></div>" +
    "<div id=notes></div>" +
    "<div id=bar><button id=prev class=wide title='Back  (←)'>◀</button><button id=next class=wide title='On  (→ or Space)'>▶</button><span class=sp></span>" +
    "<span id=nst></span><button id=ned title='Retype this slide’s notes; they are saved as you go  (Esc ends it)'>Edit notes</button>" +
    "<button id=small title='Smaller notes'>A−</button><button id=big title='Larger notes'>A+</button>" +
    "<button id=fs title='The slides window: full screen, on the projector if the browser can tell which screen that is  (F)'>Slides full screen</button></div>" +
    // The one thing that must run in this window itself: a key or click here is this window's,
    // and only it can hand that to the slides window so that they may go full screen.
    "<script>(function(){function fs(){var o=window.opener;if(!o)return;try{o.postMessage({kn:'full'},{targetOrigin:o.location.origin,delegate:'fullscreen'})}catch(e){try{o.postMessage({kn:'full'},o.location.origin)}catch(e2){}}}" +
    "document.getElementById('fs').onclick=fs;document.addEventListener('keydown',function(e){if((e.key==='f'||e.key==='F')&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!/^(INPUT|TEXTAREA)$/.test(e.target.tagName))fs()})})()<\/script>" +
    "</body></html>";

  function alive() { try { return !!pop && !pop.closed && !!ui && pop.document === ui.doc; } catch (e) { return false; } }
  function openConsole() {
    if (alive()) { try { pop.focus(); } catch (e) {} return; }
    var w = null;
    try { w = window.open("", NAME, "popup,width=1120,height=760"); } catch (e) {}
    if (!w) { RT.say("The browser did not open the presenter window: allow pop-ups for this site (the mark at the right of the address bar), then press P again."); return; }
    try { attach(w); } catch (e) { pop = null; ui = null; RT.say("The presenter window could not be drawn (" + e.message + ")."); return; }
    st.con = true; keep();
    if (!screens && window.getScreenDetails && window.screen && screen.isExtended)        // two screens: which is which, for F
      window.getScreenDetails().then(function (s) { screens = s; }, function () {});
  }
  function attach(w) {
    var d = w.document, links = "";
    Array.prototype.forEach.call(document.querySelectorAll('link[rel="stylesheet"]'), function (l) {
      if (/(reveal|fonts|deck)\.css/.test(l.href)) links += '<link rel="stylesheet" href="' + l.href.replace(/"/g, "%22") + '">';
    });
    d.open(); d.write(PAGE.replace("__LINKS__", "<base href=\"" + location.href.replace(/[#?].*$/, "").replace(/"/g, "%22") + "\">" + links)); d.close();
    d.title = "Presenter: " + (deck.title || "");
    var root = getComputedStyle(document.documentElement);
    d.documentElement.style.setProperty("--kn-w", root.getPropertyValue("--kn-w"));
    d.documentElement.style.setProperty("--kn-h", root.getPropertyValue("--kn-h"));
    function $(id) { return d.getElementById(id); }
    pop = w;
    ui = { doc: d, el: $("el"), left: $("left"), wall: $("wall"), go: $("go"), len: $("len"), cur: $("cur"), nxt: $("nxt"),
           capc: $("capc"), capn: $("capn"), notes: $("notes"), vc: $("vc"), vn: $("vn"), shown: {}, ned: $("ned"), nst: $("nst") };
    noteEd = null;
    if (RT.canNote && RT.canNote()) {
      ui.notes.className = "can";
      ui.notes.onclick = function () { if (!noteEd) noteOpen(); };
      ui.ned.onclick = function () { if (noteEd) noteClose(); else noteOpen(); this.blur(); if (noteEd) noteEd.ta.focus(); };
    } else ui.ned.style.display = "none";
    ui.go.onclick = function () { if (st.run != null) pause(); else go(); };
    $("zero").onclick = reset;
    ui.len.value = len || "";
    ui.len.onchange = function () { setLen(ui.len.value); ui.len.value = len || ""; ui.len.blur(); };
    ui.len.onkeydown = function (ev) { if (ev.key === "Enter" || ev.key === "Escape") ui.len.blur(); };
    $("prev").onclick = function () { Reveal.prev(); this.blur(); };
    $("next").onclick = function () { Reveal.next(); this.blur(); };
    $("small").onclick = function () { notesSize(-2); this.blur(); };
    $("big").onclick = function () { notesSize(2); this.blur(); };
    d.addEventListener("keydown", function (ev) {
      if (ev.metaKey || ev.ctrlKey || ev.altKey || ev.target.tagName === "INPUT") return;
      var k = ev.key;
      if (ev.target.tagName === "TEXTAREA") {       // typing notes: only the clicker's own keys move the talk
        if (k === "Escape") noteClose();
        else if (k === "PageDown") Reveal.next();
        else if (k === "PageUp") Reveal.prev();
        else return;
        ev.preventDefault(); return;
      }
      if (k === "ArrowRight" || k === "ArrowDown" || k === "PageDown" || k === " " || k === "Enter" || k === "n" || k === "N") {
        if (k === " " && ev.shiftKey) Reveal.prev(); else Reveal.next();
      }
      else if (k === "ArrowLeft" || k === "ArrowUp" || k === "PageUp") Reveal.prev();
      else if (k === "b" || k === "B" || k === ".") Reveal.togglePause();
      else return;
      ev.preventDefault();
    });
    w.addEventListener("resize", function () { fit(); });
    notesSize(0);
    fit(); draw(); tick();
  }
  // ---- the notes, retyped ----
  var noteEd = null, noteT = 0;            // { ta, s }: the field and the slide whose notes it holds
  function noteOpen() {
    if (!alive() || noteEd) return;
    var s = deck.slides[where().i];
    if (!s) return;
    var ta = ui.doc.createElement("textarea");
    ta.value = s.notes || ""; ta.placeholder = "Notes for this slide";
    ui.notes.textContent = ""; ui.notes.appendChild(ta);
    noteEd = { ta: ta, s: s };
    ta.oninput = function () { clearTimeout(noteT); noteT = setTimeout(noteKeep, 1200); };
    ta.onblur = noteKeep;
    ui.ned.textContent = "Done";
    ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  }
  function noteKeep() {
    clearTimeout(noteT);
    if (!noteEd) return;
    var t = noteEd.ta.value.replace(/\s+$/, ""), i = deck.slides.indexOf(noteEd.s);
    if (i < 0 || t === (noteEd.s.notes || "")) return;
    RT.onStatus = noteSaid;
    RT.note(i, t);
    if (!RT.noteIn) noteSaid("Saving…");    // the editor is on its way (loaded unopened)
  }
  function noteClose() {
    noteKeep(); noteEd = null;
    if (alive()) { ui.ned.textContent = "Edit notes"; ui.shown = {}; words(); }
  }
  function noteSaid(t, bad) {              // the editor's status line, here
    if (!alive()) return;
    ui.nst.textContent = !t ? "" : t === "Saved" ? "Notes saved" : t === "Saving…" ? "Saving…" : bad ? "NOTES NOT SAVED YET: see the slides window" : t;
    ui.nst.className = bad ? "bad" : "";
  }
  function notesSize(by) {
    size = Math.max(12, Math.min(60, size + by));
    try { localStorage.setItem("kn-notes-size", String(size)); } catch (e) {}
    if (ui) ui.notes.style.fontSize = size + "px";
  }
  function dims() { return { W: deck.width || 1920, H: deck.height || 1080 }; }
  function fit() {                         // the two pictures: side by side, at most 52% of the window's height
    if (!alive()) return;
    var q = dims(), w = pop.innerWidth - 48, h = Math.max(120, pop.innerHeight * 0.52 - 24);
    var wc = Math.max(160, Math.min(w * 0.6, h * q.W / q.H)), wn = Math.max(100, Math.min(w - wc, wc * 0.7));
    [[ui.vc, ui.cur, wc], [ui.vn, ui.nxt, wn]].forEach(function (a) {
      a[0].style.width = a[2] + "px";
      a[1].style.width = a[2] + "px"; a[1].style.height = a[2] * q.H / q.W + "px";
      a[1].knScale = a[2] / q.W;
      var s = a[1].querySelector(".kn-stack");
      if (s) s.style.transform = "scale(" + a[1].knScale + ")";
    });
  }
  // box shows slide i as it is once click c has played out (i out of range: the end)
  function picture(box, i, c, fresh) {
    var s = deck.slides[i], d = ui.doc;
    if (!s) { box.textContent = ""; box.knS = null; var e = d.createElement("div"); e.className = "end"; e.textContent = "End of the talk"; box.appendChild(e); return; }
    if (box.knS !== s || fresh) {
      box.textContent = "";
      var stack = d.createElement("div");
      stack.className = "kn-stack";
      box.appendChild(stack);
      RT.fillStack(stack, box, s);
      Array.prototype.forEach.call(stack.querySelectorAll("iframe, video"), function (n) {       // neither is run a second time here
        var lab = d.createElement("div");
        lab.className = "kn-el lab"; lab.style.cssText = n.style.cssText; lab.textContent = n.tagName === "VIDEO" ? "movie" : "live figure";
        lab.knEl = n.knEl;
        n.replaceWith(lab);
      });
      RT.fetchAll(stack);
      stack.style.transform = "scale(" + (box.knScale || 0.2) + ")";
      box.knS = s;
    }
    box.setAttribute("data-i", i);
    RT.apply(box, { at: c, quiet: true, present: true });
  }
  function where() {
    var sec = Reveal.getCurrentSlide(), i = sec ? +sec.getAttribute("data-i") : 0;
    return { i: i, c: sec ? RT.clicksOf(sec) : 0, n: deck.slides[i] ? RT.clickCount(deck.slides[i]) : 0 };
  }
  function draw(fresh) {
    due = 0;
    if (!alive()) return;
    var p = where(), s = deck.slides[p.i] || {}, more = p.c < p.n, total = deck.slides.length;
    try {
      if (ui.cur.knS !== s && ui.nxt.knS === s && !fresh) {        // moving on: the next picture becomes this one's
        var a = Array.prototype.slice.call(ui.cur.childNodes), b = Array.prototype.slice.call(ui.nxt.childNodes);
        a.forEach(function (n) { ui.nxt.appendChild(n); }); b.forEach(function (n) { ui.cur.appendChild(n); });
        var t = ui.cur.knS; ui.cur.knS = ui.nxt.knS; ui.nxt.knS = t;
        fit();
      }
      picture(ui.cur, p.i, p.c, fresh);
      picture(ui.nxt, more ? p.i : p.i + 1, more ? p.c + 1 : 0, fresh);
    } catch (e) { if (window.console) console.warn("presenter window:", e); }
    words(p, s, more, total);
  }
  function words(p, s, more, total) {       // the captions and the notes: at once, they cost nothing
    if (!alive()) return;
    p = p || where(); s = s || deck.slides[p.i] || {};
    if (more == null) more = p.c < p.n;
    total = total || deck.slides.length;
    ui.capc.textContent = "Slide " + (p.i + 1) + " of " + total + (p.n ? "  ·  click " + p.c + " of " + p.n : "");
    ui.capn.textContent = more ? "Next click  (" + (p.c + 1) + " of " + p.n + ")" : p.i + 1 < total ? "Next: slide " + (p.i + 2) : "Next";
    if (noteEd) {                          // being retyped: the field follows the slides
      if (noteEd.s !== s) { noteKeep(); noteEd.s = s; noteEd.ta.value = s.notes || ""; noteEd.ta.scrollTop = 0; }
    }
    else if (ui.shown.s !== s || ui.shown.notes !== s.notes) {
      ui.shown = { s: s, notes: s.notes };
      ui.notes.textContent = "";
      (s.notes || "").split(/\n+/).forEach(function (line) {
        if (!line.trim()) return;
        var para = ui.doc.createElement("p"); para.textContent = line; ui.notes.appendChild(para);
      });
      if (!ui.notes.firstChild) {
        var none = ui.doc.createElement("div"); none.className = "none";
        none.textContent = RT.notesMissing ? "The notes could not be loaded." : "No notes for this slide.";
        ui.notes.appendChild(none);
      }
      ui.notes.scrollTop = 0;
    }
  }
  // After a change: words now, pictures when the slide's own dissolve has had its time.
  function changed(wait) {
    if (!alive()) return;
    words();
    clearTimeout(due);
    due = setTimeout(draw, wait == null ? 250 : wait);
  }
  function dissolveOf(sec) { var s = sec && deck.slides[+sec.getAttribute("data-i")]; return s ? (+s.dissolve || 0) * 1000 : 0; }
  Reveal.on("slidechanged", function (ev) {
    var a = ev.previousSlide ? +ev.previousSlide.getAttribute("data-i") : -1, b = +ev.currentSlide.getAttribute("data-i");
    if (b > a && a >= 0) forwards();
    changed(b === a + 1 ? Math.min(3000, dissolveOf(ev.previousSlide)) + 150 : 150);
  });
  Reveal.on("fragmentshown", function () { forwards(); changed(); });
  Reveal.on("fragmenthidden", function () { changed(); });

  // ---- both: four times a second ----
  function set(n, text, cls) { if (n.textContent !== text) n.textContent = text; if (cls != null && n.className !== cls) n.className = cls; }
  function tick() {
    var e = elapsed(), l = left();
    if (mark && !mark.querySelector("input")) set(mark, fmt(e) + (l ? "  " + (l.ms < 0 ? "+" : "−") + fmt(l.ms) : ""), "kn-clock" + (l && l.cls ? " " + l.cls : ""));
    if (pop && !alive()) {                 // the presenter window was closed
      var gone = false;
      try { gone = pop.closed; } catch (err) { gone = true; }
      if (gone) { pop = null; ui = null; st.con = false; keep(); }
    }
    if (!alive()) return;
    var now = new Date();
    set(ui.el, fmt(e));
    set(ui.left, l ? (l.ms < 0 ? fmt(l.ms) + " over" : fmt(l.ms) + " left") : "", l ? l.cls : "");
    set(ui.wall, now.getHours() + ":" + ("0" + now.getMinutes()).slice(-2));
    set(ui.go, st.run != null ? "Pause" : e > 0 ? "Resume" : "Start");
    if (wasEditing !== !!RT.editing) { wasEditing = !!RT.editing; if (!wasEditing) draw(true); }      // back from the editor: the slides may have changed
  }
  setInterval(tick, 250);

  window.addEventListener("message", function (ev) {
    if (!pop || ev.source !== pop || ev.origin !== location.origin || !ev.data || ev.data.kn !== "full") return;
    RT.full();
  });
  window.addEventListener("pagehide", function () {
    try { if (alive()) ui.doc.getElementById("lost").style.display = "block"; } catch (e) {}
  });
  // Which screen the slides should fill: the other one, when the presenter window is open and
  // the slides are on the laptop's own screen. null: the screen they are on.
  RT.projector = function () {
    if (!alive() || !screens || !screens.screens || screens.screens.length < 2) return null;
    var here = screens.currentScreen;
    if (!here || here.isInternal === false) return null;
    var others = screens.screens.filter(function (s) { return s !== here; });
    return others.filter(function (s) { return s.isInternal === false; })[0] || others[0] || null;
  };

  RT.present = {
    console: openConsole,
    mark: function () { showMark(!mark); },
    reset: function () { reset(); RT.say("The clock is at zero. It starts at the next move forwards."); },
    resume: function () {}
  };
  if (st.mark) showMark(true);
  if (st.con) {                            // after a reload: take the window up again at the first key or click
    var again = function () {
      document.removeEventListener("keydown", again, true); document.removeEventListener("pointerdown", again, true);
      if (st.con && !alive()) openConsole();
    };
    document.addEventListener("keydown", again, true); document.addEventListener("pointerdown", again, true);
  }
  var asked = RT.presentAsked;
  RT.presentAsked = null;
  if (asked && RT.present[asked]) RT.present[asked]();
})();
