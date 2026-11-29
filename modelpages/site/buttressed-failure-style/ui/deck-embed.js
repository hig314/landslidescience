/* Vendored copy of ~/Claude_projects/Presentation/lib/deck-embed.js (the deck's specification; change it there). */
/*
 * lib/deck-embed.js — the figure's half of the deck ↔ live figure protocol. No dependencies.
 * A page that is to be shown on a slide includes this file and calls DeckEmbed.init once:
 *
 *   DeckEmbed.init({
 *     getState: function () { return "map=9/60.1/-149.4&base=…"; },   // the whole view, as one string
 *     setState: function (state, opts) { … },      // show that view; opts.animate: travel there or cut
 *     steps: 7, step: function (n, replay, dur) { … }   // optional: the figure's own numbered stages
 *   });
 *   DeckEmbed.ready();        // once, when the figure can be shown and will obey setState
 *   DeckEmbed.changed();      // whenever the view has changed (calls are coalesced)
 *
 * DeckEmbed.embedded is true when the page is in a frame; use it to hide page chrome and to
 * leave alone anything a slide should not touch (saved views, the address bar).
 *
 * Messages (window.postMessage, every one an object with a "type"):
 *   deck → figure   deck:state {state, animate}    show this view
 *                   deck:step  {step, replay, dur} show stage n (1-based); replay = arrived going forwards;
 *                                              dur = seconds the stage should play for (0: the figure's own pace)
 *                   deck:get   {}                  reply with deck:state (the editor's "capture this view")
 *   figure → deck   deck:ready {steps}             loaded; the deck then sends the slide's current step
 *                   deck:state {state}             the view now (after a change, or in answer to deck:get)
 *                   deck:key   {key}               a deck key pressed while the figure had focus: the
 *                                                  clicker's (arrows, PageUp/Down) and E, the deck's
 *                                                  "edit". A figure must not use E for itself.
 *
 * The state is a string the figure defines, by convention its URL hash without the "#", so a
 * view captured on a slide is also a link that opens the page there. The deck stores it as is.
 * Only views anyone may see belong in it: decks are published.
 *
 * Messages are accepted from the parent window only. Outgoing ones carry no secrets (a view
 * of a public page), so they are posted without naming the parent's origin.
 */
(function () {
  "use strict";
  var KEYS = { ArrowRight: 1, ArrowLeft: 1, PageDown: 1, PageUp: 1, e: 1, E: 1, m: 1, M: 1 };    // the clicker's keys, and the deck's E (edit) and M (menu)
  var api = null, pending = 0, isReady = false;

  function post(type, body) {
    if (!DeckEmbed.embedded) return;
    var m = body || {};
    m.type = type;
    window.parent.postMessage(m, "*");
  }
  // Keys belong to the page only while text is being entered. A slider, checkbox or button that
  // was just clicked keeps the focus, and must not swallow the clicker (an arrow key would
  // otherwise move the slider and the talk would stand still).
  function typing(t) {
    if (!t) return false;
    if (t.isContentEditable || /^(TEXTAREA|SELECT)$/.test(t.tagName || "")) return true;
    return t.tagName === "INPUT" && !/^(range|checkbox|radio|button|submit|reset|color|file|image)$/i.test(t.type || "");
  }

  var DeckEmbed = {
    embedded: window.parent !== window,
    init: function (a) {
      api = a || {};
      if (!DeckEmbed.embedded) return;
      window.addEventListener("message", function (ev) {
        var d = ev.data;
        if (ev.source !== window.parent || !d || typeof d.type !== "string") return;
        if (d.type === "deck:state" && api.setState && typeof d.state === "string") api.setState(d.state, { animate: d.animate !== false });
        else if (d.type === "deck:step" && api.step) api.step(+d.step || 1, !!d.replay, +d.dur || 0);
        else if (d.type === "deck:get" && api.getState) post("deck:state", { state: api.getState(), asked: true });
      });
      // Clicker keys belong to the deck. Capture phase, so the figure's own handlers (a map
      // panning on the arrow keys) do not also act on them.
      window.addEventListener("keydown", function (ev) {
        if (!KEYS[ev.key] || ev.metaKey || ev.ctrlKey || ev.altKey || typing(ev.target)) return;
        ev.preventDefault(); ev.stopPropagation();
        post("deck:key", { key: ev.key });
      }, true);
      if (isReady) DeckEmbed.ready();
    },
    ready: function () {
      isReady = true;
      if (api) post("deck:ready", { steps: api.steps || 0 });
    },
    changed: function () {
      if (!DeckEmbed.embedded || !api || !api.getState || pending) return;
      pending = setTimeout(function () { pending = 0; post("deck:state", { state: api.getState() }); }, 150);
    }
  };
  window.DeckEmbed = DeckEmbed;
})();
