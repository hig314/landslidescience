/*
 * ui/qr.js — show a QR code of a view's link, so a phone (or a slide) can open the
 * same view. Shared by every tier: a page passes the URL of its current state.
 *
 *   GS.ui.qr.show(url, {title, file})   opens a dialog: the code, the link, Copy link,
 *                                        Save SVG, Close (Esc or a click outside closes too)
 *   GS.ui.qr.svg(url)                   the code alone, as an SVG string (null if the
 *                                        encoder has not loaded)
 *
 * The encoder is qrcode-generator 1.4.4 (Kazuhiko Arase, MIT), loaded by the page from
 * cdn.jsdelivr.net like d3. Error correction M: a code still scans with ~15 % of it
 * damaged or covered. A link to localhost or a file is shown with a warning, since a
 * phone cannot open it.
 */
(function (root) {
  "use strict";
  var GS = (root.GS = root.GS || {});
  GS.ui = GS.ui || {};

  var CSS =
    ".gs-qr-back{position:fixed;inset:0;background:rgba(0,0,0,0.35);z-index:50;display:flex;align-items:center;justify-content:center;padding:16px}" +
    ".gs-qr{background:#fffff8;color:#111;font:13px Georgia,serif;max-width:360px;width:100%;padding:16px 18px 14px;border:1px solid #bbb;box-shadow:0 4px 20px rgba(0,0,0,0.2)}" +
    ".gs-qr h4{font-weight:400;font-style:italic;font-size:15px;margin:0 0 8px}" +
    ".gs-qr .code svg{display:block;width:100%;height:auto;max-width:300px;margin:0 auto}" +
    ".gs-qr .link{font-size:10px;color:#666;word-break:break-all;margin:8px 0 4px;max-height:5.5em;overflow:auto}" +
    ".gs-qr .warn{font-size:11px;color:#a50f15;margin:4px 0}" +
    ".gs-qr .btns{display:flex;gap:6px;margin-top:8px}" +
    ".gs-qr button{font:12px Georgia,serif;background:#fffff8;border:1px solid #bbb;border-radius:2px;padding:4px 10px;cursor:pointer}";
  var styled = false;

  // scalable: no width or height, sized by CSS (the dialog); otherwise 4 px modules (a file)
  function svg(url, scalable) {
    if (typeof root.qrcode !== "function") return null;
    var q = root.qrcode(0, "M");
    q.addData(url, "Byte");
    q.make();
    // quiet zone of 4 modules, as the standard asks
    return q.createSvgTag({ cellSize: 4, margin: 16, scalable: scalable !== false });
  }

  function local(url) {
    return /^file:/i.test(url) || /^https?:\/\/(localhost|127\.|0\.0\.0\.0|\[::1\]|[^/]*\.localhost\b|[^/]*\.test\b)/i.test(url);
  }

  function show(url, o) {
    o = o || {};
    if (!styled) { var st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st); styled = true; }
    var code = svg(url);
    var back = document.createElement("div");
    back.className = "gs-qr-back";
    var box = document.createElement("div");
    box.className = "gs-qr";
    box.setAttribute("role", "dialog");
    box.innerHTML = "<h4></h4><div class='code'></div><div class='link'></div><div class='warn'></div>" +
      "<div class='btns'><button data-a='copy'>Copy link</button><button data-a='svg'>Save SVG</button><button data-a='close'>Close</button></div>";
    box.querySelector("h4").textContent = o.title || "Scan to open this view";
    box.querySelector(".link").textContent = url;
    var warn = box.querySelector(".warn");
    if (!code) warn.textContent = "The QR encoder did not load (it comes from cdn.jsdelivr.net); the link is above.";
    else {
      box.querySelector(".code").innerHTML = code;
      if (local(url)) warn.textContent = "This link points at this computer, so a phone cannot open it. Make the code from the published page.";
    }
    if (!code) box.querySelector("[data-a=svg]").disabled = true;
    back.appendChild(box);
    document.body.appendChild(back);

    function close() {
      document.removeEventListener("keydown", key, true);
      if (back.parentNode) back.parentNode.removeChild(back);
    }
    function key(ev) { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); close(); } }
    document.addEventListener("keydown", key, true);
    back.addEventListener("click", function (ev) { if (ev.target === back) close(); });
    box.addEventListener("click", function (ev) {
      var a = ev.target.getAttribute && ev.target.getAttribute("data-a");
      if (a === "close") close();
      else if (a === "copy") copy(url, ev.target);
      else if (a === "svg" && code) save(svg(url, false), o.file || "view_qr.svg");
    });
  }

  function copy(txt, btn) {
    function ok() { btn.textContent = "Copied"; }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = txt; document.body.appendChild(ta); ta.select();
      var done = false; try { done = document.execCommand("copy"); } catch (e) { done = false; }
      document.body.removeChild(ta);
      btn.textContent = done ? "Copied" : "Copy failed";
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(ok, fallback); else fallback();
  }

  function save(code, name) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(['<?xml version="1.0" encoding="UTF-8"?>\n' + code], { type: "image/svg+xml" }));
    a.download = name;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  GS.ui.qr = { show: show, svg: svg };
})(typeof window !== "undefined" ? window : this);
