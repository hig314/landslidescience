/*
 * d2_across/buttress_app.js — small multiples for the buttressed valley wall: three columns
 * (flexural topple, rotation, translation), each with the section, FS against the ice surface
 * and FS against the water pressure; the column's own landslide dark, the other two grey.
 * Shared parameters and the equalizer on the right; each column's own parameters below it.
 * Depends on ui/tooltip.js, urlstate.js, controls.js, buttress_model.js and d3 v7.
 * Display units: m, kPa, MPa, degrees; the model runs in m, Pa, N/m.
 */
(function () {
  "use strict";
  var GS = window.GS, BM = GS.buttress;
  var INK = "#111", REF = "#c4c4c4", ICE = "#dbe9f5", ICEL = "#7fa7cc", ROCK = "#efebe2", GROUND = "#555", FAILC = "#a50f15";
  var YMAX = 4;

  function M(title, eqs, text, src, tag) {
    var h = "<h4>" + (tag ? '<span class="tag ' + tag + '">' + tag + "</span>" : "") + title + "</h4>";
    (eqs || []).forEach(function (e) { h += '<span class="eq">' + e + "</span>"; });
    if (text) h += "<div>" + text + "</div>";
    if (src) h += '<div class="src">' + src + "</div>";
    return h;
  }
  var SRC_LE = "Rigid-body limit equilibrium; Hoek &amp; Bray (1981) <i>Rock Slope Engineering</i>; Wyllie &amp; Mah (2004)";
  var m = {
    Hw: M("Wall height H<sub>w</sub>", ["crest at (H<sub>w</sub> / tan α, H<sub>w</sub>)"],
      "Height of the rock wall above the valley floor, from the toe to the crest, behind which a flat bench runs back. Every load scales with it: weight with H<sub>w</sub>², cohesion with H<sub>w</sub>, so taller walls are less stable for the same strength, and cohesion matters most on short walls. Trough walls are typically 300–1500 m.", null, "asserted"),
    alpha: M("Face angle α", ["ground: z = min(H<sub>w</sub>, x tan α), x ≥ 0"],
      "Inclination of the wall face. A steeper face lets more joint dips daylight (a planar block needs β &lt; α), carries less of the rock's weight on the face itself, and is easier to topple (Goodman's kinematic test δ ≥ 90° − α + φ<sub>d</sub>). Glacial trough walls are commonly 30–60°, cliffs steeper.", null, "asserted"),
    rho_r: M("Rock density ρ<sub>r</sub>", ["W = ρ<sub>r</sub> g A, buoyant weight (ρ<sub>r</sub> − ρ<sub>w</sub>) g A below the water table"],
      "Bulk density of the rock. Higher density means more driving weight but also more friction, in the same proportion, so on its own it changes FS only through the cohesion term (heavier rock: cohesion matters less) and through buoyancy (heavier rock loses a smaller fraction of its weight under water). 2600–2800 kg/m³ for crystalline rock.", null, "asserted"),
    zi: M("Ice surface z<sub>i</sub>", ["σ<sub>i</sub>(z) = ρ<sub>i</sub> g (z<sub>i</sub> − z),  ρ<sub>i</sub> = 917 kg/m³"],
      "Height of the glacier surface above the valley floor, where it meets the wall. The ice is taken to press on the rock with its overburden (cryostatic stress: deviatoric stresses in the ice, of order 0.1 MPa, are neglected against an overburden of 1 MPa per 110 m). The ice is a load, not a reaction: it pushes on whatever rock it touches and resists nothing else. Above z<sub>i</sub> the wall is bare. Raise it past the crest and the ice also loads the bench vertically.", "Static ice; drag of flowing ice on the wall neglected", "asserted"),
    fw: M("Water pressure f<sub>w</sub> = P<sub>w</sub> / P<sub>i</sub>", ["z<sub>w</sub> = f<sub>w</sub> (ρ<sub>i</sub>/ρ<sub>w</sub>) z<sub>i</sub>", "p<sub>e</sub>(z) = max(0, ρ<sub>i</sub> g (z<sub>i</sub> − z) − ρ<sub>w</sub> g (z<sub>w</sub> − z)<sub>+</sub>)"],
      "Water pressure at the foot of the wall as a fraction of the ice overburden there, the usual glaciological measure. The water stands at one hydrostatic level z<sub>w</sub> in the glacier's drainage and in the rock, which it permeates freely. It acts twice: it buoys the rock below z<sub>w</sub>, and it carries part of the ice load, so the ice presses on the rock only with the effective pressure p<sub>e</sub> = P<sub>i</sub> − P<sub>w</sub>. At f<sub>w</sub> = 1 (flotation) p<sub>e</sub> is zero at the foot but still grows upward to z<sub>w</sub>, since water pressure falls off faster with height than ice pressure; above z<sub>w</sub> the full ice overburden acts. 0 is a dry bed, 0.8–1 is typical of temperate glaciers in the melt season.", "Hydrostatic, freely permeating water: pore pressure on any body's closed boundary integrates to its buoyancy", "asserted"),
    beta: M("Joint dip β", ["block: plane from (z<sub>e</sub>/tan α, z<sub>e</sub>) rising at β into the slope"],
      "Dip of the joint set that dips out of the face, on which a rigid block can slide. The block must daylight (β &lt; α). With no cohesion and no ice the factor of safety is tan φ / tan β for every block whatever its size, so β close to φ puts the wall at the margin and cohesion and ice decide. The search runs over the daylight height z<sub>e</sub> and the crack position.", null, "asserted"),
    phij: M("Joint friction φ<sub>j</sub>", ["FS = (c<sub>j</sub> L + N′ tan φ<sub>j</sub>) / T"],
      "Friction angle on the sliding joint. Effective normal force N′ (after buoyancy, plus the ice's push on the face) times tan φ resists the down-dip force T. Typical rough rock joints 30–40°; clay-filled or polished joints 15–25°.", SRC_LE, "asserted"),
    cjk: M("Joint cohesion c<sub>j</sub>", ["resistance c<sub>j</sub> L on a plane of length L"],
      "Cohesion on the sliding joint (rock bridges, asperities), per unit area. It makes small blocks more stable than large ones, so with cohesion the critical block is the largest that is not buttressed: with ice against the toe, the critical block moves up to start just above the ice surface. Zero for open persistent joints; 0.1–1 MPa where rock bridges survive.", null, "asserted"),
    crack: M("Tension crack", ["block: E → plane → vertical crack at x<sub>t</sub> → bench → crest → face"],
      "Allows a vertical tension crack at the back of the block, searched over its distance behind the crest. Off: the joint runs all the way to the bench. Water in the crack needs no separate force: the hydrostatic water table already puts it in the buoyancy.", null, "asserted"),
    phim: M("Rock-mass friction φ<sub>m</sub>", ["F = R Σ[(c<sub>m</sub> b + W′<sub>v</sub> tan φ<sub>m</sub>) / m<sub>θ</sub>] / M<sub>d</sub>,  m<sub>θ</sub> = cos θ + sin θ tan φ<sub>m</sub> / F"],
      "Friction angle of the rock mass for a slip surface that cuts through it rather than following a joint (heavily jointed or weathered rock, Hoek–Brown equivalent). Enters Bishop's simplified method on every slice.", "Bishop (1955), with external loads: vertical components in each slice's normal force, all components in the moment M<sub>d</sub>", "asserted"),
    cmk: M("Rock-mass cohesion c<sub>m</sub>", ["resistance c<sub>m</sub> b / m<sub>θ</sub> per slice"],
      "Cohesion of the rock mass on a circular slip surface. Large rock-mass cohesion pushes the critical circle deep and long. Equivalent Mohr–Coulomb cohesions of jointed rock masses are typically 0.1–2 MPa.", null, "asserted"),
    topMode: M("Toppling mode", ["block: P<sub>n−1</sub> = max(P<sub>t</sub>, P<sub>s</sub>), moments about the downslope base corner", "flexural: moments about the base centre, M<sub>cap</sub> = (σ<sub>t</sub> + N/t) t² / 6"],
      "<b>Block</b> (Goodman &amp; Bray 1976): rigid columns on a stepped base of cross-joints; each column pivots on its downslope base corner or slides on its base. <b>Flexural</b> (after Aydan &amp; Kawamoto 1992): continuous columns bending as cantilevers; the base is intact rock that breaks when the linear-elastic bending stress reaches the tensile strength; no base sliding. For tall columns the flexural limit is the weaker of the two, since an elastic section resists with N·t/6 where a rigid corner pivot resists with N·t/2, and σ<sub>t</sub> t²/6 is small against weight moments of tall columns.", "Goodman &amp; Bray (1976); Aydan &amp; Kawamoto (1992); Wyllie &amp; Mah (2004) §10", "asserted"),
    delta: M("Joint dip into the slope δ", ["column axis e<sub>2</sub> = (−cos δ, sin δ), base e<sub>1</sub> = (sin δ, cos δ)"],
      "Dip of the steep joint set dipping into the slope, which cuts the rock into columns leaning toward the valley. Kinematically, toppling needs δ ≥ 90° − α + φ<sub>d</sub> (Goodman 1980), so that the column faces can slip on each other.", null, "asserted"),
    psib: M("Base angle ψ<sub>b</sub>", ["step per column a = t tan(ψ<sub>b</sub> − (90° − δ))"],
      "Overall inclination of the stepped failure base, rising into the slope from the toe. The column bases are cross-joints normal to the columns (inclined at 90° − δ); a steeper overall base steps each column up from the one below. The toe height is searched, like the daylight point of the other two modes. Commonly 10–30° steeper than the cross-joints.", null, "asserted"),
    tcol: M("Column thickness t", ["columns s ∈ [(n − 1) t, n t] along the base"],
      "Width of each column, normal to the joints. Thin columns topple more easily (their weight moment grows with height, their resistance with t), so the joint spacing is a first-order control. 1–20 m.", null, "asserted"),
    phid: M("Column-face friction φ<sub>d</sub>", ["shear P tan φ<sub>d</sub> on each column face"],
      "Friction on the joints between columns. As a column tips it slips past its neighbour, and this friction resists the rotation; it is also in the kinematic condition for toppling.", null, "asserted"),
    phip: M("Base friction φ<sub>p</sub>", ["P<sub>s</sub> = P<sub>n</sub> − (F<sub>1</sub> − tan φ<sub>p</sub> F<sub>2</sub>) / (1 − tan φ<sub>p</sub> tan φ<sub>d</sub>)"],
      "Friction on the cross-joints at the column bases. Below a column that would rather slide than tip (squat columns, low friction), the sliding force replaces the toppling one. Unused in the flexural mode.", null, "asserted"),
    sigtM: M("Tensile strength σ<sub>t</sub>", ["σ = 6M/t² − N/t ≤ σ<sub>t</sub> at the base section"],
      "Tensile strength of intact rock at the base of a flexural column. Intact rock 5–15 MPa, rock masses far less. Flexural mode only.", null, "asserted"),
    surf: M("Failure surface", ["fixed: one presumed landslide, FS(z<sub>i</sub>) on that surface", "critical: FS(z<sub>i</sub>) = min over each mode's searched surfaces"],
      "<b>Fixed</b> (the base case): one landslide whose geometry you set below; the ice is varied around it, from burying it to leaving it fully exposed, and the curves show how its stability changes. <b>Critical</b>: at every ice level each mode is re-searched for its weakest surface. That answers a different question, whether some other part of the wall fails first, and the answer is usually the bare wall just above the ice surface.", null, null),
    fsTarget: M("Tuning target: FS when fully buttressed", ["find β, chord angle, ψ<sub>b</sub> with FS<sub>mode</sub>(z<sub>i</sub> = H<sub>w</sub>) = target"],
      "The factor of safety every mode's fixed surface should have with the ice up to the crest, at the current water pressure and strengths. Press <b>Tune angles</b> to solve for each mode's failure angle: the planar joint dip β, the rotational chord angle from the toe to the entry point (through the entry distance, at the set depth), and the toppling base angle ψ<sub>b</sub>. The three landslides then start deglaciation equally stable, so the curves compare how fast each loses its buttress. FS is not monotonic in the angle: planar FS bottoms out near β ≈ 32° (≈ 2.1 at the defaults) and rotational near a chord of 36° (≈ 1.9), so lower targets have no planar or rotational solution; where there are two, the angle nearest the current one is taken. Defaults: tuned to 2.5.", null, null),
    ze: M("Daylight height z<sub>e</sub>", ["block toe at (z<sub>e</sub>/tan α, z<sub>e</sub>)"],
      "Where the presumed sliding plane comes out on the face. 0 puts the toe at the valley floor, so rising ice buries the block from its toe up. Fixed surface only.", null, "asserted"),
    dcrack: M("Tension crack behind the crest", ["x<sub>t</sub> = x<sub>cr</sub> + d"],
      "Horizontal distance from the crest to the vertical tension crack at the back of the presumed block. Larger: a bigger block. If it lies beyond where the plane meets the bench, the plane runs to the bench. Fixed surface only.", null, "asserted"),
    zE: M("Circle exit height", ["E = (z<sub>E</sub>/tan α, z<sub>E</sub>)"],
      "Where the presumed slip circle comes out on the face; 0 is the toe of the wall. Fixed surface only.", null, "asserted"),
    dB: M("Circle entry behind the crest", ["B = (x<sub>cr</sub> + d, H<sub>w</sub>)"],
      "Where the presumed slip circle enters the bench, measured from the crest. Fixed surface only.", null, "asserted"),
    rS: M("Circle depth (sagitta / chord)", ["R = (L²/4 + s²)/(2s),  s = r L"],
      "How far the arc bows below the straight chord from exit to entry, as a fraction of the chord. Small: nearly planar; large: deep-seated and strongly rotational. A circle that leaves the face too steeply is inadmissible in Bishop's method (m<sub>θ</sub> &lt; 0.2) and is reported as such. Fixed surface only.", "Bishop (1955)", "asserted"),
    zt: M("Toppling toe height", ["first column's downslope base corner at (z<sub>t</sub>/tan α, z<sub>t</sub>)"],
      "Where the stepped toppling base comes out on the face; 0 is the toe of the wall. Fixed surface only.", null, "asserted"),
    showPlanar: M("Show planar", null, "Draw the critical planar block in the section.", null, null),
    showRot: M("Show rotational", null, "Draw the critical slip circle and its sliding mass.", null, null),
    showTopple: M("Show toppling", null, "Draw the toppling columns of the critical toe: dark, toppling; pale, sliding; outlined, stable.", null, null)
  };

  m.phi = M("Friction angle φ", ["φ<sub>j</sub> = φ<sub>m</sub> = φ<sub>d</sub> = φ<sub>p</sub> = φ"],
    "One friction angle for the rock, used by all three landslides: on the sliding joint (translation, FS = (c<sub>j</sub>L + N′ tan φ)/T), through the rock mass on the slip circle (rotation, in Bishop's m<sub>θ</sub> = cos θ + sin θ tan φ/F), and on the faces between toppling columns and, for block toppling, on their bases. Higher φ raises every FS, roughly in proportion to tan φ for the frictional part; cohesion and tensile strength stay separate for each landslide, since they describe different surfaces (a joint with rock bridges, a rock mass, an intact column base). It also sets Goodman's toppling condition δ ≥ 90° − α + φ. Rough rock joints 30–40°; clay-filled or polished 15–25°.", "Hoek &amp; Bray (1981); Wyllie &amp; Mah (2004)", "asserted");
  m.chord = M("Slip-circle chord angle", ["chord from the toe exit E to the entry B on the bench", "d<sub>B</sub> = z<sub>E</sub>/tan α + (H<sub>w</sub> − z<sub>E</sub>)/tan θ<sub>c</sub> − x<sub>cr</sub>"],
    "The rotational landslide's tuned angle: the inclination of the straight line from where the circle leaves the face to where it enters the bench. Steeper: a smaller slide entering close behind the crest; gentler: a long, deep-seated one. The circle's depth below this chord is set separately. Held fixed when the wall height or face angle change; the entry distance follows. FS at full ice has a minimum in this angle (≈ 36°, FS ≈ 1.9 at the defaults), so a given FS can be reached on a steep or a gentle branch; the steep branch tops out at ≈ 2.58 where the circle would enter at the crest.", "Bishop (1955)", "asserted");
  m.fsTarget = M("Target FS", ["FS<sub>topple</sub> = FS<sub>rotation</sub> = FS<sub>translation</sub> = target"],
    "What the three landslides' factors of safety should equal at the matching ice level. <b>Locked</b> (the default): the free parameters are varied until all three equal the target. <b>Free</b>: they need only equal each other, at whatever value the smallest change gives. A target below a mode's minimum over its free parameters cannot be reached; the solver then stops as close as it can and says so.", null, null);
  m.match = M("Match at", ["crest: z<sub>i</sub> = H<sub>w</sub>", "current: z<sub>i</sub> as set"],
    "The ice level at which the three FS are made equal. <b>Ice to the crest</b>: fully buttressed, so the three start a deglaciation equally stable and the curves compare how fast each loses its buttress. <b>Current ice</b>: equal at the ice surface set on the slider.", null, null);
  var M_EQ = M("Equalize", ["min Σ<sub>modes</sub> (FS<sub>m</sub> − T)² + λ Σ (u − u<sub>0</sub>)²,  u = (x − x<sub>min</sub>)/(x<sub>max</sub> − x<sub>min</sub>) ∈ [0, 1]"],
    "Varies every parameter marked <b>free</b>, within its slider's range, until the three factors of safety agree at the matching ice level. Levenberg–Marquardt with finite-difference derivatives on the parameters scaled by their ranges; a weak pull back to the starting values (λ decaying to zero) picks the smallest change when more parameters are free than there are conditions. It is a local solver: it moves downhill from where you are and will not jump across a minimum, e.g. from the steep to the gentle branch of the rotational chord angle. Validated in Python: over the three angles it reproduces the angle scan to 0.001°.", "py/test_buttress.py", "computed");
  var M_LOCK = "<h4>Locked / free</h4><div>Click to toggle. <b>Free</b> parameters are the ones Equalize may change; <b>locked</b> ones stay as set. By default only the three tuned angles are free: the base angle ψ<sub>b</sub>, the chord angle and the joint dip β.</div>";

  // ---- specs: shared (sidebar), equalizer, and one list per column -----------------
  m.rows = M("Rows shown", [], "Which rows each column shows: the section alone, the section with FS against the ice surface, or also FS against the water pressure. Display only; nothing computed changes. Hide controls (key H) leaves only the three columns; Copy for a deck puts this view on the clipboard as a live figure for a deck (paste it on a slide in the deck editor).", null, null);
  function fx(d, unit) { return function (v) { return (+v).toFixed(d) + (unit ? " " + unit : ""); }; }
  var shared = [
    { id: "Hw", label: "Wall height", type: "range", val: 600, min: 200, max: 1500, step: 10, fmt: fx(0, "m"), lockable: true, method: m.Hw },
    { id: "alpha", label: "Face angle", type: "range", val: 45, min: 30, max: 85, step: 0.5, fmt: fx(1, "°"), lockable: true, method: m.alpha },
    { id: "rho_r", label: "Rock density", type: "range", val: 2700, min: 2200, max: 3000, step: 10, fmt: fx(0, "kg/m³"), lockable: true, method: m.rho_r },
    { id: "zi", label: "Ice surface", type: "range", val: 600, min: 0, max: 1950, step: 5, fmt: fx(0, "m"), method: m.zi },
    { id: "fw", label: "Water pressure P_w / P_i", type: "range", val: 0.8, min: 0, max: 1, step: 0.01, fmt: fx(2), lockable: true, method: m.fw },
    { id: "phi", label: "Friction angle φ", type: "range", val: 35, min: 10, max: 60, step: 0.1, fmt: fx(1, "°"), lockable: true, method: m.phi }
  ];
  var eqSpecs = [
    { id: "match", label: "Match at", type: "select", val: "crest", options: [{ v: "crest", t: "ice to the crest (fully buttressed)" }, { v: "current", t: "the current ice surface" }], method: m.match },
    { id: "fsTarget", label: "Target FS", type: "range", val: 2.5, min: 1, max: 5, step: 0.01, fmt: fx(2), lockable: true, method: m.fsTarget }
  ];
  var colSpecs = {
    topple: [
      { id: "topMode", label: "Mode", type: "select", val: "flexural", options: [{ v: "flexural", t: "flexural (cantilever, σ_t)" }, { v: "block", t: "block (rigid, Goodman & Bray)" }], method: m.topMode },
      { id: "psib", label: "Base angle ψ_b", type: "range", val: 23.09, min: 1, max: 70, step: 0.01, fmt: fx(2, "°"), lockable: true, method: m.psib },
      { id: "delta", label: "Joint dip into slope δ", type: "range", val: 80, min: 45, max: 89, step: 0.5, fmt: fx(1, "°"), lockable: true, method: m.delta },
      { id: "tcol", label: "Column thickness t", type: "range", val: 15, min: 2, max: 60, step: 0.5, fmt: fx(1, "m"), lockable: true, method: m.tcol },
      { id: "sigtM", label: "Tensile strength σ_t", type: "range", val: 1, min: 0, max: 20, step: 0.05, fmt: fx(2, "MPa"), lockable: true, only: "flexural", method: m.sigtM },
      { id: "zt", label: "Toe height", type: "range", val: 0, min: 0, max: 1500, step: 5, fmt: fx(0, "m"), lockable: true, method: m.zt }
    ],
    rot: [
      { id: "chord", label: "Chord angle", type: "range", val: 44.59, min: 5, max: 60, step: 0.01, fmt: function (v) { return (+v).toFixed(2) + "° (enters " + modelParams(state).dB.toFixed(0) + " m behind the crest)"; }, lockable: true, method: m.chord },
      { id: "rS", label: "Depth, sagitta / chord", type: "range", val: 0.1, min: 0.02, max: 0.45, step: 0.005, fmt: fx(3), lockable: true, method: m.rS },
      { id: "cmk", label: "Rock-mass cohesion c_m", type: "range", val: 400, min: 0, max: 3000, step: 5, fmt: fx(0, "kPa"), lockable: true, method: m.cmk },
      { id: "zE", label: "Exit height", type: "range", val: 0, min: 0, max: 1500, step: 5, fmt: fx(0, "m"), lockable: true, method: m.zE }
    ],
    planar: [
      { id: "beta", label: "Joint dip β", type: "range", val: 38.14, min: 10, max: 80, step: 0.01, fmt: fx(2, "°"), lockable: true, method: m.beta },
      { id: "cjk", label: "Joint cohesion c_j", type: "range", val: 100, min: 0, max: 2000, step: 5, fmt: fx(0, "kPa"), lockable: true, method: m.cjk },
      { id: "ze", label: "Daylight height", type: "range", val: 0, min: 0, max: 1500, step: 5, fmt: fx(0, "m"), lockable: true, method: m.ze }
    ]
  };
  var allSpecs = shared.concat(eqSpecs, colSpecs.topple, colSpecs.rot, colSpecs.planar);
  // How the figure is shown, not what it computes: kept in the URL (and a deck's view string)
  // but not in allSpecs, so Reset, the sweeps' cache keys and Equalize leave them alone.
  var viewSpecs = [
    { id: "rows", label: "Show", type: "select", val: "all", options: [{ v: "all", t: "section, FS–ice, FS–water" }, { v: "ice", t: "section, FS–ice" }, { v: "sec", t: "section only" }], method: m.rows },
    { id: "ui", label: "Controls", type: "select", val: "full", options: [{ v: "full", t: "shown" }, { v: "figure", t: "hidden" }] }
  ];
  // Embed (?embed=1, or in a frame): a slide in a deck. The deck's protocol is ui/deck-embed.js
  // (a copy of the Presentation project's): the view is this page's query string without the
  // "?", sent as deck:state on every change and applied when the deck sends one. Controls are
  // hidden unless the view says ui=full; H shows them (for the deck editor's Use).
  var EMBED = /[?&]embed=1\b/.test(window.location.search) || !!(window.DeckEmbed && DeckEmbed.embedded);
  var url = GS.ui.urlState(GS.ui.toUrlSpecs(allSpecs.concat(viewSpecs)));
  if (EMBED) { document.body.classList.add("embed"); url.write = function () {}; }
  var state = url.read();
  if (EMBED && !/[?&]ui=/.test(window.location.search)) state.ui = "figure";
  var FREE0 = { psib: true, chord: true, beta: true };
  var locks = {};
  function resetLocks() { allSpecs.forEach(function (c) { if (c.lockable) locks[c.id] = !FREE0[c.id]; }); }
  resetLocks();
  // display unit -> model unit
  var SCALE = { cjk: ["cj", 1e3], cmk: ["cm", 1e3], sigtM: ["sigt", 1e6] };
  function modelKey(id) { return SCALE[id] ? SCALE[id][0] : id; }
  function modelScale(id) { return SCALE[id] ? SCALE[id][1] : 1; }

  function chordMax(p) { return BM.angleRange(p, "rot")[1]; }
  function modelParams(s) {
    var p = BM.params({ Hw: s.Hw, alpha: s.alpha, rho_r: s.rho_r, zi: s.zi, fw: s.fw, crack: false,
      phij: s.phi, phim: s.phi, phid: s.phi, phip: s.phi, // one friction angle for the rock
      beta: s.beta, cj: s.cjk * 1e3, ze: s.ze,
      cm: s.cmk * 1e3, zE: s.zE, rS: s.rS,
      topMode: s.topMode, delta: s.delta, psib: s.psib, tcol: s.tcol, sigt: s.sigtM * 1e6, zt: s.zt,
      surf: "fixed" });
    var q = BM.setAngle(p, "rot", Math.min(s.chord, chordMax(p)));
    q.dB = Math.max(1, q.dB);
    return q;
  }

  // ---- layout ---------------------------------------------------------------------
  var COLS = [
    { mode: "topple", title: function () { return state.topMode === "flexural" ? "Flexural topple" : "Block topple"; } },
    { mode: "rot", title: function () { return "Rotation"; } },
    { mode: "planar", title: function () { return "Translation"; } }
  ];
  var TIP_TITLE = {
    topple: M("Topple", ["flexural: P<sub>n−1</sub> = [τ<sub>O</sub> + (t/6)F<sub>2</sub> − σ<sub>t</sub>t²/6 + P<sub>n</sub>(M<sub>n</sub> − (2t/3)tan φ<sub>d</sub>)] / (L<sub>n</sub> + (t/3)tan φ<sub>d</sub>)", "block: P<sub>n−1</sub> = max(P<sub>t</sub>, P<sub>s</sub>);  failure when P<sub>0</sub> &gt; 0"],
      "Columns between joints dipping δ into the slope, on a base rising at ψ<sub>b</sub> from the toe, swept from the top down: each column needs a push from the one below to stay put; FS is the strength reduction that brings the toe column exactly to equilibrium. The ice props the columns whose faces it touches; the upper columns, which drive the failure, lose their support first as it thins.", "Goodman &amp; Bray (1976); Aydan &amp; Kawamoto (1992)", "computed"),
    rot: M("Rotation", ["F = R Σ[(c<sub>m</sub> b + W′<sub>v</sub> tan φ<sub>m</sub>)/m<sub>θ</sub>] / M<sub>d</sub>,  m<sub>θ</sub> = cos θ + sin θ tan φ<sub>m</sub>/F"],
      "A rigid circular body in the rock mass, leaving the face at the toe and entering the bench. Bishop's simplified method of slices with external loads: the ice's effective pressure enters each slice's normal force (vertical part) and the moment about the centre (all of it).", "Bishop (1955)", "computed"),
    planar: M("Translation", ["FS = (c<sub>j</sub> L + N′ tan φ<sub>j</sub>) / T"],
      "A rigid block sliding on a joint dipping β from the toe to the bench. T and N′ are the resultant of weight, buoyancy and the ice's push on the face, resolved along and normal to the joint.", "Hoek &amp; Bray (1981)", "computed")
  };
  var cols = {};
  COLS.forEach(function (c) {
    var d = d3.select("#multiples").append("div").attr("class", "col");
    var h = d.append("h2");
    var tt = h.append("span").attr("class", "has-tip");
    GS.ui.tip.attach(tt, TIP_TITLE[c.mode]);
    var fs = h.append("span").attr("class", "fs");
    var sub = d.append("div").attr("class", "sub");
    var sec = d.append("svg");
    GS.ui.tip.attach(d.append("div").attr("class", "row-cap row-ice has-tip").text(c.mode === "topple" ? "FS as the ice surface rises from the floor past the crest ⓘ" : "\u00a0"), TIP_ICE_CAP());
    var pIce = d.append("svg").attr("class", "row-ice");
    GS.ui.tip.attach(d.append("div").attr("class", "row-cap row-w has-tip").text(c.mode === "topple" ? "FS as the water pressure rises, at the current ice ⓘ" : "\u00a0"), TIP_W_CAP());
    var pW = d.append("svg").attr("class", "row-w");
    var params = d.append("div").attr("class", "params");
    cols[c.mode] = { def: c, title: tt, fs: fs, sub: sub, sec: sec, pIce: pIce, pW: pW, params: params };
  });

  // ---- controls -------------------------------------------------------------------
  var refreshers = [];
  function addLocks(host, specs) {
    specs.forEach(function (c) {
      if (!c.lockable) return;
      var lab = host.select('label[for="' + c.id + '"]');
      var lk = lab.append("span").attr("class", "lock" + (locks[c.id] ? "" : " free")).text(locks[c.id] ? "locked" : "free")
        .on("click", function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          locks[c.id] = !locks[c.id];
          d3.select(this).classed("free", !locks[c.id]).text(locks[c.id] ? "locked" : "free");
        });
      GS.ui.tip.attach(lk, M_LOCK);
    });
  }
  function build(host, specs) {
    host.selectAll("*").remove();
    var ctl = GS.ui.buildControls(host, specs, state, onChange);
    addLocks(host, specs);
    return ctl;
  }
  var ctlShared, ctlEq, ctlCols = {}, ctlView = null;
  function buildCol(mode) {
    var specs = colSpecs[mode].filter(function (c) { return !c.only || c.only === state.topMode; });
    ctlCols[mode] = build(cols[mode].params, specs);
  }
  function refreshAll() {
    ctlShared.refresh(); ctlEq.refresh();
    Object.keys(ctlCols).forEach(function (k) { ctlCols[k].refresh(); });
  }

  // ---- section ----------------------------------------------------------------------
  var SW = 340, SM = 4;
  function sectionGeom(p, r) {
    var xcr = BM.crestX(p), xmin = -0.3 * p.Hw, xmax = xcr + 0.8 * p.Hw, zmin = -0.04 * p.Hw, zmax = 1.32 * p.Hw;
    r.planar.poly && r.planar.poly.forEach(function (q) { xmax = Math.max(xmax, q[0] + 0.05 * p.Hw); });
    if (r.rot.circ) xmax = Math.max(xmax, r.rot.circ.B[0] + 0.05 * p.Hw);
    r.topple.cols && r.topple.cols.forEach(function (c) { c.poly.forEach(function (q) { xmax = Math.max(xmax, q[0] + 0.05 * p.Hw); }); });
    var s = (SW - 2 * SM) / (xmax - xmin);
    return { xcr: xcr, xmin: xmin, xmax: xmax, zmin: zmin, zmax: zmax, s: s, H: (zmax - zmin) * s + 2 * SM,
      X: function (x) { return SM + (x - xmin) * s; }, Z: function (z) { return SM + (zmax - z) * s; } };
  }
  function pathOf(g, pts, close) {
    return "M" + pts.map(function (q) { return g.X(q[0]).toFixed(1) + "," + g.Z(q[1]).toFixed(1); }).join("L") + (close ? "Z" : "");
  }
  function surfacePaths(p, r, g) {
    var out = {};
    if (r.planar.poly) out.planar = { mass: pathOf(g, r.planar.poly, true), line: pathOf(g, [r.planar.poly[0], r.planar.poly[1]], false) };
    if (r.rot.circ) {
      var ci = r.rot.circ, arc = [], k;
      for (k = 0; k <= 60; k++) {
        var x = ci.E[0] + (ci.B[0] - ci.E[0]) * k / 60;
        arc.push([x, ci.zc - Math.sqrt(Math.max(0, ci.R * ci.R - (x - ci.xc) * (x - ci.xc)))]);
      }
      var mass = arc.slice();
      if (ci.B[0] > g.xcr && ci.E[0] < g.xcr) mass.push([g.xcr, p.Hw]);
      out.rot = { mass: pathOf(g, mass, true), line: pathOf(g, arc, false) };
    }
    if (r.topple.cols && r.topple.cols.length) {
      var e1 = BM.toppleFrame(p)[0], cs = r.topple.cols;
      var base = "M" + cs.map(function (c) { return g.X(c.px).toFixed(1) + "," + g.Z(c.pz).toFixed(1) + "L" + g.X(c.px + p.tcol * e1[0]).toFixed(1) + "," + g.Z(c.pz + p.tcol * e1[1]).toFixed(1); }).join("M");
      // the whole presumed slide, toe to head, shaded as one and cut by every column's joints
      out.topple = { line: base, cols: cs.map(function (c) { return pathOf(g, c.poly, true); }) };
    }
    return out;
  }
  var TIP_SEC = M("Section", ["rock: z ≤ min(H<sub>w</sub>, x tan α); ice to z<sub>i</sub>; water table z<sub>w</sub> = f<sub>w</sub>(ρ<sub>i</sub>/ρ<sub>w</sub>)z<sub>i</sub>"],
    "To scale, the same in all three columns. The valley and its glacier (pale blue) on the left, the wall and the bench on the right; the dotted line is the water table. Dark: this column's landslide (for toppling, the stepped base and the columns that move); grey: the other two. The thin blue line on the face is the ice's effective pressure, drawn outward from the rock to a fixed scale.", null, "computed");
  function drawSection(col, p, r, g, paths) {
    var svg = col.sec.attr("viewBox", "0 0 " + SW + " " + g.H.toFixed(0));
    svg.selectAll("*").remove();
    var ta = Math.tan(p.alpha * Math.PI / 180), Hw = p.Hw, zi = p.zi, zw = r.zw;
    svg.append("path").attr("d", pathOf(g, [[g.xmin, g.zmin], [g.xmin, 0], [0, 0], [g.xcr, Hw], [g.xmax, Hw], [g.xmax, g.zmin]], true)).attr("fill", ROCK);
    if (zi > 0) {
      var ice = zi <= Hw ? [[g.xmin, 0], [g.xmin, zi], [zi / ta, zi], [0, 0]] : [[g.xmin, 0], [g.xmin, zi], [g.xmax, zi], [g.xmax, Hw], [g.xcr, Hw], [0, 0]];
      svg.append("path").attr("d", pathOf(g, ice, true)).attr("fill", ICE);
      svg.append("path").attr("d", pathOf(g, zi <= Hw ? [[g.xmin, zi], [zi / ta, zi]] : [[g.xmin, zi], [g.xmax, zi]], false)).attr("stroke", ICEL).attr("stroke-width", 0.8).attr("fill", "none");
    }
    // the other two landslides, grey; then this one, dark
    var me = col.def.mode;
    ["topple", "rot", "planar"].forEach(function (k) {
      if (k === me || !paths[k]) return;
      svg.append("path").attr("d", paths[k].line).attr("stroke", REF).attr("stroke-width", 1).attr("fill", "none");
    });
    var mine = paths[me];
    if (mine) {
      if (mine.mass) svg.append("path").attr("d", mine.mass).attr("fill", "rgba(0,0,0,0.07)");
      if (mine.cols) {
        // one translucent layer: opaque fills in a group with opacity, so the shared column edges add no seams
        var sh = svg.append("g").attr("opacity", 0.07);
        mine.cols.forEach(function (d) { sh.append("path").attr("d", d).attr("fill", "#000").attr("stroke", "#000").attr("stroke-width", 0.5); });
        mine.cols.forEach(function (d) { svg.append("path").attr("d", d).attr("fill", "none").attr("stroke", "#888").attr("stroke-width", 0.3); });
      }
      svg.append("path").attr("d", mine.line).attr("stroke", INK).attr("stroke-width", 1.6).attr("fill", "none");
    }
    // ground line over everything
    svg.append("path").attr("d", pathOf(g, [[g.xmin, 0], [0, 0], [g.xcr, Hw], [g.xmax, Hw]], false)).attr("stroke", GROUND).attr("stroke-width", 0.9).attr("fill", "none");
    if (zw > 0) svg.append("path").attr("d", pathOf(g, [[g.xmin, zw], [g.xmax, zw]], false)).attr("stroke", ICEL).attr("stroke-width", 0.8).attr("stroke-dasharray", "1.5 2.5").attr("fill", "none");
    // effective pressure on the face, to scale
    if (zi > 0) {
      var kk = 0.15 * Hw / (p.rho_i * BM.G * 1.3 * Hw), sa = Math.sin(p.alpha * Math.PI / 180), ca = Math.cos(p.alpha * Math.PI / 180), face = [], zt = Math.min(zi, Hw), j;
      for (j = 0; j <= 40; j++) { var z = zt * j / 40, pe = BM.pEff(p, z, zw); face.push([z / ta - sa * kk * pe, z + ca * kk * pe]); }
      svg.append("path").attr("d", pathOf(g, face, false)).attr("stroke", ICEL).attr("stroke-width", 0.8).attr("fill", "none");
    }
    if (me === "topple") {
      if (zi > 0) svg.append("text").attr("class", "lab").attr("x", g.X(g.xmin) + 2).attr("y", g.Z(zi) - 3).text("ice " + zi.toFixed(0) + " m");
      if (zw > 0) svg.append("text").attr("class", "lab").attr("x", g.X(g.xmin) + 2).attr("y", g.Z(zw) + 10).text("water table");
      var sb = Hw >= 800 ? 200 : 100;
      svg.append("path").attr("stroke", "#555").attr("stroke-width", 1).attr("d", "M" + g.X(g.xmax) + "," + g.Z(g.zmin) + "h" + (-sb * g.s));
      svg.append("text").attr("class", "tick").attr("text-anchor", "end").attr("x", g.X(g.xmax)).attr("y", g.Z(g.zmin) - 3).text(sb + " m");
    }
    var hit = svg.append("rect").attr("width", SW).attr("height", g.H).attr("fill", "transparent").attr("class", "has-tip");
    GS.ui.tip.attach(hit, TIP_SEC);
  }

  // ---- FS panels ------------------------------------------------------------------------
  function TIP_ICE_CAP() { return function () { return TIP_ICE; }; }
  function TIP_W_CAP() { return function () { return TIP_W; }; }
  var PW = 340, PH = 112, PM = { l: 24, r: 34, t: 6, b: 20 };
  var TIP_ICE = M("FS against the ice surface", ["FS<sub>m</sub>(z<sub>i</sub>) for the fixed landslide, z<sub>i</sub> from 0 to 1.3 H<sub>w</sub>"],
    "The same landslide under every ice surface, from fully exposed (left) to buried past the crest (right), all else as set; the water table rises with the ice at the set water fraction. Read leftward as a deglaciation: where the dark curve crosses FS = 1 (dotted) this landslide fails as the ice thins. Grey: the other two landslides. The thin vertical line is the current ice. Capped at FS = " + YMAX + ".", null, "computed");
  var TIP_W = M("FS against the water pressure", ["FS<sub>m</sub>(f<sub>w</sub>) at the current z<sub>i</sub>,  z<sub>w</sub> = f<sub>w</sub>(ρ<sub>i</sub>/ρ<sub>w</sub>)z<sub>i</sub>"],
    "The same landslide at the current ice surface, from a dry bed (left) to flotation at the foot (right). Water costs stability twice: buoyancy takes weight, and so friction, from the rock below the water table, and the water pressure carries part of the ice load, so the buttress shrinks. Flat when there is no ice.", null, "computed");
  function drawFS(svg, rows, key, xmax, cur, ticks, tip, fmtX) {
    svg.attr("viewBox", "0 0 " + PW + " " + PH);
    svg.selectAll("*").remove();
    var x = d3.scaleLinear().domain([0, xmax]).range([PM.l, PW - PM.r]), y = d3.scaleLinear().domain([0, YMAX]).range([PH - PM.b, PM.t]);
    // range frame axes
    svg.append("path").attr("class", "axis").attr("d", "M" + x(0) + "," + (PH - PM.b + 4) + "H" + x(xmax));
    svg.append("path").attr("class", "axis").attr("d", "M" + (PM.l - 4) + "," + y(0) + "V" + y(YMAX));
    ticks.forEach(function (t) {
      svg.append("text").attr("class", "tick").attr("x", x(t[0])).attr("y", PH - 4).attr("text-anchor", "middle").text(t[1]);
      svg.append("path").attr("class", "axis").attr("d", "M" + x(t[0]) + "," + (PH - PM.b + 4) + "v3");
    });
    [0, 1, 2, 3, 4].forEach(function (v) { svg.append("text").attr("class", "tick").attr("x", PM.l - 7).attr("y", y(v) + 3).attr("text-anchor", "end").text(v); });
    svg.append("path").attr("d", "M" + x(0) + "," + y(1) + "H" + x(xmax)).attr("stroke", "#999").attr("stroke-width", 0.6).attr("stroke-dasharray", "1 2.5");
    svg.append("path").attr("d", "M" + x(cur) + "," + y(0) + "V" + y(YMAX)).attr("stroke", "#ccc").attr("stroke-width", 0.6);
    var ln = function (k) { return d3.line().x(function (d) { return x(d.v); }).y(function (d) { return y(Math.min(d[k], YMAX)); }).defined(function (d) { return d[k] !== null; }); };
    ["topple", "rot", "planar"].forEach(function (k) { if (k !== key && rows.length > 1) svg.append("path").attr("d", ln(k)(rows)).attr("stroke", REF).attr("stroke-width", 1).attr("fill", "none"); });
    if (rows.length > 1) {
      svg.append("path").attr("d", ln(key)(rows)).attr("stroke", INK).attr("stroke-width", 1.5).attr("fill", "none");
      var hit = svg.append("path").attr("d", ln(key)(rows)).attr("stroke", "transparent").attr("stroke-width", 12).attr("fill", "none").attr("class", "has-tip").style("pointer-events", "stroke");
      GS.ui.tip.attach(hit, tip);
      var last = rows[rows.length - 1];
      if (last[key] !== null) svg.append("text").attr("class", "val").attr("x", x(last.v) + 3).attr("y", y(Math.min(last[key], YMAX)) + 3).text(last[key] >= BM.FSMAX ? "> 10" : last[key].toFixed(2));
    }
    // the current value, a dot
    if (curFS[key] !== null && curFS[key] !== undefined) {
      var fy = y(Math.min(curFS[key], YMAX));
      svg.append("circle").attr("cx", x(cur)).attr("cy", fy).attr("r", 2.2).attr("fill", curFS[key] < 1 ? FAILC : INK);
    }
  }

  // ---- sweeps (fixed surfaces: cheap, computed synchronously) ----------------------------
  var cache = { zi: { key: null, rows: [] }, fw: { key: null, rows: [] } };
  function sweepKey(skip) {
    var o = {};
    allSpecs.forEach(function (c) { if (c.id !== skip && c.id !== "fsTarget" && c.id !== "match") o[c.id] = state[c.id]; });
    return JSON.stringify(o);
  }
  function sweep(which, values) {
    var base = modelParams(state);
    return values.map(function (v) {
      var q = BM.params(base); q[which] = v;
      var r = BM.evaluate(q);
      return { v: v, topple: r.topple.fs, rot: r.rot.fs, planar: r.planar.fs };
    });
  }
  function ensureSweeps(skipFw) {
    var kz = sweepKey("zi"), kf = sweepKey("fw"), i, v;
    if (cache.zi.key !== kz) {
      v = []; for (i = 0; i <= 26; i++) v.push(state.Hw * i / 20);
      cache.zi = { key: kz, rows: sweep("zi", v) };
    }
    if (!skipFw && cache.fw.key !== kf) {
      v = []; for (i = 0; i <= 20; i++) v.push(i / 20);
      cache.fw = { key: kf, rows: sweep("fw", v) };
    }
  }

  // ---- readout ---------------------------------------------------------------------------
  var TIP_RO = M("Factors of safety", ["now: at the set ice and water", "crest: z<sub>i</sub> = H<sub>w</sub>;  no ice: z<sub>i</sub> = 0"],
    "Each landslide's FS at the current state, fully buttressed (ice to the crest) and with the glacier gone; red below 1. The water fraction is as set throughout.", null, "computed");
  function fsTxt(f) { return f === null || f === undefined ? "—" : (f >= BM.FSMAX ? "&gt; 10" : f.toFixed(2)); }
  function cls(f) { return f !== null && f < 1 ? ' class="fail"' : ""; }
  function drawReadout(p, r) {
    var rows = cache.zi.rows, crest = rows[20], none = rows[0];
    var h = '<table class="has-tip"><tr><th></th><th>now</th><th>crest</th><th>no ice</th></tr>';
    COLS.forEach(function (c) {
      var k = c.mode;
      h += "<tr><td>" + c.title() + "</td><td" + cls(curFS[k]) + ">" + fsTxt(curFS[k]) + "</td><td" + cls(crest[k]) + ">" + fsTxt(crest[k]) + "</td><td" + cls(none[k]) + ">" + fsTxt(none[k]) + "</td></tr>";
    });
    h += "</table><div style='margin-top:4px'>water table " + r.zw.toFixed(0) + " m · p<sub>e</sub> at the foot " + (BM.pEff(p, 0, r.zw) / 1e6).toFixed(2) + " MPa</div>";
    var ro = d3.select("#readout").html(h);
    GS.ui.tip.attach(ro.select("table"), TIP_RO);
  }

  // ---- update ----------------------------------------------------------------------------
  var curFS = {};
  function subText(mode, p, r) {
    if (mode === "topple") {
      var nt = 0; (r.topple.modes || []).forEach(function (md) { if (md !== "s") nt++; });
      return "δ " + p.delta.toFixed(1) + "°, base ψ<sub>b</sub> " + p.psib.toFixed(2) + "°; " + nt + " of " + r.topple.cols.length + " columns move" +
        (p.delta < 90 - p.alpha + p.phid ? '; <span style="color:' + FAILC + '">fails Goodman\'s kinematic test (δ &lt; 90° − α + φ<sub>d</sub>)</span>' : "");
    }
    if (mode === "rot") {
      if (r.rot.fs === null) return '<span style="color:' + FAILC + '">inadmissible circle: it leaves the face too steeply for Bishop (m<sub>θ</sub> &lt; 0.2)</span>';
      return "chord " + BM.chordAngle(p).toFixed(2) + "°, radius " + r.rot.circ.R.toFixed(0) + " m, entering " + p.dB.toFixed(0) + " m behind the crest";
    }
    if (!r.planar.poly) return '<span style="color:' + FAILC + '">no block: the joint does not daylight (β ≥ α)</span>';
    var pl = r.planar.poly, L = Math.sqrt(Math.pow(pl[1][0] - pl[0][0], 2) + Math.pow(pl[1][1] - pl[0][1], 2));
    return "joint β " + p.beta.toFixed(2) + "°, " + L.toFixed(0) + " m long, toe to bench";
  }
  function update(skipFw) {
    var p = modelParams(state), r = BM.evaluate(p);
    curFS = { topple: r.topple.fs, rot: r.rot.fs, planar: r.planar.fs };
    ensureSweeps(skipFw);
    var g = sectionGeom(p, r), paths = surfacePaths(p, r, g);
    var ziMax = 1.3 * state.Hw;
    var zTicks = [[0, "0"], [state.Hw / 2, (state.Hw / 2).toFixed(0)], [state.Hw, "crest"], [ziMax, ziMax.toFixed(0) + " m"]];
    var wTicks = [[0, "dry"], [0.5, "0.5"], [1, "flotation"]];
    var fwStale = cache.fw.key !== sweepKey("fw");
    COLS.forEach(function (c) {
      var col = cols[c.mode], f = curFS[c.mode];
      col.title.text(MOBILE ? SHORT[c.mode] : c.title());
      col.fs.classed("fail", f !== null && f < 1).html(f === null ? "—" : "FS " + fsTxt(f));
      col.sub.html(subText(c.mode, p, r));
      drawSection(col, p, r, g, paths);
      drawFS(col.pIce, cache.zi.rows, c.mode, ziMax, state.zi, zTicks, TIP_ICE);
      drawFS(col.pW, cache.fw.rows, c.mode, 1, state.fw, wTicks, TIP_W);
      col.pW.style("opacity", fwStale ? 0.35 : null);
    });
    drawReadout(p, r);
    if (MOBILE) { drawMobile(ziMax, zTicks); mSync(); }
    fit();
  }
  function onChange(id) {
    if (id === "topMode") { buildCol("topple"); }
    eqMsg("");
    refreshAll(); // labels that depend on other values (the chord's entry distance)
    save(); update(false);
  }

  // ---- equalize ------------------------------------------------------------------------------
  function eqMsg(h) { d3.select("#eqStatus").html(h); }
  d3.select("#eqBtn").on("click", function () {
    setPlaying(false);
    var p = modelParams(state), vars = [], ids = [];
    var active = shared.concat(colSpecs.topple.filter(function (c) { return !c.only || c.only === state.topMode; }), colSpecs.rot, colSpecs.planar);
    active.forEach(function (c) {
      if (!c.lockable || locks[c.id]) return;
      var sc = modelScale(c.id), lo = c.min * sc, hi = c.max * sc;
      if (c.id === "chord") hi = Math.min(hi, chordMax(p) - 0.01);
      vars.push([modelKey(c.id), lo, hi]); ids.push(c.id);
    });
    if (!vars.length) { eqMsg('<span class="fail">Nothing is free: mark at least one parameter free.</span>'); return; }
    var target = locks.fsTarget ? state.fsTarget : null;
    var e = BM.equalize(p, vars, target, state.match);
    ids.forEach(function (id, i) { state[id] = e.x[i] / modelScale(id); });
    if (target === null) state.fsTarget = (e.fs[0] + e.fs[1] + e.fs[2]) / 3;
    refreshAll(); save(); update(false);
    var at = state.match === "crest" ? "with ice to the crest" : "at the current ice";
    var fsList = "topple " + e.fs[2].toFixed(3) + ", rotation " + e.fs[1].toFixed(3) + ", translation " + e.fs[0].toFixed(3);
    if (e.err < 1e-3) eqMsg("Equal " + at + ": " + fsList + " (varied " + ids.length + " parameter" + (ids.length > 1 ? "s" : "") + ", " + e.iters + " iterations).");
    else {
      var need = target === null ? 2 : 3; // conditions: three equal FS, or three equal to the target
      var why = ids.length < need
        ? "Only " + ids.length + " parameter" + (ids.length > 1 ? "s are" : " is") + " free, but " + (target === null ? "making three FS equal" : "putting three FS on the target") +
          " takes " + need + " conditions: free at least " + need + ", or one in each landslide."
        : "A free parameter may have hit its range, or the target lies below a landslide's minimum; the solver is local and will not cross a minimum of FS.";
      eqMsg('<span class="fail">Could not make them equal ' + at + " (spread " + e.err.toFixed(3) + "): " + fsList + ". " + why + "</span>");
    }
  });

  // ---- export: the three columns as one SVG figure -------------------------------------------
  // Each column's live section and FS panels are nested as <svg> elements with their own
  // viewBoxes, under the column title (with its FS) and subtitle; the row captions on the
  // left; a line of the parameters at the foot so the figure carries its own state.
  // Invisible hover targets are dropped; the page's text styles are inlined.
  var SVG_STYLE = "text{font-family:Georgia,'Times New Roman',serif}.tick{font-size:9px;fill:#777}.lab{font-size:10px;fill:#555;font-style:italic}" +
    ".val{font-size:10px;fill:#111}.axis{stroke:#999;stroke-width:0.6;fill:none}.ttl{font-size:17px;fill:#111}.fs{font-size:17px;fill:#111}" +
    ".fs.fail{fill:#a50f15}.sub{font-size:10px;fill:#666;font-style:italic}.cap{font-size:10px;fill:#666;font-style:italic}.foot{font-size:9px;fill:#777}";
  function esc(t) { return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
  function vbH(sel) { return +sel.attr("viewBox").split(" ")[3]; }
  function inner(sel) {
    var n = sel.node().cloneNode(true);
    Array.prototype.slice.call(n.querySelectorAll('[stroke="transparent"], [fill="transparent"]')).forEach(function (e) { e.parentNode.removeChild(e); });
    return n.innerHTML;
  }
  function footLine() {
    var s = state;
    return "Wall " + s.Hw.toFixed(0) + " m, face " + s.alpha.toFixed(1) + "°, rock " + s.rho_r.toFixed(0) + " kg/m³; ice surface " + s.zi.toFixed(0) +
      " m, water P_w/P_i " + s.fw.toFixed(2) + ". Topple (" + s.topMode + "): δ " + s.delta.toFixed(1) + "°, ψ_b " + s.psib.toFixed(2) + "°, t " + s.tcol.toFixed(1) +
      " m" + (s.topMode === "flexural" ? ", σ_t " + s.sigtM.toFixed(2) + " MPa" : "") +
      ". Rotation: chord " + s.chord.toFixed(2) + "°, depth " + s.rS.toFixed(3) + ", c_m " + s.cmk.toFixed(0) +
      " kPa. Translation: β " + s.beta.toFixed(2) + "°, c_j " + s.cjk.toFixed(0) + " kPa. Friction φ " + s.phi.toFixed(1) + "° throughout.";
  }
  function buildSVG() {
    var CW = 340, GAP = 30, x0 = 10, y0 = 10, hT = 24, hS = 16, hC = 16, parts = [], ymax = 0;
    COLS.forEach(function (c, i) {
      var col = cols[c.mode], x = x0 + i * (CW + GAP), y = y0, f = curFS[c.mode];
      parts.push('<text class="ttl" x="' + x + '" y="' + (y + 16) + '">' + esc(c.title()) + "</text>");
      parts.push('<text class="fs' + (f !== null && f < 1 ? " fail" : "") + '" x="' + (x + CW) + '" y="' + (y + 16) + '" text-anchor="end">' + esc(f === null ? "—" : "FS " + (f >= BM.FSMAX ? "> 10" : f.toFixed(2))) + "</text>");
      y += hT;
      parts.push('<text class="sub" x="' + x + '" y="' + (y + 9) + '">' + esc(col.sub.node().textContent) + "</text>");
      y += hS;
      [[col.sec, null], [col.pIce, "FS as the ice surface rises from the floor past the crest"], [col.pW, "FS as the water pressure rises, at the current ice"]].forEach(function (pr) {
        if (pr[1] !== null) {
          if (i === 0) parts.push('<text class="cap" x="' + x + '" y="' + (y + 11) + '">' + esc(pr[1]) + "</text>");
          y += hC;
        }
        var h = vbH(pr[0]), op = pr[0].style("opacity");
        parts.push('<svg x="' + x + '" y="' + y + '" width="' + CW + '" height="' + h.toFixed(1) + '" viewBox="0 0 ' + CW + " " + h.toFixed(1) + '" overflow="visible"' +
          (op && +op < 1 ? ' opacity="' + op + '"' : "") + ">" + inner(pr[0]) + "</svg>");
        y += h + 6;
      });
      ymax = Math.max(ymax, y);
    });
    var W = x0 * 2 + 3 * CW + 2 * GAP, H = ymax + 22;
    parts.push('<text class="foot" x="' + x0 + '" y="' + (ymax + 12) + '">' + esc(footLine()) + "</text>");
    var svg = '<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="' + W + '" height="' + H.toFixed(0) + '" viewBox="0 0 ' + W + " " + H.toFixed(0) + '">' +
      "<style>" + SVG_STYLE + '</style><rect width="100%" height="100%" fill="#fffff8"/>' + parts.join("") + "</svg>";
    return svg;
  }
  function exportSVG() {
    var svg = buildSVG(), blob = new Blob([svg], { type: "image/svg+xml" }), a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "buttressed_wall_ice" + state.zi.toFixed(0) + "m.svg";
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }
  d3.select("#svgBtn").on("click", exportSVG);
  window.GS_buttress_svg = buildSVG; // the figure as a string, without downloading it

  // ---- transport -----------------------------------------------------------------------------
  var playing = false, raf = null;
  function frame() {
    if (!playing) return;
    state.zi = Math.max(0, state.zi - 1.3 * state.Hw / 200);
    ctlShared.refresh();
    update(true);
    if (state.zi <= 0) { setPlaying(false); return; }
    raf = requestAnimationFrame(frame);
  }
  function setPlaying(v) {
    if (v === playing) return;
    playing = v;
    d3.selectAll("#playPause, #mPlay").text(playing ? "❚❚ Pause" : "▶ Deglaciate");
    if (playing) {
      if (state.zi <= 0) state.zi = Math.round(1.3 * state.Hw / 5) * 5;
      raf = requestAnimationFrame(frame);
    } else {
      if (raf) cancelAnimationFrame(raf);
      save(); update(false);
    }
  }
  d3.select("#playPause").on("click", function () { setPlaying(!playing); });
  d3.select("#resetBtn").on("click", reset);
  function reset() {
    setPlaying(false);
    allSpecs.forEach(function (c) { state[c.id] = c.val; });
    resetLocks();
    ctlShared = build(d3.select("#controls"), shared); ctlEq = build(d3.select("#eqControls"), eqSpecs);
    COLS.forEach(function (c) { buildCol(c.mode); });
    eqMsg(""); save(); update(false);
  }

  // ---- view: rows, controls, embedding in a deck ---------------------------------------------
  function save() { url.write(state); if (window.DeckEmbed) DeckEmbed.changed(); }
  function applyView() {
    var b = d3.select("body");
    b.classed("rows-ice", state.rows === "ice").classed("rows-sec", state.rows === "sec").classed("figure", state.ui === "figure");
    d3.select("#hideBtn").text(state.ui === "figure" ? "Show controls" : "Hide controls");
    if (ctlView) ctlView.refresh();
    fit();
  }
  // Embedded, the layout keeps a fixed width (CSS) and is scaled to fit the frame, centred.
  function fit() {
    if (!EMBED) return;
    var el = document.querySelector(".layout");
    el.style.transform = "none";
    var w = el.offsetWidth, h = el.offsetHeight, W = window.innerWidth, H = window.innerHeight;
    if (!w || !h) return;
    var k = Math.min(W / w, H / h);
    el.style.transform = "translate(" + ((W - w * k) / 2).toFixed(1) + "px," + ((H - h * k) / 2).toFixed(1) + "px) scale(" + k.toFixed(4) + ")";
  }
  window.addEventListener("resize", fit);
  function setUI(v) { state.ui = v; applyView(); save(); }
  d3.select("#hideBtn").on("click", function () { setUI(state.ui === "figure" ? "full" : "figure"); });
  d3.select("#uiToggle").on("click", function () { setUI("full"); });
  document.addEventListener("keydown", function (ev) {
    if ((ev.key !== "h" && ev.key !== "H") || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    var t = ev.target;
    if (t && (t.isContentEditable || /^(TEXTAREA|SELECT)$/.test(t.tagName) || (t.tagName === "INPUT" && !/^(range|checkbox|radio|button)$/i.test(t.type)))) return;
    ev.preventDefault();
    setUI(state.ui === "figure" ? "full" : "figure");
  });
  // A deck's view string: this page's whole query (every parameter, the rows, the controls).
  function viewString() { return url.query(state); }
  function setView(str, animate) {
    var ns = url.read(str), from = {}, to = {}, other = false;
    setPlaying(false);
    allSpecs.forEach(function (c) {
      if (ns[c.id] === state[c.id]) return;
      if (c.id === "zi") { from.zi = state.zi; to.zi = ns.zi; } else other = true;
    });
    var modeChanged = ns.topMode !== state.topMode;
    Object.keys(ns).forEach(function (k) { if (k !== "zi") state[k] = ns[k]; });
    if (modeChanged) buildCol("topple");
    applyView();
    if (to.zi === undefined || !animate) { if (to.zi !== undefined) state.zi = to.zi; refreshAll(); update(false); return; }
    if (other) update(false); // the sweeps for the new parameters, before the ice moves
    tween(from.zi, to.zi);
  }
  // The ice surface travels to a new view (a deck's next step) at the Deglaciate pace or faster.
  var tw = null;
  function tween(a, b) {
    if (tw) cancelAnimationFrame(tw);
    var t0 = null, T = Math.min(2500, Math.max(600, 2500 * Math.abs(b - a) / (1.3 * state.Hw)));
    function step(t) {
      if (t0 === null) t0 = t;
      var u = Math.min(1, (t - t0) / T), e = u < 0.5 ? 2 * u * u : 1 - 2 * (1 - u) * (1 - u);
      state.zi = a + (b - a) * e;
      ctlShared.refresh();
      if (u < 1) { update(true); tw = requestAnimationFrame(step); }
      else { state.zi = b; tw = null; refreshAll(); update(false); save(); }
    }
    tw = requestAnimationFrame(step);
  }
  // Copy for a presentation: a live element for the deck editor's clipboard (Presentation
  // README, "Live figures"). The deck sends the view back on every step, so src carries it too
  // only for the first paint.
  function liveElement() {
    var v = {}; Object.keys(state).forEach(function (k) { v[k] = state[k]; });
    v.ui = "figure";
    var q = url.query(v), base = window.location.href.split(/[?#]/)[0];
    return { type: "live", src: base + "?embed=1&" + q, states: [q], x: 0, y: 0, w: 1920, h: 1080 };
  }
  function viewMsg(h) { d3.select("#viewStatus").html(h); }
  d3.select("#copyBtn").on("click", function () {
    var txt = JSON.stringify(liveElement());
    function done() { viewMsg("Copied. In the deck editor, select a slide and paste (Cmd-V); paste another view onto the figure to add it as the next step."); }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = txt; document.body.appendChild(ta); ta.select();
      var ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (ok) { done(); return; }
      console.log(txt);
      viewMsg('<span class="fail">The browser would not copy; the element is in the console.</span>');
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(done, fallback); else fallback();
  });
  window.GS_buttress_live = liveElement;

  // ---- QR code of this view (ui/qr.js) -------------------------------------------------------
  // The link carries only what differs from the defaults (read() fills in the rest), so the
  // code stays coarse enough to scan; not the controls' visibility, which is the viewer's.
  function shareLink() {
    var v = {}; Object.keys(state).forEach(function (k) { v[k] = state[k]; });
    v.ui = "full";
    var q = url.query(v, true), base = window.location.href.split(/[?#]/)[0];
    return base + (q ? "?" + q : "");
  }
  function showQR() { GS.ui.qr.show(shareLink(), { file: "buttressed_wall_qr.svg" }); }
  d3.selectAll("#qrBtn, #mQR").on("click", showQR);
  window.GS_buttress_link = shareLink;

  // ---- phone: pared down (body.mobile; CSS in buttress.html) ---------------------------------
  // A narrow screen, or a short one held sideways, gets the three landslides with their FS,
  // one FS-ice plot for all three, and the ice and water at the foot of the screen.
  // ?mobile=1 / ?mobile=0 force it either way (not kept in the URL).
  var SHORT = { topple: "Topple", rot: "Rotation", planar: "Translation" };
  var MQ = window.matchMedia ? window.matchMedia("(max-width: 700px), (max-height: 500px) and (pointer: coarse)") : null;
  var FORCE = (window.location.search.match(/[?&]mobile=([01])\b/) || [])[1];
  function isMobile() { return !EMBED && (FORCE ? FORCE === "1" : !!(MQ && MQ.matches)); }
  var MOBILE = isMobile();
  function setMobile() {
    MOBILE = isMobile();
    d3.select("body").classed("mobile", MOBILE);
    update(false);
  }
  if (MQ && !FORCE) { if (MQ.addEventListener) MQ.addEventListener("change", setMobile); else if (MQ.addListener) MQ.addListener(setMobile); }
  // the three landslides on one plot: line style tells them apart, names at the right end
  var MW = 360, MH = 190, MM = { l: 26, r: 78, t: 8, b: 22 };
  var DASH = { topple: null, rot: "6 3", planar: "1.5 2.5" };
  function drawMobile(xmax, ticks) {
    var svg = d3.select("#mPlot").attr("viewBox", "0 0 " + MW + " " + MH), rows = cache.zi.rows;
    svg.selectAll("*").remove();
    var x = d3.scaleLinear().domain([0, xmax]).range([MM.l, MW - MM.r]), y = d3.scaleLinear().domain([0, YMAX]).range([MH - MM.b, MM.t]);
    svg.append("path").attr("class", "axis").attr("d", "M" + x(0) + "," + (MH - MM.b + 4) + "H" + x(xmax));
    svg.append("path").attr("class", "axis").attr("d", "M" + (MM.l - 4) + "," + y(0) + "V" + y(YMAX));
    ticks.forEach(function (t) {
      svg.append("text").attr("class", "tick").attr("x", x(t[0])).attr("y", MH - 6).attr("text-anchor", "middle").text(t[1]);
      svg.append("path").attr("class", "axis").attr("d", "M" + x(t[0]) + "," + (MH - MM.b + 4) + "v3");
    });
    [0, 1, 2, 3, 4].forEach(function (v) { svg.append("text").attr("class", "tick").attr("x", MM.l - 7).attr("y", y(v) + 3).attr("text-anchor", "end").text(v); });
    svg.append("path").attr("d", "M" + x(0) + "," + y(1) + "H" + x(xmax)).attr("stroke", "#999").attr("stroke-width", 0.6).attr("stroke-dasharray", "1 2.5");
    svg.append("path").attr("d", "M" + x(state.zi) + "," + y(0) + "V" + y(YMAX)).attr("stroke", ICEL).attr("stroke-width", 0.8);
    if (rows.length < 2) return;
    var labs = [];
    COLS.forEach(function (c) {
      var k = c.mode;
      var ln = d3.line().x(function (d) { return x(d.v); }).y(function (d) { return y(Math.min(d[k], YMAX)); }).defined(function (d) { return d[k] !== null; });
      svg.append("path").attr("d", ln(rows)).attr("stroke", INK).attr("stroke-width", 1.4).attr("stroke-dasharray", DASH[k]).attr("fill", "none");
      var last = rows[rows.length - 1];
      if (last[k] !== null) labs.push({ k: k, y: y(Math.min(last[k], YMAX)), t: SHORT[k].toLowerCase() + " " + (last[k] >= BM.FSMAX ? "> 10" : last[k].toFixed(2)) });
      if (curFS[k] !== null && curFS[k] !== undefined) svg.append("circle").attr("cx", x(state.zi)).attr("cy", y(Math.min(curFS[k], YMAX))).attr("r", 2.6).attr("fill", curFS[k] < 1 ? FAILC : INK);
    });
    // names at the right end, pushed apart where the curves meet
    labs.sort(function (a, b) { return a.y - b.y; });
    for (var i = 1; i < labs.length; i++) labs[i].y = Math.max(labs[i].y, labs[i - 1].y + 11);
    labs.forEach(function (l) { svg.append("text").attr("class", "val").attr("x", x(xmax) + 4).attr("y", l.y + 3).text(l.t); });
    svg.append("text").attr("class", "lab").attr("x", x(state.zi) + 3).attr("y", y(0) - 4).text("ice " + state.zi.toFixed(0) + " m");
  }
  function mSync() {
    d3.select("#mZi").property("value", state.zi); d3.select("#mZiV").text(state.zi.toFixed(0) + " m");
    d3.select("#mFw").property("value", state.fw); d3.select("#mFwV").text((+state.fw).toFixed(2));
  }
  d3.select("#mZi").attr("max", 1950).on("input", function () {
    setPlaying(false); state.zi = +this.value; ctlShared.refresh(); update(true);
  }).on("change", function () { save(); update(false); });
  d3.select("#mFw").on("input", function () {
    setPlaying(false); state.fw = +this.value; ctlShared.refresh(); update(true);
  }).on("change", function () { save(); update(false); });
  d3.select("#mPlay").on("click", function () { setPlaying(!playing); });
  d3.select("#mReset").on("click", reset);
  window.GS_buttress_view = { get: viewString, set: setView }; // the deck's two calls, for testing

  ctlShared = build(d3.select("#controls"), shared);
  ctlEq = build(d3.select("#eqControls"), eqSpecs);
  COLS.forEach(function (c) { buildCol(c.mode); });
  ctlView = GS.ui.buildControls(d3.select("#viewControls"), viewSpecs.slice(0, 1), state, function () { applyView(); save(); });
  window.GS_buttress_state = function () { return { state: state, locks: locks, params: modelParams(state), result: BM.evaluate(modelParams(state)) }; };
  applyView();
  d3.select("body").classed("mobile", MOBILE);
  update(false);
  if (window.DeckEmbed) {
    DeckEmbed.init({ getState: viewString, setState: function (str, o) { setView(str, o && o.animate); } });
    DeckEmbed.ready();
  }
})();
