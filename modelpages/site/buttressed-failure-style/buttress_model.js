/*
 * d2_across/buttress_model.js — limit equilibrium of a rock valley wall buttressed by a
 * glacier, for three rigid failure modes. Pure model, no DOM. Methods: docs/buttress.md.
 *
 * Section (x, z) per unit width along the valley, m and N/m. Valley floor z = 0 for x < 0;
 * the wall face rises from the toe (0, 0) at alpha to the crest (xcr, Hw); the bench z = Hw
 * behind it. Rock: z <= min(Hw, x tan alpha), convex, so clipping by its two half-planes is
 * exact.
 *
 * Loads on a rigid body (CCW polygon): weight rho_r g A at the centroid; buoyancy rho_w g A_sub
 * upward at the centroid of the part below the water table z_w (water permeates freely and
 * is hydrostatic, so pore pressure on the closed boundary integrates to exactly this: no
 * separate base or crack water forces); ice on every edge lying on the ground (face or
 * bench): the effective normal stress p_e = max(0, rho_i g (z_i - z) - rho_w g (z_w - z)+),
 * inward, i.e. the glaciological effective pressure N = P_i - P_w on the wall.
 * z_w = fw (rho_i / rho_w) z_i: fw = P_w / P_i at the foot of the wall.
 *
 * Modes (strength reduction: FS divides tan phi, c and sigma_t alike), each searched for its
 * critical surface:
 *   planar      rigid block on a joint dipping beta, optional vertical tension crack
 *   rotational  rigid circular body in the rock mass, Bishop's simplified method
 *   toppling    columns between joints dipping delta into the slope on a stepped base
 *               (psi_b): Goodman & Bray (1976) block toppling, or flexural (intact base
 *               with tensile strength sigma_t, after Aydan & Kawamoto 1992)
 *
 * Mirrors py/buttress.py loop for loop (validated there: py/test_buttress.py — analytic
 * limits, buoyant = total-stress formulations, exact face loads, slice convergence, single
 * column toppling / sliding / flexure, monotonic response to ice and water).
 * fingerprint() prints the same line as `python3 py/buttress.py`.
 */
(function (root) {
  "use strict";
  var GS = (root.GS = root.GS || {});
  var G = 9.81, DEG = Math.PI / 180, FSMAX = 10;

  var DEFAULTS = {
    Hw: 600, alpha: 45, rho_r: 2700, rho_i: 917, rho_w: 1000,
    zi: 600, fw: 0.8, // ice to the crest: the state the angles were equalized at
    beta: 38.14, cj: 100e3, phij: 35, crack: false,
    cm: 400e3, phim: 35,
    delta: 80, psib: 23.09, tcol: 15, zt: 0, phid: 35, phip: 35, topMode: "flexural", sigt: 1e6,
    nE: 12, nB: 12, nR: 8, nS: 30, nT: 40, nC: 30, nZt: 12,
    // one friction angle for the rock (user, 2026-11-28): phij = phim = phid = phip = 35
    // angles tuned (tune(p, 2.5)) so the three fixed surfaces, all toeing out at the base of
    // the wall, have the same FS = 2.5 with the ice up to the crest
    // failure surface: "fixed" (one presumed landslide, the ice varied around it) or
    // "critical" (each mode re-searched at every ice level)
    surf: "fixed", ze: 0, dcrack: 170, zE: 0, dB: 8.65, rS: 0.10
  };

  function params(o) {
    var p = {}, k;
    for (k in DEFAULTS) p[k] = DEFAULTS[k];
    if (o) for (k in o) if (o[k] !== undefined) p[k] = o[k];
    return p;
  }

  // ---------------------------------------------------------------- geometry
  function crestX(p) { return p.Hw / Math.tan(p.alpha * DEG); }
  function ground(p, x) { return x <= 0 ? 0 : Math.min(p.Hw, x * Math.tan(p.alpha * DEG)); }
  function waterLevel(p) { return Math.min(p.zi, p.fw * p.rho_i / p.rho_w * p.zi); }
  function pEff(p, z, zw) {
    var pi = z < p.zi ? p.rho_i * G * (p.zi - z) : 0;
    var pw = z < zw ? p.rho_w * G * (zw - z) : 0;
    return Math.max(0, pi - pw);
  }

  function areaCentroid(poly) {
    var a = 0, cx = 0, cz = 0, n = poly.length, i;
    for (i = 0; i < n; i++) {
      var P = poly[i], Q = poly[(i + 1) % n];
      var cr = P[0] * Q[1] - Q[0] * P[1];
      a += cr; cx += (P[0] + Q[0]) * cr; cz += (P[1] + Q[1]) * cr;
    }
    a *= 0.5;
    if (Math.abs(a) < 1e-12) return [0, 0, 0];
    return [a, cx / (6 * a), cz / (6 * a)];
  }

  // Sutherland-Hodgman: keep a x + b z <= c
  function clip(poly, a, b, c) {
    var out = [], n = poly.length, i;
    for (i = 0; i < n; i++) {
      var P = poly[i], Q = poly[(i + 1) % n];
      var dp = a * P[0] + b * P[1] - c, dq = a * Q[0] + b * Q[1] - c;
      if (dp <= 0) out.push(P);
      if ((dp < 0 && 0 < dq) || (dq < 0 && 0 < dp)) {
        var t = dp / (dp - dq);
        out.push([P[0] + t * (Q[0] - P[0]), P[1] + t * (Q[1] - P[1])]);
      }
    }
    return out;
  }
  function clipRock(p, poly) {
    var ta = Math.tan(p.alpha * DEG);
    return clip(clip(poly, -ta, 1, 0), 0, 1, p.Hw);
  }
  function onGround(p, x, z, tol) {
    var ta = Math.tan(p.alpha * DEG);
    if (Math.abs(z - p.Hw) < tol && x >= crestX(p) - tol) return true;
    return x >= -tol && z <= p.Hw + tol && Math.abs(z - x * ta) < tol * (1 + ta);
  }

  // point forces [x, z, Fx, Fz] on a CCW rock polygon: weight, buoyancy, ice
  function loads(p, poly, zw) {
    var out = [], ac = areaCentroid(poly), i, k;
    if (ac[0] <= 0) return out;
    out.push([ac[1], ac[2], 0, -p.rho_r * G * ac[0]]);
    var sub = zw > -1e30 ? clip(poly, 0, 1, zw) : [];
    if (sub.length >= 3) {
      var as = areaCentroid(sub);
      if (as[0] > 0) out.push([as[1], as[2], 0, p.rho_w * G * as[0]]);
    }
    if (p.zi <= 0) return out;
    var tol = 1e-6 * p.Hw, n = poly.length;
    for (i = 0; i < n; i++) {
      var x0 = poly[i][0], z0 = poly[i][1], x1 = poly[(i + 1) % n][0], z1 = poly[(i + 1) % n][1];
      var dx = x1 - x0, dz = z1 - z0, ln = Math.sqrt(dx * dx + dz * dz);
      if (ln < tol) continue;
      // exposed only if its ends and its midpoint lie on the ground (a chord from the face to
      // the bench, e.g. a basal plane through the toe, has both ends on it)
      if (!(onGround(p, x0, z0, tol) && onGround(p, x1, z1, tol) && onGround(p, x0 + 0.5 * dx, z0 + 0.5 * dz, tol))) continue;
      if (Math.min(z0, z1) >= p.zi) continue;
      var nx = -dz / ln, nz = dx / ln; // inward normal of a CCW edge
      // p_e is linear between the kinks at z_i and z_w: split there, each piece's resultant
      // at its centre of pressure (exact)
      var ts = [0, 1], zks = [p.zi, zw];
      for (k = 0; k < 2; k++) {
        var zk = zks[k];
        if (Math.abs(dz) > tol && Math.min(z0, z1) < zk && zk < Math.max(z0, z1)) ts.push((zk - z0) / dz);
      }
      ts.sort(function (u, v) { return u - v; });
      for (k = 0; k < ts.length - 1; k++) {
        var ta = ts[k], tb = ts[k + 1];
        var pa = pEff(p, z0 + ta * dz, zw), pb = pEff(p, z0 + tb * dz, zw);
        if (pa + pb <= 0) continue;
        var f = 0.5 * (pa + pb) * ln * (tb - ta);
        var tc = ta + (tb - ta) * (pa + 2 * pb) / (3 * (pa + pb));
        out.push([x0 + tc * dx, z0 + tc * dz, f * nx, f * nz]);
      }
    }
    return out;
  }

  // ---------------------------------------------------------------- planar
  // block daylighting at ze, crack at fraction f from the crest to where the plane meets the
  // bench (f = 1: no crack); null if none
  function planarBlock(p, ze, f) {
    var ta = Math.tan(p.alpha * DEG), tb = Math.tan(p.beta * DEG), Hw = p.Hw, xcr = crestX(p);
    if (tb >= ta || ze >= Hw) return null;
    var xe = ze / ta, xp = xe + (Hw - ze) / tb, xt = xcr + (xp - xcr) * f, zt = ze + (xt - xe) * tb;
    var poly = [[xe, ze], [xt, zt]];
    if (Hw - zt > 1e-9 * Hw) poly.push([xt, Hw]);
    poly.push([xcr, Hw]);
    return poly;
  }
  function planarFS(p, poly, zw, red) {
    red = red || 1;
    var b = p.beta * DEG, L = loads(p, poly, zw), fx = 0, fz = 0, i;
    for (i = 0; i < L.length; i++) { fx += L[i][2]; fz += L[i][3]; }
    var T = -fx * Math.cos(b) - fz * Math.sin(b);
    var N = fx * Math.sin(b) - fz * Math.cos(b);
    var ln = Math.sqrt(Math.pow(poly[1][0] - poly[0][0], 2) + Math.pow(poly[1][1] - poly[0][1], 2));
    var res = (p.cj * ln + Math.max(N, 0) * Math.tan(p.phij * DEG)) / red;
    if (T <= 0) return FSMAX;
    return Math.min(FSMAX, res / T);
  }
  function planarSearch(p, zw) {
    var best = { fs: FSMAX + 1, poly: null }, i, j;
    for (i = 0; i < p.nT; i++) {
      var ze = p.Hw * 0.95 * i / (p.nT - 1);
      var nf = p.crack ? p.nC : 1;
      for (j = 0; j < nf; j++) {
        var f = p.crack ? (j + 1) / p.nC : 1;
        var poly = planarBlock(p, ze, f);
        if (!poly) continue;
        var fs = planarFS(p, poly, zw);
        if (fs < best.fs) best = { fs: fs, poly: poly };
      }
    }
    return best;
  }

  // the presumed block: daylight at ze, crack dcrack behind the crest (no crack, or a crack
  // beyond where the plane meets the bench: the plane runs to the bench)
  function planarFixed(p, zw) {
    var ta = Math.tan(p.alpha * DEG), tb = Math.tan(p.beta * DEG), ze = Math.min(p.ze, 0.95 * p.Hw), poly = null;
    if (tb < ta) {
      var xp = ze / ta + (p.Hw - ze) / tb;
      var f = p.crack ? Math.min(1, p.dcrack / (xp - crestX(p))) : 1;
      poly = planarBlock(p, ze, Math.max(f, 1e-3));
    }
    if (!poly) return { fs: FSMAX + 1, poly: null };
    return { fs: planarFS(p, poly, zw), poly: poly };
  }

  // ---------------------------------------------------------------- rotational (Bishop)
  // circle through E (exit) and B (entry), arc below the chord with sagitta r * chord
  function circleFrom(E, B, r) {
    var dx = B[0] - E[0], dz = B[1] - E[1], L = Math.sqrt(dx * dx + dz * dz), s = r * L;
    var R = (L * L / 4 + s * s) / (2 * s), ux = dx / L, uz = dz / L, nx = -uz, nz = ux;
    var mx = (E[0] + B[0]) / 2, mz = (E[1] + B[1]) / 2;
    return [mx + (R - s) * nx, mz + (R - s) * nz, R];
  }
  // slices [b, sin th, cos th, Wv, Md]: loads fixed, independent of FS
  function bishopSlices(p, xc, zc, R, E, B, zw) {
    var xcr = crestX(p), nS = p.nS, xs = [], k;
    if (E[0] < xcr && xcr < B[0]) {
      var n1 = Math.max(2, Math.round(nS * (xcr - E[0]) / (B[0] - E[0]))), n2 = Math.max(2, nS - n1);
      for (k = 0; k < n1; k++) xs.push(E[0] + (xcr - E[0]) * k / n1);
      for (k = 0; k <= n2; k++) xs.push(xcr + (B[0] - xcr) * k / n2);
    } else {
      for (k = 0; k <= nS; k++) xs.push(E[0] + (B[0] - E[0]) * k / nS);
    }
    var out = [];
    for (k = 0; k < xs.length - 1; k++) {
      var x0 = xs[k], x1 = xs[k + 1];
      var q0 = R * R - (x0 - xc) * (x0 - xc), q1 = R * R - (x1 - xc) * (x1 - xc);
      if (q0 < 0 || q1 < 0) return null;
      var zb0 = zc - Math.sqrt(q0), zb1 = zc - Math.sqrt(q1);
      if (k === 0) zb0 = E[1];
      if (k === xs.length - 2) zb1 = B[1];
      var L = loads(p, [[x0, zb0], [x1, zb1], [x1, ground(p, x1)], [x0, ground(p, x0)]], zw);
      var Wv = 0, Md = 0, i;
      for (i = 0; i < L.length; i++) { Wv -= L[i][3]; Md += L[i][2] * (L[i][1] - zc) - L[i][3] * (L[i][0] - xc); }
      var ln = Math.sqrt((x1 - x0) * (x1 - x0) + (zb1 - zb0) * (zb1 - zb0));
      out.push([x1 - x0, (zb1 - zb0) / ln, (x1 - x0) / ln, Wv, Md]);
    }
    return out;
  }
  // F = R sum[(c b + W' tan phi) / m] / Md (Md: moment of all loads about the centre, in the
  // sliding sense); null where Bishop's m_alpha < 0.2 (circle rejected)
  function bishopFS(p, sl, R, red) {
    red = red || 1;
    if (!sl) return null;
    var Md = 0, i, it;
    for (i = 0; i < sl.length; i++) Md += sl[i][4];
    if (Md <= 0) return FSMAX;
    var c = p.cm / red, tp = Math.tan(p.phim * DEG) / red, F = 1;
    for (it = 0; it < 60; it++) {
      var num = 0;
      for (i = 0; i < sl.length; i++) {
        var m = sl[i][2] + sl[i][1] * tp / F;
        if (m < 0.2) return null;
        num += (c * sl[i][0] + Math.max(sl[i][3], 0) * tp) / m;
      }
      var Fn = R * num / Md;
      if (Math.abs(Fn - F) < 1e-7 * F) { F = Fn; break; }
      F = Fn;
      if (F > 50) return FSMAX;
    }
    return Math.min(FSMAX, F);
  }
  // the presumed circle: exit at zE on the face, entry dB behind the crest, sagitta rS times
  // the chord; fs null if inadmissible (Bishop's m_alpha < 0.2)
  function rotFixed(p, zw) {
    var ta = Math.tan(p.alpha * DEG), zE = Math.min(p.zE, 0.95 * p.Hw);
    var E = [zE / ta, zE], B = [crestX(p) + p.dB, p.Hw], cc = circleFrom(E, B, p.rS);
    var circ = { xc: cc[0], zc: cc[1], R: cc[2], E: E, B: B };
    if (cc[1] < E[1] || cc[1] < B[1]) return { fs: null, circ: circ };
    return { fs: bishopFS(p, bishopSlices(p, cc[0], cc[1], cc[2], E, B, zw), cc[2]), circ: circ };
  }
  function rotSearch(p, zw) {
    var best = { fs: FSMAX + 1, circ: null }, Hw = p.Hw, ta = Math.tan(p.alpha * DEG), xcr = crestX(p), i, j, k;
    for (i = 0; i < p.nE; i++) {
      var ze = Hw * 0.85 * i / (p.nE - 1), E = [ze / ta, ze];
      for (j = 0; j < p.nB; j++) {
        var B = [xcr + Hw * (0.05 + 1.45 * j / (p.nB - 1)), Hw];
        for (k = 0; k < p.nR; k++) {
          var r = 0.05 + 0.40 * k / (p.nR - 1), cc = circleFrom(E, B, r);
          if (cc[1] < E[1] || cc[1] < B[1]) continue;
          var sl = bishopSlices(p, cc[0], cc[1], cc[2], E, B, zw);
          if (!sl) continue;
          var fs = bishopFS(p, sl, cc[2]);
          if (fs !== null && fs < best.fs) best = { fs: fs, circ: { xc: cc[0], zc: cc[1], R: cc[2], E: E, B: B } };
        }
      }
    }
    return best;
  }

  // ---------------------------------------------------------------- toppling
  function toppleFrame(p) {
    var d = p.delta * DEG;
    return [[Math.sin(d), Math.cos(d)], [-Math.cos(d), Math.sin(d)]]; // e1 along the base (into slope, up), e2 column axis
  }
  function sideHeight(p, x0, z0, e2) {
    var ta = Math.tan(p.alpha * DEG);
    var h1 = (p.Hw - z0) / e2[1], h2 = (x0 * ta - z0) / (e2[1] - e2[0] * ta);
    return Math.max(0, Math.min(h1, h2));
  }
  // columns from the toe up: pivot, side heights, load resultants (independent of FS)
  function toppleColumns(p, zw, zt) {
    var fr = toppleFrame(p), e1 = fr[0], e2 = fr[1], t = p.tcol, ta = Math.tan(p.alpha * DEG);
    zt = Math.min(zt === undefined ? p.zt : zt, 0.95 * p.Hw);
    var x0t = zt / ta;
    var gam = p.psib * DEG - (Math.PI / 2 - p.delta * DEG), step = t * Math.tan(gam);
    var cols = [], big = 4 * p.Hw / e2[1], n, i;
    for (n = 0; n < 2000; n++) {
      var s0 = n * t, hb = n * step;
      var px = x0t + s0 * e1[0] + hb * e2[0], pz = zt + s0 * e1[1] + hb * e2[1];
      var qx = px + t * e1[0], qz = pz + t * e1[1];
      if (pz >= p.Hw || (px * ta - pz) < 0) break;
      var poly = clipRock(p, [[px, pz], [qx, qz], [qx + big * e2[0], qz + big * e2[1]], [px + big * e2[0], pz + big * e2[1]]]);
      var a = poly.length >= 3 ? areaCentroid(poly)[0] : 0;
      if (a < 1e-6 * t * t) break;
      var L = loads(p, poly, zw), F1 = 0, F2 = 0, tau = 0;
      for (i = 0; i < L.length; i++) {
        var f = L[i];
        F1 += f[2] * e1[0] + f[3] * e1[1];
        F2 += f[2] * e2[0] + f[3] * e2[1];
        tau += (f[0] - px) * f[3] - (f[1] - pz) * f[2]; // +k = toppling
      }
      cols.push({ px: px, pz: pz, hd: sideHeight(p, px, pz, e2), hu: sideHeight(p, qx, qz, e2), F1: F1, F2: F2, tau: tau, poly: poly });
    }
    // contact heights: M on the upslope side, L on the downslope side (from each pivot)
    for (n = 0; n < cols.length; n++) {
      var c = cols[n];
      c.M = n + 1 < cols.length ? Math.min(c.hu, step + cols[n + 1].hd) : c.hu;
      c.L = n > 0 ? Math.min(c.hd, cols[n - 1].M - step) : c.hd;
      c.L = Math.max(c.L, 1e-3 * t);
    }
    return cols;
  }
  // P_0 at the toe and the mode of each column: "s" stable, "t" toppling, "l" sliding
  function toppleSweep(p, cols, red) {
    red = red || 1;
    var t = p.tcol, td = Math.tan(p.phid * DEG) / red, tpp = Math.tan(p.phip * DEG) / red, st = p.sigt / red;
    var flex = p.topMode === "flexural", P = 0, modes = new Array(cols.length), n;
    for (n = cols.length - 1; n >= 0; n--) {
      var c = cols[n], M = c.M, L = c.L, Pn;
      if (!flex) {
        var Pt = (P * (M - t * td) + c.tau) / L;
        var Ps = tpp * td < 1 ? P - (c.F1 - tpp * c.F2) / (1 - tpp * td) : -1e30;
        Pn = Math.max(Pt, Ps);
        modes[n] = Pn <= 0 ? "s" : (Pt >= Ps ? "t" : "l");
      } else {
        var tauO = c.tau - 0.5 * t * c.F2;
        Pn = (tauO + t / 6 * c.F2 - st * t * t / 6 + P * (M - 2 * t / 3 * td)) / (L + t / 3 * td);
        modes[n] = Pn <= 0 ? "s" : "t";
      }
      P = Math.max(Pn, 0);
    }
    return { P0: P, modes: modes };
  }
  function toppleFS(p, cols) {
    if (!cols.length) return FSMAX;
    function unstable(F) { return toppleSweep(p, cols, F).P0 > 0; }
    var lo = 0.1, hi = FSMAX, it;
    if (unstable(lo)) return lo;
    if (!unstable(hi)) return FSMAX;
    for (it = 0; it < 50; it++) {
      var mid = Math.sqrt(lo * hi);
      if (unstable(mid)) hi = mid; else lo = mid;
    }
    return Math.sqrt(lo * hi);
  }
  function toppleSearch(p, zw) {
    var best = { fs: FSMAX + 1, cols: null, zt: null }, n = p.nZt, i;
    for (i = 0; i < n; i++) {
      var zt = n === 1 ? p.zt : p.Hw * 0.85 * i / (n - 1);
      var cols = toppleColumns(p, zw, zt), fs = toppleFS(p, cols);
      if (fs < best.fs) best = { fs: fs, cols: cols, zt: zt };
    }
    return best;
  }

  // ---------------------------------------------------------------- all modes
  function evaluate(p) {
    var zw = waterLevel(p), P, R, T;
    if (p.surf === "fixed") {
      P = planarFixed(p, zw); R = rotFixed(p, zw);
      var cols = toppleColumns(p, zw, p.zt);
      T = { fs: toppleFS(p, cols), cols: cols, zt: Math.min(p.zt, 0.95 * p.Hw) };
    } else {
      P = planarSearch(p, zw); R = rotSearch(p, zw); T = toppleSearch(p, zw);
    }
    P.fs = Math.min(P.fs, FSMAX); if (R.fs !== null) R.fs = Math.min(R.fs, FSMAX); T.fs = Math.min(T.fs, FSMAX);
    if (T.cols) T.modes = toppleSweep(p, T.cols).modes;
    return { zw: zw, planar: P, rot: R, topple: T };
  }

  // FS of the three modes along one parameter (key) at the given values
  function curve(p, key, values) {
    return values.map(function (v) {
      var q = params(p); q[key] = v;
      var r = evaluate(q);
      return { v: v, planar: r.planar.fs, rot: r.rot.fs, topple: r.topple.fs };
    });
  }

  // ---------------------------------------------------------------- tuning the failure angles
  // angle of the fixed circle's chord, from the exit to the entry (deg)
  function chordAngle(p) {
    var ta = Math.tan(p.alpha * DEG), zE = Math.min(p.zE, 0.95 * p.Hw);
    return Math.atan2(p.Hw - zE, crestX(p) + p.dB - zE / ta) / DEG;
  }
  // one mode's fixed surface with its angle set to a (deg): planar beta, rotational chord
  // angle (through the entry distance dB), toppling base angle psi_b
  function setAngle(p, mode, a) {
    var q = params(p);
    if (mode === "planar") q.beta = a;
    else if (mode === "rot") {
      var ta = Math.tan(p.alpha * DEG), zE = Math.min(p.zE, 0.95 * p.Hw);
      q.dB = zE / ta + (p.Hw - zE) / Math.tan(a * DEG) - crestX(p);
    } else q.psib = a;
    return q;
  }
  function angleOf(p, mode) { return mode === "planar" ? p.beta : (mode === "rot" ? chordAngle(p) : p.psib); }
  function angleRange(p, mode) {
    if (mode === "planar") return [5, p.alpha - 0.5];
    if (mode === "rot") {
      var zE = Math.min(p.zE, 0.95 * p.Hw);
      return [5, Math.atan2(p.Hw - zE, crestX(p) + 1 - zE / Math.tan(p.alpha * DEG)) / DEG];
    }
    return [90 - p.delta + 0.5, 80];
  }
  // FS of one mode's fixed surface (null: no admissible surface)
  function fsMode(p, mode) {
    var zw = waterLevel(p);
    if (mode === "planar") { var f = planarFixed(p, zw).fs; return f > FSMAX ? null : f; }
    if (mode === "rot") return rotFixed(p, zw).fs;
    return toppleFS(p, toppleColumns(p, zw, p.zt));
  }
  // for each mode, the angle at which the fixed surface has FS = target with the ice up to
  // the crest (at the current water fraction). FS is not monotonic in the angle, so scan for
  // every crossing, take the one nearest the current angle, bisect.
  // Returns {mode: {angle (null if none), fs}}.
  function tune(p, target, n) {
    n = n || 60;
    var out = {}, pf = params(p);
    pf.zi = p.Hw;
    ["planar", "rot", "topple"].forEach(function (mode) {
      var rg = angleRange(pf, mode), lo = rg[0], hi = rg[1], a0 = angleOf(pf, mode), grid = [], g = [], k, it;
      for (k = 0; k <= n; k++) {
        var a = lo + (hi - lo) * k / n, f = fsMode(setAngle(pf, mode, a), mode);
        grid.push(a); g.push(f === null || f >= FSMAX ? null : f - target);
      }
      var best = null;
      for (k = 0; k < n; k++) {
        if (g[k] === null || g[k + 1] === null || (g[k] > 0) === (g[k + 1] > 0)) continue;
        var aa = grid[k], cc = grid[k + 1], ga = g[k];
        for (it = 0; it < 50; it++) {
          var mm = 0.5 * (aa + cc), gm = fsMode(setAngle(pf, mode, mm), mode);
          if (gm === null) break;
          gm -= target;
          if ((gm > 0) === (ga > 0)) { aa = mm; ga = gm; } else cc = mm;
        }
        var root = 0.5 * (aa + cc);
        if (best === null || Math.abs(root - a0) < Math.abs(best - a0)) best = root;
      }
      out[mode] = { angle: best, fs: best === null ? null : fsMode(setAngle(pf, mode, best), mode) };
    });
    return out;
  }

  // ---------------------------------------------------------------- equalizing the three modes
  var MODES = ["planar", "rot", "topple"];
  // parameters with the unlocked variables set; the rotational surface is held by its chord
  // angle ("chord"), so dB follows from it after every other variable is set
  function applyVars(p, keys, x, chord) {
    var q = params(p), i;
    for (i = 0; i < keys.length; i++) {
      if (keys[i] === "chord") chord = x[i];
      else if (keys[i] === "phi") q.phij = q.phim = q.phid = q.phip = x[i]; // the one friction angle of the rock
      else q[keys[i]] = x[i];
    }
    return setAngle(q, "rot", chord);
  }
  // FS of the three fixed surfaces at the matching ice level: the crest, or the current ice
  function matchFS(q, match) {
    var r = params(q);
    if (match === "crest") r.zi = r.Hw;
    return MODES.map(function (m) { var f = fsMode(r, m); return f === null ? FSMAX : Math.min(f, FSMAX); });
  }
  function solveLin(A, b) {
    var n = b.length, M = [], i, j, c;
    for (i = 0; i < n; i++) M.push(A[i].slice().concat([b[i]]));
    for (c = 0; c < n; c++) {
      var piv = c;
      for (i = c + 1; i < n; i++) if (Math.abs(M[i][c]) > Math.abs(M[piv][c])) piv = i;
      var tmp = M[c]; M[c] = M[piv]; M[piv] = tmp;
      if (Math.abs(M[c][c]) < 1e-300) return b.map(function () { return 0; });
      for (i = c + 1; i < n; i++) {
        var f = M[i][c] / M[c][c];
        for (j = c; j <= n; j++) M[i][j] -= f * M[c][j];
      }
    }
    var x = new Array(n);
    for (i = n - 1; i >= 0; i--) {
      var sum = 0;
      for (j = i + 1; j < n; j++) sum += M[i][j] * x[j];
      x[i] = (M[i][n] - sum) / M[i][i];
    }
    return x;
  }
  // vary the unlocked variables vars = [[key, lo, hi]] so the three modes have equal FS at
  // the matching ice level (= target if given, else equal to each other). Levenberg-Marquardt
  // on variables scaled to [0, 1] by their bounds and clamped there, with a weak pull back to
  // the start (weight decaying to zero): the smallest change when more variables are free than
  // conditions. Local: it does not cross a minimum of FS in an angle.
  function equalize(p, vars, target, match, tol, itmax) {
    match = match || "crest"; tol = tol || 1e-4; itmax = itmax || 80;
    if (target === undefined) target = null;
    var keys = vars.map(function (v) { return v[0]; }), lo = vars.map(function (v) { return v[1]; }), hi = vars.map(function (v) { return v[2]; });
    var n = keys.length, chord0 = chordAngle(p), i, j, a, c;
    var u0 = keys.map(function (k, i) { var x = k === "chord" ? chord0 : (k === "phi" ? p.phij : p[k]); return Math.min(1, Math.max(0, (x - lo[i]) / (hi[i] - lo[i]))); });
    function xOf(u) { return u.map(function (ui, i) { return lo[i] + ui * (hi[i] - lo[i]); }); }
    function fsu(u) { return matchFS(applyVars(p, keys, xOf(u), chord0), match); }
    function errOf(f) {
      if (target !== null) return Math.max(Math.abs(f[0] - target), Math.abs(f[1] - target), Math.abs(f[2] - target));
      return Math.max(f[0], f[1], f[2]) - Math.min(f[0], f[1], f[2]);
    }
    function resid(u, lam) {
      var f = fsu(u), r;
      if (target !== null) r = f.map(function (x) { return x - target; });
      else { var m = (f[0] + f[1] + f[2]) / 3; r = f.map(function (x) { return x - m; }); }
      for (var k = 0; k < n; k++) r.push(Math.sqrt(lam) * (u[k] - u0[k]));
      return { r: r, f: f };
    }
    var u = u0.slice(), mu = 1e-2, it = 0, f = fsu(u);
    for (it = 0; it < itmax; it++) {
      if (n === 0 || errOf(f) < tol) break;
      var lam = Math.max(1e-12, 1e-3 * Math.pow(0.5, it));
      var R = resid(u, lam), r = R.r; f = R.f;
      var cost = 0; r.forEach(function (x) { cost += x * x; });
      var J = [];
      for (j = 0; j < n; j++) {
        var h = u[j] + 1e-5 <= 1 ? 1e-5 : -1e-5, v = u.slice();
        v[j] += h;
        var rj = resid(v, lam).r;
        J.push(rj.map(function (x, k) { return (x - r[k]) / h; }));
      }
      var A = [], g = [];
      for (a = 0; a < n; a++) {
        var row = [];
        for (c = 0; c < n; c++) {
          var sm = 0;
          for (i = 0; i < r.length; i++) sm += J[a][i] * J[c][i];
          row.push(sm + (a === c ? mu : 0));
        }
        A.push(row);
        var sg = 0;
        for (i = 0; i < r.length; i++) sg -= J[a][i] * r[i];
        g.push(sg);
      }
      var du = solveLin(A, g), un = u.map(function (ui, i) { return Math.min(1, Math.max(0, ui + du[i])); });
      var Rn = resid(un, lam), cn = 0;
      Rn.r.forEach(function (x) { cn += x * x; });
      if (cn < cost) { u = un; f = Rn.f; mu = Math.max(mu / 3, 1e-12); }
      else { mu *= 4; if (mu > 1e10) break; }
    }
    var x = xOf(u), q = applyVars(p, keys, x, chord0);
    f = matchFS(q, match);
    return { params: q, x: x, fs: f, err: errOf(f), iters: it };
  }

  // Same line as `python3 py/buttress.py` prints: the critical (searched) surfaces, then the
  // fixed default landslide.
  function fingerprint(o) {
    var out = [];
    ["critical", "fixed"].forEach(function (surf) {
      [[0, 0], [300, 0], [300, 0.8], [650, 0.5]].forEach(function (c) {
        var q = params(o); q.zi = c[0]; q.fw = c[1]; q.surf = surf;
        var r = evaluate(q);
        out.push(r.planar.fs.toFixed(6) + " " + (r.rot.fs === null ? "none" : r.rot.fs.toFixed(6)) + " " + r.topple.fs.toFixed(6));
      });
    });
    var t = tune(params(o), 2.5);
    out.push(["planar", "rot", "topple"].map(function (k) { return t[k].angle.toFixed(6); }).join(" "));
    var e = equalize(params(o), [["cj", 0, 2e6], ["cm", 0, 3e6], ["sigt", 0, 2e7]], 3.0);
    out.push(e.x.map(function (v) { return v.toFixed(4); }).join(" ") + " " + e.err.toFixed(6));
    return out.join(" | ");
  }

  GS.buttress = {
    DEFAULTS: DEFAULTS, G: G, FSMAX: FSMAX, params: params, crestX: crestX, ground: ground,
    waterLevel: waterLevel, pEff: pEff, loads: loads, areaCentroid: areaCentroid,
    planarBlock: planarBlock, planarFixed: planarFixed, rotFixed: rotFixed, chordAngle: chordAngle, setAngle: setAngle, fsMode: fsMode, tune: tune, MODES: MODES, matchFS: matchFS, equalize: equalize, planarFS: planarFS, planarSearch: planarSearch,
    circleFrom: circleFrom, bishopSlices: bishopSlices, bishopFS: bishopFS, rotSearch: rotSearch,
    toppleFrame: toppleFrame, toppleColumns: toppleColumns, toppleSweep: toppleSweep, toppleFS: toppleFS,
    toppleSearch: toppleSearch, evaluate: evaluate, curve: curve, fingerprint: fingerprint, angleRange: angleRange
  };
  if (typeof module !== "undefined" && module.exports) module.exports = GS.buttress;
})(typeof window !== "undefined" ? window : this);
