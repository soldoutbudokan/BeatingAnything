// Replay: the simulator's per-ball probabilities on real deliveries, with every situation term taken from the real
// state, so they can be set against the fitted model's held-out predictions for the same balls.
// Usage: node models/intl/uncertainty/replay.js <in.json> <out.json>
//   in.json  = {params: path, matches: [{A, B, opts, balls: [[bat_is_A, inn, over, wk, bf_before, m_legal_before,
//               bowl_legal_before, score, lead, target, avail, batter, bowler], ...]}]}
//   out.json = {p: [[p_wicket, p_dot, exp_runs, ok], ...] per ball, in input order}
const fs = require('fs');
const path = require('path');
const Sim = require(path.resolve(__dirname, '..', '..', '..', 'docs', 'models', 'cricket', 'sim.js'));

const NC = 11, RV = [1.0, 1.3, 1.3, 0, 0.5, 0, 1, 2, 3, 4, 6];
const spec = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const P = Sim.prepare(JSON.parse(fs.readFileSync(spec.params, 'utf8')));
function bl(edges, x) { let k = 0; for (let i = 1; i < edges.length; i++) if (x >= edges[i]) k = i; return k; }
function bk(edges, x) { let k = 0; for (let i = 0; i < edges.length; i++) if (x >= edges[i]) k = i + 1; return k; }
const out = [];
const lg = new Float64Array(NC);
spec.matches.forEach(m => {
  const C = Sim.context(P, m.A, m.B, m.opts || {});
  const ci = C.cond.inn;
  m.balls.forEach(b => {
    const [batA, inn, o, wk0, sbf, mBalls, bowlBalls, score, lead, target, avail, batter, bowler] = b;
    const S = C.sides[batA ? 'A' : 'B'];
    const stk = S.order.indexOf(batter), j = S.ids.indexOf(bowler);
    if (stk < 0 || j < 0) { out.push([NaN, NaN, NaN, 0]); return; }
    const inn0 = inn - 1, wk = wk0, spin = S.spin[j], ovb = bl(P.overEdges, o);
    const age = o % 80, ph = age < 20 ? 0 : (age < 55 ? 1 : 2);
    const late = inn > 2 ? C.V.late : null;
    const wkc = wk < 9 ? wk : 9;
    const baseOff = ((inn0 * P.nOvb + ovb) * 10 + wkc) * NC, ipwOff = ((inn0 * 3 + ph) * 10 + wkc) * NC;
    const bfOff = (ph * P.nBf + bl(P.bfEdges, sbf)) * NC, sOff = ((stk * S.nw + j) * 3 + ph) * NC;
    const mob = bl(P.raw.mo_edges, mBalls / 6) * NC, spb = (spin * P.raw.spell_edges.length + bl(P.raw.spell_edges, Math.floor(bowlBalls / 6))) * NC;
    for (let c = 0; c < NC; c++) {
      lg[c] = P.base[baseOff + c] + P.ipw[ipwOff + c] + P.bf[bfOff + c] + S.S[sOff + c] + (late ? late[c] : 0) + ci[inn0][c] +
        P.mo[mob + c] + (spin ? P.mo_spin[mob + c] : 0) + P.spell[spb + c];
    }
    if (sbf < P.earlyBf) { const ea = S.ea[stk]; for (let c = 0; c < NC; c++) lg[c] += ea[c]; }
    const wkg = wk <= 3 ? 0 : (wk <= 6 ? 1 : 2);
    let tbl, dOff;
    if (inn === 1) { tbl = P.pos12; dOff = (bk(P.raw.score1_edges, score) * 3 + wkg) * NC; }
    else if (inn === 2) { tbl = P.pos12; dOff = ((5 + bk(P.raw.lead2_edges, lead)) * 3 + wkg) * NC; }
    else if (inn === 3) { tbl = P.lead3; dOff = (bk(P.raw.lead3_edges, lead) * 3 + wkg) * NC; }
    else {
      tbl = P.need4; const need = target - score, remO = Math.max(avail - mBalls / 6, 1);
      dOff = (bk(P.raw.need4_edges, need) * 3 + wkg) * NC;
      const rOff = (bk(P.raw.rr4_edges, need / remO) * 4 + bk(P.raw.rem4_edges, remO)) * NC;
      for (let c = 0; c < NC; c++) lg[c] += P.rr4[rOff + c];
    }
    for (let c = 0; c < NC; c++) lg[c] += tbl[dOff + c];
    if (wk >= 7 && !S.tl[stk]) { const tOff = (wk - 7 > 2 ? 2 : wk - 7) * NC; for (let c = 0; c < NC; c++) lg[c] += P.tail[tOff + c]; }
    if (P.calWk) { const cv = P.calWk[wkc]; for (let c = 0; c < NC; c++) lg[c] += cv[c]; }
    let mx = -1e9, tot = 0;
    for (let c = 0; c < NC; c++) if (lg[c] > mx) mx = lg[c];
    const pr = new Array(NC);
    for (let c = 0; c < NC; c++) { pr[c] = Math.exp(lg[c] - mx); tot += pr[c]; }
    let xr = 0;
    for (let c = 0; c < NC; c++) { pr[c] /= tot; xr += pr[c] * RV[c]; }
    out.push([pr[3] + pr[4], pr[5], xr, 1]);
  });
});
fs.writeFileSync(process.argv[3], JSON.stringify({ p: out }));
