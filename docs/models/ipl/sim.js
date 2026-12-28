/*
 * IPL ball-by-ball Monte Carlo engine (browser + node, no DOM).
 *
 *   const P = IPLSim.prepare(simParamsJson);
 *   const out = IPLSim.simMatch(P, teamA, teamB, {venue: "wankhede stadium", n: 10000, seed: 1});
 *
 * team = {name, order: [11 player ids], plan: [{id, pp, mid, death}, ...]}   (or schedule: [20 bowler ids])
 *        coming: [[usual place, share of the innings gone when he usually comes in, how far his places lie apart], ...] down the order (optional: the
 *        men's own otherwise), by which the next man is chosen at a wicket where the parameters say how (sim_params.next); without them the order is kept to
 *        attack: [{id, usual: [pp, mid, death]}, ...], who bowls most first: the overs the men usually bowl, which a captain goes by
 *        where the parameters have his weights (sim_params.captain); without it he goes by the plan. A schedule is kept to as it stands.
 * opts = {venue, n, seed, batFirst: "A" | "B" | null (null = half the sims each way), env, home: "A" | "B" | null,
 *         conditions: {pitch: "flat"|"normal"|"slow_low"|"seaming", dew: "none"|"normal"|"heavy"} (optional)}
 *
 * Mirrors models/ipl/sim.py. Per-ball probabilities are a softmax over 11 outcome classes whose logits are the
 * sum of the exported tables: context base[innings][over][wickets] + balls-faced(settling) + chase pressure +
 * bowler subtype (overall, by phase, vs left-handers) + season environment + venue + batter (overall/phase/vs spin/early) + bowler
 * (overall/phase/vs LHB).
 * Optional tables, flat lists of 11 a row, with the meaning they have in ../cricket/sim.js: since (since_edges, since_end), pair and farm
 * (by a batter's `ro`, his role from 0, the opener, to 6, the eleven), had, mark (mark_edges), fresh, spin_ov (spin by two overs),
 * free_hit, last_ball, ha {bat_home, bowl_home} for a side at home, extras.lost (wickets off wides and no-balls) and extras.strike (who
 * faces after a wicket), and swings {match, side, inn, short, bat, bowl, spell, bat_doubt, bowl_doubt} with short_overs and spell_gap in
 * place of match_shock. Left out, the output is what it was for the same seed.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.IPLSim = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  var NC = 11;
  var WIDE = 0, NOBALL = 1, BYES = 2, WICKET = 3, RUNOUT = 4, R0 = 5;
  var BAT_RUNS = [0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6];
  var PHASE_OF = [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2];
  var TOP_THRESH = [10, 20, 30, 40, 50, 75, 100];

  // ---------------------------------------------------------------- RNG (sfc32)
  function makeRng(seed) {
    var a = 0x9e3779b9, b = 0x243f6a88, c = 0xb7e15162, d = (seed >>> 0) ^ 0xdeadbeef;
    function next() {
      a >>>= 0; b >>>= 0; c >>>= 0; d >>>= 0;
      var t = (a + b) | 0;
      a = b ^ (b >>> 9);
      b = (c + (c << 3)) | 0;
      c = (c << 21) | (c >>> 11);
      d = (d + 1) | 0;
      t = (t + d) | 0;
      c = (c + t) | 0;
      return (t >>> 0) / 4294967296;
    }
    for (var i = 0; i < 15; i++) next();
    return next;
  }

  // ---------------------------------------------------------------- params
  function prepare(raw) {
    var P = { raw: raw };
    P.base = Float64Array.from(raw.base);       // [2][20][8][11]
    P.bf = Float64Array.from(raw.bf);           // [3][9][11]
    P.chase = Float64Array.from(raw.chase);     // [3][8][11]
    P.chaseW = raw.chase_w ? Float64Array.from(raw.chase_w) : null;  // [3][8][3 wickets-in-hand bands][11]
    P.chaseHi = raw.chase_hi ? Float64Array.from(raw.chase_hi) : null;  // [3][2: rrr 20-24, 24+][11]
    P.bfEdges = raw.bf_edges;                   // lower edges of the 9 buckets
    P.rrrEdges = raw.rrr_edges;                 // 7 interior edges -> 8 buckets
    P.earlyBf = raw.early_bf;
    P.ex = {};
    ["wide_runs", "nb_bat", "bye_runs", "runout_runs"].forEach(function (k) {
      var d = raw.extras[k], s = 0, cp = [];
      d.p.forEach(function (x) { s += x; });
      var acc = 0;
      d.p.forEach(function (x) { acc += x / s; cp.push(acc); });
      P.ex[k] = { v: d.v, cp: cp };
    });
    P.qRoStriker = raw.extras.runout_striker;
    var ms = raw.match_shock || { sd: 0, dir: new Array(NC).fill(0) };
    P.shockSd = ms.sd; P.shockDir = ms.dir; P.shockInnSd = ms.innings_sd || 0;
    P.nWk = raw.base_shape ? raw.base_shape[2] : 8;      // wicket states of `base`: the last one holds for all beyond it
    ["since", "pair", "farm", "had", "mark", "fresh", "spin_ov"].forEach(function (k) { P[k] = raw[k] ? Float64Array.from(raw[k]) : null; });
    P.lost = raw.extras.lost ? [raw.extras.lost.wide, raw.extras.lost.noball] : null;    // [stumped, run out] off a wide, off a no-ball
    P.strike = raw.extras.strike || null;
    P.captain = captainOf(raw.captain); P.next = nextOf(raw.next);
    P.sw = null;
    if (raw.swings) {
      P.sw = {};
      Object.keys(raw.swings).forEach(function (k) {
        if (SWINGS.indexOf(k) < 0) throw new Error("unknown swing in sim_params: " + k);
        P.sw[k] = { n: raw.swings[k].length, v: Float64Array.from([].concat.apply([], raw.swings[k])) };
      });
      if (P.sw.short && !(raw.short_overs > 0) || P.sw.spell && !(raw.spell_gap > 0)) throw new Error("sim_params: short needs short_overs, and spell needs spell_gap");
    }
    return P;
  }
  var SWINGS = ["match", "side", "inn", "short", "bat", "bowl", "spell", "bat_doubt", "bowl_doubt"];
  /** out[at .. at + 10] <- one draw of a swing (or, with more = true, += ) */
  function swing(rng, s, out, at, more) {
    var c, k;
    if (!more) for (c = 0; c < NC; c++) out[at + c] = 0;
    for (k = 0; k < s.n; k++) { var g = gauss(rng); for (c = 0; c < NC; c++) out[at + c] += g * s.v[k * NC + c]; }
  }
  /** n draws of a swing side by side; nothing for one that is not given */
  function swings(rng, s, n) {
    if (!s) return null;
    var out = new Float64Array(n * NC);
    for (var i = 0; i < n; i++) swing(rng, s, out, i * NC);
    return out;
  }

  function draw(d, u) {
    for (var i = 0; i < d.cp.length; i++) if (u < d.cp[i]) return d.v[i];
    return d.v[d.v.length - 1];
  }

  function batterOf(P, id) {
    return P.raw.batters[id] || P.raw.batter_priors.middle;
  }
  function bowlerOf(P, id) {
    return P.raw.bowlers[id] || P.raw.bowler_priors.pace_reg;
  }

  function bucketIdx(edges, x) { // number of edges <= x, minus 1 (edges include the lowest)
    var k = 0;
    for (var i = 0; i < edges.length; i++) if (x >= edges[i]) k = i;
    return k;
  }
  function rrrIdx(edges, x) { // interior edges -> bucket 0..edges.length
    var k = 0;
    for (var i = 0; i < edges.length; i++) if (x >= edges[i]) k = i + 1;
    return k;
  }

  // ---------------------------------------------------------------- bowling schedule (captain heuristic)
  function bowlingSchedule(plan, nOvers) {
    nOvers = nOvers || 20;
    var nb = plan.length, i, j, k;
    var q = plan.map(function (p) { return [p.pp || 0, p.mid || 0, p.death || 0]; });
    var cap = q.map(function (x) { return Math.min(4, Math.round(x[0] + x[1] + x[2])); });
    var sum = function (a) { return a.reduce(function (s, x) { return s + x; }, 0); };
    if (sum(cap) < nOvers) {
      var order = q.map(function (x, i) { return [-(x[0] + x[1] + x[2]), i]; })
        .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; }).map(function (x) { return x[1]; });
      var it = 0;
      while (sum(cap) < nOvers && it < 200) { j = order[it % nb]; if (cap[j] < 4) cap[j]++; it++; }
    }
    var used = new Array(nb).fill(0), phUsed = q.map(function () { return [0, 0, 0]; });
    var sched = [], last = -1;
    for (var o = 0; o < nOvers; o++) {
      var ph = nOvers === 20 ? PHASE_OF[o] : 2, R = nOvers - o, best = -1, bestS = -1e9;
      for (j = 0; j < nb; j++) {
        if (j === last || used[j] >= cap[j]) continue;
        var rem = cap.map(function (c, i) { return c - used[i]; });
        rem[j] -= 1;
        var R2 = R - 1, ok = sum(rem) >= R2;
        for (k = 0; k < nb && ok; k++) {
          var lim = k === j ? Math.floor(R2 / 2) : Math.floor((R2 + 1) / 2);
          if (rem[k] > lim) ok = false;
        }
        if (!ok) continue;
        var s = (q[j][ph] - phUsed[j][ph]) * 10 + (cap[j] - used[j]) * 0.1 - j * 1e-4;
        if (s > bestS) { best = j; bestS = s; }
      }
      if (best < 0) {
        var bu = 1e9;
        for (j = 0; j < nb; j++) if (j !== last && used[j] < bu) { bu = used[j]; best = j; }
        if (best < 0) best = 0;
      }
      sched.push(plan[best].id);
      used[best]++; phUsed[best][ph]++; last = best;
    }
    return sched;
  }

  // ---------------------------------------------------------------- who comes in next (sim_params.next, models/ipl/nextin.py)
  var NEXT = ["nth1", "nth2", "nth3", "nth4", "nth5", "nth_more", "gap1", "gap2", "gap3", "gap_o", "gap_wk", "hit", "hit_o", "hit_wk", "hold", "hold_o", "hold_wk", "hold2",
              "opp", "opp_early", "soon", "late", "late2", "came", "came_o", "came_wk", "up_first", "up_five", "up_due", "up_loose"];
  function nextOf(raw) {
    if (!raw) return null;
    var w = {};
    Object.keys(raw.weights).forEach(function (n) { if (NEXT.indexOf(n) < 0) throw new Error("unknown term in sim_params.next: " + n); });
    NEXT.forEach(function (n) { w[n] = raw.weights[n] || 0; });
    return { w: w, of: raw.of, usual: raw.usual };
  }
  /** What the choice goes by for the men of an order (`down` in models/intl/nextin.py). How a man bats is his own. A usual place, the time that goes with
      it and how loose it is belong to the place in the order, so a man who is moved takes those of his new place. bt: the men's ratings, whose `next` is
      [hitting, holding, usual place, usual time, how far his places lie apart]; what is not known of a man is what an average side's man there has. */
  function comers(P, bt, coming) {
    if (coming && coming.length !== bt.length) throw new Error("coming: " + coming.length + " places for " + bt.length + " men");
    var u = P.next.usual, own = bt.map(function (b, i) { return b.next || [u[i][3], u[i][4], u[i][0], u[i][1], u[i][2]]; });
    var spot = coming ? coming.map(function (x, i) { return x.map(function (v, k) { return v === null ? u[i][k] : v; }); })
      : own.map(function (q) { return q.slice(2); }).sort(function (a, b) { return a[0] - b[0]; });
    var col = function (x, k) { return x.map(function (q) { return q[k]; }); };
    return { place: col(spot, 0), came: col(spot, 1), loose: col(spot, 2), hit: col(own, 0), hold: col(own, 1), left: bt.map(function (b) { return b.hand === "L"; }), s: new Float64Array(bt.length) };
  }
  /** The score of man k. nth: men yet to bat who are due before him; due: the first of them; o: share of the innings gone; wk: wickets down;
      opp: his hand is not that of the man still in. Mirrors `terms` in models/intl/nextin.py. */
  function nextScore(w, D, k, nth, due, o, wk, opp) {
    var gap = D.place[k] - D.place[due], near = Math.min(gap, 3), came = D.came[k], h = D.hit[k], d = D.hold[k], late = Math.max(o - came, 0);
    return (nth === 0 ? 0 : (nth === 1 ? w.nth1 : (nth === 2 ? w.nth2 : (nth === 3 ? w.nth3 : (nth === 4 ? w.nth4 : w.nth5))))) + w.nth_more * Math.max(nth - 5, 0)
      + w.gap1 * Math.min(gap, 1) + w.gap2 * Math.min(Math.max(gap - 1, 0), 2) + w.gap3 * Math.min(Math.max(gap - 3, 0), 5) + near * (w.gap_o * o + w.gap_wk * wk)
      + h * (w.hit + w.hit_o * o + w.hit_wk * wk) + d * (w.hold + w.hold_o * o + w.hold_wk * wk + w.hold2 * d) + (opp ? w.opp + (o < 0.6 ? w.opp_early : 0) : 0)
      + w.soon * Math.max(came - o, 0) + late * (w.late + w.late2 * late) + came * (w.came + w.came_o * o + w.came_wk * wk)
      + (nth ? (wk === 1 ? w.up_first : 0) + (wk >= 5 ? w.up_five : 0) + w.up_due * D.loose[due] + w.up_loose * D.loose[k] : 0);      // ahead of the man who is due
  }
  /** Who comes in when wicket wk falls with `legal` balls of the innings gone; `mate` is still in, been[k] marks who has batted. */
  function nextMan(P, rng, D, been, legal, wk, mate) {
    var n = D.s.length, nth = 0, due = 0, top = -Infinity, all = 0, only = -1, o = Math.min(legal / P.next.of, 1), k, u;
    for (k = 0; k < n; k++) {
      if (been[k]) continue;
      if (!nth) due = k;
      D.s[k] = nextScore(P.next.w, D, k, nth, due, o, wk, D.left[k] !== D.left[mate]);
      if (D.s[k] > top) top = D.s[k];
      nth++; only = k;
    }
    if (nth < 2) return only;
    for (k = 0; k < n; k++) if (!been[k]) all += D.s[k] = Math.exp(D.s[k] - top);
    u = rng() * all;
    for (k = 0; k < n; k++) if (!been[k]) { u -= D.s[k]; if (u < 0) return k; }
    return only;
  }

  // ---------------------------------------------------------------- the captain's choice of bowler (sim_params.captain, models/ipl/captain.py)
  var CAP = 4, MOST = 8, WHOLE = [6, 9, 5], TURN = { OB: 1, SLW: 1, LB: 2, SLA: 2 };      // turns in to a right-hander, or away from him
  var SAVED = [0, 0, 0, 3, 3, 3, 6, 6, 6, 9, 9, 9, 12, 12, 14, 14, 16, 16, 18, 18];        // the stage an over belongs to, from the fourth on
  var STEPS = [3, 6, 8, 10, 12, 14, 16, 17, 18, 19], FEW = [6, 10, 14, 17], MAIN = 3, RESTS = [4, 6, 9, 13];      // as in captain.py: steps in the overs bowled, by stage
  var CAPTAIN = ["share0", "share1", "share2", "cont0", "cont1", "cont2", "back0", "back1", "back2", "left", "spell2", "spell3", "opens", "opens_spin",
    "opens_usual", "first_change", "saved3", "two3", "two6", "two9", "two16", "two18", "saved6", "saved9", "saved12", "saved14", "saved16", "saved18", "must_death",
    "must_want", "pace_saved8", "pace_saved12", "spin_from0", "spin_from2", "spin_from4", "spin_from6", "spin_from8", "spin_from10", "spin_from12", "spin_from14", "spin_from16",
    "spin_from18", "off", "off_left1", "off_left2", "leg_left1", "leg_left2", "new_late", "share_new", "share_new_late", "usual_new", "usual_new_late",
    "usual_cont", "usual_cont_late", "usual_back", "usual_back_late", "wickets_cont", "wickets_back", "dear_cont", "dear_back", "hit_cont", "hit_back",
    "struck", "fell_cont", "fell_new"];
  STEPS.forEach(function (a) {
    CAPTAIN.push("late0_" + a);
    for (var k = 1; k < CAP && k <= (a + 1) / 2; k++) CAPTAIN.push("used" + k + "_" + a, "late" + k + "_" + a);
  });
  FEW.forEach(function (a) { for (var k = 0; k < CAP - 1; k++) CAPTAIN.push("few" + k + "_" + a); });
  RESTS.forEach(function (k) { CAPTAIN.push("rest" + k); });
  /** What the steps named so add up to, by the over and the overs he has bowled: [o * CAP + used]. */
  function stepsOf(g, name, starts) {
    var v = [];
    for (var o = 0; o < 20; o++) {
      var a = starts.filter(function (x) { return x <= o; }).pop(), s = 0;
      for (var k = 0; k < CAP; k++) { s += a === undefined ? 0 : g[name + k + "_" + a] || 0; v.push(s); }
    }
    return v;
  }
  /** The weights by name, nothing for one that is not given; refuses a name it does not know. */
  function captainOf(raw) {
    if (!raw) return null;
    var g = {};
    CAPTAIN.forEach(function (n) { g[n] = +raw[n] || 0; });
    Object.keys(raw).forEach(function (n) { if (CAPTAIN.indexOf(n) < 0) throw new Error("unknown term in sim_params.captain: " + n); });
    g.share = [g.share0, g.share1, g.share2]; g.cont = [g.cont0, g.cont1, g.cont2]; g.back = [g.back0, g.back1, g.back2];
    g.turn = [[0, 0, 0], [g.off, g.off + g.off_left1, g.off + g.off_left2], [0, g.leg_left1, g.leg_left2]];   // by his turn and the left-handers at the crease
    g.used_at = stepsOf(g, "used", STEPS); g.late_at = stepsOf(g, "late", STEPS); g.few_at = stepsOf(g, "few", FEW);
    g.rest_at = SAVED.map(function (a, gap) { return RESTS.reduce(function (s, k) { return s + (gap >= k ? g["rest" + k] : 0); }, 0); });      // by the overs since his last
    g.saved_at = SAVED.map(function (a) { return a ? g["saved" + a] / 2 : 0; });                  // these four by the over
    g.two_at = SAVED.map(function (a) { return g["two" + a] || 0; });
    g.spin_at = SAVED.map(function (a, o) { return g["spin_from" + (o - o % 2)]; });
    g.pace_at = SAVED.map(function (a, o) { return o < 8 || o >= 16 ? 0 : (o < 12 ? g.pace_saved8 : g.pace_saved12) / 2; });
    return g;
  }
  /** A side's bowlers as its captain sees them. men: [{id, usual}] or the entries of a plan. */
  function attackOf(P, men) {
    men = men.map(function (x) { return { id: x.id, q: x.usual || [x.pp || 0, x.mid || 0, x.death || 0] }; })
      .filter(function (x) { return x.q[0] + x.q[1] + x.q[2] > 0; }).slice(0, MOST);
    var all = [0, 1, 2].map(function (p) { return Math.max(men.reduce(function (s, x) { return s + x.q[p]; }, 0), 1e-9); });
    var share = all.map(function (t, p) { return men.map(function (x) { return x.q[p] / t; }); });
    var bw = men.map(function (x) { return bowlerOf(P, x.id); });
    return { ids: men.map(function (x) { return x.id; }), share: share, spin: bw.map(function (b) { return b.spin ? 1 : 0; }), turn: bw.map(function (b) { return TURN[b.sub] || 0; }),
             tot: men.map(function (x, j) { return share[0][j] * WHOLE[0] + share[1][j] * WHOLE[1] + share[2][j] * WHOLE[2]; }) };
  }
  /** A candidate's score. f: {sh, sh0, sh2: his shares of the usual overs in this phase, the first and the last; tot: his usual overs a match; used, gap,
      L: overs bowled, overs since his last (99: none yet), length of the spell that was in; wk, conc: his figures; lw, lc: those of his last over;
      spin; turn: 1 in to a right-hander, 2 away from him, 0 pace; and the same for all: o: the over (from 0), rr: runs an over so far, fell: wickets in
      the over before this one, lefts: left-handers at the crease}. Mirrors `terms` in models/ipl/captain.py. */
  function captainScore(g, f) {
    var o = f.o, isNew = f.used === 0, cont = f.gap === 2, back = !isNew && !cont, spin = f.spin > 0, ph = PHASE_OF[o], late = (o - 4) / 16;
    var lsh = Math.log(f.sh + 0.01), usual = Math.log(Math.min(Math.max(f.tot, 0.1), 4)), dear = Math.min(Math.max(f.conc - f.used * f.rr, -15), 25) / 10;
    var at = o * CAP + f.used, s = g.share[ph] * lsh + g.turn[f.turn][f.lefts] + g.left * (Math.min(f.tot, 4) - f.used) / (20 - o) * 4 +
      g.used_at[at] + g.few_at[at] * Math.max(MAIN - f.tot, 0) / 2 + (isNew ? 0 : g.rest_at[Math.min(f.gap, 19)]);
    if (o <= 1) s += (g.opens + (spin ? g.opens_spin : 0)) * Math.log(f.sh0 + 0.01) + g.opens_usual * usual;
    s += f.sh2 * (g.late_at[at] + g.saved_at[o] * f.used + (f.used === 2 ? g.two_at[o] : 0)) + (spin ? g.spin_at[o] : g.pace_at[o] * f.used);
    if (o >= 12 && o % 2 === 1 && CAP - f.used > (19 - o) / 2) s += g.must_death * f.sh2 + g.must_want * Math.min(Math.max(Math.min(f.tot, 4) - f.used, -1), 3);
    if (isNew) return s + (o < 6 ? g.first_change * o / 6 : 0) + g.new_late * late + (g.share_new + g.share_new_late * late) * lsh + (g.usual_new + g.usual_new_late * late) * usual +
      (f.fell ? g.fell_new : 0);
    if (cont) return s + g.cont[ph] + (f.L >= 2 ? g.spell2 : 0) + (f.L >= 3 ? g.spell3 : 0) + (g.usual_cont + g.usual_cont_late * late) * usual + g.wickets_cont * Math.min(f.wk, 3) + g.dear_cont * dear +
      g.hit_cont * Math.min(f.lc, 25) / 10 + g.struck * Math.min(f.lw, 2) + (f.fell ? g.fell_cont : 0);
    return s + g.back[ph] + (g.usual_back + g.usual_back_late * late) * usual + g.wickets_back * Math.min(f.wk, 3) + g.dear_back * dear + g.hit_back * Math.min(f.lc, 25) / 10;
  }
  /** Can the men finish an innings with `left` overs to come after j's, nobody bowling two in a row or more than four? */
  function enough(used, j, left) {
    var s = 0;
    for (var k = 0; k < used.length; k++) s += Math.min(CAP - used[k] - (k === j ? 1 : 0), k === j ? Math.floor(left / 2) : Math.floor((left + 1) / 2));
    return s >= left;
  }
  /** Who bowls over o. S: the side's attack; T: {used, seen, L, wk, conc, lw, lc by man; prev: the last over's bowler; fell}. */
  function nextBowler(P, S, rng, T, o, score, lefts) {
    var m = S.ids.length, u = [], top = -Infinity, tot = 0, acc = 0, best = -1, j, f = { o: o, rr: score / Math.max(o, 1), fell: T.fell, lefts: lefts };
    for (j = 0; j < m; j++) {
      u.push(-Infinity);
      if (j === T.prev || T.used[j] >= CAP || !enough(T.used, j, 20 - o - 1)) continue;
      f.sh = S.share[PHASE_OF[o]][j]; f.sh0 = S.share[0][j]; f.sh2 = S.share[2][j]; f.tot = S.tot[j]; f.spin = S.spin[j]; f.turn = S.turn[j];
      f.used = T.used[j]; f.gap = T.used[j] ? o - T.seen[j] : 99; f.L = T.L[j]; f.wk = T.wk[j]; f.conc = T.conc[j]; f.lw = T.lw[j]; f.lc = T.lc[j];
      u[j] = captainScore(P.captain, f);
      if (u[j] > top) top = u[j];
    }
    var x = rng();
    if (top === -Infinity) {      // too few men for the overs left: whoever has bowled least
      for (j = 0; j < m; j++) if ((j !== T.prev || m === 1) && (best < 0 || T.used[j] < T.used[best])) best = j;
      return best;
    }
    for (j = 0; j < m; j++) { u[j] = Math.exp(u[j] - top); tot += u[j]; }
    for (j = 0; j < m; j++) if (u[j] > 0) { acc += u[j]; best = j; if (x * tot < acc) break; }
    return best;
  }

  // ---------------------------------------------------------------- innings
  // user conditions: {group: option} -> summed {all, pace, spin, i1, i2} 11-vectors (sim_params.conditions)
  function conditionTerms(P, conditions) {
    if (!conditions) return null;
    var out = {}, tbl = P.raw.conditions || {};
    ["all", "pace", "spin", "i1", "i2"].forEach(function (k) { out[k] = new Array(NC).fill(0); });
    Object.keys(conditions).forEach(function (g) {
      var t = (tbl[g] || {})[conditions[g]];
      if (!t) throw new Error("unknown condition " + g + "=" + conditions[g]);
      Object.keys(t).forEach(function (k) { if (out[k]) for (var c = 0; c < NC; c++) out[k][c] += t[k][c]; });
    });
    return out;
  }

  /** sched: a list of bowlers, one an over, or an attack (attackOf) whose captain picks one before every over.
      more: {home: "bat" | "bowl" | null, days: [lists of n x 11 log-odds every ball of a simulation gets], coming: the side's (see team)} */
  function simInnings(P, rng, n, order, sched, V, env, inn, target, maxWkts, maxOvers, track, envPh, shock, cond, more) {
    maxWkts = maxWkts || 10; maxOvers = maxOvers || 20; more = more || {};
    var nbat = order.length, i, c, o, R = P.raw, sw = P.sw, home = R.ha && more.home ? R.ha[more.home + "_home"] : null;
    var bt = order.map(function (id) { return batterOf(P, id); }), grp = bt.map(function (b) { return Math.max((b.ro || 0) - 2, 0); });
    var bowlIds = [], chosen = !Array.isArray(sched);
    (chosen ? sched.ids : sched).forEach(function (b) { if (bowlIds.indexOf(b) < 0) bowlIds.push(b); });
    var nbw = bowlIds.length, left = bt.map(function (b) { return b.hand === "L" ? 1 : 0; });
    // what bowler id's balls to every batter have in common in over o: a (batter x class) matrix of log-odds
    function rates(o, id) {
      var ph = maxOvers === 20 ? PHASE_OF[o] : 2, i, c;
      var bw = bowlerOf(P, id);
      var spin = bw.spin ? 1 : 0;
      var sub = P.raw.sub[bw.sub], subl = P.raw.sub_lhb[bw.sub], subph = P.raw.sub_phase[bw.sub][ph];
      var mo = new Float64Array(nbat * NC);
      for (i = 0; i < nbat; i++) {
        var b = bt[i], lh = b.hand === "L" ? 1 : 0;
        var h2h = (P.raw.pairs && P.raw.pairs[order[i]] && P.raw.pairs[order[i]][id]) || null;
        for (c = 0; c < NC; c++) {
          var v = env[c] + (envPh ? (envPh.length === 2 ? envPh[inn - 1][ph][c] : envPh[ph][c]) : 0) +
            (cond ? cond.all[c] + (spin ? cond.spin[c] : cond.pace[c]) + (inn === 2 ? cond.i2[c] : cond.i1[c]) : 0) +
            (b.ty && b.ty[bw.sub] ? b.ty[bw.sub][c] : 0) + (h2h ? h2h[c] : 0) + V.base[c] + (inn === 2 ? V.i2[c] : 0) + spin * V.spin[c] + sub[c] + subph[c] + bw.b[c] +
            (ph === 0 ? bw.pp[c] : 0) + (ph === 2 ? bw.de[c] : 0) +
            b.b[c] + (ph === 0 ? b.pp[c] : 0) + (ph === 2 ? b.de[c] : 0) + spin * b.sp[c] +
            lh * (subl[c] + bw.lh[c]);
          if (home) v += home[c];
          if (P.spin_ov && spin && maxOvers === 20) v += P.spin_ov[Math.floor(o / 2) * NC + c];
          mo[i * NC + c] = v;
        }
      }
      return mo;
    }
    var M = [], bwIdx = [];
    if (chosen) M = new Array(maxOvers * nbw);          // by over and bowler, each worked out when it is first wanted
    else for (o = 0; o < maxOvers; o++) { M.push(rates(o, sched[o])); bwIdx.push(bowlIds.indexOf(sched[o])); }
    var T = chosen ? { used: new Int32Array(nbw), seen: new Int32Array(nbw), L: new Int32Array(nbw), wk: new Int32Array(nbw), conc: new Int32Array(nbw), lw: new Int32Array(nbw), lc: new Int32Array(nbw) } : null;
    var EA = bt.map(function (b) { return b.ea; });
    var res = {
      score: new Int32Array(n), wk: new Int32Array(n), pp: new Int32Array(n), fow1: new Int32Array(n),
      fours: new Int32Array(n), sixes: new Int32Array(n), wides: new Int32Array(n), extras: new Int32Array(n),
      legal: new Int32Array(n), bowlIds: bowlIds
    };
    if (track) {
      res.batRuns = new Int16Array(n * nbat); res.batBalls = new Int16Array(n * nbat);
      res.bat4 = new Int16Array(n * nbat); res.bat6 = new Int16Array(n * nbat);
      res.batOut = new Uint8Array(n * nbat); res.batted = new Uint8Array(n * nbat);
      res.bowlBalls = new Int16Array(n * nbw); res.bowlRuns = new Int16Array(n * nbw);
      res.bowlWkts = new Int16Array(n * nbw);
    }
    var lg = new Float64Array(NC), pr = new Float64Array(NC);
    var bfArr = new Int32Array(nbat), brArr = new Int32Array(nbat), D = P.next && !more.kept ? comers(P, bt, more.coming) : null, been = new Uint8Array(nbat);
    var exW = P.ex.wide_runs, exN = P.ex.nb_bat, exB = P.ex.bye_runs, exR = P.ex.runout_runs;
    var ovAdd = new Float64Array(NC), nSince = P.since ? R.since_edges.length : 0, days = more.days || [];
    // the swings inside an innings: of all of it, of a few overs, of every man, and of a bowler's spell with the over he last bowled
    var dI = new Float64Array(NC), dH = new Float64Array(NC), dB = sw ? new Float64Array(nbat * NC) : null, dW = new Float64Array(nbw * NC), dP = new Float64Array(nbw * NC);
    var on = new Uint8Array(nbw), at = new Int32Array(nbw), bowled = new Int32Array(nbw);
    var newMan = function (k) { swing(rng, sw.bat, dB, k * NC); if (sw.bat_doubt) swing(rng, sw.bat_doubt, dB, k * NC, true); };
    for (var s = 0; s < n; s++) {
      var score = 0, wk = 0, legal = 0, stk = 0, nst = 1, nxt = 2, done = false, free = false, since = -1;
      if (sw) { swing(rng, sw.inn, dI, 0); newMan(0); newMan(1); on.fill(0); at.fill(-99); }
      if (P.fresh) bowled.fill(0);
      if (chosen) { ["used", "L", "wk", "conc", "lw", "lc"].forEach(function (k) { T[k].fill(0); }); T.prev = -1; T.fell = 0; }
      var pp = 0, fow1 = -1, fours = 0, sixes = 0, wides = 0, extras = 0;
      var tgt = target ? target[s] : null;
      bfArr.fill(0); brArr.fill(0); been.fill(0); been[0] = been[1] = 1;
      var off = s * nbat, offw = s * nbw;
      if (track) { res.batted[off] = 1; res.batted[off + 1] = 1; }
      for (o = 0; o < maxOvers && !done; o++) {
        var ph2 = maxOvers === 20 ? PHASE_OF[o] : 2, oo = maxOvers === 20 ? o : 19;
        var mo2, j, lio = 0, wk0 = wk, ov0 = 0, ovW = 0;
        if (chosen) {
          j = nextBowler(P, sched, rng, T, o, score, left[stk] + left[nst]);
          mo2 = M[o * nbw + j] || (M[o * nbw + j] = rates(o, bowlIds[j]));
        } else { mo2 = M[o]; j = bwIdx[o]; }
        ovAdd.fill(0);
        for (i = 0; i < days.length; i++) for (c = 0; c < NC; c++) ovAdd[c] += days[i][s * NC + c];
        if (sw) {
          if (!on[j]) { on[j] = 1; swing(rng, sw.bowl, dW, j * NC); if (sw.bowl_doubt) swing(rng, sw.bowl_doubt, dW, j * NC, true); }
          if (sw.short && o % R.short_overs === 0) swing(rng, sw.short, dH, 0);
          if (sw.spell) { if (o - at[j] > R.spell_gap) swing(rng, sw.spell, dP, j * NC); at[j] = o; }
          for (c = 0; c < NC; c++) ovAdd[c] += dI[c] + dW[j * NC + c] + (sw.short ? dH[c] : 0) + (sw.spell ? dP[j * NC + c] : 0);
        }
        for (var step = 0; step < 30 && !done && lio < 6; step++) {
          var sbf = bfArr[stk];
          var baseOff = (((inn - 1) * 20 + oo) * P.nWk + Math.min(wk, P.nWk - 1)) * NC;
          var bfb = bucketIdx(P.bfEdges, sbf), bfOff = (ph2 * 9 + bfb) * NC;
          var chOff = -1, cwOff = -1, chHiOff = -1;
          if (tgt !== null) {
            var bl = Math.max(maxOvers * 6 - legal, 1);
            var rrr = (tgt - score) * 6.0 / bl;
            var rbk = Math.min(Math.max(rrrIdx(P.rrrEdges, rrr), 0), 7);
            chOff = (ph2 * 8 + rbk) * NC;
            if (P.chaseHi && rrr >= 20) chHiOff = (ph2 * 2 + (rrr >= 24 ? 1 : 0)) * NC;
            if (P.chaseW) { var wih = 10 - wk; cwOff = ((ph2 * 8 + rbk) * 3 + (wih <= 3 ? 0 : (wih <= 6 ? 1 : 2))) * NC; }
          }
          var early = sbf < P.earlyBf ? 1 : 0, ea = EA[stk], mx = -1e9;
          for (c = 0; c < NC; c++) {
            var x = P.base[baseOff + c] + mo2[stk * NC + c] + P.bf[bfOff + c] + early * ea[c];
            if (chOff >= 0) x += P.chase[chOff + c];
            if (cwOff >= 0) x += P.chaseW[cwOff + c];
            if (chHiOff >= 0) x += P.chaseHi[chHiOff + c];
            lg[c] = x;
          }
          if (shock) { var zs = shock[s]; for (c = 0; c < NC; c++) lg[c] += zs * P.shockDir[c]; }
          for (c = 0; c < NC; c++) lg[c] += ovAdd[c];
          if (sw) for (c = 0; c < NC; c++) lg[c] += dB[stk * NC + c];
          if (P.since && since >= 0 && since < R.since_end) {   // the new man's rows, then those of the one who stayed
            var siOff = ((sbf > since ? nSince : 0) + bucketIdx(R.since_edges, since)) * NC;
            for (c = 0; c < NC; c++) lg[c] += P.since[siOff + c];
          }
          if (P.pair && grp[stk] + grp[nst] > 0) {              // mirrors models/intl/fit.py pair_rows
            var ga = grp[stk], gp = grp[nst], paOff = (ga * 5 + gp) * NC, kind = ga < gp ? (gp >= 3 ? 0 : 1) : (ga > gp ? (ga >= 3 ? 2 : 3) : -1);
            for (c = 0; c < NC; c++) lg[c] += P.pair[paOff + c];
            if (kind >= 0) for (c = 0; c < NC; c++) lg[c] += P.farm[(kind * 6 + lio) * NC + c];
          }
          if (P.had) for (c = 0; c < NC; c++) lg[c] += P.had[lio * NC + c];
          if (P.mark && brArr[stk] >= R.mark_edges[0]) { var mkOff = bucketIdx(R.mark_edges, brArr[stk]) * NC; for (c = 0; c < NC; c++) lg[c] += P.mark[mkOff + c]; }
          if (P.fresh && bowled[j] < 6) { var frOff = bowled[j] ? NC : 0; for (c = 0; c < NC; c++) lg[c] += P.fresh[frOff + c]; }
          if (free && R.free_hit) for (c = 0; c < NC; c++) lg[c] += R.free_hit[c];
          if (R.last_ball && inn === 1 && maxOvers === 20 && legal === 119) for (c = 0; c < NC; c++) lg[c] += R.last_ball[c];
          if (free) lg[WICKET] = -50;
          if (step >= 14) { lg[WIDE] = -50; lg[NOBALL] = -50; }
          for (c = 0; c < NC; c++) if (lg[c] > mx) mx = lg[c];
          var tot = 0;
          for (c = 0; c < NC; c++) { pr[c] = Math.exp(lg[c] - mx); tot += pr[c]; }
          var u = rng() * tot, k = NC - 1, acc = 0;
          for (c = 0; c < NC; c++) { acc += pr[c]; if (u < acc) { k = c; break; } }
          var runs = 0, batr = BAT_RUNS[k], ran = batr, conc = 0, isl = k > NOBALL, gone = k === WICKET ? 1 : (k === RUNOUT ? 2 : 0);
          if (P.lost && !isl) { var lq = rng(), lp = P.lost[k]; gone = lq < lp[0] ? (free ? 0 : 1) : (lq < lp[0] + lp[1] ? 2 : 0); }   // no stumping off a free hit
          var batScoring = k >= R0 || k === NOBALL || k === RUNOUT;
          if (k === WIDE) { var wr = draw(exW, rng()); if (gone === 1) wr = 1; runs = wr; conc = wr; ran = wr === 5 ? 0 : wr - 1; }
          else if (k === NOBALL) { var nbr = draw(exN, rng()); batr = nbr; ran = (nbr === 4 || nbr === 6) ? 0 : nbr; runs = 1 + nbr; conc = 1 + nbr; }
          else if (k === BYES) { var byr = draw(exB, rng()); runs = byr; ran = byr === 4 ? 0 : byr; }
          else if (k === RUNOUT) { var ror = draw(exR, rng()); batr = ror; ran = ror; }
          if (batScoring && k !== NOBALL) { runs = batr; conc = batr; }
          if (batScoring) brArr[stk] += batr;
          if (k !== WIDE) bfArr[stk] += 1;
          var hit4 = batScoring && k !== RUNOUT && batr === 4, hit6 = batScoring && k !== RUNOUT && batr === 6;
          if (track) {
            if (batScoring) res.batRuns[off + stk] += batr;
            if (k !== WIDE) res.batBalls[off + stk] += 1;
            if (hit4) res.bat4[off + stk] += 1;
            if (hit6) res.bat6[off + stk] += 1;
            if (isl) res.bowlBalls[offw + j] += 1;
            res.bowlRuns[offw + j] += conc;
            if (gone === 1) res.bowlWkts[offw + j] += 1;
          }
          ov0 += conc; if (gone === 1) ovW++;
          if (hit4) fours++;
          if (hit6) sixes++;
          if (k === WIDE) wides++;
          if (k <= BYES) extras += (k === NOBALL ? 1 : runs);
          score += runs;
          if (isl) { legal++; lio++; bowled[j]++; }
          free = k === NOBALL ? true : (isl ? false : free);
          if (since >= 0) since++;
          var faced = stk;
          if (ran % 2 === 1) { var t0 = stk; stk = nst; nst = t0; }
          if (gone) {
            var roStriker = rng() < P.qRoStriker;
            var victim = faced;
            if (gone === 2 && !roStriker) victim = (stk === faced) ? nst : stk;
            if (track) res.batOut[off + victim] = 1;
            if (fow1 < 0) fow1 = score;
            wk++; since = 0;
            if (nxt < nbat) {
              var who = D ? nextMan(P, rng, D, been, legal, wk, stk === victim ? nst : stk) : nxt;
              if (P.strike) {     // the men may have crossed before he was out
                var stay = stk === victim ? nst : stk, faces = gone === 1 ? P.strike.wicket : P.strike.runout[Math.min(ran, 2)][victim === faced ? 0 : 1];
                if (faces >= 1 || rng() < faces) { stk = who; nst = stay; } else { stk = stay; nst = who; }
              } else if (stk === victim) stk = who; else nst = who;
              been[who] = 1;
              if (track) res.batted[off + who] = 1;
              if (sw) newMan(who);
            }
            nxt++;
            if (wk >= Math.min(maxWkts, nbat - 1)) done = true;
          }
          if (tgt !== null && score >= tgt) done = true;
        }
        if (o === 5) pp = score;
        if (chosen) {
          T.L[j] = T.used[j] && o - T.seen[j] === 2 ? T.L[j] + 1 : 1; T.used[j]++; T.seen[j] = o; T.wk[j] += ovW; T.conc[j] += ov0; T.lw[j] = ovW; T.lc[j] = ov0;
          T.prev = j; T.fell = wk - wk0;
        }
        if (!done) { var t1 = stk; stk = nst; nst = t1; }
        if (legal >= maxOvers * 6) done = true;
      }
      if (o <= 5 || maxOvers < 6) pp = score;  // innings ended inside the powerplay
      res.score[s] = score; res.wk[s] = wk; res.pp[s] = pp; res.fow1[s] = fow1 < 0 ? score : fow1;
      res.fours[s] = fours; res.sixes[s] = sixes; res.wides[s] = wides; res.extras[s] = extras; res.legal[s] = legal;
    }
    return res;
  }

  // ---------------------------------------------------------------- match
  function deathBowler(sched) {
    if (!Array.isArray(sched)) return sched.ids[sched.share[2].indexOf(Math.max.apply(null, sched.share[2]))];
    var last5 = sched.slice(15), best = last5[0], bc = 0;
    last5.forEach(function (b) {
      var c = last5.filter(function (x) { return x === b; }).length;
      if (c > bc) { bc = c; best = b; }
    });
    return best;
  }

  function gauss(rng) { // Box-Muller
    var u = 0, v = 0;
    while (u === 0) u = rng();
    v = rng();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
  }

  function simOneWay(P, A, B, V, env, n, rng, first, envPh, cond, home) {
    var who = function (T) { return T.schedule || (P.captain ? attackOf(P, T.attack || T.plan) : bowlingSchedule(T.plan)); }, sa = who(A), sb = who(B);
    var oa = A.order.slice(0, 11), ob = B.order.slice(0, 11);
    var F = first === "A" ? { k: "A", o: oa, s: sa } : { k: "B", o: ob, s: sb };
    var S = first === "A" ? { k: "B", o: ob, s: sb } : { k: "A", o: oa, s: sa };
    var shock = null, i;
    if (P.shockSd > 0) { shock = new Float64Array(n); for (i = 0; i < n; i++) shock[i] = gauss(rng) * P.shockSd; }
    var sh1 = shock, sh2 = shock;
    if (P.shockInnSd > 0) {  // independent innings-level component on top of the shared match shock
      sh1 = new Float64Array(n); sh2 = new Float64Array(n);
      for (i = 0; i < n; i++) sh1[i] = (shock ? shock[i] : 0) + gauss(rng) * P.shockInnSd;
      for (i = 0; i < n; i++) sh2[i] = (shock ? shock[i] : 0) + gauss(rng) * P.shockInnSd;
    }
    // with swings: what the match has in common, and what either side has when it bats
    var sw = P.sw, dM = sw ? swings(rng, sw.match, n) : null, dF = sw ? swings(rng, sw.side, n) : null, dS = sw ? swings(rng, sw.side, n) : null;
    var got = function (d) { return [dM, d].filter(Boolean); }, at = function (k) { return home ? (home === k ? "bat" : "bowl") : null; };
    var team = function (k) { return k === "A" ? A : B; };
    var x1 = { home: at(F.k), days: got(dF), coming: team(F.k).coming, kept: team(F.k).kept }, x2 = { home: at(S.k), days: got(dS), coming: team(S.k).coming, kept: team(S.k).kept };
    var i1 = simInnings(P, rng, n, F.o, S.s, V, env, 1, null, 10, 20, true, envPh, sh1, cond, x1);
    var tg = new Int32Array(n);
    for (i = 0; i < n; i++) tg[i] = i1.score[i] + 1;
    var i2 = simInnings(P, rng, n, S.o, F.s, V, env, 2, tg, 10, 20, true, envPh, sh2, cond, x2);
    var firstWins = new Float64Array(n), tie = new Uint8Array(n), tied = [];
    for (i = 0; i < n; i++) {
      if (i1.score[i] > i2.score[i]) firstWins[i] = 1;
      else if (i1.score[i] === i2.score[i]) { tie[i] = 1; tied.push(i); }
    }
    if (tied.length) {
      var m = tied.length;
      var sh2 = null;
      if (shock) { sh2 = new Float64Array(m); for (i = 0; i < m; i++) sh2[i] = shock[tied[i]]; }
      var pick = function (x) {
        return { home: x.home, days: x.days.map(function (d) { var v = new Float64Array(m * NC); tied.forEach(function (t, r) { v.set(d.subarray(t * NC, (t + 1) * NC), r * NC); }); return v; }) };
      };
      var so1 = simInnings(P, rng, m, S.o.slice(0, 3), [deathBowler(F.s)], V, env, 1, null, 2, 1, false, envPh, sh2, cond, pick(x2));
      var t2 = new Int32Array(m);
      for (i = 0; i < m; i++) t2[i] = so1.score[i] + 1;
      var so2 = simInnings(P, rng, m, F.o.slice(0, 3), [deathBowler(S.s)], V, env, 2, t2, 2, 1, false, envPh, sh2, cond, pick(x1));
      for (i = 0; i < m; i++) {
        var fw = so2.score[i] > so1.score[i] ? 1 : 0;
        if (so2.score[i] === so1.score[i]) fw = rng() < 0.5 ? 1 : 0;
        firstWins[tied[i]] = fw;
      }
    }
    var part = { first: first, tie: tie, n: n };
    part[F.k] = i1; part[S.k] = i2;
    part.winA = first === "A" ? firstWins : firstWins.map(function (x) { return 1 - x; });
    return part;
  }

  /** The ground's terms; what the season does to spin goes with the ground's own. */
  function ground(P, opts) {
    var V = (opts.venue && P.raw.venues[opts.venue]) || P.raw.venue_neutral, spin = (P.raw.env_spin || {})[opts.env || P.raw.default_env];
    return spin ? Object.assign({}, V, {spin: V.spin.map(function (x, c) { return x + spin[c]; })}) : V;
  }

  function simMatch(P, A, B, opts) {
    opts = opts || {};
    var n = opts.n || 10000, rng = makeRng(opts.seed || 1);
    var V = ground(P, opts), ek = opts.env || P.raw.default_env;
    var env = P.raw.env[ek], cond = conditionTerms(P, opts.conditions);
    var envPh = (P.raw.env_phase_inn || {})[ek] || (P.raw.env_phase || {})[ek] || null;
    var parts;
    if (opts.batFirst === "A" || opts.batFirst === "B") parts = [simOneWay(P, A, B, V, env, n, rng, opts.batFirst, envPh, cond, opts.home)];
    else {
      var h = Math.floor(n / 2);
      parts = [simOneWay(P, A, B, V, env, h, rng, "A", envPh, cond, opts.home), simOneWay(P, A, B, V, env, n - h, rng, "B", envPh, cond, opts.home)];
    }
    return summarize(parts, A, B);
  }

  // ---------------------------------------------------------------- summaries
  function percentile(arr, q) { // numpy-style linear interpolation; arr is sorted
    var n = arr.length;
    if (!n) return 0;
    var pos = (q / 100) * (n - 1), lo = Math.floor(pos), hi = Math.ceil(pos);
    return arr[lo] + (arr[hi] - arr[lo]) * (pos - lo);
  }
  function quant(values, qs) {
    var a = Float64Array.from(values).sort();
    return qs.map(function (q) { return percentile(a, q); });
  }
  function mean(a) { var s = 0; for (var i = 0; i < a.length; i++) s += a[i]; return a.length ? s / a.length : 0; }
  function sd(a) { var m = mean(a), s = 0; for (var i = 0; i < a.length; i++) s += (a[i] - m) * (a[i] - m); return Math.sqrt(s / a.length); }
  function cat(parts, side, key) {
    var len = 0;
    parts.forEach(function (p) { len += p[side][key].length; });
    var out = new Float64Array(len), o = 0;
    parts.forEach(function (p) { out.set(p[side][key], o); o += p[side][key].length; });
    return out;
  }
  var Q5 = [5, 25, 50, 75, 95], Q10 = [10, 25, 50, 75, 90];

  function summarize(parts, A, B) {
    var N = 0;
    parts.forEach(function (p) { N += p.n; });
    var winA = [], tieN = 0;
    parts.forEach(function (p) { for (var i = 0; i < p.n; i++) { winA.push(p.winA[i]); tieN += p.tie[i]; } });
    var out = { n: N, p_win_A: mean(winA), p_tie: tieN / N };
    [["A", A], ["B", B]].forEach(function (pair) {
      var side = pair[0], team = pair[1], other = side === "A" ? "B" : "A";
      var tot = cat(parts, side, "score");
      var tm = {
        total_mean: mean(tot), total_sd: sd(tot), total_q: quant(tot, Q5),
        wkts_mean: mean(cat(parts, side, "wk")), pp_mean: mean(cat(parts, side, "pp")), pp_q: quant(cat(parts, side, "pp"), Q5),
        fow1_mean: mean(cat(parts, side, "fow1")), fow1_q: quant(cat(parts, side, "fow1"), Q5),
        fours_mean: mean(cat(parts, side, "fours")), sixes_mean: mean(cat(parts, side, "sixes")),
        sixes_q: quant(cat(parts, side, "sixes"), Q5), fours_q: quant(cat(parts, side, "fours"), Q5),
        wides_mean: mean(cat(parts, side, "wides")), extras_mean: mean(cat(parts, side, "extras"))
      };
      parts.forEach(function (p) {
        var isFirst = p.first === side;
        tm[(isFirst ? "bat1" : "bat2") + "_total_mean"] = mean(p[side].score);
        var w = p.winA, s = 0;
        for (var i = 0; i < p.n; i++) s += side === "A" ? w[i] : 1 - w[i];
        tm[isFirst ? "p_win_bat1" : "p_win_bat2"] = s / p.n;
      });
      // batting
      var order = team.order.slice(0, 11), nb = order.length, players = {};
      var runsBy = order.map(function () { return []; }), stats = order.map(function () {
        return { bat: 0, out: 0, duck: 0, balls: 0, f: 0, s6: 0, top: 0 };
      });
      parts.forEach(function (p) {
        var r = p[side];
        for (var i = 0; i < p.n; i++) {
          var off = i * nb, top = -1, ntop = 0, k;
          for (k = 0; k < nb; k++) if (r.batRuns[off + k] > top) top = r.batRuns[off + k];
          for (k = 0; k < nb; k++) if (r.batted[off + k] && r.batRuns[off + k] === top) ntop++;
          for (k = 0; k < nb; k++) {
            var rk = r.batRuns[off + k], st = stats[k];
            runsBy[k].push(rk);
            st.bat += r.batted[off + k]; st.out += r.batOut[off + k];
            if (r.batOut[off + k] && rk === 0) st.duck++;
            st.balls += r.batBalls[off + k]; st.f += r.bat4[off + k]; st.s6 += r.bat6[off + k];
            if (r.batted[off + k] && rk === top && ntop > 0) st.top += 1 / ntop;
          }
        }
      });
      order.forEach(function (pid, k) {
        var rr = runsBy[k], st = stats[k], pr = {};
        TOP_THRESH.forEach(function (t) { var c = 0; rr.forEach(function (x) { if (x >= t) c++; }); pr[String(t)] = c / N; });
        players[pid] = {
          bat_pos: k + 1, p_bat: st.bat / N, runs_mean: mean(rr), runs_q: quant(rr, Q10), p_runs: pr,
          p_duck: st.duck / N, balls_mean: st.balls / N, fours_mean: st.f / N, sixes_mean: st.s6 / N,
          p_out: st.out / N, p_top_bat: st.top / N
        };
      });
      // bowling (this team's bowlers appear in the other side's innings)
      var ids = parts[0][other].bowlIds, nw = ids.length;
      var acc = ids.map(function () { return { b: 0, r: 0, w: [], top: 0 }; });
      parts.forEach(function (p) {
        var r = p[other];
        for (var i = 0; i < p.n; i++) {
          var off = i * nw, best = -1e9, nbst = 0, k;
          for (k = 0; k < nw; k++) { var key = r.bowlWkts[off + k] * 1000 - r.bowlRuns[off + k]; if (key > best) best = key; }
          for (k = 0; k < nw; k++) if (r.bowlWkts[off + k] * 1000 - r.bowlRuns[off + k] === best) nbst++;
          for (k = 0; k < nw; k++) {
            var a = acc[k];
            a.b += r.bowlBalls[off + k]; a.r += r.bowlRuns[off + k]; a.w.push(r.bowlWkts[off + k]);
            if (r.bowlWkts[off + k] * 1000 - r.bowlRuns[off + k] === best) a.top += 1 / nbst;
          }
        }
      });
      ids.forEach(function (pid, k) {
        var a = acc[k], d = players[pid] || (players[pid] = { bat_pos: null }), pw = {};
        [1, 2, 3, 4, 5].forEach(function (t) { var c = 0; a.w.forEach(function (x) { if (x >= t) c++; }); pw[String(t)] = c / N; });
        d.overs_mean = a.b / N / 6; d.wkts_mean = mean(a.w); d.p_wkts = pw; d.conceded_mean = a.r / N;
        d.econ = a.r / Math.max(a.b, 1) * 6; d.p_top_bowl = a.top / N;
      });
      tm.players = players;
      out[side] = tm;
    });
    out.margin_mean_A = out.A.total_mean - out.B.total_mean;
    return out;
  }

  // ---------------------------------------------------------------- raw (poolable) mode
  // Dense integer histograms: h[v] = number of sims with value v (v >= 0). Pool runs from several workers
  // with mergeRaw(a, b); summarizeRaw(raw) gives means / quantiles / P(>= t) from the pooled counts.
  function hadd(h, v) { if (v < 0) v = 0; while (h.length <= v) h.push(0); h[v] += 1; }
  function hmerge(a, b) {
    var out = a.slice();
    for (var i = 0; i < b.length; i++) { if (i >= out.length) out.push(0); out[i] += b[i]; }
    return out;
  }
  function newTeamRaw() {
    return { total: [], pp: [], sixes: [], fours: [], fow1: [], wkts: [], wides: [], extras: [], wins: 0, n: 0,
             bat1: { n: 0, wins: 0, total: [] }, bat2: { n: 0, wins: 0, total: [] }, players: {} };
  }
  function newPlayerRaw() {
    return { runs: [], balls: [], fours: [], sixes: [], wkts: [], conceded: [], legal_balls: 0,
             batted: 0, out: 0, duck: 0, top_bat: 0, top_bowl: 0, n_bat: 0, n_bowl: 0 };
  }

  function rawFromParts(parts, A, B, nested) {
    var raw = { version: 2, n: 0, ties: 0, first_innings_total: [], match_total: [], match_fours: [], match_sixes: [],
                bat1_win_runs: [], bat2_win_wkts: [], bat2_win_balls: [], bat1_wins_in_20: 0, bat2_wins_in_20: 0,
                A: newTeamRaw(), B: newTeamRaw(), names: { A: A.name, B: B.name } };
    if (!nested) {
      raw.by_bat_first = {};
      parts.forEach(function (p) { raw.by_bat_first[p.first] = rawFromParts([p], A, B, true); });
    }
    parts.forEach(function (p) {
      var first = p.first, second = first === "A" ? "B" : "A";
      raw.n += p.n;
      for (var i = 0; i < p.n; i++) {
        raw.ties += p.tie[i];
        var s1 = p[first].score[i], s2 = p[second].score[i];
        hadd(raw.first_innings_total, s1);
        hadd(raw.match_total, s1 + s2);
        hadd(raw.match_fours, p[first].fours[i] + p[second].fours[i]);
        hadd(raw.match_sixes, p[first].sixes[i] + p[second].sixes[i]);
        if (s1 > s2) { raw.bat1_wins_in_20++; hadd(raw.bat1_win_runs, s1 - s2); }
        else if (s2 > s1) {
          raw.bat2_wins_in_20++; hadd(raw.bat2_win_wkts, 10 - p[second].wk[i]); hadd(raw.bat2_win_balls, 120 - p[second].legal[i]);
        }
      }
      [["A", A], ["B", B]].forEach(function (pair) {
        var side = pair[0], team = pair[1], other = side === "A" ? "B" : "A", T = raw[side], r = p[side], i, k;
        var cond = p.first === side ? T.bat1 : T.bat2;
        var order = team.order.slice(0, 11), nb = order.length;
        var ro = p[other], ids = ro.bowlIds, nw = ids.length;
        order.forEach(function (pid) { if (!T.players[pid]) T.players[pid] = newPlayerRaw(); });
        ids.forEach(function (pid) { if (!T.players[pid]) T.players[pid] = newPlayerRaw(); });
        for (i = 0; i < p.n; i++) {
          var win = side === "A" ? p.winA[i] : 1 - p.winA[i];
          T.n++; T.wins += win; cond.n++; cond.wins += win; hadd(cond.total, r.score[i]);
          hadd(T.total, r.score[i]); hadd(T.pp, r.pp[i]); hadd(T.sixes, r.sixes[i]); hadd(T.fours, r.fours[i]);
          hadd(T.fow1, r.fow1[i]); hadd(T.wkts, r.wk[i]); hadd(T.wides, r.wides[i]); hadd(T.extras, r.extras[i]);
          var off = i * nb, top = -1, ntop = 0;
          for (k = 0; k < nb; k++) if (r.batRuns[off + k] > top) top = r.batRuns[off + k];
          for (k = 0; k < nb; k++) if (r.batted[off + k] && r.batRuns[off + k] === top) ntop++;
          for (k = 0; k < nb; k++) {
            var P_ = T.players[order[k]], rk = r.batRuns[off + k];
            P_.n_bat++;
            hadd(P_.runs, rk); hadd(P_.balls, r.batBalls[off + k]); hadd(P_.fours, r.bat4[off + k]); hadd(P_.sixes, r.bat6[off + k]);
            P_.batted += r.batted[off + k]; P_.out += r.batOut[off + k];
            if (r.batOut[off + k] && rk === 0) P_.duck++;
            if (r.batted[off + k] && rk === top && ntop > 0) P_.top_bat += 1 / ntop;
          }
          var offw = i * nw, best = -1e9, nbst = 0;
          for (k = 0; k < nw; k++) { var key = ro.bowlWkts[offw + k] * 1000 - ro.bowlRuns[offw + k]; if (key > best) best = key; }
          for (k = 0; k < nw; k++) if (ro.bowlWkts[offw + k] * 1000 - ro.bowlRuns[offw + k] === best) nbst++;
          for (k = 0; k < nw; k++) {
            var Q = T.players[ids[k]];
            Q.n_bowl++;
            hadd(Q.wkts, ro.bowlWkts[offw + k]); hadd(Q.conceded, ro.bowlRuns[offw + k]); Q.legal_balls += ro.bowlBalls[offw + k];
            if (ro.bowlWkts[offw + k] * 1000 - ro.bowlRuns[offw + k] === best) Q.top_bowl += 1 / nbst;
          }
        }
      });
    });
    return raw;
  }

  /** Same inputs as simMatch; returns poolable integer counts (see mergeRaw / summarizeRaw). */
  function simMatchRaw(P, A, B, opts) {
    opts = opts || {};
    var n = opts.n || 10000, rng = makeRng(opts.seed || 1);
    var V = ground(P, opts), ek = opts.env || P.raw.default_env;
    var env = P.raw.env[ek], cond = conditionTerms(P, opts.conditions);
    var envPh = (P.raw.env_phase_inn || {})[ek] || (P.raw.env_phase || {})[ek] || null;
    var parts;
    if (opts.batFirst === "A" || opts.batFirst === "B") parts = [simOneWay(P, A, B, V, env, n, rng, opts.batFirst, envPh, cond, opts.home)];
    else {
      var h = Math.floor(n / 2);
      parts = [simOneWay(P, A, B, V, env, h, rng, "A", envPh, cond, opts.home), simOneWay(P, A, B, V, env, n - h, rng, "B", envPh, cond, opts.home)];
    }
    return rawFromParts(parts, A, B, false);
  }

  function mergeTeam(a, b) {
    var o = { n: a.n + b.n, wins: a.wins + b.wins, players: {} };
    ["total", "pp", "sixes", "fours", "fow1", "wkts", "wides", "extras"].forEach(function (k) { o[k] = hmerge(a[k], b[k]); });
    ["bat1", "bat2"].forEach(function (k) {
      o[k] = { n: a[k].n + b[k].n, wins: a[k].wins + b[k].wins, total: hmerge(a[k].total, b[k].total) };
    });
    var ids = Object.keys(a.players).concat(Object.keys(b.players).filter(function (x) { return !(x in a.players); }));
    ids.forEach(function (pid) {
      var x = a.players[pid] || newPlayerRaw(), y = b.players[pid] || newPlayerRaw(), z = {};
      ["runs", "balls", "fours", "sixes", "wkts", "conceded"].forEach(function (k) { z[k] = hmerge(x[k], y[k]); });
      ["legal_balls", "batted", "out", "duck", "top_bat", "top_bowl", "n_bat", "n_bowl"].forEach(function (k) { z[k] = x[k] + y[k]; });
      o.players[pid] = z;
    });
    return o;
  }

  /** Pool two raw results of the same matchup (e.g. from two workers with different seeds). */
  function mergeRaw(a, b) {
    var o = { version: a.version, n: a.n + b.n, ties: a.ties + b.ties, names: a.names,
              A: mergeTeam(a.A, b.A), B: mergeTeam(a.B, b.B),
              bat1_wins_in_20: (a.bat1_wins_in_20 || 0) + (b.bat1_wins_in_20 || 0),
              bat2_wins_in_20: (a.bat2_wins_in_20 || 0) + (b.bat2_wins_in_20 || 0) };
    ["first_innings_total", "match_total", "match_fours", "match_sixes", "bat1_win_runs", "bat2_win_wkts",
     "bat2_win_balls"].forEach(function (k) { o[k] = hmerge(a[k] || [], b[k] || []); });
    if (a.by_bat_first || b.by_bat_first) {
      o.by_bat_first = {};
      ["A", "B"].forEach(function (k) {
        var x = (a.by_bat_first || {})[k], y = (b.by_bat_first || {})[k];
        if (x && y) o.by_bat_first[k] = mergeRaw(x, y); else if (x || y) o.by_bat_first[k] = x || y;
      });
    }
    return o;
  }

  function hstats(h) {
    var n = 0, s = 0, i;
    for (i = 0; i < h.length; i++) { n += h[i]; s += i * h[i]; }
    var q = function (pq) {
      var target = pq / 100 * (n - 1), acc = 0;
      for (var v = 0; v < h.length; v++) { acc += h[v]; if (acc > target) return v; }
      return h.length - 1;
    };
    var ge = function (t) { var c = 0; for (var v = t; v < h.length; v++) c += h[v]; return n ? c / n : 0; };
    return { n: n, mean: n ? s / n : 0, q: q, ge: ge, pmf: h.map(function (c) { return n ? c / n : 0; }) };
  }

  /** Convenience: summary numbers from (pooled) raw counts. Quantiles are the lower order statistic. */
  function summarizeRaw(raw) {
    var out = { n: raw.n, p_win_A: raw.A.wins / raw.n, p_tie: raw.ties / raw.n,
                first_innings_total: hstats(raw.first_innings_total).mean, match_total: hstats(raw.match_total).mean };
    ["A", "B"].forEach(function (side) {
      var T = raw[side], st = hstats(T.total), o = { total_mean: st.mean, total_q: [5, 25, 50, 75, 95].map(st.q),
        pp_mean: hstats(T.pp).mean, sixes_mean: hstats(T.sixes).mean, fours_mean: hstats(T.fours).mean,
        fow1_mean: hstats(T.fow1).mean, wkts_mean: hstats(T.wkts).mean,
        p_win_bat1: T.bat1.n ? T.bat1.wins / T.bat1.n : null, p_win_bat2: T.bat2.n ? T.bat2.wins / T.bat2.n : null,
        players: {} };
      Object.keys(T.players).forEach(function (pid) {
        var p = T.players[pid], d = {};
        if (p.n_bat) {
          var r = hstats(p.runs);
          d.runs_mean = r.mean; d.p_runs = {}; [10, 20, 30, 40, 50, 75, 100].forEach(function (t) { d.p_runs[String(t)] = r.ge(t); });
          d.balls_mean = hstats(p.balls).mean; d.fours_mean = hstats(p.fours).mean; d.sixes_mean = hstats(p.sixes).mean;
          d.p_bat = p.batted / p.n_bat; d.p_out = p.out / p.n_bat; d.p_duck = p.duck / p.n_bat; d.p_top_bat = p.top_bat / p.n_bat;
        }
        if (p.n_bowl) {
          var w = hstats(p.wkts), c = hstats(p.conceded);
          d.wkts_mean = w.mean; d.p_wkts = {}; [1, 2, 3, 4, 5].forEach(function (t) { d.p_wkts[String(t)] = w.ge(t); });
          d.conceded_mean = c.mean; d.overs_mean = p.legal_balls / p.n_bowl / 6;
          d.econ = p.legal_balls ? c.mean * p.n_bowl / p.legal_balls * 6 : null; d.p_top_bowl = p.top_bowl / p.n_bowl;
        }
        o.players[pid] = d;
      });
      out[side] = o;
    });
    return out;
  }

  return { prepare: prepare, simMatch: simMatch, simInnings: simInnings, bowlingSchedule: bowlingSchedule, captainOf: captainOf, captainScore: captainScore, nextOf: nextOf, nextScore: nextScore, comers: comers, nextMan: nextMan,
           makeRng: makeRng, summarize: summarize,
           simMatchRaw: simMatchRaw, mergeRaw: mergeRaw, summarizeRaw: summarizeRaw };
});
