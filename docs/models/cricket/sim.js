/*
 * Ball-by-ball Monte Carlo engine for ODIs and Tests (browser worker + node, no DOM).
 *
 *   const P = CricketSim.prepare(simParamsJson);            // docs/models/<odi|test>/data/sim_params.json
 *   const raw = CricketSim.simMatchRaw(P, teamA, teamB, opts);
 *   const out = CricketSim.summarizeRaw(raw);
 *
 * team = { name, order: [11 player ids],
 *          plan: ODI  [{id, pp, mid, death}]  whole overs per phase (1-10, 11-40, 41-50), 50 in total, 10 a bowler; with
 *                       sim_params.captain usual overs, in decimals, each phase scaled to its 10, 30 or 10
 *                Test [{id, nb, mid, old}]    share of the overs with the new ball (ball 1-20 overs old), middle
 *                                             (21-55) and old ball (56-80); any positive numbers
 *          roles: {id: {bat: 'open'|'top'|'middle'|'lower'|'nine'|'tail'|'eleven', bowl: 'pace_front'|...}}  optional, for ids the
 *                                             model has no rating for (they get the role prior plus the team term) }
 * opts = { venue, country, home: 'A'|'B'|null, batFirst: 'A'|'B'|null (null = half the sims each way),
 *          conditions: {pitch, dew}, n, seed,
 *          overs: fixed overs available in the Test (default: drawn per sim from the host country's curve),
 *          oversAdj: overs added to (or, negative, taken from) each drawn value,
 *          availQ: equally likely overs-available values for this match that replace the host country's curve
 *                  (what a weather feed would supply; oversAdj still applies, overs still wins),
 *          teamAdj: {A: [s, w], B: [s, w]} fixed shift on the shock axes (scoring, wicket; log-odds) added to every
 *                  innings the side bats, e.g. its batting strength offset minus the bowling side's,
 *          homeScale: multiplier on the home-advantage terms (default 1),
 *          night: true for a day-night match (used when sim_params.night is there),
 *          diag: true to return per-innings records in raw.diag (diagnostics; costs memory) }
 * sim_params.sub_unrated (optional): {pace: subtype key, spin: subtype key} for bowlers without a rating and
 * without roles[id].sub (default: the fit's unknown types pace_U / spin_U, whose terms are near zero).
 * team.roles[id].sub (optional): a bowler's known subtype (pace_R, OB, ...), used when he has no rating.
 * team.roles[id].own (optional): {bat, bowl}, the worth of a man's own age and records in other cricket, used when he has no
 * rating; it takes the place of the average newcomer's (sim_params.newcomer) inside the priors.
 * sim_params.night {all, spin} and sim_params.own {edge, edge_spin, asia: [countries]} (optional): terms of a day-night match,
 * and of a side in its own kind of conditions (Asia for Asian sides, elsewhere for the others) against one that is not.
 * sim_params.since, pair, farm, had, mark, fresh and stumps (optional, flat tables of 11 a row; since_edges, since_end, mark_edges):
 * terms of the deliveries after a wicket, of who bats with whom in the lower order, of the ball of the over, of a batter's own score
 * (he plays for fifty and a hundred), of a bowler's first over, and of the end and the start of a day's play.
 * sim_params.free_hit and last_ball (optional, ODIs): terms of a free hit and of the last ball of a full first innings.
 * sim_params.next (optional): {weights: {term: weight}, of, usual}, who comes in at the fall of a wicket, from each man's usual place and time of
 * coming in, how he bats and the state of the innings (models/intl/nextin.py). Without it the men come in as the order lists them.
 * sim_params.captain (optional): {term: weight}, the captain's choice of bowler over by over, from every man's usual overs (the plan), what he
 * has bowled so far and how it went (models/intl/captain.py). Without it an ODI's overs are one fixed list, and a Test's come from the
 * plan and the usual length of a spell. A side's own list (bowl.schedule) is kept as it is.
 * sim_params.swings (optional): {match, side, inn, bat, bowl}, how much a match, a side's batting in it, an innings, a man's innings
 * with the bat and his bowling in an innings differ from what the tables expect. Each is a list of 11-vectors of log-odds; a draw is
 * their sum, every vector times a standard normal of its own. The tables must then be those of a fit that had these swings. `late`, if
 * given, stands in for `inn` from the third innings on: late in a Test a side attacks or shuts up shop, and runs and wickets rise together.
 * `stage`, `short` and `spell`, if given, are swings that pass: a new one for every sim_params.stage_overs overs of an innings, for every
 * sim_params.short_overs overs, and for every spell a bowler begins (he is back in the same spell if he last bowled within
 * sim_params.spell_gap overs); `late_stage` stands in for `stage` from the third innings on.
 * Every opts key, sim_params.shock.L_side, sub_unrated, night, own, free_hit, last_ball and swings are optional: left out, the output
 * is bit-identical for the same seed.
 *
 * Per-ball probabilities are a softmax over 11 outcome classes. The logits are the sum of the exported
 * tables: match situation, settling, environment (year, host country, season, ground), bowling type, bowler,
 * batter, home advantage, the match's pitch shock and any user conditions. ODIs add chase pressure. Tests add
 * pitch wear, the batting side's position (score, lead, target, time left), spell length and tail batting,
 * plus models for declarations, the follow-on and the overs the weather leaves.
 *
 * This is the only simulator for these formats: the site build runs this file under node (models/intl/sim_cli.js),
 * so published numbers and the in-browser numbers come from one implementation.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.CricketSim = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  var NC = 11, WIDE = 0, NOBALL = 1, BYES = 2, WICKET = 3, RUNOUT = 4, R0 = 5;
  var BAT_RUNS = [0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6];
  var MAX_SPELL = 25, NBAT = 11;
  var ZERO = new Array(NC).fill(0);

  // ---------------------------------------------------------------- RNG (sfc32) + normal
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
  function gauss(rng) {
    var u = 0;
    while (u === 0) u = rng();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rng());
  }

  // ---------------------------------------------------------------- params
  function f64(a) { return a ? Float64Array.from(a) : null; }
  function prepare(raw) {
    var P = { raw: raw, fmt: raw.fmt, isTest: raw.fmt === 'test' };
    P.nInn = raw.n_inn; P.nOvb = raw.n_ovb; P.maxOvers = raw.max_overs; P.cap = raw.max_bowler_overs;
    P.base = f64(raw.base); P.ipw = f64(raw.ipw); P.bf = f64(raw.bf);
    P.nBf = raw.bf_edges.length; P.bfEdges = raw.bf_edges; P.earlyBf = raw.early_bf; P.overEdges = raw.over_edges;
    P.ex = {};
    ['wide_runs', 'nb_bat', 'bye_runs', 'runout_runs'].forEach(function (k) {
      var d = raw.extras[k], s = 0, acc = 0, cp = [];
      d.p.forEach(function (x) { s += x; });
      d.p.forEach(function (x) { acc += x / s; cp.push(acc); });
      P.ex[k] = { v: d.v, cp: cp };
    });
    P.qRoStriker = raw.extras.runout_striker;
    P.lost = raw.extras.lost ? { 0: raw.extras.lost.wide, 1: raw.extras.lost.noball } : null;   // optional: [stumped, run out] off a wide, off a no-ball
    P.strike = raw.extras.strike || null;    // optional: the chance that the new man faces the next ball, since the batters may have crossed
    var sh = raw.shock || {};
    P.dirR = sh.dir_r || ZERO; P.dirW = sh.dir_w || ZERO;
    P.Lm = sh.L_match || [[0, 0], [0, 0]]; P.Li = sh.L_inn || [[0, 0], [0, 0]];
    // batting-side shock (optional): one draw per side per match. Absent or all zero, no extra random numbers are drawn.
    var Ls = sh.L_side;
    P.Ls = Ls && (Ls[0][0] || Ls[1][0] || Ls[1][1]) ? Ls : null;
    P.sw = null;
    if (raw.swings) {
      P.sw = {};
      ['match', 'side', 'inn', 'bat', 'bowl'].concat(['late', 'stage', 'late_stage', 'short', 'spell', 'bat_doubt', 'bowl_doubt'].filter(function (k) { return raw.swings[k]; })).forEach(function (k) {
        var a = raw.swings[k] || [];
        P.sw[k] = { n: a.length, v: Float64Array.from([].concat.apply([], a)) };
      });
      [['stage', 'stage_overs'], ['short', 'short_overs'], ['spell', 'spell_gap']].forEach(function (k) {
        if (P.sw[k[0]] && !(raw[k[1]] > 0)) throw new Error('sim_params: the swing "' + k[0] + '" needs ' + k[1]);
      });
    }
    // optional tables: the deliveries after a wicket, who is in with whom in the lower order, the ball of the over, a man's own score,
    // a bowler's first over, the end and the start of a day; Tests: the third innings' lead by the time left, the first innings by what the
    // winner of the toss chose; ODIs: spin by five overs
    ['since', 'pair', 'farm', 'had', 'mark', 'fresh', 'stumps', 'setup', 'toss', 'toss2', 'spin_ov'].forEach(function (k) { P[k] = f64(raw[k]); });
    P.captain = captainOf(raw.captain, P.isTest); P.next = nextOf(raw.next, P.isTest);
    if (P.isTest) {
      ['mo', 'mo_spin', 'pos12', 'lead3', 'need4', 'rr4', 'spell', 'tail'].forEach(function (k) { P[k] = f64(raw[k]); });
      P.flow = raw.flow; P.declare = declareOf(raw.flow.declare);
      P.haz = { pace: raw.flow.spell_hazard.pace, spin: raw.flow.spell_hazard.spin };
      P.meanSpell = {};
      ['pace', 'spin'].forEach(function (t) {  // expected spell length under the hazard curve
        var s = 0, surv = 1, h = P.haz[t];
        for (var k = 0; k < 60; k++) { s += surv; surv *= 1 - h[Math.min(k, h.length - 1)]; }
        P.meanSpell[t] = s;
      });
    } else {
      P.chase = f64(raw.chase); P.chaseW = f64(raw.chase_w); P.nRrr = raw.n_rrr; P.rrrEdges = raw.rrr_edges;
      P.freeHit = f64(raw.free_hit); P.lastBall = f64(raw.last_ball);
    }
    return P;
  }
  function draw(d, u) {
    for (var i = 0; i < d.cp.length; i++) if (u < d.cp[i]) return d.v[i];
    return d.v[d.v.length - 1];
  }
  /** number of interior edges <= x */
  function bk(edges, x) { var k = 0; for (var i = 0; i < edges.length; i++) if (x >= edges[i]) k = i + 1; return k; }
  /** bucket for lower-edge lists that start at 0 */
  function bl(edges, x) { var k = 0; for (var i = 1; i < edges.length; i++) if (x >= edges[i]) k = i; return k; }
  function phaseOf(P, o) {
    if (!P.isTest) return o < 10 ? 0 : (o < 40 ? 1 : 2);
    var age = o % 80;
    return age < 20 ? 0 : (age < 55 ? 1 : 2);
  }

  // ---------------------------------------------------------------- who comes in next (sim_params.next)
  var NEXT = ['nth1', 'nth2', 'nth3', 'nth4', 'nth5', 'nth_more', 'gap1', 'gap2', 'gap3', 'gap_o', 'gap_wk', 'hit', 'hit_o', 'hit_wk', 'hold', 'hold_o', 'hold_wk', 'hold2',
              'opp', 'opp_early', 'soon', 'late', 'late2', 'came', 'came_o', 'came_wk', 'up_first', 'up_five', 'up_due', 'up_loose'], EVE = ['eve1', 'eve2', 'eve3', 'eve_wk'];
  var EVENINGS = [[76, 88], [165, 177], [240, 268]], TAIL = 7.5;       // nextin.py: overs of a Test near the end of a day; usual places of the bowlers
  function nextOf(raw, isTest) {
    if (!raw) return null;
    var names = isTest ? NEXT.concat(EVE) : NEXT, w = {};
    Object.keys(raw.weights).forEach(function (n) { if (names.indexOf(n) < 0) throw new Error('unknown term in sim_params.next: ' + n); });
    names.forEach(function (n) { w[n] = raw.weights[n] || 0; });
    return { w: w, of: raw.of, usual: raw.usual };
  }
  /** What the choice goes by for the men of an order (models/intl/nextin.py `down`). How a man bats is his own. A usual place, the time that goes with it
      and how loose it is belong to the place in the order, so a man who is moved takes those of his new place. bt: the men's ratings, whose `next` is
      [hitting, holding, usual place, usual time, how far his places lie apart]; one without it has what an average side's man there has */
  function comers(P, bt) {
    var own = bt.map(function (b, i) { var u = P.next.usual[i]; return b.next || [u[3], u[4], u[0], u[1], u[2]]; }), spot = own.slice().sort(function (a, b) { return a[2] - b[2]; });
    var col = function (x, k) { return x.map(function (q) { return q[k]; }); };
    return { place: col(spot, 2), came: col(spot, 3), loose: col(spot, 4), hit: col(own, 0), hold: col(own, 1), left: bt.map(function (b) { return b.hand === 'L'; }), s: new Float64Array(bt.length) };
  }
  /** The score of man k. nth: men yet to bat who are due before him; due: the first of them; o: share of the innings gone; wk: wickets down;
      opp: his hand is not that of the man still in; eve: the evening it is, from 1, or 0. Mirrors `terms` in models/intl/nextin.py. */
  function nextScore(w, D, k, nth, due, o, wk, opp, eve) {
    var gap = D.place[k] - D.place[due], near = Math.min(gap, 3), came = D.came[k], h = D.hit[k], d = D.hold[k], late = Math.max(o - came, 0);
    var s = (nth === 0 ? 0 : (nth === 1 ? w.nth1 : (nth === 2 ? w.nth2 : (nth === 3 ? w.nth3 : (nth === 4 ? w.nth4 : w.nth5))))) + w.nth_more * Math.max(nth - 5, 0)
      + w.gap1 * Math.min(gap, 1) + w.gap2 * Math.min(Math.max(gap - 1, 0), 2) + w.gap3 * Math.min(Math.max(gap - 3, 0), 5) + near * (w.gap_o * o + w.gap_wk * wk)
      + h * (w.hit + w.hit_o * o + w.hit_wk * wk) + d * (w.hold + w.hold_o * o + w.hold_wk * wk + w.hold2 * d) + (opp ? w.opp + (o < 0.6 ? w.opp_early : 0) : 0)
      + w.soon * Math.max(came - o, 0) + late * (w.late + w.late2 * late) + came * (w.came + w.came_o * o + w.came_wk * wk);
    if (nth) s += (wk === 1 ? w.up_first : 0) + (wk >= 5 ? w.up_five : 0) + w.up_due * D.loose[due] + w.up_loose * D.loose[k];      // ahead of the man who is due
    if (eve && D.place[k] >= TAIL) s += w['eve' + eve] + w.eve_wk * wk;
    return s;
  }
  /** Who comes in when wicket wk falls with `legal` balls of the innings and `clock` overs of the match gone; `mate` is still in, `batted` marks who has been. */
  function nextMan(P, rng, D, batted, legal, wk, mate, clock) {
    var n = D.s.length, nth = 0, due = 0, top = -Infinity, all = 0, only = -1, o = Math.min(legal / P.next.of, 1), eve = 0, k, u;
    if (P.isTest) for (k = 0; k < 3; k++) if (clock >= EVENINGS[k][0] && clock < EVENINGS[k][1]) eve = k + 1;
    for (k = 0; k < n; k++) {
      if (batted[k]) continue;
      if (!nth) due = k;
      D.s[k] = nextScore(P.next.w, D, k, nth, due, o, wk, D.left[k] !== D.left[mate], eve);
      if (D.s[k] > top) top = D.s[k];
      nth++; only = k;
    }
    if (nth < 2) return only;
    for (k = 0; k < n; k++) if (!batted[k]) all += D.s[k] = Math.exp(D.s[k] - top);
    u = rng() * all;
    for (k = 0; k < n; k++) if (!batted[k]) { u -= D.s[k]; if (u < 0) return k; }
    return only;
  }

  // ---------------------------------------------------------------- the captain's choice of bowler (sim_params.captain)
  var CAPTAIN = {
    both: ['share0', 'share1', 'share2', 'cont0', 'cont1', 'cont2', 'back0', 'back1', 'back2', 'new_late', 'share_new', 'share_new_late', 'usual_new', 'usual_new_late',
           'usual_cont', 'usual_cont_late', 'usual_back', 'usual_back_late', 'opens', 'opens_usual', 'spin_new', 'wickets_cont', 'wickets_back',
           'struck', 'dear_cont', 'dear_back', 'hit', 'fell_cont', 'fell_new', 'off', 'off_left1', 'off_left2', 'leg_left1', 'leg_left2'],
    odi: ['left', 'spell2', 'spell3', 'spell4', 'spell5', 'spell6', 'spell7', 'used_share', 'to_come', 'must', 'few_0', 'few_10', 'few_20', 'few_30', 'few_40', 'rest_end',
          'last_overs', 'kept25', 'kept35', 'kept40', 'kept45', 'first_change', 'spinner_opens', 'spin_new_later', 'part_timer', 'hold_two', 'two_left', 'one_left', 'spin_stays_late',
          'spin_from0', 'spin_from10', 'spin_from15', 'spin_from30', 'spin_from40', 'spin_from45', 'spin_from48', 'pace_saved30', 'pace_saved35', 'pace_saved40'],
    test: ['pace_spell2', 'pace_spell3', 'pace_spell4', 'pace_spell5', 'pace_spell6', 'pace_spell7', 'spin_cont0', 'spin_cont1', 'spin_cont2', 'spin_spell2',
           'spin_spell4', 'spin_spell6', 'spin_spell11', 'rest', 'spin_rest', 'other_end', 'spin_other_end', 'spin_new_late', 'ball_stays', 'ball_spin',
           'opens_spin', 'load', 'load_later', 'used', 'spin_fourth', 'spin_cont_fourth', 'spin_wear', 'ball_fresh', 'ball_tired', 'spin_from0', 'spin_from5',
           'spin_from10', 'spin_from20', 'spin_from35', 'spin_from55', 'load0', 'load1', 'ball_opener', 'ball_opener_log', 'ball_waits', 'hit_back']
  };
  var STAGES = { odi: [0, 10, 15, 30, 40, 45, 48], test: [0, 5, 10, 20, 35, 55] };   // how much a spinner is wanted, by the over (Tests: the ball's age)
  var TURN = { OB: 1, SLW: 1, LB: 2, SLA: 2 };                                       // turns in to a right-hander, or away from him
  // from this over on, the numbers of overs bowled that make a difference (captain.py STEPS, FEW, MAIN); a term's name holds both: used4_35
  var STEPS = { odi: { 8: [3, 4, 5, 6], 15: [3, 4, 5, 6, 7], 20: [3, 4, 5, 6, 7], 25: [3, 4, 5, 6, 7, 8], 30: [3, 4, 5, 6, 7, 8], 35: [4, 5, 6, 7, 8, 9], 40: [4, 5, 6, 7, 8, 9], 45: [6, 7, 8, 9] },
                test: { 10: [1, 3, 5, 7, 10], 20: [3, 5, 7, 10, 14, 18], 35: [5, 7, 10, 14, 18, 24], 55: [7, 10, 14, 18, 24], 80: [10, 14, 18, 24], 100: [10, 14, 18, 24] } };
  var RESTS = [5, 7, 10, 14, 18, 23, 31, 46], DAY = { 2: 5, 20: 26, 30: 40, 40: 60 };   // captain.py: overs of rest that make a difference; first overs on a first day
  var FEW = { 15: [1, 3, 5], 25: [1, 3, 5], 35: [1, 3, 5] }, MAIN = 7;
  function stepNames(name, table) {
    var out = [];
    Object.keys(table).forEach(function (a) { table[a].forEach(function (k) { out.push(name + k + '_' + a); }); });
    return out;
  }
  /** What a table of steps adds up to, by the over and the overs he has bowled (`stepAt`). */
  function stepTable(g, name, table) {
    var from = Object.keys(table).map(Number), last = from[from.length - 1], n = 1, v = [];
    from.forEach(function (a) { table[a].forEach(function (k) { n = Math.max(n, k + 1); }); });
    for (var o = 0; o <= last; o++) {
      var a = from.filter(function (x) { return x <= o; }).pop(), s = 0;
      for (var used = 0; used < n; used++) { if (a !== undefined && table[a].indexOf(used) >= 0) s += g[name + used + '_' + a]; v.push(s); }
    }
    return { last: last, n: n, v: v };
  }
  function stepAt(T, o, used) { return T.v[(o < T.last ? o : T.last) * T.n + (used < T.n ? used : T.n - 1)]; }
  CAPTAIN.odi = CAPTAIN.odi.concat(stepNames('used', STEPS.odi), stepNames('late', STEPS.odi), stepNames('few', FEW));
  CAPTAIN.test = CAPTAIN.test.concat(stepNames('pace_used', STEPS.test), stepNames('spin_used', STEPS.test), stepNames('opener_used', STEPS.test),
    RESTS.map(function (k) { return 'pace_rest' + k; }), RESTS.map(function (k) { return 'spin_rest' + k; }), Object.keys(DAY).map(function (a) { return 'day_new' + a; }));
  /** The weights by name, nothing for one that is not given; refuses a name it does not know. */
  function captainOf(raw, isTest) {
    if (!raw) return null;
    var names = CAPTAIN.both.concat(isTest ? CAPTAIN.test : CAPTAIN.odi), g = {};
    names.forEach(function (n) { g[n] = +raw[n] || 0; });
    Object.keys(raw).forEach(function (n) { if (names.indexOf(n) < 0) throw new Error('unknown term in sim_params.captain: ' + n); });
    g.share = [g.share0, g.share1, g.share2]; g.cont = [g.cont0, g.cont1, g.cont2]; g.back = [g.back0, g.back1, g.back2];
    g.turn = [[0, 0, 0], [g.off, g.off + g.off_left1, g.off + g.off_left2], [0, g.leg_left1, g.leg_left2]];   // by his turn and the left-handers at the crease
    var from = isTest ? STAGES.test : STAGES.odi, v = 0; g.spin_at = [];
    for (var a = 0; a < 80; a++) { if (from.indexOf(a) >= 0) v = g['spin_from' + a]; g.spin_at.push(v); }
    if (isTest) {
      var pace = [0], turn = [0], k;   // what staying on for one more over is worth after a spell of so many
      for (k = 1; k <= 30; k++) {
        pace.push(pace[k - 1] + (k >= 2 && k <= 7 ? g['pace_spell' + k] : 0));
        turn.push(turn[k - 1] + (k === 2 || k === 4 || k === 6 || k === 11 ? g['spin_spell' + k] : 0));
      }
      g.pace_spell = pace; g.spin_spell = turn; g.spin_cont = [g.spin_cont0, g.spin_cont1, g.spin_cont2];
      g.pace_used = stepTable(g, 'pace_used', STEPS.test); g.spin_used = stepTable(g, 'spin_used', STEPS.test); g.opener_used = stepTable(g, 'opener_used', STEPS.test);
      g.pace_rest = [0]; g.spin_rest_at = [0]; g.day_new = [];
      for (k = 1; k <= 46; k++) {
        g.pace_rest.push(g.pace_rest[k - 1] + (RESTS.indexOf(k) >= 0 ? g['pace_rest' + k] : 0));
        g.spin_rest_at.push(g.spin_rest_at[k - 1] + (RESTS.indexOf(k) >= 0 ? g['spin_rest' + k] : 0));
      }
      for (k = 0; k < 60; k++) g.day_new.push(Object.keys(DAY).reduce(function (s, a) { return s + (k >= +a && k < DAY[a] ? g['day_new' + a] : 0); }, 0));
    } else {
      g.used_at = stepTable(g, 'used', STEPS.odi); g.late_at = stepTable(g, 'late', STEPS.odi); g.few_at = stepTable(g, 'few', FEW);
      g.few_by = [g.few_0, g.few_10, g.few_20, g.few_30, g.few_40]; g.spell_at = [0, 0];
      for (var L = 2; L <= 7; L++) g.spell_at.push(g.spell_at[L - 1] + g['spell' + L]);
    }
    return g;
  }
  /** A candidate's score. f: {sh, sh0, sh2: his shares of the usual overs in this phase, the first and the last; tot: his usual overs a match (Tests: his
      share of all overs); used, gap, L: overs bowled, overs since his last (99: none yet), length of the spell that was in; wk, conc: his figures;
      lw, lc: those of his last over; spin; turn: 1 in to a right-hander, 2 away from him, 0 pace; and the same for all: o: the over (from 0), inn, rr: runs
      an over so far, wt: wickets down, fell: did one fall in the over before this, clock: overs of the match so far, lefts: left-handers at the
      crease}. Mirrors `terms` in models/intl/captain.py. */
  function captainScore(isTest, g, f) {
    var o = f.o, isNew = f.used === 0, spin = f.spin > 0, dear = isNew ? 0 : f.conc - f.used * f.rr, lsh = Math.log(f.sh + 0.01), s, ph, cont, back, late, usual;
    if (!isTest) {
      ph = o < 10 ? 0 : (o < 40 ? 1 : 2); cont = f.gap === 2; back = !isNew && !cont;
      late = (o - 10) / 40; usual = Math.log(Math.min(Math.max(f.tot, 0.1), 10));
      var due = Math.min(f.tot, 10) - f.used, few = Math.max(MAIN - f.tot, 0) / 3;
      s = g.left * due / (50 - o) * 5 + g.used_share * f.used / (o + 1) + stepAt(g.used_at, o, f.used) + stepAt(g.late_at, o, f.used) * f.sh2;
      s += (stepAt(g.few_at, o, f.used) + g.few_by[Math.floor(o / 10)]) * few;
      if (cont) s += g.spell_at[Math.min(f.L, 7)];
      if (o >= 20) s += g.to_come * Math.min(Math.max(due, -2), 6);
      if (o >= 30 && o % 2 === 1 && 10 - f.used > (49 - o) / 2) s += g.must;
      if (o <= 1 && spin) s += g.spinner_opens * Math.log(f.sh0 + 0.01);
      if (o >= 40 && back) s += g.rest_end * f.sh2;
      if (o >= 47) s += g.last_overs * f.sh2;
      if (!cont) s += f.sh2 * (o >= 45 ? g.kept45 : (o >= 40 ? g.kept40 : (o >= 35 ? g.kept35 : (o >= 25 && o < 30 ? g.kept25 : 0))));
      if (isNew) s += (o < 10 ? g.first_change * o / 10 : 0) + (spin ? (o < 10 ? g.spin_new : g.spin_new_later) : 0);
      if (f.tot < 4) s += g.part_timer * (f.wt - o / 8) / 3;
      if (f.used === 8) s += o >= 35 && o < 42 ? g.hold_two : (o === 46 || o === 47 ? g.two_left : 0);
      if (f.used === 9 && o >= 48) s += g.one_left;
      if (o >= 30 && o < 45 && !spin) s += (o < 35 ? g.pace_saved30 : (o < 40 ? g.pace_saved35 : g.pace_saved40)) * f.used / 5;
      if (spin) s += g.spin_at[o] + (cont && o >= 45 ? g.spin_stays_late : 0);
      dear = Math.min(Math.max(dear, -20), 30) / 10;
    } else {
      var age = o % 80, ball = o >= 80 && age < 2, load = f.used / (o + 1) - f.tot, L = Math.min(f.L, 30), rest;
      ph = age < 20 ? 0 : (age < 55 ? 1 : 2); cont = f.gap === 2 && !ball; back = !isNew && !cont;
      late = Math.log((o + 1) / 20); usual = Math.log(Math.max(f.tot, 0.002));
      s = (g.load + (o >= 20 ? g.load_later : 0) + (age < 20 ? g.load0 : (age < 55 ? g.load1 : 0))) * load + g.used * Math.min(f.used, 40) / 10;
      s += spin ? stepAt(g.spin_used, o, f.used) : stepAt(g.pace_used, o, f.used) + stepAt(g.opener_used, o, f.used) * f.sh0;
      if (o >= 60 && age >= 70 && !spin) s += g.ball_waits * f.sh0;
      if (isNew && f.inn === 1 && o < 60) s += g.day_new[o];
      if (cont) s += spin ? g.spin_cont[ph] + g.spin_spell[L] + (f.inn === 4 ? g.spin_cont_fourth : 0) : g.pace_spell[L];
      if (back) { rest = Math.log(Math.min(f.gap, 60) / 10); s += g.rest * rest + (spin ? g.spin_rest * rest : 0) + (f.gap === 3 ? g.other_end + (spin ? g.spin_other_end : 0) : 0)
        + (spin ? g.spin_rest_at : g.pace_rest)[Math.min(f.gap, 46)] + g.hit_back * Math.min(f.lc, 16) / 10; }
      if (isNew && spin) s += g.spin_new + g.spin_new_late * late;
      if (ball) s += (f.gap === 2 ? g.ball_stays + (spin ? 0 : (f.L <= 1 ? g.ball_fresh : (f.L >= 3 ? g.ball_tired : 0))) : 0) + (spin ? g.ball_spin : 0) + g.ball_opener * f.sh0 + g.ball_opener_log * Math.log(f.sh0 + 0.01);
      if (spin) s += (o <= 1 ? g.opens_spin : 0) + (f.inn === 4 ? g.spin_fourth : 0) + g.spin_wear * f.clock / 450 + g.spin_at[age];
      dear = Math.min(Math.max(dear, -40), 40) / 10;
    }
    if (isNew) s += g.new_late * late + (g.share_new + g.share_new_late * late) * lsh + (g.usual_new + g.usual_new_late * late) * usual;
    else s += cont ? (g.usual_cont + g.usual_cont_late * late) * usual : (g.usual_back + g.usual_back_late * late) * usual;
    s += g.share[ph] * lsh + (o <= 1 ? g.opens * Math.log(f.sh0 + 0.01) + g.opens_usual * usual : 0) + g.turn[f.turn][f.lefts];
    var most = isTest ? 6 : 4;
    if (cont) s += g.cont[ph] + g.wickets_cont * Math.min(f.wk, most) + g.struck * Math.min(f.lw, 2) + g.dear_cont * dear + g.hit * Math.min(f.lc, isTest ? 16 : 20) / 10 + (f.fell ? g.fell_cont : 0);
    if (back) s += g.back[ph] + g.wickets_back * Math.min(f.wk, most) + g.dear_back * dear;
    if (isNew && f.fell) s += g.fell_new;
    return s;
  }
  /** Can the men finish an innings with `left` overs to come after j's, nobody bowling two in a row or more than his cap? */
  function enough(used, nw, j, cap, left) {
    var s = 0;
    for (var k = 0; k < nw; k++) s += Math.min(cap - used[k] - (k === j ? 1 : 0), k === j ? Math.floor(left / 2) : Math.floor((left + 1) / 2));
    return s >= left;
  }
  var FACT = { sh: 0, sh0: 0, sh2: 0, tot: 0, used: 0, gap: 0, L: 0, wk: 0, conc: 0, lw: 0, lc: 0, spin: 0, turn: 0, o: 0, inn: 0, rr: 0, wt: 0, fell: 0, clock: 0, lefts: 0 };
  /** Who bowls over o. T: the overs so far {used, seen, L, lw, lc by man; prev: the last over's bowler; fell}; lefts: left-handers at the crease. */
  function nextBowler(P, S, rng, I, T, o, inn, score, wk, clock, lefts) {
    var f = FACT, nw = S.nw, ph = phaseOf(P, o), cap = P.isTest ? 0 : P.cap, tot = 0, top = -1e9, j, u, acc = 0, best = -1;
    f.o = o; f.inn = inn; f.rr = score / Math.max(o, 1); f.wt = wk; f.fell = T.fell; f.clock = clock; f.lefts = lefts;
    for (j = 0; j < nw; j++) {
      T.u[j] = -1e9;
      if (j === T.prev || (cap && (T.used[j] >= cap || !enough(T.used, nw, j, cap, P.maxOvers - o - 1)))) continue;
      f.sh = S.share[ph][j]; f.sh0 = S.share[0][j]; f.sh2 = S.share[2][j]; f.tot = S.usual[j]; f.spin = S.spin[j]; f.turn = S.turn[j];
      f.used = T.used[j]; f.gap = T.used[j] ? o - T.seen[j] : 99; f.L = T.L[j]; f.wk = I.bWk[j]; f.conc = I.bRuns[j]; f.lw = T.lw[j]; f.lc = T.lc[j];
      T.u[j] = captainScore(P.isTest, P.captain, f);
      if (T.u[j] > top) top = T.u[j];
    }
    if (top <= -1e9) {   // too few men for the overs left: whoever has bowled least
      for (j = 0; j < nw; j++) if ((j !== T.prev || nw === 1) && (best < 0 || T.used[j] < T.used[best])) best = j;
      return best;
    }
    for (j = 0; j < nw; j++) { T.u[j] = T.u[j] <= -1e9 ? 0 : Math.exp(T.u[j] - top); tot += T.u[j]; }
    u = rng() * tot;
    for (j = 0; j < nw; j++) if (T.u[j] > 0) { acc += T.u[j]; best = j; if (u < acc) break; }
    return best;
  }
  function add(a, b, s) { if (b) for (var c = 0; c < NC; c++) a[c] += (s === undefined ? 1 : s) * b[c]; }

  /** out[at .. at + 10] <- one draw of a swing (or, with more = true, += ) */
  function swing(rng, s, out, at, more) {
    var c, k;
    if (!more) for (c = 0; c < NC; c++) out[at + c] = 0;
    for (k = 0; k < s.n; k++) { var g = gauss(rng); for (c = 0; c < NC; c++) out[at + c] += g * s.v[k * NC + c]; }
  }

  // ---------------------------------------------------------------- players
  var ROLE_ROW = { open: 0, top: 1, middle: 2, lower: 3, nine: 4, tail: 5, eleven: 6 }, OLDER = { nine: 'lower', eleven: 'tail' };   // the role an older export has
  /** Swap the average newcomer's age and records, inside a prior, for the man's own when they are known. */
  function ownTerms(P, v, team, id, side, role) {
    var o = team.roles && team.roles[id] && team.roles[id].own, m = P.raw.newcomer && P.raw.newcomer[side];
    if (!o || !o[side] || !m || !m[role]) return;
    add(v, o[side]); add(v, m[role], -1);
  }
  function batterOf(P, id, team) {
    var b = P.raw.batters[id];
    if (b) return b;
    var role = (team.roles && team.roles[id] && team.roles[id].bat) || 'middle';
    var pri = P.raw.batter_priors, v = (pri[role] || pri[OLDER[role]] || pri.middle).slice();
    ownTerms(P, v, team, id, 'bat', role);
    add(v, (P.raw.team_prior[team.name] || P.raw.team_prior.other || {}).bat);
    return { b: v, pp: ZERO, de: ZERO, sp: ZERO, ea: ZERO, aw: ZERO, hand: (team.roles && team.roles[id] && team.roles[id].hand) || 'R', tl: ROLE_ROW[role] >= 3 ? 1 : 0, ro: ROLE_ROW[role] || 0 };
  }
  function bowlerOf(P, id, team) {
    var w = P.raw.bowlers[id];
    if (w) return w;
    var role = (team.roles && team.roles[id] && team.roles[id].bowl) || 'pace_part';
    var v = (P.raw.bowler_priors[role] || P.raw.bowler_priors.pace_part).slice();
    ownTerms(P, v, team, id, 'bowl', role);
    add(v, (P.raw.team_prior[team.name] || P.raw.team_prior.other || {}).bowl);
    var spin = role.indexOf('spin') === 0 ? 1 : 0;
    // bowling subtype: the role's own if given and known, else sim_params.sub_unrated (optional), else the unknown type
    var sub = spin ? 'spin_U' : 'pace_U', su = P.raw.sub_unrated, rs = team.roles && team.roles[id] && team.roles[id].sub;
    if (rs && P.raw.sub[rs]) sub = rs;
    else if (su && su[spin ? 'spin' : 'pace'] && P.raw.sub[su[spin ? 'spin' : 'pace']]) sub = su[spin ? 'spin' : 'pace'];
    return { b: v, pp: ZERO, de: ZERO, lh: ZERO, aw: ZERO, sub: sub, spin: spin };
  }

  // ---------------------------------------------------------------- bowling plans
  /** ODI captain: whole overs per phase -> one bowler per over. Each over goes to the bowler with the most
      planned overs left in that phase who did not bowl the previous over, is under the cap, and whose choice
      leaves the remaining quotas bowlable without consecutive overs. */
  function bowlingSchedule(plan, nOvers, cap, bounds) {
    nOvers = nOvers || 50; cap = cap || 10; bounds = bounds || [10, 40];
    var nb = plan.length, i, j, k;
    var q = plan.map(function (p) { return [p.pp || 0, p.mid || 0, p.death || 0]; });
    var quota = q.map(function (x) { return Math.min(cap, Math.round(x[0] + x[1] + x[2])); });
    var sum = function (a) { var s = 0; for (var t = 0; t < a.length; t++) s += a[t]; return s; };
    if (sum(quota) < nOvers) {
      var order = q.map(function (x, t) { return [-(x[0] + x[1] + x[2]), t]; })
        .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; }).map(function (x) { return x[1]; });
      var it = 0;
      while (sum(quota) < nOvers && it < 2000) { j = order[it % nb]; if (quota[j] < cap) quota[j]++; it++; }
    }
    var used = new Array(nb).fill(0), phUsed = q.map(function () { return [0, 0, 0]; }), sched = [], last = -1;
    for (var o = 0; o < nOvers; o++) {
      var ph = o < bounds[0] ? 0 : (o < bounds[1] ? 1 : 2), R2 = nOvers - o - 1, best = -1, bestS = -1e9;
      for (j = 0; j < nb; j++) {
        if (j === last || used[j] >= quota[j]) continue;
        var tot = 0, ok = true;
        for (k = 0; k < nb && ok; k++) {
          var rem = quota[k] - used[k] - (k === j ? 1 : 0);
          tot += rem;
          if (rem > (k === j ? Math.floor(R2 / 2) : Math.floor((R2 + 1) / 2))) ok = false;
        }
        if (!ok || tot < R2) continue;
        var s = (q[j][ph] - phUsed[j][ph]) * 10 + (quota[j] - used[j]) * 0.1 - j * 1e-4;
        if (s > bestS) { best = j; bestS = s; }
      }
      if (best < 0) {
        var bu = 1e9;
        for (j = 0; j < nb; j++) if (j !== last && used[j] < bu) { bu = used[j]; best = j; }
        if (best < 0) best = 0;
      }
      sched.push(best);
      used[best]++; phUsed[best][ph]++; last = best;
    }
    return sched;
  }

  // ---------------------------------------------------------------- per-match static tables
  function conditionTerms(P, conditions) {
    var out = { all: new Array(NC).fill(0), pace: new Array(NC).fill(0), spin: new Array(NC).fill(0), inn: [] }, k;
    for (k = 0; k < 4; k++) out.inn.push(new Array(NC).fill(0));
    var tbl = P.raw.conditions || {};
    Object.keys(conditions || {}).forEach(function (g) {
      var t = (tbl[g] || {})[conditions[g]];
      if (!t) return;
      add(out.all, t.all); add(out.pace, t.pace); add(out.spin, t.spin);
      for (k = 0; k < 4; k++) add(out.inn[k], t['i' + (k + 1)]);
    });
    return out;
  }

  /** 1 when only the batting side is in its own kind of conditions (Asia for Asian sides, elsewhere for the others), -1 when only
      the bowling side is, else 0; 0 when the country is not known. */
  function ownEdge(own, bat, bowl, country) {
    if (!country || country === '_default') return 0;
    var asia = function (t) { return own.asia.indexOf(t) >= 0; }, at = asia(country);
    return (asia(bat) === at ? 1 : 0) - (asia(bowl) === at ? 1 : 0);
  }

  /** Static logits for every (batter, bowler, phase) of one side batting against the other's attack. */
  function buildSide(P, bat, bowl, C, batHome, bowlHome) {
    var order = bat.order.slice(0, NBAT), nb = order.length, i, j, p, c, hs = C.homeScale;
    var ids = [];
    bowl.plan.forEach(function (x) { if (ids.indexOf(x.id) < 0) ids.push(x.id); });
    var nw = ids.length, raw = P.raw, ha = raw.ha;
    var bt = order.map(function (id) { return batterOf(P, id, bat); });
    var bw = ids.map(function (id) { return bowlerOf(P, id, bowl); });
    var S = new Float64Array(nb * nw * 3 * NC), edge = batHome ? 1 : (bowlHome ? -1 : 0);
    // optional terms (absent: the arithmetic is unchanged): a day-night match, and a side in its own kind of conditions
    var night = C.night && raw.night ? raw.night : null, own = raw.own || null, oe = own ? ownEdge(own, bat.name, bowl.name, C.country) : 0;
    if (hs !== null) oe *= hs;
    for (i = 0; i < nb; i++) for (j = 0; j < nw; j++) {
      var b = bt[i], w = bw[j], spin = w.spin ? 1 : 0, lh = b.hand === 'L' ? 1 : 0;
      var sub = raw.sub[w.sub], subl = raw.sub_lhb[w.sub], ty = b.ty && b.ty[w.sub];
      for (p = 0; p < 3; p++) {
        var subph = raw.sub_phase[w.sub][p], eph = C.env.ph[p], off = ((i * nw + j) * 3 + p) * NC;
        for (c = 0; c < NC; c++) {
          var v = C.env.all[c] + eph[c] + C.V.base[c] + sub[c] + subph[c] + w.b[c] + b.b[c] + C.cond.all[c] +
            (p === 0 ? w.pp[c] + b.pp[c] : 0) + (p === 2 ? w.de[c] + b.de[c] : 0) +
            (bowlHome ? 0 : w.aw[c]) + (batHome ? 0 : b.aw[c]) +
            (ty ? ty[c] : 0) + lh * (subl[c] + w.lh[c]);
          // home advantage: Tests carry one signed edge (batting side at home +1, bowling side -1), ODIs a term each way
          // homeScale (opts) multiplies the home terms; when it is absent the arithmetic is exactly the original
          if (ha.edge) v += hs === null ? edge * (ha.edge[c] + (spin ? ha.edge_spin[c] : 0)) : hs * edge * (ha.edge[c] + (spin ? ha.edge_spin[c] : 0));
          else if (hs === null) v += (batHome ? ha.bat_home[c] + (spin ? ha.bat_home_spin[c] : 0) : 0) + (bowlHome ? ha.bowl_home[c] + (spin ? ha.bowl_home_spin[c] : 0) : 0);
          else v += hs * ((batHome ? ha.bat_home[c] + (spin ? ha.bat_home_spin[c] : 0) : 0) + (bowlHome ? ha.bowl_home[c] + (spin ? ha.bowl_home_spin[c] : 0) : 0));
          if (spin) v += C.env.spin[c] + C.V.spin[c] + b.sp[c] + C.cond.spin[c];
          else v += C.cond.pace[c];
          if (night) v += night.all[c] + (spin ? night.spin[c] : 0);
          if (oe) v += oe * (own.edge[c] + (spin ? own.edge_spin[c] : 0));
          S[off + c] = v;
        }
      }
    }
    var side = { order: order, ids: ids, nb: nb, nw: nw, S: S, ea: bt.map(function (x) { return x.ea; }),
                 tl: bt.map(function (x) { return x.tl ? 1 : 0; }),
                 // his place among recognised, eight, nine, ten, eleven (an export without roles: a tail-ender is a ten)
                 grp: bt.map(function (x) { return x.ro === undefined ? (x.tl ? 3 : 0) : Math.max(x.ro - 2, 0); }), spin: bw.map(function (x) { return x.spin ? 1 : 0; }),
                 come: P.next && !bat.kept ? comers(P, bt) : null };
    if (P.isTest) {
      // spell model: chance of being handed the ball = share of the phase's overs / expected spell length
      side.w = [0, 1, 2].map(function (ph) {
        var key = ['nb', 'mid', 'old'][ph];
        return bowl.plan.reduce(function (acc, x) {
          var k = ids.indexOf(x.id);
          acc[k] += Math.max(0, +x[key] || 0) / P.meanSpell[bw[k].spin ? 'spin' : 'pace'];
          return acc;
        }, new Array(nw).fill(0));
      });
    } else {
      var byId = {};
      bowl.plan.forEach(function (x) { byId[x.id] = x; });
      side.sched = bowl.schedule && bowl.schedule.length === P.maxOvers
        ? bowl.schedule.map(function (id) { return Math.max(0, ids.indexOf(id)); })
        : (P.captain ? null : bowlingSchedule(ids.map(function (id) { return byId[id]; }), P.maxOvers, P.cap));
    }
    if (P.captain) {   // what each man usually bowls: his share of every phase, and what that makes of fifty overs (Tests: of all)
      var use = [0, 1, 2].map(function (ph) {
        var key = (P.isTest ? ['nb', 'mid', 'old'] : ['pp', 'mid', 'death'])[ph], v = new Array(nw).fill(0);
        bowl.plan.forEach(function (x) { v[ids.indexOf(x.id)] += Math.max(0, +x[key] || 0); });
        return v;
      });
      side.share = use.map(function (v) { var s = 0; v.forEach(function (x) { s += x; }); return v.map(function (x) { return x / Math.max(s, 1e-9); }); });
      side.turn = bw.map(function (x) { return TURN[x.sub] || 0; }); side.left = bt.map(function (x) { return x.hand === 'L' ? 1 : 0; });
      side.usual = ids.map(function (id, k) { var s = side.share; return P.isTest ? (s[0][k] + s[1][k] + s[2][k]) / 3 : 10 * s[0][k] + 30 * s[1][k] + 10 * s[2][k]; });
    }
    return side;
  }

  function newInnings(nw) {
    return { score: 0, wk: 0, legal: 0, pp: 0, fow1: 0, fours: 0, sixes: 0, extras: 0, end: '', overs: 0,
             runs: new Int32Array(NBAT), balls: new Int32Array(NBAT), f4: new Int32Array(NBAT), s6: new Int32Array(NBAT),
             out: new Uint8Array(NBAT), batted: new Uint8Array(NBAT),
             bBalls: new Int32Array(nw), bRuns: new Int32Array(nw), bWk: new Int32Array(nw) };
  }

  /** what the captain keeps an eye on in an innings (nextBowler) */
  function newOvers(nw) {
    return { used: new Int32Array(nw), seen: new Int32Array(nw), L: new Int32Array(nw), lw: new Int32Array(nw), lc: new Int32Array(nw), u: new Float64Array(nw), prev: -1, fell: 0 };
  }
  /** the swings drawn inside an innings: every man's, the stage's, and every bowler's spell with the over he last bowled */
  function newDays(nw) {
    return { bat: new Float64Array(NBAT * NC), bowl: new Float64Array(nw * NC), on: new Uint8Array(nw), stage: new Float64Array(NC), short: new Float64Array(NC), spell: new Float64Array(nw * NC), at: new Int32Array(nw) };
  }

  function declFeatures(inn, score, lead, wk, ov, rem) {  // mirrors models/intl/flow.py decl_features
    if (inn === 1) return [1, score / 100, Math.max(score - 400, 0) / 100, wk, ov / 50, rem / 90];
    if (inn === 2) return [1, lead / 100, Math.max(lead, 0) / 100, wk, ov / 50, rem / 90];
    return [1, lead / 100, Math.max(lead - 200, 0) / 100, wk, rem / 90, Math.min(lead / Math.max(rem, 1), 12)];
  }
  function logistic(coef, x) { var s = 0; for (var i = 0; i < coef.length; i++) s += coef[i] * x[i]; return 1 / (1 + Math.exp(-s)); }

  // ---------------------------------------------------------------- what a captain goes by when he declares (sim_params.flow.declare)
  var DECLARE = {   // mirrors models/intl/flow.py FACTS
    1: ['one', 'score', 'score400', 'score550', 'wickets', 'overs', 'left', 'nineties', 'hundred', 'fell'],
    2: ['one', 'lead', 'lead0', 'wickets', 'overs', 'left', 'nineties', 'hundred', 'fell'],
    3: ['one', 'lead', 'lead200', 'wickets', 'left', 'asked', 'easy', 'nineties', 'hundred', 'fell']
  };
  /** The weights by innings, in the order of DECLARE; refuses a missing or an unknown fact. */
  function declareOf(raw) {
    if (!raw) return null;
    var out = {};
    [1, 2, 3].forEach(function (k) {
      var w = raw[k], names = DECLARE[k];
      if (Object.keys(w).length !== names.length || names.some(function (n) { return typeof w[n] !== 'number'; })) throw new Error('sim_params.flow.declare: innings ' + k + ' needs ' + names.join(', '));
      out[k] = names.map(function (n) { return w[n]; });
    });
    return out;
  }
  function nearHundred(r) { return r > 80 && r % 100 >= 85; }
  function pastHundred(r) { return r >= 100 && r % 100 < 6; }
  /** wk: wickets down; ov: overs of the innings; rem: overs left in the match; r1, r2: runs of the two men in; fell: a wicket in the over just bowled */
  function declFacts(inn, score, lead, wk, ov, rem, r1, r2, fell) {   // mirrors models/intl/flow.py decl_facts
    var men = [nearHundred(r1) || nearHundred(r2) ? 1 : 0, pastHundred(r1) || pastHundred(r2) ? 1 : 0, fell ? 1 : 0];
    if (inn === 1) return [1, score / 100, Math.max(score - 400, 0) / 100, Math.max(score - 550, 0) / 100, wk, ov / 50, rem / 90].concat(men);
    if (inn === 2) return [1, lead / 100, Math.max(lead, 0) / 100, wk, ov / 50, rem / 90].concat(men);
    var rate = Math.min(Math.max(lead / Math.max(rem - 2, 1), 0), 12);   // what the other side would need an over; two overs go on the change
    return [1, lead / 100, Math.max(lead - 200, 0) / 100, wk, rem / 90, Math.min(Math.max(rate - 3, 0), 4), Math.max(3 - rate, 0)].concat(men);
  }

  // ---------------------------------------------------------------- one innings
  var lg = new Float64Array(NC), pr = new Float64Array(NC), ovAdd = new Float64Array(NC), wgt = new Float64Array(16);
  /**
   * S: side tables; I: innings record (filled); x = {inn (1-based), target (number or null), shock (11-vector),
   * innAdd (11-vector), lead0, chose (1: the side batting first chose to, 0: it was put in), M (Test match clock: {balls, avail}), days (with sim_params.swings: buffers for {bat, bowl, stage, short, spell}),
   * overs (with sim_params.captain: the buffers of nextBowler)}
   */
  function playInnings(P, S, rng, I, x) {
    var isTest = P.isTest, nb = S.nb, nw = S.nw, inn0 = x.inn - 1, c, k;
    var dB = x.days ? x.days.bat : null, dW = x.days ? x.days.bowl : null;   // every man's own day, drawn when he comes in or on
    var stage = dB && (inn0 > 1 && P.sw.late_stage || P.sw.stage), dS = stage ? x.days.stage : null;   // these last some overs only
    var dH = dB && P.sw.short ? x.days.short : null, dP = dB && P.sw.spell ? x.days.spell : null;
    var dD = dB && x.doubt;      // what the fit does not know of each man, the same in both innings: his swing comes on top
    if (dD) { dB.set(dD.bat); dW.set(dD.bowl); }
    if (dB) { for (k = 0; k < Math.min(nb, 2); k++) swing(rng, P.sw.bat, dB, k * NC, dD); x.days.on.fill(0); x.days.at.fill(-99); }
    var score = 0, wk = 0, legal = 0, stk = 0, nst = 1, nxt = 2, free = false, done = '';
    var since = -1, nSince = P.since ? P.raw.since_edges.length : 0;   // deliveries since a wicket last fell, -1 up to the first
    var fow1 = -1, fours = 0, sixes = 0, extras = 0, pp = 0;
    I.runs.fill(0); I.balls.fill(0); I.f4.fill(0); I.s6.fill(0); I.out.fill(0); I.batted.fill(0);
    I.bBalls.fill(0); I.bRuns.fill(0); I.bWk.fill(0);
    I.batted[0] = 1; if (nb > 1) I.batted[1] = 1;
    var tgt = x.target, M = x.M, lead0 = x.lead0 || 0;
    var endB0 = -1, endB1 = -1, endL0 = 0, endL1 = 0;
    var T = P.captain && !S.sched ? x.overs : null, w0, r0, down0 = 0;     // the captain chooses, over by over
    if (T) { T.used.fill(0); T.seen.fill(-99); T.L.fill(0); T.lw.fill(0); T.lc.fill(0); T.prev = -1; T.fell = 0; }
    var exW = P.ex.wide_runs, exN = P.ex.nb_bat, exB = P.ex.bye_runs, exR = P.ex.runout_runs;
    var maxO = isTest ? 100000 : P.maxOvers, o = 0;
    for (; o < maxO && !done; o++) {
      if (isTest && M.balls >= M.avail * 6) { done = 'time'; break; }
      var ph = phaseOf(P, o), j;
      down0 = wk;
      // ---- who bowls this over
      if (T) { j = nextBowler(P, S, rng, I, T, o, x.inn, score, wk, isTest ? M.balls / 6 : 0, S.left[stk] + S.left[nst]); w0 = I.bWk[j]; r0 = I.bRuns[j]; }
      else if (!isTest) j = S.sched[o];
      else {
        var e = o & 1, cur = e ? endB1 : endB0, len = e ? endL1 : endL0, other = e ? endB0 : endB1;
        var newBall = o >= 80 && (o % 80) < 2;
        if (newBall) cur = -1;   // the new ball goes to whoever the new-ball shares favour, the current bowler included
        var change = cur < 0;
        if (!change) {
          var hz = P.haz[S.spin[cur] ? 'spin' : 'pace'];
          change = rng() < hz[Math.min(len, MAX_SPELL) - 1];
        }
        if (change) {
          var w = S.w[ph], tot = 0;
          for (k = 0; k < nw; k++) { wgt[k] = (k === other || k === cur) ? 0 : w[k]; tot += wgt[k]; }
          if (tot <= 0) { for (k = 0; k < nw; k++) { wgt[k] = k === other ? 0 : (w[k] > 0 ? w[k] : 1e-6); tot += wgt[k]; } }
          var u0 = rng() * tot, acc0 = 0, pick = -1;
          for (k = 0; k < nw; k++) { acc0 += wgt[k]; if (u0 < acc0) { pick = k; break; } }
          if (pick < 0) { for (k = nw - 1; k >= 0; k--) if (wgt[k] > 0) { pick = k; break; } }
          if (pick < 0) pick = other === 0 ? Math.min(1, nw - 1) : 0;
          cur = pick; len = 0;
        }
        len++;
        if (e) { endB1 = cur; endL1 = len; } else { endB0 = cur; endL0 = len; }
        j = cur;
      }
      var spin = S.spin[j], ovb = bl(P.overEdges, o);
      for (c = 0; c < NC; c++) ovAdd[c] = x.shock[c] + x.innAdd[c];
      if (dW) {
        if (!x.days.on[j]) { x.days.on[j] = 1; swing(rng, P.sw.bowl, dW, j * NC, dD); }
        for (c = 0; c < NC; c++) ovAdd[c] += dW[j * NC + c];
        if (dS) { if (o % P.raw.stage_overs === 0) swing(rng, stage, dS, 0); for (c = 0; c < NC; c++) ovAdd[c] += dS[c]; }
        if (dH) { if (o % P.raw.short_overs === 0) swing(rng, P.sw.short, dH, 0); for (c = 0; c < NC; c++) ovAdd[c] += dH[c]; }
        if (dP) {
          if (o - x.days.at[j] > P.raw.spell_gap) swing(rng, P.sw.spell, dP, j * NC);
          x.days.at[j] = o;
          for (c = 0; c < NC; c++) ovAdd[c] += dP[j * NC + c];
        }
      }
      if (isTest) {
        var mob = bl(P.raw.mo_edges, M.balls / 6) * NC, spb = (spin * P.raw.spell_edges.length + bl(P.raw.spell_edges, Math.floor(I.bBalls[j] / 6))) * NC;
        for (c = 0; c < NC; c++) ovAdd[c] += P.mo[mob + c] + (spin ? P.mo_spin[mob + c] : 0) + P.spell[spb + c];
      }
      if (P.toss && x.inn === 1 && x.chose >= 0) { var toOff = (x.chose * P.raw.toss_overs.length + bl(P.raw.toss_overs, o)) * NC; for (c = 0; c < NC; c++) ovAdd[c] += P.toss[toOff + c]; }
      if (P.toss2 && x.inn === 2 && x.chose >= 0) { var t2Off = (x.chose * P.raw.toss_overs.length + bl(P.raw.toss_overs, o)) * NC; for (c = 0; c < NC; c++) ovAdd[c] += P.toss2[t2Off + c]; }
      if (P.spin_ov && spin) { var soOff = Math.floor(o / 5) * NC; for (c = 0; c < NC; c++) ovAdd[c] += P.spin_ov[soOff + c]; }
      var lio = 0;
      for (var step = 0; step < 30 && !done && lio < 6; step++) {
        var wkc = wk < 9 ? wk : 9, sbf = I.balls[stk];
        var baseOff = ((inn0 * P.nOvb + ovb) * 10 + wkc) * NC, ipwOff = ((inn0 * 3 + ph) * 10 + wkc) * NC;
        var bfOff = (ph * P.nBf + bl(P.bfEdges, sbf)) * NC, sOff = ((stk * nw + j) * 3 + ph) * NC;
        for (c = 0; c < NC; c++) lg[c] = P.base[baseOff + c] + P.ipw[ipwOff + c] + P.bf[bfOff + c] + S.S[sOff + c] + ovAdd[c];
        if (dB) for (c = 0; c < NC; c++) lg[c] += dB[stk * NC + c];
        if (sbf < P.earlyBf) { var ea = S.ea[stk]; for (c = 0; c < NC; c++) lg[c] += ea[c]; }
        if (P.since && since >= 0 && since < P.raw.since_end) {   // the new man's rows, then those of the one who stayed
          var siOff = ((sbf > since ? nSince : 0) + bl(P.raw.since_edges, since)) * NC;
          for (c = 0; c < NC; c++) lg[c] += P.since[siOff + c];
        }
        if (P.pair) {
          var ga = S.grp[stk], gp = S.grp[nst];
          if (ga + gp > 0) {   // mirrors models/intl/fit.py pair_rows
            var paOff = (ga * 5 + gp) * NC, kind = ga < gp ? (gp >= 3 ? 0 : 1) : (ga > gp ? (ga >= 3 ? 2 : 3) : -1);
            for (c = 0; c < NC; c++) lg[c] += P.pair[paOff + c];
            if (kind >= 0) { var faOff = (kind * 6 + lio) * NC; for (c = 0; c < NC; c++) lg[c] += P.farm[faOff + c]; }
          }
        }
        if (P.had) for (c = 0; c < NC; c++) lg[c] += P.had[lio * NC + c];
        if (P.mark && I.runs[stk] >= P.raw.mark_edges[0]) {
          var mkOff = bl(P.raw.mark_edges, I.runs[stk]) * NC;
          for (c = 0; c < NC; c++) lg[c] += P.mark[mkOff + c];
        }
        if (P.fresh && I.bBalls[j] < 6) { var frOff = I.bBalls[j] ? NC : 0; for (c = 0; c < NC; c++) lg[c] += P.fresh[frOff + c]; }
        if (!isTest) {
          if (tgt !== null) {
            var rrr = (tgt - score) * 6.0 / Math.max(maxO * 6 - legal, 1), rb = bk(P.rrrEdges, rrr), chOff = (ph * P.nRrr + rb) * NC;
            for (c = 0; c < NC; c++) lg[c] += P.chase[chOff + c];
            if (P.chaseW) { var cwOff = ((ph * P.nRrr + rb) * 3 + (wk >= 7 ? 0 : (wk >= 4 ? 1 : 2))) * NC; for (c = 0; c < NC; c++) lg[c] += P.chaseW[cwOff + c]; }
          }
          if (free && P.freeHit) for (c = 0; c < NC; c++) lg[c] += P.freeHit[c];
          if (P.lastBall && x.inn === 1 && legal === maxO * 6 - 1) for (c = 0; c < NC; c++) lg[c] += P.lastBall[c];
          if (free) lg[WICKET] = -50;
        } else {
          var wkg = wk <= 3 ? 0 : (wk <= 6 ? 1 : 2), dOff, tbl;
          if (x.inn === 1) { tbl = P.pos12; dOff = (bk(P.raw.score1_edges, score) * 3 + wkg) * NC; }
          else if (x.inn === 2) { tbl = P.pos12; dOff = ((5 + bk(P.raw.lead2_edges, lead0 + score)) * 3 + wkg) * NC; }
          else if (x.inn === 3) {
            tbl = P.lead3; dOff = (bk(P.raw.lead3_edges, lead0 + score) * 3 + wkg) * NC;
            if (P.setup) {
              var suOff = (bk(P.raw.setup_lead, lead0 + score) * (P.raw.setup_left.length + 1) + bk(P.raw.setup_left, Math.max(M.avail - M.balls / 6, 1))) * NC;
              for (c = 0; c < NC; c++) lg[c] += P.setup[suOff + c];
            }
          }
          else {
            tbl = P.need4; var need = tgt - score, remO = Math.max(M.avail - M.balls / 6, 1);
            dOff = (bk(P.raw.need4_edges, need) * 3 + wkg) * NC;
            var rOff = (bk(P.raw.rr4_edges, need / remO) * 4 + bk(P.raw.rem4_edges, remO)) * NC;
            for (c = 0; c < NC; c++) lg[c] += P.rr4[rOff + c];
          }
          for (c = 0; c < NC; c++) lg[c] += tbl[dOff + c];
          if (P.stumps) {
            var left = 540 - M.balls % 540, stRow = left <= 6 ? 0 : (left <= 30 ? 1 : (left <= 90 ? 2 : (left > 510 && M.balls >= 540 && P.stumps.length > 3 * NC ? 3 : -1)));
            if (stRow >= 0) for (c = 0; c < NC; c++) lg[c] += P.stumps[stRow * NC + c];
          }
          if (wk >= 7 && !S.tl[stk]) { var tOff = (wk - 7 > 2 ? 2 : wk - 7) * NC; for (c = 0; c < NC; c++) lg[c] += P.tail[tOff + c]; }
        }
        if (step >= 14) { lg[WIDE] = -50; lg[NOBALL] = -50; }  // pathological run of extras: force a legal ball
        var mx = -1e9, tot2 = 0;
        for (c = 0; c < NC; c++) if (lg[c] > mx) mx = lg[c];
        for (c = 0; c < NC; c++) { pr[c] = Math.exp(lg[c] - mx); tot2 += pr[c]; }
        var u = rng() * tot2, cls = NC - 1, acc = 0;
        for (c = 0; c < NC; c++) { acc += pr[c]; if (u < acc) { cls = c; break; } }
        var runs = 0, batr = BAT_RUNS[cls], ran = batr, conc = 0, isl = cls > NOBALL, gone = cls === WICKET ? 1 : (cls === RUNOUT ? 2 : 0);
        if (P.lost && !isl) { var lq = rng(), lp = P.lost[cls]; gone = lq < lp[0] ? (free && !isTest ? 0 : 1) : (lq < lp[0] + lp[1] ? 2 : 0); }   // no stumping off a free hit
        var batScoring = cls >= R0 || cls === NOBALL || cls === RUNOUT;
        if (cls === WIDE) { var wr = draw(exW, rng()); if (gone === 1) wr = 1; runs = wr; conc = wr; ran = wr === 5 ? 0 : wr - 1; }
        else if (cls === NOBALL) { var nbr = draw(exN, rng()); batr = nbr; ran = (nbr === 4 || nbr === 6) ? 0 : nbr; runs = 1 + nbr; conc = 1 + nbr; }
        else if (cls === BYES) { var byr = draw(exB, rng()); runs = byr; ran = byr === 4 ? 0 : byr; }
        else if (cls === RUNOUT) { var ror = draw(exR, rng()); batr = ror; ran = ror; }
        if (batScoring && cls !== NOBALL) { runs = batr; conc = batr; }
        if (batScoring) I.runs[stk] += batr;
        if (cls !== WIDE) I.balls[stk] += 1;
        if (batScoring && cls !== RUNOUT) {
          if (batr === 4) { I.f4[stk]++; fours++; } else if (batr === 6) { I.s6[stk]++; sixes++; }
        }
        if (isl) { I.bBalls[j]++; legal++; lio++; if (isTest) M.balls++; }
        I.bRuns[j] += conc;
        if (gone === 1) I.bWk[j]++;
        if (cls <= BYES) extras += (cls === NOBALL ? 1 : runs);
        score += runs;
        free = cls === NOBALL ? true : (isl ? false : free);
        if (since >= 0) since++;
        if (x.log) x.log.push([x.inn, o, stk, nst, j, legal - (isl ? 1 : 0), cls, batr, runs].concat(Array.prototype.map.call(pr, function (v) { return v / tot2; }), [gone]));   // diagnostics only
        var faced = stk;
        if (ran % 2 === 1) { var t0 = stk; stk = nst; nst = t0; }
        if (gone) {
          var victim = faced;
          if (gone === 2 && rng() >= P.qRoStriker) victim = (stk === faced) ? nst : stk;
          I.out[victim] = 1; since = 0;
          if (fow1 < 0) fow1 = score;
          if (I.fowB) { I.fowB[wk] = legal; I.fowR[wk] = score; }   // diagnostics only
          wk++;
          if (nxt < nb) {
            var who = S.come ? nextMan(P, rng, S.come, I.batted, legal, wk, stk === victim ? nst : stk, isTest ? M.balls / 6 : 0) : nxt;
            if (P.strike) {
              var stay = stk === victim ? nst : stk, faces = gone === 1 ? P.strike.wicket : P.strike.runout[Math.min(ran, 2)][victim === faced ? 0 : 1];
              if (faces >= 1 || rng() < faces) { stk = who; nst = stay; } else { stk = stay; nst = who; }
            } else if (stk === victim) stk = who; else nst = who;
            I.batted[who] = 1;
            if (dB) swing(rng, P.sw.bat, dB, who * NC, dD);
          }
          nxt++;
          if (wk >= nb - 1) done = 'allout';
        }
        if (tgt !== null && score >= tgt) done = 'target';
      }
      if (o === 9) pp = score;
      if (T) {
        T.L[j] = o - T.seen[j] === 2 ? T.L[j] + 1 : 1; T.seen[j] = o; T.used[j]++;
        T.lw[j] = I.bWk[j] - w0; T.lc[j] = I.bRuns[j] - r0; T.fell = wk > down0 ? 1 : 0; T.prev = j;
      }
      if (!done) {
        var t1 = stk; stk = nst; nst = t1;
        if (isTest && x.inn <= 3 && !(x.inn === 3 && lead0 + score <= 0)) {
          var pd = P.declare ? logistic(P.declare[x.inn], declFacts(x.inn, score, lead0 + score, wk, o + 1, M.avail - M.balls / 6, I.runs[stk], I.runs[nst], wk > down0))
            : logistic(P.flow.decl[x.inn], declFeatures(x.inn, score, lead0 + score, wk, o + 1, M.avail - M.balls / 6));
          if (rng() < pd) done = 'declared';
        }
      }
    }
    if (!done) done = 'overs';
    if (o <= 9) pp = score;
    I.score = score; I.wk = wk; I.legal = legal; I.pp = pp; I.fow1 = fow1 < 0 ? score : fow1; I.fours = fours; I.sixes = sixes;
    I.extras = extras; I.end = done;
    return I;
  }

  // ---------------------------------------------------------------- raw accumulators (poolable integer counts)
  function hadd(h, v) { if (v < 0) v = 0; while (h.length <= v) h.push(0); h[v] += 1; }
  function hmerge(a, b) {
    var out = (a || []).slice();
    for (var i = 0; i < (b || []).length; i++) { if (i >= out.length) out.push(0); out[i] += b[i]; }
    return out;
  }
  var T_HISTS = ['t1', 't2', 'w1', 'fow1', 'fours', 'sixes', 'pp'], T_NUMS = ['n1', 'n2', 'decl1', 'allout1', 'ov1'];
  var P_HISTS = ['r1', 'r2', 'rm', 'f', 's', 'w1', 'wm', 'c1'];
  var P_NUMS = ['n', 'b1', 'bat1', 'batm', 'out1', 'duck1', 'top1', 'c50', 'c100', 'bb1', 'cr1', 'bbm', 'crm', 'topw1', 'nw'];
  var M_HISTS = ['total', 'sixes', 'fours', 'lead1', 'overs', 'day', 'm_runs', 'm_wkts', 'm_balls'];
  function newPlayer() { var o = {}; P_HISTS.forEach(function (k) { o[k] = []; }); P_NUMS.forEach(function (k) { o[k] = 0; }); return o; }
  function newTeam() { var o = { players: {} }; T_HISTS.forEach(function (k) { o[k] = []; }); T_NUMS.forEach(function (k) { o[k] = 0; }); return o; }
  function newFirst() { return { n: 0, A: 0, B: 0, draw: 0, tie: 0, inn1: [] }; }
  function newRaw(fmt, A, B) {
    var raw = { v: 1, fmt: fmt, n: 0, names: { A: A.name, B: B.name }, res: { A: 0, B: 0, draw: 0, tie: 0 },
                first: { A: newFirst(), B: newFirst() }, teams: { A: newTeam(), B: newTeam() }, match: { inns_win: 0, fo: 0, fo_ok: 0 } };
    M_HISTS.forEach(function (k) { raw.match[k] = []; });
    return raw;
  }
  var LEAD_OFF = 1000;

  /** fold one team's innings of one match into its accumulators. digs: innings records of this team (1 or 2);
      bowl: innings records in which this team bowled (same order); S: the side table where this team bats; SB: where it bowls */
  function accTeam(T, digs, bowl, S, SB) {
    var d1 = digs[0], i, k, id, p;
    T.n1++; hadd(T.t1, d1.score); hadd(T.w1, d1.wk); hadd(T.fow1, d1.fow1);
    if (d1.end === 'declared') T.decl1++;
    if (d1.end === 'allout') T.allout1++;
    T.ov1 += d1.legal / 6;
    if (d1.ppOk) hadd(T.pp, d1.pp);
    var fours = 0, sixes = 0;
    digs.forEach(function (d) { fours += d.fours; sixes += d.sixes; });
    hadd(T.fours, fours); hadd(T.sixes, sixes);
    if (digs.length > 1) { T.n2++; hadd(T.t2, digs[1].score); }
    var top = -1, ntop = 0;
    for (k = 0; k < S.nb; k++) if (d1.batted[k] && d1.runs[k] > top) top = d1.runs[k];
    for (k = 0; k < S.nb; k++) if (d1.batted[k] && d1.runs[k] === top) ntop++;
    for (k = 0; k < S.nb; k++) {
      id = S.order[k]; p = T.players[id] || (T.players[id] = newPlayer());
      var r1 = d1.runs[k], rm = r1, f = d1.f4[k], s = d1.s6[k], best = r1;
      p.n++; hadd(p.r1, r1); p.b1 += d1.balls[k]; p.bat1 += d1.batted[k]; p.out1 += d1.out[k];
      p.batm += d1.batted[k] || (digs.length > 1 && digs[1].batted[k]) ? 1 : 0;    // matches in which he bats at all
      if (d1.out[k] && r1 === 0) p.duck1++;
      if (d1.batted[k] && r1 === top && ntop > 0) p.top1 += 1 / ntop;
      if (digs.length > 1) { var d2 = digs[1]; hadd(p.r2, d2.runs[k]); rm += d2.runs[k]; f += d2.f4[k]; s += d2.s6[k]; if (d2.runs[k] > best) best = d2.runs[k]; }
      hadd(p.rm, rm); hadd(p.f, f); hadd(p.s, s);
      if (best >= 50) p.c50++;
      if (best >= 100) p.c100++;
    }
    if (!bowl.length) return;
    var b1 = bowl[0], bestKey = -1e9, nbest = 0, key;
    for (k = 0; k < SB.nw; k++) { key = b1.bWk[k] * 1000 - b1.bRuns[k]; if (b1.bBalls[k] > 0 && key > bestKey) bestKey = key; }
    for (k = 0; k < SB.nw; k++) if (b1.bBalls[k] > 0 && b1.bWk[k] * 1000 - b1.bRuns[k] === bestKey) nbest++;
    for (k = 0; k < SB.nw; k++) {
      id = SB.ids[k]; p = T.players[id] || (T.players[id] = newPlayer());
      var wm = 0, bm = 0, cm = 0;
      bowl.forEach(function (b) { wm += b.bWk[k]; bm += b.bBalls[k]; cm += b.bRuns[k]; });
      p.nw++; hadd(p.w1, b1.bWk[k]); hadd(p.wm, wm); hadd(p.c1, b1.bRuns[k]);
      p.bb1 += b1.bBalls[k]; p.cr1 += b1.bRuns[k]; p.bbm += bm; p.crm += cm;
      if (b1.bBalls[k] > 0 && b1.bWk[k] * 1000 - b1.bRuns[k] === bestKey) p.topw1 += 1 / nbest;
    }
  }
  function snapshot(I, nw) {  // copy an innings record (the engine reuses its buffers)
    return { score: I.score, wk: I.wk, legal: I.legal, pp: I.pp, ppOk: I.legal >= 60 || I.end !== 'time', fow1: I.fow1, fours: I.fours, sixes: I.sixes, end: I.end,
             runs: I.runs.slice(), balls: I.balls.slice(), f4: I.f4.slice(), s6: I.s6.slice(), out: I.out.slice(), batted: I.batted.slice(),
             bBalls: I.bBalls.slice(0, nw), bRuns: I.bRuns.slice(0, nw), bWk: I.bWk.slice(0, nw) };
  }

  // ---------------------------------------------------------------- match
  function shockVec(P, out, zr, zw) { for (var c = 0; c < NC; c++) out[c] = zr * P.dirR[c] + zw * P.dirW[c]; }

  function context(P, A, B, opts) {
    var raw = P.raw, V = (opts.venue && raw.venues[opts.venue]) || raw.venue_neutral;
    var country = opts.country || V.country || null;
    var env = raw.env[country] || raw.env._default;
    var cond = conditionTerms(P, opts.conditions);
    var C = { env: env, V: V, cond: cond, country: country, homeScale: opts.homeScale != null ? +opts.homeScale : null, night: !!opts.night };
    var hA = opts.home === 'A', hB = opts.home === 'B';
    C.sides = { A: buildSide(P, A, B, C, hA, hB), B: buildSide(P, B, A, C, hB, hA) };  // sides[X]: X batting
    C.avail = raw.avail_q ? (raw.avail_q[country] || raw.avail_q._pooled) : null;
    if (opts.availQ && opts.availQ.length) C.avail = opts.availQ.map(Number);
    return C;
  }

  function simMatchRaw(P, A, B, opts) {
    opts = opts || {};
    var n = opts.n || 10000, rng = makeRng(opts.seed || 1), C = context(P, A, B, opts), raw = newRaw(P.fmt, A, B);
    var SA = C.sides.A, SB = C.sides.B, nwMax = Math.max(SA.nw, SB.nw);
    var I = newInnings(nwMax), shock = new Float64Array(NC), innAdd = new Float64Array(NC), isTest = P.isTest, c;
    var late0 = isTest ? 2 : 1, Ls = P.Ls, tAdj = opts.teamAdj || null, zs = null, er, ew;
    var dg = opts.diag ? (raw.diag = { inn: [], match: [], fowB: [], fowR: [] }) : null;
    if (dg && opts.diag === 'balls') dg.balls = [];    // every delivery with the chance of each outcome (models/intl/parity.py)
    if (dg) { I.fowB = new Int32Array(10); I.fowR = new Int32Array(10); }
    var W = P.sw, sM = null, sS = null, days = null;    // swings of the match, of either side's batting, and of the men
    var overs = P.captain ? newOvers(nwMax) : null;
    if (W) { sM = new Float64Array(NC); sS = { A: new Float64Array(NC), B: new Float64Array(NC) }; days = newDays(nwMax); }
    var men = W && W.bat_doubt ? { A: newDays(nwMax), B: newDays(nwMax) } : null;     // by the side that bats
    var said = opts.toss ? (opts.toss === 'bat' ? 1 : 0) : -1, usual = P.toss ? (P.raw.toss_bat[C.country] != null ? P.raw.toss_bat[C.country] : P.raw.toss_bat._default) : 0;
    for (var s = 0; s < n; s++) {
      var first = opts.batFirst === 'A' || opts.batFirst === 'B' ? opts.batFirst : (s < n / 2 ? 'A' : 'B');
      var second = first === 'A' ? 'B' : 'A', chose = P.toss && said < 0 ? (rng() < usual ? 1 : 0) : said;   // before the toss: what captains do here
      var g1 = gauss(rng), g2 = gauss(rng), zr = P.Lm[0][0] * g1, zw = P.Lm[1][0] * g1 + P.Lm[1][1] * g2;
      if (Ls) {  // batting-side shocks, drawn only when L_side is given (keeps the random stream otherwise)
        var t1 = gauss(rng), t2 = gauss(rng), t3 = gauss(rng), t4 = gauss(rng);
        zs = { A: [Ls[0][0] * t1, Ls[1][0] * t1 + Ls[1][1] * t2], B: [Ls[0][0] * t3, Ls[1][0] * t3 + Ls[1][1] * t4] };
      }
      if (W) { swing(rng, W.match, sM, 0); swing(rng, W.side, sS.A, 0); swing(rng, W.side, sS.B, 0); }
      if (men) for (var bs in men) {
        for (var h = 0; h < NBAT; h++) swing(rng, W.bat_doubt, men[bs].bat, h * NC);
        for (h = 0; h < C.sides[bs].nw; h++) swing(rng, W.bowl_doubt, men[bs].bowl, h * NC);
      }
      var M = { balls: 0, avail: 0 };
      if (isTest) {
        M.avail = opts.overs != null ? +opts.overs : C.avail[Math.min(C.avail.length - 1, Math.floor(rng() * C.avail.length))] + (+opts.oversAdj || 0);
        if (M.avail < 1) M.avail = 1;
      }
      var digs = { A: [], B: [] }, bowl = { A: [], B: [] }, agg = { A: 0, B: 0 };
      var batting = first, result = null, fo = false, nInn = isTest ? 4 : 2, k, target = null;
      for (k = 1; k <= nInn && !result; k++) {
        if (k === 2) batting = second;
        else if (k === 3) {
          var lead = agg[first] - agg[second];
          batting = first;
          if (isTest && lead >= P.flow.follow_on.min_lead) {
            raw.match.fo_ok++;
            var fc = P.flow.follow_on.coef, i2 = digs[second][0];
            var pf = 1 / (1 + Math.exp(-(fc[0] + fc[1] * (lead - 200) / 100 + fc[2] * i2.legal / 300 + fc[3] * (M.avail - M.balls / 6) / 90)));
            if (rng() < pf) { batting = second; fo = true; raw.match.fo++; }
          }
        } else if (k === 4) batting = digs[first].length === 2 ? second : first;
        var fielding = batting === 'A' ? 'B' : 'A', S = C.sides[batting];
        target = null;
        if (!isTest && k === 2) target = agg[first] + 1;
        if (isTest && k === 4) {
          target = agg[fielding] - agg[batting] + 1;
          if (target <= 0) { result = batting; raw.match.inns_win++; break; }   // the side yet to bat again already leads
        }
        var g3 = gauss(rng), g4 = gauss(rng);
        er = zr + P.Li[0][0] * g3; ew = zw + P.Li[1][0] * g3 + P.Li[1][1] * g4;
        if (zs) { er += zs[batting][0]; ew += zs[batting][1]; }
        if (tAdj && tAdj[batting]) { er += +tAdj[batting][0] || 0; ew += +tAdj[batting][1] || 0; }
        shockVec(P, shock, er, ew);
        if (W) { for (c = 0; c < NC; c++) shock[c] += sM[c] + sS[batting][c]; swing(rng, k > 2 && W.late ? W.late : W.inn, shock, 0, true); }
        var b0 = M.balls;
        var late = k > late0 ? C.V.late : null, ci = C.cond.inn[k - 1];
        for (c = 0; c < NC; c++) innAdd[c] = (late ? late[c] : 0) + ci[c];
        playInnings(P, S, rng, I, { inn: k, target: target, shock: shock, innAdd: innAdd, lead0: agg[batting] - agg[fielding], chose: chose, M: M, days: days, doubt: men && men[batting], overs: overs, log: dg && dg.balls });
        if (dg) { dg.fowB.push(Array.prototype.slice.call(I.fowB, 0, I.wk)); dg.fowR.push(Array.prototype.slice.call(I.fowR, 0, I.wk)); }
        if (dg) dg.inn.push([k, batting === 'A' ? 1 : 0, I.score, I.wk, I.legal, ['allout', 'declared', 'target', 'time', 'overs'].indexOf(I.end),
                             target === null ? -1 : target, agg[batting] - agg[fielding], b0]);
        var snap = snapshot(I, C.sides[batting].nw);
        digs[batting].push(snap); bowl[fielding].push(snap); agg[batting] += I.score;
        if (I.end === 'time') { result = 'draw'; break; }
        if (I.end === 'target') { result = batting; break; }
        if (!isTest && k === 2) result = agg[second] === agg[first] ? 'tie' : first;
        if (isTest && k === 4) result = agg[batting] === agg[fielding] ? 'tie' : fielding;
      }
      if (!result) result = 'draw';
      if (dg) dg.match.push([M.avail, M.balls, ['A', 'B', 'draw', 'tie'].indexOf(result), fo ? 1 : 0, first === 'A' ? 1 : 0]);
      // ---- accumulate
      raw.n++; raw.res[result]++;
      var F = raw.first[first]; F.n++; F[result]++; hadd(F.inn1, digs[first][0].score);
      if (digs.A.length) accTeam(raw.teams.A, digs.A, bowl.A, SA, SB);
      if (digs.B.length) accTeam(raw.teams.B, digs.B, bowl.B, SB, SA);
      var mt = raw.match, tr = agg.A + agg.B, s6 = 0, f4 = 0;
      ['A', 'B'].forEach(function (t) { digs[t].forEach(function (d) { s6 += d.sixes; f4 += d.fours; }); });
      hadd(mt.total, tr); hadd(mt.sixes, s6); hadd(mt.fours, f4);
      if (digs.A.length && digs.B.length) hadd(mt.lead1, digs.A[0].score - digs.B[0].score + LEAD_OFF);
      if (isTest) {
        var ov = Math.ceil(M.balls / 6);
        hadd(mt.overs, ov);
        hadd(mt.day, Math.max(1, Math.min(5, Math.ceil(M.balls / 6 / (M.avail / 5) - 1e-9))));
      } else if (result === first) hadd(mt.m_runs, agg[first] - agg[second]);
      else if (result === second) { var d2 = digs[second][0]; hadd(mt.m_wkts, 10 - d2.wk); hadd(mt.m_balls, P.maxOvers * 6 - d2.legal); }
    }
    return raw;
  }

  function mergePlayers(a, b) {
    var out = {};
    Object.keys(a).concat(Object.keys(b).filter(function (x) { return !(x in a); })).forEach(function (id) {
      var x = a[id] || newPlayer(), y = b[id] || newPlayer(), z = {};
      P_HISTS.forEach(function (k) { z[k] = hmerge(x[k], y[k]); });
      P_NUMS.forEach(function (k) { z[k] = x[k] + y[k]; });
      out[id] = z;
    });
    return out;
  }
  /** Pool two raw results of the same matchup (different seeds). */
  function mergeRaw(a, b) {
    var o = { v: a.v, fmt: a.fmt, n: a.n + b.n, names: a.names, res: {}, first: {}, teams: {}, match: {} };
    ['A', 'B', 'draw', 'tie'].forEach(function (k) { o.res[k] = a.res[k] + b.res[k]; });
    ['A', 'B'].forEach(function (t) {
      var x = a.first[t], y = b.first[t];
      o.first[t] = { n: x.n + y.n, A: x.A + y.A, B: x.B + y.B, draw: x.draw + y.draw, tie: x.tie + y.tie, inn1: hmerge(x.inn1, y.inn1) };
      var T = { players: mergePlayers(a.teams[t].players, b.teams[t].players) };
      T_HISTS.forEach(function (k) { T[k] = hmerge(a.teams[t][k], b.teams[t][k]); });
      T_NUMS.forEach(function (k) { T[k] = a.teams[t][k] + b.teams[t][k]; });
      o.teams[t] = T;
    });
    M_HISTS.forEach(function (k) { o.match[k] = hmerge(a.match[k], b.match[k]); });
    ['inns_win', 'fo', 'fo_ok'].forEach(function (k) { o.match[k] = a.match[k] + b.match[k]; });
    return o;
  }

  function hstats(h, off) {
    off = off || 0;
    var n = 0, s = 0, s2 = 0, i;
    for (i = 0; i < h.length; i++) { n += h[i]; s += (i - off) * h[i]; s2 += (i - off) * (i - off) * h[i]; }
    var mean = n ? s / n : 0;
    return { n: n, mean: mean, sd: n ? Math.sqrt(Math.max(s2 / n - mean * mean, 0)) : 0,
      q: function (pq) { var target = pq * (n - 1), acc = 0; for (var v = 0; v < h.length; v++) { acc += h[v]; if (acc > target) return v - off; } return h.length - 1 - off; },
      ge: function (t) { var c = 0; for (var v = Math.max(0, t + off); v < h.length; v++) c += h[v]; return n ? c / n : 0; } };
  }

  /** Headline numbers from (pooled) raw counts: what the build writes for every scheduled fixture. */
  function summarizeRaw(raw) {
    var N = raw.n, isTest = raw.fmt === 'test';
    var out = { n: N, fmt: raw.fmt, p_A: raw.res.A / N, p_B: raw.res.B / N, p_draw: raw.res.draw / N, p_tie: raw.res.tie / N,
                match_runs: hstats(raw.match.total).mean, match_sixes: hstats(raw.match.sixes).mean, match_fours: hstats(raw.match.fours).mean };
    var l1 = hstats(raw.match.lead1, LEAD_OFF);
    if (isTest) {
      out.lead1_mean = l1.mean; out.p_lead1_A = l1.ge(1);
      out.overs_mean = hstats(raw.match.overs).mean;
      out.day = raw.match.day.map(function (c) { return c / N; });
      out.p_innings_win = raw.match.inns_win / N; out.p_follow_on = raw.match.fo / N;
    } else {
      out.margin_runs = hstats(raw.match.m_runs).mean; out.margin_wkts = hstats(raw.match.m_wkts).mean;
    }
    out.first = {};
    ['A', 'B'].forEach(function (t) {
      var F = raw.first[t];
      out.first[t] = F.n ? { n: F.n, p_A: F.A / F.n, p_B: F.B / F.n, p_draw: F.draw / F.n, inn1_mean: hstats(F.inn1).mean } : null;
      var T = raw.teams[t], t1 = hstats(T.t1), o = { t1_mean: t1.mean, t1_sd: t1.sd, t1_q: [0.05, 0.25, 0.5, 0.75, 0.95].map(t1.q),
        w1_mean: hstats(T.w1).mean, fow1_mean: hstats(T.fow1).mean, fours_mean: hstats(T.fours).mean, sixes_mean: hstats(T.sixes).mean,
        p_allout1: T.n1 ? T.allout1 / T.n1 : null, overs1_mean: T.n1 ? T.ov1 / T.n1 : null, players: {} };
      if (isTest) { o.t2_mean = T.n2 ? hstats(T.t2).mean : null; o.p_second_dig = T.n2 / N; o.p_decl1 = T.n1 ? T.decl1 / T.n1 : null; }
      else o.pp_mean = hstats(T.pp).mean;
      Object.keys(T.players).forEach(function (id) {
        var p = T.players[id], d = {};
        if (p.n) {
          var r = hstats(p.r1);
          d.runs1 = r.mean; d.p50 = r.ge(50); d.p100 = r.ge(100); d.p_top = p.top1 / p.n; d.balls1 = p.b1 / p.n;
          d.p_duck = p.duck1 / p.n; d.fours = hstats(p.f).mean; d.sixes = hstats(p.s).mean;
          if (isTest) { d.runs_match = hstats(p.rm).mean; d.p100_match = p.c100 / p.n; d.p50_match = p.c50 / p.n; }
        }
        if (p.nw) {
          var w = hstats(p.w1);
          d.wkts1 = w.mean; d.overs1 = p.bb1 / p.nw / 6; d.conc1 = p.cr1 / p.nw; d.p_topw = p.topw1 / p.nw;
          d.p3w = w.ge(3); d.p5w = w.ge(5); d.econ = p.bbm ? p.crm / p.bbm * 6 : null;
          if (isTest) { d.wkts_match = hstats(p.wm).mean; d.overs_match = p.bbm / p.nw / 6; }
        }
        o.players[id] = d;
      });
      out[t] = o;
    });
    return out;
  }

  return { prepare: prepare, simMatchRaw: simMatchRaw, mergeRaw: mergeRaw, summarizeRaw: summarizeRaw, hstats: hstats,
           bowlingSchedule: bowlingSchedule, captainOf: captainOf, captainScore: captainScore, nextOf: nextOf, nextScore: nextScore, comers: comers, nextMan: nextMan, declFacts: declFacts, DECLARE: DECLARE, makeRng: makeRng, LEAD_OFF: LEAD_OFF, context: context, playInnings: playInnings,
           newInnings: newInnings, newOvers: newOvers, newDays: newDays, swing: swing };
});
